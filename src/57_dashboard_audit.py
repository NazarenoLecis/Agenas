"""Validate the actual public payload, including lazy-loaded data files."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from utils_io import write_csv_json_pair, write_json_object

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_FOLDER = ROOT.parent / "nazarenolecis-data-pipeline/publish/sanita-italia"


def audit_payload(payload, folder):
    checks = []

    def check(name, passed, detail):
        checks.append(dict(check=name, status="pass" if passed else "fail", detail=detail))

    tables = payload["tables"]
    national = payload["national"]["activity"]
    regional = tables["activity_by_region_discipline"]
    for field in ["discharges", "stay_days"]:
        total = sum(row.get(field) or 0 for row in regional)
        check("activity_" + field, total == national.get(field), dict(regional_sum=total, national=national.get(field)))
    for row in tables["cost_national"]:
        total = sum(item.get("amount_eur") or 0 for item in tables["cost_by_region_category"] if item["year"] == row["year"] and item["cost_type"] == row["cost_type"])
        check("cost_" + row["cost_type"], abs(total - row["amount_eur"]) < 1, dict(regional_sum=total, national=row["amount_eur"]))
    check("pne_facilities_only", all(row.get("region") and row.get("region") != "Italia" and row.get("structure", "").lower() != "italia" for row in tables.get("pne_hospital_outcomes", [])), len(tables.get("pne_hospital_outcomes", [])))
    definitions = {
        "activity_by_region_discipline": ["year", "region", "discipline_code"],
        "activity_by_province_discipline": ["year", "region", "province", "discipline_code"],
        "beds_by_region_discipline": ["year", "region", "discipline_code", "discipline_type"],
        "ps_wait_times_by_structure_triage": ["year", "structure_code", "institute_code", "triage_code"],
        "waiting_lists_pnla_summary": ["year", "region", "service_id", "priority_label", "regime", "access_type"],
        "pne_hospital_outcomes": ["year", "structure_id", "indicator_code"],
    }
    for name, fields in definitions.items():
        rows = tables.get(name, [])
        keys = {tuple(row.get(field) for field in fields) for row in rows}
        check(name + "_unique", len(keys) == len(rows), dict(rows=len(rows), unique=len(keys)))
    inventory = []
    for group in ["pne_volume_files", "waiting_structure_files"]:
        for item in payload["filters"].get(group, []):
            path = Path(folder) / item["path"]
            check("exists_" + item["path"], path.exists(), item["path"])
            if not path.exists():
                continue
            raw = path.read_bytes()
            data = json.loads(raw)
            rows = data.get("rows", [])
            check("rows_" + item["path"], len(rows) == item.get("rows"), dict(actual=len(rows), expected=item.get("rows")))
            if group == "pne_volume_files":
                check("facilities_" + item["path"], all(r.get("region") and r.get("region") != "Italia" and r.get("structure", "").lower() != "italia" for r in rows), len(rows))
                for year in [max((r["year"] for r in rows), default=0)]:
                    total = sum(r.get("annual_volume") or 0 for r in rows if r["year"] == year)
                    national_rows = [r for r in data.get("region_year_rows", []) if r["year"] == year and r["region"] == "Italia"]
                    check("national_volume_" + item["path"] + "_" + str(year), len(national_rows) == 1 and national_rows[0]["annual_volume"] == total, dict(facility_sum=total, published=[r["annual_volume"] for r in national_rows]))
                for year in {r["year"] for r in data.get("region_year_rows", [])}:
                    regional_total = sum(r["annual_volume"] for r in data["region_year_rows"] if r["year"] == year and r["region"] != "Italia")
                    national_rows = [r for r in data["region_year_rows"] if r["year"] == year and r["region"] == "Italia"]
                    check("regional_volume_" + item["path"] + "_" + str(year), len(national_rows) == 1 and national_rows[0]["annual_volume"] == regional_total, dict(regional_sum=regional_total))
            inventory.append(dict(path=item["path"], rows=len(rows), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest()))
    periods = [dict(table=name, rows=len(rows), years=sorted({str(row["year"]) for row in rows if isinstance(row, dict) and row.get("year")})) for name, rows in tables.items()]
    return checks, inventory, periods


def main():
    payload = json.loads((PUBLIC_FOLDER / "dashboard.json").read_text(encoding="utf-8"))
    checks, inventory, periods = audit_payload(payload, PUBLIC_FOLDER)
    report = dict(extracted_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), checks=checks, files=inventory, periods=periods)
    write_json_object(report, ROOT / "outputs/reports/dashboard_audit.json")
    write_csv_json_pair(pd.DataFrame(checks), ROOT / "outputs/tables", "dashboard_audit")
    failed = [row for row in checks if row["status"] == "fail"]
    print("Checks:", len(checks), "Failures:", len(failed))
    for row in failed[:20]:
        print(row["check"], row["detail"])
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
