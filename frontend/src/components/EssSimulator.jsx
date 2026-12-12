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
import "./ess.css";

const defaults = {
  capacity_kwh: 200,
  charge_kw: 50,
  discharge_kw: 50,
  charge_efficiency: 0.95,
  discharge_efficiency: 0.95,
  min_soc: 0.1,
  max_soc: 0.9,
  degradation_krw_per_kwh: 10,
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
    return {
      ...defaults,
      ...JSON.parse(localStorage.getItem("solar-ess-battery-v1") || "{}"),
    };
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
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState("forecast");
  const [policyHour, setPolicyHour] = useState(12);
  const selectionVersion = useRef(0);
  function resolve(scope, date, model, index = options.data) {
    const forecasts = index?.forecasts || [];
    const plantEntries = forecasts.filter((f) => f.scope_id === scope);
    const dates = [...new Set(plantEntries.map((f) => f.target_date))]
      .sort()
      .reverse();
    const chosenDate = dates.includes(date)
      ? date
      : dates.includes(day())
        ? day()
        : dates[0] || "";
    const models =
      index?.model_ids.filter((id) =>
        plantEntries.some(
          (f) => f.target_date === chosenDate && f.model_id === id,
        ),
      ) || [];
    return {
      scope,
      date: chosenDate,
      model: models.includes(model) ? model : models[0] || "",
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
  useEffect(() => {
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
    (async () => {
      try {
        const data = await requestJson(`ess/forecasts/${chosen.key}`, {
          signal: controller.signal,
        });
        const prices = await requestJson(
          `ess/prices?target_date=${data.target_date}&zone=${data.smp_zone}`,
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          setSource(data);
          setMarket(prices);
        }
      } catch (e) {
        if (!controller.signal.aborted) setLoadError(e.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, [chosen?.key, revision]);
  const dateChoices = [
    ...new Set(
      entries
        .filter((f) => f.scope_id === selection.scope)
        .map((f) => f.target_date),
    ),
  ]
    .sort()
    .reverse();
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
  const ready = !options.loading && !options.error && !loading && !!chosen &&
    source?.key === chosen.key && source?.actual_coverage?.eligible && market?.complete;
  function change(fn) {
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
    if (!ready) return;
    const version = selectionVersion.current;
    try {
      if (Number(battery.max_soc) <= Number(battery.min_soc))
        throw new Error("최대 SOC는 최소 SOC보다 커야 합니다.");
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
      });
      if (version !== selectionVersion.current) return;
      setResult({
        ...data,
        inputNote: `${source.plant.name} · ${source.target_date} · ${source.model_id}`,
      });
      setView("forecast");
      try {
        localStorage.setItem(
          "solar-ess-battery-v1",
          JSON.stringify(payload.battery),
        );
      } catch {
        /* Optional storage. */
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  function batteryField([key, label, unit, min, max, step]) {
    return (
      <label key={key}>
        {label}
        <span className="ess-input-unit">
          <input
            required
            type="number"
            min={min}
            max={max}
            step={step}
            value={battery[key]}
            onChange={(e) =>
              change(() => setBattery({ ...battery, [key]: e.target.value }))
            }
          />
          <span>{unit}</span>
        </span>
      </label>
    );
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
    <div className="ess-workspace">
      <form onSubmit={submit}>
        <fieldset disabled={busy} className="ess-fieldset">
          <Panel title="연속 실측 확인 발전소 · 예측 모델">
            <p className="workspace-note">
              최근 7개 완료일에 매일 24시간 실측과 양수 발전이 확인되고,
              마지막 실측이 48시간 이내인 발전소만 ESS 대상으로 표시합니다.
              {options.data && ` 조건 충족 ${options.data.plants.length}개 · 제외 ${options.data.excluded_count || 0}개`}
            </p>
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
                예측일
                <select
                  value={selection.date}
                  disabled={!dateChoices.length}
                  onChange={(e) =>
                    choose(
                      resolve(selection.scope, e.target.value, selection.model),
                    )
                  }
                >
                  {dateChoices.map((d) => (
                    <option key={d}>{d}</option>
                  ))}
                </select>
              </label>
              <label>
                예측 모델
                <select
                  value={selection.model}
                  disabled={!modelChoices.length}
                  onChange={(e) =>
                    choose({ ...selection, model: e.target.value })
                  }
                >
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
            <div className="ess-settings">
              {fields.slice(0, 3).map(batteryField)}
            </div>
            <details className="ess-advanced">
              <summary>효율 · SOC · 열화비용 · 예측 오차 설정</summary>
              <div className="ess-settings">
                {fields.slice(3).map(batteryField)}
                <label>
                  발전량 변동 폭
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
                시작·종료 SOC는 최소 SOC로 동일합니다. 변동 폭은 시간별 3점
                분포(25%·50%·25%)의 가정입니다. 열화비용은 AC측 충전량과
                방전량의 합에 적용합니다.
              </p>
            </details>
            <div className="ess-submit">
              <p>태양광 충전 전용 · 수집 SMP 자동 적용 · 즉시 판매와 비교</p>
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
      {error && (
        <div className="error" role="alert">
          {error}
        </div>
      )}
      {source && (
        <details className="ess-details ess-input-details">
          <summary>선택한 발전량 · SMP 확인</summary>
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
        </details>
      )}
      {result && (
        <>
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
                  : `즉시 판매 대비 ${fmt(shown.incremental_pct, 2)}%`
              }
            />
            <Stat
              label="충전 / 방전량"
              value={`${fmt(shown.charge_kwh)} / ${fmt(shown.discharge_kwh)}`}
              unit="kWh"
              note={`저장 손실 ${fmt(shown.loss_kwh)}kWh · 종료 SOC ${fmt(shown.final_soc_pct)}%`}
            />
          </div>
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
                  <YAxis yAxisId="energy" />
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
                    yAxisId="energy"
                    dataKey="generation_kwh"
                    name="발전량 kWh"
                    stroke="#658db1"
                    dot={false}
                  />
                  <Line
                    yAxisId="soc"
                    dataKey="soc_pct"
                    name="SOC %"
                    stroke="#3c6b4a"
                    dot={false}
                    strokeWidth={2}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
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
          <Panel title="시간별 운영 내역">
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {[
                      "시각",
                      "발전 kWh",
                      "가격 원/kWh",
                      "충전 kWh",
                      "방전 kWh",
                      "판매 kWh",
                      "종료 SOC",
                      "즉시 판매 원",
                      "ESS 순수익 원",
                    ].map((v) => (
                      <th key={v}>{v}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {series.map((r) => (
                    <tr key={r.hour}>
                      <th>{r.hour}</th>
                      {[
                        r.generation_kwh,
                        r.price_krw_kwh,
                        r.charge_kwh,
                        r.discharge_kwh,
                        r.sold_kwh,
                      ].map((v, i) => (
                        <td key={i}>{fmt(v, 2)}</td>
                      ))}
                      <td>{fmt(r.soc_pct)}%</td>
                      <td>{fmt(r.immediate_revenue_krw, 0)}</td>
                      <td>{fmt(r.ess_net_krw, 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
          <details className="ess-details">
            <summary>SDP 행동 정책표와 계산 가정</summary>
            <div className="ess-policy-header">
              <label>
                정책 시간
                <select
                  value={policyHour}
                  onChange={(e) => setPolicyHour(Number(e.target.value))}
                >
                  {Array.from({ length: 24 }, (_, i) => (
                    <option key={i} value={i}>
                      {String(i).padStart(2, "0")}:00
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="button secondary"
                onClick={() => download("ess-policy.csv", result.policy)}
              >
                전체 정책표 CSV
              </button>
            </div>
            <p>
              현재 SOC와 관측된 발전량에 따라 행동을 선택합니다.
              낮음·중앙·높음은 입력 예측값에 대한 시나리오입니다. 종료 SOC에
              도달할 수 없는 상태는 제외합니다.
            </p>
            <div className="table-wrap ess-policy-table">
              <table>
                <thead>
                  <tr>
                    <th>시작 SOC</th>
                    <th>현재 발전량 시나리오</th>
                    <th>행동</th>
                    <th>충전 kWh</th>
                    <th>방전 kWh</th>
                  </tr>
                </thead>
                <tbody>
                  {result.policy
                    .filter((r) => r.hour_index === policyHour)
                    .map((r, i) => (
                      <tr key={i}>
                        <td>{fmt(r.soc_pct, 2)}%</td>
                        <td>{r.pv_scenario}</td>
                        <td>{r.action}</td>
                        <td>{fmt(r.charge_kwh, 2)}</td>
                        <td>{fmt(r.discharge_kwh, 2)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
            <ul>
              {result.assumptions.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
            <p>
              알고리즘: {result.algorithm} · SOC 가치함수 선형보간 · 기본 격자{" "}
              {result.soc_steps}개 및 종료 SOC 도달 경계. 정책표 사이 SOC도
              연속값으로 계산합니다.
            </p>
          </details>
        </>
      )}
    </div>
  );
}
