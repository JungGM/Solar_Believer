import React from "react";
import { featureInfo, algorithms } from "./modelPresentation";

const show = (value) => value == null ? "미기록" : typeof value === "object" ? JSON.stringify(value) : String(value);
export function Parameters({ values = {} }) {
  return Object.keys(values).length ? <dl className="model-parameter-list">{Object.entries(values).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{show(value)}</dd></div>)}</dl> : <p className="workspace-note">등록된 설정이 없습니다.</p>;
}

export function TrainingPath({ expert, model }) {
  const record = model.structure_metadata?.experts?.find((e) => e.name === expert.name);
  const sources = [...new Set(expert.feature_columns.map((f) => f.match(/^(jma|gfs)[12]_/i)?.[1]?.toUpperCase()).filter(Boolean))];
  const p = expert.preprocessing || {};
  const macro = record && ["Ver2", "Ver3", "Ver4"].includes(model.family);
  const preprocessing = macro ? `${["extra", "ridge", "mlp"].includes(expert.family) ? "학습 평균으로 결측을 대체하고 결측 표시를 추가합니다." : expert.family === "catboost" ? "발전소 구분을 범주형 변수로 변환하고 모델의 결측 처리를 사용합니다." : "트리 모델의 기본 결측 처리를 사용합니다."} ${["ridge", "mlp"].includes(expert.family) ? "학습 평균·표준편차로 표준화합니다." : "입력 표준화는 적용하지 않습니다."} ${record.spec?.drop_constants ? "학습 구간의 상수 열은 제거합니다." : ""}` : p.description || `${p.median_imputation ? "학습 중앙값으로 결측을 대체하고 결측 표시를 추가합니다." : "저장된 모델의 결측 처리 방식을 사용합니다."} ${p.standard_scaling ? "학습 평균·표준편차로 표준화합니다." : "입력을 표준화하지 않습니다."}`;
  return <><ol className="model-training-flow" aria-label="선택 모델 데이터 변환 과정">
    <li><span>01 · 원본 입력</span><strong>{sources.join(" · ") || "등록된 입력 자료"}</strong><p>기상예보와 시각·발전소 위치를 연결합니다. 아래 입력 목록은 이 개별 모델이 실제 사용하는 변수입니다.</p></li>
    <li><span>02 · 특성 생성</span><strong>{expert.feature_columns.length}개 선택 특성</strong><p>선택 목록의 예보 차이·기상 결합식·태양 위치·주기 인코딩으로 모델 입력을 구성합니다. 변환식은 아래에서 확인할 수 있습니다.</p></li>
    <li><span>03 · 전처리</span><strong>{expert.input_feature_count}개 기록된 입력</strong><p>{preprocessing}</p></li>
    <li><span>04 · 개별 예측</span><strong>{algorithms[expert.family]?.[0] || expert.family}</strong><p>{(p.physical_residual || record?.spec?.residual) ? "물리 근사의 잔차를 학습하고 예측 시 기준값을 더합니다." : "변환한 입력으로 개별 발전량을 예측하고 결합 단계에 전달합니다."}</p></li>
  </ol>{record && <div className="model-detail-callout"><strong>기록된 개별 모델 학습 정보</strong><p>{record.training_start} ~ {record.training_end} · {Number(record.training_rows).toLocaleString("ko-KR")}행 · 손실함수 {record.spec?.loss || "미기록"}</p>{macro && <p>학습 목표는 발전소별 양수 실측의 99백분위로 정규화하고, 학습 목표 상위 0.01%를 제한합니다. 평가 실측에는 이 제한을 적용하지 않습니다.</p>}{record.spec && <details><summary>개별 모델 구성 설정</summary><Parameters values={record.spec}/></details>}</div>}</>;
}

