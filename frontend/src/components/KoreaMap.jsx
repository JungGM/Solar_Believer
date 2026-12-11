import React, { useEffect, useMemo, useRef, useState } from "react";
import { geoMercator, geoPath } from "d3-geo";
import korea from "../data/korea.json";
import { generatorStates } from "./GeneratorStatus";

const colors = ["#367355", "#b98a42", "#7a78ad", "#4c839c", "#b66f67"];
// Location markers, not coastline polygons. Official geographic references are in docs/MAP_SOURCE.md.
const islands = [{ name: "울릉도", longitude: 130.903889, latitude: 37.488056 },
  { name: "독도", longitude: 131.869556, latitude: 37.240778 }];
// Frame the mainland and Jeju; eastern islands must not shift the map's center.
const mainlandFrame = { ...korea, geometry: { ...korea.geometry,
  coordinates: korea.geometry.coordinates.filter(polygon => polygon[0].some(([longitude]) => longitude < 130)),
} };
const capacityLabel = p => p.capacity_kw == null ? "용량 미확인" : `${(p.capacity_kw / 1000).toFixed(1)} MW`;
export function groupColor(id, groups) {
  return colors[
    Math.max(
      0,
      groups.findIndex((g) => g.id === id),
    ) % colors.length
  ];
}

