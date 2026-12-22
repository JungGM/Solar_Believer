import test from "node:test";
import assert from "node:assert/strict";
import { observationPolicyRows, generationPolicyMatrix } from "../src/components/essPolicy.js";
import { batterySettingsError } from "../src/components/essSimulation.js";

const b = {capacity_kwh:200,charge_kw:100,discharge_kw:100,charge_efficiency:.95,
  discharge_efficiency:.95,min_soc:.1,max_soc:.9,degradation_krw_per_kwh:10};
test("2h settings and percent-to-ratio API settings remain physically valid",()=>{
  assert.equal(batterySettingsError(b,.3),"");
  assert.match(batterySettingsError({...b,charge_efficiency:95},.3),/효율/);
  assert.match(batterySettingsError({...b,min_soc:.95},.3),/SOC/);
  assert.match(batterySettingsError({...b,capacity_kwh:""},.3),/숫자/);
  assert.match(batterySettingsError({...b,discharge_kw:0},.3),/출력/);
  assert.match(batterySettingsError(b,1.5),/표준편차/);
});
test("generation matrix switches between five and nine exact input columns without changing actions",()=>{
  const levels = Array.from({length:9},(_,i)=>i*25);
  const cells=levels.map((generation_kwh,i)=>({generation_kwh,charge_kwh:i*2,discharge_kwh:0}));
  const path={generation_levels_kwh:levels,observation_policy:[{hour_index:7,start_soc_pct:31.4159,generation_actions:cells}]};
  const five=generationPolicyMatrix(path,4);
  assert.deepEqual(five.levels,[0,50,100,150,200]);
  assert.strictEqual(five.rows[0].cells[2],cells[4]);
  assert.equal(five.rows[0].start_soc_pct,31.4159);
  assert.deepEqual(generationPolicyMatrix(path,8).levels,levels);
  assert.deepEqual(generationPolicyMatrix({}),{levels:[],rows:[]});
  const zero={generation_levels_kwh:[0],observation_policy:[{hour_index:0,generation_actions:[{generation_kwh:0}]}]};
  assert.equal(generationPolicyMatrix(zero,8).levels.length,1);
});
test("CSV preserves observed input and exact path inventory for each conditional action",()=>{
  const path = {observation_policy:[{hour_index:7,start_energy_kwh:23.14159,start_soc_pct:11.570795,price_krw_kwh:90,
    scenarios:[{label:"낮음",generation_kwh:0,probability:.2,action:"대기",charge_kwh:0,discharge_kwh:0,next_soc_pct:11.570795},
      {label:"중앙",generation_kwh:8,probability:.8,action:"충전",charge_kwh:8,discharge_kwh:0,next_soc_pct:15.370795}]}]};
  const rows=observationPolicyRows(path);
  assert.equal(rows.length,2);
  assert.equal(rows[0].observed_generation_kwh,0);
  assert.equal(rows[1].observed_generation_kwh,8);
  assert.equal(rows[1].start_energy_kwh,23.14159);
  assert.equal(rows[1].action,"충전");
  assert.equal(rows[1].next_soc_pct,15.370795);
  assert.deepEqual(observationPolicyRows({}),[]);
});
