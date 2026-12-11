import React, { useEffect, useState } from "react";
import { ResponsiveContainer, LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, Legend } from "recharts";
import { Panel, Stat, fmt, day } from "./WorkspaceShared";
import { requestJson } from "../api";
import { QualityBadge, QualityNotice } from "./GenerationQuality";

const statuses = { queued: "실행 대기", running: "예측 중", completed: "저장 완료", partial: "일부 완료", failed: "실행 실패" };
const colors = ["#4f7956", "#bb8849", "#6788b2", "#9676ac", "#bc6b69", "#4c9997", "#9c9a48", "#847769"];
const timeLabel = (v) => v ? new Date(v).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", hour12: false }) : "—";

async function api(path, options = {}) {
  return requestJson(`prediction-lab/${path}`, options);
}
function useLab(path, revision = 0, interval = 5000) {
  const [state, setState] = useState({ path: null, data: null, error: "" });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController(); let active = true, busy = false;
    const refresh = async () => { if (busy || document.hidden) return; busy = true; try { const data = await api(path, { signal: controller.signal }); if (active) setState({ path, data, error: "" }); } catch (e) { if (active && e.name !== "AbortError") setState((old) => ({ ...old, path, error: e.message })); } finally { busy = false; } };
    refresh(); const timer = setInterval(refresh, interval); document.addEventListener("visibilitychange", refresh);
    return () => { active = false; controller.abort(); clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [path, revision, interval]);
  return state.path === path ? state : { data: null, error: "" };
}
function writeRun(id) { const query = new URLSearchParams(window.location.search); query.set("run", id); window.history.replaceState({}, "", `${window.location.pathname}?${query}`); }

export function PredictionOverview({ navigate, revision }) {
  const list = useLab("experiments?limit=6", revision, 10000);
  const experiments = list.data?.experiments || [];
  function openRun(run) { writeRun(run.id); navigate("results", false); }
  return <div className="prediction-lab">
    <section className="prediction-intro"><div><span className="eyebrow">PREDICT · RECORD · COMPARE</span><h2>예측을 남기고,<br />실측으로 확인하세요.</h2><p>같은 발전소와 기상예보로 여러 모델을 실행하고, 저장된 예측을 실제 발전량과 비교합니다.</p></div><div className="prediction-intro-actions"><button className="button" onClick={() => navigate("forecast", false)}>새 예측 실행 →</button><button className="button secondary" onClick={() => navigate("results", false)}>저장 결과 비교</button></div></section>
    <div className="prediction-steps"><article><span>01</span><h3>조건과 모델 선택</h3><p>발전소·날짜를 정하고 비교할 모델을 함께 선택합니다.</p></article><article><span>02</span><h3>실제 모델로 예측</h3><p>사용한 예보와 모델 설정, 시간별 결과를 DB에 저장합니다.</p></article><article><span>03</span><h3>실측 도착 후 평가</h3><p>같은 시간 구간의 MAE·WAPE와 예측 편향을 비교합니다.</p></article></div>
    <Panel title="최근 예측 실험" action={<button className="text-button" onClick={() => navigate("results", false)}>전체 기록 →</button>}><HistoryRows experiments={experiments} onSelect={openRun}/>{list.error && <p role="alert" className="error">{list.error}</p>}</Panel>
  </div>;
}

function HistoryRows({ experiments, onSelect, selected }) {
  if (!experiments.length) return <div className="prediction-empty"><strong>아직 저장한 예측 실험이 없습니다.</strong><p>예측 실행에서 발전소와 모델을 선택해 첫 결과를 저장하세요.</p></div>;
  return <div className="prediction-history">{experiments.map((run) => <button className={selected === run.id ? "active" : ""} key={run.id} onClick={() => onSelect(run)}><div><strong>{run.plant.name}</strong><QualityBadge quality={run.plant.data_quality}/><span>{run.target_date} · {run.input_mode === "live" ? "최신 예보 실험" : "과거 예보 재현"}</span></div><div><span>{run.model_ids.join(" · ")}</span><small>{timeLabel(run.created_at)}</small></div><span className={`lab-status ${run.status}`}>{statuses[run.status] || run.status}</span></button>)}</div>;
}

