import React, { useEffect, useState } from "react";
import { Panel, ResourceState, Stat, dateLabel, fmt, time, useResource } from "./WorkspaceShared";

const workerLabels = {running:"모델 실행 중", idle:"다음 작업 대기", receiving_weather:"기상예보 수신 중", freezing:"예측 입력 준비 중", error:"실행 오류"};
const providers = {koen_solar:"남동발전", kospo_solar:"남부발전", komipo_solar:"중부발전", iwest_generation:"서부발전", ewp_solar:"동서발전", kpx_smp:"전력거래소 SMP"};
const modes = {live_forecast:"최신 예보", historical_fixed_lead:"과거 예보", historical_archive:"과거 자료"};

function useDatabaseHealth(revision) {
  const [state, setState] = useState({loading:true, ready:false});
  useEffect(() => {
    let active = true, busy = false, controller;
    async function check() {
      if (busy || document.hidden) return;
      busy = true;
      controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 12000);
      try {
        const response = await fetch("/health/ready", {signal:controller.signal, cache:"no-store"});
        if (!response.ok || (await response.json()).status !== "ready") throw new Error("API 또는 DB 준비 상태를 확인하세요.");
        if (active) setState({loading:false, ready:true, checkedAt:new Date().toISOString()});
      } catch {
        if (active) setState({loading:false, ready:false, checkedAt:new Date().toISOString()});
      } finally { clearTimeout(timeout); busy = false; }
    }
    check();
    const timer = setInterval(check, 60000);
    document.addEventListener("visibilitychange", check);
    return () => { active = false; clearInterval(timer); controller?.abort(); document.removeEventListener("visibilitychange", check); };
  }, [revision]);
  return state;
}

