"""Add MAE/RMSE from frozen predictions; never refit models or refresh labels."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_validation import macro_wape


FAMILIES = {"Ver2":"jma_macro_v2","Ver3":"jma_gfs_macro_v3","Ver4":"jma_gfs_research_v4"}
NOTE = ("MAE·RMSE는 발전소별 원천 단위로 계산한다. 단위·규모가 다른 발전소의 원시값은 합산 평균하지 않는다. "
        "비교용 NMAE·NRMSE는 같은 평가 기간의 발전소별 실제값 절댓값 평균으로 나눈 뒤 발전소에 동일 비중을 준다. "
        "이 NMAE는 기존 WAPE와 같으며, 두 정규화 지표 모두 설비용량 NMAE가 아니다. 실제값 합이 0인 발전소는 "
        "원시 MAE·RMSE를 기록하고 정규화 값은 미정의로 둔다. 야간을 포함한 기존 전체 평가 시간·90일 자격을 유지한다.")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def enrich(old,new):
    # Saved float32 residual outputs differ from the in-memory CV computation
    # by < 1e-7 percentage points. Preserve all originally published metrics.
    if not np.isclose(old["macro_plant_wape_pct"],new["macro_plant_wape_pct"],rtol=0,atol=1e-6):
        raise ValueError("Frozen predictions do not reproduce the recorded WAPE")
    if old["plant_count"]!=new["plant_count"]:
        raise ValueError("Evaluation population changed")
    result = {**new,**old}
    if "per_plant" in old:
        index = {p["scope_id"]:p for p in new["per_plant"]}
        if set(index)!={p["scope_id"] for p in old["per_plant"]}:
            raise ValueError("Evaluation plants changed")
        result["per_plant"] = [{**index[p["scope_id"]],**p} for p in old["per_plant"]]
    if "seasons" in old:
        result["seasons"] = {s:enrich(v,new["seasons"][s]) for s,v in old["seasons"].items()}
    return result


def recompute(frame,column,old):
    scored = frame.loc[frame.evaluation_eligible]
    return enrich(old,macro_wape(scored.scope_id,scored.generation_raw,scored[column],scored.target_start))


def add_report_link(path):
    if path.exists():
        text = path.read_text(encoding="utf-8")
        if "[MAE·RMSE 추가 평가](MAE_RMSE.md)" not in text:
            path.write_text(text+"\n[MAE·RMSE 추가 평가](MAE_RMSE.md): 같은 동결 예측으로 계산한 발전소별 원시 오차와 정규화 비교.\n",encoding="utf-8")


def process(family,folder):
    root,dest = Path("artifacts")/folder,Path("docs/reports")/folder
    report = read_json(root/"evaluation.json")
    marker = read_json(root/"experiment_complete.json")
    files = [root/"cv_final_predictions.parquet",root/"forward_validation/matched_predictions.parquet"]
    frames = dict(zip(["cv_2026","november"],[pd.read_parquet(p) for p in files]))
    versions = list(report["final_models"])
    models,plant_rows = {},[]
    inventory = {p["scope_id"]:p for p in read_json(root/"quality_inventory.json")}
    for version in versions:
        if sha(root/f"{version}.joblib")!=marker["artifact_sha256"][version]:
            raise ValueError("Model binary changed since verification")
        metrics = {}
        for period,frame in frames.items():
            old = report["final_models"][version] if period=="cv_2026" else report["forward_evaluation"]["models"][version]
            metric = recompute(frame,version,old)
            metrics[period] = metric
            if period=="cv_2026":
                report["final_models"][version] = metric
            else:
                report["forward_evaluation"]["models"][version] = metric
            for p in metric["per_plant"]:
                plant_rows.append(dict(version=version,period=period,**p,
                    name=inventory[p["scope_id"]]["name"],source=inventory[p["scope_id"]]["source"],
                    unit="provider raw; not certified kWh"))
        models[version] = metrics
    # Main individual-model comparison uses the same four 2026 fold outputs.
    for i,spec in enumerate(read_json(root/"plan.json")["specs"]):
        name = spec["name"]
        P = np.concatenate([np.load(root/"cv"/f"expert{i}_fold{k}.npz")["predictions"] for k in range(8,12)])
        frame = frames["cv_2026"]
        if len(P)!=len(frame):
            raise ValueError("CV row order/count differs")
        candidate = frame[["scope_id","target_start","generation_raw","evaluation_eligible"]].copy()
        candidate[name] = P
        report["individual_models"][name] = recompute(candidate,name,report["individual_models"][name])
    for name in ("seasonal_median","equal_mean"):
        report["baselines"][name] = recompute(frames["cv_2026"],name,report["baselines"][name])
    report["additional_error_metric_policy"] = NOTE
    save_json(root/"evaluation.json",report)
    save_json(dest/"evaluation.json",report)
    save_json(dest/"forward_evaluation_202611.json",report["forward_evaluation"])
    years = read_json(dest/"individual_models_by_year.json")
    years["2026"] = report["individual_models"]
    save_json(dest/"individual_models_by_year.json",years)
    evidence = dict(models=models,metric_policy=NOTE,model_refitted=False,model_selection_changed=False,
        labels_refreshed=False,prediction_sha256={str(p.relative_to(root)):sha(p) for p in files},
        artifact_sha256=marker["artifact_sha256"],code_git_commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip())
    save_json(dest/"mae_rmse_evaluation.json",evidence)
    pd.DataFrame(plant_rows).to_csv(dest/"mae_rmse_per_plant.csv",index=False,encoding="utf-8-sig")
    lines = ["# MAE·RMSE 추가 평가","",NOTE,"",
        "기존 동결 예측과 실제값으로 지표만 추가했다. 재학습·조합 재선택·실측 갱신은 하지 않았다.","",
        "11월 전방평가: 2026-10-31까지 학습한 최종 파일을 고정하고 11월 3~28일의 예보로 예측해 실측과 비교한다. "
        "사계절 검증이 아니라 가을 기간 평가이며, 이전 개발에서 이미 본 결과이므로 새로운 블라인드 시험이 아니다.","",
        "MAE = 평균(|예측−실제|), RMSE = √평균((예측−실제)²). RMSE는 큰 오차에 더 민감하다.","",
        "| 모델 | 기간 | 평균 기준 NMAE = WAPE | 평균 기준 NRMSE |","|---|---|---:|---:|"]
    for version,periods in models.items():
        for period,m in periods.items():
            lines.append(f"| {version} | {period} | {m['macro_nmae_mean_actual_pct']:.3f}% | {m['macro_nrmse_mean_actual_pct']:.3f}% |")
    lines += ["","발전소별 원시 MAE·RMSE와 이름은 `mae_rmse_per_plant.csv`, 계절별 정규화 지표는 `mae_rmse_evaluation.json`에 있다."]
    (dest/"MAE_RMSE.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    for filename in ("RESULTS.md","PRESENTATION_NOTES.md"):
        add_report_link(dest/filename)
    return models,evidence,dest


def update_db(updates):
    from sqlalchemy import select
    from backend.app.db import session_factory
    from backend.app.models import ModelVersion
    from backend.app.model_artifacts import ModelArtifactBlob
    receipts = []
    with session_factory()() as session,session.begin():
        for models,evidence,dest in updates:
            receipt = []
            for version,periods in models.items():
                row = session.scalar(select(ModelVersion).where(ModelVersion.version==version))
                if row is None or row.sha256!=evidence["artifact_sha256"][version]:
                    raise ValueError("DB registry does not match verified model")
                identity = (row.sha256,row.status,row.active,row.artifact_path,row.training_run_id)
                blob = session.get(ModelArtifactBlob,row.sha256)
                metrics,manifest = deepcopy(row.metrics),deepcopy(blob.manifest)
                for key,period in (("cv","cv_2026"),("november","november")):
                    metrics[key] = enrich(metrics[key],periods[period])
                    manifest["metrics"][key] = enrich(manifest["metrics"][key],periods[period])
                manifest["additional_error_metrics"] = {k:v for k,v in evidence.items() if k!="models"}
                row.metrics,blob.manifest = metrics,manifest
                session.flush()
                assert identity==(row.sha256,row.status,row.active,row.artifact_path,row.training_run_id)
                receipt.append(dict(version=version,sha256=row.sha256,status=row.status,active=row.active))
            receipts.append((dest,receipt))
    with session_factory()() as session:
        for models,_,_ in updates:
            for version,periods in models.items():
                row = session.scalar(select(ModelVersion).where(ModelVersion.version==version))
                blob = session.get(ModelArtifactBlob,row.sha256)
                for key,period in (("cv","cv_2026"),("november","november")):
                    assert row.metrics[key]==periods[period] or all(row.metrics[key].get(k)==v for k,v in periods[period].items())
                    assert blob.manifest["metrics"][key]["macro_nrmse_mean_actual_pct"]==periods[period]["macro_nrmse_mean_actual_pct"]
    for dest,receipt in receipts:
        save_json(dest/"mae_rmse_db_update.json",dict(models=receipt,committed_metrics_verified=True,
            binary_bytes_unchanged=True,activation_unchanged=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update-db",action="store_true")
    args = parser.parse_args()
    updates = [process(family,folder) for family,folder in FAMILIES.items()]
    if args.update_db:
        update_db(updates)
    print(json.dumps({v:{p:m["macro_nrmse_mean_actual_pct"] for p,m in periods.items()}
        for models,_,_ in updates for v,periods in models.items()},ensure_ascii=False))


if __name__=="__main__":
    main()
