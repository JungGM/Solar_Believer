"""JMA controls plus GFS radiation and cross-model experts for family Ver3."""
import numpy as np
import pandas as pd

from scripts.solar_macro_models import SPECS, MacroExpert, MacroStack, FullHistoryModel
from scripts.solar_multinwp_data import multi_features

MULTI_SPECS = [{**s, "name": "JMA_"+s["name"], "nwp_mode": "jma", "reuse_jma_index": i}
               for i, s in enumerate(SPECS)] + [
    dict(name="GFS일사구름_LightGBM", family="lightgbm", topic="multi_radiation", loss="regression_l1", nwp_mode="jma_gfs", warm_jma_index=0),
    dict(name="JMA_GFS예보차이_XGBoost", family="xgboost", topic="multi_revision", loss="reg:absoluteerror", nwp_mode="jma_gfs", warm_jma_index=3),
    dict(name="GFS온습도풍속_CatBoost", family="catboost", topic="multi_thermal", loss="MAE", nwp_mode="jma_gfs", warm_jma_index=5),
    dict(name="GFS일사물리_HistGBR", family="hist", topic="multi_physics", loss="absolute_error", residual=True, nwp_mode="jma_gfs", warm_jma_index=7),
    dict(name="GFS발전소개별_LightGBM", family="local_lightgbm", topic="multi_revision", loss="regression_l1", nwp_mode="jma_gfs", warm_jma_index=11),
    dict(name="GFS온도일사_MLP", family="mlp", topic="multi_thermal", nwp_mode="jma_gfs", warm_jma_index=10),
    dict(name="GFS일사선형_Ridge", family="ridge", topic="multi_physics", nwp_mode="jma_gfs", warm_jma_index=9),
    dict(name="공통기상패턴_LightGBM", family="lightgbm", topic="multi_revision", loss="regression_l1", nwp_mode="jma_gfs", warm_jma_index=0, expert_kind="shared"),
    dict(name="인근지역공유_LightGBM", family="lightgbm", topic="multi_revision", loss="regression_l1", nwp_mode="jma_gfs", warm_jma_index=0, expert_kind="regional"),
    dict(name="운량상태전문_LightGBM", family="lightgbm", topic="multi_revision", loss="regression_l1", nwp_mode="jma_gfs", warm_jma_index=0, expert_kind="regime"),
    dict(name="일사온도교호항_Ridge", family="ridge", topic="multi_physics", nwp_mode="jma_gfs", warm_jma_index=9, expert_kind="polynomial"),
    dict(name="예보변화_ANN_GRU", family="gru", topic="multi_revision", nwp_mode="jma_gfs", expert_kind="gru"),
]


class MultiExpert(MacroExpert):
    def fit(self, X, raw_y, plant_ids, times):
        self.gfs_physical_available = bool(X.gfs1_shortwave_radiation.notna().any() or
                                           X.gfs2_shortwave_radiation.notna().any())
        return super().fit(X, raw_y, plant_ids, times)

    def physical(self, X):
        if not self.gfs_physical_available:
            return super().physical(X)
        return X.gfs1_shortwave_radiation.fillna(X.gfs2_shortwave_radiation).fillna(
            X.jma1_cloud_clear_proxy).fillna(X.clear_ghi).to_numpy()/1000


class MultiStack(MacroStack):
    def fit(self, Praw, X, raw_y, plants):
        self.meta_history_rows = pd.Series(plants).value_counts().to_dict()
        return super().fit(Praw,X,raw_y,plants)

    def design(self, P, X):
        columns = [c for c in X if c in {"year", "hour_sin", "hour_cos", "year_day_sin", "year_day_cos",
            "solar_elevation", "latitude", "longitude", "clear_ghi"} or
            c.startswith(("jma1_", "gfs1_", "gfs2_", "revision_", "nwp_", "plant_"))]
        out = X[columns].reset_index(drop=True).copy()
        plant_columns = [c for c in X if c.startswith("plant_")]
        if plant_columns:
            ids = X[plant_columns].idxmax(axis=1).str.removeprefix("plant_")
            out["meta_history_log_rows"] = np.log1p(ids.map(getattr(self,"meta_history_rows",{})).fillna(0)).to_numpy()
        for i in range(P.shape[1]):
            out[f"prediction_{i}"] = P[:, i]
        out["disagreement"] = P.std(axis=1)
        out.attrs["source_features"] = list(out.columns)
        out.columns = [f"feature_{i}" for i in range(len(out.columns))]
        return out


class MultiHistoryModel(FullHistoryModel):
    def feature_frame(self, frame):
        return multi_features(frame)
