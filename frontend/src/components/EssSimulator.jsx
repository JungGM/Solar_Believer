import React, { useEffect, useRef, useState } from "react";
import {
  ResponsiveContainer,
  ComposedChart,
  Line,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from "recharts";
import { requestJson } from "../api";
import { Panel, Stat, fmt, day, useResource, time } from "./WorkspaceShared";
import { batterySettingsError, createCalculationGate, validateSimulationResult } from "./essSimulation";
import EssPolicyTable from "./EssPolicyTable";
import DateNavigator from "./DateNavigator";
import "./ess.css";

const defaults = {
  capacity_kwh: 200,
  charge_kw: 200,
  discharge_kw: 200,
  charge_efficiency: 1,
  discharge_efficiency: 1,
  min_soc: 0.1,
  max_soc: 0.9,
  degradation_krw_per_kwh: 0,
};
const fields = [
  ["capacity_kwh", "저장용량", "kWh", 0.01, 1e7, "any"],
  ["charge_kw", "최대 충전출력", "kW", 0.01, 1e7, "any"],
  ["discharge_kw", "최대 방전출력", "kW", 0.01, 1e7, "any"],
  ["charge_efficiency", "충전 효율", "0~1", 0.001, 1, 0.001],
  ["discharge_efficiency", "방전 효율", "0~1", 0.001, 1, 0.001],
  ["min_soc", "최소 SOC", "0~1", 0, 0.999, 0.001],
  ["max_soc", "최대 SOC", "0~1", 0.001, 1, 0.001],
  [
    "degradation_krw_per_kwh",
    "충·방전 처리량당 열화비용",
    "원/kWh",
    0,
    1e6,
    "any",
  ],
];
function download(name, rows) {
  if (!rows.length) return;
  const keys = Object.keys(rows[0]);
  const escape = (v) => `"${String(v ?? "").replaceAll('"', '""')}"`;
  const blob = new Blob(
    [
      "\ufeff" +
        [keys, ...rows.map((r) => keys.map((k) => r[k]))]
          .map((r) => r.map(escape).join(","))
          .join("\r\n"),
    ],
    { type: "text/csv;charset=utf-8" },
  );
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function savedBattery() {
  try {
    const current = localStorage.getItem("solar-ess-battery-v2");
    const saved = {
      ...defaults,
      ...JSON.parse(current || localStorage.getItem("solar-ess-battery-v1") || "{}"),
      ...(!current ? { charge_efficiency: 1, discharge_efficiency: 1, degradation_krw_per_kwh: 0 } : {}),
    };
    return { ...saved, charge_kw: saved.capacity_kwh, discharge_kw: saved.capacity_kwh };
  } catch {
    return defaults;
  }
}

export default function EssSimulator({ revision }) {
  const options = useResource("ess/forecasts/options", revision);
  const entries = options.data?.forecasts || [];
  const [selection, setSelection] = useState({
    scope: "",
    date: "",
    model: "",
  });
  const [search, setSearch] = useState("");
  const [battery, setBattery] = useState(savedBattery);
  const [uncertainty, setUncertainty] = useState(0.3);
  const [source, setSource] = useState(null);
  const [market, setMarket] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [calculatedResult, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState("forecast");
  const [resultTab, setResultTab] = useState("profit");
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const resultAnchor = useRef(null);
  const selectionVersion = useRef(0);
  const calculation = useRef(createCalculationGate());
  useEffect(() => () => calculation.current.cancel(), []);
  function resolve(scope, date, model, index = options.data) {
    const forecasts = index?.forecasts || [];
    const plantEntries = forecasts.filter((f) => f.scope_id === scope);
    const dates = [...new Set(plantEntries.map((f) => f.target_date))]
      .sort()
      .reverse();
    const chosenDate = date || (dates.includes(day())
        ? day()
        : dates[0] || day());
    const models =
      index?.model_ids.filter((id) =>
        plantEntries.some(
          (f) => f.target_date === chosenDate && f.model_id === id,
        ),
      ) || [];
    return {
      scope,
      date: chosenDate,
      model: models.includes(model) ? model : models[0] || model || "",
    };
  }
  useEffect(() => {
    if (!options.data) return;
    setSelection((old) => {
      const scope = options.data.plants.some((p) => p.id === old.scope)
        ? old.scope
        : options.data.plants[0]?.id || "";
      const next = resolve(
        scope,
        old.date || options.data.default_date,
        old.model,
        options.data,
      );
      return old.scope === next.scope &&
        old.date === next.date &&
        old.model === next.model
        ? old
        : next;
    });
  }, [options.data]);
  const chosen = entries.find(
    (f) =>
      f.scope_id === selection.scope &&
      f.target_date === selection.date &&
      f.model_id === selection.model,
  );
  const result = calculatedResult?.inputKey === chosen?.key && calculatedResult?.inputRevision === revision
    ? calculatedResult : null;
  useEffect(() => {
    calculation.current.cancel();
    setBusy(false);
    selectionVersion.current += 1;
    setResult(null);
    setSource(null);
    setMarket(null);
    setLoadError("");
    setError("");
    if (!chosen) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    let fetching = false;
    const refresh = async () => {
      if (fetching) return;
      fetching = true;
      try {
        const data = await requestJson(`ess/forecasts/${chosen.key}?uncertainty_fraction=${Number(uncertainty)}`, {
          signal: controller.signal,
        });
        const prices = await requestJson(
          `ess/prices?target_date=${data.target_date}&zone=${data.smp_zone}`,
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          setSource(data);
          setMarket(prices);
          setLoadError("");
        }
      } catch (e) {
        if (!controller.signal.aborted) setLoadError(e.message);
      } finally {
        fetching = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    refresh();
    const timer = setInterval(refresh, 60000);
    return () => { controller.abort(); clearInterval(timer); };
  }, [chosen?.key, revision, Number(uncertainty)]);
  const modelChoices =
    options.data?.model_ids.filter((id) =>
      entries.some(
        (f) =>
          f.scope_id === selection.scope &&
          f.target_date === selection.date &&
          f.model_id === id,
      ),
    ) || [];
  const plantChoices = (options.data?.plants || []).filter(
    (p) =>
      p.id === selection.scope ||
      `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()),
  );
  const blockedReason = options.loading ? "저장된 예측 목록을 불러오는 중입니다." : options.error ? `예측 목록 조회 실패: ${options.error}` : !chosen ? `${selection.date || "선택한 날짜"}에 저장된 예측이 없습니다.` : loading ? "발전량 예측과 SMP를 불러오는 중입니다." : loadError || (!source ? "발전량 예측을 불러오지 못했습니다." : !source.actual_coverage?.eligible ? "발전소의 연속 실측 조건을 확인해야 합니다." : !market?.complete ? `SMP ${market?.hours || 0}/24시간 확보 · 가격이 누락돼 계산할 수 없습니다.` : "");
  const ready = !blockedReason && source?.key === chosen?.key;
  useEffect(() => { if (result) resultAnchor.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [result?.completedAt]);
  function change(fn) {
    calculation.current.cancel();
    setBusy(false);
    setResult(null);
    setError("");
    fn();
  }
  function choose(next) {
    change(() => {
      setSource(null);
      setMarket(null);
      setSelection(next);
    });
  }
  async function submit(e) {
    e.preventDefault();
    setError("");
    setResult(null);
    if (!ready || busy) return;
    const version = selectionVersion.current;
    const ticket = calculation.current.begin();
    try {
      const invalidSettings = batterySettingsError(battery, uncertainty);
      if (invalidSettings) throw new Error(invalidSettings);
      setBusy(true);
      const payload = {
        battery: Object.fromEntries(
          Object.entries(battery).map(([k, v]) => [k, Number(v)]),
        ),
        forecast_id: Number(source.key),
        forecast_kwh: source.series.map((r) => r.forecast_kwh),
        actual_kwh:
          source.actual_hours === 24
            ? source.series.map((r) => r.actual_kwh)
            : null,
        prices_krw_kwh: market.prices_krw_kwh,
        market_date: source.target_date,
        market_zone: source.smp_zone,
        uncertainty_fraction: Number(uncertainty),
      };
      const data = await requestJson("ess/simulate", {
        method: "POST",
        body: JSON.stringify(payload),
        signal: ticket.controller.signal,
      });
      if (!calculation.current.isCurrent(ticket) || version !== selectionVersion.current) return;
      validateSimulationResult(data, { ...source, battery: payload.battery });
      setResult({
        ...data,
        inputKey: chosen.key,
        inputRevision: revision,
        completedAt: new Date().toISOString(),
        inputNote: `${source.plant.name} · ${source.target_date} · ${source.model_id}`,
      });
      setView("forecast");
      setResultTab("profit");
      try {
        localStorage.setItem(
          "solar-ess-battery-v2",
          JSON.stringify(payload.battery),
        );
      } catch {
        /* Optional storage. */
      }
    } catch (e) {
      if (calculation.current.isCurrent(ticket) && e.name !== "AbortError") setError(e.message);
    } finally {
      if (calculation.current.isCurrent(ticket)) {
        setBusy(false);
        calculation.current.finish(ticket);
      }
    }
  }
  function batteryField([key, label, unit, min, max, step]) {
    const percent = ["charge_efficiency", "discharge_efficiency", "min_soc", "max_soc"].includes(key);
    const value = battery[key] === "" ? "" : percent ? Math.round(Number(battery[key])*100000)/1000 : battery[key];
    return <label key={key}>{label}<span className="ess-input-unit"><input aria-label={label} readOnly={key === "charge_kw" || key === "discharge_kw"} required type="number" min={percent ? min*100 : min} max={percent ? max*100 : max} step={percent ? 0.1 : step} value={value} onChange={e => change(() => {
      const next = e.target.value === "" ? "" : percent ? Number(e.target.value)/100 : e.target.value;
      const updated = { ...battery, [key]:next };
      if(key === "capacity_kwh") { updated.charge_kw=next; updated.discharge_kw=next; }
      setBattery(updated);
    })}/><span>{percent ? "%" : unit}</span></span></label>;
  }
  const shown = result?.[view];
  const series = shown?.series.map((r) => ({
    ...r,
    hour: `${String(r.hour_index).padStart(2, "0")}:00`,
    discharge: -r.discharge_kwh,
  }));
  const inputSeries = source?.series.map((r, i) => ({
    ...r,
    price: market?.prices_krw_kwh[i],
  }));
  return (
    <div className="ess-workspace" aria-busy={busy}>
      <form onSubmit={submit} noValidate>
        <fieldset disabled={busy} className="ess-fieldset">
          <Panel title="발전소 · 날짜 · 예측 모델">

            <div className="ess-selection">
              <label>
                발전소 검색
                <input
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="연속 실측 확인 발전소 검색"
                />
              </label>
              <label>
                <span className="ess-field-label">발전소 <small>{options.loading ? "조회 중…" : options.error ? "조회 실패" : search.trim() ? `검색 ${plantChoices.length}개 / 전체 ${options.data?.plants.length || 0}개` : `선택 가능 ${options.data?.plants.length || 0}개`}</small></span>
                <select
                  aria-label="발전소"
                  value={selection.scope}
                  disabled={!entries.length}
                  onChange={(e) =>
                    choose(
                      resolve(e.target.value, selection.date, selection.model),
                    )
                  }
                >
                  {!entries.length && (
                    <option value="">연속 실측 조건을 충족한 발전소 없음</option>
                  )}
                  {plantChoices.map((p) => (
                    <option value={p.id} key={p.id}>
                      {p.name} · {p.id}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                <span>예측일</span>
                <DateNavigator
                  label="ESS 예측일"
                  value={selection.date}
                  max={day(1)}
                  onChange={(date) =>
                    choose(
                      resolve(selection.scope, date, selection.model),
                    )
                  }
                />
              </label>
              <label>
                예측 모델
                <select
                  aria-label="예측 모델"
                  value={selection.model}
                  disabled={!modelChoices.length}
                  onChange={(e) =>
                    choose({ ...selection, model: e.target.value })
                  }
                >
                  {!modelChoices.length && <option value={selection.model}>해당 날짜의 예측 없음</option>}
                  {modelChoices.map((id) => (
                    <option key={id}>{id}</option>
                  ))}
                </select>
              </label>
            </div>
            {options.loading && (
              <p className="workspace-note" role="status">
                저장된 예측 목록 조회 중…
              </p>
            )}
            {options.error && (
              <p className="error" role="alert">
                {options.error}
              </p>
            )}
            {!options.loading && entries.length > 0 && selection.date && !chosen && (
              <p className="workspace-note" role="status">{selection.date}에 저장된 예측이 없습니다. 좌우 버튼으로 다른 날짜를 조회하세요.</p>
            )}
            {!options.loading && !options.error && !entries.length && (
              <p className="workspace-note">
                연속 실측 조건과 24시간 예측 조건을 모두 충족한 발전소가 없습니다.
                실측이 부족하거나 오래된 발전소는 ESS 대상에서 제외합니다.
              </p>
            )}
            {loading && (
              <p className="workspace-note" role="status">
                선택한 발전량 예측과 SMP 조회 중…
              </p>
            )}
            {loadError && (
              <p className="error" role="alert">
                {loadError}
              </p>
            )}
            {source && (
              <div className="ess-data-status">
                <div>
                  <span>예측 발전량</span>
                  <strong>
                    {fmt(
                      source.series.reduce((sum, r) => sum + r.forecast_kwh, 0),
                      2,
                    )}{" "}
                    kWh
                  </strong>
                </div>
                <div>
                  <span>실측</span>
                  <strong>{source.actual_hours}/24시간</strong>
                </div>
                <div>
                  <span>
                    {source.smp_zone === "jeju" ? "제주" : "육지"} SMP
                  </span>
                  <strong>{market?.hours || 0}/24시간</strong>
                </div>
                <div>
                  <span>예측 입력 기준</span>
                  <strong>{time(source.cutoff_at)}</strong>
                </div>
              </div>
            )}
            {source && !market?.complete && (
              <p className="quality-warning">
                {source.target_date} SMP 미확보 시간:{" "}
                {market?.missing_hours.join(", ") || "조회 중"}. 가격 수집 후
                계산할 수 있습니다.
              </p>
            )}
          </Panel>
          <Panel title="ESS 설정">
            <div className="ess-presets"><span>정격 운전시간 · 1시간 고정</span><button type="button" className="button secondary" onClick={() => change(() => { setBattery({ ...defaults }); setUncertainty(0.3); })}>기본값 복원</button></div>
            <p className="workspace-note">기본값은 충·방전 효율 100%, 열화비용 0원의 손실 없는 비교용 가정입니다.</p>
            <div className="ess-settings">
              {fields.slice(0, 3).map(batteryField)}
            </div>
            <details className="ess-advanced">
              <summary>효율 {fmt(Number(battery.charge_efficiency)*100)}% / {fmt(Number(battery.discharge_efficiency)*100)}% · SOC {fmt(Number(battery.min_soc)*100)}~{fmt(Number(battery.max_soc)*100)}% · 열화비용 설정</summary>
              <div className="ess-settings">
                {fields.slice(3).map(batteryField)}
                <label>
                  표본 부족 시 상대 표준편차
                  <span className="ess-input-unit">
                    <input
                      required
                      type="number"
                      min="0"
                      max="1"
                      step="0.01"
                      value={uncertainty}
                      onChange={(e) =>
                        change(() => setUncertainty(e.target.value))
                      }
                    />
                    <span>0~1</span>
                  </span>
                </label>
              </div>
              <p className="workspace-note">
                시작·종료 SOC는 최소 SOC로 동일합니다. 과거 사전 예측 오차가 충분하면 분포 폭을 자동 추정하고,
                부족하면 위 표준편차 가정을 사용합니다. 열화비용은 AC측 충전량과
                방전량의 합에 적용합니다.
              </p>
            </details>
            <p className="workspace-note">가용 에너지 {fmt(Number(battery.capacity_kwh)*(Number(battery.max_soc)-Number(battery.min_soc)),1)}kWh · 최대 출력 방전 약 {fmt(Number(battery.capacity_kwh)*(Number(battery.max_soc)-Number(battery.min_soc))*Number(battery.discharge_efficiency)/Number(battery.discharge_kw),2)}시간. 정격 운전시간은 총용량÷출력 기준입니다. 열화비용 {fmt(Number(battery.degradation_krw_per_kwh),2)}원/kWh는 충전·방전 처리량 모두에 적용하는 가정값입니다.</p>
            <div className="ess-submit">
              <p className={blockedReason ? "quality-warning" : "workspace-note"} role="status">{blockedReason || "계산 가능 · 태양광 충전 전용 · 수집 SMP 자동 적용"}</p>
              <button
                className="button"
                type="submit"
                disabled={!ready || busy}
              >
                {busy ? "계산 중…" : "운영 수익 계산"}
              </button>
            </div>
          </Panel>
        </fieldset>
      </form>
      <div ref={resultAnchor} className="ess-result-anchor" />
      {!result && !busy && <div className="ess-result-placeholder"><strong>운영 결과</strong><p>{blockedReason || "ESS 설정을 확인하고 ‘운영 수익 계산’을 누르면 추가 이익과 충방전 계획을 보여줍니다."}</p></div>}
      {busy && (
        <div className="ess-calculation-status" role="status" aria-live="polite">
          <span className="ess-spinner" aria-hidden="true" />
          <div><strong>계산 중…</strong><p>발전량 확률분포로 SDP를 계산하고 있습니다. 완료된 24시간 결과를 검증한 뒤 SOC·충방전·수익에 반영합니다.</p></div>
        </div>
      )}
      {result && !busy && (
        <p className="workspace-note" role="status">계산 완료 · 24시간 결과·SOC 제약·확률 합 검증 후 적용 · {time(result.completedAt)}</p>
      )}
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {result && !busy && (
        <>
          <div className="ess-result-nav" role="group" aria-label="ESS 결과 보기"><button className={`button ${resultTab==="profit"?"":"secondary"}`} onClick={() => setResultTab("profit")}>수익 · 운영 결과</button><button className={`button ${resultTab==="policy"?"":"secondary"}`} onClick={() => setResultTab("policy")}>행동 정책표</button></div>
          <div className="ess-results-heading">
            <div>
              <h2>즉시 판매 대비 운영이익</h2>
              <p>{result.inputNote}</p>
              <p>{result.price_source.label}</p>
            </div>
            <div className="ess-tabs">
              <button
                className={`button ${view === "forecast" ? "" : "secondary"}`}
                onClick={() => setView("forecast")}
              >
                예측 경로
              </button>
              <button
                className={`button ${view === "actual" ? "" : "secondary"}`}
                disabled={!result.actual}
                onClick={() => setView("actual")}
              >
                실측 경로{!result.actual && " · 대기"}
              </button>
            </div>
          </div>
          <p className="workspace-note">
            {view === "forecast"
              ? "중앙 예측 발전량 경로를 재현한 모의 수익입니다. 실제 실현 수익이 아닙니다."
              : "실측을 순서대로 관측하며 기존 정책으로 운영한 모의 수익입니다. 실제 ESS 운전 기록이 아닙니다."}{" "}
            모든 금액은 표시된 판매가격 출처를 적용합니다.
          </p>
          <div className="ess-stats">
            <Stat
              label="ESS 없이 즉시 판매"
              value={fmt(shown.immediate_revenue_krw, 0)}
              unit="원"
              note="동일한 발전량을 발생 시간에 모두 판매"
            />
            <Stat
              label="ESS 적용 순수익"
              value={fmt(shown.ess_net_krw, 0)}
              unit="원"
              note={`판매 ${fmt(shown.ess_revenue_krw, 0)}원 − 열화 ${fmt(shown.degradation_krw, 0)}원`}
            />
            <Stat
              label="추가 운영이익"
              value={`${shown.incremental_profit_krw > 0 ? "+" : ""}${fmt(shown.incremental_profit_krw, 0)}`}
              unit="원"
              note={
                shown.incremental_pct == null
                  ? "기준 수익이 0 이하라 증감률을 표시하지 않습니다."
                  : `즉시 판매 대비 ${fmt(shown.incremental_pct, 4)}%`
              }
            />
            <Stat
              label="충전 / 방전량"
              value={`${fmt(shown.charge_kwh)} / ${fmt(shown.discharge_kwh)}`}
              unit="kWh"
              note={`저장 손실 ${fmt(shown.loss_kwh)}kWh · SOC ${fmt(shown.initial_soc_pct)}% → 최대 ${fmt(shown.dispatch?.max_soc_pct)}% → ${fmt(shown.final_soc_pct)}%`}
            />
          </div>
          {resultTab === "policy" ? <EssPolicyTable result={result} path={shown} onDownload={download}/> : <>
          {shown.dispatch && (
            <Panel title={shown.dispatch.status === "idle" ? "운영 상태 · 대기" : "운영 상태 · 충방전"}>
              <p role="status">{shown.dispatch.message}</p>
              <p className="workspace-note">
                태양광으로만 충전하며 밤의 싼 계통 전기를 구매해 충전하지 않습니다.
                시작·종료 SOC는 {fmt(shown.initial_soc_pct)}%로 동일합니다.
                충·방전 왕복 효율은 {fmt(shown.dispatch.round_trip_efficiency * 100, 2)}%입니다.
              </p>
              {shown.dispatch.reason_code === "not_profitable" && shown.dispatch.best_pair && (
                <p className="workspace-note">
                  태양광 충전이 가능한 시각 중 가장 유리한 가격차도,
                  {" "}{String(shown.dispatch.best_pair.charge_hour).padStart(2, "0")}:00의
                  즉시 판매가격 {fmt(shown.dispatch.best_pair.charge_price_krw_kwh, 2)}원/kWh에 비해
                  {" "}{String(shown.dispatch.best_pair.discharge_hour).padStart(2, "0")}:00의
                  판매가격은 {fmt(shown.dispatch.best_pair.discharge_price_krw_kwh, 2)}원/kWh입니다.
                  손실·열화비용을 보전하려면 이후 판매가격이
                  {" "}{fmt(shown.dispatch.best_pair.break_even_sale_price_krw_kwh, 2)}원/kWh를 넘어야 합니다.
                </p>
              )}
            </Panel>
          )}
          <Panel
            title="충·방전과 배터리 잔량"
            action={
              <button
                className="button secondary"
                onClick={() => download(`ess-${view}.csv`, shown.series)}
              >
                운영 결과 CSV
              </button>
            }
          >
            <div className="ess-chart">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={series}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="hour" minTickGap={25} />
                  <YAxis yAxisId="energy" unit=" kWh" />
                  <YAxis
                    yAxisId="soc"
                    orientation="right"
                    domain={[0, 100]}
                    unit="%"
                  />
                  <Tooltip formatter={(v) => fmt(v, 2)} />
                  <Legend />
                  <Bar
                    yAxisId="energy"
                    dataKey="charge_kwh"
                    name="충전 kWh"
                    fill="#82a98c"
                  />
                  <Bar
                    yAxisId="energy"
                    dataKey="discharge"
                    name="방전 kWh (음수 표시)"
                    fill="#d4a65b"
                  />
                  <Line
                    yAxisId="soc"
                    dataKey="soc_pct"
                    name="시간말 SOC %"
                    type="stepAfter"
                    stroke="#3c6b4a"
                    dot={false}
                    strokeWidth={2}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
            <p className="workspace-note">
              충·방전량 전용 눈금입니다. 발전량의 큰 값에 배터리 동작이 묻히지 않도록 분리했습니다.
              SOC는 각 시간 종료 시점의 잔량입니다.
            </p>
          </Panel>
          <Panel title="시간별 판매 수익">
            <div className="ess-chart">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={series}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="hour" minTickGap={25} />
                  <YAxis yAxisId="revenue" />
                  <YAxis yAxisId="price" orientation="right" />
                  <Tooltip formatter={(v) => fmt(v, 2)} />
                  <Legend />
                  <Bar
                    yAxisId="revenue"
                    dataKey="immediate_revenue_krw"
                    name="즉시 판매 원"
                    fill="#aebbc1"
                  />
                  <Bar
                    yAxisId="revenue"
                    dataKey="ess_net_krw"
                    name="ESS 순수익 원"
                    fill="#648b6d"
                  />
                  <Line
                    yAxisId="price"
                    dataKey="price_krw_kwh"
                    name="판매가격 원/kWh"
                    stroke="#bc8c46"
                    dot={false}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </Panel>
          </>}
        </>
      )}
      {source && <details className="ess-details ess-diagnostics" open={diagnosticsOpen} onToggle={e => setDiagnosticsOpen(e.currentTarget.open)}><summary>입력 발전량 · SMP 확인</summary>{diagnosticsOpen && <>
      {source && (
        <div className="ess-input-content">
          <p className="workspace-note">
            {source.unit_basis} · {source.target_date} · {source.model_id}
          </p>
          <div className="ess-chart">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={inputSeries}>
                <CartesianGrid strokeDasharray="3 3" />
                <XAxis dataKey="hour" minTickGap={25} />
                <YAxis yAxisId="energy" />
                <YAxis yAxisId="price" orientation="right" />
                <Tooltip formatter={(v) => fmt(v, 2)} />
                <Legend />
                <Line
                  yAxisId="energy"
                  dataKey="forecast_kwh"
                  name="예측 발전량 kWh"
                  stroke="#3c6b4a"
                  dot={false}
                />
                <Line
                  yAxisId="energy"
                  dataKey="actual_kwh"
                  name="실측 발전량 kWh"
                  stroke="#658db1"
                  dot={false}
                  connectNulls={false}
                />
                <Line
                  yAxisId="price"
                  dataKey="price"
                  name="SMP 원/kWh"
                  stroke="#bc8c46"
                  dot={false}
                  connectNulls={false}
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>시각</th>
                  <th>예측 kWh</th>
                  <th>실측 kWh</th>
                  <th>SMP 원/kWh</th>
                </tr>
              </thead>
              <tbody>
                {inputSeries.map((r) => (
                  <tr key={r.hour}>
                    <th>{r.hour}</th>
                    <td>{fmt(r.forecast_kwh, 3)}</td>
                    <td>{fmt(r.actual_kwh, 3)}</td>
                    <td>{fmt(r.price, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      </>}</details>}
    </div>
  );
}
