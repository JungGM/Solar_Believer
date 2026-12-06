"""Fresh physics specialists, including causal adaptive output normalization."""
import numpy as np
import pandas as pd

from scripts.solar_physical_experts import PhysicalDirectExpert
from scripts.solar_v11_features import new_physics_features,known_calendar_features
from scripts.solar_weather_quality import POLICY


class Ver11PhysicsExpert(PhysicalDirectExpert):
    weather_quality_policy=POLICY
    def factor(self, X):
        response = self.spec.get("response", "raw")
        relative=super().factor(X)
        if response in {"adaptive", "adaptive_clear_ratio"}:
            scale = np.ones(len(X))
            assigned = np.zeros(len(X), dtype=bool)
            for plant, value in self.scales.items():
                name = f"plant_{plant}"
                if name in X:
                    own = X[name].to_numpy() > .5
                    scale[own] = value
                    assigned |= own
            if not assigned.all():
                raise ValueError("Adaptive normalization requires the known plant indicator")
            history = X.history_raw_p99.to_numpy()
            known = np.isfinite(history) & (history > 0)
            relative = np.where(known, history/np.maximum(scale, 1e-12), 1.)
            relative = np.clip(relative, .05, 5.)
            if response == "adaptive_clear_ratio":
                relative *= np.maximum(X.clear_ghi.to_numpy()/1000, .08)
        if self.spec.get("daylight_loss",False):
            relative=np.where(X.solar_elevation.to_numpy() < -6,relative*1e-4,relative)
        return relative

    def matrix(self, X, plants, fitting=False):
        regime=self.spec.get("input_regime","jma_gfs")
        if regime not in {"jma_gfs","jma_only","gfs_only"}:
            raise ValueError("Unknown weather input regime")
        if regime!="jma_gfs":
            X=X.copy(deep=False)
            for column in X:
                excluded=("gfs" in column or column.startswith("nwp_")) if regime=="jma_only" else (
                    "jma" in column or column.startswith("nwp_") or
                    (column.startswith("revision_") and not column.startswith("revision_gfs_")))
                if excluded:
                    X[column]=np.nan
        from scripts.solar_weather_quality import clean_weather_frame
        X=clean_weather_frame(X)
        extra = new_physics_features(X)
        theme = self.spec.get("engineering_theme", "all")
        terms = {"orientation": ("poa_", "radiation_closure"),
                 "cooling": ("cell_temperature", "thermal_", "efficiency", "best_temperature", "best_wind"),
                 "cloud_layers": ("layer_", "cloud_sensitivity", "direct_diffuse", "best_cloud"),
                 "all": ("v11_",)}[theme]
        columns=[c for c in extra if any(term in c for term in terms)]
        additions=[extra[columns]]
        if self.spec.get("calendar_features",False):
            additions.append(known_calendar_features(X))
        if self.spec.get("regional_radius_km"):
            if not hasattr(self,"regional_context"):
                raise ValueError("Regional expert requires its frozen forecast context")
            additions.append(self.regional_context.features(X,self.spec["regional_radius_km"],regime))
        if self.spec.get("future48_context"):
            if not hasattr(self,"regional_context"):
                raise ValueError("Forecast context expert requires its frozen forecast bank")
            additions.append(self.regional_context.future48_features(X,regime))
        expanded=pd.concat([X,*additions],axis=1)
        # Existing physical construction strips plant indicators before adding
        # the fitted indicator set. All new features are target-free and local.
        return super().matrix(expanded, np.asarray(plants), fitting)
