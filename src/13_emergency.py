"""
Script: 13_emergency.py

Modulo iniziale per accessi, triage, tempi ed esiti di emergenza.
"""

import re

import pandas as pd
import requests

from utils_io import write_csv_json_pair
from utils_paths import get_path, ensure_folder


TROVA_STRUTTURE_API = "https://trovastrutture.agenas.it/wp-json/agenas/v1"
TROVA_STRUTTURE_PS_TERM = "Pronto soccorso; Emergenza; Dea"

REGION_CODES = {
    "010": "Piemonte",
    "020": "Valle d'Aosta",
    "030": "Lombardia",
    "041": "P.A. Bolzano",
    "042": "P.A. Trento",
    "050": "Veneto",
    "060": "Friuli-Venezia Giulia",
    "070": "Liguria",
    "080": "Emilia-Romagna",
    "090": "Toscana",
    "100": "Umbria",
    "110": "Marche",
    "120": "Lazio",
    "130": "Abruzzo",
    "140": "Molise",
    "150": "Campania",
    "160": "Puglia",
    "170": "Basilicata",
    "180": "Calabria",
    "190": "Sicilia",
    "200": "Sardegna",
}

REGION_ALIASES = {
    "PIEMONTE": "Piemonte",
    "VALLE D AOSTA": "Valle d'Aosta",
    "LOMBARDIA": "Lombardia",
    "PROVINCIA AUTONOMA BOLZANO": "P.A. Bolzano",
    "BOLZANO": "P.A. Bolzano",
    "PROVINCIA AUTONOMA TRENTO": "P.A. Trento",
    "TRENTO": "P.A. Trento",
    "VENETO": "Veneto",
    "FRIULI VENEZIA GIULIA": "Friuli-Venezia Giulia",
    "LIGURIA": "Liguria",
    "EMILIA ROMAGNA": "Emilia-Romagna",
    "TOSCANA": "Toscana",
    "UMBRIA": "Umbria",
    "MARCHE": "Marche",
    "LAZIO": "Lazio",
    "ABRUZZO": "Abruzzo",
    "MOLISE": "Molise",
    "CAMPANIA": "Campania",
    "PUGLIA": "Puglia",
    "BASILICATA": "Basilicata",
    "CALABRIA": "Calabria",
    "SICILIA": "Sicilia",
    "SARDEGNA": "Sardegna",
}

TRIAGE_LABELS = {
    "bianco": "Codice bianco",
    "verde": "Codice verde",
    "giallo": "Codice giallo",
    "rosso": "Codice rosso",
    "blu": "Codice blu/azzurro",
    "arancione": "Codice arancione",
}


def aggregate_emergency_accesses(df, group_cols, access_col):
    return df.groupby(group_cols, dropna=False)[access_col].sum().reset_index()


def aggregate_emergency_waits(df, group_cols, wait_col):
    return df.groupby(group_cols, dropna=False)[wait_col].mean().reset_index(name="average_time")


