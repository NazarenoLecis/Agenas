"""Regional personnel and medical specialties, with distinct source definitions."""

import importlib.util
from pathlib import Path

import pandas as pd

from utils_io import write_csv_json_pair, write_json_object
from utils_sdmx import fetch_official_json, jsonstat_rows

ROOT = Path(__file__).resolve().parents[1]
API = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
spec = importlib.util.spec_from_file_location("denominators", ROOT / "src/61_historical_denominators.py")
denominators = importlib.util.module_from_spec(spec)
spec.loader.exec_module(denominators)


def main():
    rows, indicators, sources = [], [], []
    dataset, meta = fetch_official_json(API + "hlth_rs_prsrg", {"geo": list(denominators.REGIONS), "unit": "P_HTHAB", "sinceTimePeriod": "2000"}, ROOT / "data/raw/health_system/workforce")
    for row in jsonstat_rows(dataset):
        if row["isco08"] != "OC222_322":
            continue
        region = denominators.REGIONS[row["geo"]]
        rows.append(dict(metric="regional_workforce_" + row["isco08"], geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, year=int(row["time"]), value=row["value"] / 100, source_status=row["status"], extracted_at=meta["extracted_at"]))
    physician_data, physician_meta = fetch_official_json(API + "hlth_rs_physreg", {"geo":list(denominators.REGIONS), "unit":"P_HTHAB", "sinceTimePeriod":"2000"}, ROOT / "data/raw/health_system/workforce")
    for row in jsonstat_rows(physician_data):
        region = denominators.REGIONS[row["geo"]]
        rows.append(dict(metric="regional_workforce_OC221", geo=region, territory=region, territory_en="Italy" if region == "Italia" else region, year=int(row["time"]), value=row["value"] / 100, source_status=row["status"], extracted_at=physician_meta["extracted_at"]))
    for code, label, english in [("OC221", "Medici per regione", "Doctors by region"), ("OC222_322", "Infermieri e ostetriche per regione - storico", "Nurses and midwives by region - historical data")]:
        selected = [row for row in rows if row["metric"] == "regional_workforce_" + code]
        source_meta = physician_meta if code == "OC221" else meta
        indicators.append(dict(id="regional_workforce_" + code, domain="regional_workforce", label=label, label_en=english, unit="per 1,000 residents", definition="Personale sanitario dichiarato alla raccolta regionale Eurostat, per 1.000 residenti.", note="La tavola regionale non distingue praticanti, professionalmente attivi e abilitati nello schema dell'API. I medici usano la tavola aggiornata hlth_rs_physreg. Infermieri e ostetriche sono una categoria combinata della tavola storica, diversa dai soli infermieri nazionali e disponibile fino al 2021. Le definizioni e la copertura possono differire; consultare i flag di fonte.", source="hlth_rs_physreg" if code == "OC221" else "hlth_rs_prsrg", source_url=source_meta["url"], numerator=label, denominator="Residenti nello stesso anno", geographic_level="region", period=[min(r["year"] for r in selected), max(r["year"] for r in selected)], extracted_at=source_meta["extracted_at"], validation_status="validated"))
    sources.append(dict(id="hlth_rs_prsrg", provider="Eurostat regional healthcare resources", **meta))
    sources.append(dict(id="hlth_rs_physreg", provider="Eurostat regional physicians", **physician_meta))
    for geo, name, english in [("IT", "Italia", "Italy"), ("DE", "Germania", "Germany"), ("FR", "Francia", "France"), ("ES", "Spagna", "Spain")]:
        dataset, meta = fetch_official_json(API + "hlth_rs_spec", {"geo": geo, "unit": "P_HTHAB", "sinceTimePeriod": "2000"}, ROOT / "data/raw/health_system/workforce")
        labels = dataset["dimension"]["med_spec"]["category"]["label"]
        for row in jsonstat_rows(dataset):
            rows.append(dict(metric="medical_specialty", geo=geo, territory=name, territory_en=english, year=int(row["time"]), value=row["value"] / 100, specialty=row["med_spec"], specialty_label=labels[row["med_spec"]], source_status=row["status"], extracted_at=meta["extracted_at"]))
        sources.append(dict(id="hlth_rs_spec_" + geo, provider="Eurostat healthcare resources", **meta))
        current, current_meta = fetch_official_json(API + "hlth_rs_physcat", {"geo":geo, "unit":"P_HTHAB", "sinceTimePeriod":"2000"}, ROOT / "data/raw/health_system/workforce")
        current_labels = current["dimension"]["med_spec"]["category"]["label"]
        for row in jsonstat_rows(current):
            rows.append(dict(metric="medical_category", geo=geo, territory=name, territory_en=english, year=int(row["time"]), value=row["value"] / 100, specialty=row["med_spec"], specialty_label=current_labels[row["med_spec"]], source_status=row["status"], extracted_at=current_meta["extracted_at"]))
        sources.append(dict(id="hlth_rs_physcat_" + geo, provider="Eurostat physicians by category", **current_meta))
    selected = [row for row in rows if row["metric"] == "medical_specialty"]
    indicators.append(dict(id="medical_specialty", domain="specialty", label="Medici per specializzazione dettagliata - storico", label_en="Doctors by detailed specialty - historical data", unit="per 1,000 residents", definition="Medici della specializzazione selezionata dichiarati alla raccolta Eurostat.", note="Serie storica hlth_rs_spec fino al 2021. Per le categorie generali, compresa medicina generale, usare la tavola aggiornata hlth_rs_physcat. Non sommare i gruppi principali alle specialita che ne sono sottoinsiemi. Le definizioni nazionali possono includere personale attivo o abilitato: questa tavola non sostituisce l'indicatore dei medici praticanti.", source="hlth_rs_spec", source_url=API + "hlth_rs_spec", numerator="Medici della specializzazione selezionata", denominator="Popolazione residente nello stesso anno", geographic_level="country", period=[min(r["year"] for r in selected), max(r["year"] for r in selected)], extracted_at=max(r["extracted_at"] for r in selected), validation_status="validated"))
    selected = [row for row in rows if row["metric"] == "medical_category"]
    indicators.append(dict(id="medical_category", domain="specialty", label="Medici per categoria - medicina generale e specialisti", label_en="Doctors by category - GPs and specialists", unit="per 1,000 residents", definition="Medici per categoria della tavola aggiornata Eurostat hlth_rs_physcat, per 1.000 abitanti.", note="General practitioners identifica la medicina generale. La fonte aggiornata distingue 11 categorie e non tutte le singole specializzazioni. Per il dettaglio clinico e disponibile anche la serie storica hlth_rs_spec fino al 2021. Non sommare gruppi principali e sottoinsiemi; definizioni nazionali e flag di copertura vanno verificati.", source="hlth_rs_physcat", source_url=API + "hlth_rs_physcat", numerator="Medici della categoria selezionata", denominator="Popolazione residente nello stesso anno", geographic_level="country", period=[min(r["year"] for r in selected), max(r["year"] for r in selected)], extracted_at=max(r["extracted_at"] for r in selected), validation_status="validated"))
    write_csv_json_pair(pd.DataFrame(rows), ROOT / "data/processed/health_system", "workforce_detail_observations")
    write_csv_json_pair(pd.DataFrame(indicators), ROOT / "data/processed/health_system", "workforce_detail_indicators")
    write_json_object(dict(rows=rows, indicators=indicators, sources=sources), ROOT / "outputs/dashboard_data/workforce_detail.json")
    print("Workforce detail observations:", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
