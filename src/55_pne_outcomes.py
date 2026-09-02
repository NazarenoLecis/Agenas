"""
Script: 55_pne_outcomes.py

Esiti ospedalieri PNE AGENAS.

Il modulo scarica gli indicatori di mortalita ospedaliera dall'edizione PNE
online, normalizza struttura/territorio e produce tabelle riusabili dalla
dashboard pubblica.
"""

from datetime import datetime, timezone
import re

import pandas as pd
import requests

from utils_io import write_csv_json_pair, write_json_object
from utils_paths import get_path, ensure_folder


PNE_API = "https://pne.agenas.it/pne"
PNE_SITE = "https://pne.agenas.it"
OUTCOME_TYPE_ID = "d8d6329d-798b-411f-98e0-f25bcd1595a4"
STRUCTURE_DETAIL_TYPE_ID = "a9e2c21b-6ab2-4781-9575-12a9d6c69814"
STRUCTURE_TREND_TYPE_ID = "d5b8188e-3c03-4a46-acff-21bbc2951970"
PANCREAS_OUTCOME_CODE = 727
PANCREAS_RESECTION_VOLUME_CODE = 728
OUTCOME_VOLUME_CODE_MAP = {
    PANCREAS_OUTCOME_CODE: PANCREAS_RESECTION_VOLUME_CODE,
}
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/151.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
    "Referer": "https://pne.agenas.it/ospedaliera/indicatori/727",
}


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def title_text(value):
    text = clean_text(value)
    return text.lower().title() if text else ""


def parse_number(value, sentinel_as_none=False):
    text = clean_text(value)
    if not text or text.lower() in {"nan", "none", "null"} or text == ".":
        return None
    text = text.replace("\u00a0", "").replace(" ", "").replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    if sentinel_as_none and number >= 600:
        return None
    return int(number) if number.is_integer() else number


def round_or_none(value, digits=2):
    number = parse_number(value) if not isinstance(value, (int, float)) else value
    if number is None:
        return None
    return round(float(number), digits)


def fetch_json(session, path, params=None):
    response = session.get(PNE_API + path, params=params or {}, timeout=90)
    response.raise_for_status()
    return response.json()


def content_rows(payload):
    if isinstance(payload, dict):
        return payload.get("content") or []
    if isinstance(payload, list):
        return payload
    return []


def fetch_all_pages(session, path, params=None, size=5000):
    params = dict(params or {})
    params["size"] = size
    rows = []
    page = 0
    while True:
        params["page"] = page
        payload = fetch_json(session, path, params)
        rows.extend(content_rows(payload))
        if not isinstance(payload, dict) or payload.get("last", True):
            break
        page += 1
    return rows


def latest_edition(editions):
    candidates = content_rows(editions)
    online = [
        row for row in candidates
        if clean_text(row.get("stato")).upper() in {"IN_CORSO", "ONLINE"}
    ]
    if not online:
        online = candidates
    online = sorted(online, key=lambda row: parse_number(row.get("descr")) or 0)
    if not online:
        raise RuntimeError("Nessuna edizione PNE trovata")
    return online[-1]


def id_of(row):
    if isinstance(row, dict):
        return row.get("id")
    return None


def nested_id(row, key):
    value = row.get(key) if isinstance(row, dict) else None
    return id_of(value)


