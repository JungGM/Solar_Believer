export const generatorStates = {
  anomaly: { label: "이상데이터", color: "#be4343" },
  hold: { label: "학습 보류", color: "#b66a13" },
  new: { label: "신규 발전기", color: "#7950c4" },
  recent: { label: "최근 실측 있음", color: "#287b50" },
  stale: { label: "장기 미수집", color: "#b66a13" },
  no_data: { label: "실측 미등록", color: "#697581" },
  location_missing: { label: "위치정보 미확보", color: "#be4343" },
};
export const statusStyle = status => ({ "--data-status-color": (generatorStates[status] || generatorStates.no_data).color });