export default function PredictionLab({ view, revision, navigate }) {
  const [refresh, setRefresh] = useState(0), [runId, setRunId] = useState(() => new URLSearchParams(window.location.search).get("run") || "");
  const options = useLab("options", revision + refresh, 10000), history = useLab("experiments", revision + refresh);
  const detail = useLab(runId ? `experiments/${encodeURIComponent(runId)}` : null, revision + refresh, 3000);
  useEffect(() => { if (view === "results" && !runId && history.data?.experiments.length) setRunId(history.data.experiments[0].id); }, [view, runId, history.data]);
  function select(run) { setRunId(run.id); writeRun(run.id); }
  return <div className="prediction-lab">
    {view === "forecast" && (options.data ? <RunForm key="run-form" options={options.data} onCreated={(run) => { select(run); setRefresh((n) => n + 1); }} /> : <p role="status">실행 가능한 모델과 발전소를 불러오고 있습니다…</p>)}
    {options.error && <p className="error" role="alert">{options.error}</p>}
    {view === "results" && <Panel title="저장된 예측 실험" action={<button className="button secondary" onClick={() => navigate("forecast", false)}>+ 새 예측</button>}><label className="filter-field"><span>비교할 실행 기록</span><select aria-label="비교할 실행 기록" value={runId} onChange={(e) => { setRunId(e.target.value); writeRun(e.target.value); }}><option value="">실험 선택</option>{(history.data?.experiments || []).map((run) => <option key={run.id} value={run.id}>{run.target_date} · {run.plant.name} · {run.model_ids.join(" / ")} · {statuses[run.status]}</option>)}</select></label></Panel>}
    {detail.error && <p className="error" role="alert">{detail.error}</p>}
    {detail.data && <RunResult key={detail.data.id} run={detail.data}/>}
    {!runId && view === "results" && <div className="prediction-empty"><strong>비교할 예측 기록이 없습니다.</strong><p>실제 모델을 실행해 결과를 저장하면 이곳에서 실측과 비교할 수 있습니다.</p></div>}
    <details className="lab-history-details" open={view === "results" && !runId}><summary>실행 기록 보기 · {history.data?.experiments.length || 0}건</summary><HistoryRows experiments={history.data?.experiments || []} onSelect={select} selected={runId}/></details>
  </div>;
}

function RunForm({ options, onCreated }) {
  const initial = options.models.filter((m) => ["Ver2_1", "Ver3_1", "Ver4_1"].includes(m.id)).map((m) => m.id);
  const [models, setModels] = useState(initial.length ? initial : options.models.slice(-2).map((m) => m.id));
  const [scope, setScope] = useState(options.recommended_scope || ""), [date, setDate] = useState(options.tomorrow || day(1));
  const [mode, setMode] = useState("live"), [query, setQuery] = useState(""), [refreshWeather, setRefreshWeather] = useState(true);
  const [busy, setBusy] = useState(false), [error, setError] = useState("");
  const selectedModels = options.models.filter((m) => models.includes(m.id));
  const eligible = options.plants.filter((plant) => selectedModels.every((m) => m.scope_ids.includes(plant.id)));
  const availablePlants = eligible.filter((p) => `${p.name} ${p.id}`.toLowerCase().includes(query.toLowerCase()));
  useEffect(() => { if (!eligible.some((p) => p.id === scope)) setScope(eligible[0]?.id || ""); }, [models.join(","), options.models.length]);
  const availability = useLab(scope ? `availability?${new URLSearchParams({ scope_id: scope, target_date: date, input_mode: mode })}` : null, 0, 15000);
  async function submit(event) {
    event.preventDefault(); setError(""); setBusy(true);
    try { const run = await api("experiments", { method: "POST", body: JSON.stringify({ scope_id: scope, target_date: date, model_ids: models, input_mode: mode, refresh_weather: mode === "live" && refreshWeather }) }); onCreated(run); }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  function changeDate(value) { setDate(value); setMode(value < options.today ? "archive" : "live"); }
  return <Panel title="예측 조건 설정" eyebrow="NEW PREDICTION" action={<span className={`lab-worker ${options.worker_ready ? "ready" : ""}`}><i/>{options.worker_ready ? "실행기 연결됨" : "실행기 연결 대기"}</span>}>
    <form onSubmit={submit}><div className="lab-form-grid"><label className="filter-field"><span>발전소 검색</span><input aria-label="예측 발전소 검색" placeholder="발전소 이름 또는 ID" value={query} onChange={(e) => setQuery(e.target.value)}/></label><label className="filter-field lab-plant-field"><span>예측할 발전소 · 선택 모델 공통 학습 자원 {eligible.length}개</span><select aria-label="예측할 발전소" value={scope} onChange={(e) => setScope(e.target.value)}>{!availablePlants.some((p) => p.id === scope) && eligible.find((p) => p.id === scope) && <option value={scope}>{eligible.find((p) => p.id === scope).name}</option>}{availablePlants.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.id}{["anomaly", "hold"].includes(p.data_quality?.status) ? ` · ${p.data_quality.label}` : ""}</option>)}</select></label><label className="filter-field"><span>예측 대상일 · KST</span><input aria-label="예측 대상일" type="date" value={date} max={day(7)} onChange={(e) => { if (e.target.value) changeDate(e.target.value); }}/></label></div>
      <div className="lab-source-bar"><span className="quiet-badge">{mode === "live" ? "최신 예보 실험" : "과거 예보 재현"}</span>{mode === "live" ? <label><input type="checkbox" checked={refreshWeather} onChange={(e) => setRefreshWeather(e.target.checked)}/> 실행 전 선택 지점의 JMA·GFS 최신 예보 갱신</label> : <span>보관된 고정 24·48시간 전 예보로 다시 실행합니다.</span>}{availability.data?.latest_archive_date && <button type="button" className="text-button" onClick={() => changeDate(availability.data.latest_archive_date)}>최근 공통 과거 예보 · {availability.data.latest_archive_date}</button>}</div>
      <fieldset className="lab-model-fieldset"><legend>비교할 모델 <span>{models.length}개 선택</span></legend><div className="lab-model-choices">{options.models.map((model) => <label key={model.id} className={models.includes(model.id) ? "selected" : ""}><input type="checkbox" checked={models.includes(model.id)} disabled={busy} onChange={() => setModels((old) => old.includes(model.id) ? old.filter((m) => m !== model.id) : [...old, model.id])}/><span><strong>{model.id}</strong><small>{model.weighting_mode === "fixed" ? "저장한 고정 비중" : "학습된 동적 비중"}</small></span></label>)}</div></fieldset>
      <QualityNotice quality={options.plants.find(p => p.id === scope)?.data_quality}/><div className="lab-form-bottom"><div><p>현재 저장 예보 · JMA {availability.data?.coverage?.jma_gsm ?? "—"}/24h · GFS {availability.data?.coverage?.gfs_global ?? "—"}/24h</p><small>예보·모델 설정은 실행마다 고정해 DB에 저장합니다. 실측은 예측 입력에 사용하지 않습니다.</small></div><button className="button" type="submit" disabled={busy || !scope || !models.length || !options.worker_ready}>{busy ? "실험 저장 중…" : `선택한 ${models.length}개 모델로 예측 →`}</button></div>
      {!options.worker_ready && <p className="workspace-note">예측 실행기가 연결되면 실행할 수 있습니다.</p>}{error && <p role="alert" className="error">{error}</p>}
    </form>
  </Panel>;
}

