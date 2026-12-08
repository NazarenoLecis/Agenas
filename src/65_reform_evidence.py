"""Build the observed series for 'Riforma della sanità' (2026-12-08 edition).

Consumes the validated output of modules 56, 58 and 63 and three subsequent
official publications. Requires Poppler's pdftotext and Python 3.10+.
"""
import argparse
import csv
import hashlib
import json
import re
import subprocess
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "riforma-sanitaria-evidenze-v1"
REPORTS = {
    "report": ("https://www.agenas.gov.it/images/BALDUCCI_MATERIALI/report_dm77_2026.pdf",
               "b06152c8a09cf7a9ddf710a72e5c4d25e116a1045cf2e5474e500540695e3edc",
               "DM 77/2022, I semestre 2026, tabelle 1, 7, 8, 11 e figura 19"),
    "attese": ("https://www.agenas.gov.it/images/2026/Bollettino_LA_numero_1.pdf",
               "ff0ad8ae6df6630d2bbc79cddeeeb3875159cc0569e2c936cfb4c3227aeb4022",
               "PNLA, Bollettino 1, pp. 2, 5–6, gennaio-settembre 2025 e 2026"),
    "pne": ("https://pne.agenas.it/assets/documentation/report/agenas_pne_report_2026.pdf",
            "c121fe74be9f93d5bb2def78e063a7282868111c1888a83373c6b01683804fde",
            "PNE 2026, figura 22, chirurgia del tumore maligno della mammella"),
}
METRICS = {"planned": "community_planned", "any": "community_any_service",
           "full": "community_full", "hospitals": "community_hospital_active",
           "beds": "community_hospital_beds"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def pdf_text(key, folder):
    url, digest, _ = REPORTS[key]
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / (key + ".pdf")
    if not file.exists():
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read()
        require(hashlib.sha256(data).hexdigest() == digest, f"Review changed source: {url}")
        file.write_bytes(data)
    require(hashlib.sha256(file.read_bytes()).hexdigest() == digest, f"Review {file}")
    return subprocess.check_output(["pdftotext", "-layout", str(file), "-"], encoding="utf-8").split("\f")


def table(pages, page, start, end, size):
    # The report consists of two printed pages per PDF page. Keep column boundaries.
    rows = {}
    pattern = r"([^0-9]+?)" + r"( [\d.]+%?)" * size
    for line in pages[page - 1].splitlines():
        raw = " ".join(line[start:end].split()).replace("’", "'").replace("PA ", "P.A. ")
        match = re.fullmatch(pattern, raw)
        if match:
            name = match[1]
            require(name not in rows, f"Duplicate row on PDF page {page}: {name}")
            rows[name] = [int(x.replace(".", "").strip(" %")) for x in match.groups()[1:]]
    require(len(rows) == 22 and "Italia" in rows, f"Unexpected layout on PDF page {page}")
    return rows


def regional(pages, base):
    clinics = table(pages, 10, 0, 143, 5)
    beds = table(pages, 21, 146, None, 3)
    services = table(pages, 24, 0, 142, 7)
    palliative = table(pages, 27, 0, 142, 3)
    prior = {}
    for r in base["rows"]:
        if r["year"] != 2025 or r["metric"] not in METRICS.values():
            continue
        row = prior.setdefault(r["geo"], {})
        require(r["metric"] not in row, "Duplicate 2025 observation")
        row[r["metric"]] = r["value"]
    require(prior.keys() == clinics.keys() == beds.keys() == services.keys() == palliative.keys(),
            "Region names differ between tables")
    result = []
    for geo, values in services.items():
        planned, any_service, full, _, _, _, hospitals = values
        require(clinics[geo][:3] == values[:3] and 0 <= full <= any_service <= planned,
                f"Check tables 1 and 8 for {geo}")
        require(sum(beds[geo][:2]) == beds[geo][2], f"Bed mismatch: {geo}")
        population, units, standard = palliative[geo]
        if geo != "Italia":
            require(round(min(100, units * 1e7 / population)) == standard, f"Check standard: {geo}")
        result.append(dict(geo=geo, planned=planned, any=any_service, full=full,
                           hospitals=hospitals, beds=beds[geo][2], palliative=units, standard=standard,
                           prior={k: prior[geo][v] for k, v in METRICS.items()}))
    italy = next(x for x in result if x["geo"] == "Italia")
    regions = [x for x in result if x["geo"] != "Italia"]
    for field in [*METRICS, "palliative"]:
        require(sum(r[field] for r in regions) == italy[field], f"National total: {field}")
    for field in METRICS:
        require(sum(r["prior"][field] for r in regions) == italy["prior"][field], field)
    # National attainment is an unweighted mean of capped regional percentages.
    require(round(sum(r["standard"] for r in regions) / len(regions)) == italy["standard"], "Table 11")
    return result


def build(health, inputs):
    base = json.loads(health.read_text(encoding="utf-8"))
    report, waiting, pne = (pdf_text(key, inputs) for key in REPORTS)
    communities = regional(report, base)
    # Verified labels from figures. Digests above pin the layout and the source edition.
    home = {2019: 640969, 2020: 645898, 2021: 663729, 2022: 839483,
            2023: 1175351, 2024: 1546443, 2025: 1625785}
    require(all(f"{n:,}".replace(",", ".") in report[25] for n in home.values()), "Figure 19")
    waiting_rates = {"first": {2025: 76.9, 2026: 78.6}, "diagnostics": {2025: 83.3, 2026: 85.0}}
    for series in waiting_rates.values():
        require(all(f"{v:.1f}%".replace(".", ",") in waiting[4] for v in series.values()), "PNLA p. 5")
    require("89% (era 85% nel 2024 e 76% nel 2019)" in " ".join(pne[16].split()), "PNE figure 22")
    concentration = {2019: 76, 2024: 85, 2025: 89}
    prior_share = [r for r in base["rows"] if r["metric"] == "high_volume_107"
                   and r["year"] == 2024 and r["geo"] == "Italia"]
    require(len(prior_share) == 1 and round(prior_share[0]["value"]) == concentration[2024],
            "2024 surgical volume differs from module 63")
    nurses = {r["year"]: round(r["value"], 4) for r in base["rows"]
              if r["geo"] == "IT" and r["metric"] == "workforce_NRS_PRACT" and 2022 <= r["year"] <= 2024}
    require(nurses == {2022: 6.8106, 2023: 6.8269, 2024: 6.916}, "Review Eurostat revisions")
    sources = {k: {"url": url, "sha256": sha, "reference": ref} for k, (url, sha, ref) in REPORTS.items()}
    for key, metric in [("prior", "community_full"), ("nurses", "workforce_NRS_PRACT")]:
        ind = next(x for x in base["indicators"] if x["id"] == metric)
        sources[key] = {"url": ind["source_url"], "reference": ind["source"]}
    return dict(version="2026-12-08", period="2026-06-30", priorPeriod="2025-12-31",
                community=communities, home65=home, nurses=nurses, waiting=waiting_rates,
                breast150=concentration, sources=sources)


def export(payload, dest):
    dest.mkdir(parents=True, exist_ok=True)
    (dest / f"{NAME}.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (dest / f"{NAME}.csv").open("w", newline="", encoding="utf-8-sig") as file:
        out = csv.writer(file, delimiter=";", lineterminator="\n")
        out.writerow(["indicatore", "territorio", "periodo", "valore", "unita", "fonte"])
        def emit(key, region, period, number, unit, source):
            out.writerow([key, region, period, str(number).replace(".", ","), unit, payload["sources"][source]["url"]])
        for r in payload["community"]:
            for key, metric in METRICS.items():
                unit = "posti letto" if key == "beds" else "strutture"
                emit(metric, r["geo"], payload["priorPeriod"], r["prior"][key], unit, "prior")
                emit(metric, r["geo"], payload["period"], r[key], unit, "report")
            emit("ucp_dom", r["geo"], payload["period"], r["palliative"], "unità", "report")
            emit("ucp_dom_standard", r["geo"], payload["period"], r["standard"], "% dello standard", "report")
        for key, unit, source in [("home65", "assistiti 65+", "report"), ("nurses", "per 1.000 abitanti", "nurses"),
                                  ("breast150", "% interventi in centri con almeno 150 interventi", "pne")]:
            for year, value in sorted(payload[key].items()):
                emit(key, "Italia", year, value, unit, source)
        for key, series in payload["waiting"].items():
            for year, value in series.items():
                emit(key, "Italia", f"{year}-01/{year}-09", value, "% prenotazioni nei tempi", "attese")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--health-system", type=Path, default=ROOT.parent / "nazarenolecis-data-pipeline/publish/sanita-italia/health-system.json")
    parser.add_argument("--inputs", type=Path, default=ROOT / "data/raw/reform_2026")
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/dashboard_data")
    args = parser.parse_args()
    export(build(args.health_system, args.inputs), args.out)