export default function OperationsOverview({revision, navigate}) {
  const health = useDatabaseHealth(revision);
  const collection = useResource("collection", revision, {keepPreviousData:true});
  const forecast = useResource("auto-forecast/status", revision, {keepPreviousData:true});
  const data = forecast.data;
  const worker = data?.worker;
  const eligible = (data?.plants || []).filter(p => p.forecast_state !== "excluded");
  const models = (data?.model_ids || []).map(id => {
    const run = data.runs?.find(r => r.model_id === id);
    const complete = eligible.filter(p => p.forecasts?.some(f => f.model_id === id && f.hours === 24)).length;
    return {id, run, complete};
  });
  const allModelsComplete = eligible.filter(p => models.length && models.every(m => p.forecasts?.some(f => f.model_id === m.id && f.hours === 24))).length;
  const sources = collection.data?.sources || [];
  const rows = Object.entries(providers).map(([source, label]) => {
    const records = sources.filter(s => s.source === source);
    const row = records.find(s => s.kind === (source === "kpx_smp" ? "market" : "generation"));
    return {key:source, label, ...row};
  });
  for (const model of ["gfs_global", "jma_gsm"]) {
    const stored = collection.data?.weather_archives?.filter(w => w.model === model) || [];
    const label = model === "gfs_global" ? "NOAA GFS" : "JMA GSM";
    if (!stored.length) rows.push({key:model, label, publication_label:"저장 자료 없음"});
    for (const row of stored) rows.push({...row, key:`${model}:${row.mode}`, label:`${label} · ${modes[row.mode] || row.mode}`, publication_label:row.mode === "historical_fixed_lead" ? "과거 예보 저장" : "예보 저장", weather:true});
  }
  return <div className="operations-overview">
    <section className="kpis">
      <Stat label="서버 · PostgreSQL" value={health.loading ? "확인 중" : health.ready ? "연결 정상" : "연결 확인 필요"} note={`실시간 준비 상태 확인 · ${time(health.checkedAt)}`} accent={health.ready ? "green" : "neutral"}/>
      <Stat label="자동예측기" value={forecast.error ? "조회 실패" : !data ? "확인 중" : !data.worker_ready ? "응답 확인 필요" : worker?.state === "error" ? "실행 오류" : "가동 중"} note={worker ? `${workerLabels[worker.state] || worker.state || "상태 미확인"} · 최종 응답 ${time(worker.heartbeat_at)}` : "자동예측기 응답을 확인합니다."} accent={data?.worker_ready && worker?.state !== "error" && !forecast.error ? "green" : "neutral"}/>
      <Stat label="발전 실측 최신 대상일" value={data?.latest_actual_at ? dateLabel(data.latest_actual_at) : "미확인"} note={data?.latest_actual_at ? `최신 대상 시각 ${time(data.latest_actual_at)}` : "DB에 저장된 실측 기준"}/>
      <Stat label="예측 확인 대상일" value={data?.date || "미확인"} note={data ? `전체 조회 모델 24시간 확보 ${allModelsComplete}/${eligible.length}개 발전소` : "저장된 자동 예측 기준"}/>
    </section>
    <Panel title="수집 현황 · 어디까지 저장됐나요?" action={<button className="button secondary" onClick={() => navigate("manage")}>수집 자료 보기</button>}>
      <p className="workspace-note">조회 시각 {time(collection.data?.as_of)} · 60초마다 갱신 · 최신 대상 시각과 DB 수신 시각을 구분합니다.</p>
      <ResourceState resource={collection}><div className="table-wrap"><table className="operations-table"><thead><tr><th>자료 원천</th><th>최신 대상 시각 · KST</th><th>마지막 DB 수신 · KST</th><th>저장 기록</th><th>수집 확인 상태</th></tr></thead><tbody>{rows.map(row => <tr key={row.key}>
        <th>{row.label}</th><td>{time(row.last_target)}</td><td>{time(row.last_received)}</td><td>{row.rows == null ? "—" : `${fmt(row.rows,0)}행`}</td>
        <td>{row.publication_label || "수집 상태 미확인"}{row.checked_at && <small className="cell-subtitle">최근 수집 확인 {time(row.checked_at)}</small>}{row.weather && <small className="cell-subtitle">저장 기록 기준 · 수집기 가동 여부 별도 확인</small>}</td>
      </tr>)}</tbody></table></div></ResourceState>
      <p className="workspace-note">최신 대상 시각은 자료에 포함된 마지막 시간입니다. 그 이전 전 기간이 누락 없이 수집됐다는 뜻은 아닙니다. 자료가 저장되어 있어도 수집기가 현재 실행 중인지는 수집 확인 상태를 함께 확인하세요.</p>
    </Panel>
    <Panel title="자동예측 진행 현황" action={<button className="button secondary" onClick={() => navigate("forecast")}>발전량 예측 보기</button>}>
      <ResourceState resource={forecast}>{data && <>
        <dl className="operations-dates">
          <div><dt>필요 예측 범위</dt><dd>{data.required_through}까지</dd></div>
          <div><dt>현재 처리 대상</dt><dd>{worker?.target_date || "미확인"}{worker?.model_id && ` · ${worker.model_id}`}</dd></div>
          <div><dt>최종 실행기 응답</dt><dd>{time(worker?.heartbeat_at)}</dd></div>
          <div><dt>자동예측 대상</dt><dd>{data.eligible_plants}개 · 제외 {data.excluded_plants}개</dd></div>
        </dl>
        {!data.worker_ready && <p role="status" className="quality-warning">자동예측기의 최근 3분 이내 응답이 없습니다. 아래 기록은 이전에 저장된 결과입니다.</p>}
        {worker?.error && <p role="alert" className="error">{worker.error}</p>}
        <p className="workspace-note">{data.date} 대상 · 발전소당 24시간 예측 저장 기준 · 이전 완료 결과를 표시하면서 새 입력으로 재계산할 수 있습니다.</p>
        <div className="table-wrap"><table className="operations-table"><thead><tr><th>모델</th><th>24시간 저장 발전소</th><th>최근 실행 상태</th><th>완료 시각 · KST</th></tr></thead><tbody>{models.map(({id,run,complete}) => <tr key={id}><th>{id}</th><td>{complete}/{eligible.length}개</td><td>{run?.status === "completed" ? "실행 완료" : run?.status === "running" ? "계산 중" : run?.status === "failed" ? "실행 실패" : run?.status || "기록 없음"}{run?.error && <small className="cell-subtitle">{run.error}</small>}</td><td>{time(run?.finished_at)}</td></tr>)}</tbody></table></div>
        {!models.length && <p role="status">이 날짜에 저장된 모델 실행 기록이 없습니다.</p>}
      </>}</ResourceState>
    </Panel>
  </div>;
}
