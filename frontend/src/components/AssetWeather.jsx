import React, { useState, useRef } from "react";
import PlantWeatherMap from "./PlantWeatherMap";
import KoreaMap from "./KoreaMap";
import Pagination from "./Pagination";
import DateNavigator, { clampQueryDate } from "./DateNavigator";
import PlantGeneration from "./PlantGeneration";
import { statusStyle } from "./GeneratorStatus";
import { QualityBadge } from "./GenerationQuality";
import {
  useResource,
  Panel,
  Empty,
  ResourceState,
  Stat,
  fmt,
  day,
  dateLabel,
  time,
} from "./WorkspaceShared";

const stateLabels = {
  anomaly: "이상데이터",
  stale: "장기 미수집",
  recent: "최근 실측 있음",
};
export const providerLabels = {
  koen_solar: "남동발전", kospo_solar: "남부발전", komipo_solar: "중부발전",
  iwest_generation: "서부발전", ewp_solar: "동서발전",
};
export const generationApiPages = {
  koen_solar: "https://www.data.go.kr/data/15119505/openapi.do",
  kospo_solar: "https://www.data.go.kr/data/15125318/openapi.do",
  komipo_solar: "https://www.data.go.kr/data/15157016/openapi.do",
  iwest_generation: "https://www.data.go.kr/data/15121592/openapi.do",
  ewp_solar: "https://www.data.go.kr/data/15099650/fileData.do",
};
export const coordinateLabels = {
  provider_coordinates: "공식 제공 좌표",
  provider_coordinates_corrected: "공식 좌표 · 위경도 항목 보정",
  site_representative: "부지 대표 위치 · 호기 위치 미확인",
  legacy_unverified: "기존 등록 좌표 · 공식 근거 대조 필요",
  site_candidate: "후보 부지 · 설비 대응 미확인 · 학습 제외",
};
export function Assets({ data, revision }) {
  const [search, setSearch] = useState("");
  const [provider, setProvider] = useState("");
  const [status, setStatus] = useState("");
  const [selected, setSelected] = useState("");
  const [listView,setListView] = useState("active");
  const generatorListRef = useRef(null);
  const allPlants = data?.plants || [];
  const [generationDate,setGenerationDate] = useState(() => {
    const latest = allPlants.map(p => p.last_seen).filter(Boolean).sort().at(-1);
    return latest ? clampQueryDate(new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(latest))) : day(0);
  });
  const [generationHour,setGenerationHour] = useState(12);
  const activity = useResource(`collection/generation-activity?date=${generationDate}`,revision);
  const activeIds = new Set((activity.data?.records || []).map(r => `${r.source}:${r.scope_id}`));
  const plants = allPlants.filter(p => activeIds.has(`${p.source}:${p.id}`));
  const newRecords = new Map((activity.data?.new_records || []).map(r => [`${r.source}:${r.scope_id}`,r]));
  const newPlants = allPlants.filter(p => newRecords.has(`${p.source}:${p.id}`));
  const generation = useResource(`collection/generation-map?date=${generationDate}&hour=${generationHour}`,revision);
  const statusBase = plants.filter(p => (!provider || p.source === provider)
    && `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()));
  const statusCount = key => statusBase.filter(p => key === "location_missing"
    ? !Number.isFinite(p.latitude) || !Number.isFinite(p.longitude) : p.status === key).length;
  const filtered = plants.filter(
    (p) =>
      `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()) &&
      (!provider || p.source === provider) &&
      (!status || (status === "location_missing"
        ? !Number.isFinite(p.latitude) || !Number.isFinite(p.longitude)
        : p.status === status)),
  );
  const matchesStatus = p => !status || (status === "location_missing"
    ? !Number.isFinite(p.latitude) || !Number.isFinite(p.longitude) : p.status === status);
  const excludedPlants = activity.loading || activity.error ? [] : allPlants.filter(p => !activeIds.has(`${p.source}:${p.id}`)
    && matchesStatus(p) && (!provider || p.source === provider) && `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()));
  const filteredNewPlants = newPlants.filter(p => matchesStatus(p) && (!provider || p.source === provider)
    && `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase()));
  const listedPlants = listView === "excluded" ? excludedPlants : listView === "new" ? filteredNewPlants : filtered;
  function showNewPlants() {
    setListView("new");
    if (generatorListRef.current) {
      generatorListRef.current.open = true;
      generatorListRef.current.scrollIntoView({behavior:"smooth",block:"start"});
    }
  }
  const focused = allPlants.find((p) => p.id === selected);
  const focusedExcluded = focused && !activity.loading && !activity.error && !activeIds.has(`${focused.source}:${focused.id}`);
  const latestGeneration = focused?.last_seen || allPlants.filter(p => (!provider || p.source === provider) && `${p.name} ${p.id}`.toLowerCase().includes(search.toLowerCase())).map(p => p.last_seen).filter(Boolean).sort().at(-1);
  function showLatestGeneration() {
    if (latestGeneration) setGenerationDate(clampQueryDate(new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Seoul",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(latestGeneration))));
  }
  function stepPlant(direction) {
    if (!listedPlants.length) return;
    const index = listedPlants.findIndex(p => p.id === selected);
    const next = index < 0 ? (direction > 0 ? 0 : listedPlants.length - 1) : (index + direction + listedPlants.length) % listedPlants.length;
    setSelected(listedPlants[next].id);
  }
  const mappedPlants = filtered.map((p) => ({
    ...p,
    is_new: newRecords.has(`${p.source}:${p.id}`),
  }));
  return (
    <>
      <section className="kpis generator-summary">
        <Stat
          label="조회 가능한 발전기"
          value={activity.loading ? "조회 중" : plants.length}
          unit={activity.loading ? "" : "개"}
          note={`${activity.data?.cutoff_date || "3개월 전"} ~ ${generationDate} 발전량 기록 기준`}
          accent="green"
        />
        <button type="button" className="metric metric-gold generator-new-card" style={statusStyle("new")} aria-label="신규 발전기 목록 보기" disabled={activity.loading || Boolean(activity.error)} onClick={showNewPlants}>
          <span className="metric-title">신규 발전기</span><strong>{activity.loading ? "조회 중" : newPlants.length}<small>{activity.loading ? "" : "개"}</small></strong>
          <span className="metric-note">{activity.data?.new_cutoff_date || "6개월 전"} ~ {generationDate} 첫 발전량 기록 기준</span>
        </button>
      </section>
      {activity.error && <p role="alert">{activity.error}</p>}
      <div className="workspace-filters generator-filters">
        <label className="filter-field">
          <span>발전사</span>
          <select aria-label="발전사" value={provider} onChange={(e) => setProvider(e.target.value)}>
            <option value="">전체 발전사</option>
            {Object.entries(providerLabels).map(([key, label]) => (
              <option key={key} value={key}>{label}</option>
            ))}
          </select>
        </label>
        <label className="filter-field">
          <span>발전기 검색</span>
          <input
            aria-label="발전기 검색"
            placeholder="발전기 이름 또는 ID"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
        <label className="filter-field">
          <span>데이터 상태</span>
          <select
            aria-label="데이터 상태"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            <option value="">전체 상태 ({statusBase.length}개)</option>
            <option value="location_missing">위치정보 미확보 ({statusCount("location_missing")}개)</option>
            {Object.entries(stateLabels).map(([key, label]) => (
              <option key={key} value={key}>
                {label} ({statusCount(key)}개)
              </option>
            ))}
          </select>
        </label>
        <div className="filter-field"><label htmlFor="generator-history-date">발전량 조회 날짜</label><div className="generation-date-control"><DateNavigator id="generator-history-date" label="발전량 조회 날짜" value={generationDate} onChange={setGenerationDate}/><button type="button" className="button secondary" aria-label="발전량 최신 자료" disabled={!latestGeneration} onClick={showLatestGeneration}>최신</button></div></div>
      </div>
      <div className="workspace-two-col generator-map-layout">
        <KoreaMap
          plants={mappedPlants}
          colorByStatus
          generationRecords={generation.data?.records || []}
          weatherControls={<div className="weather-map-controls"><label className="weather-map-hour">발전량 표시 시간 · {String(generationHour).padStart(2,"0")}:00 KST<input aria-label="지도 발전량 시간" type="range" min="0" max="23" step="1" value={generationHour} onChange={e => setGenerationHour(Number(e.target.value))}/></label><p className="workspace-note">{generationDate} · {generation.loading ? "발전량 조회 중…" : generation.error || "선택 시간의 수집 발전량 · —는 자료 없음"}</p></div>}
          isDemo={false}
          selectedPlantId={selected}
          onPlantSelect={id => {setSelected(id);setListView("active");}}
        />
        <Panel title={focused ? focused.name : "발전기 상세"} action={<div className="detail-navigation"><button className="button secondary" aria-label="이전 발전소" disabled={!listedPlants.length} onClick={() => stepPlant(-1)}>← 이전</button><button className="button secondary" aria-label="다음 발전소" disabled={!listedPlants.length} onClick={() => stepPlant(1)}>다음 →</button></div>}>
          {focused ? (
            <>
              {focusedExcluded && <div className="excluded-generator-note"><strong>운영 제외</strong><p>조회일 기준 최근 3개월간 발전량 기록이 없어 지도·조회 개수에서 제외된 발전기입니다.</p><button type="button" className="button secondary" disabled={!focused.last_seen} onClick={showLatestGeneration}>최종 기록 보기</button></div>}
              <PlantGeneration plant={focused} revision={revision} date={generationDate}/>
              <dl className="asset-details">
                <dt>발전기 ID</dt>
                <dd>{focused.id}</dd>
                {newRecords.has(`${focused.source}:${focused.id}`) && <><dt>발전기 분류</dt><dd><span className="status-pill generator-state" style={statusStyle("new")}>신규 발전기</span></dd></>}
                {stateLabels[focused.status] && <><dt>데이터 상태</dt>
                <dd><span className="status-pill generator-state" style={statusStyle(focused.status)}>{stateLabels[focused.status]}</span></dd></>}
                {focused.status === "anomaly" && <><dt>수집 상태</dt><dd>{stateLabels[focused.collection_status] || "실측 미등록"}</dd></>}
                <dt>위도 / 경도</dt>
                <dd>
                  {focused.latitude ?? "미등록"} /{" "}
                  {focused.longitude ?? "미등록"}
                </dd>
              </dl>
            </>
          ) : (
            <Empty title="목록에서 발전기를 선택하세요">
              설비 정보와 수집 상태를 확인할 수 있습니다.
            </Empty>
          )}
        </Panel>
      </div>
      <details className="weather-records-details generator-list-details" ref={generatorListRef}><summary>발전기 목록 보기 · {filtered.length+excludedPlants.length}개</summary>
      <Panel
        title="발전기 목록"
        action={<span className="quiet-badge">{listedPlants.length}개</span>}
      >
        <div className="management-tabs" role="tablist" aria-label="발전기 목록 구분"><button className="button" role="tab" aria-selected={listView === "active"} onClick={() => setListView("active")}>조회 대상 ({filtered.length}개)</button><button className="button" role="tab" aria-selected={listView === "new"} onClick={() => setListView("new")}>신규 발전기 ({filteredNewPlants.length}개)</button><button className="button" role="tab" aria-selected={listView === "excluded"} onClick={() => setListView("excluded")}>운영 제외 ({excludedPlants.length}개)</button></div>
        {listView === "new" && <p className="workspace-note">{activity.data?.new_cutoff_date} ~ {generationDate} 사이에 첫 발전량 기록이 나타난 발전기입니다.</p>}
        {listView === "excluded" && <p className="workspace-note">조회일 {generationDate} 기준 최근 3개월간 발전량 기록이 없는 발전기입니다. 이름을 선택하면 상세 이력을 확인할 수 있습니다.</p>}
        {activity.loading ? <p role="status">발전기 목록을 조회하고 있습니다…</p> : listedPlants.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>발전기</th>
                  <th>용량</th>
                  <th>위치정보</th>
                  <th>최초 관측</th>
                  <th>최종 관측</th>
                  <th>상태</th>
                </tr>
              </thead>
              <tbody>
                {listedPlants.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <button
                        className="text-button"
                        onClick={() => setSelected(p.id)}
                      >
                        {p.name}
                      </button>
                      {newRecords.has(`${p.source}:${p.id}`) && <span className="status-pill generator-state new-generator-badge" style={statusStyle("new")}>신규</span>}
                      <span className="cell-subtitle">{p.id}</span>
                    </td>
                    <td>{p.capacity_kw == null ? "미확인" : `${fmt(p.capacity_kw / 1000)} MW`}</td>
                    <td>{p.location_status === "linked" ? (coordinateLabels[p.coordinate_status] || "지도 연결") : <span className="status-pill generator-state" style={statusStyle("location_missing")}>위치정보 미확보</span>}</td>
                    <td>{dateLabel(listView === "new" ? newRecords.get(`${p.source}:${p.id}`)?.first_seen : p.first_seen)}</td>
                    <td>{dateLabel(p.last_seen)}</td>
                    <td>
                      {p.status === "anomaly" ? <QualityBadge quality={p.data_quality}/> : <span
                        className="status-pill generator-state" style={statusStyle(p.status)}
                      >
                        {listView === "excluded" ? "운영 제외" : p.publication_state === "not_published" ? p.publication_label : stateLabels[p.status] || "—"}
                      </span>}
                      {p.status === "anomaly" && <span className="cell-subtitle">{listView === "excluded" ? "운영 제외" : stateLabels[p.collection_status] || "실측 미등록"}</span>}
                      {p.data_quality?.status === "hold" && <QualityBadge quality={p.data_quality}/>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty
            title={
              plants.length
                ? "검색 조건에 맞는 발전기가 없습니다"
                : "등록된 발전기가 없습니다"
            }
          />
        )}
        <p className="workspace-note">
          {data?.history_policy} 실제 폐지와 설비·위치·용량 변경 이력은 확인
          근거와 변경 기록이 확보된 뒤 표시합니다.
        </p>
      </Panel>
      </details>
    </>
  );
}

const fields = [
  ["temperature_c", "TMP", "기온", "°C"],
  ["humidity_pct", "REH", "습도", "%"],
  ["wind_speed_ms", "WSD", "풍속", "m/s"],
  ["solar_radiation_mj", null, "일사량", "MJ/m²"],
  ["cloud_cover_10", null, "운량", "할"],
  [null, "SKY", "하늘상태 코드", ""],
  ["precipitation_mm","PCP","강수량","mm"],
];
const archiveFields = {temperature_c:"temperature_2m",humidity_pct:"relative_humidity_2m",wind_speed_ms:"wind_speed_10m",solar_radiation_mj:"shortwave_radiation",cloud_cover_10:"cloud_cover",precipitation_mm:"precipitation"};
export function Weather({ revision }) {
  const mapRef = useRef(null);
  const assets = useResource("workspace/plants", revision);
  const [selectedPlant, setSelectedPlant] = useState("");
  const [selectedRecord, setSelectedRecord] = useState(null);
  const [recordPoint, setRecordPoint] = useState(null);
  const plants = (assets.data?.plants || []).map(p => ({ ...p, portfolio_ids: [] }));
  if (recordPoint?.latitude != null && !plants.some(p => p.id === recordPoint.scope_id)) plants.push({id:recordPoint.scope_id,name:`기상 지점 ${recordPoint.scope_id}`,latitude:recordPoint.latitude,longitude:recordPoint.longitude,capacity_kw:null,portfolio_ids:[]});
  const activePlant = selectedPlant || plants.find(p => p.source === "koen_solar" && p.latitude != null)?.id || plants.find(p => p.latitude != null)?.id || "";
  const [date, setDate] = useState(() => day());
  const [hour, setHour] = useState(12);
  const [model, setModel] = useState("gfs_global");
  const [page, setPage] = useState(0);
  const [size, setSize] = useState(10);
  const [scope, setScope] = useState("");
  const [kind, setKind] = useState("all");
  const q = new URLSearchParams({ date, offset:page*size, limit:size });
  if (scope) q.set("scope_id", scope);
  if (kind !== "all") q.set("kind", kind);
  const resource = useResource(`workspace/weather?${q}`, revision);
  const records = (resource.data?.records || []).filter(
    (r) => kind === "all" || r.kind === kind,
  ).map(r => ({ ...r, values: r.values.category ? { ...r.values, [r.values.category]: r.values.value_raw } : r.values }));
  function changeDate(value) {setDate(value);setPage(0);setSelectedRecord(null);}
  function selectRecord(r) {
    setScope(r.scope_id);setPage(0);setSelectedRecord(r);
    setRecordPoint(r);
    if (r.latitude != null && r.longitude != null) setSelectedPlant(r.scope_id);
    setHour(Number(new Intl.DateTimeFormat("en-GB",{timeZone:"Asia/Seoul",hour:"2-digit",hour12:false}).format(new Date(r.target_at))) % 24);
    if (r.source.includes("jma")) setModel("jma_gsm");
    else if (r.source.includes("gfs")) setModel("gfs_global");
    mapRef.current?.scrollIntoView({behavior:"smooth",block:"start"});
  }
  return (
    <>
      <ResourceState resource={assets}>
        <div className="weather-map-page" ref={mapRef}>
          <PlantWeatherMap plants={plants} groups={[]} selectedGroup="" onGroupChange={() => {}}
            selectedPlantId={activePlant} onPlantSelect={id => {setSelectedPlant(id);if(id !== selectedRecord?.scope_id) setSelectedRecord(null);if(id !== recordPoint?.scope_id) setRecordPoint(null);}} revision={revision}
            date={date} onDateChange={changeDate} hour={hour} onHourChange={h => {setHour(h);setSelectedRecord(null);}} model={model} onModelChange={v => {setModel(v);setSelectedRecord(null);}}
            selectedRecord={selectedRecord} onLocationSelect={s => {setScope(s);setPage(0);}} />
        </div>
      </ResourceState>
      <details className="weather-records-details"><summary>예보 · 관측 원본 기록 보기</summary>
      <div className="workspace-filters">
        <label className="filter-field">
          <span>대상일</span>
          <DateNavigator label="날씨 대상일" value={date} onChange={changeDate}/>
        </label>
        <label className="filter-field">
          <span>지점</span>
          <select
            aria-label="기상 지점"
            value={scope}
            onChange={(e) => {setScope(e.target.value);setPage(0);}}
          >
            <option value="">전체 지점</option>
            {resource.data?.scopes.map((id) => (
              <option key={id}>{id}</option>
            ))}
          </select>
        </label>
        <label className="filter-field">
          <span>자료 종류</span>
          <select
            aria-label="기상 자료 종류"
            value={kind}
            onChange={(e) => {setKind(e.target.value);setPage(0);}}
          >
            <option value="all">예보와 관측</option>
            <option value="weather_forecast">예보</option>
            <option value="weather_observation">실제 관측</option>
          </select>
        </label>
      </div>
      <label className="filter-field"><span>페이지당 기록</span><select aria-label="원본 기록 페이지 크기" value={size} onChange={e => {setSize(Number(e.target.value));setPage(0);}}>{[10,25,50].map(n => <option key={n} value={n}>{n}개씩</option>)}</select></label>
      <p className="workspace-note">지도와 같은 대상일 {date} · 지점을 누르면 해당 위치와 시간으로 지도를 연결합니다.</p>
      <Pagination page={page} size={size} total={resource.data?.total || 0} onPage={setPage} loading={resource.loading}/>
      <ResourceState resource={resource}>
        <Panel
          title="예보 · 실제 관측 기록"
          action={<span className="quiet-badge">{records.length}건</span>}
        >
          <p className="workspace-note">{resource.data?.mapping_status}</p>
          {resource.data?.truncated && (
            <p className="quality-warning">
              현재 페이지에 {size}개씩 표시합니다. 페이지를 바꾸어 전체 기록을 확인하세요.
            </p>
          )}
          {records.length ? (
            <div className="table-wrap weather-table">
              <table>
                <thead>
                  <tr>
                    <th>지점 / 출처</th>
                    <th>종류</th>
                    <th>대상 시각 / 발표 시각</th>
                    <th>원본 수집값</th>
                    {fields.map(([, , label, unit]) => (
                      <th key={label}>
                        {label}
                        {unit && <span className="cell-subtitle">원본 단위</span>}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {records.map((r) => (
                    <tr key={r.id}>
                      <td>
                        <button className="text-button" onClick={() => selectRecord(r)}>{r.scope_id} · 지도에서 보기</button>
                        <span className="cell-subtitle">{r.source}</span>
                      </td>
                      <td>
                        <span
                          className={`status-pill ${r.kind === "weather_forecast" ? "pending" : "good"}`}
                        >
                          {r.kind === "weather_forecast" ? "예보" : "관측"}
                        </span>
                      </td>
                      <td>
                        {time(r.target_at)}
                        <span className="cell-subtitle">
                          발표 {r.issued_at ? time(r.issued_at) : "미제공"}
                        </span>
                      </td>
                      <td><details><summary>수집값 · 단위</summary><pre style={{ whiteSpace: "pre-wrap", maxWidth: "24rem" }}>{JSON.stringify(r.values, null, 2)}</pre></details></td>
                      {fields.map(([obs,fcst,label,unit]) => {
                        const key = archiveFields[obs];
                        const value = r.values.variables ? r.values.variables[key] : r.values[obs] ?? r.values[fcst];
                        const displayUnit = r.values.variables ? r.values.units?.[key] || "" : unit;
                        return <td key={label}>{value == null ? "미수집" : `${typeof value === "number" ? fmt(value) : value} ${displayUnit}`}</td>;
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <Empty title="선택한 조건의 기상 기록이 없습니다">
              예보·관측 수집과 DB 적재 후 표시됩니다. 파일로 수집된 자료는
              자동으로 이 화면에 연결되지 않습니다.
            </Empty>
          )}
          <p className="workspace-note">
            운량(0~10)과 하늘상태 코드(SKY)는 서로 다른 지표입니다. 기상
            오차·발전소별 비교 그래프는 지점 연결과 단위 검증 후 제공됩니다.
          </p>
        </Panel>
      </ResourceState>
      <Pagination page={page} size={size} total={resource.data?.total || 0} onPage={setPage} loading={resource.loading}/>
      </details>
    </>
  );
}
