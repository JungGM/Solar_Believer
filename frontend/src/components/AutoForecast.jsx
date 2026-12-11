import React, { useState, useEffect } from "react";
import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Panel, ResourceState, Stat, day, fmt, time, useResource } from "./WorkspaceShared";
import DateNavigator from "./DateNavigator";
import KoreaMap from "./KoreaMap";
import { QualityNotice } from "./GenerationQuality";
import Pagination from "./Pagination";

const providers = {koen_solar:"남동발전",kospo_solar:"남부발전",komipo_solar:"중부발전",iwest_generation:"서부발전",ewp_solar:"동서발전"};
const states = {completed:"24시간 저장 완료",partial:"일부 모델 저장 대기",updating:"새 입력 갱신 중",stale:"이전 예측 표시",waiting:"입력·실행 대기",excluded:"예측 제외"};

export function AutoForecastOverview({revision,navigate}) {
  const resource = useResource("auto-forecast/status",revision);
  return <ResourceState resource={resource}>{resource.data && <>
    <section className="kpis"><Stat label="자동 예측 완료" value={resource.data.complete_plants} unit="개 발전소" note={`${resource.data.date} · 대상 ${resource.data.eligible_plants}개 · 제외 ${resource.data.excluded_plants}개`} accent="green"/>
      <Stat label="필요 예측 범위" value={resource.data.required_through} note={`최신 발전 실측 ${time(resource.data.latest_actual_at)}`}/>
      <Stat label="자동 예측 실행기" value={resource.data.worker_ready ? "가동 중" : "연결 확인 필요"} note={time(resource.data.worker?.heartbeat_at)}/></section>
    <Panel title="전체 발전소 자동 예측" eyebrow="AUTOMATIC FORECAST"><p>기상예보가 수신되면 등록 모델로 발전량을 계산해 저장합니다. 발전소별 완료 여부와 실측 비교를 확인하세요.</p>
      <button className="button" onClick={() => navigate("forecast")}>발전량 예측 조회</button></Panel>
  </>}</ResourceState>;
}

const modelColors = ["#b68435","#586eb1","#b35d78","#3b8c99","#86704e","#7d59a8","#467f50"];

function ModelChooser({options,selected,onChange}) {
  return <fieldset className="forecast-model-chooser"><legend>비교할 예측 모델 · 여러 개 선택 가능</legend>
    <div className="forecast-model-actions"><button type="button" className="button secondary" onClick={()=>onChange(options)}>전체 선택</button><button type="button" className="button secondary" onClick={()=>onChange([])}>선택 해제</button><span>{selected.length}개 모델 선택</span></div>
    <div className="forecast-model-options">{options.map(id=><label key={id}><input type="checkbox" checked={selected.includes(id)} onChange={()=>onChange(selected.includes(id)?selected.filter(m=>m!==id):[...selected,id])}/>{id}</label>)}</div>
  </fieldset>;
}

