import pandas as pd
import pytest
from scripts.solar_common_comparison import score_saved_predictions


def test_common_cohort_scores_saved_predictions_without_mutating_truth(tmp_path):
    times=pd.date_range("2026-01-01",periods=3,freq="h",tz="UTC")
    old=pd.DataFrame(dict(scope_id=["bad","good","good"],target_start=times,
        generation_raw=[100.,10.,20.],Ver1_1=[1000.,8.,22.]))
    path=tmp_path/"old.parquet";old.to_parquet(path)
    reference=old.iloc[1:].assign(evaluation_eligible=True)
    result=score_saved_predictions(path,reference)["Ver1_1"]
    assert result["macro_plant_wape_pct"]==pytest.approx(100*4/30)
    assert result["defined_wape_plants"]==1
    reference=reference.copy();reference.loc[reference.index[0],"generation_raw"]=11.
    with pytest.raises(AssertionError):
        score_saved_predictions(path,reference)


def test_missing_common_target_is_not_filled_with_zero(tmp_path):
    f=pd.DataFrame(dict(scope_id=["P"],target_start=pd.to_datetime(["2026-01-01"],utc=True),
        generation_raw=[1.],Ver1_1=[1.],evaluation_eligible=[True]))
    path=tmp_path/"old.parquet";f.iloc[:0].to_parquet(path)
    with pytest.raises(ValueError,match="cover every common target"):
        score_saved_predictions(path,f)
