import React, { useState } from "react";
import { useResource, Panel, ResourceState, Empty, time, fmt } from "./WorkspaceShared";
import Pagination from "./Pagination";
import DateNavigator from "./DateNavigator";
import { generationApiPages } from "./AssetWeather";
import { QualityBadge, QualityNotice } from "./GenerationQuality";
import { weatherMetrics as weatherNames } from "./WeatherMetrics";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis, CartesianGrid, Legend } from "recharts";

const tabs = [
  ["smp", "SMP", "collection/records?kind=market"],
  ["forecast", "기상예보", "collection/weather-archive?"],
  ["plants", "발전소 정보", "workspace/plants?"],
  ["files", "보관 자료", "collection/datasets?"],
];
const providers = { koen_solar: "남동발전", kospo_solar: "남부발전", komipo_solar: "중부발전", iwest_generation: "서부발전", ewp_solar: "동서발전" };
function apiSite(row) {
  if (generationApiPages[row.source]) return {label:providers[row.source],url:generationApiPages[row.source]};
  if (row.source === "kpx_smp") return {label:"전력거래소 SMP",url:"https://www.data.go.kr/data/15131225/openapi.do"};
  if (row.source === "kma_vilage_forecast") return {label:"기상청 단기예보",url:"https://www.data.go.kr/data/15084084/openapi.do"};
  if (row.variable) return {label:"기상청 API Hub",url:"https://apihub.kma.go.kr/"};
  if (row.model || row.source?.startsWith("open_meteo")) return {label:row.mode === "historical_fixed_lead" ? "Open-Meteo 과거 예보" : "Open-Meteo 예보",url:row.mode === "historical_fixed_lead" ? "https://open-meteo.com/en/docs/previous-runs-api" : "https://open-meteo.com/en/docs"};
  return null;
}
function ApiSite({row}) {const site=apiSite(row);return site && <a className="cell-subtitle" href={site.url} target="_blank" rel="noreferrer">제공 API 사이트 ↗</a>;}

function Values({ row }) {
  const v = row.values || row.variables || row.metadata || {};
  const weather = v.variables || row.variables;
  const units = v.units || row.units || {};
  if (row.kind === "market") return <strong>{fmt(v.smp_krw_kwh, 2)} 원/kWh</strong>;
  if (weather) return <><div className="collection-values">{Object.entries(weatherNames).map(([key, label]) => <span key={key}>{label} <strong>{weather[key] == null ? "미수집" : key === "is_day" ? weather[key] ? "낮" : "밤" : `${fmt(weather[key])} ${units[key] || ""}`}</strong></span>)}</div><details><summary>전체 기상값 · 단위</summary><pre className="collection-raw">{JSON.stringify({ values: weather, units, missing: row.missing_variables || v.missing_variables }, null, 2)}</pre></details></>;
  if (v.category) return <strong>{v.category} · {v.value_raw ?? "미제공"}</strong>;
  if (row.kind === "generation") return <><strong>{fmt(v.display_generation)}</strong><span className="cell-subtitle">{v.display_unit || "kWh"}</span></>;
  return <details><summary>{row.variable ? `${row.variable} · 원본 격자 메타데이터` : "저장값 보기"}</summary><pre className="collection-raw">{JSON.stringify(v, null, 2)}</pre></details>;
}

function List({ resource }) {
  const rows = resource.data?.records || [];
  return <ResourceState resource={resource}>{rows.length ? <div className="table-wrap"><table>
    <thead><tr><th>제공처 · 자료</th><th>대상 시각 · 위치</th><th>수집값</th><th>기준 · 수신 시각</th></tr></thead>
    <tbody>{rows.map((r, i) => <tr key={`${r.id || r.request_id || r.task_id || r.dataset}-${r.row_number || i}`}>
      <td>{r.provider || (r.model ? `Open-Meteo · ${r.model === "gfs_global" ? "NOAA GFS" : "JMA GSM"}` : r.variable ? "기상청 API Hub" : r.dataset || r.source)}<ApiSite row={r}/><span className="cell-subtitle">{r.mode === "historical_fixed_lead" ? `${r.lead_days}일 선행 과거 예보` : r.kind === "weather_forecast" ? "기상예보" : r.kind === "market" ? "SMP" : r.mode === "live_forecast" ? "최신 예보" : ""}</span></td>
      <td>{r.target_at ? time(r.target_at) : `보관 행 ${r.row_number}`}<span className="cell-subtitle">{r.scope_id || r.location_id || r.variable}</span></td>
      <td><Values row={r} /><QualityBadge quality={r.data_quality}/></td>
      <td>{r.issued_at || r.reference_at ? time(r.issued_at || r.reference_at) : "기준 시각 미제공"}<span className="cell-subtitle">수신 {time(r.received_at)}</span></td>
    </tr>)}</tbody>
  </table></div> : <Empty title="아직 수신된 자료가 없습니다">수신되면 자동으로 이 목록에 표시됩니다.</Empty>}</ResourceState>;
}