export function ForecastDetail({scopeId,revision,date,showDate=false,quality,selectedModels,onModelsChange}) {
  const [ownDate,setOwnDate] = useState(day(1));
  const [localModels,setLocalModels] = useState(["Ver10_3","Ver10_2"]);
  const models = selectedModels || localModels;
  const setModels = onModelsChange || setLocalModels;
  const options = useResource("auto-forecast/options",revision,{keepPreviousData:true});
  const selectedDate = showDate ? ownDate : date;
  const query = new URLSearchParams({scope_id:scopeId,date:selectedDate || day(1),model_ids:models.join(",")});
  const resource = useResource(scopeId ? `auto-forecast/compare?${query}` : null,revision,{keepPreviousData:true});
  const data = resource.data;
  return <Panel title="시간별 발전량 예측 · 모델 비교" eyebrow="HOURLY MODEL COMPARISON">
    {showDate && <label className="filter-field"><span>예측 조회 날짜</span><DateNavigator value={ownDate} onChange={setOwnDate} label="예측 조회 날짜" max={day(1)}/></label>}
    <ModelChooser options={options.data?.model_ids || models} selected={models} onChange={setModels}/>
    <QualityNotice quality={quality}/>
    {resource.refreshing && <p className="workspace-note" role="status">{selectedDate} 예측 갱신 중… 이전 조회 자료를 유지합니다.</p>}
    <ResourceState resource={resource}>{data && <>
      <p className="workspace-note">{data.date} · {models.length}개 모델 비교 · 실측 {data.actual_hours}/24시간 · 단위 kWh</p>
      {data.input_policy && <p className="workspace-note">{data.input_policy}</p>}
      {data.exclusion_reason && <p role="status">{data.exclusion_reason}</p>}
      {!models.length && <p role="status">비교할 예측 모델을 선택하세요.</p>}
      <div className="generation-chart" role="img" aria-label="여러 모델 예측과 실측 발전량 비교 그래프"><ResponsiveContainer width="100%" height="100%"><LineChart data={data.series} margin={{top:12,right:15,left:0,bottom:5}}>
        <CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="hour" minTickGap={24}/><YAxis width={65}/><Tooltip formatter={(v,name)=>[`${fmt(v,3)} kWh`,name]}/><Legend/>
        <Line dataKey="actual" name="실측 발전량" stroke="#337b67" strokeWidth={3} dot={false} connectNulls={false} isAnimationActive={false}/>
        {models.map((id,i)=><Line key={id} dataKey={point=>point.predictions?.[id]} name={id} stroke={modelColors[i%modelColors.length]} strokeWidth={2} dot={false} connectNulls={false} isAnimationActive={false}/>)}
      </LineChart></ResponsiveContainer></div>
      <div className="table-wrap"><table><thead><tr><th>모델</th><th>저장 시간</th><th>일 예측량 · kWh</th><th>공통 MAE · kWh</th><th>WAPE</th><th>입력 기준시각</th></tr></thead><tbody>{(data.models || []).map(m=><tr key={m.id}><td>{m.id}</td><td>{m.predicted_hours}/24</td><td>{fmt(m.total,3)}</td><td>{fmt(m.metrics.mae,3)}</td><td>{m.metrics.wape==null?"—":`${fmt(m.metrics.wape,2)}%`}</td><td>{m.cutoff_at ? time(m.cutoff_at) : "저장된 예측 없음"}</td></tr>)}</tbody></table></div>
      <p className="workspace-note">완료된 선택 모델에 공통으로 실측이 있는 {data.paired_hours}시간을 비교합니다.</p>
      <details className="generation-records"><summary>시간별 모델 예측 저장값 보기</summary><div className="table-wrap"><table><thead><tr><th>대상 시각</th><th>실측 · kWh</th>{models.map(id=><th key={id}>{id} · kWh</th>)}</tr></thead><tbody>{data.series.map(p=><tr key={p.hour}><td>{p.hour}</td><td>{fmt(p.actual,3)}</td>{models.map(id=><td key={id}>{fmt(p.predictions?.[id],3)}</td>)}</tr>)}</tbody></table></div></details>
    </>}</ResourceState>
  </Panel>;
}

