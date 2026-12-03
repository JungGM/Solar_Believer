"""Prioritize new GPU-suitable capacities, retaining completed CPU comparisons."""
import scripts.train_solar_direct as core
import scripts.train_solar_direct_expanded as expanded
import json


def main():
    actual_run = core.run
    def prioritized_run():
        candidates = core.configurations()
        progress = core.REPORT/"selection_progress.json"
        observed = json.loads(progress.read_text(encoding="utf8"))["candidates"] if progress.exists() else []
        scores = {item["spec"]["name"]:item["selection"]["macro_plant_wape_pct"] for item in observed}
        left = "전체입력_직접예측_LightGBM_L255_raw_I600_N150000"
        right = "전체입력_직접예측_LightGBM_L511_raw_I600_N150000"
        if left in scores and right in scores and scores[right] >= scores[left]:
            rejected = [spec for spec in candidates if spec.get("leaves", 0) > 511 and spec.get("tuning_rows") == 150000]
            candidates = [spec for spec in candidates if spec not in rejected]
            from scripts.solar_dataset import save_json
            save_json(core.REPORT/"capacity_pruning.json", dict(pruned=rejected,
                reason="2025-only validation worsened from 255 to 511 leaves at the same sample budget; prune the still-larger 1023-leaf small-sample sibling",
                observed_2025_scores={left:scores[left], right:scores[right]},
                larger_sample_511_leaf_candidate_retained=True, comparison_2026_not_used=True))
        # Large full-input / balanced topic expansions are new and GPU suitable.
        # Completed CPU folds retain their exact predictions and provenance.
        candidates.sort(key=lambda spec:0 if "tuning_rows" in spec or spec.get("balanced_topic") else 1)
        core.configurations = lambda:candidates
        actual_run()
    core.run = prioritized_run
    expanded.main()


if __name__ == "__main__":
    main()
