export const algorithms = {
  local_lightgbm: ["발전소별 LightGBM", "발전소별로 기록된 입력과 학습 설정을 적용한 개별 학습기입니다."],
  lightgbm: ["LightGBM", "잎 중심 부스팅으로 일사량과 구름의 비선형 상호작용을 학습합니다."],
  xgboost: ["XGBoost", "24·48시간 예보와 두 예보의 차이로 예보 변화에 따른 발전량을 학습합니다."],
  catboost: ["CatBoost", "기온·습도 계열 특성과 발전소 범주를 함께 학습합니다."],
  hist: ["HistGradientBoosting", "맑은하늘·구름 보정 근사에서 남는 잔차를 부스팅으로 학습합니다."],
  extra: ["ExtraTrees", "무작위 분기 기준을 가진 여러 트리로 운량·계절별 패턴을 학습합니다."],
  forest: ["RandomForest", "풍속·강수 등 기상 조건을 여러 결정트리로 학습해 평균합니다."],
  ridge: ["Ridge", "태양 위치·시간·기상 특성을 표준화하고 L2 정규화 선형회귀로 학습합니다."],
  mlp: ["MLP", "표준화한 기온·일사 특성의 비선형 관계를 다층 신경망으로 학습합니다."],
};
const variables = {
  temperature_2m: "2m 기온", relative_humidity_2m: "2m 상대습도", dew_point_2m: "2m 이슬점",
  cloud_cover: "전체 운량", cloud_cover_low: "하층 운량", cloud_cover_mid: "중층 운량", cloud_cover_high: "상층 운량",
  wind_speed_10m: "10m 풍속", wind_direction_10m: "10m 풍향", pressure_msl: "해면 기압",
  precipitation: "강수량", snowfall: "강설량", snow_depth: "적설 깊이", shortwave_radiation: "단파 일사량",
  direct_radiation: "직달 일사량", diffuse_radiation: "산란 일사량", direct_normal_irradiance: "직달 법선 일사량",
  terrestrial_radiation: "대기권 밖 일사량", sunshine_duration: "일조 시간", is_day: "주야 구분",
  latitude: "위도", longitude: "경도", hour_sin: "시간 sin", hour_cos: "시간 cos", year_day_sin: "연중일 sin",
  year_day_cos: "연중일 cos", year: "연도", solar_elevation: "태양 고도", solar_azimuth_sin: "태양 방위각 sin",
  solar_azimuth_cos: "태양 방위각 cos", clear_ghi: "맑은하늘 일사 근사",
};
const derived = {
  cloud_clear_proxy: ["운량 보정 일사 근사", "맑은하늘 일사량 × (1 − 0.75 × (운량/100)^3.4)"],
  cloud_temperature: ["운량 × 기온", "운량 × 기온 / 100"], dew_spread: ["기온·이슬점 차", "기온 − 이슬점"],
  wind_u: ["풍속 동서 성분", "풍속 × sin(풍향)"], wind_v: ["풍속 남북 성분", "풍속 × cos(풍향)"],
  radiation_clear_ratio: ["일사량·맑은하늘 비율", "단파 일사량 / max(맑은하늘 일사량, 20)"],
  pv_temperature_proxy: ["태양광 온도 근사", "기온 + 0.03 × 운량 보정 일사 근사"],
};
export function featureInfo(name) {
  if (name.startsWith("prediction_") || name.startsWith("expert_")) return { name, label: "개별 모델 예측", formula: "과거순 OOF에서 생성한 개별 예측 → 스태킹 입력" };
  if (name === "disagreement") return { name, label: "개별 모델 간 예측 불일치", formula: "같은 표본의 개별 예측 표준편차" };
  if (name === "ensemble_mean") return { name, label: "개별 예측 평균", formula: "개별 모델 예측의 산술평균" };
  if (name.startsWith("plant_")) return { name, label: "발전소 원핫 인코딩", formula: "발전소별 범주를 이진 변수로 구분" };
  if (name.startsWith("revision_")) { const key = name.slice(9).replace(/^gfs_/, ""); return { name, label: `${name.startsWith("revision_gfs_") ? "GFS" : "JMA"} ${variables[key] || key} 예보 변화`, formula: "24h 전 예보 − 48h 전 예보" }; }
  if (name.startsWith("nwp_spread_")) return { name, label: `${variables[name.slice(11)] || name.slice(11)} 모델 간 예보 차이`, formula: "JMA 24h 예보 − GFS 24h 예보" };
  if (name === "nwp_radiation_proxy_spread") return { name, label: "GFS 일사·JMA 물리 근사 차이", formula: "GFS 단파 일사량 − JMA 운량 보정 일사 근사" };
  const forecast = name.match(/^(jma|gfs)([12])_(.+)$/);
  const key = forecast ? forecast[3] : name;
  const trend = key.match(/^radiation_trend_([13])h$/), past = key.match(/^past([13])h_shortwave_radiation$/);
  if (trend || past) return { name, label: `${forecast?.[1].toUpperCase()} ${trend?.[1] || past?.[1]}시간 ${trend ? "일사 변화" : "이전 일사 예보"}`, formula: trend ? `동일 예보의 현재 시각 일사량 − ${trend[1]}시간 전 시각 일사량` : `동일 예보의 ${past[1]}시간 전 시각 단파 일사량` };
  if (["diffuse_fraction", "direct_fraction", "radiation_available"].includes(key)) return { name, label: ({diffuse_fraction:"산란 일사 비율",direct_fraction:"직달 일사 비율",radiation_available:"일사 예보 확보 여부"})[key], formula: key === "radiation_available" ? "일사 예보가 있으면 1, 결측이면 0" : `${key === "diffuse_fraction" ? "산란" : "직달"} 일사량 / max(단파 일사량, 20)` };
  return { name, label: `${forecast ? `${forecast[1].toUpperCase()} ${forecast[2] === "1" ? "24" : "48"}h · ` : ""}${derived[key]?.[0] || variables[key] || key}`,
    formula: key === "pv_temperature_proxy" && forecast?.[1] === "gfs" ? "기온 + 0.03 × GFS 단파 일사량" : derived[key]?.[1] || (name === "clear_ghi" ? "태양 위치로 계산한 Haurwitz 맑은하늘 근사" : /^(hour|year_day)_/.test(name) ? "시간·연중일을 sin/cos로 변환한 주기 특성" : "") };
}
export function featureGroups(expert) {
  const groups = [
    { id: "cross", label: "JMA·GFS 예보 차이", test: (s) => s.startsWith("nwp_") },
    { id: "revision", label: "24·48h 예보 차이", test: (s) => s.startsWith("revision_") },
    { id: "derived", label: "기상 결합·물리 근사", test: (s) => /cloud_clear_proxy|cloud_temperature|dew_spread|wind_[uv]$|radiation_clear_ratio|pv_temperature_proxy/.test(s) },
    { id: "solar", label: "태양 위치·맑은하늘", test: (s) => s.startsWith("solar_") || s === "clear_ghi" },
    { id: "period", label: "시간·계절 주기", test: (s) => /^(hour_|year_day_|year$)/.test(s) },
    { id: "weather", label: "기상예보 입력", test: (s) => /^(jma|gfs)[12]_/.test(s) },
    { id: "plant", label: "발전소·위치", test: (s) => s.startsWith("plant_") || ["latitude", "longitude", "plant_category"].includes(s) },
    { id: "other", label: "추가 특성", test: () => true },
  ].map((group) => ({ ...group, features: [] }));
  expert.feature_columns.forEach((name) => groups.find((g) => g.test(name)).features.push(featureInfo(name)));
  return groups.filter((g) => g.features.length);
}

export function featureSummary(expert) {
  const priorities = {
    radiation: ["cloud_clear_proxy", "cloud_temperature", "pv_temperature_proxy", "cloud_cover"],
    revision: ["revision_cloud_cover", "revision_temperature_2m", "revision_wind_speed_10m"],
    thermal: ["dew_spread", "pv_temperature_proxy", "relative_humidity_2m", "temperature_2m"],
    physics: ["clear_ghi", "cloud_clear_proxy", "solar_elevation", "radiation_clear_ratio"],
    cloud: ["cloud_cover", "relative_humidity_2m", "revision_cloud_cover", "precipitation"],
    weather: ["wind_u", "wind_v", "pressure_msl", "precipitation", "snow_depth"],
  }[expert.topic] || [];
  const labels = priorities.map((token) => expert.feature_columns.find((f) => f === token || f.endsWith(`_${token}`)))
    .filter(Boolean).map((name) => featureInfo(name).label.replace(/^(JMA |GFS )?(24|48)h · /, ""));
  return [...new Set(labels)].slice(0, 3).join(" · ") || featureGroups(expert).map((g) => g.label).join(" · ");
}
