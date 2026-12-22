import pytest

from backend.app.ess import Battery, SimulationRequest, simulate


def test_observed_generation_changes_action_at_the_exact_path_inventory():
    battery = Battery(capacity_kwh=20, charge_kw=20, discharge_kw=20,
        charge_efficiency=1, discharge_efficiency=1, min_soc=.1, max_soc=.9,
        degradation_krw_per_kwh=0)
    request = SimulationRequest(battery=battery, forecast_kwh=[10,0], actual_kwh=[3.14159,0],
        prices_krw_kwh=[10,100], uncertainty_fraction=.5)
    result = simulate(request)
    first = result["forecast"]["observation_policy"][0]
    assert len(first["scenarios"]) == 5
    assert sum(s["probability"] for s in first["scenarios"]) == pytest.approx(1)
    assert first["start_energy_kwh"] == 2
    for scenario in first["scenarios"]:
        assert scenario["charge_kwh"] == pytest.approx(min(16,scenario["generation_kwh"]))
        assert scenario["discharge_kwh"] == 0
        assert scenario["next_soc_pct"] == pytest.approx(10 + scenario["charge_kwh"] / 20 * 100)
    assert first["scenarios"][0]["action"] == "대기"
    assert first["scenarios"][-1]["action"] == "충전"
    actual_second = result["actual"]["observation_policy"][1]
    assert actual_second["start_energy_kwh"] == pytest.approx(5.14159)
    assert actual_second["scenarios"][0]["discharge_kwh"] == pytest.approx(3.14159)
    assert actual_second["scenarios"][0]["next_soc_pct"] == pytest.approx(10)
    assert result["forecast"]["observation_policy"][1]["start_energy_kwh"] == pytest.approx(12)
    levels = result["forecast"]["generation_levels_kwh"]
    assert len(levels) == 9
    assert levels[0] == 0
    assert all(a < b for a,b in zip(levels,levels[1:]))
    cells = first["generation_actions"]
    assert [cell["generation_kwh"] for cell in cells] == levels
    assert cells[0]["action"] == "대기"
    assert cells[-1]["action"] == "충전"
    for cell in cells:
        assert cell["charge_kwh"] == pytest.approx(min(16,cell["generation_kwh"]))
    last_cells = result["actual"]["observation_policy"][1]["generation_actions"]
    assert all(cell["discharge_kwh"] == pytest.approx(3.14159) for cell in last_cells)
    assert all(cell["next_soc_pct"] == pytest.approx(10) for cell in last_cells)


def test_conditional_actions_preserve_losses_power_limits_and_terminal_soc():
    battery = Battery(capacity_kwh=21,charge_kw=7,discharge_kw=5,
        charge_efficiency=.93,discharge_efficiency=.91,min_soc=.12,max_soc=.87,
        degradation_krw_per_kwh=1)
    result = simulate(SimulationRequest(battery=battery,forecast_kwh=[3,8,2,0],
        prices_krw_kwh=[10,20,60,100],uncertainty_fraction=.3))
    for row in result["forecast"]["observation_policy"]:
        for scenario in row["scenarios"]:
            assert 0 <= scenario["charge_kwh"] <= min(battery.charge_kw,scenario["generation_kwh"]) + 1e-8
            assert 0 <= scenario["discharge_kwh"] <= battery.discharge_kw + 1e-8
            next_energy = row["start_energy_kwh"] + scenario["charge_kwh"]*.93 - scenario["discharge_kwh"]/.91
            assert scenario["next_soc_pct"] == pytest.approx(next_energy/21*100)
            assert 12-1e-8 <= scenario["next_soc_pct"] <= 87+1e-8
    assert all(s["next_soc_pct"] == pytest.approx(12) for s in result["forecast"]["observation_policy"][-1]["scenarios"])
