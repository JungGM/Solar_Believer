import React, { useEffect, useRef, useState } from "react";
import catalog from "../modelCatalog.json";
import { Panel, Stat } from "./WorkspaceShared";
import { algorithms, featureGroups, featureSummary } from "./modelPresentation";

const number = (v, digits = 6) => v == null ? "—" : Number(v).toLocaleString("ko-KR", { maximumFractionDigits: digits });
const title = (expert) => expert.name.replace("_", " · ");
const weightLabel = (value, digits = 1) => value == null ? "미기록" : `${number(value * 100, digits)}%`;
const stageNames = { features: "특성공학", model: "개별 예측 모델", weight: "결합 비중", final: "최종 결합 모델" };
function Arrow() {
  return <svg className="architecture-arrow" viewBox="0 0 40 20" aria-hidden="true"><path d="M0 10H35M29 5L35 10L29 15" /></svg>;
}

export function ModelArchitecture({ model, scope, selection, onSelect }) {
  const experts = model.experts;
  const height = experts.length * 128;
  return <div className="architecture-scroll" tabIndex="0" aria-label="모델 구조도 · 좌우로 스크롤 가능"><div className="architecture-grid" style={{ gridTemplateRows: `36px repeat(${experts.length}, 128px)` }}>
    <div className="architecture-column" style={{ gridColumn: 1 }}>01 · 특성공학</div><div className="architecture-column" style={{ gridColumn: 3 }}>02 · 개별 예측</div><div className="architecture-column" style={{ gridColumn: "5 / 8" }}>03 · 비중 결합</div>
    {experts.map((expert, i) => {
      const row = i + 2, active = selection.id === expert.id;
      return <React.Fragment key={expert.id}>
        <button type="button" className={`architecture-node features-node ${active && selection.stage === "features" ? "active" : ""}`} style={{ gridColumn: 1, gridRow: row }} aria-pressed={active && selection.stage === "features"} onClick={() => onSelect(expert.id, "features")} aria-label={`${title(expert)} 특성공학 상세`}><span className="architecture-index">{String(i + 1).padStart(2, "0")} · 입력 {expert.feature_columns.length}개</span><strong>{expert.name.split("_")[0]}</strong><span className="architecture-feature-summary">{featureSummary(expert)}</span></button>
        <div className="architecture-edge" style={{ gridColumn: 2, gridRow: row }}><Arrow /></div>
        <button type="button" className={`architecture-node predictor-node ${active && selection.stage === "model" ? "active" : ""}`} style={{ gridColumn: 3, gridRow: row }} aria-pressed={active && selection.stage === "model"} onClick={() => onSelect(expert.id, "model")} aria-label={`${title(expert)} 모델 상세`}><span className="architecture-index">개별 모델 {String(i + 1).padStart(2, "0")}</span><strong>{algorithms[expert.family]?.[0] || expert.family}</strong><span>{expert.input_count_note || "변환 후 입력"} {expert.input_feature_count}개</span></button>
        <div className="architecture-edge" style={{ gridColumn: 4, gridRow: row }}><Arrow /></div>
        <button type="button" className={`architecture-node weight-node ${active && selection.stage === "weight" ? "active" : ""}`} style={{ gridColumn: 5, gridRow: row }} aria-pressed={active && selection.stage === "weight"} onClick={() => onSelect(expert.id, "weight")} aria-label={`${title(expert)} 결합 비중 상세`}><strong>{weightLabel(expert.weight?.[scope])}</strong><span>{model.weighting_mode === "fixed" ? "고정 비중" : "평균 비중"}</span></button>
      </React.Fragment>;
    })}
    {experts.length > 0 && <svg className="architecture-merge" style={{ gridColumn: 6, gridRow: `2 / span ${experts.length}` }} viewBox={`0 0 64 ${height}`} preserveAspectRatio="none" aria-hidden="true">{experts.map((expert, i) => <path key={expert.id} d={`M0 ${(i + 0.5) * 128}H30V${height / 2}H59`} />)}<path d={`M53 ${height / 2 - 5}L60 ${height / 2}L53 ${height / 2 + 5}`} /></svg>}
    <button type="button" className={`architecture-final ${selection.stage === "final" ? "active" : ""}`} style={{ gridColumn: 7, gridRow: experts.length ? `2 / span ${experts.length}` : 2 }} aria-pressed={selection.stage === "final"} onClick={() => onSelect(null, "final")}><span className="eyebrow">최종 모델</span><strong>{model.id}</strong><span>{model.weighting_mode === "fixed" ? "고정 비중 결합" : "동적 비선형 스태킹"}</span><span className="architecture-output">{model.combination_equation ? "비중 결합 + 설정된 보정" : "Σ 비중 × 개별 예측"}<br />↓<br />최종 발전량</span></button>
  </div></div>;
}

