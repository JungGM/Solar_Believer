"""Fresh physics specialists, including causal adaptive output normalization."""
import numpy as np

from scripts.solar_physical_experts import PhysicalDirectExpert
from scripts.solar_v11_features import new_physics_features


class Ver11PhysicsExpert(PhysicalDirectExpert):
    def factor(self, X):
        response = self.spec.get("response", "raw")
        if response not in {"adaptive", "adaptive_clear_ratio"}:
            return super().factor(X)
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
        extra = new_physics_features(X)
        theme = self.spec.get("engineering_theme", "all")
        terms = {"orientation": ("poa_", "radiation_closure"),
                 "cooling": ("cell_temperature", "thermal_", "efficiency", "best_temperature", "best_wind"),
                 "cloud_layers": ("layer_", "cloud_sensitivity", "direct_diffuse", "best_cloud"),
                 "all": ("v11_",)}[theme]
        expanded = X.copy(deep=False)
        for column in extra:
            if any(term in column for term in terms):
                expanded[column] = extra[column].to_numpy()
        # Existing physical construction strips plant indicators before adding
        # the fitted indicator set. All new features are target-free and local.
        return super().matrix(expanded, np.asarray(plants), fitting)
