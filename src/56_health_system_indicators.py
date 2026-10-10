"""Official international resources, access and avoidable mortality indicators."""

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from utils_io import write_csv_json_pair, write_json_object
from utils_sdmx import fetch_official_json, growth_index, jsonstat_rows, safe_ratio


ROOT = Path(__file__).resolve().parents[1]
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
COUNTRIES = {"IT": ("Italia", "Italy"), "DE": ("Germania", "Germany"), "FR": ("Francia", "France"), "ES": ("Spagna", "Spain"), "EU27_2020": ("Unione europea (27)", "European Union (27)")}
WB_COUNTRIES = {"ITA": "IT", "DEU": "DE", "FRA": "FR", "ESP": "ES"}


def metric(identifier, domain, label, label_en, unit, definition, note, source, denominator, **extra):
    return dict(id=identifier, domain=domain, label=label, label_en=label_en, unit=unit,
                definition=definition, note=note, source=source, denominator=denominator,
                geographic_level="country", validation_status="validated", **extra)


def observation(row, indicator, metadata, **extra):
    geo = row["geo"]
    return dict(metric=indicator, geo=geo, territory=COUNTRIES[geo][0], territory_en=COUNTRIES[geo][1],
                year=int(row["time"]), value=row["value"], source_status=row.get("status", ""),
                extracted_at=metadata["extracted_at"], **extra)


def eurostat_dataset(code, params):
    return fetch_official_json(EUROSTAT + code, dict(lang="EN", sinceTimePeriod="2000", **params), ROOT / "data/raw/health_system/eurostat")


def worldbank_dataset(code):
    url = "https://api.worldbank.org/v2/country/ITA;DEU;FRA;ESP/indicator/" + code
    payload, metadata = fetch_official_json(url, {"format": "json", "per_page": 20000, "date": "2000:2026"}, ROOT / "data/raw/health_system/worldbank")
    return [dict(geo=WB_COUNTRIES[row["countryiso3code"]], time=row["date"], value=row["value"]) for row in payload[1] if row["value"] is not None], metadata


def expenditure_indicators():
    rows, indicators, sources = [], [], []
    definitions = [
        ("SH.XPD.GHED.GD.ZS", "public_gdp", "Spesa sanitaria pubblica / PIL", "Public health expenditure / GDP", "% GDP", "Spesa sanitaria pubblica interna corrente divisa per il PIL.", "Valori nominali; la spesa pubblica non coincide con la spesa sanitaria totale.", "PIL nominale"),
        ("SH.XPD.OOPC.CH.ZS", "out_of_pocket", "Spesa diretta delle famiglie / spesa sanitaria", "Out-of-pocket / health expenditure", "%", "Spesa diretta delle famiglie in percentuale della spesa sanitaria corrente totale.", "Esclude i premi assicurativi; include le compartecipazioni. Non sommare con altre quote che si sovrappongono.", "Spesa sanitaria corrente totale"),
    ]
    for code, identifier, label, en, unit, definition, note, denominator in definitions:
        values, metadata = worldbank_dataset(code)
        sources.append(dict(id=code, provider="WHO GHED / World Bank", **metadata))
        indicators.append(metric(identifier, "expenditure", label, en, unit, definition, note, code, denominator, numerator=definition.split(" divisa")[0]))
        rows.extend(observation(row, identifier, metadata) for row in values)
    ppp, metadata = worldbank_dataset("SH.XPD.GHED.PP.CD")
    shares, age_meta = worldbank_dataset("SP.POP.65UP.TO.ZS")
    age = {(row["geo"], row["time"]): row["value"] for row in shares}
    sources.extend([dict(id="SH.XPD.GHED.PP.CD", provider="WHO GHED / World Bank", **metadata), dict(id="SP.POP.65UP.TO.ZS", provider="World Bank population estimates", **age_meta)])
    normalized = []
    for row in ppp:
        value = safe_ratio(row["value"], age.get((row["geo"], row["time"])), 100)
        if value is not None:
            normalized.append(observation(dict(row, value=value), "public_ppp_over65", metadata, numerator_per_capita=row["value"], population_over65_percent=age[(row["geo"], row["time"])], denominator_year=int(row["time"])))
    note = "Dollari internazionali PPP correnti, non a prezzi costanti. La spesa pubblica complessiva e rapportata agli over 65 dello stesso anno: non e la spesa effettivamente destinata agli anziani."
    indicators.extend([
        metric("public_ppp_over65", "expenditure", "Spesa pubblica PPP per residente 65+", "Public expenditure PPP per resident aged 65+", "current international $ / 65+ resident", "Spesa pubblica complessiva PPP divisa per il numero di residenti di almeno 65 anni.", note, "SH.XPD.GHED.PP.CD", "Residenti 65+ nello stesso anno", numerator="Spesa sanitaria pubblica interna totale PPP"),
        metric("public_ppp_over65_index", "expenditure", "Spesa pubblica PPP per 65+ - indice 2000 = 100", "Public expenditure PPP per 65+ - 2000 = 100", "2000 = 100", "Indice della serie normalizzata agli over 65, rispetto al valore osservato nel 2000.", note + " L'indice misura crescita a PPP correnti; non crescita reale.", "SH.XPD.GHED.PP.CD", "Valore della stessa serie nel 2000", numerator="Spesa sanitaria pubblica PPP per residente 65+"),
    ])
    rows.extend(normalized)
    rows.extend(dict(row, metric="public_ppp_over65_index") for row in growth_index(normalized) if row["value"] is not None)
    for geo in COUNTRIES:
        payload, meta = eurostat_dataset("hlth_sha11_hf", {"geo": geo, "icha11_hf": "HF1", "unit": "EUR_HAB_KP15"})
        rows.extend(observation(row, "compulsory_real_per_capita", meta) for row in jsonstat_rows(payload))
        sources.append(dict(id="hlth_sha11_hf_" + geo, provider="Eurostat SHA 2011", **meta))
    indicators.append(metric("compulsory_real_per_capita", "expenditure", "Spesa dei regimi pubblici e obbligatori - euro reali per abitante", "Government and compulsory schemes - real euro per inhabitant", "2015 EUR / resident", "Spesa corrente dei regimi pubblici e contributivi obbligatori per abitante, a prezzi 2015.", "HF1 comprende anche assicurazioni obbligatorie: non equivale alla sola spesa pubblica WHO. Non confondere euro reali con PPP correnti.", "hlth_sha11_hf", "Popolazione residente nello stesso anno", numerator="Spesa HF1 a prezzi 2015"))
    return rows, indicators, sources