function RunResult({ run }) {
  const [visible, setVisible] = useState(null);
  const shown = visible || run.model_ids;
  const complete = run.models.filter((m) => m.status === "completed");
  const pending = ["queued", "running"].includes(run.status);
  return <>
    <div className="lab-run-heading"><div><span className="eyebrow">SAVED EXPERIMENT</span><h2>{run.plant.name} <span>· {run.target_date}</span></h2><p>{run.input_mode === "live" ? "최신 예보 실험" : "과거 예보 재현"} · {run.models.length}개 모델 · 실행 {timeLabel(run.created_at)}</p></div><span className={`lab-status ${run.status}`}>{statuses[run.status]}</span></div>
    <QualityNotice quality={run.plant.data_quality}/>{run.error && <p className="error" role="alert">{run.error}</p>}
    <section className="kpis"><Stat label="예측 저장 모델" value={`${complete.length}/${run.models.length}`} note={pending ? "모델별 결과를 순서대로 저장하고 있습니다" : "실행 당시 모델 설정으로 고정된 기록"} accent="green"/><Stat label="실측 확보" value={`${run.actual_hours}/24`} unit="시간" note="미수집 시간은 0으로 채우지 않습니다"/><Stat label="공통 평가 구간" value={run.paired_hours} unit="시간" note="완료 모델 모두의 예측과 실측이 있는 구간"/><Stat label="예보 기준시각" value={run.cutoff_at ? new Date(run.cutoff_at).toLocaleTimeString("ko-KR", {timeZone:"Asia/Seoul",hour:"2-digit",minute:"2-digit",hour12:false}) : "준비 중"} note={run.cutoff_at ? timeLabel(run.cutoff_at).split(" ").slice(0,3).join(" ") : "예보를 수집하고 입력을 고정합니다"}/></section>
    <Panel title="시간별 예측과 실제 발전량" action={<span className="quiet-badge">{run.unit}</span>}>
      <div className="lab-chart">{complete.length || run.actual_hours ? <ResponsiveContainer width="100%" height="100%"><LineChart data={run.series} margin={{top:12,right:25,left:5,bottom:10}}><CartesianGrid vertical={false} stroke="#e5eadf" strokeDasharray="3 4"/><XAxis dataKey="hour" interval={2} tickLine={false} axisLine={false} tick={{fontSize:11,fill:"#7d8c70"}}/><YAxis width={65} tickLine={false} axisLine={false} tick={{fontSize:11,fill:"#7d8c70"}}/><Tooltip formatter={(v,name)=>[`${fmt(v,3)} ${run.unit}`,name]}/><Legend wrapperStyle={{fontSize:12,paddingTop:14}}/><Line type="linear" dataKey="actual" name="실제 발전량" stroke="#293b32" strokeWidth={3} dot={false} connectNulls={false} isAnimationActive={false}/>{run.models.filter((m)=>m.status==="completed" && shown.includes(m.model_id)).map((m)=><Line key={m.model_id} type="linear" dataKey={m.model_id} name={m.model_id} stroke={colors[run.model_ids.indexOf(m.model_id)%colors.length]} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false}/>)}</LineChart></ResponsiveContainer> : <div className="prediction-empty"><strong>{pending ? "실제 학습 모델로 예측하고 있습니다…" : "표시할 예측 결과가 없습니다."}</strong><p>{pending ? "완료된 모델부터 그래프와 비교표에 나타납니다." : "아래 모델별 실행 상태를 확인하세요."}</p></div>}</div>
      <p className="workspace-note">{run.actual_hours ? "실측이 확보된 시간의 값만 표시합니다." : "아직 실측이 없어 예측선만 표시합니다. 실측이 수집되면 비교 지표가 자동 갱신됩니다."} 발전량과 오차는 선택 발전소의 원천 단위입니다.</p>
    </Panel>
    <Panel title="모델별 결과 비교" eyebrow="SAME PLANT · SAME HOURS"><div className="table-wrap"><table className="lab-comparison-table"><thead><tr><th>표시 / 모델</th><th>실행 상태</th><th>예측 24h 합계</th><th>공통 MAE</th><th>WAPE</th><th>편향</th></tr></thead><tbody>{run.models.map((model,index)=><tr key={model.model_id}><th scope="row"><label><input type="checkbox" checked={shown.includes(model.model_id)} onChange={()=>setVisible(shown.includes(model.model_id)?shown.filter((m)=>m!==model.model_id):[...shown,model.model_id])}/><i style={{background:colors[index%colors.length]}}/>{model.model_id}</label><small>설정 revision {model.revision}</small></th><td><span className={`lab-status ${model.status}`}>{statuses[model.status]}</span>{model.error && <p className="lab-model-error">{model.error}</p>}</td><td>{model.predicted_hours===24?fmt(model.predicted_total,3):"—"}<small>{model.predicted_hours}/24h 저장</small></td><td>{fmt(model.metrics?.mae,3)}</td><td>{model.metrics?.wape==null?"—":`${fmt(model.metrics.wape,2)}%`}</td><td>{model.metrics?.bias==null?"—":`${model.metrics.bias>0?"+":""}${fmt(model.metrics.bias,3)}`}<small>{model.metrics?.bias>0?"평균 과대 예측":model.metrics?.bias<0?"평균 과소 예측":""}</small></td></tr>)}</tbody></table></div><p className="workspace-note">{run.paired_hours ? `모든 완료 모델을 동일한 ${run.paired_hours}시간으로 평가했습니다.` : "예측과 실측이 함께 확보되면 지표가 계산됩니다."} WAPE = 절대오차 합 ÷ 실측 절댓값 합 × 100. 실측 합이 0이면 오차율을 표시하지 않습니다.</p></Panel>
    <details className="lab-evidence"><summary>고정된 입력 예보와 실행 근거</summary><dl><dt>실험 ID</dt><dd>{run.id}</dd><dt>입력 SHA-256</dt><dd>{run.input_sha256 || "입력 준비 중"}</dd><dt>입력 계약</dt><dd>{run.input_snapshot?.input_policy || "준비 중"}</dd><dt>결측 처리</dt><dd>{run.input_snapshot?.missing_values || "—"}</dd><dt>동결 좌표</dt><dd>{run.input_snapshot?.location ? `${run.input_snapshot.location.latitude}, ${run.input_snapshot.location.longitude}` : "—"}</dd></dl><div className="table-wrap"><table><thead><tr><th>모델</th><th>실행 파일 SHA-256</th></tr></thead><tbody>{run.models.map((m)=><tr key={m.model_id}><th>{m.model_id}</th><td><code>{m.artifact_sha256 || "실행 대기"}</code></td></tr>)}</tbody></table></div><p className="workspace-note">입력은 실측 없이 고정됩니다. 과거 예보 재현 결과는 당시 실제 운영 예측 실적으로 간주하지 않습니다.</p></details>
  </>;
}
