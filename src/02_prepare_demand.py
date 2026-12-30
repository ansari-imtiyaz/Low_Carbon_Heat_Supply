"""Hourly heat demand per substation from the forecasting project, plus the demand in a cold winter.

Usage: python src/02_prepare_demand.py path/to/substation_heat_hourly.csv
"""
import sys

import numpy as np
import pandas as pd

from config import HOURS, INPUT

raw = pd.read_csv(sys.argv[1], parse_dates=["timestamp_utc"])
x = pd.read_csv(INPUT / "hourly_inputs.csv", index_col=0, parse_dates=True)


def features(temp):
    """Hour of day, and how far it is below the heating limit now and over the last day."""
    t = pd.Series(temp.values, HOURS)
    local = HOURS.tz_convert("Europe/Berlin").hour
    hours = pd.get_dummies(pd.Series(local, HOURS), dtype=float)
    cold = np.maximum(17.5 - t.rolling(24, min_periods=1).mean(), 0)
    slope = hours.mul(cold, axis=0).add_prefix("cold_")  # each hour has its own temperature effect
    return pd.concat([hours, slope, np.maximum(17.5 - t, 0).rename("now")], axis=1).to_numpy()


for s in (1, 2):
    d = raw[raw.substation_id == s].set_index("timestamp_utc").tz_localize("UTC").reindex(HOURS)
    heat = d.heat_energy_kwh.interpolate(limit_direction="both")
    ok = (d.data_status == "measured").values
    A = features(x.outdoor_temp_c)
    coef = np.linalg.lstsq(A[ok], heat[ok], rcond=None)[0]
    fit = pd.Series(A @ coef, HOURS)
    r2 = 1 - ((heat - fit)[ok] ** 2).sum() / ((heat[ok] - heat[ok].mean()) ** 2).sum()
    # keep the measured pattern and add only the difference caused by the colder weather
    cold = (heat + features(x.cold_winter_temp_c) @ coef - fit).clip(lower=0)
    out = pd.DataFrame({"heat_demand_kw": heat, "heat_cold_winter_kw": cold,
                        "flow_temp_c": d.supply_temp_c.interpolate(limit_direction="both"),
                        "measured": ok.astype(int)}).round(3)
    out.rename_axis("time_utc").to_csv(INPUT / f"heat_demand_substation_{s}.csv")
    print(f"Substation {s}: R2 {r2:.2f}, heat {heat.sum():,.0f} kWh, peak {heat.max():.0f} kW, "
          f"cold winter {cold.sum():,.0f} kWh, peak {cold.max():.0f} kW, flow {out.flow_temp_c.mean():.1f} C, "
          f"spread {(d.supply_temp_c - d.return_temp_c).mean():.1f} K, measured {ok.mean():.0%}")
