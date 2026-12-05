import numpy as np
import pandas as pd
import pytest

from scripts.run_solar_bounded_matrix import BoundedMatrices
from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_physical_experts import PhysicalDirectExpert
from scripts.solar_patch_transformer import static_frame
from scripts.tests.test_solar_spatial_residual import sample


@pytest.mark.parametrize("family,features", [("xgboost", "full"), ("lightgbm", "compact"), ("catboost", "full")])
@pytest.mark.parametrize("near_scale",[False,True])
def test_disk_matrix_matches_original_global_schema_and_values(tmp_path, family, features,near_scale):
    frame, X, _, _ = sample(100)
    for name in ("jma1_cloud_cover_low", "jma1_cloud_cover_high", "gfs1_relative_humidity_2m", "gfs1_precipitation"):
        X[name] = .1
    X["history_raw_p99"] = np.linspace(5., 40., len(X))
    X["entirely_missing"] = np.nan
    X["constant"] = 3.
    X["constant_then_changes"] = np.r_[np.ones(len(X)-1), 2.]
    X["constant_with_missing"] = np.r_[np.ones(len(X)-1), np.nan]
    X["context_location"] = "not_a_numeric_feature"
    plants = frame.scope_id.to_numpy()
    cls = PhysicalDirectExpert if family == "catboost" else CompactPhysicalExpert
    spec = dict(family=family, features=features, topic="all")
    old, new = cls(spec), cls(spec)
    old.scales = new.scales = {p: 13.123456789 for p in set(plants)}
    if near_scale:
        X["history_raw_p99"]=13.
        old.scales=new.scales={p:13.+(i+1)*1e-9 for i,p in enumerate(sorted(set(plants)))}
    expected = old.matrix(static_frame(X) if family == "catboost" else X, plants, True)
    bounded = BoundedMatrices(tmp_path, batch_rows=17, threshold=1)
    try:
        actual = bounded.matrix(new, X, plants, True, family != "catboost")
        assert old.columns == new.columns
        if family == "catboost":
            pd.testing.assert_frame_equal(expected.reset_index(drop=True), actual, check_exact=True)
        else:
            np.testing.assert_array_equal(expected, actual)
        del actual
        bounded.reap()
        assert not bounded.paths
    finally:
        bounded.restore()