function ExpertDetails({ expert, stage, scope, model }) {
  const groups = featureGroups(expert), preprocess = expert.preprocessing;
  return <><div className="model-detail-title"><span className="quiet-badge">{stageNames[stage]}</span><h3>{title(expert)}</h3><p>{expert.description || algorithms[expert.family]?.[1] || "등록된 입력 특성과 설정을 사용하는 개별 예측 모델입니다."}</p></div>
    {stage === "weight" && <div className="model-detail-callout"><strong>{weightLabel(expert.weight?.[scope], 2)} · {model.weighting_mode === "fixed" ? "고정 비중" : model.weight_note || `시험 ${scope === "day" ? "주간" : "전체 시간"} 평균`}</strong><p>{model.weighting_mode === "fixed" ? "편집한 비중을 모든 시험 표본에 동일하게 적용합니다." : `${model.id}의 게이트가 입력 조건별 예상 절대오차를 추정하며, 오차가 낮을수록 높은 비중을 부여합니다. 고정 계수가 아닙니다.`}</p></div>}
    <div className="expert-detail-grid"><section><h4>사용한 특성공학</h4><div className="feature-group-list">{groups.map((group) => <details key={group.id} open={group.id === "derived" || group.id === "revision"}><summary>{group.label} <span>{group.features.length}개</span></summary>{group.id === "plant" ? <p>위도·경도와 발전소 구분 변수를 사용합니다. {preprocess.native_plant_category ? "발전소 원핫 변수를 하나의 범주형 변수로 바꾸어 입력합니다." : "발전소별 원핫 인코딩으로 개별 발전소를 구분합니다."}</p> : <ul>{group.features.map((f) => <li key={f.name}><strong>{f.label}</strong>{f.formula && <span>{f.formula}</span>}<code>{f.name}</code></li>)}</ul>}</details>)}</div></section>
      <section><h4>입력 처리와 학습 설정</h4><ul className="model-notes"><li>선택된 입력 변수 {expert.feature_columns.length}개 → 전처리 후 {expert.input_feature_count}개</li><li>{preprocess.description || (preprocess.median_imputation ? "학습 자료의 중앙값으로 결측을 대체하고 결측 표시 변수를 추가합니다." : "모델의 기본 결측 처리 방식을 사용합니다.")}</li>{!preprocess.description && <li>{preprocess.standard_scaling ? "학습 구간의 평균·표준편차로 입력을 표준화합니다." : "입력 표준화를 적용하지 않습니다."}</li>}{preprocess.physical_residual && <li>맑은하늘·구름 근사를 기준으로 잔차를 학습합니다.</li>}</ul><dl className="model-parameter-list">{Object.entries(expert.params).map(([key, value]) => <div key={key}><dt>{({ iterations: "반복 횟수", depth: "트리 깊이", learning_rate: "학습률", l2: "L2 정규화", leaves: "리프 수", trees: "트리 수", min_leaf: "리프 최소 표본", max_features: "입력 특성 비율", alpha: "정규화 강도", width: "은닉층 너비" })[key] || key}</dt><dd>{typeof value === "number" ? number(value, 6) : String(value)}</dd></div>)}</dl></section></div>
  </>;
}

async function request(path, options = {}) {
  const response = await fetch(`/api/v1/model-analysis/${path}`, { ...options, headers: { "Content-Type": "application/json" }, signal: options.signal || AbortSignal.timeout(30000) });
  if (!response.ok) { let message = `요청 실패 (HTTP ${response.status})`; try { const body = await response.json(); if (typeof body.detail === "string") message = body.detail; } catch {} throw new Error(message); }
  return response.status === 204 ? null : response.json();
}

