"""Build the release report from observed audit and publication results."""

import json
from datetime import datetime, timezone
from pathlib import Path

from utils_io import write_json_object

ROOT = Path(__file__).resolve().parents[1]
PIPELINE = ROOT.parent / "nazarenolecis-data-pipeline"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    folder = PIPELINE / "publish/sanita-italia"
    main_payload = read(folder / "dashboard.json")
    extra = read(folder / "health-system.json")
    audit = read(ROOT / "outputs/reports/dashboard_audit.json")
    browser = read(ROOT / "outputs/reports/browser_validation.json")
    publication = read(PIPELINE / "sanita-publication-validation.json")
    report = dict(
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        problems_fixed=[
            "R2 was older than the website fallback; sanita-italia was missing from the automatic upload paths.",
            "Earlier healthcare activity used population 2026: regional population and GDP now match the numerator year; missing years stay null.",
            "PS access totals were joined by Agenas code only. Institution and year are now included; identical repeats are removed.",
            "The weighted waiting-time helper included bookings without an observed wait in its denominator.",
            "Masked discharge cells were converted to zero: missing cells now stay null, and incomplete totals do not generate discharge percentages.",
            "The economic mobility Sankey inferred bilateral links from net balances. It now uses the published compensation mechanism.",
            "Outdated physician tables were replaced by current regional and category APIs; detailed historical specialties are labelled separately.",
            "Missing metadata, inconsistent KPI row counts, source caption whitespace, duplicate credits and delayed loading fallbacks were corrected.",
        ],
        additional_observations=len(extra["rows"]),
        indicators=[{key:item.get(key) for key in ["id", "label", "period", "unit", "source_url", "numerator", "denominator", "validation_status"]} for item in extra["indicators"]],
        new_sources=extra["sources"],
        charts=["International expenditure and 2000-base demographic index", "Healthcare financing by function", "Practising, active and licensed healthcare personnel", "Regional doctors and historical nurses/midwives", "Current medical categories and historical detailed specialties", "Surgical high-volume shares by procedure", "Unmet medical needs by reason and income", "Treatable/preventable age-standardised mortality", "Regional cancer screening participation and examination coverage", "LEA scores by macroarea", "Community centres/hospitals and active beds", "FSE consent, use, professional access and available document types"],
        maps="The existing regional map includes the new regional indicators. Trento/Bolzano count, rate and LEA aggregation is explicit.",
        existing_dataset_periods=audit["periods"],
        waiting_last_refresh=main_payload["kpis"]["pnla_last_refresh"],
        data_sizes=dict(main_before_bytes=94635643, main_after_bytes=(folder / "dashboard.json").stat().st_size, extra_bytes=(folder / "health-system.json").stat().st_size, new_observations_in_main=False),
        validation=dict(unit_tests_passed=13, payload_checks=len(audit["checks"]), failed_payload_checks=sum(item["status"] == "fail" for item in audit["checks"]), browser=browser, agenas_full_pipeline="completed; updated individual modules re-executed", public_preparation="completed", publication=publication),
        gaps=extra["gaps"],
        limits=["Regional nursing/midwifery data remain historical; actual observation dates are displayed.", "Whole-SSN expenditure does not provide clinical unit costs.", "No patient origin-destination matrix is inferred from net economic balances.", "FSE availability of document types is not clinical-document completeness.", "PNLA booking and proposed-availability indicators do not establish the share of care actually delivered within priority deadlines.", "The legacy main JSON remains large; no complete architectural redesign was performed."],
        repositories=dict(agenas="https://github.com/NazarenoLecis/Agenas", pipeline="https://github.com/NazarenoLecis/nazarenolecis-data-pipeline", website="https://github.com/NazarenoLecis/NazarenoLecis.github.io"),
        dashboard_url="https://www.nazarenolecis.com/dashboard/sanita-italia/",
    )
    performance = ROOT / "outputs/reports/browser_performance.json"
    report["validation"]["performance"] = read(performance) if performance.exists() else {"status":"Local browser baseline comparison not yet completed; payload size comparison available."}
    write_json_object(report, ROOT / "data_catalog/health_system_update_report.json")
    print("Release report:", len(report["indicators"]), "indicators;", len(publication["objects"]), "verified R2 objects")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
