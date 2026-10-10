"""Procedure-specific high-volume shares from verified PNE volume data."""

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from utils_io import write_csv_json_pair, write_json_object
from utils_sdmx import safe_ratio

ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = "https://pne.agenas.it/assets/documentation/report/agenas_pne_report_2025.pdf"
THRESHOLDS = [(728, 50, "Resezioni pancreatiche - protocollo PNE 2025", "Pancreatic resections - PNE 2025 protocol", "Soglia da letteratura: almeno 50 resezioni annue. Il protocollo PNE 2025 include neoplasie periampollari e tumori pancreatici a comportamento incerto; non e una soglia DM 70."), (107, 150, "Mammella - tumore maligno", "Breast - malignant tumour", "Soglia DM 70/2015 di 150 interventi/anno; diversa dalla soglia treemap PNE di 135."), (104, 50, "Colon - tumore maligno, interventi isolati", "Colon - malignant tumour, isolated surgery", "Soglia da letteratura richiamata nel report PNE 2025; diversa dalla soglia treemap di 45.")]


def concentration(rows, year, threshold):
    selected = [row for row in rows if row["year"] == year and row.get("region") and row["region"] != "Italia" and row.get("annual_volume") is not None]
    result = []
    for region in sorted({row["region"] for row in selected} | {"Italia"}):
        regional = [row for row in selected if region == "Italia" or row["region"] == region]
        total = sum(row["annual_volume"] for row in regional)
        high = [row for row in regional if row["annual_volume"] >= threshold]
        above = sum(row["annual_volume"] for row in high)
        value = safe_ratio(above, total, 100)
        if value is not None:
            result.append(dict(region=region, value=value, numerator=above, denominator=total, high_volume_structures=len(high), structures=len(regional), threshold=threshold))
    return result


def main():
    payload = json.loads((ROOT / "outputs/dashboard_data/pne_outcomes.json").read_text(encoding="utf-8"))
    source_rows = payload["tables"]["pne_activity_volume_structure_latest"]
    extracted = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows, indicators = [], []
    for code, threshold, label, english, threshold_note in THRESHOLDS:
        selected = [row for row in source_rows if row["indicator_code"] == code]
        year = max(row["year"] for row in selected)
        for row in concentration(selected, year, threshold):
            region = row.pop("region")
            rows.append(dict(row, metric="high_volume_" + str(code), geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, year=year, extracted_at=extracted))
        indicators.append(dict(id="high_volume_" + str(code), domain="concentration", label="Interventi in centri ad alto volume - " + label, label_en="Surgery in high-volume centres - " + english, unit="%", definition="Quota degli interventi effettuati in strutture con almeno " + str(threshold) + " interventi annui della stessa procedura.", note=threshold_note + " La soglia e applicata al volume annuo dell'intera struttura, poi si aggregano gli interventi per regione di erogazione, non di residenza del paziente. Non misura da sola qualita o successo dell'intervento. I tassi PNE aggiustati per rischio restano nella sezione Esiti PNE. Il protocollo 728 non coincide con la vecchia coorte 103 e le due definizioni non sono intercambiabili.", source="pne_concentration", source_url=SOURCE_URL, numerator="Interventi in strutture oltre la soglia specifica", denominator="Tutti gli interventi della stessa procedura e anno", geographic_level="region", period=[year, year], extracted_at=extracted, validation_status="validated", threshold=threshold, indicator_code=code))
    write_csv_json_pair(pd.DataFrame(rows), ROOT / "data/processed/health_system", "surgical_concentration_observations")
    write_csv_json_pair(pd.DataFrame(indicators), ROOT / "data/processed/health_system", "surgical_concentration_indicators")
    write_json_object(dict(rows=rows, indicators=indicators, sources=[dict(id="pne_concentration", provider="AGENAS PNE 2025", url=SOURCE_URL, extracted_at=extracted, period="2024")]), ROOT / "outputs/dashboard_data/concentration.json")
    print("Surgical concentration observations:", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