export default function AutoForecast({revision}) {
  const [date,setDate] = useState("");
  const [provider,setProvider] = useState("");
  const [search,setSearch] = useState("");
  const [state,setState] = useState("");
  const [scope,setScope] = useState("");
  const [models,setModels] = useState(["Ver10_3","Ver10_2"]);
  const [page,setPage] = useState(0);
  const [coverageOpen,setCoverageOpen] = useState(true);
  useEffect(()=>setPage(0),[provider,search,state,models]);
  const options = useResource("auto-forecast/options",revision,{keepPreviousData:true});
  const query = new URLSearchParams();
  if(date) query.set("date",date);
  if(models.length) query.set("model_ids",models.join(","));
  const resource = useResource(`auto-forecast/status?${query}`,revision,{keepPreviousData:true});
  const data = resource.data;
  const rows = (data?.plants || []).filter(p=>(!provider || p.source===provider) && (state ? p.forecast_state===state : p.forecast_state!=="excluded")
    && `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()));
  const focused = data?.plants.find(p=>p.id===scope);
  const pageIndex = Math.min(page,Math.max(0,Math.ceil(rows.length/20)-1));
  const visible = rows.slice(pageIndex*20,pageIndex*20+20);
  function stepPlant(direction) {
    if(!rows.length) return;
    const current=rows.findIndex(p=>p.id===scope);
    const next=current<0 ? (direction>0?0:rows.length-1) : (current+direction+rows.length)%rows.length;
    setScope(rows[next].id);
    setPage(Math.floor(next/20));
  }
  return <ResourceState resource={resource}>{data && <>
    <section className="kpis"><Stat label="24시간 예측 저장" value={data.complete_plants} unit={`/ ${data.eligible_plants}개`} note={`${data.date} · 최근 7일 실측 기준 · ${data.excluded_plants}개 제외`} accent="green"/>
      <Stat label="최신 실측 기준 필요 범위" value={data.required_through} note={`${time(data.latest_actual_at)} 실측 기준`}/>
      <Stat label="자동 예측 실행기" value={data.worker_ready ? "가동 중" : "연결 확인 필요"} note={data.worker?.model_id ? `${data.worker.model_id} · ${data.worker.target_date} 처리 중` : time(data.worker?.heartbeat_at)}/></section>
    <div className="workspace-filters">
      <label className="filter-field"><span>예측 조회 날짜</span><DateNavigator value={date || data.date} onChange={setDate} label="전체 예측 조회 날짜" max={day(1)}/></label>
      <label className="filter-field"><span>발전사</span><select value={provider} onChange={e=>setProvider(e.target.value)}><option value="">전체 발전사</option>{Object.entries(providers).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>
      <label className="filter-field"><span>발전소 검색</span><input value={search} onChange={e=>setSearch(e.target.value)} placeholder="이름 또는 ID"/></label>
      <label className="filter-field"><span>저장 상태</span><select value={state} onChange={e=>setState(e.target.value)}><option value="">예측 대상만</option>{Object.entries(states).map(([id,name])=><option key={id} value={id}>{name}</option>)}</select></label>

    </div>
    {resource.refreshing && <p className="workspace-note" role="status">{date || data.date} 예측 갱신 중… 지도와 선택 상태를 유지합니다.</p>}
    <ModelChooser options={options.data?.model_ids || data.model_ids} selected={models} onChange={setModels}/>
    <div className="workspace-two-col generator-map-layout"><KoreaMap plants={rows} selectedPlantId={scope} onPlantSelect={setScope} title="발전량 예측 · 발전소 위치"/>
      <Panel title={focused ? focused.name : "발전소를 선택하세요"} eyebrow="AUTOMATIC FORECAST" action={<div className="page-actions"><button type="button" className="button secondary" disabled={!rows.length} onClick={()=>stepPlant(-1)}>← 이전</button><button type="button" className="button secondary" disabled={!rows.length} onClick={()=>stepPlant(1)}>다음 →</button></div>}><p>새 기상예보 수신 후 자동으로 계산·저장합니다. 모델별 결과와 이전 입력의 예측도 DB에 보관합니다.</p>
        <p className="workspace-note">여러 모델을 선택하면 그래프와 표에서 같은 발전소의 예측을 비교할 수 있습니다.</p>
        {focused && <><p>{focused.forecast_reason || states[focused.forecast_state]}</p><p>{focused.forecast_model || "모델 실행 대기"} · {focused.forecast_hours}/24시간 · {fmt(focused.forecast_total)} kWh</p></>}
      </Panel></div>
    {focused && <ForecastDetail key={scope} scopeId={scope} date={date || data.date} revision={revision} quality={focused.data_quality} selectedModels={models} onModelsChange={setModels}/>}
    <Panel title={`발전소별 예측 저장 현황 · ${rows.length}개`} eyebrow="FLEET COVERAGE" action={<button type="button" className="button secondary" aria-expanded={coverageOpen} aria-controls="forecast-coverage-table" onClick={()=>setCoverageOpen(open=>!open)}>{coverageOpen ? "접기" : "펼치기"}</button>}>{coverageOpen && <div id="forecast-coverage-table"><div className="table-wrap"><table><thead><tr><th>발전소</th><th>발전사</th><th>저장 상태</th><th style={{whiteSpace:"nowrap"}}>모델</th><th style={{whiteSpace:"nowrap"}}>시간</th>{models.map(id=><th key={id}>{id} · kWh</th>)}<th>입력 기준시각</th></tr></thead><tbody>{visible.map(p=><tr key={`${p.source}:${p.id}`} className={p.id===scope ? "selected" : ""}><td><button className="button secondary" onClick={()=>setScope(p.id)}>{p.name}</button></td><td>{providers[p.source] || p.source}</td><td>{states[p.forecast_state]}{p.forecast_reason && <small style={{display:"block",maxWidth:280}}>{p.forecast_reason}</small>}</td><td style={{whiteSpace:"nowrap"}}>{p.forecast_model || "—"}<small style={{display:"block"}}>{p.model_count}개 모델 저장</small></td><td>{p.forecast_hours}/24</td>{models.map(id=><td key={id}>{fmt(p.forecasts?.find(f=>f.model_id===id)?.total,3)}</td>)}<td>{p.forecast_cutoff ? time(p.forecast_cutoff) : "—"}</td></tr>)}</tbody></table></div><Pagination page={pageIndex} size={20} total={rows.length} onPage={setPage}/></div>}</Panel>
    <details className="generation-records"><summary>자동 실행 상태 · 모델별</summary><div className="table-wrap"><table><thead><tr><th>모델</th><th>상태</th><th>완료 발전소</th><th>오류</th></tr></thead><tbody>{data.runs.map(r=><tr key={r.id}><td>{r.model_id}</td><td>{{completed:"완료",waiting:"입력 대기",running:"처리 중",failed:"실패",interrupted:"재시도 대기"}[r.status] || r.status}</td><td>{r.coverage.completed_plants || 0}</td><td>{r.error || "—"}</td></tr>)}</tbody></table></div></details>
  </>}</ResourceState>;
}