def composition_indicators():
    rows, sources = [], []
    for geo in COUNTRIES:
        payload, meta = eurostat_dataset("hlth_sha11_hchf", {"geo": geo, "unit": "MIO_EUR"})
        for row in jsonstat_rows(payload):
            if row["icha11_hf"] not in {"HF1", "HF2", "HF3", "HF4", "HF_UNK", "TOT_HF"}:
                continue
            rows.append(observation(row, "financing_composition", meta, function=row["icha11_hc"], function_label=payload["dimension"]["icha11_hc"]["category"]["label"][row["icha11_hc"]], financing=row["icha11_hf"]))
        sources.append(dict(id="hlth_sha11_hchf_" + geo, provider="Eurostat SHA 2011", **meta))
    definition = metric("financing_composition", "expenditure", "Finanziamento sanitario per tipo di assistenza", "Healthcare financing by function", "million current EUR", "Spesa corrente per funzione sanitaria e regime di finanziamento SHA 2011.", "HF1: regimi pubblici e obbligatori; HF2: finanziamento volontario; HF3: pagamenti diretti delle famiglie. Sono regimi di finanziamento, non natura pubblica o privata della struttura. I totali e i sottoinsiemi non si sommano.", "hlth_sha11_hchf", "Nessuno (importi); totale della stessa funzione per le quote", numerator="Spesa corrente per funzione e regime")
    return rows, [definition], sources


def workforce_indicators():
    rows, indicators, sources = [], [], []
    for geo in COUNTRIES:
        payload, meta = eurostat_dataset("hlth_rs_prs2", {"geo": geo, "unit": "P_HTHAB"})
        for row in jsonstat_rows(payload):
            if row["med_spec"] not in {"PHYS", "NRS"} or row["wstatus"] not in {"PRACT", "PACT", "LIC"}:
                continue
            rows.append(observation(dict(row, value=row["value"] / 100), "workforce_" + row["med_spec"] + "_" + row["wstatus"], meta, profession=row["med_spec"], work_status=row["wstatus"]))
        sources.append(dict(id="hlth_rs_prs2_" + geo, provider="Eurostat / OECD / WHO joint collection", **meta))
    for profession, it, en in [("PHYS", "Medici", "Doctors"), ("NRS", "Infermieri", "Nurses")]:
        for status, label, english in [("PRACT", "praticanti", "practising"), ("PACT", "professionalmente attivi", "professionally active"), ("LIC", "abilitati", "licensed")]:
            indicators.append(metric("workforce_" + profession + "_" + status, "workforce", it + " " + label + " per 1.000 abitanti", en + " " + english + " per 1,000 residents", "per 1,000 residents", "Professionisti della categoria e stato di attivita selezionati, per 1.000 abitanti.", "Praticanti: assistenza diretta ai pazienti. Attivi: include ruoli amministrativi e di ricerca. Abilitati: include chi non esercita. Non sostituire una definizione con un'altra; leggere i flag di rottura di serie e copertura.", "hlth_rs_prs2", "Popolazione residente nello stesso anno", numerator=it + " " + label, profession=profession, work_status=status))
    return rows, indicators, sources


