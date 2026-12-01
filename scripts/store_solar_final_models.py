"""Publish verified final model bytes/structure/weights to DB, or restore elsewhere."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess

import pyarrow.parquet as pq
from sqlalchemy import select

from backend.app.db import session_factory
from backend.app.model_artifacts import publish_models, restore_model, verified_database_bytes
from backend.app.model_analysis import ModelAnalysisVariant
from scripts.solar_dataset import WEATHER, save_json


FAMILIES = {"Ver2":("jma_macro_v2",["Ver2_1","Ver2_2"]),
            "Ver3":("jma_gfs_macro_v3",["Ver3_1","Ver3_2"]),
            "Ver4":("jma_gfs_research_v4",["Ver4_1","Ver4_2"]),
            "Ver5":("jma_gfs_history_v5",["Ver5_1","Ver5_2"]),
            "Ver6":("jma_gfs_wape_v6",["Ver6_1","Ver6_2","Ver6_3"])}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def bundles_for(family):
    folder, versions = FAMILIES[family]
    root = Path("artifacts").resolve()
    out, reports = root/folder, Path("docs/reports")/folder
    marker, verification = read_json(out/"experiment_complete.json"), read_json(reports/"verification.json")
    if not marker.get("verified") or marker.get("minimum_observed_training_days") != 90:
        raise ValueError("Finish the final artifact verification first")
    if not verification.get("all_final_experts_fitted_every_retained_row") or not verification.get("final_artifact_inference_verified"):
        raise ValueError("Full training and final inference evidence are required")
    architectures = {r["version"]:r for r in read_json(reports/"fitted_architecture.json")}
    evaluation = read_json(reports/"evaluation.json")
    profiles = read_json(reports/"final_artifact_weight_profiles.json")
    conditional = read_json(reports/"conditional_cv_weights.json")
    snapshot = read_json(out/"snapshot/snapshot.json")
    commit = subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    source_paths = ["scripts/solar_macro_models.py","scripts/solar_multinwp_models.py",
        "scripts/solar_dataset.py","scripts/solar_experts.py","scripts/solar_multinwp_data.py",
        "scripts/solar_transfer_models.py","scripts/solar_weather_gru.py"]
    source_hashes = {p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in source_paths}
    if family in {"Ver4","Ver5","Ver6"}:
        source_hashes["scripts/solar_research_models.py"] = hashlib.sha256(Path("scripts/solar_research_models.py").read_bytes()).hexdigest()
    if family in {"Ver5","Ver6"}:
        source_hashes["scripts/solar_history_models.py"] = hashlib.sha256(Path("scripts/solar_history_models.py").read_bytes()).hexdigest()
    if family == "Ver6":
        for name in ("solar_wape_models.py","evaluate_solar_wape_blend.py"):
            source_hashes["scripts/"+name] = hashlib.sha256(Path("scripts",name).read_bytes()).hexdigest()
    required = ["scope_id","target_start","location_id","latitude","longitude"]
    required += [f"jma{lead}_{v}" for lead in (1,2) for v in WEATHER]
    if family in {"Ver3","Ver4","Ver5","Ver6"}:
        required += [f"gfs{lead}_{v}" for lead in (1,2) for v in WEATHER]
        required += [f"gfs{lead}_past{lag}h_{v}" for lead in (1,2) for lag in (1,3)
                     for v in ("temperature_2m","cloud_cover","shortwave_radiation")]
    schema = dict(raw_input_columns=required,generation_labels_required=False,interval_hours=1,
        timestamp_contract="timezone-aware hour start; weather radiation valid at hour end",
        output="prediction_raw in the source plant's raw units; not certified kWh",
        engineered_columns=pq.read_schema(out/"features.parquet").names,
        model_class={"Ver2":"scripts.solar_macro_models.FullHistoryModel",
                     "Ver3":"scripts.solar_multinwp_models.MultiHistoryModel",
                     "Ver4":"scripts.solar_research_models.ResearchHistoryModel",
                     "Ver5":"scripts.solar_history_models.HistoryModel",
                     "Ver6":"scripts.solar_history_models.HistoryModel"}[family])
    if family in {"Ver5","Ver6"}:
        schema.update(past_generation_required=True,current_target_generation_labels_required=False,
            past_generation_columns=["scope_id","target_start","generation_raw","available_at"],
            minimum_generation_lag_hours=96,
            historical_release_assumption_hours_after_interval_end=24,
            historical_availability_verified=False,sequential_fixed_lead_evaluation=True,
            live_history_policy="recorded before forecast origin; arrival within 48h of observation start")
    if family == "Ver6":
        plan = read_json(out/"plan.json")
        schema.update(engineered_columns=plan["engineered_base_feature_columns"],
            meta_context_columns=pq.read_schema(out/"features.parquet").names,
            meta_weight_method="constrained_lad",current_artifact_weight_month="2026-11",
            meta_refresh_policy="Ver6_2 and Ver6_3 CV refit weight tables monthly; frozen artifacts must be refreshed for later months to preserve that protocol")
    bundles = []
    for version in versions:
        path = out/f"{version}.joblib"
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != marker["artifact_sha256"][version] or digest != architectures[version]["sha256"]:
            raise ValueError("Local artifact differs from verified final model")
        metrics = dict(cv=evaluation["final_models"][version],
            november=evaluation["forward_evaluation"]["models"][version],
            target_compliance=evaluation.get("target_compliance",{}).get(version),
            evaluation_cohort_policy=evaluation["evaluation_cohort_policy"],
            inference_verified=True,operational_accuracy_target_certified=False)
        if family == "Ver6":
            metrics["cv_protocol"] = evaluation["variant_protocols"][version]
        manifest = dict(family=family,version=version,sha256=digest,size_bytes=len(content),
            code_git_commit=commit,source_file_sha256=source_hashes,feature_schema=schema,
            architecture=architectures[version],conditional_cv_weights=conditional[version],
            final_weight_profile=profiles[version],metrics=metrics,input_snapshot_manifest=snapshot,
            evaluation_cohort=read_json(reports/"evaluation_cohort.json"),
            capacity_unit_audit=read_json(reports/"capacity_unit_audit.json"),
            verification=verification,requirements=Path("requirements-models.txt").read_text(encoding="utf-8"),
            presentation_notes=(reports/"PRESENTATION_NOTES.md").read_text(encoding="utf-8"),
            results=(reports/"RESULTS.md").read_text(encoding="utf-8"))
        if family in {"Ver5","Ver6"}:
            forward = evaluation["forward_evaluation"]
            manifest["history_evaluation_provenance"] = dict(
                input_regime=evaluation["input_regime"],
                retrospective_not_fresh_blind_test=True,
                minimum_generation_lag_hours=forward["minimum_generation_lag_hours"],
                historical_availability_verified=False,
                release_assumption_hours_after_interval_end=24,
                pre_evaluation_warmup=forward["generation_history_warmup"],
                frozen_forward_input_sha256=forward["source_sha256"])
        json.dumps(manifest,allow_nan=False)
        bundles.append(dict(version=version,sha256=digest,content=content,manifest=manifest,
            artifact_path=path.relative_to(root).as_posix(),feature_schema=schema,metrics=metrics))
    run = dict(status="completed",cutoff_at=datetime.fromisoformat("2026-11-01T00:00:00+09:00"),
        data_snapshot=f"{family}:{snapshot['sha256']}",
        metrics=dict(final_training_rows=evaluation["final_training_rows"],family=family,
                     versions=versions,inference_verified=True),
        note="2022-01-01~2026-10-31 all retained rows; 90 observed-day evaluation eligibility; no automatic activation")
    return bundles,run,reports


def legacy_definitions(session, identifiers=None):
    rows = session.scalars(select(ModelAnalysisVariant).order_by(ModelAnalysisVariant.id)).all()
    return {r.id: (r.family, r.definition, r.revision) for r in rows
            if identifiers is None or r.id in identifiers}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command",required=True)
    publish = commands.add_parser("publish")
    publish.add_argument("--family",choices=FAMILIES,required=True)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("--version",required=True)
    fetch.add_argument("--destination",default="artifacts")
    args = parser.parse_args()
    if args.command == "fetch":
        with session_factory()() as session:
            print(restore_model(session,args.version,args.destination))
        return
    bundles,run,reports = bundles_for(args.family)
    with session_factory()() as session, session.begin():
        before = legacy_definitions(session)
        receipt = publish_models(session,bundles,run)
        # Publish the correct architecture description atomically, before an
        # older running API image can auto-import this new source manifest.
        from backend.app.model_auto_import import sync_verified_models
        analysis_ids = sync_verified_models(session,versions=[b["version"] for b in bundles])
    # A separate committed read verifies the actual stored bytes, not just metadata.
    with session_factory()() as session:
        for b in bundles:
            row,content = verified_database_bytes(session,b["version"])
            if row.sha256 != b["sha256"] or content != b["content"]:
                raise ValueError("Database round-trip differs from the local final artifact")
        after = legacy_definitions(session, identifiers=before)
    result = dict(family=args.family,models=receipt,actual_model_bytes_stored=True,
        new_analysis_variant_ids=analysis_ids,
        committed_round_trip_sha256_verified=True,existing_analysis_variants_unchanged=before==after,
        website_activation_changed=False,artifact_table="model_artifact_blobs",registry_table="model_versions")
    save_json(reports/"db_registration.json",result)
    print(json.dumps(result,ensure_ascii=False))


if __name__ == "__main__":
    main()
