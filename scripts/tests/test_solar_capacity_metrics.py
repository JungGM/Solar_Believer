import pytest

from scripts.solar_capacity_metrics import macro_capacity_nmae


@pytest.fixture(autouse=True)
def isolated_collector_database():
    yield


def contract(capacity):
    return dict(verified=True, capacity_energy_raw=capacity, capacity_source="official", unit_source="official")


def test_capacity_score_is_plant_equal_and_excludes_under_10pct_hours():
    # Each plant makes 10% error on its eligible hour; a night-time mistake is
    # recorded in all-hour NMAE but excluded from the declared 10% convention.
    r = macro_capacity_nmae(["a","a","b"], [50,0,500], [40,100,600],
                            {"a":contract(100), "b":contract(1000)})
    assert r["macro_capacity_nmae_10pct_pct"] == pytest.approx(10)
    assert r["per_plant"][0]["capacity_nmae_all_hours_pct"] == pytest.approx(55)


def test_missing_units_do_not_silently_produce_a_partial_primary_score():
    r = macro_capacity_nmae(["a","b"], [50,50], [49,49], {"a":contract(100)})
    assert r["macro_capacity_nmae_10pct_pct"] is None
    assert r["passes_6pct"] is None
    assert r["missing_verified_contracts"] == ["b"]
    assert r["scored_plants"] == 1
