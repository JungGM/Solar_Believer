"""Extend a 2025-only boundary search while reusing identical completed folds.

The first all-input comparisons improve as leaves increase 31 -> 63 -> 127.
Add capacity/data-volume ablations before observing the new 2026 evaluations.
Core source and existing checkpoint signatures remain unchanged; every added
configuration has a unique name and is recorded explicitly in the protocol.
"""
import hashlib
from pathlib import Path

import scripts.train_solar_direct as core
from scripts.solar_dataset import save_json


def main():
    if (core.OUT/"experts_complete.json").exists() or (core.REPORT/"individual_evaluation.json").exists():
        raise RuntimeError("Comparison/finalization already started; use a new version for another search")
    original = core.configurations
    original_factory = core.model_for
    added = [dict(name=f"전체입력_직접예측_LightGBM_L{leaves}_{response}_I{iterations}_N{maximum}",
        family="lightgbm", topic="all", leaves=leaves, response=response,
        iterations=iterations, tuning_rows=maximum)
        for leaves, response, iterations, maximum in [
            (255, "raw", 600, 150000), (511, "raw", 600, 150000),
            (1023, "raw", 600, 150000), (255, "raw", 1000, 150000),
            (255, "clear_ratio", 600, 150000), (511, "raw", 600, 500000)]]
    def configurations():
        return original()+added
    def factory(spec, full=False):
        model = original_factory(spec, full)
        if not full and not spec.get("local"):
            model.maximum_rows = spec.get("tuning_rows", 150000)
        return model
    core.OUT.mkdir(parents=True, exist_ok=True)
    core.REPORT.mkdir(parents=True, exist_ok=True)
    save_json(core.REPORT/"capacity_search_extension.json", dict(added_configurations=added,
        selection_year_only=2025, comparison_year_not_used_to_choose_extension=True,
        reason="First three all-input raw capacities improve at the upper search boundary; expand leaves and sample volume",
        observed_selection_wape_pct={"leaves31":29.561549202659425,
            "leaves63":28.33088327916073, "leaves127":27.358970864534395},
        extension_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()))
    core.configurations, core.model_for = configurations, factory
    core.run()


if __name__ == "__main__":
    main()
