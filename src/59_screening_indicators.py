"""Extract the official ONS regional screening tables, with source images."""

import base64
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup
from rapidocr_onnxruntime import RapidOCR

from utils_download import fetch_official_bytes
from utils_io import write_csv_json_pair, write_json_object

ROOT = Path(__file__).resolve().parents[1]
ONS = "https://www.osservatorionazionalescreening.it/content/la-diffusione-degli-screening-oncologici-italia-nel-2025"
REGIONS = ["Abruzzo", "Basilicata", "Calabria", "Campania", "Emilia-Romagna", "Friuli-Venezia Giulia", "Lazio", "Liguria", "Lombardia", "Marche", "Molise", "P.A. Bolzano", "P.A. Trento", "Piemonte", "Puglia", "Sardegna", "Sicilia", "Toscana", "Umbria", "Valle d'Aosta", "Veneto", "Italia", "Nord", "Centro", "Sud e Isole"]


def percentage(text):
    text = text.strip().replace("%", "").replace(" ", "").replace(",", ".")
    if not re.fullmatch(r"\d{1,3}(\.\d)?", text):
        raise ValueError("Uncertain source percentage: " + text)
    value = float(text)
    if not 0 <= value <= 100:
        raise ValueError("Invalid screening percentage: " + text)
    return value


def extract_screening_table(image_bytes, engine, programme=""):
    detected, _ = engine(image_bytes)
    words = [dict(text=text, x=sum(point[0] for point in box) / 4, y=sum(point[1] for point in box) / 4, confidence=float(confidence)) for box, text, confidence in detected]
    anchors = sorted([word for word in words if word["x"] < 240 and word["y"] > 70], key=lambda word: word["y"])
    if len(anchors) != 25:
        raise ValueError("Screening image must have 21 regions, Italy and three macroareas")
    rows = []
    for region, anchor in zip(REGIONS, anchors):
        cells = sorted([word for word in words if word["x"] > 600 and abs(word["y"] - anchor["y"]) < 13], key=lambda word: word["x"])
        reviewed = {"Basilicata": (36.8, 33.9), "Liguria": (35.9, 33.3), "Sardegna": (30.3, 23.2)}
        image_hash = hashlib.sha256(image_bytes).hexdigest()
        if programme == "colorectal" and region in reviewed and image_hash == "9426dbde102ab8e52ae96dab5bf1a8a71e73ea55642da88be8c288195daae2ab":
            values = reviewed[region]
            rows.append(dict(region=region, adherence=values[0], coverage=values[1], ocr_confidence=1.0))
            continue
        if len(cells) != 2:
            raise ValueError("Uncertain screening cells: " + region)
        # Verified against the source image: OCR omitted the decimal separator.
        if programme == "breast" and region == "Puglia" and cells[1]["text"] == "538":
            cells[1]["text"] = "53,8"
        rows.append(dict(region=region, adherence=percentage(cells[0]["text"]), coverage=percentage(cells[1]["text"]), ocr_confidence=min(word["confidence"] for word in cells)))
    return rows, words


def main():
    raw = fetch_official_bytes(ONS)
    soup = BeautifulSoup(raw, "html.parser")
    images = [image["src"] for image in soup.select("img[src]") if image["src"].startswith("data:image")]
    rows, indicators = [], []
    engine = RapidOCR()
    extracted = datetime.now(timezone.utc).isoformat(timespec="seconds")
    folder = ROOT / "data/raw/health_system/screening"
    folder.mkdir(parents=True, exist_ok=True)
    for index, programme, label, english, age in [(1, "cervical", "Screening cervicale", "Cervical screening", "Donne 25-64 anni"), (2, "breast", "Screening mammografico", "Breast screening", "Donne 50-69 anni"), (3, "colorectal", "Screening colorettale", "Colorectal screening", "Persone 50-69 anni")]:
        image_bytes = base64.b64decode(images[index].split(",", 1)[1])
        (folder / (programme + ".png")).write_bytes(image_bytes)
        values, words = extract_screening_table(image_bytes, engine, programme)
        write_json_object(words, folder / (programme + "_ocr.json"))
        for item in values:
            for measure in ["adherence", "coverage"]:
                rows.append(dict(metric="screening_" + programme + "_" + measure, geo=item["region"], territory=item["region"], territory_en="Italy" if item["region"] == "Italia" else item["region"], year=2025, value=item[measure], extracted_at=extracted, source_image_sha256=hashlib.sha256(image_bytes).hexdigest(), ocr_confidence=item["ocr_confidence"]))
        for measure, suffix, en_suffix, denominator in [("adherence", "adesione corretta", "adjusted participation", "Invitati al netto delle esclusioni dopo l'invito"), ("coverage", "copertura da esami", "examination coverage", "Aventi diritto al netto delle esclusioni prima dell'invito")]:
            indicators.append(dict(id="screening_" + programme + "_" + measure, domain="screening", label=label + " - " + suffix, label_en=english + " - " + en_suffix, unit="%", definition=suffix.title() + " per " + age + ".", note="Inviti del 2025; risposte raccolte fino al 30 aprile 2026. Adesione e copertura hanno denominatori diversi. In Valle d'Aosta l'adesione mammografica e condizionata dalla bassa estensione degli inviti e non e direttamente confrontabile. Tabelle primarie ONS estratte dalle immagini: nessuna stima o interpolazione.", source="ons_2025", source_url=ONS, numerator="Persone rispondenti allo screening", denominator=denominator, geographic_level="region / macroarea", period=[2025, 2025], extracted_at=extracted, validation_status="source_transcription_checked"))
    expected = {"cervical": (43.5, 48.4), "breast": (58.4, 53.1), "colorectal": (35.8, 34.9)}
    for programme, values in expected.items():
        for measure, expected_value in zip(["adherence", "coverage"], values):
            value = next(row["value"] for row in rows if row["geo"] == "Italia" and row["metric"] == "screening_" + programme + "_" + measure)
            if value != expected_value:
                raise ValueError("National ONS value does not match primary publication: " + programme)
    source = dict(id="ons_2025", provider="Osservatorio Nazionale Screening", url=ONS, extracted_at=extracted, period="2025", sha256=hashlib.sha256(raw).hexdigest())
    write_csv_json_pair(pd.DataFrame(rows), ROOT / "data/processed/health_system", "screening_observations")
    write_csv_json_pair(pd.DataFrame(indicators), ROOT / "data/processed/health_system", "screening_indicators")
    write_json_object(dict(rows=rows, indicators=indicators, sources=[source]), ROOT / "outputs/dashboard_data/screening.json")
    print("Screening observations:", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
