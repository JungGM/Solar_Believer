"""New direct tree models using an explicit reduced physical feature set."""
import numpy as np

from scripts.solar_patch_transformer import compact_columns, static_frame
from scripts.solar_physical_experts import PhysicalDirectExpert, physical_features


class CompactPhysicalExpert(PhysicalDirectExpert):
    def matrix(self,X,plants,fitting=False):
        scales=np.array([self.scales.get(p,1.) for p in plants])
        out=physical_features(static_frame(X),scales)
        if self.spec.get("features","compact")=="compact":
            selected=compact_columns(out)
            selected += [c for c in ("history_scale_relative","solar_azimuth_sin","solar_azimuth_cos")
                if c in out and c not in selected]
            out=out[selected]
        if fitting:
            self.fitted_plants=sorted(set(plants))
        for plant in self.fitted_plants:
            out[f"plant_{plant}"]=(plants==plant).astype("float32")
        if fitting:
            self.columns=[c for c in out if out[c].notna().any() and out[c].nunique(dropna=False)>1]
        return out.reindex(columns=self.columns).to_numpy(dtype="float32")
