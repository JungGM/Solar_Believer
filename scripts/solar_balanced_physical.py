"""Topic experts retaining essential radiation, geometry and plant-state inputs."""
import numpy as np

from scripts.solar_physical_experts import PhysicalDirectExpert


class BalancedPhysicalDirectExpert(PhysicalDirectExpert):
    """A specialist adds its topic rather than losing essential PV predictors."""
    def matrix(self, X, plants, fitting=False):
        out = X.copy(deep=False)
        topic = self.spec.get("topic", "all")
        token = "spread" if topic == "disagreement" else topic
        essentials = ["gfs1_shortwave_radiation", "gfs2_shortwave_radiation", "gfs1_cloud_cover",
            "jma1_cloud_cover", "solar_azimuth_sin", "solar_azimuth_cos",
            "state_history_same_hour_median_shape", "state_history_recent_mean_ratio",
            "state_history_recent_scale_ratio", "state_history_coverage7",
            "state_history_coverage30", "state_history_zero_fraction7",
            "state_history_last_observation_age_days"]
        for column in essentials:
            out[f"baseline_{token}_{column}"] = X[column]
        scale = np.array([self.scales.get(p, 1.) for p in plants])
        out[f"baseline_{token}_history_scale_relative"] = X.history_raw_p99/scale
        return super().matrix(out, plants, fitting)
