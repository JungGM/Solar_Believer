export function observationPolicyRows(path) {
  return (path.observation_policy || []).flatMap(row => row.scenarios.map(scenario => ({
    hour_index: row.hour_index,
    start_energy_kwh: row.start_energy_kwh,
    start_soc_pct: row.start_soc_pct,
    price_krw_kwh: row.price_krw_kwh,
    scenario: scenario.label,
    observed_generation_kwh: scenario.generation_kwh,
    distribution_weight: scenario.probability,
    action: scenario.action,
    charge_kwh: scenario.charge_kwh,
    discharge_kwh: scenario.discharge_kwh,
    next_soc_pct: scenario.next_soc_pct,
  })));
}

export function generationPolicyMatrix(path, intervals = 4) {
  const allLevels = path.generation_levels_kwh || [];
  const indices = [...new Set(Array.from({length:intervals+1},(_,i) => Math.round(i * (allLevels.length-1)/intervals)))];
  if (!allLevels.length) return {levels:[],rows:[]};
  return {levels:indices.map(i => allLevels[i]), rows:(path.observation_policy || []).map(row => ({
    ...row, cells:indices.map(i => row.generation_actions?.[i] || null),
  }))};
}

export function generationPolicyRows(path) {
  return (path.observation_policy || []).flatMap(row => (row.generation_actions || []).map(cell => ({
    hour_index:row.hour_index, start_energy_kwh:row.start_energy_kwh,
    start_soc_pct:row.start_soc_pct, price_krw_kwh:row.price_krw_kwh, ...cell,
  })));
}