def build_location_maps(session, edition_id):
    regions = content_rows(fetch_json(session, "/regioni", {"edizione": edition_id, "unpaged": "true"}))
    provinces = content_rows(fetch_json(session, "/province", {"edizione": edition_id, "unpaged": "true"}))
    municipalities = content_rows(fetch_json(session, "/comuni", {"edizione": edition_id, "unpaged": "true"}))
    structures = content_rows(fetch_json(session, "/strutture", {"edizione": edition_id, "unpaged": "true"}))

    region_by_id = {
        row.get("id"): {
            "region": clean_text(row.get("descr")),
            "region_code": clean_text(row.get("codice")),
        }
        for row in regions
    }
    province_by_id = {}
    for row in provinces:
        region = region_by_id.get(nested_id(row, "regione"), {})
        province_by_id[row.get("id")] = {
            "province": clean_text(row.get("sigla")),
            "province_code": clean_text(row.get("codice")),
            "province_name": title_text(row.get("descr")),
            "region": region.get("region", ""),
            "region_code": region.get("region_code", ""),
        }
    municipality_by_id = {}
    for row in municipalities:
        province = province_by_id.get(nested_id(row, "provincia"), {})
        municipality_by_id[row.get("id")] = {
            "city": title_text(row.get("descr")),
            "province": province.get("province", ""),
            "province_code": province.get("province_code", ""),
            "province_name": province.get("province_name", ""),
            "region": province.get("region", ""),
            "region_code": province.get("region_code", ""),
        }
    structure_by_id = {}
    for row in structures:
        municipality = municipality_by_id.get(nested_id(row, "comune"), {})
        structure_by_id[row.get("id")] = {
            "structure_id": row.get("id"),
            "structure_code": clean_text(row.get("codice")),
            "structure_agenas_code": clean_text(row.get("codAgenas")),
            "structure": clean_text(row.get("descr")),
            "city": municipality.get("city", ""),
            "province": municipality.get("province", ""),
            "province_code": municipality.get("province_code", ""),
            "province_name": municipality.get("province_name", ""),
            "region": municipality.get("region", ""),
            "region_code": municipality.get("region_code", ""),
        }
    return structure_by_id


def mortality_indicators(indicators):
    rows = []
    for row in indicators:
        description = clean_text(row.get("descr"))
        if row.get("type", {}).get("id") != OUTCOME_TYPE_ID:
            continue
        if "mortal" not in description.lower():
            continue
        if "macce" in description.lower():
            continue
        rows.append(row)
    return sorted(rows, key=lambda row: parse_number(row.get("codice")) or 0)


def is_volume_indicator(indicator):
    description = clean_text(indicator.get("descr")).lower()
    if description.startswith("proporzione"):
        return False
    return "volume" in description or "volumi" in description


def volume_indicators(indicators):
    rows = [row for row in indicators if is_volume_indicator(row)]
    return sorted(rows, key=lambda row: parse_number(row.get("codice")) or 0)


def indicator_key(code):
    return f"pne_{code}"


def indicator_source_url(code):
    return f"{PNE_SITE}/ospedaliera/indicatori/{code}"


def protocol_url(code):
    return f"{PNE_SITE}/assets/documentation/protocolli/pro_{code}.pdf"


def rationale_url(code):
    return f"{PNE_SITE}/assets/documentation/razionali/Razionale_ind_{code}.pdf"


def indicator_record(indicator, edition):
    code = int(parse_number(indicator.get("codice")) or 0)
    label = clean_text(indicator.get("descr"))
    return {
        "indicator_key": indicator_key(code),
        "indicator_code": code,
        "indicator_id": indicator.get("id"),
        "indicator_label": label,
        "indicator_short_label": label.replace("Intervento chirurgico di ", "").replace("Intervento chirurgico per ", ""),
        "edition": clean_text(edition.get("descr")),
        "edition_id": edition.get("id"),
        "source_url": indicator_source_url(code),
        "protocol_url": protocol_url(code),
        "rationale_url": rationale_url(code),
        "outcome": "mortalita",
        "measure_note": "Mortalita osservata e aggiustata pubblicata da AGENAS PNE.",
    }


def volume_indicator_record(indicator, edition):
    record = indicator_record(indicator, edition)
    record["outcome"] = "volume_attivita"
    record["measure_note"] = "Volume annuo di ricoveri o interventi pubblicato da AGENAS PNE."
    return record


def is_facility_row(row):
    region = clean_text(row.get("region"))
    structure = clean_text(row.get("structure"))
    if not region or region == "Italia":
        return False
    if not structure or structure.casefold() == "italia":
        return False
    return bool(row.get("structure_id") or row.get("structure_code") or row.get("structure_agenas_code") or structure)


def success_rate(rate):
    number = parse_number(rate)
    if number is None:
        return None
    return round(100 - float(number), 2)


