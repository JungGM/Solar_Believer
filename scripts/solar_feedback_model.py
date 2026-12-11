"""Deployable feedback-driven final stack and stateless context construction."""
import numpy as np
import pandas as pd

from scripts.solar_context_ensemble import PhysicalEnsembleModel,align_model_features
from scripts.solar_final_data import enrich
from scripts.solar_patch_transformer import CONTEXT_COLUMNS,ForecastBank,PatchSolarExpert,static_frame


def apply_history_ceiling(values,X,ratio):
    if ratio is None:
        return values
    history=X.history_raw_p99.to_numpy()
    known=np.isfinite(history)&(history>0)
    return np.where(known,np.minimum(values,history*ratio),values)


def bank_for_frame(bank,frame):
    hours=pd.to_datetime(frame.target_end,utc=True).astype("int64").to_numpy()//3600000000000
    if hours.min()-23>=bank.first_hour and hours.max()<=bank.last_hour and set(frame.location_id)<=set(bank.locations):
        return bank
    from scripts.postgres_store import connect_postgres
    first=frame.target_end.min()-pd.Timedelta(hours=24)
    last=frame.target_end.max()
    chunks=[]
    with connect_postgres() as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET statement_timeout='2min'")
        for model in ("jma","gfs"):
            for lead in (1,2):
                columns=[c for c in CONTEXT_COLUMNS if c.startswith(f"{model}{lead}_")]
                expr=",".join("(variables->>'"+c.split("_",1)[1]+"')::real AS "+c for c in columns)
                rows=conn.execute("SELECT DISTINCT ON (location_id,target_at) location_id,target_at,reference_at,"+expr+
                    " FROM api_weather_hourly WHERE model=%s AND mode='historical_fixed_lead' AND lead_days=%s "
                    "AND target_at>%s AND target_at<=%s AND location_id=ANY(%s) "
                    "ORDER BY location_id,target_at,received_at,request_id",(
                        "jma_gsm" if model=="jma" else "gfs_global",lead,first.to_pydatetime(),last.to_pydatetime(),
                        frame.location_id.unique().tolist())).fetchall()
                block=pd.DataFrame(rows,columns=["location_id","target_end","reference_at"]+columns)
                block.target_end=pd.to_datetime(block.target_end,utc=True)
                reference=pd.to_datetime(block.reference_at,utc=True)
                if not ((block.target_end-reference)==pd.Timedelta(days=lead)).all():
                    raise ValueError("Invalid weather context reference")
                chunks.append(block.drop(columns="reference_at"))
    result=chunks[0]
    for block in chunks[1:]:
        result=result.merge(block,on=["location_id","target_end"],how="outer",validate="one_to_one")
    if result.empty:
        raise ValueError("No archived weather context for this forecast period")
    return ForecastBank(result)


class FeedbackFinalModel(PhysicalEnsembleModel):
    """Base predictions have the same raw unit; LAD weights are nonnegative."""
    def __init__(self,*args,bank,**kwargs):
        super().__init__(*args,**kwargs)
        self.bank=bank
        for expert in self.experts:
            if isinstance(expert,PatchSolarExpert):
                expert.bank=bank

    def predict(self,frame,history=None):
        from scripts.solar_history_models import load_recorded_history,add_history
        from scripts.solar_multinwp_data import multi_features
        if history is None:
            history=load_recorded_history(frame)
        if history.empty:
            raise ValueError("Past generation history is required")
        if set(frame.scope_id)&set(self.excluded):
            raise ValueError("Excluded source-quality plant")
        known=set().union(*(set(e.scales) for e in self.experts))
        if set(frame.scope_id)-known:
            raise ValueError("Plant not fitted in final model")
        weather=multi_features(frame)
        X=align_model_features(add_history(frame,weather,history),self.feature_names)
        X=enrich(frame,X,history)
        plants=frame.scope_id.to_numpy()
        bank=bank_for_frame(self.bank,frame) if any(isinstance(e,PatchSolarExpert) for e in self.experts) else self.bank
        regional_contexts={}
        predictions=[]
        for expert in self.experts:
            if isinstance(expert,PatchSolarExpert):
                predictions.append(expert.predict(X,plants,bank=bank))
                continue
            if hasattr(expert,"regional_context"):
                from copy import copy
                original=expert.regional_context
                future_hours=24 if getattr(expert,"spec",{}).get("future48_context") else 0
                key=(getattr(original,"source_bank_sha256",id(original)),future_hours,
                    getattr(original,'weather_quality_policy',None))
                if key not in regional_contexts:
                    regional_contexts[key]=original.for_frame(frame,future_hours=24) if future_hours else original.for_frame(frame)
                if regional_contexts[key] is not original:
                    expert=copy(expert)
                    expert.regional_context=regional_contexts[key]
            predictions.append(expert.predict(static_frame(X),plants))
        P=np.column_stack(predictions)
        weights=self.tables.weights(plants,X,self.mode,self.shrink)
        before_ceiling=np.maximum((P*weights).sum(axis=1),0.)
        values=apply_history_ceiling(before_ceiling,X,getattr(self,"ceiling_ratio",None))
        values[X.solar_elevation.to_numpy() < -6]=0.
        out=frame[["scope_id","target_start"]].reset_index(drop=True)
        out["prediction_raw"],out["model_version"],out["additive_correction_raw"]=values,self.version,0.
        out["pre_ceiling_prediction_raw"]=before_ceiling
        out["history_ceiling_applied"]=values<before_ceiling
        return out,pd.DataFrame(weights,columns=self.names)
