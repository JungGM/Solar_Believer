"""Publish verified Ver8 artifacts and actual structure without web activation."""
import argparse
from datetime import datetime
import hashlib
import json
import subprocess
import time
from pathlib import Path

from backend.app.db import session_factory
from backend.app.model_artifacts import publish_models, verified_database_bytes
from backend.app.model_auto_import import sync_verified_models
from scripts.solar_dataset import save_json
from scripts.store_solar_final_models import legacy_definitions
from scripts.train_solar_direct import OUT, REPORT, SOURCE

FAMILY = "Ver8"


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def reports():
    evaluation = read(REPORT/"evaluation.json")
    selection = read(REPORT/"selection.json")
    choices = read(REPORT/"ensemble_selection.json")
    lines = [f"# {FAMILY} 새 예측 모델 결과", "",
        "최종 학습: 2022-01-01~2026-10-31 정상 자료 2,110,450행·88개 발전소. 이상 시간 분포 26개 제외.", "",
        f"새 직접 예측 전문가 {len(selection['candidates'])}개 설정을 2025년 사계절로 비교했다. 선택된 전문가는 최종 전량 학습했다. 기존 전문가의 예측값은 새 직접 전문가의 입력에 없다.", "",
        "주 평가는 기존과 같은 2026년 시간순 CV의 발전소별 WAPE 산술평균이다. 11월은 기존 동결 예보/실측으로 별도 비교했다. 두 구간 모두 기존 개발에서 확인한 재평가이며 새로운 블라인드 시험이 아니다.", "",
        "| 모델 | 2026 CV WAPE | 11월 WAPE | 10% 미만 |", "|---|---:|---:|---|"]
    old = read("artifacts/jma_gfs_wape_v6/evaluation.json")
    for name in ("Ver6_2",):
        lines.append(f"| {name} | {old['final_models'][name]['macro_plant_wape_pct']:.3f}% | {old['forward_evaluation']['models'][name]['macro_plant_wape_pct']:.3f}% | 미달 |")
    for name, metric in evaluation["final_models"].items():
        november = evaluation["forward_evaluation"]["models"][name]["macro_plant_wape_pct"]
        cv = metric["macro_plant_wape_pct"]
        lines.append(f"| {name} | {cv:.3f}% | {november:.3f}% | {'달성' if cv < 10 else '미달'} |")
    lines += ["", "2025년 선택 결과: **"+evaluation["selected_from_2025_cv"]+"**. 2026년 최저 관측 점수와 구분한다.", "",
        ("Ver8_1은 새 직접 전문가만, Ver8_2는 새 직접 전문가와 기존 전문가 10개를 함께 사용한다." if FAMILY == "Ver8" else
         "Ver9_1은 새 딥러닝 전문가만, Ver9_2는 딥러닝과 Ver8의 새 직접 전문가·기존 전문가를 함께 사용한다.")+
        " 조건별 LAD 비중은 비음수이며 합계가 1이다. 표본이 적으면 발전소 공통·전체 공통 비중으로 축소한다.", "",
        "CV의 결합 비중은 분기마다 과거 365일 OOF·실측으로 적합하며 96시간 시차를 지킨다. 최종 파일은 11월용 고정 표다. 이후 분기에도 같은 검증 조건을 유지하려면 다시 적합해야 한다. 자동 갱신은 설정하지 않았다.", "",
        "JMA 지표 일사량은 전 기간 결측이며 GFS 지표 일사량도 2022~2023년 결측이다. 결측을 실제 0이나 관측 일사량으로 위장하지 않는다. 과거 발전 실적의 당시 입수 가능성은 미인증이다.", "",
        "모든 후보/탈락 기록: selection.json. 조건별 오차 방향/크기/상관: error_condition_profiles.json. 실제 모델 구조와 비중: fitted_architecture.json. 재로딩·추론 검증: verification.json.", "",
        "발표용 실운영 평가는 모델 SHA·예측 생성 시각·대상 시각·예보 기준 시각을 보존한 사전 예측과 이후 실측을 비교해야 한다. 재학습 후 과거 재현을 사전 예측처럼 표시하지 않는다."]
    (REPORT/"RESULTS.md").write_text("\n".join(lines)+"\n", encoding="utf8")
    (REPORT/"PRESENTATION_NOTES.md").write_text("\n".join([
        "# 발표용 구조", "", "```mermaid", "flowchart LR",
        'A["JMA/GFS·태양 위치·96시간 이전 발전 이력"] --> B["물리·교호항·전체 입력 특성공학"]',
        'B --> C["새 직접 전문가: 전체·일사·온도풍속·이력·분위수·개별"]',
        'C --> D["Ver8_1: 새 전문가 조건별 결합"]',
        'C --> E["Ver8_2: 새 전문가 + 기존 전문가 결합"]',
        'F["과거 OOF 오차: 정확도·과대/과소·조건별 관계"] --> D', 'F --> E', "```", "",
        "가중치는 과거 오차로 학습한 조건별 표에서 조회한다. 현재 실측이나 미래 오차는 입력하지 않는다.", "",
        "성과는 RESULTS.md 수치를 그대로 사용한다. MAE/RMSE는 evaluation.json의 per_plant에 원천 단위로 기록하며 용량 NMAE와 혼동하지 않는다.", "",
        "전문가 설정과 전체 입력 목록은 fitted_architecture.json에 있다. 배포 기본 모델은 자동 변경하지 않는다."])+"\n", encoding="utf8")
    (REPORT/"WEB_HANDOFF.md").write_text("\n".join([
        "# 웹 연결 시 주의할 실제 계약", "",
        "모델 클래스: scripts.solar_context_ensemble.PhysicalEnsembleModel. predict(frame, history=None).",
        "모델은 실제 학습 바이너리로 DB에 저장한다. 자동 활성화하지 않는다.",
        "기상 입력에는 JMA·GFS 두 선행시간 예보와 위치/시간이 필요하다. 발전 이력은 최소 96시간 이전이며 운영 조회는 recorded collected_at 정책을 따른다.",
        "현재 파일은 11월용 비중으로 고정되어 있다. 이후 분기에도 CV 조건을 유지하려면 표를 갱신해야 한다.",
        "새 모델 코드를 포함한 실행 환경에서 검증 후 연결해야 한다. 기존 API 이미지가 새 Python 클래스를 이미 포함한다고 가정하지 않는다.",
        "사전 예측은 생성 시각·모델 SHA·예보 기준/수신 시각과 함께 보존한다. 과거 재현 예측은 별도로 표시한다.",
        "본 실험의 과거·11월 재현은 운영 사전 예측 기록에 쓰지 않았다."])+"\n", encoding="utf8")
    if FAMILY == "Ver9":
        (REPORT/"PRESENTATION_NOTES.md").write_text("\n".join([
            "# 발표용 딥러닝 결합 구조", "", "```mermaid", "flowchart LR",
            'A["전체 기상·태양·과거 발전 상태"] --> B["정적 특성 + 발전소 embedding"]',
            'C["96~240시간 전 발전 이력 + 과거 3/1/0h 예보 문맥"] --> D["GRU / TCN / attention 후보 비교"]',
            'B --> E["선택된 새 딥러닝 직접 전문가"]', 'D --> E',
            'E --> F["Ver9_1: 딥러닝 전문가 조건별 결합"]',
            'E --> G["Ver9_2: 딥러닝 + Ver8 직접 전문가 풀 결합"]', "```", "",
            "실제 선택된 구조·폭·파라미터 수·입력과 비중은 fitted_architecture.json에 기록한다.",
            "GPU 학습 후 NumPy 가중치로 저장하고 CPU 추론을 검증한다. 불균일 7시점 구조이며 24시간 연속 궤적이라고 발표하지 않는다.",
            "정확도는 RESULTS.md와 evaluation.json의 실제 WAPE/MAE/RMSE로 표시한다. 학습 손실을 오차율이라고 표시하지 않는다."])+"\n", encoding="utf8")
    summaries = []
    for name, metric in evaluation["final_models"].items():
        for period, record in (("cv", metric), ("november", evaluation["forward_evaluation"]["models"][name])):
            for row in record["per_plant"]:
                summaries.append(dict(model=name, period=period, **row))
    import pandas as pd
    pd.DataFrame(summaries).to_csv(REPORT/"mae_rmse_per_plant.csv", index=False, encoding="utf-8-sig")
    save_json(REPORT/"selection_summary.json", dict(candidate_settings=len(selection["candidates"]),
        selected_direct_experts=len(selection["selected"]), ensemble_choices=choices))


