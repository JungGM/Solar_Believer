"""Compare Ver2 and Ver3 only after verifying their paired evaluation targets."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from scripts.solar_dataset import save_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jma", default="artifacts/jma_macro_v2")
    parser.add_argument("--combined", default="artifacts/jma_gfs_macro_v3")
    parser.add_argument("--destination", default="docs/reports/jma_gfs_macro_v3")
    parser.add_argument("--research", help="Optional additional Ver4 experiment")
    parser.add_argument("--history", help="Optional Ver5 with causal past-generation inputs")
    parser.add_argument("--wape", help="Optional Ver6 constrained LAD experiment")
    args = parser.parse_args()
    jma, combined, dest = Path(args.jma), Path(args.combined), Path(args.destination)
    experiments = [("Ver2",jma),("Ver3",combined)]
    if args.research:
        experiments.append(("Ver4",Path(args.research)))
    if args.history:
        experiments.append(("Ver5",Path(args.history)))
    if args.wape:
        experiments.append(("Ver6",Path(args.wape)))
    keys = ["scope_id", "target_start", "generation_raw", "evaluation_eligible"]
    for filename in ["cv_final_predictions.parquet", "forward_validation/matched_predictions.parquet"]:
        a = pd.read_parquet(jma / filename, columns=keys).sort_values(keys[:2]).reset_index(drop=True)
        for _,directory in experiments[1:]:
            b = pd.read_parquet(directory / filename, columns=keys).sort_values(keys[:2]).reset_index(drop=True)
            pd.testing.assert_frame_equal(a, b)
    rows = []
    for family,directory in experiments:
        report = json.loads((directory/"evaluation.json").read_text(encoding="utf-8"))
        for name, metric in report["final_models"].items():
            forward = report["forward_evaluation"]["models"][name]
            rows.append(dict(family=family, model=name, cv_macro_wape_pct=metric["macro_plant_wape_pct"],
                november_macro_wape_pct=forward["macro_plant_wape_pct"],
                cv_macro_nmae_mean_actual_pct=metric.get("macro_nmae_mean_actual_pct"),
                cv_macro_nrmse_mean_actual_pct=metric.get("macro_nrmse_mean_actual_pct"),
                november_macro_nmae_mean_actual_pct=forward.get("macro_nmae_mean_actual_pct"),
                november_macro_nrmse_mean_actual_pct=forward.get("macro_nrmse_mean_actual_pct"),
                selected_using_2025_only=name == report["selected_from_2025_cv"],
                cv_under_6pct=metric["passes_macro_6pct"], november_under_6pct=forward["passes_macro_6pct"],
                cv_under_10pct=metric["macro_plant_wape_pct"]<10.,november_under_10pct=forward["macro_plant_wape_pct"]<10.))
    result = dict(paired_cv_targets_identical=True, paired_november_targets_identical=True,
        research_reuses_previously_observed_evaluation_periods=bool(args.research),
        metric="equal arithmetic mean of per-plant WAPE percentages", rows=rows,
        best_observed_cv_model=min(rows,key=lambda r:r["cv_macro_wape_pct"])["model"],
        best_observed_november_model=min(rows,key=lambda r:r["november_macro_wape_pct"])["model"],
        primary_target_metric=("equal-plant WAPE <10% for Ver5; same frozen evaluation population" if (args.history or args.wape) else
            "capacity NMAE; separate from WAPE; requires verified capacity and units"),
        note="Different forecast inputs and optimized configurations; this compares full pipelines, not a causal ablation.")
    save_json(dest / "family_comparison.json", result)
    lines = ["# "+"·".join(f for f,_ in experiments)+" 동일 자료 비교", "", "Ver1은 기존 파일과 구조를 그대로 보존한다.", "",
        "Ver2와 Ver3의 CV·11월 실측 행과 평가 자격이 정확히 같은지 검사했다. 과거 90일 관측 자격은 오차와 무관하게 정한다.", "",
        "| 모델 | 2026년 1~10월 CV WAPE | 11월 3~28일 WAPE | 2025년 선택 후보 |", "|---|---:|---:|---|"]
    for r in rows:
        lines.append(f"| {r['model']} | {r['cv_macro_wape_pct']:.3f}% | {r['november_macro_wape_pct']:.3f}% | {'예' if r['selected_using_2025_only'] else ''} |")
    lines += ["", ("Ver5의 주 목표는 발전소별 WAPE 평균 10% 미만이다. WAPE와 설비용량 NMAE의 분모를 구분한다. 11월은 가을만 포함하므로 사계절 CV와 구분한다." if args.history else
        "WAPE와 용량 NMAE는 분모가 다르다. 용량 NMAE 6% 목표는 검증된 용량·단위가 없으면 판정을 보류한다. 11월은 가을만 포함하므로 사계절 CV와 구분한다."),
        f"관측된 최저 CV 오차는 {result['best_observed_cv_model']}, 최저 11월 오차는 {result['best_observed_november_model']}였다. 이 기록으로 2025년 선택 결과를 다시 맞추지 않았다.",
        "신규 GFS 모델은 일사량 제공 시기에 맞춰 2024년으로 최적화했으며, 2024년 OOF는 독립 평가로 취급하지 않는다.",
        "예보 입력과 최적화 설정이 함께 달라진 전체 파이프라인 비교다. 차이 전부를 GFS 하나의 인과 효과로 해석하지 않는다."]
    if args.research:
        lines += ["Ver4는 이전 2026년·11월 결과를 확인한 뒤 설계를 확장했다. 따라서 이 기간의 재평가를 새 블라인드 성능으로 표시하지 않는다."]
    if args.history:
        lines += ["Ver5는 96시간 이상 오래된 자체 발전 실적을 추가한 순차 예측이다. 과거 실적은 시간 구간 종료 후 24시간 내 입수를 가정하며 실제 당시 입수 시각은 미인증이다. 입력 조건이 다른 전체 파이프라인 비교이며 주 목표는 발전소별 WAPE 평균 10% 미만이다."]
        result["ver5_input_regime"] = "JMA/GFS plus generation at least 96h old; unverified 24h release assumption"
        save_json(dest / "family_comparison.json",result)
    if args.wape:
        lines += ["Ver6는 장기 LAD 표와 월별 오차 적응 LAD 표를 비교한다. Ver6_2의 CV는 각 월 시작 96시간 이전 OOF·실측만으로 비중을 갱신한다. 최종 고정 파일을 이후 월에 사용할 때는 같은 월별 재학습 조건을 유지해야 한다. 주 목표는 WAPE 평균 10% 미만이며, 2026년은 이미 확인한 기간의 재평가다."]
    if all(r["cv_macro_nrmse_mean_actual_pct"] is not None for r in rows):
        lines += ["", "## MAE·RMSE 추가 비교", "",
            "발전소별 원시 MAE·RMSE는 각 계열의 mae_rmse_per_plant.csv에 있다. 아래는 각 발전소의 같은 평가 기간 실제값 절댓값 평균으로 정규화한 뒤 동일 비중 평균한 값이다. "
            "NMAE는 WAPE와 같고 설비용량 NMAE와 다르다. 원시 단위가 다른 발전소의 MAE·RMSE를 합쳐 평균하지 않는다.","",
            "| 모델 | CV NMAE | CV NRMSE | 11월 NMAE | 11월 NRMSE |","|---|---:|---:|---:|---:|"]
        for r in rows:
            values = [r[k] for k in ("cv_macro_nmae_mean_actual_pct","cv_macro_nrmse_mean_actual_pct",
                "november_macro_nmae_mean_actual_pct","november_macro_nrmse_mean_actual_pct")]
            lines.append("| "+r["model"]+" | "+" | ".join(f"{v:.3f}%" for v in values)+" |")
    (dest / "FAMILY_COMPARISON.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    plt.rcParams.update({"font.family": "Malgun Gothic", "axes.unicode_minus": False})
    fig, axes = plt.subplots(1, 2, figsize=(11, 5), layout="constrained")
    for ax, field, title in zip(axes, ["cv_macro_wape_pct", "november_macro_wape_pct"],
                               ["2026년 사계절 CV", "최종 파일의 11월 추가 평가"]):
        bars = ax.bar([r["model"] for r in rows], [r[field] for r in rows],
                      color=[{"Ver2":"#2874a6","Ver3":"#d97732","Ver4":"#2d8b57","Ver5":"#8b4a9e","Ver6":"#bc4168"}[r["family"]] for r in rows])
        ax.bar_label(bars, fmt="%.2f%%", padding=3)
        if args.wape:
            ax.tick_params(axis="x",labelrotation=35)
        ax.set_title(title)
        ax.set_ylabel("발전소 평균 WAPE (%)")
        ax.margins(y=.15)
    fig.savefig(dest / "family_comparison.png", dpi=180)
    plt.close(fig)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
