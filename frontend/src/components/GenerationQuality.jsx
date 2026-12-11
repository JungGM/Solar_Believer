import React from "react";
import { statusStyle } from "./GeneratorStatus";

export function QualityBadge({ quality }) {
  if (!quality || !["anomaly", "hold"].includes(quality.status)) return null;
  return <span className="status-pill generator-state" style={statusStyle(quality.status)} title={quality.reasons.join(" · ")}>{quality.label}</span>;
}

export function QualityNotice({ quality }) {
  if (!quality || !["anomaly", "hold"].includes(quality.status)) return null;
  const review = quality.review;
  return <div className="generation-quality-note" role="note">
    <QualityBadge quality={quality}/>
    <ul>{quality.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
    <p className="workspace-note">발전기 이력의 품질 판정입니다. 조회일의 개별 수치가 모두 오류라는 의미는 아닙니다.</p>
    {review && <p className="workspace-note">점검 범위: {review.reviewed_start.slice(0, 10)} ~ {review.reviewed_end_exclusive.slice(0, 10)} 미만 · 점검일 {review.snapshot_at.slice(0, 10)}</p>}
    {quality.affected_months.length > 0 && <details><summary>이상 분포 확인 월 · {quality.affected_months.length}개월</summary><p className="workspace-note">{quality.affected_months.join(", ")}</p></details>}
  </div>;
}