def publish():
    marker = read(OUT/"experiment_complete.json")
    verification = read(REPORT/"verification.json")
    if not marker["verified"] or not verification["final_artifact_inference_verified"]:
        raise ValueError("Final inference is not verified")
    reports()
    evaluation = read(REPORT/"evaluation.json")
    architectures = {r["version"]:r for r in read(REPORT/"fitted_architecture.json")}
    profiles = read(REPORT/"final_artifact_weight_profiles.json")
    snapshot = read(SOURCE/"snapshot/snapshot.json")
    source_paths = ["scripts/solar_context_ensemble.py", "scripts/solar_physical_experts.py",
        "scripts/run_amd_gpu.py", "scripts/train_solar_direct_gpu.py",
        "scripts/solar_balanced_physical.py",
        "scripts/solar_spatial_residual.py", "scripts/solar_history_models.py",
        "scripts/solar_macro_models.py", "scripts/solar_research_models.py",
        "scripts/solar_multinwp_models.py", "scripts/solar_multinwp_data.py", "scripts/solar_dataset.py"]
    if FAMILY == "Ver9":
        source_paths += ["scripts/solar_neural_models.py", "scripts/train_solar_neural.py"]
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    hashes = {p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in source_paths}
    schema = dict(past_generation_required=True, minimum_generation_lag_hours=96,
        current_target_generation_labels_required=False, meta_weight_method="conditional_error_lad",
        model_class="scripts.solar_context_ensemble.PhysicalEnsembleModel",
        historical_availability_verified=False, final_weight_origin="2026-11-01",
        cv_meta_update="quarterly, past-only 365 days with 96h label embargo")
    bundles = []
    for version in marker["versions"]:
        path = OUT/f"{version}.joblib"
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != marker["artifact_sha256"][version] or digest != architectures[version]["sha256"]:
            raise ValueError("Final artifact differs from verified content")
        metrics = dict(cv=evaluation["final_models"][version], november=evaluation["forward_evaluation"]["models"][version],
            inference_verified=True, target_less_than_pct=10., fresh_blind_test=False)
        manifest = dict(family=FAMILY, version=version, sha256=digest, code_git_commit=commit,
            source_file_sha256=hashes, feature_schema=schema, metrics=metrics,
            architecture=architectures[version], final_weight_profile=profiles[version], verification=verification,
            input_snapshot_manifest=snapshot, evaluation_cohort=read(REPORT/"evaluation_cohort.json"),
            presentation_notes=(REPORT/"PRESENTATION_NOTES.md").read_text(encoding="utf8"),
            results=(REPORT/"RESULTS.md").read_text(encoding="utf8"),
            requirements=Path("requirements-models.txt").read_text(encoding="utf8"),
            training_compute=read(REPORT/"gpu_execution.json") if (REPORT/"gpu_execution.json").exists() else read(REPORT/"protocol.json"))
        json.dumps(manifest, allow_nan=False)
        bundles.append(dict(version=version, sha256=digest, content=content, manifest=manifest,
            artifact_path=path.relative_to(Path("artifacts")).as_posix(), feature_schema=schema, metrics=metrics))
    with session_factory()() as session, session.begin():
        before = legacy_definitions(session)
        receipt = publish_models(session, bundles, dict(status="completed",
            cutoff_at=datetime.fromisoformat("2026-11-01T00:00:00+09:00"), data_snapshot=FAMILY+":"+snapshot["sha256"],
            metrics=dict(family=FAMILY, final_training_rows=2110450, inference_verified=True),
            note="New direct solar experts, all retained rows; frozen retrospective CV and November; no automatic activation"))
        analysis_ids = sync_verified_models(session, versions=[b["version"] for b in bundles])
    with session_factory()() as session:
        for bundle in bundles:
            row, content = verified_database_bytes(session, bundle["version"])
            if row.sha256 != bundle["sha256"] or content != bundle["content"]:
                raise ValueError("Committed database content differs from verified artifact")
        after = legacy_definitions(session, identifiers=before)
    if before != after:
        raise ValueError("An existing web model definition changed")
    save_json(REPORT/"db_registration.json", dict(models=receipt, actual_model_bytes_stored=True,
        committed_round_trip_sha256_verified=True, existing_analysis_variants_unchanged=True,
        new_analysis_variant_ids=analysis_ids, website_activation_changed=False))


def main():
    global OUT, REPORT, FAMILY
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--reports-only", action="store_true")
    parser.add_argument("--family", choices=["Ver8", "Ver9"], default="Ver8")
    args = parser.parse_args()
    FAMILY = args.family
    if FAMILY == "Ver9":
        OUT, REPORT = Path("artifacts/jma_gfs_neural_v9"), Path("docs/reports/jma_gfs_neural_v9")
    if args.wait:
        while not (OUT/"experiment_complete.json").exists():
            time.sleep(15)
    if read(OUT/"experiment_complete.json").get("status") == "rejected_no_qualified_neural":
        print("No neural model qualified; retained existing final models")
        return
    reports() if args.reports_only else publish()


if __name__ == "__main__":
    main()
