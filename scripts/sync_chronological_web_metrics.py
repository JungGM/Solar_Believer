"""Publish common CV display metrics without replacing model bytes or user weights."""
from copy import deepcopy
import json
from pathlib import Path

from sqlalchemy import select

from backend.app.db import session_factory
from backend.app.model_analysis import ModelAnalysisVariant
from backend.app.model_cv_evaluation import metric_summary,fixed_preview
from scripts.solar_dataset import save_json


FOLD_NOTE = ("2026년 1~10월 네 분기의 과거순 교차검증입니다. 각 분기 48시간 전까지의 자료만 개별 모델 학습에 사용하고, "
    "2024년 OOF로 게이트를 학습해 2025년에 온도를 선택했습니다. Ver1은 원래 구조·개별 하이퍼파라미터를 공통 정상 자료로 "
    "임시 재학습한 구조 재평가이며 원본 최종 파일의 재생 시험과 다릅니다. 이전 개발에서 본 기간이므로 새로운 블라인드 시험이 아닙니다. ")
UNIT_NOTE = ("MAE·RMSE는 발전소 선택 시 원천 단위입니다. 전체 값은 같은 평가 기간의 발전소별 실제값 절댓값 평균으로 나눈 뒤 "
    "발전소에 동일 비중을 준 배수입니다(×100하면 %). 설비용량 정규화가 아니며 실제값 합이 0인 발전소의 정규화 값은 미정의입니다.")


def main():
    root = Path("artifacts/jma_ver1_chronological")
    report = json.loads((root/"evaluation.json").read_text(encoding="utf-8"))
    marker = json.loads((root/"experiment_complete.json").read_text(encoding="utf-8"))
    if not marker.get("verified") or not report.get("paired_cv_targets_identical"):
        raise ValueError("Finish paired chronological verification first")
    source_reports = {}
    for folder in ("jma_macro_v2","jma_gfs_macro_v3","jma_gfs_research_v4"):
        e = json.loads((Path("artifacts")/folder/"evaluation.json").read_text(encoding="utf-8"))
        for version,m in e["final_models"].items():
            source_reports[version] = (m,e["forward_evaluation"]["models"][version])
    receipt = []
    with session_factory()() as session,session.begin():
        rows = session.scalars(select(ModelAnalysisVariant).with_for_update()).all()
        for row in rows:
            definition = deepcopy(row.definition)
            reference = definition.get("source_artifact",{}).get("version",definition.get("evaluation_key"))
            if row.family=="Ver1":
                if reference not in ("Ver1","Ver2"):
                    continue
                identifier = "Ver1_1" if reference=="Ver1" else "Ver1_2"
                if definition.get("evaluation_protocol")!="chronological_cv_v1":
                    definition["legacy_evaluation_archive"] = dict(metrics=deepcopy(definition["metrics"]),
                        scopes=deepcopy(definition.get("scopes")),metadata=deepcopy(definition.get("evaluation_metadata")),
                        expert_weights={e["id"]:deepcopy(e["weight"]) for e in definition["experts"]})
                fixed = definition.get("weighting_mode")=="fixed"
                for expert in definition["experts"]:
                    if fixed:
                        weight = expert["weight"].get("cv",expert["weight"].get("day",expert["weight"].get("all")))
                    else:
                        weight = report["daylight_mean_weights"][identifier][expert["id"]]
                    expert["weight"]["cv"] = weight
                definition["metrics"] = {"cv":metric_summary(report["final_models"][identifier])}
                if fixed:
                    weights = {e["id"]:e["weight"]["cv"] for e in definition["experts"]}
                    total = sum(weights.values())
                    definition["metrics"] = fixed_preview(definition,{k:v/total for k,v in weights.items()},Path("data/model_analysis"))
                definition.update(scopes=[dict(id="cv",label="과거순 교차검증")],default_scope="cv",
                    evaluation_protocol="chronological_cv_v1",supports_weight_preview=True,
                    weight_note="공통 평가 대상의 과거순 교차검증 주간 평균 비중 · 실제 입력마다 변화")
                metadata = definition.setdefault("evaluation_metadata",{})
                metadata.update(imported=True,test_start="2026-01-01",test_end="2026-10-31",
                    validation_note=FOLD_NOTE+UNIT_NOTE,normalization_scheme="equal_plant_mean_actual")
            elif reference in source_reports and definition.get("weighting_mode")!="fixed":
                cv,nov = source_reports[reference]
                definition["metrics"].update(cv=metric_summary(cv),november=metric_summary(nov))
                metadata = definition.setdefault("evaluation_metadata",{})
                metadata.update(normalization_scheme="equal_plant_mean_actual",validation_note=
                    "과거순 교차검증과 11월 전방 평가를 구분합니다. "+UNIT_NOTE)
            else:
                continue
            if definition!=row.definition:
                row.definition = definition
                row.revision += 1
            receipt.append(dict(id=row.id,revision=row.revision,scopes=definition["scopes"],
                cv_wape=definition["metrics"]["cv"]["wape"]))
    save_json(Path("docs/reports/jma_ver1_chronological/web_registration.json"),dict(models=receipt,
        original_binary_unchanged=True,model_version_activation_unchanged=True))
    print(json.dumps(receipt,ensure_ascii=False))


if __name__=="__main__":
    main()
