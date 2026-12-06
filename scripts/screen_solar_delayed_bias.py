"""Past-only correction screening; creates no deployable/final model."""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from scripts.solar_dataset import save_json
from scripts.solar_delayed_bias import DelayedBiasBank
from scripts.solar_final_data import ROOT as SOURCE,read
from scripts.solar_validation import macro_wape

ROOT=Path('artifacts/jma_gfs_delayed_bias_screen')
REPORT=Path('docs/reports/jma_gfs_delayed_bias_screen')


def configurations():
    return [dict(window_days=days,prior_hours=hours,bounds=bounds) for days in (7,30,90)
        for hours in (24.,72.,240.) for bounds in ((.5,1.5),(.25,2.))]


def main():
    ROOT.mkdir(parents=True,exist_ok=True);REPORT.mkdir(parents=True,exist_ok=True)
    marker=read(SOURCE/'assembled.json');evaluation=read(Path('docs/reports')/SOURCE.name/'evaluation.json')
    snapshot=read(SOURCE/'data_ready.json')['snapshot_sha256']
    f=pd.read_parquet(SOURCE/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    november=pd.read_parquet(SOURCE/'forward_validation/matched_predictions.parquet')
    signature=hashlib.sha256(Path(__file__).read_bytes()+Path('scripts/solar_delayed_bias.py').read_bytes()+
        json.dumps(marker,sort_keys=True).encode()+snapshot.encode()).hexdigest()
    configs=configurations();results={}
    save_json(REPORT/'protocol.json',dict(source_signature=signature,snapshot_sha256=snapshot,
        parent_versions=marker['versions'],parent_artifact_sha256=marker['artifact_sha256'],
        configurations=configs,selection_year=2025,selection_months='April-December',
        minimum_selection_gain_percentage_points=.1,calibration_is_not_a_new_base_model=True,
        past_actual_available_rule='hourly interval end +96 hours <= query target start',
        ratio='1 + n/(n+prior_hours) * (past_actual_sum/past_prediction_sum -1); bounded',
        historical_forecasts='retrospective chronological OOF; November uses frozen full-fit forecasts',
        actual_historical_forecast_issuance_or_observation_delivery_certified=False,
        correction_applies_after_parent_output_ceiling=True,
        final_model_created=False,DB_registration_performed=False,primary_scores_changed=False))
    for version in marker['versions']:
        path=SOURCE/f'{version}.joblib';digest=hashlib.file_digest(path.open('rb'),'sha256').hexdigest()
        cached=np.load(SOURCE/f'ensemble_oof/{version}.npz')
        if digest!=marker['artifact_sha256'][version] or str(cached['base_artifact_sha256'])!=digest or str(cached['snapshot_sha256'])!=snapshot:
            raise ValueError('Parent bias-screen model or snapshot changed')
        indices=cached['indices'];own=f.iloc[indices].reset_index(drop=True);p=cached['predictions']
        y=own.generation_raw.to_numpy();plants=own.scope_id.to_numpy();times=own.target_start
        bank=DelayedBiasBank(plants,times,p,y)
        select=cached['evaluation_eligible']&(times>=pd.Timestamp('2025-04-01',tz='Asia/Seoul')).to_numpy()&(
            times<pd.Timestamp('2026-01-01',tz='Asia/Seoul')).to_numpy()
        headline=cached['headline_scoring']&(times>=pd.Timestamp('2026-01-01',tz='Asia/Seoul')).to_numpy()
        def score(mask,values):return macro_wape(plants[mask],y[mask],values,times[mask])
        baseline=score(select,p[select]);trials=[]
        for config in configs:
            corrected,_=bank.correct(plants[select],times[select],p[select],**config)
            trials.append(dict(configuration=config,selection_wape_pct=score(select,corrected)['macro_plant_wape_pct']))
        best=min(trials,key=lambda v:v['selection_wape_pct'])
        gain=baseline['macro_plant_wape_pct']-best['selection_wape_pct'];admitted=gain>=.1
        base_cv=score(headline,p[headline])
        np.testing.assert_allclose(base_cv['macro_plant_wape_pct'],evaluation['final_models'][version]['macro_plant_wape_pct'],rtol=1e-12,atol=1e-12)
        corrected,profile=bank.correct(plants[headline],times[headline],p[headline],**best['configuration'])
        cv=score(headline,corrected)
        nov_bank=DelayedBiasBank(np.r_[plants,november.scope_id.to_numpy()],pd.concat([times,november.target_start]),
            np.r_[p,november[version].to_numpy()],np.r_[y,november.generation_raw.to_numpy()])
        use=november.evaluation_eligible.to_numpy()
        nov,nov_profile=nov_bank.correct(november.scope_id[use],november.target_start[use],november[version][use],**best['configuration'])
        nov_metric=macro_wape(november.scope_id[use],november.generation_raw[use],nov,november.target_start[use])
        results[version]=dict(parent_sha256=digest,selection_baseline_wape_pct=baseline['macro_plant_wape_pct'],
            selected=best,selection_gain_percentage_points=gain,passes_selection_gain=admitted,
            baseline_common_cv=base_cv,corrected_common_cv=cv,corrected_november=nov_metric,
            selection_trials=trials,cv_mean_coefficient=float(profile['coefficients'].mean()),
            november_mean_coefficient=float(nov_profile['coefficients'].mean()),
            model_created=False,not_a_replacement_for_published_parent_scores=True)
        np.savez_compressed(ROOT/f'{version}_prototype_common_cv.npz',indices=indices[headline],predictions=corrected,
            source=signature,parent_sha256=digest,configuration=json.dumps(best['configuration'],sort_keys=True))
        save_json(REPORT/'progress.json',dict(results=results,total=len(marker['versions']),source_signature=signature,
            primary_scores_changed=False,final_model_created=False))
        print(dict(stage='delayed_bias_screen',parent=version,selection_gain_pp=gain,passes_selection_gain=admitted,
            configuration=best['configuration'],baseline_common_cv_wape_pct=base_cv['macro_plant_wape_pct'],
            corrected_common_cv_wape_pct=cv['macro_plant_wape_pct'],corrected_november_wape_pct=nov_metric['macro_plant_wape_pct']),flush=True)
    save_json(ROOT/'screen_complete.json',dict(source_signature=signature,results=results,final_model_created=False))


if __name__=='__main__':
    with threadpool_limits(limits=1):main()
