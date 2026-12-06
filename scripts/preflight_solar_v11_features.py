"""Stream every approved feature row before Ver11; fit no model, read no labels."""
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from scripts.solar_dataset import save_json
from scripts.solar_final_data import ROOT,REPORT,read
from scripts.solar_regional_forecasts import FrozenRegionalForecasts,known_target_end_hours
from scripts.solar_v11_features import new_physics_features,known_calendar_features
from scripts.solar_weather_quality import BOUNDS,clean_weather_frame,POLICY


def main():
    context=FrozenRegionalForecasts.from_frozen_root(ROOT).with_weather_quality()
    hours=pq.ParquetFile(ROOT/'power_context.parquet').iter_batches(batch_size=32768,columns=['context_hour'])
    counts={};rows=0;outside={};bad_calendar=0
    def update(prefix,block):
        for name in block:
            values=block[name].to_numpy(dtype=float);finite=np.isfinite(values)
            entry=counts.setdefault(prefix+name,dict(finite=0,missing=0,infinite=0,minimum=None,maximum=None))
            entry['finite']+=int(finite.sum());entry['missing']+=int(np.isnan(values).sum())
            entry['infinite']+=int(np.isinf(values).sum())
            if finite.any():
                lo,hi=float(values[finite].min()),float(values[finite].max())
                entry['minimum']=lo if entry['minimum'] is None else min(entry['minimum'],lo)
                entry['maximum']=hi if entry['maximum'] is None else max(entry['maximum'],hi)
    for batch in pq.ParquetFile(ROOT/'features.parquet').iter_batches(batch_size=32768):
        X=batch.to_pandas(); expected=next(hours).column(0).to_numpy()
        np.testing.assert_array_equal(known_target_end_hours(X),expected)
        calendar=known_calendar_features(X)
        start=pd.to_datetime(expected-1,unit='h',utc=True).tz_convert('Asia/Seoul')
        bad_calendar+=int((calendar.calendar_weekend.to_numpy()!=(start.dayofweek>=5)).sum())
        raw=[]
        for name in X:
            parts=name.split('_',1)
            if len(parts)!=2 or parts[0] not in ('jma1','jma2','gfs1','gfs2') or parts[1] not in BOUNDS:
                continue
            raw.append(name);lo,hi=BOUNDS[parts[1]];value=X[name].to_numpy()
            outside[name]=outside.get(name,0)+int((np.isfinite(value)&((value<lo)|(value>hi))).sum())
        clean=clean_weather_frame(X)
        update('raw/',X[raw]);update('cleaned/',clean[raw+[c for c in clean if c.startswith('forecast_qc_')]])
        update('physics/',new_physics_features(clean));update('calendar/',calendar)
        for radius in (75,150):
            update(f'regional{radius}/',context.features(clean,radius))
        update('known48/',context.future48_features(clean))
        rows+=len(X)
    ready=read(ROOT/'data_ready.json')
    if rows!=ready['rows'] or bad_calendar or any(v['infinite'] for v in counts.values()):
        raise ValueError('Full-row feature preflight failed')
    if next(hours,None) is not None:
        raise ValueError('Unexpected extra context rows')
    save_json(REPORT/'ver11_feature_preflight.json',dict(rows_checked=rows,
        snapshot_sha256=ready['snapshot_sha256'],frozen_weather_sha256=context.source_bank_sha256,
        model_training_started=False,generation_labels_read=False,known_time_and_weekend_match=True,
        maximum_batch_rows=32768,raw_broad_range_flags={k:v for k,v in outside.items() if v},
        raw_broad_range_bounds=BOUNDS,feature_statistics=counts,
        new_ver11_feature_weather_quality_policy=POLICY,raw_snapshot_changed=False,
        historical_actual_delivery_certified=False))
    print(dict(stage='ver11_feature_preflight',rows=rows,columns_checked=len(counts),
        raw_broad_range_flags={k:v for k,v in outside.items() if v},models_fitted=0),flush=True)


if __name__=='__main__':
    main()
