"""Keep headline scores fixed; expose sparse evaluation and stale history."""
import hashlib

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.solar_validation import macro_wape


def main():
    f=pd.read_parquet(ROOT/'snapshot/dataset.parquet',columns=['scope_id','target_start','generation_raw'])
    evaluation=read(REPORT/'evaluation.json');marker=read(ROOT/'assembled.json')
    snapshot=read(ROOT/'data_ready.json')['snapshot_sha256']
    names=pd.read_csv(REPORT/'training_forecast_coverage_by_plant.csv').set_index('scope_id')['name'].to_dict()
    auxiliary={};common_metrics={};frame=None
    for version in marker['versions']:
        cached=np.load(ROOT/f'ensemble_oof/{version}.npz')
        digest=hashlib.file_digest((ROOT/f'{version}.joblib').open('rb'),'sha256').hexdigest()
        if str(cached['base_artifact_sha256'])!=digest or str(cached['snapshot_sha256'])!=snapshot:
            raise ValueError('Evaluation replay artifact or snapshot differs')
        indices=cached['indices'];own=f.iloc[indices].reset_index(drop=True)
        year2026=(own.target_start>=pd.Timestamp('2026-01-01',tz='Asia/Seoul')).to_numpy()
        headline=cached['headline_scoring']&year2026
        broad=cached['evaluation_eligible']&year2026
        def score(mask):
            return macro_wape(own.scope_id[mask],own.generation_raw[mask],cached['predictions'][mask],own.target_start[mask])
        common_metrics[version]=score(headline)
        np.testing.assert_allclose(common_metrics[version]['macro_plant_wape_pct'],
            evaluation['final_models'][version]['macro_plant_wape_pct'],rtol=1e-12,atol=1e-12)
        auxiliary[version]=dict(rows=int(broad.sum()),metrics=score(broad))
        if frame is None:frame=own.loc[headline].copy()
    records=[]
    for plant,part in frame.groupby('scope_id'):
        all_rows=f.loc[f.scope_id==plant]
        first=part.target_start.min();local=part.target_start.dt.tz_convert('Asia/Seoul')
        first_local=first.tz_convert('Asia/Seoul')
        origin=pd.Timestamp(year=first_local.year,month=((first_local.month-1)//3)*3+1,day=1,tz='Asia/Seoul')
        fitting=all_rows.loc[all_rows.target_start<origin-pd.Timedelta(hours=96)]
        last=fitting.target_start.max()
        recent=fitting.loc[fitting.target_start>=origin-pd.Timedelta(hours=96,days=365)]
        recent_hours=recent.groupby(recent.target_start.dt.tz_convert('Asia/Seoul').dt.date).target_start.nunique()
        history_input=all_rows.loc[all_rows.target_start<first-pd.Timedelta(hours=96)]
        last_input=history_input.target_start.max()
        records.append(dict(scope_id=plant,name=names[plant],scored_rows=len(part),
            scored_observed_days=int(local.dt.date.nunique()),eval_start_local=str(first.tz_convert('Asia/Seoul')),
            eval_end_local=str(part.target_start.max().tz_convert('Asia/Seoul')),
            total_approved_training_rows=len(all_rows),
            full_training_start_local=str(all_rows.target_start.min().tz_convert('Asia/Seoul')),
            full_training_end_local=str(all_rows.target_start.max().tz_convert('Asia/Seoul')),
            first_scored_fold_origin_local=str(origin),last_model_training_actual_local=str(last.tz_convert('Asia/Seoul')),
            days_from_last_model_training_actual_to_first_scored=float((first-last).total_seconds()/86400),
            observed_days_last365_before_first_fold=int((recent_hours>=18).sum()),
            last_available_generation_before_first_target_96h_local=str(last_input.tz_convert('Asia/Seoul')),
            cold_restart_without_actuals_in_last365=bool((first-last_input)>pd.Timedelta(days=365))))
    records.sort(key=lambda v:(v['scored_observed_days'],v['scope_id']))
    save_json(REPORT/'evaluation_span_audit.json',dict(snapshot_sha256=snapshot,headline_scores_changed=False,
        headline_common_rows=len(frame),headline_common_plants=frame.scope_id.nunique(),
        primary_metric='equal arithmetic mean of defined plant WAPE',common_metrics=common_metrics,
        auxiliary_full2026=auxiliary,auxiliary_is_not_replacement_primary_or_target_achievement=True,
        per_plant=records,source_data_changed=False))
    pd.DataFrame(records).to_csv(REPORT/'evaluation_span_by_plant.csv',index=False,encoding='utf-8-sig')
    lines=['# 평가 기간과 오래된 이력 점검','','기존 공통 점수와 정답 행은 변경하지 않았다. 아래 전체 2026년 점수는 별도 모집단의 보조 진단이며 목표 달성 판정에 대신 쓰지 않는다.','',
        '| 모델 | 공통 주 평가 WAPE | 전체 2026년 자격 행 보조 WAPE |','|---|---:|---:|']
    for version in marker['versions']:
        lines.append(f"| {version} | {common_metrics[version]['macro_plant_wape_pct']:.4f}% | {auxiliary[version]['metrics']['macro_plant_wape_pct']:.4f}% |")
    one=next(iter(auxiliary.values()))
    lines += ['',f"공통 {len(frame):,}행·{frame.scope_id.nunique()}개 발전소와 달리, 보조 진단은 전체 정상 2026년 자격 {one['rows']:,}행·{one['metrics']['plant_count']}개 발전소를 사용한다. 두 점수는 직접 같은 모집단의 개선으로 해석하지 않는다.",'',
        '평가 행이 가장 적은 발전소의 실제 기간과 해당 첫 분기 적합 직전 이력은 다음과 같다. 원천 이상 판정이나 성적이 나쁜 발전소 삭제 근거로 사용하지 않는다.','',
        '| 발전소 | 평가 일수 / 행 | 평가 시작 | 마지막 분기 학습 실측 |','|---|---:|---|---|']
    for p in records[:8]:
        lines.append(f"| {p['name']} | {p['scored_observed_days']}일 / {p['scored_rows']} | {p['eval_start_local']} | {p['last_model_training_actual_local']} |")
    lines += ['', '전체 기간에 과거 관측일 90일이 있어도 최근 수년간의 공백이 있을 수 있다. 특히 이천D·부산역선상주차장은 2026년 평가 관측이 10월 29~31일 3일뿐이다. 오래된 학습 이력과 최근 연속 이력을 구분해야 한다. 96시간 제한 때문에 첫 재개 구간의 발전 이력 특성도 부족하다. 현재 점수에서 이 두 발전소를 사후 제외하지 않았다.','',
        '부산신항도 2026년 관측이 3일이지만 총 실측 0으로 WAPE가 정의되지 않는다. 기존 주 점수의 평균에 넣지 않으며 예측 절대량을 별도로 보고한다. 보조 전체 2026년의 발전소 61개 중 WAPE가 정의되는 것은 60개이다.','',
        '발전소별 전체 기록 시작·끝이 길다고 그 사이의 모든 시간에 실측이 있다는 뜻은 아니다. 연도별 원천 행 수와 결측은 training_forecast_coverage_by_plant_year.csv를 함께 확인한다.','']
    (REPORT/'EVALUATION_SPAN_AUDIT.md').write_text('\n'.join(lines),encoding='utf8')
    print(dict(stage='evaluation_span_audit',headline_rows=len(frame),headline_scores_changed=False,
        auxiliary_full2026_rows=one['rows'],auxiliary_full2026_wape_pct={v:r['metrics']['macro_plant_wape_pct'] for v,r in auxiliary.items()},
        sparse_plants=[dict(name=p['name'],days=p['scored_observed_days'],last_training=p['last_model_training_actual_local']) for p in records[:2]]),flush=True)


if __name__=='__main__':main()
