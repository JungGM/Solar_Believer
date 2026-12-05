"""Presentation evidence for source-only monthly quarantine, using frozen data."""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.solar_dataset import save_json

ROOT=Path("artifacts/jma_gfs_latest_v10")
REPORT=Path("docs/reports/jma_gfs_latest_v10")
QUALITY_REPORT=Path("docs/reports/generation_quality_v10")


def main():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family":"Malgun Gothic","axes.unicode_minus":False})
    before=json.loads((QUALITY_REPORT/"pre_monthly_contract_qc/summary.json").read_text(encoding="utf8"))
    after=json.loads((QUALITY_REPORT/"summary.json").read_text(encoding="utf8"))
    added=set(after["excluded_scope_ids"])-set(before["excluded_scope_ids"])
    inventory=json.loads((QUALITY_REPORT/"plant_inventory.json").read_text(encoding="utf8"))
    records=[]
    for item in inventory:
        if item["scope_id"] in added:
            for month in item["monthly_time_contract_failures"]:
                records.append(dict(scope_id=item["scope_id"],name=item["name"],**month))
    pd.DataFrame(records).to_csv(REPORT/"monthly_quarantine_evidence.csv",index=False,encoding="utf-8-sig")
    old=ROOT/"pre_monthly_contract_qc"
    f=pd.read_parquet(old/"snapshot/dataset.parquet",columns=["scope_id","target_start","generation_raw"])
    solar=pd.read_parquet(old/"features.parquet",columns=["solar_elevation"])
    f["night"]=np.where(solar.solar_elevation.to_numpy()< -6,f.generation_raw,0.)
    f=f.loc[f.scope_id.isin(added)].copy()
    f["month"]=f.target_start.dt.tz_convert("Asia/Seoul").dt.strftime("%Y-%m")
    g=f.groupby(["scope_id","month"])[["generation_raw","night"]].sum()
    values=(100*g.night/g.generation_raw.where(g.generation_raw>0)).unstack()
    names={item["scope_id"]:item["name"] for item in inventory}
    fig,ax=plt.subplots(figsize=(16,5))
    im=ax.imshow(np.ma.masked_invalid(values.to_numpy()),aspect="auto",vmin=0,vmax=50,cmap="magma")
    ax.set_yticks(range(len(values)),[names[p] for p in values.index],fontsize=8)
    ax.set_xticks(range(0,len(values.columns),3),values.columns[::3],rotation=45,ha="right")
    ax.set_title("추가 격리 8개 발전소 · 월별 야간 에너지 비중 (원천 값 보정 없음)")
    fig.colorbar(im,ax=ax,label="태양 고도 -6도 미만 에너지 / 월 총량 (%)")
    fig.tight_layout();fig.savefig(REPORT/"monthly_night_energy.png",dpi=180);plt.close(fig)
    save_json(REPORT/"monthly_rebuild_decision.json",dict(
        newly_quarantined_scope_ids=sorted(added),newly_quarantined_plants=len(added),
        newly_quarantined_months=len(records),removed_training_rows=before["retained_rows"]-after["retained_rows"],
        approved_training_rows=after["retained_rows"],approved_training_plants=after["retained_plants"],
        uses_prediction_errors_for_qc=False,source_database_modified=False,labels_shifted_or_redistributed=False,
        superseded_training_artifacts=str(old),superseded_artifacts_reused_in_new_final=False,
        retained_actuals_unchanged=True,cohort_revision=json.loads((REPORT/"quality_cohort_revision.json").read_text(encoding="utf8"))))
    (REPORT/"MONTHLY_QC_REBUILD.md").write_text("\n".join([
        "# 월별 시간 계약 추가 점검과 Ver10 재학습","",
        "전체 114개 발전소의 원천 동결본을 월 단위로 다시 검사했다. 전체 기간 평균에 가려졌던 8개 발전소의 33개월에서 태양 고도 −6도 미만의 에너지가 월 총량의 20%를 넘었다. 양수 14일 이상과 자체 최대 월 에너지의 2% 이상 조건을 함께 적용했다.","",
        "원천 DB의 provider_hour와 interval_start_kst에서도 야간 표기가 확인된 사례가 있다. 원천 총량 자체를 거짓이라고 단정하지 않으며, 시간 기준이 해결되지 않은 태양광 시간별 응답이라는 이유로 발전소 전체를 격리한다. 정답의 이동·시간별 분산·임의 0 대체는 하지 않았다.","",
        "이전 84개·2,298,010행의 모델·OOF·보고서는 pre_monthly_contract_qc에 보존했다. 새 Ver10은 76개·2,050,474행으로 개별 학습부터 다시 시작하며 그 이전 가중치를 재사용하지 않는다. 2022-01-01~2026-10-31 범위는 유지한다.","",
        "기존 주 평가 239,680행 중 시간 계약 미해결 3개 발전소의 12,360행을 제외한 227,320행을 정상 공통 평가로 고정한다. 과거 모델의 저장 예측도 같은 키와 동일한 정답으로 재계산한다. 기존 발표 점수는 원래 보고서에 보존하며 모집단이 바뀐 개선분을 모델 개선이라고 주장하지 않는다.","",
        "근거: monthly_quarantine_evidence.csv, monthly_night_energy.png, quality_cohort_revision.json, generation_quality_v10/plant_inventory.json.","",
        "새 최종 모델의 정확도나 10% 목표 달성을 확인한 문서가 아니다.",""]),encoding="utf8")
    print(dict(newly_quarantined_plants=len(added),monthly_cases=len(records)),flush=True)


if __name__=="__main__":
    main()