export default function CollectionPanel({ revision }) {
  const [tab, setTab] = useState("smp");
  const [offset, setOffset] = useState(0);
  const [size, setSize] = useState(10);
  const [date, setDate] = useState("");
  const [provider, setProvider] = useState("");
  const [plant, setPlant] = useState(null);
  const [generationOffset, setGenerationOffset] = useState(0);
  const summary = useResource("collection", revision);
  const descriptor = tabs.find(t => t[0] === tab);
  const dateQuery = date ? `&date=${date}` : "";
  const resource = useResource(`${descriptor[2]}&offset=${offset}&limit=${size}${dateQuery}`, revision);
  const market = useResource(tab === "smp" ? `collection/records?kind=market&limit=500${dateQuery}` : null, revision);
  const generation = useResource(plant && tab === "plants" ? `collection/records?kind=generation&offset=${generationOffset}&limit=${size}${dateQuery}&source=${encodeURIComponent(plant.source)}&scope_id=${encodeURIComponent(plant.id)}` : null, revision);
  const plants = (resource.data?.plants || []).filter(p => !provider || p.source === provider);
  const apiSites = [...new Map([
    ...Object.keys(resource.data?.source_dates || {}).map(source => ({source})),
    ...(resource.data?.records || []),...(tab === "plants" ? plants : []),
  ].map(apiSite).filter(Boolean).map(site => [site.url,site])).values()];
  const graph = new Map();
  for (const row of market.data?.records || []) {
    const point = graph.get(row.target_at) || { at: row.target_at, hour: new Date(row.target_at).toLocaleTimeString("ko-KR", {timeZone:"Asia/Seoul", hour:"2-digit", minute:"2-digit",hour12:false}) };
    const zone = row.scope_id === "market:land" ? "육지" : row.scope_id === "market:jeju" ? "제주" : null;
    if (zone && !(zone in point)) point[zone] = row.values.smp_krw_kwh;
    graph.set(row.target_at, point);
  }
  const chart = [...graph.values()].sort((a,b) => a.at.localeCompare(b.at));
  const total = tab === "plants" ? plants.length : resource.data?.total || 0;
  const paging = <Pagination page={Math.floor(offset / size)} size={size} total={total} loading={resource.loading} onPage={p => setOffset(p * size)} />;
  function choose(id) { setTab(id); setOffset(0); setPlant(null); }
  return <>
    <Panel title="수집 자료 조회">
      <div className="management-tabs collection-main-tabs" role="tablist" aria-label="수집 자료 종류">{tabs.map(([id, label]) => <button className="button" key={id} role="tab" aria-selected={tab === id} onClick={() => choose(id)}>{label}</button>)}</div>
      <div className="collection-list-heading"><strong>{tab === "smp" ? "전력거래소 SMP" : descriptor[1]}</strong><span className="quiet-badge">{tab === "plants" ? "등록·수집 원천 자원" : "최신 저장 자료 · 자동 갱신"}</span></div>
      {apiSites.length > 0 && <div className="collection-api-sites"><span>제공 API 사이트</span>{apiSites.map(site => <a key={site.url} href={site.url} target="_blank" rel="noreferrer">{site.label} ↗</a>)}</div>}
      <div className="workspace-filters">
        {!["plants","files"].includes(tab) && <><label className="filter-field"><span>조회 날짜 · 미선택 시 최신</span><DateNavigator label="수집자료 조회 날짜" value={date} onChange={value => {setDate(value);setOffset(0);}} referenceDate={resource.data?.date || Object.values(resource.data?.source_dates || {}).sort().at(-1)} allowEmpty/></label><button className="button secondary" onClick={() => {setDate("");setOffset(0);}}>최신 자료</button></>}
        <label className="filter-field"><span>페이지당 표시</span><select aria-label="수집자료 페이지당 표시" value={size} onChange={e => {setSize(Number(e.target.value));setOffset(0);}}>{[10,25,50,100].map(n => <option value={n} key={n}>{n}개씩</option>)}</select></label>
      </div>
      {tab === "smp" && <ResourceState resource={market}><div className="smp-chart"><strong>시간대별 SMP · 원/kWh</strong>{chart.length ? <div style={{height:240}}><ResponsiveContainer width="100%" height="100%"><LineChart data={chart}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="hour" tick={{fontSize:11}}/><YAxis tick={{fontSize:11}} width={48}/><Tooltip formatter={v => `${fmt(v,2)} 원/kWh`}/><Legend/>{["육지","제주"].map((zone,i) => chart.some(r => r[zone] != null) && <Line key={zone} dataKey={zone} stroke={i ? "#bb8c45" : "#347e83"} dot={false} connectNulls={false} isAnimationActive={false}/>)}</LineChart></ResponsiveContainer></div> : <Empty title="선택한 날짜의 SMP가 없습니다"/>}</div></ResourceState>}
      {tab !== "plants" && <p className="workspace-note">{tab === "forecast" ? "Open-Meteo GFS·JMA 예보를 날짜별로 조회합니다." : tab === "smp" ? "전력거래소에서 수신한 SMP입니다." : "추가 선택 없이 최신 저장 자료를 표시합니다."}</p>}
      {resource.data?.source_dates && <p className="workspace-note">대상일 {Object.entries(resource.data.source_dates).map(([s, d]) => `${s === "kpx_smp" ? "전력거래소" : s === "kma_vilage_forecast" ? "기상청" : s.includes("jma") ? "JMA" : s.includes("gfs") ? "GFS" : providers[s] || s} ${d}`).join(" · ")}</p>}
      {resource.data?.date && <p className="workspace-note">{date ? "조회 대상일" : "최신 저장 대상일"} {resource.data.date}</p>}
      {tab === "plants" ? <ResourceState resource={resource}>
        <label className="filter-field"><span>발전사</span><select aria-label="발전소 정보 발전사" value={provider} onChange={e => {setProvider(e.target.value); setPlant(null);setOffset(0);}}><option value="">전체 발전사</option>{Object.entries(providers).filter(([key]) => resource.data?.plants.some(p => p.source === key)).map(([key,label]) => <option key={key} value={key}>{label}</option>)}</select></label>
        {paging}
        <div className="table-wrap"><table><thead><tr><th>발전소</th><th>발전사</th><th>용량</th><th>위치</th><th>최근 실측</th><th>데이터 상태</th></tr></thead><tbody>{plants.slice(offset,offset+size).map(p => <tr key={`${p.source}-${p.id}`}><td><button className="text-button" onClick={() => setPlant(p)}>{p.name}</button><span className="cell-subtitle">{p.id}</span></td><td>{providers[p.source] || p.source}</td><td>{p.capacity_kw == null ? "미확인" : `${fmt(p.capacity_kw)} kW`}</td><td>{p.latitude == null ? "위치 미확보" : `${p.latitude}, ${p.longitude}`}</td><td>{time(p.last_seen)}</td><td><QualityBadge quality={p.data_quality}/>{!["anomaly","hold"].includes(p.data_quality?.status) && "—"}</td></tr>)}</tbody></table></div>
        {plant && <><h3>{plant.name} · 최신 발전량</h3><QualityNotice quality={plant.data_quality}/><List resource={generation} /><Pagination page={Math.floor(generationOffset/size)} size={size} total={generation.data?.total || 0} loading={generation.loading} onPage={p => setGenerationOffset(p*size)}/></>}
      </ResourceState> : <>
        {paging}
        <List resource={resource} />
        {paging}
      </>}
    </Panel>
    <details className="collection-status-details"><summary>전체 API 수집 상태 · 보관 현황</summary><Panel title="원천별 수집 상태"><ResourceState resource={summary}><div className="table-wrap"><table><thead><tr><th>제공처</th><th>저장 행</th><th>수집 기간</th><th>상태</th></tr></thead><tbody>{summary.data?.sources.filter(s => s.source !== "kma_vilage_forecast").map(s => <tr key={`${s.source}-${s.kind}`}><td>{s.label}</td><td>{fmt(s.rows,0)}</td><td>{time(s.first_target)}<span className="cell-subtitle">~ {time(s.last_target)}</span></td><td>{s.publication_label}</td></tr>)}</tbody></table></div></ResourceState></Panel></details>
  </>;
}
