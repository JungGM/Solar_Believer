import React from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Empty, ResourceState, dateLabel, fmt, time, useResource } from "./WorkspaceShared";
import { QualityNotice } from "./GenerationQuality";
import { ForecastDetail } from "./AutoForecast";

const number = value => value !== null && value !== undefined && value !== "" && Number.isFinite(Number(value)) ? Number(value) : null;

export default function PlantGeneration({ plant, revision, date }) {
  const query = new URLSearchParams({ kind:"generation", source:plant.source, scope_id:plant.id, limit:500 });
  if (date) query.set("date",date);
  const resource = useResource(`collection/records?${query}`, revision);
  const unique = new Map();
  for (const record of resource.data?.records || []) {
    if (!unique.has(record.target_at)) unique.set(record.target_at,record);
  }
  const rows = [...unique.values()].sort((a,b) => a.target_at.localeCompare(b.target_at));
  const unit = "kWh";
  const chart = rows.map(r => ({ at:r.target_at, value:number(r.values.display_generation),
    hour:new Date(r.target_at).toLocaleTimeString("ko-KR",{timeZone:"Asia/Seoul",hour:"2-digit",minute:"2-digit",hour12:false}) }));
  const latest = chart.at(-1);
  const values = chart.filter(r => r.value !== null);
  const targetDate = date || resource.data?.source_dates?.[plant.source] || "";
  return <><section className="plant-generation" aria-label="선택 발전기 발전량">
    <h3>발전량 · 시간대별 추이</h3>
    <QualityNotice quality={plant.data_quality}/>
    <ResourceState resource={resource}>
      {rows.length ? <>
        <p className="workspace-note">{targetDate} · {resource.data.records[0]?.provider} · {rows.length}개 기록</p>
        <div className="generation-values"><div><span>최신 구간 발전량 · {latest.hour}</span><strong>{fmt(latest.value)} <small>{unit}</small></strong></div>
          {values.length > 0 && <div><span>조회 구간 최대 발전량</span><strong>{fmt(Math.max(...values.map(r => r.value)))} <small>{unit}</small></strong></div>}
        </div>
        <div className="generation-chart" role="img" aria-label={`${plant.name} ${targetDate} 시간대별 발전량 그래프 · ${unit}`}>
          {values.length ? <ResponsiveContainer width="100%" height="100%"><LineChart data={chart} margin={{top:12,right:12,bottom:4,left:0}}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="hour" tick={{fontSize:10}} minTickGap={24}/><YAxis tick={{fontSize:10}} width={54}/><Tooltip labelFormatter={(_,payload) => payload?.[0]?.payload?.at ? time(payload[0].payload.at) : ""} formatter={v => [`${fmt(v)} ${unit}`,"발전량"]}/><Line dataKey="value" name="발전량" stroke="#337b67" strokeWidth={2} dot={chart.length <= 1} connectNulls={false} isAnimationActive={false}/></LineChart></ResponsiveContainer> : <Empty title="발전량 수치가 제공되지 않았습니다"/>}
        </div>
        {resource.data.has_more && <p className="generation-unit-note">최신 500개 기록을 표시합니다.</p>}
        <details className="generation-records"><summary>발전량 원본 기록 보기</summary><div className="table-wrap"><table><thead><tr><th>대상 시각</th><th>발전량 · {unit}</th><th>수신 시각</th></tr></thead><tbody>{rows.map((r,i) => <tr key={r.id}><td>{time(r.target_at)}</td><td>{fmt(chart[i].value)}</td><td>{time(r.received_at)}</td></tr>)}</tbody></table></div></details>
      </> : <Empty title="선택한 날짜에 수집된 발전량이 없습니다">{date ? dateLabel(`${date}T00:00:00+09:00`) : "저장된 발전량을 수신하면 표시됩니다."}</Empty>}
    </ResourceState>
  </section><ForecastDetail key={plant.id} scopeId={plant.id} revision={revision} showDate quality={plant.data_quality}/></>;
}
