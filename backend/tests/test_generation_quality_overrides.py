import pytest

from backend.app.generation_quality import annotate_generation_quality, generation_quality


@pytest.mark.parametrize("scope", ["iwest:c0a6909004df752181b81cc0", "iwest:54e37c628643043ad4abf1eb"])
def test_hwaseong_fuel_cells_are_anomalies_without_rewriting_collection_state(scope):
    item = {"id": scope, "source": "iwest_generation", "status": "recent"}
    annotate_generation_quality(item)
    assert item["status"] == "anomaly"
    assert item["collection_status"] == "recent"
    assert item["data_quality"]["reason_codes"] == ["non_solar_fuel_cell_resource"]
    assert item["data_quality"]["review"]["classification_basis"] == "user_requested"
    assert generation_quality("iwest", scope)["status"] == "anomaly"
    assert generation_quality(None, scope)["status"] == "anomaly"
    assert generation_quality("kospo_solar", scope)["status"] == "unreviewed"
