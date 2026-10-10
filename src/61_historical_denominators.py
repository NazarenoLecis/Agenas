"""Same-year regional population and GDP for historical healthcare rates."""

import csv
import io
import zipfile
from pathlib import Path

import pandas as pd

from utils_download import fetch_official_bytes
from utils_io import write_csv_json_pair, write_json_object
from utils_sdmx import fetch_official_json, jsonstat_rows

ROOT = Path(__file__).resolve().parents[1]
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
REGIONS = {"ITC1": "Piemonte", "ITC2": "Valle d'Aosta", "ITC3": "Liguria", "ITC4": "Lombardia", "ITH1": "P.A. Bolzano", "ITH2": "P.A. Trento", "ITH3": "Veneto", "ITH4": "Friuli-Venezia Giulia", "ITH5": "Emilia-Romagna", "ITI1": "Toscana", "ITI2": "Umbria", "ITI3": "Marche", "ITI4": "Lazio", "ITF1": "Abruzzo", "ITF2": "Molise", "ITF3": "Campania", "ITF4": "Puglia", "ITF5": "Basilicata", "ITF6": "Calabria", "ITG1": "Sicilia", "ITG2": "Sardegna", "IT": "Italia"}


def complete_sum(values):
    return sum(values) if all(value is not None for value in values) else None


def age_bucket(values, minimum):
    start = [values.get("Y" + str(age) + "-" + str(age + 4)) for age in range(minimum, 85, 5)]
    last = values.get("Y_GE85")
    if last is None:
        last = complete_sum([values.get("Y85-89"), values.get("Y_GE90")])
    return complete_sum(start + [last])


def population_history(payload):
    grouped = {}
    for row in jsonstat_rows(payload):
        key = (row["geo"], int(row["time"]))
        grouped.setdefault(key, {}).setdefault(row["sex"], {})[row["age"]] = row["value"]
    result = []
    for (geo, year), sexes in grouped.items():
        values = sexes.get("T", {})
        if values.get("TOTAL") is None:
            continue
        female = sexes.get("F", {})
        result.append(dict(region=REGIONS[geo], nuts2=geo, year=year, population_total=values["TOTAL"], population_0=None, population_0_4=values.get("Y_LT5"), population_0_14=complete_sum([values.get("Y_LT5"), values.get("Y5-9"), values.get("Y10-14")]), population_65_plus=age_bucket(values, 65), population_75_plus=age_bucket(values, 75), population_80_plus=age_bucket(values, 80), women_15_49=complete_sum([female.get("Y" + str(age) + "-" + str(age + 4)) for age in range(15, 50, 5)]), source="Eurostat demo_r_pjangrp3", population_reference_date=str(year) + "-01-01"))
    return result


def main():
    raw, population_meta = fetch_official_json(API + "demo_r_pjangrp3", {"geo": list(REGIONS), "sex": ["T", "F"], "unit": "NR", "sinceTimePeriod": "2010"}, ROOT / "data/raw/health_system/eurostat")
    populations = population_history(raw)
    gdp_payload, gdp_meta = fetch_official_json(API + "nama_10r_2gdp", {"geo": list(REGIONS), "unit": "MIO_EUR", "sinceTimePeriod": "2010"}, ROOT / "data/raw/health_system/eurostat")
    gdp = [dict(region=REGIONS[row["geo"]], year=int(row["time"]), gdp_eur=row["value"] * 1000000, source="Eurostat nama_10r_2gdp") for row in jsonstat_rows(gdp_payload)]
    # Single-age ISTAT data supply the newborn denominator used by neonatology.
    for year in [2022, 2023, 2024]:
        url = "https://demo.istat.it/data/posas/POSAS_" + str(year) + "_it_Regioni.zip"
        archive = zipfile.ZipFile(io.BytesIO(fetch_official_bytes(url)))
        text = archive.read(archive.namelist()[0]).decode("utf-8-sig")
        records = csv.DictReader(io.StringIO("\n".join(text.splitlines()[1:])), delimiter=";")
        newborns = {row["Regione"]: int(row["Totale"]) for row in records if list(row.values())[2] == "0"}
        for row in populations:
            if row["year"] == year:
                row["population_0"] = newborns.get(row["region"])
                if row["region"] == "Italia":
                    row["population_0"] = sum(newborns.values())
    for name, rows in [("regional_population_history", populations), ("regional_gdp_history", gdp)]:
        write_csv_json_pair(pd.DataFrame(rows), ROOT / "data/processed/health_system", name)
    write_json_object(dict(population=populations, gdp=gdp, sources=[dict(id="historical_population", **population_meta), dict(id="historical_gdp", **gdp_meta)]), ROOT / "outputs/dashboard_data/historical_denominators.json")
    print("Population/GDP observations:", len(populations), len(gdp))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
