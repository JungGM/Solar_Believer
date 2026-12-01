"""Deployable, interpretable LAD weight tables using existing full-history experts."""
import numpy as np
import pandas as pd


def forecast_cloud_bins(X):
    cloud = X.gfs1_cloud_cover.fillna(X.jma1_cloud_cover).to_numpy()
    return np.where(np.isfinite(cloud),np.digitize(cloud,[30,70]),3)


class WapeTableStack:
    weight_method = "constrained_lad"
    correction = False
    correction_strength = 0.
    cancellation_strength = 0.
    anchor_strength = 0.
    anchor_index = 0
    temperature = None
    depth = 0

    def __init__(self,names,tables,mode,shrink,scales,window_days=None):
        self.names,self.tables,self.mode,self.shrink = list(names),tables,mode,shrink
        self.window_days = window_days
        positive = [s for s in scales.values() if s>0]
        self.fallback_scale = float(np.median(positive)) if positive else 1.
        self.scales = {p:s if s>0 else self.fallback_scale for p,s in scales.items()}
        self.zero_only_plants = set()
        self.gates,self.signed_gates = [],[]

    def design(self,P,X):
        out = pd.DataFrame({"forecast_cloud_bin":forecast_cloud_bins(X)})
        out.attrs["source_features"] = ["scope_id","gfs1_cloud_cover with jma1_cloud_cover fallback"]
        return out

    def signals(self,P,X,plants,unit_scales=None):
        return None

    def weights(self,P,X,plants,signals=None,unit_scales=None):
        return self.tables.effective_weights(plants,forecast_cloud_bins(X),self.mode,self.shrink)

    def predict(self,P,X,plants,signals=None,weights=None,unit_scales=None):
        weights = self.weights(P,X,plants) if weights is None else weights
        return np.maximum(np.sum(P*weights,axis=1),0.)

    def contributions(self,P,X,plants,signals=None,unit_scales=None):
        return self.weights(P,X,plants),np.zeros(len(P))

    def weight_manifest(self):
        return dict(method=self.weight_method,mode=self.mode,shrink=self.shrink,window_days=self.window_days,
            global_weights=dict(zip(self.names,map(float,self.tables.global_weights))),
            conditional_tables={key:dict(rows=count,weights=dict(zip(self.names,map(float,w))))
                for key,(w,count) in self.tables.tables.get(self.mode,{}).items()},
            effective_weight_equation="N/(N+shrink)*local_weights + shrink/(N+shrink)*global_weights; unseen groups use global weights",
            final_meta_full_row_refinement=getattr(self.tables,"full_refinement",{}))


class MonthlyCVTableStack(WapeTableStack):
    """Evaluation-only wrapper; calendar month is a known target-time feature."""
    def __init__(self,names,by_month,mode,shrink,scales,window_days):
        super().__init__(names,next(iter(by_month.values())),mode,shrink,scales,window_days)
        self.by_month = by_month

    def weights(self,P,X,plants,signals=None,unit_scales=None):
        month = X.forecast_month.to_numpy(dtype=int)
        cloud = forecast_cloud_bins(X)
        plants = np.asarray(plants)
        result = np.empty((len(P),len(self.names)))
        for m in set(month):
            if m not in self.by_month:
                raise ValueError("Missing causal monthly CV weight table")
            rows = np.flatnonzero(month==m)
            result[rows] = self.by_month[m].effective_weights(plants[rows],cloud[rows],self.mode,self.shrink)
        return result
