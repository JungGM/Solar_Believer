import React from "react";
import RecordsPanel from "./components/RecordsPanel";
import CollectionPanel from "./components/CollectionPanel";
import ModelAnalysis from "./components/ModelAnalysis";
import EssSimulator from "./components/EssSimulator";
import PredictionLab, { PredictionOverview } from "./components/PredictionLab";
import { Assets, Weather } from "./components/AssetWeather";
import { useResource, ResourceState } from "./components/WorkspaceShared";

export const pages = [
  {
    id: "home",
    label: "홈 · 운영 현황",
    icon: "◫",
    description: "예측을 실행하고 저장된 결과를 실측과 비교하세요.",
  },
  {
    id: "forecast",
    label: "발전량 예측 · 실행",
    icon: "☀",
    description: "같은 발전소와 예보로 여러 모델을 실행하고 결과를 저장하세요.",
  },
  {
    id: "results",
    label: "예측 결과 · 비교",
    icon: "▥",
    description: "저장된 예측과 실제 발전량을 공통 시간 구간에서 비교하세요.",
  },
  {
    id: "ess",
    label: "ESS 운영 · 수익 비교",
    icon: "▤",
    description: "태양광 예측으로 ESS를 운영하고, 발전 즉시 판매와 수익을 비교하세요.",
  },
  {
    id: "plants",
    label: "발전기 이력",
    icon: "◎",
    description: "발전기의 위치와 기본 정보, 데이터 관측 이력을 확인하세요.",
  },
  {
    id: "weather",
    label: "날씨 · 예보 비교",
    icon: "☁",
    description: "지도에서 지점별 기상예보와 시간대별 변화, 제공 API를 확인하세요.",
  },
  {
    id: "models",
    label: "모델 구조 · 평가",
    icon: "▦",
    description: "",
  },
  {
    id: "manage",
    label: "데이터 · 모델 관리",
    icon: "⚙",
    description: "수집 자료와 원천별 수집 상태, 작업 이력을 확인하세요.",
  },
];

export default function Workspace({ page, revision, navigate, onRefresh }) {
  const info = pages.find((p) => p.id === page);
  const assets = useResource(page === "plants" ? "workspace/plants" : null, revision);
  return <div className="workspace-content">
    <div className="page-title"><div><span className="eyebrow">SOLAR OPERATIONS</span><h1>{info.label}</h1>{info.description && <p>{info.description}</p>}</div><div className="page-actions"><button className="button secondary" onClick={onRefresh}>새로고침</button></div></div>
    {page === "home" && <PredictionOverview navigate={navigate} revision={revision}/>}
    {["forecast","results"].includes(page) && <PredictionLab key={page} view={page} revision={revision} navigate={navigate}/>}
    {page === "plants" && <ResourceState resource={assets}><Assets data={assets.data} revision={revision}/></ResourceState>}
    {page === "weather" && <Weather revision={revision}/>}
    {page === "models" && <ModelAnalysis revision={revision}/>}
    {page === "ess" && <EssSimulator revision={revision}/>}
    {page === "manage" && <Management revision={revision}/>}
  </div>;
}

function Management({ revision }) {
  return (
    <>
      <div className="management-intro">
        <strong>수집 자료와 작업 이력을 한곳에서</strong>
        <p>
          수집된 자료와 제공 API를 조회하고, 작업 이력에서 수집 성공·실패를
          확인하세요.
        </p>
      </div>
      <CollectionPanel revision={revision} />
      <details className="weather-records-details management-records-details">
      <summary>작업 이력 보기</summary>
      <RecordsPanel view="job-runs" refreshRevision={revision} />
      </details>
    </>
  );
}
