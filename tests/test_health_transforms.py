import importlib.util
import sys
from pathlib import Path

import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from utils_sdmx import growth_index, jsonstat_rows, safe_ratio


def module(name):
    spec = importlib.util.spec_from_file_location(name, SRC / (name + ".py"))
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def test_sparse_jsonstat_keeps_zero_missing_and_dimension_order():
    payload = {"id": ["geo", "time"], "size": [2, 2], "dimension": {
        "geo": {"category": {"index": {"DE": 1, "IT": 0}}},
        "time": {"category": {"index": {"2022": 0, "2023": 1}}}},
        "value": {"0": 0, "2": None, "3": 7}, "status": {"3": "b"}}
    result = jsonstat_rows(payload)
    assert [(r["geo"], r["time"], r["value"]) for r in result] == [("IT", "2022", 0), ("DE", "2023", 7)]
    assert result[1]["status"] == "b"


def test_jsonstat_dense_array():
    result = jsonstat_rows({"id": ["time"], "size": [2], "dimension": {"time": {"category": {"index": ["2022", "2023"]}}}, "value": [None, 4], "status": ["", "p"]})
    assert result == [{"value": 4, "time": "2023", "status": "p"}]


def test_denominator_must_be_positive():
    assert safe_ratio(0, 10) == 0
    assert safe_ratio(20, 10, 1000) == 2000
    for denominator in [None, 0, -1]:
        assert safe_ratio(1, denominator) is None


def test_growth_index_does_not_invent_base_year():
    result = growth_index([{"geo": "IT", "year": 2000, "value": 10}, {"geo": "IT", "year": 2023, "value": 15}, {"geo": "FR", "year": 2023, "value": 15}])
    assert [r["value"] for r in result] == [100, 150, None]


def test_waiting_weight_excludes_observations_without_wait():
    result = module("10_waiting_times").aggregate_waiting_times(pd.DataFrame({"region": ["IT"] * 3, "days": [10, None, 20], "bookings": [10, 1000, 30]}), ["region"], "days", "bookings")
    assert result.iloc[0]["average_wait"] == pytest.approx(17.5)


def test_workforce_rate_and_missing_counts():
    workforce = module("09_workforce")
    data = pd.DataFrame({"region": ["IT", "DE"], "staff": [10, None], "population": [2000, 0]})
    result = workforce.add_staff_rate(data, "staff", "population", "rate", scale=1000)
    assert result.iloc[0]["rate"] == 5
    assert pd.isna(result.iloc[1]["rate"])
    assert pd.isna(workforce.aggregate_workforce(data, ["region"], "staff").set_index("region").loc["DE", "staff"])


def test_national_pne_row_is_not_a_facility():
    pne = module("55_pne_outcomes")
    assert not pne.is_facility_row({"region": "Italia", "structure": "Italia"})
    assert not pne.is_facility_row({"region": "", "structure": "Altre strutture"})
    assert pne.is_facility_row({"region": "Sardegna", "structure": "Brotzu", "structure_id": "200904"})


def test_over75_does_not_count_overlapping_age_classes():
    denominator = module("61_historical_denominators")
    assert denominator.age_bucket({"Y75-79": 10, "Y80-84": 20, "Y85-89": 12, "Y_GE90": 8, "Y_GE85": 20}, 75) == 50
    assert denominator.age_bucket({"Y75-79": 10, "Y80-84": 20, "Y85-89": 12, "Y_GE90": 8}, 75) == 50
    assert denominator.age_bucket({"Y75-79": 10}, 75) is None


def test_lea_cannot_compensate_an_insufficient_area():
    sufficient = module("58_national_health_services").lea_sufficient
    assert sufficient([60, 60, 60])
    assert not sufficient([100, 100, 59])
    assert not sufficient([100, None, 100])


def test_surgical_share_uses_cases_not_mean_of_facility_rates():
    rows = [dict(region="Sardegna", year=2024, annual_volume=50), dict(region="Sardegna", year=2024, annual_volume=10), dict(region="Lazio", year=2024, annual_volume=40), dict(region="Italia", year=2024, annual_volume=100), dict(region="Lazio", year=2023, annual_volume=1000)]
    result = module("63_surgical_concentration").concentration(rows, 2024, 50)
    italy = next(row for row in result if row["region"] == "Italia")
    sardinia = next(row for row in result if row["region"] == "Sardegna")
    assert italy["value"] == 50 and italy["denominator"] == 100
    assert sardinia["value"] == pytest.approx(100 * 50 / 60)


def test_ps_identifiers_include_institute_and_year():
    emergency = module("13_emergency")
    first = dict(anno="2024", cod_agenas="479", cod_istituto="070116")
    second = dict(first, cod_istituto="07011600")
    assert emergency.ps_structure_key(first) == emergency.ps_structure_key(second)
    assert emergency.ps_structure_key(first) != emergency.ps_structure_key(dict(first, cod_istituto="07000103"))


def pipeline_module():
    sys.path.insert(0, str(SRC.parent.parent / "nazarenolecis-data-pipeline/scripts"))
    import prepare_sanita_italia
    return prepare_sanita_italia


def test_masked_discharge_cells_are_not_zero_or_complete_percentages():
    prepare = pipeline_module()
    rows = [dict(region="Sardegna", deaths=None, home_discharges=10, transfers=None, masked_cells=2)]
    row = prepare.aggregate_discharge_types(rows, ["region"])[0]
    assert row["deaths"] is None and row["transfers"] is None
    assert row["known_total"] == 10 and row["death_share_percent"] is None
    row = prepare.aggregate_discharge_types([dict(rows[0], home_discharges=None, masked_cells=3)], ["region"])[0]
    assert row["known_total"] is None
    row = prepare.aggregate_discharge_types([dict(rows[0], deaths=0, transfers=0, masked_cells=0)], ["region"])[0]
    assert row["death_share_percent"] == 0


def test_ps_repeats_are_removed_but_conflicts_are_rejected():
    prepare = pipeline_module()
    row = dict(year=2024, structure_code="479", institute_code="07011600", triage_code="verde", wait_minutes=200, accesses_total=1000, emergency_level="PS")
    assert len(prepare.deduplicate_ps_rows([row, dict(row)])) == 1
    assert len(prepare.deduplicate_ps_rows([row, dict(row, institute_code="07000103")])) == 2
    with pytest.raises(ValueError, match="Conflicting"):
        prepare.deduplicate_ps_rows([row, dict(row, wait_minutes=300)])