def access_indicators():
    rows, sources = [], []
    for geo in COUNTRIES:
        payload, meta = eurostat_dataset("hlth_silc_08", {"geo": geo, "age": "Y_GE16", "sex": "T"})
        rows.extend(observation(row, "unmet_medical_needs", meta, reason=row["reason"], reason_label=payload["dimension"]["reason"]["category"]["label"][row["reason"]], income=row["quant_inc"]) for row in jsonstat_rows(payload) if row["reason"] != "NUMT_ND")
        sources.append(dict(id="hlth_silc_08_" + geo, provider="Eurostat EU-SILC", **meta))
    definition = metric("unmet_medical_needs", "access", "Bisogni di cure mediche non soddisfatti", "Unmet needs for medical examination or treatment", "% population aged 16+", "Persone di almeno 16 anni che dichiarano un bisogno di visita o trattamento medico non soddisfatto nei 12 mesi precedenti.", "Indagine EU-SILC, non conteggio delle prestazioni. La voce combinata costo/distanza/attesa non si somma alle singole motivazioni. I quintili di reddito sono definiti in ciascun paese. Non coincide automaticamente con la rinuncia ISTAT a visite ed esami.", "hlth_silc_08", "Popolazione 16+ del quintile selezionato", numerator="Persone con bisogno medico non soddisfatto")
    return rows, [definition], sources


def avoidable_mortality_indicators():
    rows, sources = [], []
    for geo in COUNTRIES:
        payload, meta = eurostat_dataset("hlth_cd_apr", {"geo": geo, "sex": "T", "unit": "RT", "icd10": "TOTAL"})
        for row in jsonstat_rows(payload):
            if row["mortalit"] in {"TRT", "PRVT"}:
                rows.append(observation(row, "avoidable_" + row["mortalit"], meta))
        sources.append(dict(id="hlth_cd_apr_" + geo, provider="Eurostat causes of death", **meta))
    indicators = [metric("avoidable_" + code, "quality", it, en, "age-standardised deaths / 100,000", "Tasso di mortalita evitabile prima dei 75 anni, standardizzato per eta sulla popolazione europea standard 2013.", "Trattabile: evitabile con cure tempestive ed efficaci; prevenibile: evitabile con prevenzione primaria. Lista OECD/Eurostat; alcune cause sono ripartite tra le due categorie. Non e mortalita post-intervento o una classifica diretta degli ospedali.", "hlth_cd_apr", "Popolazione europea standard 2013, eta inferiori a 75 anni", numerator="Decessi per cause " + it.lower()) for code, it, en in [("TRT", "Mortalita trattabile", "Treatable mortality"), ("PRVT", "Mortalita prevenibile", "Preventable mortality")]]
    return rows, indicators, sources


def validate_rows(rows, indicators):
    identifiers = {item["id"] for item in indicators}
    seen = set()
    for row in rows:
        assert row["metric"] in identifiers, row
        assert row["value"] is not None and row["value"] >= 0, row
        key = tuple(row.get(field) for field in ("metric", "geo", "year", "function", "financing", "reason", "income"))
        if key in seen:
            raise ValueError("Duplicate observation: " + str(key))
        seen.add(key)


def main():
    rows, indicators, sources = [], [], []
    for build in [expenditure_indicators, composition_indicators, workforce_indicators, access_indicators, avoidable_mortality_indicators]:
        new_rows, new_indicators, new_sources = build()
        rows.extend(new_rows)
        indicators.extend(new_indicators)
        sources.extend(new_sources)
        print(build.__name__, len(new_rows), flush=True)
    validate_rows(rows, indicators)
    for item in indicators:
        selected = [row for row in rows if row["metric"] == item["id"]]
        item["period"] = [min(row["year"] for row in selected), max(row["year"] for row in selected)] if selected else []
        item["extracted_at"] = max((row["extracted_at"] for row in selected), default=None)
        item["source_url"] = next((source["url"] for source in sources if source["id"].startswith(item["source"])), "https://data.worldbank.org/indicator/" + item["source"])
        if not selected:
            item["validation_status"] = "no_observations"
    folder = ROOT / "data/processed/health_system"
    write_csv_json_pair(pd.DataFrame(rows), folder, "health_system_observations")
    write_csv_json_pair(pd.DataFrame(indicators), folder, "health_system_indicators")
    write_csv_json_pair(pd.DataFrame(sources), folder, "health_system_sources")
    payload = dict(meta=dict(generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), version="health-system-v1"), rows=rows, indicators=indicators, sources=sources)
    write_json_object(payload, ROOT / "outputs/dashboard_data/health_system.json")
    print("Validated observations:", len(rows), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