export function StackingDetails({ model, scope, expert, metadata }) {
  const fixed = model.weighting_mode === "fixed", gate = model.gate || {};
  const stack = model.structure_metadata?.stacking || {};
  const table = gate.kind === "constrained_lad_tables";
  const note = metadata.validation_note?.replace("과거순 교차검증과 11월 전방 평가를 구분합니다.", "과거순 교차검증 결과입니다.");
  return <><div className="model-detail-title"><span className="quiet-badge">비중 결합 · 스태킹 학습</span><h3>{model.id} · {fixed ? "수동 고정 비중" : table ? "제약 가중치표 학습" : "동적 스태킹"}</h3><p>{fixed ? "현재 비중은 사용자가 지정한 비율입니다. 이 비율에 대한 스태킹 재학습은 수행하지 않습니다. 아래는 기준 모델의 학습 방식입니다." : model.combination_description || "과거순 OOF 개별 예측의 오차를 학습해 입력 조건에 따른 결합 비중을 계산합니다."}</p></div>
    {expert && <div className="model-detail-callout"><strong>선택한 결합 경로 · {expert.name.replace("_", " · ")}</strong><p>표시 비중 {expert.weight?.[scope] == null ? "미기록" : `${(expert.weight[scope] * 100).toFixed(2)}%`} · {fixed ? "모든 입력에 동일하게 적용" : model.weight_note || "입력 조건에 따라 비중이 달라지며, 구조도에는 평균 비중을 표시합니다."}</p></div>}
    <ol className="model-training-flow" aria-label="스태킹 학습 과정"><li><span>01 · 과거순 OOF</span><strong>학습하지 않은 구간의 개별 예측</strong><p>시간순으로 과거 자료에서 개별 모델을 학습하고 이후 검증 구간을 예측합니다. 해당 표본을 학습한 모델의 예측으로 결합기를 학습하지 않습니다.</p></li><li><span>02 · 메타 학습 자료</span><strong>개별 예측 + 기상·시간 조건</strong><p>{table ? "OOF 예측과 실측으로 발전소·기상 조건별 절대오차를 구성합니다." : "개별 모델 예측과 조건 변수를 입력하고, 예측과 실측의 절대오차를 학습 목표로 사용합니다."} 추론할 때는 해당 시간의 실측을 넣지 않습니다.</p></li><li><span>03 · 비중 학습</span><strong>{table ? "비음수·합 1 제약 최적화" : "예상 오차 → softmax 비중"}</strong><p>{table ? "절대오차를 줄이는 가중치표를 학습하고 관측량에 따라 전역 비중과 축소 결합합니다." : `모델별 예상 절대오차가 작을수록 높은 비중을 부여합니다. 온도 T = ${show(gate.temperature)}.`}{stack.cancellation_strength > 0 && ` 부호 오차도 학습해 과대·과소 예측의 상쇄를 반영합니다(강도 ${stack.cancellation_strength}).`}</p></li><li><span>04 · 최종 결합</span><strong>가중 합과 등록된 후처리</strong><p>{fixed ? "입력한 비율을 합계 1로 정규화해 개별 예측을 결합합니다." : `${stack.anchor_strength > 0 ? `앵커 ${stack.anchor_expert}에 ${stack.anchor_strength * 100}%를 축소 결합합니다. ` : ""}${stack.correction ? `등록된 잔차 보정을 적용합니다(강도 ${show(stack.correction_strength)}).` : "등록된 가산 잔차 보정은 없습니다."}`}</p></li></ol>
    <h4>학습·검증 구간과 누수 방지</h4><p className="model-training-note">{note || "구체적인 OOF 분할 일정이 등록되지 않았습니다."}</p><p className="workspace-note">최종 학습 범위: {metadata.training_start || "미기록"} ~ {metadata.training_end || "미기록"}. 최종 파일의 재학습 범위와 화면 성능을 산출한 검증 구간은 구분합니다.</p>
    <p className="model-equation">{fixed ? "비중ᵢ = 지정 비율ᵢ / 전체 비율 합" : table ? "비중ᵢ ≥ 0, Σ 비중ᵢ = 1 · 조건별 절대오차 최소화" : "기본 비중ᵢ = softmax(−max(예상 절대오차ᵢ, 0) / T)"}<br/>{fixed ? "최종 예측 = Σ(고정 비중ᵢ × 개별 예측ᵢ)" : model.combination_equation || "최종 예측 = Σ(비중ᵢ × 개별 정규화 예측ᵢ) × 발전소 스케일"}</p>
    <div className="expert-detail-grid"><section><h4>{table ? "가중치표 학습 설정" : "절대오차 게이트 하이퍼파라미터"}</h4><Parameters values={table ? stack.weight_tables : stack.error_gate_template || gate.estimator_params}/></section><section><h4>추가 결합 학습 설정</h4>{stack.signed_error_gate_template && <details><summary>부호 오차 게이트</summary><Parameters values={stack.signed_error_gate_template}/></details>}{stack.residual_model_params && <details><summary>잔차 보정 모델</summary><Parameters values={stack.residual_model_params}/></details>}<Parameters values={Object.fromEntries(Object.entries(stack).filter(([key]) => !["error_gate_template","signed_error_gate_template","residual_model_params","weight_tables"].includes(key)))}/></section></div>
    <details className="model-validation-notes"><summary>스태킹 입력 변수 · {gate.features?.length || 0}개</summary><ul className="model-stack-features">{(gate.features || []).map((name) => <li key={name}><strong>{featureInfo(name).label}</strong><code>{name}</code></li>)}</ul></details>
  </>;
}
