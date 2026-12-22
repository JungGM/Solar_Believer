export function batterySettingsError(battery, uncertainty) {
  const number = key => Number(battery[key]);
  if (Object.values(battery).some(v => v === "" || !Number.isFinite(Number(v)))) return "ESS 설정에 유효한 숫자를 입력하세요.";
  if (["capacity_kwh", "charge_kw", "discharge_kw"].some(k => number(k) <= 0 || number(k) > 1e7)) return "저장용량과 충·방전 출력은 0보다 크고 1천만 이하여야 합니다.";
  if (["charge_efficiency", "discharge_efficiency"].some(k => number(k) <= 0 || number(k) > 1)) return "충·방전 효율은 0보다 크고 1 이하여야 합니다.";
  if (number("min_soc") < 0 || number("max_soc") > 1 || number("max_soc") <= number("min_soc")) return "SOC는 0~1 범위이며 최대 SOC가 최소 SOC보다 커야 합니다.";
  if (number("degradation_krw_per_kwh") < 0 || number("degradation_krw_per_kwh") > 1e6) return "열화비용은 0~100만 원/kWh 범위여야 합니다.";
  if (uncertainty === "" || !Number.isFinite(Number(uncertainty)) || Number(uncertainty) < 0 || Number(uncertainty) > 1) return "상대 표준편차는 0~1 범위로 입력하세요.";
  return "";
}

export function createCalculationGate() {
  let current = null;
  return {
    begin() {
      current?.controller.abort();
      current = { controller: new AbortController() };
      return current;
    },
    isCurrent(ticket) {
      return current === ticket && !ticket.controller.signal.aborted;
    },
    cancel() {
      current?.controller.abort();
      current = null;
    },
    finish(ticket) {
      if (current === ticket) current = null;
    },
  };
}

export function validateSimulationResult(data, expected) {
  const fail = () => { throw new Error("완료된 계산 결과를 검증하지 못했습니다. 다시 계산해 주세요."); };
  const finite = (value) => typeof value === "number" && Number.isFinite(value);
  if (data?.algorithm !== "pv_sdp_v2_distribution" || data.is_simulation !== true || data.interval_hours !== 1) fail();
  const origin = data.forecast_source;
  if (String(origin?.key) !== String(expected.key) || origin.scope_id !== expected.scope_id ||
      origin.target_date !== expected.target_date || origin.model_id !== expected.model_id) fail();
  for (const [key, value] of Object.entries(expected.battery)) {
    if (!finite(data.battery?.[key]) || Math.abs(data.battery[key] - value) > 1e-8) fail();
  }
  const b = data.battery;
  for (const path of [data.forecast, data.actual].filter(Boolean)) {
    if (!["initial_soc_pct", "final_soc_pct", "charge_kwh", "discharge_kwh", "loss_kwh",
      "ess_revenue_krw", "ess_net_krw", "immediate_revenue_krw", "incremental_profit_krw"]
      .every((key) => finite(path[key]))) fail();
    if (!Array.isArray(path.series) || path.series.length !== 24) fail();
    let energy = b.min_soc * b.capacity_kwh;
    for (const [hour, row] of path.series.entries()) {
      if (row.hour_index !== hour || !["generation_kwh", "price_krw_kwh", "charge_kwh", "discharge_kwh",
        "soc_pct", "sold_kwh", "ess_net_krw"].every((key) => finite(row[key]))) fail();
      if (row.charge_kwh < -1e-6 || row.discharge_kwh < -1e-6 ||
          row.charge_kwh > Math.min(b.charge_kw, row.generation_kwh) + 1e-6 ||
          row.discharge_kwh > b.discharge_kw + 1e-6 || row.charge_kwh * row.discharge_kwh > 1e-6) fail();
      energy += row.charge_kwh * b.charge_efficiency - row.discharge_kwh / b.discharge_efficiency;
      if (Math.abs(row.soc_pct - energy / b.capacity_kwh * 100) > 1e-5 ||
          row.soc_pct < b.min_soc * 100 - 1e-5 || row.soc_pct > b.max_soc * 100 + 1e-5) fail();
    }
    if (Math.abs(energy - b.min_soc * b.capacity_kwh) > 1e-5) fail();
    const sum = (key) => path.series.reduce((total, row) => total + row[key], 0);
    if (Math.abs(sum("charge_kwh") - path.charge_kwh) > 1e-5 ||
        Math.abs(sum("discharge_kwh") - path.discharge_kwh) > 1e-5 ||
        Math.abs(sum("ess_net_krw") - path.ess_net_krw) > Math.max(1e-4, Math.abs(path.ess_net_krw) * 1e-10)) fail();
  }
  if (!data.price_source?.complete || data.price_source.prices_krw_kwh?.length !== 24 ||
      !data.price_source.prices_krw_kwh.every(finite)) fail();
  if (!data.forecast || data.distribution?.hours?.length !== 24) fail();
  for (const [hour, band] of data.distribution.hours.entries()) {
    if (band.hour_index !== hour || ![band.p10_kwh, band.p50_kwh, band.p90_kwh].every(finite) ||
        band.p10_kwh < 0 || band.p10_kwh > band.p50_kwh || band.p50_kwh > band.p90_kwh ||
        !Array.isArray(band.scenarios) || !band.scenarios.length) fail();
    if (band.scenarios.some((s) => !finite(s.generation_kwh) || s.generation_kwh < 0 ||
        !finite(s.probability) || s.probability < 0) ||
        Math.abs(band.scenarios.reduce((sum, s) => sum + s.probability, 0) - 1) > 1e-8) fail();
  }
  return data;
}