def outcome_row(record, indicator, edition, structure_by_id, volume_latest):
    value = record.get("valore") or {}
    structure_id = nested_id(record, "struttura")
    structure = structure_by_id.get(structure_id, {"structure_id": structure_id})
    indicator_meta = indicator_record(indicator, edition)
    code = indicator_meta["indicator_code"]
    tasso_adj = round_or_none(parse_number(value.get("tasso_adj"), True))
    tasso_grezzo = round_or_none(parse_number(value.get("tasso_grezzo"), True))
    row = {
        **indicator_meta,
        **structure,
        "year": int(parse_number(value.get("anno")) or 0),
        "cases": parse_number(value.get("n")),
        "events": parse_number(value.get("esiti")),
        "national_mean_percent": round_or_none(parse_number(value.get("media"), True)),
        "mortality_raw_percent": tasso_grezzo,
        "mortality_raw_ci_low": round_or_none(parse_number(value.get("inf_grezzo"), True)),
        "mortality_raw_ci_high": round_or_none(parse_number(value.get("sup_grezzo"), True)),
        "mortality_adjusted_percent": tasso_adj,
        "mortality_adjusted_ci_low": round_or_none(parse_number(value.get("inf_adj"), True)),
        "mortality_adjusted_ci_high": round_or_none(parse_number(value.get("sup_adj"), True)),
        "success_rate_raw_percent": success_rate(tasso_grezzo),
        "success_rate_adjusted_percent": success_rate(tasso_adj),
        "adjusted_available": tasso_adj is not None,
        "rr_vs_national": round_or_none(parse_number(value.get("rr_media"), True)),
        "p_vs_national": round_or_none(parse_number(value.get("p_media"), True), 4),
        "previous_comparison_available": parse_number(value.get("c_prec"), True),
        "annual_volume_latest": None,
        "annual_volume_latest_year": None,
    }
    volume_code = OUTCOME_VOLUME_CODE_MAP.get(code)
    if volume_code and (volume_code, structure_id) in volume_latest:
        row.update(volume_latest[(volume_code, structure_id)])
    return row


def volume_trend_rows(records, indicator, edition, structure_by_id):
    meta = indicator_record(indicator, edition)
    rows = []
    for record in records:
        structure_id = nested_id(record, "struttura")
        structure = structure_by_id.get(structure_id, {"structure_id": structure_id})
        values = record.get("valore") or []
        if not isinstance(values, list):
            continue
        for item in values:
            row = {
                **meta,
                **structure,
                "year": int(parse_number(item.get("anno")) or 0),
                "annual_volume": parse_number(item.get("n")),
            }
            if is_facility_row(row):
                rows.append(row)
    return rows


def latest_volume_by_structure(volume_rows):
    out = {}
    for row in volume_rows:
        structure_id = row.get("structure_id")
        indicator_code = row.get("indicator_code")
        year = parse_number(row.get("year")) or 0
        key = (indicator_code, structure_id)
        current = out.get(key)
        if not current or year > current["annual_volume_latest_year"]:
            out[key] = {
                "annual_volume_latest": row.get("annual_volume"),
                "annual_volume_latest_year": year,
            }
    return out


def latest_volume_rows_by_structure(volume_rows):
    latest = {}
    for row in volume_rows:
        key = (row.get("indicator_code"), row.get("structure_id"))
        year = parse_number(row.get("year")) or 0
        current = latest.get(key)
        if not current or year > (parse_number(current.get("year")) or 0):
            latest[key] = row
    return list(latest.values())


def aggregate_volume_by_region_year(volume_rows):
    grouped = {}
    for row in volume_rows:
        indicator_code = row.get("indicator_code")
        year = parse_number(row.get("year"))
        region = row.get("region")
        volume = parse_number(row.get("annual_volume"))
        if not indicator_code or year is None or volume is None:
            continue
        keys = [
            (indicator_code, year, region, row.get("region_code")),
            (indicator_code, year, "Italia", ""),
        ]
        for key in keys:
            item = grouped.setdefault(
                key,
                {
                    "indicator_key": row.get("indicator_key"),
                    "indicator_code": indicator_code,
                    "indicator_label": row.get("indicator_label"),
                    "indicator_short_label": row.get("indicator_short_label"),
                    "edition": row.get("edition"),
                    "year": year,
                    "region": key[2],
                    "region_code": key[3],
                    "annual_volume": 0,
                    "structures": set(),
                },
            )
            item["annual_volume"] += volume
            if row.get("structure_id"):
                item["structures"].add(row.get("structure_id"))
    rows = []
    for item in grouped.values():
        item["structures"] = len(item["structures"])
        rows.append(item)
    return sorted(rows, key=lambda row: (row["indicator_code"], row["year"], row["region"]))


