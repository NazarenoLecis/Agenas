"""Access to care, 8 December 2026 edition. Python 3.10+, standard library."""
import argparse
import csv
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "riforma-sanitaria-accesso-v1"
SERVICE = "01 - PRIMA VISITA CARDIOLOGICA"
METRICS = ("bookings", "mean_first_available_days", "mean_accepted_wait_days",
           "within_target_percent", "accepted_within_target_percent")
SOURCES = {
    "pnla": "https://www.portaletrasparenzaservizisanitari.it/pnla/",
    "dm77": "https://www.agenas.gov.it/images/BALDUCCI_MATERIALI/report_dm77_2026.pdf",
    "ptv": "https://storagehub.homnya.net/cmsimage/allegati/allegato1752068228.pdf#page=4",
}


def extract(data):
    regions = data["filters"]["regions"]
    rows = {}
    for r in data["tables"]["waiting_lists_pnla_monthly"]:
        month = r["month_number"]
        if (r["year"] != 2026 or r["service_id"] != SERVICE or r["priority_code"] != "B"
                or month not in range(1, 9)):
            continue
        key = (month, r["region"])
        if key in rows:
            raise ValueError(f"Duplicate row {key}")
        n, first, booked, pct, accepted_pct = values = [r[k] for k in METRICS]
        if (not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values)
                or n <= 0 or int(n) != n or first < 0 or booked < 0
                or not (0 <= pct <= 100 and 0 <= accepted_pct <= 100)):
            raise ValueError(f"Invalid booking data {key}")
        rows[key] = [int(n), first, booked, pct, accepted_pct]
    keys = [(m, area) for m in range(1, 9) for area in regions]
    if len(set(regions)) != 21 or len(keys) != 168 or set(rows) != set(keys):
        raise ValueError("Check area and month coverage before publishing")
    if sum(values[0] for values in rows.values()) != 263501:
        raise ValueError("Reconcile revisions to PNLA before changing the December edition")
    return {
        "version": "2026-12-08", "sources": SOURCES,
        "pnla": {
            "snapshot": data["meta"]["generated_at"], "service": SERVICE, "priority": "B",
            "target_days": 10, "columns": ["month", "region", *METRICS],
            "rows": [[m, area, *rows[m, area]] for m, area in keys],
        },
        # AGENAS DM 77, figure 6. Denominator: centres with >=1 required service.
        "dm77": {"as_of": "2026-06-30", "sites": 1470, "percent": {
            "case_meetings": 72, "shared_record": 56, "shared_calendar": 44}},
        # Regione Lazio, SIES, hospital 12092000. Page 4, "Confronto tra periodi".
        # Each pair is [observations, mean minutes]. The intervals are not additive.
        "ptv": {"hospital": "Policlinico Tor Vergata", "code": "12092000",
                "period": "2024-06/2025-05", "times": {
                    "triage_to_visit": [45452, 132.7], "visit_to_discharge": [45452, 937.8],
                    "visit_to_admission": [9562, 2377.1]}},
    }


def write(data, out):
    out.mkdir(parents=True, exist_ok=True)
    (out / (NAME + ".json")).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                                        encoding="utf-8")
    with (out / (NAME + ".csv")).open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file, delimiter=";", lineterminator="\n")
        writer.writerow(["fonte", "periodo", "territorio_o_struttura", "indicatore", "valore", "unita", "n"])
        for m, area, n, *values in data["pnla"]["rows"]:
            for name, value in zip(METRICS[1:], values, strict=True):
                unit = "%" if name.endswith("_percent") else "giorni"
                writer.writerow(["AGENAS PNLA", f"2026-{m:02}", area, "cardiologia_B_" + name, value, unit, n])
        for name, pct in data["dm77"]["percent"].items():
            writer.writerow(["AGENAS DM 77, fig. 6", data["dm77"]["as_of"], "Italia", name, pct, "%", 1470])
        for name, (n, minutes) in data["ptv"]["times"].items():
            writer.writerow(["Regione Lazio, SIES", data["ptv"]["period"], data["ptv"]["hospital"],
                             name, minutes, "minuti", n])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dashboard", type=Path, default=ROOT.parent /
                     "nazarenolecis-data-pipeline/publish/sanita-italia/dashboard.json")
    cli.add_argument("--out", type=Path, default=ROOT / "outputs/dashboard_data")
    args = cli.parse_args()
    write(extract(json.loads(args.dashboard.read_bytes())), args.out)
