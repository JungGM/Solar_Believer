import React, { useState } from "react";
import { Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import KoreaMap from "./KoreaMap";
import DateNavigator from "./DateNavigator";
import { useResource, day, time, fmt } from "./WorkspaceShared";
import { weatherMetrics as metrics } from "./WeatherMetrics";

export default function PlantWeatherMap({ plants, groups, selectedGroup, onGroupChange, selectedPlantId, onPlantSelect, revision,
  date: controlledDate, onDateChange, hour: controlledHour, onHourChange, model: controlledModel, onModelChange, onLocationSelect, selectedRecord }) {
  const [localDate, setLocalDate] = useState(() => day());
  const [localHour, setLocalHour] = useState(12);
  const [localModel, setLocalModel] = useState("gfs_global");
  const date = controlledDate ?? localDate, hour = controlledHour ?? localHour, model = controlledModel ?? localModel;
  const setDate = onDateChange || setLocalDate, setHour = onHourChange || setLocalHour, setModel = onModelChange || setLocalModel;
  const [metric, setMetric] = useState("temperature_2m");
  const query = new URLSearchParams({ date, hour, model });
  const resource = useResource(`workspace/weather-map?${query}`, revision);
  const detailQuery = new URLSearchParams(query);
  if (selectedPlantId) detailQuery.set("scope_id", selectedPlantId);
  const detail = useResource(selectedPlantId ? `workspace/weather-map?${detailQuery}` : null, revision);
  const data = resource.data;
  const points = data?.points || [];
  const plant = plants.find(p => p.id === selectedPlantId);
  const point = plant && points.find(p => p.scope_ids.includes(plant.id)
    && Math.abs(p.latitude - plant.latitude) < 0.00001 && Math.abs(p.longitude - plant.longitude) < 0.00001);
  const weather = point?.weather;
  const hourly = point && point.location_id === detail.data?.selected_location_id ? (detail.data.hourly || []).map(r => ({
    hour: new Date(r.target_at).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", hour12: false }),
    value: r.variables[metric],
  })) : [];
  const unit = weather?.units?.[metric] || data?.hourly?.find(r => r.units?.[metric])?.units[metric] || "";
  const mappedCount = plants.filter(p => points.some(w => w.weather && w.scope_ids.includes(p.id)
    && Math.abs(w.latitude - p.latitude) < 0.00001 && Math.abs(w.longitude - p.longitude) < 0.00001)).length;
  function selectPoint(id) {
    onPlantSelect?.(id);
    const p = plants.find(p => p.id === id);
    const location = p && points.find(w => w.scope_ids.includes(id)
      && Math.abs(w.latitude-p.latitude)<0.00001 && Math.abs(w.longitude-p.longitude)<0.00001);
    onLocationSelect?.(location ? `weatherloc:${location.location_id}` : id.startsWith("grid:") ? id : "");
  }
  const availablePlants = plants.filter(p => points.some(w => w.weather && w.scope_ids.includes(p.id)
    && Math.abs(w.latitude-p.latitude)<0.00001 && Math.abs(w.longitude-p.longitude)<0.00001));
  function stepWeather(direction) {
    if (!availablePlants.length) return;
    const index = availablePlants.findIndex(p => p.id === selectedPlantId);
    const next = index < 0 ? (direction > 0 ? 0 : availablePlants.length - 1) : (index + direction + availablePlants.length) % availablePlants.length;
    selectPoint(availablePlants[next].id);
  }
  return <KoreaMap plants={plants} groups={groups} selectedGroup={selectedGroup} onGroupChange={onGroupChange}
    title="기상예보 지도"
    isDemo={false} selectedPlantId={selectedPlantId} onPlantSelect={selectPoint}
    weatherPoints={points} weatherMetric={metric}
    weatherControls={<div className="weather-map-controls">
      <div className="weather-map-heading"><strong>지도 위 기상예보</strong><span className="quiet-badge">{mappedCount}개 자원 예보 연결</span></div>
      <div className="weather-map-filters">
        <label>예보 대상일<DateNavigator label="지도 예보 대상일" value={date} onChange={setDate}/></label>
        <label>기상모델<select aria-label="지도 기상모델" value={model} onChange={e => setModel(e.target.value)}><option value="gfs_global">NOAA GFS</option><option value="jma_gsm">JMA GSM</option></select></label>
        <label>지도 표시<select aria-label="지도 기상항목" value={metric} onChange={e => setMetric(e.target.value)}>{Object.entries(metrics).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
      </div>
      <label className="weather-map-hour">대상 시간 · {String(hour).padStart(2,"0")}:00 KST<input aria-label="지도 예보 시간" type="range" min="0" max="23" step="1" value={hour} onInput={e => setHour(Number(e.currentTarget.value))} onChange={e => setHour(Number(e.target.value))} /></label>
      <p className="workspace-note">{selectedRecord?.scope_id?.startsWith("grid:") ? `${date} · 기상청 원본 기록 선택` : resource.loading ? "예보를 조회하고 있습니다…" : resource.error || `${date} ${String(hour).padStart(2,"0")}:00 예보 · ${data?.provider || "Open-Meteo"} / ${data?.model_label || model}`}</p>
    </div>}
    weatherContent={<div className="weather-map-detail" aria-live="polite">
      <div className="detail-navigation"><button className="button secondary" aria-label="이전 날씨 지점" disabled={!availablePlants.length} onClick={() => stepWeather(-1)}>← 이전</button><span>{Math.max(0,availablePlants.findIndex(p => p.id === selectedPlantId)+1)}/{availablePlants.length} 지점</span><button className="button secondary" aria-label="다음 날씨 지점" disabled={!availablePlants.length} onClick={() => stepWeather(1)}>다음 →</button></div>
      {selectedRecord?.scope_id?.startsWith("grid:") ? <>
        <h3>{selectedRecord.scope_id} · 기상청 원본 기록</h3>
        <p>{time(selectedRecord.target_at)} · {selectedRecord.values.category} {selectedRecord.values.value_raw ?? "미제공"}</p>
        <p className="workspace-note">기상청 격자 중심 위치입니다. 개별 발전소 좌표와 구분합니다.</p>
      </> : plant ? <>
        <h3>{plant.name} · 기상예보</h3>
        {weather ? <>
          <div className="weather-map-values">{Object.entries(metrics).map(([key, label]) => <div key={key}><span>{label}</span><strong>{weather.variables[key] == null ? "미수집" : key === "is_day" ? weather.variables[key] ? "낮" : "밤" : fmt(weather.variables[key])}<small>{weather.variables[key] == null || key === "is_day" ? "" : weather.units[key] || ""}</small></strong></div>)}</div>
          <p className="workspace-note">대상 {time(weather.target_at)} · {weather.mode === "live_forecast" ? "실시간 수신 예보" : `${weather.lead_days}일 선행 과거 예보`}</p>
        </> : <p className="workspace-note">{!point ? "해당 발전기에 연결된 기상 좌표가 없습니다. 사업소 대표점이나 인근 도시 값으로 대신 표시하지 않습니다." : "선택한 모델·날짜·시간의 예보가 아직 수집되지 않았습니다."}</p>}
        <strong>{metrics[metric]} · 시간대별 예보 {unit}</strong><div className="weather-hourly-chart" aria-busy={detail.loading}>{hourly.length > 0 ? <ResponsiveContainer width="100%" height="100%"><LineChart data={hourly}><XAxis dataKey="hour" tick={{fontSize:10}} interval={5}/><YAxis tick={{fontSize:10}} width={38}/><Tooltip formatter={v => [`${fmt(v)} ${unit}`,metrics[metric]]}/><Line type="monotone" dataKey="value" stroke="#337b87" dot={false} connectNulls={false} isAnimationActive={false}/></LineChart></ResponsiveContainer> : <p className="workspace-note">{detail.loading ? "시간대별 예보를 조회하고 있습니다…" : detail.error || "수집된 시간대별 예보가 없습니다."}</p>}</div>
      </> : <p className="workspace-note">지도나 발전기 목록에서 지점을 선택하면 기상예보·시간대별 그래프·API 출처를 확인할 수 있습니다.</p>}
      <p className="workspace-note">{data?.note || "수집된 기상모델 예보이며 실제 관측값이 아닙니다."}</p>
    </div>}
  />;
}
