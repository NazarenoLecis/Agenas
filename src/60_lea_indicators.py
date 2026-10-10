"""Regional NSG scores from the Ministry's official report, by macroarea."""

import hashlib
import csv
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pymupdf
from playwright.sync_api import sync_playwright

from utils_download import fetch_official_bytes
from utils_io import write_csv_json_pair, write_json_object

ROOT = Path(__file__).resolve().parents[1]
PAGE = "https://www.salute.gov.it/new/it/tema/livelli-essenziali-di-assistenza/il-nuovo-sistema-di-garanzia-nsg/?paragraph=0"
PDF = "https://www.salute.gov.it/new/sites/default/files/sintesi_CORE_NSG_2024.pdf"
SOURCE_SHA256 = "0d629d8ec1a170ed4f2e28ddc2825e260aca6bd7d425eae83c9c47ce1e5f9700"
TABLE_SHA256 = "17f0e578d903a7b2d14cdc685a0693e31e6d8bf2429201973cf7100af9ba5660"


def fetch_report():
    raw = fetch_official_bytes(PDF)
    if raw.startswith(b"%PDF"):
        return raw
    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel="msedge", headless=True)
        context = browser.new_context()
        page = context.new_page()
        page.goto(PAGE, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(8000)
        links = page.locator("a").evaluate_all("links => links.map(a => ({href:a.href,text:a.textContent.trim()}))")
        pdf_links = [link["href"] for link in links if "sintesi_CORE_NSG_2024" in link["href"]]
        for url in pdf_links + [PDF]:
            response = context.request.get(url, timeout=60000)
            raw = response.body()
            if raw.startswith(b"%PDF"):
                browser.close()
                return raw
        browser.close()
    raise ValueError("The Ministry returned a browser validation page, not the official LEA PDF")


def main():
    raw = fetch_report()
    folder = ROOT / "data/raw/health_system"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "lea_2024.pdf").write_bytes(raw)
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        image = document.extract_image(document[3].get_images()[0][0])["image"]
        if hashlib.sha256(image).hexdigest() != TABLE_SHA256:
            raise ValueError("Official LEA table changed; recheck the verified scores before publishing")
        tables = [table.extract() for page in document for table in page.find_tables().tables]
        write_json_object(tables, folder / "lea_2024_tables.json")
        print("Official LEA report retrieved:", len(document), "pages;", len(tables), "tables", flush=True)
    extracted = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with (ROOT / "data_catalog/lea_2024_verified.csv").open(encoding="utf-8", newline="") as handle:
        verified = list(csv.DictReader(handle))
    rows, indicators = [], []
    labels = [("prevention", "Prevenzione", "Prevention"), ("district", "Assistenza distrettuale", "District care"), ("hospital", "Assistenza ospedaliera", "Hospital care")]
    for item in verified:
        sufficient = all(int(item[field]) >= 60 for field, _, _ in labels)
        for field, label, english in labels:
            rows.append(dict(metric="lea_" + field, geo=item["region"], territory=item["region"], territory_en=item["region"], year=2024, value=int(item[field]), sufficient_all_areas=sufficient, extracted_at=extracted))
    assert len(rows) == 63 and sum(row["sufficient_all_areas"] for row in rows) == 18 * 3
    for field, label, english in labels:
        indicators.append(dict(id="lea_" + field, domain="lea", label="LEA - " + label, label_en="Essential care levels - " + english, unit="points / 100", definition="Punteggio NSG CORE 2024 nella macroarea " + label + ".", note="LEA: Livelli Essenziali di Assistenza. NSG: Nuovo Sistema di Garanzia. Sufficienza: almeno 60 punti in ciascuna delle tre macroaree. Una somma maggiore di 180 non compensa una macroarea insufficiente. Gli indicatori CORE 2024 differiscono dal 2023. Dati trascritti e verificati nella tabella 1 del rapporto ufficiale; hash della fonte controllato a ogni esecuzione.", source="nsg_core_2024", source_url=PDF, numerator="Punteggio medio ponderato degli indicatori CORE della macroarea", denominator="Scala di valutazione NSG 0-100", geographic_level="region", period=[2024, 2024], extracted_at=extracted, validation_status="source_transcription_checked"))
    source = dict(id="nsg_core_2024", provider="Ministero della Salute", url=PDF, extracted_at=extracted, period="2024", sha256=hashlib.sha256(raw).hexdigest(), table_sha256=TABLE_SHA256, bytes=len(raw))
    write_csv_json_pair(pd.DataFrame(rows), ROOT / "data/processed/health_system", "lea_observations")
    write_csv_json_pair(pd.DataFrame(indicators), ROOT / "data/processed/health_system", "lea_indicators")
    write_json_object(dict(rows=rows, indicators=indicators, sources=[source]), ROOT / "outputs/dashboard_data/lea.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
