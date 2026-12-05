"""Individually configured XGBoost/CatBoost/forest/histogram solar regressors."""
import numpy as np
import pandas as pd

from scripts.solar_compact_expert import CompactPhysicalExpert
from scripts.solar_physical_experts import PhysicalDirectExpert
from scripts.solar_patch_transformer import static_frame


class DiverseSolarExpert(CompactPhysicalExpert):
    def matrix(self,X,plants,fitting=False):
        if self.spec["family"]=="catboost":
            return PhysicalDirectExpert.matrix(self,static_frame(X),plants,fitting)
        return super().matrix(X,plants,fitting)

    def fit(self,X,y,plants,times):
        from scripts.solar_macro_models import plant_balanced_indices
        plants,y=np.asarray(plants),np.asarray(y,dtype=float)
        dates=pd.DatetimeIndex(pd.to_datetime(times,utc=True))
        labels=pd.DataFrame(dict(p=plants,y=y))
        self.scales=labels.loc[labels.y>0].groupby("p").y.quantile(.99).to_dict()
        self.scales={p:self.scales.get(p,1.) for p in set(plants)}
        self.zero_only=set(labels.groupby("p").y.sum().loc[lambda v:v<=0].index)
        scale=np.array([self.scales[p] for p in plants])
        target=y/scale
        rows=plant_balanced_indices(np.arange(len(y)),plants,self.maximum_rows)
        age=(dates.max()-dates).total_seconds().to_numpy()/86400
        recency=np.exp2(-age/self.spec.get("half_life",365))
        totals=pd.Series((recency*target)[rows]).groupby(plants[rows]).sum().to_dict()
        weights=np.array([recency[r]/totals[p] if totals[p]>0 else 0. for r,p in zip(rows,plants[rows])])
        from scripts.solar_loss_reliability import plant_loss_reliability
        self.loss_reliability=plant_loss_reliability(plants,y,times)
        weights*=np.array([self.loss_reliability[p] for p in plants[rows]])
        weights/=max(weights.mean(),1e-12)
        matrix=self.matrix(X.iloc[rows],plants[rows],True)
        family=self.spec["family"]
        if family=="xgboost":
            from xgboost import XGBRegressor
            model=XGBRegressor(objective="reg:absoluteerror",n_estimators=600,max_depth=self.spec["depth"],
                learning_rate=.04,reg_lambda=10.,subsample=.85,colsample_bytree=.85,tree_method="hist",
                n_jobs=self.threads,random_state=20261205)
        elif family=="catboost":
            from catboost import CatBoostRegressor
            model=CatBoostRegressor(loss_function="MAE",iterations=600,depth=self.spec["depth"],learning_rate=.04,
                l2_leaf_reg=10.,cat_features=["plant"],thread_count=self.threads,verbose=False,
                allow_writing_files=False,random_seed=20261205)
        elif family=="hist_gradient_boosting":
            from sklearn.ensemble import HistGradientBoostingRegressor
            model=HistGradientBoostingRegressor(loss=self.spec.get("loss","absolute_error"),max_iter=300,learning_rate=.05,
                max_leaf_nodes=self.spec["leaves"],l2_regularization=self.spec.get("reg_lambda",10.),
                early_stopping=False,random_state=20261205)
        else:
            from sklearn.ensemble import ExtraTreesRegressor,RandomForestRegressor
            cls=ExtraTreesRegressor if family=="extra_trees" else RandomForestRegressor
            model=cls(n_estimators=100,max_depth=self.spec["depth"],min_samples_leaf=50,
                max_features="sqrt",n_jobs=self.threads,random_state=20261205)
        self.imputer=None
        if family in {"extra_trees","random_forest"}:
            from sklearn.impute import SimpleImputer
            self.imputer=SimpleImputer(strategy="median",add_indicator=True)
            matrix=self.imputer.fit_transform(matrix)
        model.fit(matrix,target[rows],sample_weight=weights)
        self.model=model
        self.training_rows,self.fitted_rows=len(y),len(rows)
        self.training_start,self.training_end=str(dates.min()),str(dates.max())
        return self

    def predict(self,X,plants):
        plants=np.asarray(plants)
        matrix=self.matrix(X,plants)
        if self.imputer is not None:
            matrix=self.imputer.transform(matrix)
        values=self.model.predict(matrix)*np.array([self.scales.get(p,0.) for p in plants])
        values=np.maximum(values,0.)
        values[X.solar_elevation.to_numpy() < -6]=0.
        values[np.isin(plants,list(self.zero_only))]=0.
        return values.astype("float32")
