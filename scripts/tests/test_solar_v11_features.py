import numpy as np
import pandas as pd
import pvlib

from scripts.solar_v11_features import new_physics_features,known_calendar_features


def inputs():
    X = pd.DataFrame(dict(solar_elevation=[15., 35., 60., -10.],
        solar_azimuth_sin=np.sin(np.radians([90., 180., 270., 10.])),
        solar_azimuth_cos=np.cos(np.radians([90., 180., 270., 10.])), clear_ghi=[300., 600., 800., 0.]))
    for lead in (1, 2):
        for field, value in dict(shortwave_radiation=500., diffuse_radiation=100.,
            direct_normal_irradiance=600., temperature_2m=20., wind_speed_10m=3.).items():
            X[f"gfs{lead}_"+field] = value
        for model in ("gfs", "jma"):
            for layer in ("low", "mid", "high"):
                X[f"{model}{lead}_cloud_cover_{layer}"] = 30.
    return X


def test_hypothetical_plane_features_match_pvlib_and_retain_missing_forecasts():
    X = inputs()
    actual = new_physics_features(X)
    expected = pvlib.irradiance.get_total_irradiance(20., 180., 90-X.solar_elevation,
        np.array([90., 180., 270., 10.]), X.gfs1_direct_normal_irradiance,
        X.gfs1_shortwave_radiation, X.gfs1_diffuse_radiation, albedo=.2)["poa_global"]
    np.testing.assert_allclose(actual.gfs1_v11_poa_south20.iloc[:3], expected.iloc[:3]/1000, rtol=1e-6)
    expected_temperature = pvlib.temperature.faiman(X.gfs1_shortwave_radiation,
        X.gfs1_temperature_2m, X.gfs1_wind_speed_10m)
    np.testing.assert_allclose(actual.gfs1_v11_cell_temperature_wind, expected_temperature, rtol=1e-6)
    X.loc[1, "gfs1_direct_normal_irradiance"] = np.nan
    X.loc[2, "gfs1_direct_normal_irradiance"] = np.nan
    X.loc[2, "gfs2_direct_normal_irradiance"] = np.nan
    missing = new_physics_features(X)
    assert np.isnan(missing.loc[1, "gfs1_v11_poa_south20"])
    assert np.isnan(missing.loc[3, "gfs1_v11_poa_south20"])
    assert missing.loc[1,"gfs_v11_best_direct_normal_irradiance"]==600.
    assert missing.loc[1,"gfs_v11_best_direct_normal_irradiance_uses48h"]==1.
    assert np.isnan(missing.loc[2,"gfs_v11_best_direct_normal_irradiance"])
    assert np.isnan(missing.loc[2,"gfs_v11_best_direct_normal_irradiance_uses48h"])
    pd.testing.assert_frame_equal(missing.iloc[[1, 3]], new_physics_features(X.iloc[[1, 3]]))


def test_more_wind_reduces_temperature_proxy_and_no_labels_are_consumed():
    X = inputs()
    baseline = new_physics_features(X)
    X["gfs1_wind_speed_10m"] = 10.
    X["generation_raw"] = 1e20
    result = new_physics_features(X)
    assert (result.gfs1_v11_cell_temperature_wind < baseline.gfs1_v11_cell_temperature_wind).all()
    X["generation_raw"] = -9999.
    pd.testing.assert_frame_equal(result, new_physics_features(X))


def test_known_weekday_recovery_handles_leap_year_wrap_without_labels():
    dates=pd.DatetimeIndex(["2024-01-01","2024-02-29","2024-03-02","2024-12-31","2025-01-01","2026-12-31"])
    X=pd.DataFrame(dict(year=dates.year,year_day_sin=np.sin(2*np.pi*dates.dayofyear/365.2425),
        year_day_cos=np.cos(2*np.pi*dates.dayofyear/365.2425))).astype("float32")
    result=known_calendar_features(X)
    np.testing.assert_allclose(result.calendar_weekday_sin,np.sin(2*np.pi*dates.dayofweek/7),atol=1e-6)
    np.testing.assert_allclose(result.calendar_weekday_cos,np.cos(2*np.pi*dates.dayofweek/7),atol=1e-6)
    np.testing.assert_array_equal(result.calendar_weekend,dates.dayofweek>=5)
