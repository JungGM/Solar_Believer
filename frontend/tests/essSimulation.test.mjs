import test from "node:test";
import assert from "node:assert/strict";
import { createCalculationGate, validateSimulationResult } from "../src/components/essSimulation.js";

test("only the latest unfinished calculation may publish its result", () => {
  const gate = createCalculationGate();
  const first = gate.begin();
  const second = gate.begin();
  assert.equal(first.controller.signal.aborted, true);
  assert.equal(gate.isCurrent(first), false);
  assert.equal(gate.isCurrent(second), true);
  gate.finish(first);
  assert.equal(gate.isCurrent(second), true);
  gate.cancel();
  assert.equal(gate.isCurrent(second), false);
  assert.equal(second.controller.signal.aborted, true);
});

const expected = { key: "1", scope_id: "plant", model_id: "test", target_date: "2026-12-12",
  battery: { capacity_kwh: 200, min_soc: .1, max_soc: .9, charge_kw: 50, discharge_kw: 50,
    charge_efficiency: .95, discharge_efficiency: .95 } };
function completedIdleResult() {
  return { algorithm: "pv_sdp_v2_distribution", is_simulation: true, interval_hours: 1,
    battery: { ...expected.battery }, forecast_source: { ...expected },
    price_source: { complete: true, prices_krw_kwh: Array(24).fill(100) }, actual: null,
    forecast: { initial_soc_pct: 10, final_soc_pct: 10, charge_kwh: 0, discharge_kwh: 0, loss_kwh: 0,
      ess_revenue_krw: 0, ess_net_krw: 0, immediate_revenue_krw: 0, incremental_profit_krw: 0,
      series: Array.from({ length: 24 }, (_, hour_index) => ({ hour_index, generation_kwh: 0,
        price_krw_kwh: 100, charge_kwh: 0, discharge_kwh: 0, soc_pct: 10, sold_kwh: 0, ess_net_krw: 0 })) },
    distribution: { hours: Array.from({ length: 24 }, (_, hour_index) => ({ hour_index,
      p10_kwh: 0, p50_kwh: 0, p90_kwh: 0, scenarios: [{ generation_kwh: 0, probability: 1 }] })) } };
}
test("a complete idle result is valid, so zero dispatch is never fabricated into motion", () => {
  const data = completedIdleResult();
  assert.equal(validateSimulationResult(data, expected), data);
});
for (const [reason, damage] of [
  ["partial hours", data => data.forecast.series.pop()],
  ["another plant", data => { data.forecast_source.scope_id = "other"; }],
  ["another battery", data => { data.battery.capacity_kwh = 500; }],
  ["unbalanced SOC", data => { data.forecast.series[5].soc_pct = 20; }],
  ["invalid probabilities", data => { data.distribution.hours[4].scenarios[0].probability = .5; }],
  ["nonfinite revenue", data => { data.forecast.ess_net_krw = NaN; }],
  ["inconsistent summary", data => { data.forecast.charge_kwh = 1; }],
]) {
  test(`reject ${reason} before showing a calculation`, () => {
    const data = completedIdleResult();
    damage(data);
    assert.throws(() => validateSimulationResult(data, expected), /검증/);
  });
}