export default function ModelAnalysis({ revision }) {
  const [stored, setStored] = useState(null), [version, setVersion] = useState(catalog.default_model);
  const [family, setFamily] = useState(""), [busy, setBusy] = useState(false), [message, setMessage] = useState(""), [error, setError] = useState("");
  const [template, setTemplate] = useState(catalog.models[0]?.id || "");
  const [editing, setEditing] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    const refresh = () => { if (busy || editing || document.hidden) return; request("models", { signal: controller.signal }).then((data) => { setStored(data); }).catch((e) => { if (e.name !== "AbortError") setError(e.message); }); };
    refresh(); const timer = setInterval(refresh, 15000);
    document.addEventListener("visibilitychange", refresh);
    return () => { controller.abort(); clearInterval(timer); document.removeEventListener("visibilitychange", refresh); };
  }, [revision, busy, editing]);
  const models = stored?.models || [], families = [...new Set(models.map((m) => m.family))];
  const activeFamily = families.includes(family) ? family : models.find((m) => m.id === version)?.family || families[0];
  const variants = models.filter((m) => m.family === activeFamily);
  const model = variants.find((m) => m.id === version) || variants[0];
  async function action(kind, weights) {
    if (kind === "delete" && !window.confirm(`${model.id} 모델 설정을 DB에서 삭제할까요?`)) return;
    setBusy(true); setError(""); setMessage("");
    try {
      if (kind === "delete") {
        await request(`models/${encodeURIComponent(model.id)}?revision=${model.revision}`, { method: "DELETE" });
        setStored((old) => ({ ...old, models: old.models.filter((m) => m.id !== model.id) }));
        setMessage(`${model.id} 삭제 완료 · DB에서 제거했습니다.`);
      } else {
        const result = await request(kind === "add" ? "models" : `models/${encodeURIComponent(model.id)}`, { method: kind === "add" ? "POST" : "PUT", body: JSON.stringify(kind === "add" ? { ...(model ? { base_model_id: model.id } : { template_id: template }), weights: weights || null } : { revision: model.revision, weights }) });
        setStored((old) => ({ ...old, models: [...old.models.filter((m) => m.id !== result.id), result].sort((a, b) => a.id.localeCompare(b.id, undefined, { numeric: true })) }));
        setFamily(result.family); setVersion(result.id); setMessage(`${result.id} ${kind === "add" ? "추가" : "저장"} 완료 · DB 반영됨`);
      }
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="model-analysis">
    {error && <div className="error" role="alert">{error}</div>}{message && <p className="model-save-status" role="status">{message}</p>}
    {!stored ? <p role="status">DB 모델 목록을 불러오고 있습니다…</p> : !model ? <Panel title="저장된 모델이 없습니다"><label className="filter-field"><span>추가할 기준 모델</span><select aria-label="추가할 기준 모델" value={template} onChange={(e) => setTemplate(e.target.value)}>{catalog.models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</select></label><button className="button" disabled={busy} onClick={() => action("add")}>모델 추가</button></Panel> : <ModelView key={`${model.id}:${model.revision}`} model={model} models={models} metadata={{ ...stored, ...model.evaluation_metadata }} busy={busy} onAction={action} onEditing={setEditing}
      selectors={<><label className="filter-field"><span>모델 계열</span><select aria-label="모델 계열" value={activeFamily} disabled={busy} onChange={(e) => { setFamily(e.target.value); setVersion(models.find((m) => m.family === e.target.value)?.id); }}>{families.map((f) => <option key={f}>{f}</option>)}</select></label><label className="filter-field"><span>세부 모델</span><select aria-label="세부 모델" value={model.id} disabled={busy} onChange={(e) => setVersion(e.target.value)}>{variants.map((m) => <option key={m.id} value={m.id}>{m.label || m.id}</option>)}</select></label></>} />}
  </div>;
}

function ModelView({ model, models, metadata, selectors, busy, onAction, onEditing }) {
  const scopeOptions = (model.scopes || [{id:"day",label:"주간"},{id:"all",label:"전체 시간"}]).filter((option) => option.id !== "november");
  const initialScope = scopeOptions.some((option) => option.id === model.default_scope) ? model.default_scope : scopeOptions[0].id;
  const validationNote = metadata.validation_note?.replace("과거순 교차검증과 11월 전방 평가를 구분합니다.", "과거순 교차검증 결과입니다.");
  const [scope, setScope] = useState(initialScope), [plant, setPlant] = useState("");
  const [selection, setSelection] = useState({ id: null, stage: "features" });
  const [manual, setManual] = useState(false), [values, setValues] = useState(() => Object.fromEntries(model.experts.map((e) => [e.id, Number(((e.weight[initialScope] || 0) * 100).toFixed(1))])));
  const [preview, setPreview] = useState(null), [previewError, setPreviewError] = useState("");
  const sum = Object.values(values).reduce((a, b) => a + b, 0), validWeights = sum > 0;
  useEffect(() => { onEditing(manual); return () => onEditing(false); }, [manual, onEditing]);
  const previewKey = JSON.stringify([model.id, scope, values]);
  useEffect(() => {
    if (!manual || !validWeights) return;
    const controller = new AbortController(); setPreviewError("");
    const timer = setTimeout(() => request("preview", { method: "POST", signal: controller.signal, body: JSON.stringify({ model_id: model.id, scope, weights: values }) }).then((data) => setPreview({ key: previewKey, data })).catch((e) => { if (e.name !== "AbortError") setPreviewError(e.message); }), 350);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [manual, previewKey]);
  const previewData = preview?.key === previewKey ? preview.data : null;
  const totals = manual ? previewData?.metrics : model.metrics[scope];
  const metrics = plant ? totals?.per_plant[plant] : totals;
  const viewModel = manual ? { ...model, weighting_mode: "fixed", experts: model.experts.map((e) => ({ ...e, weight: Object.fromEntries(Object.keys(model.metrics).map((key) => [key, validWeights ? values[e.id] / sum : null])) })) } : model;
  const expert = viewModel.experts.find((e) => e.id === selection.id) || viewModel.experts[0];
  const selected = { ...selection, id: expert?.id }, raw = Boolean(plant), detailRef = useRef(null);
  const fixed = viewModel.weighting_mode === "fixed";
  const meanActualNormalization = metadata.normalization_scheme === "equal_plant_mean_actual";
  function selectNode(id, stage) { setSelection({ id, stage }); detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }
  return <>
    <div className="model-selection-bar">{selectors}<label className="filter-field"><span>평가 발전소</span><select aria-label="평가 발전소" value={plant} onChange={(e) => setPlant(e.target.value)}><option value="">전체 발전소</option>{metadata.plants.filter((p) => model.metrics[scope].per_plant[p.id]).map((p) => <option key={p.id} value={p.id}>{p.name} · {p.id}</option>)}</select></label><div className="filter-field"><span>평가 시간</span><div className="segmented">{scopeOptions.map((option) => <button key={option.id} aria-pressed={scope === option.id} onClick={() => { setScope(option.id); if (plant && !model.metrics[option.id].per_plant[plant]) setPlant(""); }}>{option.label}</button>)}</div></div></div>
    <div className="model-edit-toolbar"><div><button className="button secondary" aria-pressed={manual} disabled={busy} onClick={() => { setManual(!manual); setPreviewError(""); }}>{manual ? "저장된 비중 복원" : "비중 직접 조절"}</button><span className="quiet-badge">{manual ? "미저장 · 고정 비중 미리보기" : fixed ? "DB 저장 · 고정 비중" : "DB 저장 · 학습된 동적 비중"}</span></div><div><button className="button secondary" disabled={busy || (manual && !previewData)} onClick={() => onAction("add", manual ? values : null)}>새 세부모델 추가</button><button className="button" disabled={busy || !manual || !previewData} onClick={() => onAction("save", values)}>{busy ? "처리 중…" : "수정 저장"}</button><button className="button model-delete" disabled={busy} onClick={() => onAction("delete")}>삭제</button></div></div>
    {manual && <Panel title="결합 비중 편집" action={<button className="text-button" disabled={busy} onClick={() => setValues(Object.fromEntries(model.experts.map((e) => [e.id, 100 / model.experts.length])))}>균등 비중</button>}><p className="workspace-note">{model.supports_weight_preview === false && "이 모델은 개별 시험 예측 행이 등록되지 않아 편집 후 성능은 미계산으로 표시합니다. "}입력한 비율은 합계 100%로 정규화됩니다. 고정 비중으로 시험 예측을 다시 결합하므로 학습된 동적 스태킹의 성능과 다를 수 있습니다.</p><div className="model-weight-editor">{model.experts.map((e, i) => <label key={e.id}><span>{title(e)}</span><div><input type="range" aria-label={`${title(e)} 비중 슬라이더`} min="0" max="100" step="0.1" value={values[e.id]} disabled={busy} onChange={(event) => setValues({ ...values, [e.id]: Number(event.target.value) })}/><input type="number" aria-label={`${title(e)} 비중 값`} min="0" max="100" step="0.1" value={values[e.id]} disabled={busy} onChange={(event) => { const value = Number(event.target.value); setValues({ ...values, [e.id]: Number.isFinite(value) ? Math.max(0, Math.min(100, value)) : 0 }); }}/><strong>{validWeights ? number(values[e.id] / sum * 100, 1) : "—"}%</strong></div></label>)}</div>{!validWeights && <p className="error" role="alert">비중 합이 0입니다. 하나 이상의 비중을 높여주세요.</p>}{previewError && <p className="error" role="alert">{previewError}</p>}{validWeights && !previewData && !previewError && <p role="status">변경한 비중으로 시험 오차를 계산하고 있습니다…</p>}</Panel>}
    <section className="kpis" aria-label="모델 예측 오차">
      <Stat label={raw ? "MAE · 평균 절대오차" : "MAE · 발전소별 정규화"} value={number(raw ? metrics?.mae : metrics?.normalized_mae, raw ? 3 : 6)} unit={raw ? "원천 단위" : ""} note={raw ? "선택 발전소의 실제 값과 예측 값 비교" : meanActualNormalization ? "평가 실측 평균 기준 · 발전소별 동일 비중" : model.supports_weight_preview === false ? "원천 단위 MAE는 발전소를 선택하세요" : "발전소별 초기 학습 실측 99백분위 기준"} accent="gold" />
      <Stat label="실측 대비 오차율 · WAPE" value={number(metrics?.wape, 2)} unit="%" note={raw ? "절대오차 합 ÷ 실측 절댓값 합 × 100" : `실측 합이 0보다 큰 ${totals?.wape_plants ?? "—"}개 발전소 WAPE 평균`} />
      <Stat label={raw ? "RMSE · 평균 제곱근 오차" : "RMSE · 발전소별 정규화"} value={number(raw ? metrics?.rmse : metrics?.normalized_rmse, raw ? 3 : 6)} unit={raw ? "원천 단위" : ""} note="큰 예측 오차에 더 민감한 지표" />
      <Stat label="평가 표본" value={number(metrics?.rows, 0)} unit="개" note={metadata.imported ? scopeOptions.find((o) => o.id === scope)?.label : `${metadata.test_start} ~ ${metadata.test_end}`} />
    </section>
    <p className="model-metric-note">{metadata.imported ? validationNote : raw ? "MAE·RMSE는 해당 발전소 원천 단위이며 kWh로 인증된 값이 아닙니다." : "전체 MAE·RMSE는 발전소별 스케일로 정규화했습니다. 원천 단위 MAE는 발전소를 선택하면 표시됩니다."} WAPE는 실측 기준 오차율이며 실측 합이 0이면 계산에서 제외합니다. {metadata.imported ? "" : "주간은 태양 고도 0° 초과 구간입니다."}</p>
    <Panel title={`${model.id} 모델 구조`} action={<span className="quiet-badge">개별 모델 {model.experts.length}개</span>}><p className="workspace-note">특성공학·개별 모델·비중을 누르면 아래에 상세 정보가 표시됩니다. {fixed ? "표시된 고정 비중으로 개별 예측을 결합합니다." : model.weight_note || `비중은 독립 시험 ${scope === "day" ? "주간" : "전체 시간"} 평균이며 실제 입력에 따라 달라집니다.`}</p><ModelArchitecture model={viewModel} scope={scope} selection={selected} onSelect={selectNode}/></Panel>
    <div ref={detailRef} className="model-selection-detail" aria-live="polite"><Panel title="선택 항목 상세">
      {selection.stage === "final" ? <><div className="model-detail-title"><h3>{model.id} · {fixed ? "고정 비중 결합" : "동적 비선형 스태킹"}</h3><p>{fixed ? "편집한 비중을 합계 1로 정규화해 모든 시험 표본에 동일하게 적용합니다." : model.combination_description || `과거 자료만 사용한 OOF 예측의 절대오차를 학습해 개별 모델 ${model.experts.length}개의 비중을 정합니다.`}{!model.combination_equation && " 가중 합에 발전소 스케일을 적용해 발전량을 출력합니다."}</p></div>{!fixed && <div className="model-tags"><span>게이트 깊이 {model.gate.estimator_params.max_depth}</span><span>게이트별 트리 {model.gate.estimator_params.n_estimators}개</span><span>게이트 입력 {model.gate.features.length}개</span><span>온도 {model.gate.temperature}</span></div>}<p className="model-equation">{fixed ? "비중ᵢ = 입력한 비율ᵢ / 전체 비율의 합" : model.combination_equation || "비중ᵢ = softmax(−max(예상 절대오차ᵢ, 0) / 온도)"}{!model.combination_equation && <><br />최종 예측 = Σ(비중ᵢ × 개별 정규화 예측ᵢ) × 발전소 스케일</>}</p><div className="model-weight-list">{viewModel.experts.map((e) => <button key={e.id} onClick={() => setSelection({ id: e.id, stage: "weight" })}><span>{title(e)}</span><strong>{weightLabel(e.weight?.[scope], 2)}</strong></button>)}</div></> : expert ? <ExpertDetails expert={expert} stage={selection.stage} scope={scope} model={viewModel}/> : <p>등록된 개별 모델이 없습니다.</p>}
    </Panel></div>
    <Panel title="최종 모델 평가 비교"><div className="table-wrap"><table><thead><tr><th scope="col">모델</th><th scope="col">{raw ? "MAE · 원천 단위" : "정규화 MAE"}</th><th scope="col">실측 대비 WAPE</th><th scope="col">{raw ? "RMSE · 원천 단위" : "정규화 RMSE"}</th><th scope="col">표본 수</th></tr></thead><tbody>{models.filter((m) => m.metrics[scope]).map((m) => { const r = plant ? m.metrics[scope].per_plant[plant] : m.metrics[scope]; return <tr key={m.id} className={m.id === model.id ? "model-selected-row" : ""}><th scope="row">{m.label || m.id}</th><td>{number(raw ? r?.mae : r?.normalized_mae)}</td><td>{r?.wape == null ? "—" : `${number(r.wape, 2)}%`}</td><td>{number(raw ? r?.rmse : r?.normalized_rmse)}</td><td>{number(r?.rows, 0)}</td></tr>; })}{manual && <tr className="model-draft-row"><th scope="row">{model.id} · 미저장</th><td>{number(raw ? metrics?.mae : metrics?.normalized_mae)}</td><td>{metrics?.wape == null ? "—" : `${number(metrics.wape, 2)}%`}</td><td>{number(raw ? metrics?.rmse : metrics?.normalized_rmse)}</td><td>{number(metrics?.rows, 0)}</td></tr>}</tbody></table></div></Panel>
    <details className="model-validation-notes"><summary>평가 방법과 데이터 범위</summary>{metadata.imported ? <p>{validationNote} · 학습 {metadata.training_start} ~ {metadata.training_end}. 비중은 {model.weight_note}입니다. 동일 평가 범위의 모델만 비교표에 표시합니다.</p> : <><p>학습: {metadata.training_start} ~ {metadata.training_end} · {metadata.training_plants}개 발전소 · {number(metadata.training_rows, 0)}행. 초기 학습(2022–2024), 튜닝(2025.01–03), OOF(2025.04–12), 구조 선택(2026.01–06), 독립 시험(2026.07–10) 순서입니다.</p><p>고정 24·48시간 전 JMA 예보의 과거 모의 검증입니다. 실제 발표·입수 시각 기반 운영 성능은 별도 검증이 필요합니다. 최종 재학습 파일은 시험 기간을 학습에 포함했으며, 위 지표는 재학습 전 독립 시험의 예측·실측으로 계산했습니다.</p><p>전체 WAPE는 발전소별 WAPE의 산술평균입니다. 서로 다른 원천 단위를 합산하지 않습니다. 시간별 실측이 0인 표본도 오차 합에 포함하며, 발전소 전체 실측 합이 0이면 해당 오차율은 계산하지 않습니다. 웹에서 조절한 비중은 시험 자료에서 탐색한 값이므로 새로운 독립 시험 성능으로 간주하지 않습니다.</p><p>저장·삭제 대상은 DB의 모델 구성과 결합 비중입니다. 저장된 학습 파일 자체는 변경하지 않습니다.</p></>}</details>
  </>;
}