export default function KoreaMap({
  plants,
  isDemo,
  selectedPlantId,
  onPlantSelect,
  weatherPoints = [],
  weatherMetric,
  weatherControls,
  weatherContent,
  title = "발전소 위치",
  colorByStatus = false,
  generationRecords,
}) {
  const [localFocused, setLocalFocused] = useState(null);
  const svgRef = useRef(null);
  const drag = useRef(null);
  const dragged = useRef(false);
  const [view, setView] = useState({ scale:1, x:0, y:0 });
  function zoom(factor, x = 235, y = 196) {
    setView(previous => {
      const scale = Math.max(1, Math.min(6, previous.scale * factor));
      if (scale === 1) return {scale:1,x:0,y:0};
      const ratio = scale / previous.scale;
      return {scale,x:x-(x-previous.x)*ratio,y:y-(y-previous.y)*ratio};
    });
  }
  function mapPosition(event) {
    const point = svgRef.current.createSVGPoint();
    point.x = event.clientX; point.y = event.clientY;
    return point.matrixTransform(svgRef.current.getScreenCTM().inverse());
  }
  useEffect(() => {
    const svg = svgRef.current;
    const wheel = event => {
      event.preventDefault();
      const point = mapPosition(event);
      zoom(Math.exp(-Math.max(-100,Math.min(100,event.deltaY))*0.003),point.x,point.y);
    };
    svg.addEventListener("wheel",wheel,{passive:false});
    return () => svg.removeEventListener("wheel",wheel);
  }, []);
  const focused = selectedPlantId ?? localFocused;
  function setFocused(id) { setLocalFocused(id); onPlantSelect?.(id); }
  const projection = useMemo(
    () =>
      geoMercator().fitExtent(
        [
          [32, 18],
          [438, 372],
        ],
        mainlandFrame,
      ),
    [],
  );
  const path = useMemo(() => geoPath(projection)(korea), [projection]);
  const mapped = plants.filter(
    (p) => Number.isFinite(p.latitude) && Number.isFinite(p.longitude),
  );
  const selected = plants.find((p) => p.id === focused);
  const selectedPosition = selected && Number.isFinite(selected.latitude) && Number.isFinite(selected.longitude)
    ? projection([selected.longitude,selected.latitude]) : null;
  const selectedX = selectedPosition ? selectedPosition[0]*view.scale+view.x : null;
  const selectedY = selectedPosition ? selectedPosition[1]*view.scale+view.y : null;
  const selectedOnScreen = selectedPosition && selectedX >= 0 && selectedX <= 470 && selectedY >= 0 && selectedY <= 392;
  const selectedName = selected ? `선택 · ${selected.name.length > 20 ? `${selected.name.slice(0,19)}…` : selected.name}` : "";
  const labelWidth = Math.min(288,[...selectedName].reduce((width,char) => width+(char.charCodeAt(0)>127 ? 11 : 6),24));
  const labelX = Math.max(8,Math.min(462-labelWidth,(selectedX || 0)-labelWidth/2));
  const labelY = selectedY < 65 ? selectedY+24 : selectedY-49;
  useEffect(() => {
    if (!selectedPosition) return;
    const [x,y] = selectedPosition;
    setView(previous => {
      const screenX = x*previous.scale+previous.x, screenY = y*previous.scale+previous.y;
      if (screenX >= 24 && screenX <= 446 && screenY >= 60 && screenY <= 368) return previous;
      return {...previous,x:235-x*previous.scale,y:196-y*previous.scale};
    });
  }, [focused,selectedPosition?.[0],selectedPosition?.[1]]);
  const cities = [
    [126.98, 37.56, "서울"],
    [127.38, 36.35, "대전"],
    [126.85, 35.16, "광주"],
    [129.07, 35.18, "부산"],
    [126.53, 33.5, "제주"],
  ];
  return (
    <section className="panel map-panel">
      <div className="panel-heading">
        <div>
          <span className="eyebrow">GENERATOR MAP</span>
          <h2>{title}</h2>
        </div>
        <span className="quiet-badge">{mapped.length}개 지점</span>
      </div>
      {weatherControls}
      <div className="map-surface">
        <div className="map-zoom-controls" aria-label="지도 확대 축소">
          <button type="button" aria-label="지도 확대" disabled={view.scale >= 6} onClick={() => zoom(1.4)}>+</button>
          <button type="button" aria-label="지도 축소" disabled={view.scale <= 1} onClick={() => zoom(1/1.4)}>−</button>
          <button type="button" aria-label="지도 원래 크기로 복원" title="원래 크기로 복원" onClick={() => setView({scale:1,x:0,y:0})}><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m14.5 14.5 5 5"/></svg></button>
          <span>{Math.round(view.scale*100)}%</span>
        </div>
        <svg
          ref={svgRef}
          className={view.scale > 1 ? "zoomed-map" : undefined}
          onPointerDown={event => {
            if (event.button !== 0 || view.scale <= 1) return;
            dragged.current = false;
            const point = mapPosition(event);
            drag.current = {pointer:event.pointerId,point,x:view.x,y:view.y};
          }}
          onPointerMove={event => {
            const start = drag.current;
            if (!start || start.pointer !== event.pointerId) return;
            const point = mapPosition(event);
            if (!dragged.current && Math.hypot(point.x-start.point.x,point.y-start.point.y) < 4) return;
            dragged.current = true;
            svgRef.current.setPointerCapture(event.pointerId);
            setView(previous => ({...previous,x:start.x+point.x-start.point.x,y:start.y+point.y-start.point.y}));
          }}
          onPointerUp={() => {drag.current = null;}}
          onPointerCancel={() => {drag.current = null;dragged.current = false;}}
          onClickCapture={event => {if(dragged.current) {event.preventDefault();event.stopPropagation();dragged.current = false;}}}
          viewBox="0 0 470 392"
          role="group"
          aria-label="대한민국 지도와 발전소 위치"
        >
          <defs>
            <pattern
              id="map-dots"
              width="18"
              height="18"
              patternUnits="userSpaceOnUse"
            >
              <circle cx="1" cy="1" r="0.7" fill="#c9d3c4" />
            </pattern>
          </defs>
          <rect width="470" height="392" fill="url(#map-dots)" />
          <g className="map-geography" transform={`translate(${view.x} ${view.y}) scale(${view.scale})`}>
          <path d={path} fill="#e3eadc" stroke="#a3b59c" strokeWidth="1.2" />
          {islands.map(island => {
            const [x,y] = projection([island.longitude,island.latitude]);
            return <g key={island.name} aria-hidden="true"><circle cx={x} cy={y} r={island.name === "독도" ? 2.5 : 4} fill="#c1d3b8" stroke="#78966d" strokeWidth="1"/></g>;
          })}
          {cities.map(([lon, lat, name]) => {
            const [x, y] = projection([lon, lat]);
            return (
              <g key={name} className="city-label" aria-hidden="true">
                <circle cx={x} cy={y} r="2" />
                <text x={x + 7} y={y + 4}>
                  {name}
                </text>
              </g>
            );
          })}
          {mapped.map((plant) => {
            const [x, y] = projection([plant.longitude, plant.latitude]);
            const displayStatus = plant.status === "anomaly" ? "anomaly" : plant.is_new ? "new" : plant.status;
            const color = colorByStatus ? (generatorStates[displayStatus] || generatorStates.no_data).color : colors[0];
            const point = weatherPoints.find(p => p.scope_ids.includes(plant.id)
              && Math.abs(p.latitude - plant.latitude) < 0.00001
              && Math.abs(p.longitude - plant.longitude) < 0.00001);
            const weatherValue = point?.weather?.variables?.[weatherMetric];
            const generation = generationRecords?.find(r => r.scope_id === plant.id && r.source === plant.source);
            const generationValue = generation?.values?.display_generation;
            return (
              <g
                key={plant.id}
                role="button"
                tabIndex="0"
                aria-label={`${plant.name}, ${capacityLabel(plant)}${colorByStatus && plant.is_new ? ", 신규 발전기" : ""}${isDemo ? ", 가상 지점" : ""}`}
                className="plant-marker"
                data-generator-status={colorByStatus ? displayStatus : undefined}
                aria-pressed={focused === plant.id}
                transform={`translate(${x} ${y}) scale(${1/view.scale})`}
                onClick={() => setFocused(plant.id)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    setFocused(plant.id);
                  }
                }}
              >
                <title>
                  {plant.name} · {capacityLabel(plant)}
                  {colorByStatus && plant.is_new ? " · 신규 발전기" : ""}
                  {colorByStatus && plant.status !== "no_data" && generatorStates[plant.status] ? ` · ${generatorStates[plant.status].label}` : ""}
                  {isDemo ? " · 가상 지점" : ""}
                </title>
                <circle cx="0" cy="0" r="14" fill="transparent" />
                <circle
                  cx="0"
                  cy="0"
                  r={focused === plant.id ? 11 : 9}
                  fill={color}
                  fillOpacity="0.15"
                />
                {Number.isFinite(weatherValue) && <text x="8" y="-8"
                  style={{ fontSize: 10, fontWeight: 700, fill: "#194e60", paintOrder: "stroke", stroke: "#fff", strokeWidth: 3, pointerEvents: "none" }}>
                  {weatherMetric === "is_day" ? weatherValue ? "낮" : "밤" : `${weatherValue.toLocaleString("ko-KR",{maximumFractionDigits:2})}${point.weather.units[weatherMetric] || ""}`}
                </text>}
                {generationRecords && <text x="8" y="-8" style={{fontSize:10,fontWeight:700,fill:"#194e60",paintOrder:"stroke",stroke:"#fff",strokeWidth:3,pointerEvents:"none"}}>{Number.isFinite(generationValue) ? `${generationValue.toLocaleString("ko-KR",{maximumFractionDigits:1})} ${generation.values.display_unit}` : "—"}</text>}
                <circle
                  cx="0"
                  cy="0"
                  r={focused === plant.id ? 5.5 : 4.5}
                  fill={color}
                  stroke="#fff"
                  strokeWidth="1.7"
                />
              </g>
            );
          })}
          {mapped.length === 0 && (
            <text x="235" y="212" textAnchor="middle" className="map-empty">
              등록된 발전소 좌표가 없습니다
            </text>
          )}
          </g>
          {selectedOnScreen && <g className="selected-map-location" aria-label={`선택한 위치: ${selected.name}`} pointerEvents="none">
            <title>{selected.name}</title>
            <circle cx={selectedX} cy={selectedY} r="15" fill="none" stroke="#fff" strokeWidth="5"/>
            <circle cx={selectedX} cy={selectedY} r="15" fill="none" stroke="#155ab0" strokeWidth="2.5"/>
            <line x1={selectedX} y1={selectedY < 65 ? selectedY+16 : selectedY-16} x2={Math.max(labelX+12,Math.min(labelX+labelWidth-12,selectedX))} y2={selectedY < 65 ? labelY : labelY+29} stroke="#155ab0" strokeWidth="1.5"/>
            <rect x={labelX} y={labelY} width={labelWidth} height="29" rx="6" fill="#fff" stroke="#155ab0" strokeWidth="1.5"/>
            <text x={labelX+12} y={labelY+19} fill="#164880" fontSize="11" fontWeight="700">{selectedName}</text>
          </g>}
        </svg>
        <span className="north-mark" aria-hidden="true">
          N ↑
        </span>
        {isDemo && <span className="map-demo">가상 발전소 위치</span>}
      </div>
      <div className="map-selection" aria-live="polite">
        {selected ? (
          <>
            <strong>{selected.name}</strong>
            <span>
              {!selectedPosition ? "위치정보 미확보 · 지도에 표시할 수 없음" : <>
              {capacityLabel(selected)} ·{" "}
              {selected.smp_zone === "land" ? "육지" : selected.smp_zone === "jeju" ? "제주" : "구역 미확인"}
              </>}
            </span>
          </>
        ) : (
          <span>지점을 선택하면 발전소 정보를 확인할 수 있습니다.</span>
        )}
      </div>
      {weatherContent}
      {colorByStatus && <div className="generator-status-legend" aria-label="발전기 데이터 상태 색상">{Object.entries(generatorStates).filter(([key]) => ["anomaly","new","recent","stale"].includes(key)).map(([key,state]) => <span key={key}><i style={{background:state.color}}/>{state.label}</span>)}</div>}
      <div className="map-credit">
        Natural Earth · 개략도
      </div>
    </section>
  );
}
