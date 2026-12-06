"""Record verified fresh final models, comparisons and actual bytes in DB."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import time

import pandas as pd

from backend.app.db import session_factory
from backend.app.model_artifacts import publish_models,verified_database_bytes
from backend.app.model_auto_import import sync_verified_models
from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.store_solar_final_models import legacy_definitions
from scripts.solar_common_comparison import comparisons as common_comparisons

MODEL_FAMILY="Ver10"
ADDITIONAL_SOURCE_PATHS=()

def reports():
    result=read(REPORT/"evaluation.json")
    comparisons=common_comparisons(ROOT)
    november_available=[r for r in comparisons if r["november_wape_pct"] is not None]
    save_json(REPORT/"comparison_with_existing.json",dict(models=comparisons,
        common_cv_targets_identical=True,common_november_targets_identical=True,
        source_quality_cohort_revision=result.get("quality_cohort_revision"),
        old_published_scores_preserved=True,comparison_scores_recomputed_from_saved_predictions=True,
        final_fresh_model_selected_before_2026_comparison=result["selected_from_2025_cv"],
        observed_best_cv_model=min(comparisons,key=lambda r:r["cv_wape_pct"])["version"],
        observed_best_november_model=min(november_available,key=lambda r:r["november_wape_pct"])["version"],
        observed_scores_are_development_re_evaluations=True))
    lines=["# 마지막 최종 모델 비교", "",
        f"새 학습 범위: 2022-01-01~2026-10-31, 정제 후 {result['retained_plants']}개 발전소 {result['final_training_rows']:,}행 전량.","",
        "| 모델 | 공통 2026년 1~10월 WAPE | 공통 11월 3~28일 WAPE | 최종 학습 행 |",
        "|---|---:|---:|---:|"]
    for v in comparisons:
        nov=f"{v['november_wape_pct']:.3f}%" if v['november_wape_pct'] is not None else "저장 예측 없음"
        rows=f"{v['training_rows']:,}" if v['training_rows'] is not None else "기존 보고서 참조"
        lines.append(f"| {v['version']} | {v['cv_wape_pct']:.3f}% | {nov} | {rows} |")
    composition="Ver10_1: 새 딥러닝 후보 풀에서 결합. Ver10_2: 새 머신러닝 후보 풀에서 결합. Ver10_3: 두 계열의 혼합 후보 풀에서 선택해 결합." if MODEL_FAMILY=="Ver10" else (
        f"{MODEL_FAMILY}_1: 이번에 새로 학습한 물리·과거규모 보정 전문가만 결합. "
        f"{MODEL_FAMILY}_2: Ver10 머신러닝 대조군·새 전문가의 후보 풀에서 선택. "
        f"{MODEL_FAMILY}_3: Ver10 머신러닝·딥러닝 대조군·새 전문가의 후보 풀에서 선택. "
        "Ver10 대조군의 기존 적합을 새 딥러닝 학습이라고 표시하지 않는다.")
    if f'{MODEL_FAMILY}_4' in result['final_models']:
        composition += f" {MODEL_FAMILY}_4: 2025년 OOF에서 개선 기준을 통과한 조건별 결합·과거 잔차 보정. 비중은 기본 결합을 설명하며 추가 보정은 별도로 기록한다."
    lines += ["", composition+" 실제 채택 계열은 구조 JSON을 따른다.",
        "주 평가 WAPE 10% 미만 목표: "+("달성" if any(v["macro_plant_wape_pct"]<10. for v in result["final_models"].values()) else "미달")+".",
        "후보 선택은 2025년 사계절 OOF, 결합 설정 선택은 2025년 4~12월 OOF로 했다. 결합 선택 구간에도 12월 겨울을 포함한다.",
        "탐색 및 OOF 적합에는 각 과거 허용 기간의 발전소 균형 표본을 사용하며, 최종 배포 파일은 정상 전체 행에 적합했다. 두 학습 예산을 동일하다고 표시하지 않는다. 분기별 실제 fitted_rows와 전체 학습 행 수는 각 적합 영수증에 기록한다.",
        "전량 적합 후 양수 주간 출력이 사실상 0으로 붕괴한 모델은 학습 기간 분산 표본으로 검사해 최종 풀에서 제외했다. 이 검사는 검증 정확도가 아니며 2026년까지의 전체 학습 결과를 본 뒤 풀을 점검하므로 엄격한 중첩 교차검증이라고 표시하지 않는다. full_fit_rejections.json에 근거를 보존한다.",
        f"2026년 정상 공통 평가 {result['scored_rows']:,}행에서 기존·새 예측을 같은 정답으로 재계산했다. 시간 계약 문제로 제외한 발전소와 이전 평가 대비 변경 수는 quality_cohort_revision.json에 기록했다. 기존 발표 점수는 원래 보고서에 보존하며 다른 모집단의 점수를 직접 비교하지 않는다.",
        "비중은 과거 365일 OOF를 이용해 분기마다 학습한 비음수·합 1 조건별 LAD 표다. 최종 파일은 11월 기준 동결 표이며 이후에는 재학습이 필요하다.",
        "최근 과거 30일 발전량 99% 분위수의 1.2배·1.5배 출력 제한과 제한 없음을 2025년 OOF로 비교했다. 실제 선택값은 fitted_architecture.json의 output_ceiling_ratio이며 인증 설비용량이 아니다.",
        "위 점수는 이미 개발에 사용한 기간의 재평가이다. 재학습 후 과거 재현을 미리 발행한 운영 예측이라고 표시하지 않는다.",
        "10% 목표 달성 여부는 실제 WAPE로 판정한다. 다른 정규화 지표·학습 손실·논문 수치로 대신하지 않는다.",
        "모델 구조·실제 특성·정규화/가중치·조건별 오차·발전소별 MAE/RMSE·검증 SHA를 함께 보관한다."]
    (REPORT/"RESULTS.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    (REPORT/"PRESENTATION_NOTES.md").write_text("\n".join([
        "# 발표 구조와 근거", "",
        composition,
        "1. JMA/GFS 24/48시간 고정 리드 예보 + 최소 96시간 전 발전 이력 → 발전소별 원천 단위 예측.",
        "2. 딥러닝 후보는 패치 Transformer, GRU, TCN, MLP, ResNet이다. Transformer는 연속 24시간 예보와 119~96시간 전 실측을 4시간 패치로 토큰화한다. 실제 채택 계열·폭·층·입력은 fitted_architecture.json을 기준으로 설명한다.",
        "3. 머신러닝 후보는 LightGBM, XGBoost, CatBoost, ExtraTrees, RandomForest, HistGradientBoosting이다. 모델별로 기본/전체 입력과 복잡도 설정을 비교한다.",
        "4. 과거 OOF의 WAPE를 줄이는 greedy 조합으로 후보 선별 → 조건별 비음수 LAD 비중표. 단순 순위 비례 비중이 아니다.",
        "5. 2022~2026-10월 전량 최종 학습과 과거순 CV를 구분한다. 2026·11월은 개발 재평가이며 실운영 성적은 이후 발행 예측·수집 실측으로 별도 계산한다.",
        "6. RESULTS.md의 실제 수치와 발전소별 MAE/RMSE를 사용한다. 1%·6%·10% 성능을 달성했다고 추정하거나 약속하지 않는다.",
        "Transformer를 PatchTST 원논문 그대로 구현했다고 설명하지 않는다. 실수 행렬과 학습 가능한 위치 임베딩을 사용한다.",
        "daylight_mean_weights는 11월 3일 예보 07~17시의 평균 예시이다. 모든 입력의 영구 비중이라고 발표하지 않는다.",
        "출력 상한을 채택했다면 비중 합산 후 과거 30일 p99 기반 제한을 적용한다. 순수 가중합만으로 출력된다고 설명하지 않는다. 상한은 인증 설비용량이 아니다.",
        "JMA 일사량 전체 결측과 초기 GFS 일사량 결측을 숨기지 않는다. 결측 표시를 입력으로 쓰며 실제 0과 구분한다."])+"\n",encoding="utf8")
    rows=[]
    for version,metric in result["final_models"].items():
        for period,record in (("cv",metric),("november",result["forward_evaluation"]["models"][version])):
            rows += [dict(version=version,period=period,**plant) for plant in record["per_plant"]]
    pd.DataFrame(rows).to_csv(REPORT/"mae_rmse_per_plant.csv",index=False,encoding="utf-8-sig")
    (REPORT/"WEB_HANDOFF.md").write_text(
        "# 웹 연결용 최종 모델\n\n모델 파일과 메타데이터는 PostgreSQL에 실제 바이트·SHA로 등록한다. "
        "기존 웹 기본 모델과 활성화 상태는 변경하지 않는다.\n\n"
        "추론 클래스: scripts.solar_feedback_model.FeedbackFinalModel. 입력 프레임은 기존 JMA/GFS 예보 형식이며, "
        "지나간 발전 이력과 24시간 예보 문맥을 사용한다. 저장된 예보 문맥을 벗어나면 DB의 고정 리드 예보를 조회한다. "
        "공통 발행 시각의 실시간 예보 서비스로 인증한 모델은 아니다.\n",encoding="utf8")


def publish():
    marker=read(ROOT/"experiment_complete.json")
    verification=read(REPORT/"verification.json")
    if not marker["verified"] or not verification["final_artifact_inference_verified"]:
        raise ValueError("Final artifact verification missing")
    reports()
    result=read(REPORT/"evaluation.json")
    architectures={v["version"]:v for v in read(REPORT/"fitted_architecture.json")}
    profiles=read(REPORT/"final_artifact_weight_profiles.json")
    snapshot=read(ROOT/"snapshot/snapshot.json")
    paths=["scripts/solar_patch_transformer.py","scripts/solar_compact_expert.py","scripts/solar_feedback_model.py",
        "scripts/solar_final_data.py","scripts/train_solar_patch_final.py","scripts/train_solar_compact_final.py",
        "scripts/finalize_solar_feedback.py","scripts/publish_solar_feedback.py","scripts/solar_physical_experts.py",
        "scripts/train_solar_strong_control.py",
        "scripts/train_solar_variety.py","scripts/solar_architecture_models.py","scripts/solar_diverse_experts.py",
        "scripts/train_solar_hgb_refined.py","scripts/solar_worker_lock.py",
        "scripts/run_solar_bounded_matrix.py","scripts/run_amd_gpu.py",
        "scripts/solar_pool_diagnostics.py","scripts/solar_residual_meta.py",
        "scripts/verify_solar_variety_artifacts.py","scripts/solar_common_comparison.py",
        "scripts/solar_artifact_sanity.py","scripts/solar_stable_architectures.py",
        "scripts/train_solar_stable_architectures.py",
        "scripts/solar_specialist_selection.py",
        "scripts/solar_generation_qc.py","scripts/solar_loss_reliability.py","scripts/prepare_solar_strict.py",
        "scripts/solar_context_ensemble.py","scripts/solar_neural_models.py","scripts/solar_history_models.py"]
    paths += list(ADDITIONAL_SOURCE_PATHS)
    hashes={p:hashlib.file_digest(Path(p).open("rb"),"sha256").hexdigest() for p in paths}
    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    schema=dict(past_generation_required=True,minimum_generation_lag_hours=96,
        current_target_generation_labels_required=False,meta_weight_method="conditional_error_lad",
        model_class="scripts.solar_feedback_model.FeedbackFinalModel",weather_context_hours=24,
        historical_availability_verified=False,final_weight_origin="2026-11-01")
    bundles=[]
    for version in marker["versions"]:
        path=ROOT/f"{version}.joblib"
        content=path.read_bytes()
        digest=hashlib.sha256(content).hexdigest()
        if digest!=marker["artifact_sha256"][version] or digest!=architectures[version]["sha256"]:
            raise ValueError("Artifact changed after verification")
        metrics=dict(cv=result["final_models"][version],november=result["forward_evaluation"]["models"][version],
            inference_verified=True,fresh_blind_test=False,target_less_than_pct=10.)
        variant_schema=dict(schema,model_class=architectures[version].get('model_class',schema['model_class']),
            meta_weight_method=architectures[version].get('meta_weight_method',schema['meta_weight_method']),
            conditional_weights_describe_base_only=architectures[version].get('mixture_weights_describe_base_only',False))
        manifest=dict(family=MODEL_FAMILY,version=version,sha256=digest,code_git_commit=commit,source_file_sha256=hashes,
            feature_schema=variant_schema,metrics=metrics,architecture=architectures[version],final_weight_profile=profiles[version],
            verification=verification,input_snapshot_manifest=snapshot,evaluation_cohort=read(REPORT/"evaluation_cohort.json"),
            presentation_notes=(REPORT/"PRESENTATION_NOTES.md").read_text(encoding="utf8"),
            results=(REPORT/"RESULTS.md").read_text(encoding="utf8"),
            training_compute=dict(neural=read(REPORT/"patch_gpu_verification.json"),trees=read(REPORT/"gpu_execution.json")),
            additional_neural_device_verification=read(REPORT/"variety_gpu_verification.json"),
            inference_environment=read(REPORT/"cpu_environment.json"),
            neural_training_environment=read(REPORT/"directml_environment.json"),
            requirements_inference=Path("requirements-models.txt").read_text(encoding="utf8"),
            input_normalizers_stored_in_model=True)
        json.dumps(manifest,allow_nan=False)
        bundles.append(dict(version=version,sha256=digest,content=content,manifest=manifest,
            artifact_path=path.relative_to(Path("artifacts")).as_posix(),feature_schema=variant_schema,metrics=metrics))
    with session_factory()() as session,session.begin():
        before=legacy_definitions(session)
        receipt=publish_models(session,bundles,dict(status="completed",cutoff_at=datetime.fromisoformat("2026-11-01T00:00:00+09:00"),
            data_snapshot=MODEL_FAMILY+":"+snapshot["sha256"],metrics=dict(final_training_rows=snapshot["rows"],inference_verified=True),
            note="Fresh feedback-driven patch Transformer/tree final models; frozen paired retrospective benchmark; no automatic activation"))
        ids=sync_verified_models(session,versions=[v["version"] for v in bundles])
    with session_factory()() as session:
        for item in bundles:
            row,content=verified_database_bytes(session,item["version"])
            if row.sha256!=item["sha256"] or content!=item["content"]:
                raise ValueError("DB model bytes differ after commit")
        after=legacy_definitions(session,identifiers=before)
    if before!=after:
        raise ValueError("Existing web definition changed")
    save_json(REPORT/"db_registration.json",dict(models=receipt,new_analysis_variant_ids=ids,
        actual_model_bytes_stored=True,committed_round_trip_sha256_verified=True,
        existing_analysis_variants_unchanged=True,website_activation_changed=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait",action="store_true")
    args=parser.parse_args()
    if args.wait:
        while not (ROOT/"experiment_complete.json").exists():
            time.sleep(15)
    publish()


if __name__=="__main__":
    main()