def clean_text(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_key(value):
    text = clean_text(value).upper()
    text = text.replace("'", " ")
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_text(value):
    text = clean_text(value)
    return text.lower().title() if text else ""


def canonical_region(name, code=None):
    code_text = clean_text(code).zfill(3)
    if code_text in REGION_CODES:
        return REGION_CODES[code_text]
    return REGION_ALIASES.get(normalize_key(name), title_text(name))


def parse_number(value):
    text = clean_text(value)
    if not text or text.lower() in {"nan", "none", "null"}:
        return None
    text = text.replace("\u00a0", "").replace(" ", "")
    text = re.sub(r"[^0-9,.\-]", "", text)
    if not text:
        return None
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return int(number) if number.is_integer() else number


def parse_hhmm_to_minutes(value):
    text = clean_text(value)
    if not text or ":" not in text:
        return None
    parts = text.split(":")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None


def minutes_to_hhmm(value):
    if value is None:
        return None
    number = float(value)
    if number != number:
        return None
    minutes = int(round(number))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def triage_from_indicator(description):
    key = normalize_key(description)
    for triage in ["BIANCO", "VERDE", "GIALLO", "ROSSO", "AZZURRO", "BLU", "ARANCIONE"]:
        if triage in key:
            return "blu" if triage == "AZZURRO" else triage.lower()
    return None


def fetch_trova_strutture_json(path, params=None):
    response = requests.get(
        TROVA_STRUTTURE_API + path,
        params=params or {},
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()


def fetch_ps_indicator_list():
    return fetch_trova_strutture_json(
        "/api-list-indicatori",
        {"term": TROVA_STRUTTURE_PS_TERM, "lang": "ita"},
    )


def fetch_ps_indicator_rows(indicator_code):
    payload = fetch_trova_strutture_json("/api-data-indicatore", {"term": indicator_code})
    if isinstance(payload, dict):
        return payload.get("data") or []
    return payload if isinstance(payload, list) else []


def ps_structure_key(row):
    code = clean_text(row.get("cod_agenas"))
    if code:
        return str(row.get("anno") or "") + "|" + code + "|" + clean_text(row.get("cod_istituto")).ljust(8, "0")
    institute = clean_text(row.get("cod_istituto"))
    if institute:
        return institute
    return normalize_key(row.get("des_regione")) + "|" + normalize_key(row.get("nome_azienda"))


def ps_common_row(row):
    region = canonical_region(row.get("des_regione"), row.get("cod_regione"))
    return {
        "year": int(parse_number(row.get("anno")) or 0),
        "region": region,
        "region_code": clean_text(row.get("cod_regione")).zfill(3),
        "province_code": clean_text(row.get("cod_provincia")).zfill(3),
        "province_name": title_text(row.get("des_provincia")),
        "municipality": title_text(row.get("comune")),
        "structure_code": clean_text(row.get("cod_agenas")),
        "institute_code": clean_text(row.get("cod_istituto")),
        "structure": title_text(row.get("nome_azienda")),
        "address": title_text(row.get("indirizzo")),
        "latitude": parse_number(row.get("latitudine")),
        "longitude": parse_number(row.get("longitudine")),
    }


def build_ps_wait_times():
    indicators = fetch_ps_indicator_list()
    metadata = {clean_text(row.get("cod_indicatore")): row for row in indicators}
    indicator_rows = {
        code: fetch_ps_indicator_rows(code)
        for code in metadata
    }
    access_map = {
        ps_structure_key(row): parse_number(row.get("valore_ind"))
        for row in indicator_rows.get("4001", [])
    }
    level_map = {
        ps_structure_key(row): clean_text(row.get("valore_ind2")) or clean_text(row.get("valore_ind"))
        for row in indicator_rows.get("4003", [])
    }
    rows = []
    for code, source_rows in indicator_rows.items():
        indicator = metadata.get(code, {})
        if clean_text(indicator.get("des_tipo_indicatore")) != "tempo_medio":
            continue
        triage_code = triage_from_indicator(indicator.get("des_indicatore"))
        for source_row in source_rows:
            minutes = parse_hhmm_to_minutes(source_row.get("valore_ind"))
            if minutes is None:
                continue
            key = ps_structure_key(source_row)
            row = ps_common_row(source_row)
            row.update(
                {
                    "triage_code": triage_code,
                    "triage_label": TRIAGE_LABELS.get(triage_code, title_text(triage_code)),
                    "wait_minutes": minutes,
                    "wait_hhmm": minutes_to_hhmm(minutes),
                    "accesses_total": access_map.get(key),
                    "emergency_level": level_map.get(key),
                    "indicator_code": code,
                    "indicator": clean_text(indicator.get("des_indicatore")),
                    "source_detail": clean_text(indicator.get("fonte")),
                }
            )
            rows.append(row)
    return pd.DataFrame(rows)


def summarize_ps_region_triage(df):
    if df.empty:
        return df
    grouped = df.groupby(["year", "region", "triage_code", "triage_label"], dropna=False)
    out = grouped.agg(
        structures=("structure_code", "nunique"),
        accesses_total=("accesses_total", "sum"),
        mean_wait_minutes=("wait_minutes", "mean"),
        median_wait_minutes=("wait_minutes", "median"),
    ).reset_index()
    out["mean_wait_minutes"] = out["mean_wait_minutes"].round(1)
    out["median_wait_minutes"] = out["median_wait_minutes"].round(1)
    out["mean_wait_hhmm"] = out["mean_wait_minutes"].apply(minutes_to_hhmm)
    out["median_wait_hhmm"] = out["median_wait_minutes"].apply(minutes_to_hhmm)
    return out


def summarize_ps_structures(df):
    if df.empty:
        return df
    base_cols = [
        "year",
        "region",
        "region_code",
        "province_code",
        "province_name",
        "municipality",
        "structure_code",
        "institute_code",
        "structure",
        "address",
        "latitude",
        "longitude",
        "accesses_total",
        "emergency_level",
    ]
    wide = df.pivot_table(
        index=base_cols,
        columns="triage_code",
        values="wait_minutes",
        aggfunc="first",
    ).reset_index()
    wide.columns.name = None
    for triage in ["bianco", "verde", "giallo", "rosso", "blu", "arancione"]:
        if triage in wide.columns:
            wide[f"wait_{triage}_minutes"] = wide[triage]
            wide[f"wait_{triage}_hhmm"] = wide[triage].apply(minutes_to_hhmm)
            wide = wide.drop(columns=[triage])
    wait_cols = [column for column in wide.columns if column.endswith("_minutes")]
    wide["mean_wait_minutes"] = wide[wait_cols].mean(axis=1).round(1)
    wide["mean_wait_hhmm"] = wide["mean_wait_minutes"].apply(minutes_to_hhmm)
    return wide


def build_ps_emergency_outputs():
    df = build_ps_wait_times()
    processed_folder = ensure_folder(get_path("data/processed/emergency"))
    output_folder = ensure_folder(get_path("outputs/tables"))
    tables = {
        "ps_wait_times_by_structure_triage": df,
        "ps_wait_times_by_region_triage": summarize_ps_region_triage(df),
        "ps_structures": summarize_ps_structures(df),
    }
    written = {}
    for name, table in tables.items():
        written[name] = {
            "processed": write_csv_json_pair(table, processed_folder, name),
            "output": write_csv_json_pair(table, output_folder, name),
        }
    return written


def main():
    written = build_ps_emergency_outputs()
    for name, paths in written.items():
        print(name, paths["output"]["csv"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