def build_pne_outcomes():
    session = requests.Session()
    session.headers.update(HEADERS)

    edition = latest_edition(fetch_json(session, "/edizioni", {"unpaged": "true"}))
    edition_id = edition.get("id")
    indicators = content_rows(fetch_json(session, "/indicatori", {"edizione": edition_id, "unpaged": "true"}))
    indicators_by_code = {
        int(parse_number(row.get("codice")) or 0): row
        for row in indicators
    }
    structure_by_id = build_location_maps(session, edition_id)

    volume_rows = []
    volume_indicator_rows = []
    for volume_indicator in volume_indicators(indicators):
        records = fetch_all_pages(
            session,
            "/valori/by",
            {
                "edizione": edition_id,
                "indicatore": volume_indicator.get("id"),
                "type": STRUCTURE_TREND_TYPE_ID,
            },
        )
        if not records:
            continue
        volume_indicator_rows.append(volume_indicator_record(volume_indicator, edition))
        volume_rows.extend(volume_trend_rows(records, volume_indicator, edition, structure_by_id))
    volume_latest = latest_volume_by_structure(volume_rows)

    outcome_rows = []
    indicator_rows = []
    for indicator in mortality_indicators(indicators):
        records = fetch_all_pages(
            session,
            "/valori/by",
            {
                "edizione": edition_id,
                "indicatore": indicator.get("id"),
                "type": STRUCTURE_DETAIL_TYPE_ID,
            },
        )
        if not records:
            continue
        indicator_rows.append(indicator_record(indicator, edition))
        for record in records:
            if not nested_id(record, "struttura"):
                continue
            row = outcome_row(record, indicator, edition, structure_by_id, volume_latest)
            if is_facility_row(row):
                outcome_rows.append(row)

    outcomes = pd.DataFrame(outcome_rows)
    outcome_indicators = pd.DataFrame(indicator_rows)
    legacy_volume_trend = pd.DataFrame([
        row for row in volume_rows
        if row.get("indicator_code") == PANCREAS_RESECTION_VOLUME_CODE
    ])
    volume_structure_latest = pd.DataFrame(latest_volume_rows_by_structure(volume_rows))
    volume_region_year = pd.DataFrame(aggregate_volume_by_region_year(volume_rows))
    volume_indicator_table = pd.DataFrame(volume_indicator_rows)
    return outcomes, legacy_volume_trend, outcome_indicators, volume_indicator_table, volume_structure_latest, volume_region_year


def write_outputs(outcomes, volume_trend, outcome_indicators, volume_indicators_table, volume_structure_latest, volume_region_year):
    processed_folder = ensure_folder(get_path("data/processed/pne"))
    output_folder = ensure_folder(get_path("outputs/tables"))
    dashboard_folder = ensure_folder(get_path("outputs/dashboard_data"))
    tables = {
        "pne_hospital_outcomes": outcomes,
        "pne_hospital_outcome_volume_trend": volume_trend,
        "pne_outcome_indicators": outcome_indicators,
        "pne_volume_indicators": volume_indicators_table,
        "pne_activity_volume_structure_latest": volume_structure_latest,
        "pne_activity_volume_region_year": volume_region_year,
    }
    written = {}
    for name, table in tables.items():
        written[name] = {
            "processed": write_csv_json_pair(table, processed_folder, name),
            "output": write_csv_json_pair(table, output_folder, name),
        }
    write_json_object(
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "tables": {name: table.to_dict(orient="records") for name, table in tables.items()},
        },
        dashboard_folder / "pne_outcomes.json",
    )
    return written


def main():
    outcomes, volume_trend, outcome_indicators, volume_indicators_table, volume_structure_latest, volume_region_year = build_pne_outcomes()
    written = write_outputs(outcomes, volume_trend, outcome_indicators, volume_indicators_table, volume_structure_latest, volume_region_year)
    for name, paths in written.items():
        print(name, paths["output"]["csv"])
    print("pne_outcome_rows", len(outcomes))
    print("pne_volume_trend_rows", len(volume_trend))
    print("pne_indicators", len(outcome_indicators))
    print("pne_volume_indicators", len(volume_indicators_table))
    print("pne_volume_structure_latest_rows", len(volume_structure_latest))
    print("pne_volume_region_year_rows", len(volume_region_year))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
