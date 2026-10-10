"""Regional community services and electronic health record official indicators."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pymupdf

from utils_download import fetch_official_bytes
from utils_io import write_csv_json_pair, write_json_object
from utils_sdmx import fetch_official_json

ROOT = Path(__file__).resolve().parents[1]
DM77_URL = "https://www.agenas.gov.it/images/Report_Nazionale_DM77_II_semestre_2025_-_080426.pdf"
FSE_API = "https://monitopen.fse.salute.gov.it/api-rest/v1/"


def clean_region(value):
    value = (value or "").strip()
    if value == "FRIULI-VENEZIA GIULI":
        value = "FRIULI-VENEZIA GIULIA"
    value = value.replace("Friuli Venezia Giulia", "Friuli-Venezia Giulia")
    if value.startswith("P.A."):
        return "P.A. " + value[4:].strip().title()
    aliases = {"FRIULI-VENEZIA GIULIA": "Friuli-Venezia Giulia", "EMILIA-ROMAGNA": "Emilia-Romagna", "VALLE D'AOSTA": "Valle d'Aosta"}
    return aliases.get(value.upper(), value.title())


def integer_cell(value):
    text = (value or "").strip().replace(".", "").replace(" ", "")
    return int(text) if text.isdigit() else None


def report_table(document, title):
    for page in document:
        if title in page.get_text():
            for table in page.find_tables().tables:
                rows = table.extract()
                if len(rows) >= 22:
                    return rows
    raise ValueError("Official table not found: " + title)


def community_rows(document, extracted_at):
    table = report_table(document, "Tabella 11.")
    rows = []
    columns = [("community_planned", 1), ("community_any_service", 2), ("community_full", 7)]
    for cells in table:
        if len(cells) < 8 or integer_cell(cells[1]) is None:
            continue
        region = clean_region(cells[0])
        for identifier, column in columns:
            rows.append(dict(metric=identifier, geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, year=2025, period="2025-12-31", value=integer_cell(cells[column]), extracted_at=extracted_at, numerator=integer_cell(cells[column]), denominator=None))
    for identifier, _ in columns:
        selected = [r for r in rows if r["metric"] == identifier]
        national = next(r["value"] for r in selected if r["geo"] == "Italia")
        assert len(selected) == 22 and sum(r["value"] for r in selected if r["geo"] != "Italia") == national
    return rows


def community_indicators():
    extracted_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    raw = fetch_official_bytes(DM77_URL)
    if not raw.startswith(b"%PDF"):
        raise ValueError("Community source returned HTML instead of PDF")
    path = ROOT / "data/raw/health_system/dm77_2025.pdf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    with pymupdf.open(stream=raw, filetype="pdf") as document:
        rows = community_rows(document, extracted_at)
        hospital_table = report_table(document, "Tabella 16.")
        for cells in hospital_table:
            if len(cells) >= 9 and integer_cell(cells[2]) is not None:
                region = clean_region(cells[0])
                for identifier, value in [("community_hospital_active", integer_cell(cells[5]) + integer_cell(cells[7])), ("community_hospital_beds", integer_cell(cells[6]) + integer_cell(cells[8]))]:
                    rows.append(dict(metric=identifier, geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, year=2025, period="2025-12-31", value=value, extracted_at=extracted_at))
    definitions = [
        ("community_planned", "Case della Comunita programmate", "Planned community health centres", "number", "Case della Comunita nella programmazione regionale CIS ed extra CIS."),
        ("community_any_service", "Case della Comunita con almeno un servizio", "Community health centres with at least one service", "number", "Strutture assimilabili a CdC con almeno un servizio attivo."),
        ("community_full", "Case della Comunita con tutti i servizi obbligatori", "Community health centres with all mandatory services", "number", "Tutti i servizi obbligatori attivi, inclusa presenza medica e infermieristica secondo DM 77."),
        ("community_hospital_active", "Ospedali di Comunita attivi", "Active community hospitals", "number", "Ospedali di Comunita dichiarati attivi, CIS ed extra CIS."),
        ("community_hospital_beds", "Posti letto attivi negli Ospedali di Comunita", "Active beds in community hospitals", "beds", "Posti letto dichiarati attivi negli OdC, CIS ed extra CIS."),
    ]
    note = "Situazione al 31 dicembre 2025, rapporto aggiornato l'8 aprile 2026. Attivita dichiarata e validata dalle Regioni: un servizio attivo non implica piena operativita. La programmazione CIS ed extra CIS differisce dalla sola dotazione PNRR e dalle anagrafiche ReGiS."
    indicators = [dict(id=identifier, domain="community", label=label, label_en=english, unit=unit, definition=definition, note=note, source="dm77_2025", source_url=DM77_URL, numerator=definition, denominator="Nessuno (conteggio delle strutture o dei posti letto)", geographic_level="region", period=[2025, 2025], extracted_at=extracted_at, validation_status="validated") for identifier, label, english, unit, definition in definitions]
    source = dict(id="dm77_2025", provider="AGENAS", url=DM77_URL, extracted_at=extracted_at, period="2025-12-31", bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    return rows, indicators, [source]


def lea_sufficient(scores):
    return all(value is not None and value >= 60 for value in scores)


def fse_indicators():
    rows, indicators, sources = [], [], []
    definitions = [
        ("IU1.3", "fse_citizen_use", "FSE - accesso dei cittadini negli ultimi 90 giorni", "EHR - citizen access in the last 90 days", "Assistiti con almeno un documento negli stessi 90 giorni"),
        ("IU1.1", "fse_consent", "FSE - consenso alla consultazione", "EHR - consent to consultation", "Totale degli assistiti regionali"),
        ("2", "fse_gp_upload", "FSE - alimentazione da medici di famiglia e pediatri", "EHR - uploads by GPs and paediatricians", "MMG e PLS titolari"),
        ("IU3.3", "fse_specialist_enabled", "FSE - specialisti abilitati", "EHR - enabled specialist doctors", "Specialisti dipendenti delle aziende sanitarie pubbliche"),
    ]
    for code, identifier, label, english, denominator in definitions:
        payload, meta = fetch_official_json(FSE_API + "kpi/usage/" + code, {}, ROOT / "data/raw/health_system/fse")
        year = int(re.search(r"20\d{2}", payload["referenceDate"])[0])
        for item in payload["data"]:
            region = "Italia" if item["id"] == "ALL" else clean_region(item["description"])
            if item.get("value") is not None:
                if item.get("denominator") and item.get("numerator") is not None:
                    assert abs(100 * item["numerator"] / item["denominator"] - item["value"]) < 0.11
                rows.append(dict(metric=identifier, geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, region_code=item["id"], year=year, period=payload["referenceDate"], value=item["value"], numerator=item.get("numerator"), denominator=item.get("denominator"), extracted_at=meta["extracted_at"]))
        indicators.append(dict(id=identifier, domain="digital", label=label, label_en=english, unit="%", definition=payload["info"], note="Ogni indicatore ha un periodo e una popolazione di riferimento propri. L'abilitazione non misura l'uso effettivo; l'alimentazione include l'invio della ricetta dematerializzata. Consenso e accessi non dimostrano interoperabilita effettiva o completezza dei documenti.", source="fse_" + code, source_url=meta["url"], numerator=payload["description"], denominator=denominator, geographic_level="region", period=[year, year], reference_period=payload["referenceDate"], extracted_at=meta["extracted_at"], validation_status="validated"))
        sources.append(dict(id="fse_" + code, provider="Ministero della Salute / DTD - FSE", **meta))
    periods, _ = fetch_official_json(FSE_API + "config/periods", {}, ROOT / "data/raw/health_system/fse")
    regions, _ = fetch_official_json(FSE_API + "config/regions", {}, ROOT / "data/raw/health_system/fse")
    for period in periods["items"]:
        for region in regions["items"]:
            params = dict(periodId=period["id"], typeId="0", documentId="0", regionId=region["id"])
            payload, meta = fetch_official_json(FSE_API + "kpi/documents", params, ROOT / "data/raw/health_system/fse")
            total = next((item for item in payload["data"] if item["id"] == "0"), None)
            if not total:
                continue
            name = clean_region(region["description"])
            rows.append(dict(metric="fse_document_availability", geo=name, territory=name, territory_en=name, region_code=region["id"], year=int(period["id"][:4]), period=period["id"], value=total["value"], numerator=total["numerator"], denominator=total["denominator"], available_documents=total.get("detail", []), source_note=payload.get("subtitle"), extracted_at=meta["extracted_at"]))
            sources.append(dict(id="fse_documents_" + region["id"] + "_" + period["id"], provider="Ministero della Salute / DTD - FSE", **meta))
    indicators.append(dict(id="fse_document_availability", domain="digital", label="FSE - tipologie di documenti disponibili", label_en="EHR - available document types", unit="% document types", definition="Tipologie documentali gia disciplinate dichiarate disponibili nel FSE regionale, sul totale della categoria previsto dall'API.", note="Disponibilita della tipologia di documento, non percentuale dei referti effettivamente caricati: la copertura tra aziende e strutture puo differire. Per Abruzzo, Liguria e Puglia a marzo 2026 la fonte riutilizza dicembre 2025. Non misura completezza clinica o interoperabilita effettiva.", source="fse_documents", source_url=FSE_API + "kpi/documents", numerator="Tipologie disponibili", denominator="Tipologie gia disciplinate nella categoria della fonte (20)", geographic_level="region", period=[2025, 2026], validation_status="validated", extracted_at=max(row["extracted_at"] for row in rows)))
    return rows, indicators, sources


def main():
    rows, indicators, sources = community_indicators()
    fse_rows, fse_definitions, fse_sources = fse_indicators()
    rows.extend(fse_rows)
    indicators.extend(fse_definitions)
    sources.extend(fse_sources)
    payload = dict(meta=dict(generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds")), rows=rows, indicators=indicators, sources=sources, gaps=[])
    for name, values in [("national_services_observations", rows), ("national_services_indicators", indicators), ("national_services_sources", sources)]:
        write_csv_json_pair(pd.DataFrame(values), ROOT / "data/processed/health_system", name)
    write_json_object(payload, ROOT / "outputs/dashboard_data/national_services.json")
    print("Validated national service observations:", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
