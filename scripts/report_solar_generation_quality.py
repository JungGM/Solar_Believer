"""Write presentation-ready QC findings and legacy training-domain evidence."""
import json
from pathlib import Path

import pandas as pd

from scripts.solar_dataset import save_json

REPORT=Path("docs/reports/generation_quality_v10")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def main():
    summary=read(REPORT/"summary.json")
    inventory=read(REPORT/"plant_inventory.json")
    names={v["scope_id"]:v["name"] for v in inventory}
    excluded=set(summary["excluded_scope_ids"])
    holds=set(summary["zero_only_operational_holds"])
    original=read("artifacts/jma_gfs_history_v5/snapshot/snapshot.json")
    domain={v["scope_id"] for v in original["mapping"]}
    previous=set(read("artifacts/jma_gfs_history_v5/plan.json")["source_quality_exclusions"])
    model_rows=[]
    families=[("jma_20261031","Ver1 / Ver2"),("jma_macro_v2","Ver2_1 / Ver2_2"),
        ("jma_gfs_macro_v3","Ver3_1 / Ver3_2"),("jma_gfs_research_v4","Ver4"),
        ("jma_gfs_history_v5","Ver5"),("jma_gfs_wape_v6","Ver6"),
        ("jma_gfs_direct_v8","Ver8"),("jma_gfs_neural_v9","Ver9")]
    for folder,version in families:
        path=Path("artifacts")/folder/"split.json"
        fitted=set(read(path).get("scales",{})) if path.exists() else domain-previous
        affected=fitted&(excluded-holds)
        held=fitted&holds
        model_rows.append(dict(version=version,recorded_training_domain_plants=len(fitted),
            incompatible_source_plants=len(affected),operational_hold_plants=len(held),
            incompatible_scope_ids=sorted(affected),incompatible_names=[names[p] for p in sorted(affected)],
            evidence=str(path) if path.exists() else "Ver4/5 full-row cohort and source-quality plan; Ver6/8/9 inherit same 88-plant training cohort",
            shared_experts_need_clean_retraining=bool(affected),
            interpretation="Input-domain evidence, not a measured attribution of each expert's error; independent per-plant models isolate other plants' labels"))
    save_json(REPORT/"legacy_model_input_audit.json",model_rows)
    pd.DataFrame(model_rows).to_csv(REPORT/"legacy_model_input_audit.csv",index=False,encoding="utf-8-sig")
    lines=["# 발전량 전체 점검 및 학습 제외 결과","",
        f"범위: 2022-01-01~2026-10-31. 전체 {summary['raw_plants']}개 발전소, {summary['raw_rows']:,}행을 DB 읽기 전용 스냅샷으로 확인했다.","",
        "| 항목 | 결과 |","|---|---:|",
        f"| 시간 분포·야간 등 학습 부적합 발전소 | {summary['excluded_plants']-len(holds)}개 |",
        f"| 양수 실측 없이 0만 기록되어 학습 보류 | {len(holds)}개 |",
        f"| 최종 학습 허용 발전소 | {summary['retained_plants']}개 |",
        f"| 최종 학습 허용 실측 | {summary['retained_rows']:,}행 |",
        f"| 값 없음·비유한 수치 | {summary['nonfinite_or_missing_generation_rows']:,}행 |",
        f"| 음수 / 중복 키 | {summary['negative_generation_rows']} / {summary['duplicate_key_rows']}행 |","",
        "## 한 시간 집중 자료의 처리","",
        "인천태양광은 관측 672행 중 양수 값이 단 한 시간이며 전체 발전량의 100%가 11시에 있다. 보령태양광은 양수 7시간만 있고 11시에 86.7%, 23시에 13.3%가 집중되어 있다. 두 발전소의 모든 행을 학습에서 제외했다.",
        "이는 원천 총량이 틀렸다는 단정이 아니라, 현재 자료를 시간별 발전량 응답으로 학습할 수 없다는 판정이다. 한 값을 여러 시간에 분산하거나 임의로 고치지 않았다.","",
        "23시만 확인하지 않고 모든 시각을 검사했다. 한 시각이 전체 에너지의 80% 이상인 경우, 또는 양수 발생일 중 90% 이상에서 하루 에너지의 80% 이상이 한 시간에 몰린 경우 전체 발전소를 제외한다. 양수 표본이 적다는 이유로 이 규칙을 건너뛰지 않는다.","",
        "## 나머지 점검과 보존 원칙","",
        "전체 기간 평균만으로는 일부 과거 월의 기록 오류가 가려질 수 있어 월별 검사도 추가했다. 한 달 양수 기록 14일 이상·야간(-6도 미만) 에너지 20% 초과·자체 최대 월 에너지의 2% 이상이면 시간 계약 미해결로 발전소 전체를 격리한다. 월별 한 시각 집중·하루 한 시간 집중·누적 계량 패턴도 같은 방식으로 점검한다. 예측 오차를 제외 기준으로 사용하지 않는다.",
        "태양 고도가 -6도보다 낮을 때 발생한 에너지 비중, 중복·결측·음수, 연속 증가하는 누적 계량 패턴, 고립된 극단값, 기록 간격·결측 구간·일정한 값의 반복과 월별 규모 변화를 검사했다. 상세 수치와 판정은 plant_inventory.csv에 있다.",
        "기존 시간 계약 미해결 26개는 제외를 유지했다. 수집 자료가 늘어 야간 비중 평균이 경계 아래로 내려간 것만으로 자동 재편입하지 않았다.",
        "제주태양광(48행)과 서천태양광(600행)은 양수 기록이 없어 발전 응답을 학습할 수 없으므로 별도 보류했다. 실제 0을 수치 오류로 단정한 것이 아니다.",
        "평택·부산수처리장 두 곳의 월별 규모 변화는 검토표에 남겼다. 원천 단위는 독립 인증되지 않았고, 규모 변화만으로 단위 오류를 확정할 근거는 없다. 해당 변화를 실제 발전 상태 변화로 보존하며 임의 단위 환산이나 값의 평탄화를 하지 않는다.",
        "누락된 발전량은 0으로 채우지 않는다. 야간의 실제 0·정지 기간의 실제 0과 값이 없는 행을 구분한다. 원본 DB는 수정하지 않고 학습용 복사본에서 제외한다.","",
        "## 기존 모델과 평가","",
        "기존 모델 입력 범위와 새 제외 목록을 대조한 결과는 legacy_model_input_audit.csv에 기록했다. 공유 모델은 해당 자료의 영향을 받을 수 있으며 새 정제 기준으로 재학습한다. 발전소별 독립 학습기는 다른 발전소의 목표값이 직접 섞이지 않으므로 동일한 영향이라고 단정하지 않는다.",
        f"기존 주 평가 {summary['original_scored_rows']:,}행 중 원자료 시간 계약 문제로 {summary['scored_benchmark_rows_affected']:,}행이 제외된다. 남은 정답은 바꾸지 않으며 기존 예측도 같은 정상 공통 키에서 재계산한다. 기존 발표 점수는 원래 보고서에 보존하고 모집단이 다른 수치를 직접 비교하지 않는다.","",
        "## 발표 자료 위치","",
        "- plant_inventory.csv / excluded_plants.csv: 발전소별 실측 기간·시간 분포·제외 사유",
        "- legacy_model_input_audit.csv: 기존 모델 입력 대조 근거",
        "- figures/representative_quality_cases.png: 집중 기록과 정상 일중 곡선",
        "- figures/all_plants_hourly_profile.png: 전체 발전소 시간대 분포",
        "- figures/cleaning_counts.png: 정제 전후 행 수",
        "- summary.json / policy.json: 실제 집계, DB 동결 시각, 해시, 재현 가능한 규칙","",
        "이 문서는 데이터 점검 결과다. 새 최종 모델이 이미 완성됐거나 목표 정확도를 달성했다는 의미가 아니다."]
    (REPORT/"RESULTS.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    save_json(REPORT/"scale_change_review.json",[dict(scope_id=p["scope_id"],name=p["name"],
        changes=p["scale_changes_for_review"],decision="retain_real_variation_not_confirmed_unit_error",
        source_unit_status="not_independently_verified") for p in inventory if not p["excluded"] and p["scale_changes_for_review"]])
    print(dict(report="written",retained_plants=summary["retained_plants"],retained_rows=summary["retained_rows"]),flush=True)


if __name__=="__main__":
    main()
