"""Download public input data: electricity prices and generation (SMARD), weather (NOAA, ERA5), technology costs."""
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from config import COSTS_URL, HOURS, INPUT, LAT, LON, PRICE_SHIFT_DAYS

SMARD = "https://www.smard.de/app/chart_data/{id}/{region}/{tail}"
GENERATION = {"lignite": 1223, "hard_coal": 4069, "gas": 4071, "other_fossil": 1227, "wind_offshore": 1225, "wind_onshore": 4067,
              "solar": 4068, "hydro": 1226, "biomass": 4066, "other_renewable": 1228}
# direct emissions per kWh of electricity, only used for the hourly shape (the average is scaled to the official figure)
EMISSIONS = {"lignite": 1.10, "hard_coal": 0.85, "gas": 0.40, "other_fossil": 0.80}


def smard(series, region, start, end):
    """Hourly values of one SMARD series. SMARD stores one file per week."""
    get = lambda tail: json.load(urllib.request.urlopen(SMARD.format(id=series, region=region, tail=tail), timeout=60))
    weeks = pd.Series(get("index_hour.json")["timestamps"])
    times = pd.to_datetime(weeks, unit="ms", utc=True)
    weeks = weeks[(times > start - pd.Timedelta(days=8)) & (times <= end)]
    with ThreadPoolExecutor(6) as pool:
        files = pool.map(lambda w: get(f"{series}_{region}_hour_{w}.json")["series"], weeks)
    s = pd.Series(dict(row for f in files for row in f), dtype=float)
    s.index = pd.to_datetime(s.index, unit="ms", utc=True)
    return s[~s.index.duplicated()].sort_index()


def electricity():
    shift = pd.Timedelta(days=PRICE_SHIFT_DAYS)  # whole weeks, so weekdays still match
    want = HOURS + shift
    out = pd.DataFrame(index=want)
    out["price_eur_mwh"] = smard(4169, "DE", want[0], want[-1])
    gen = pd.DataFrame({k: smard(i, "DE", want[0], want[-1]) for k, i in GENERATION.items()}).reindex(want)
    print("missing hours", out.price_eur_mwh.isna().sum(), gen.isna().sum().to_dict())
    gen = gen.interpolate(limit=6)
    out["co2_shape_kg_kwh"] = sum(gen[k] * f for k, f in EMISSIONS.items()) / gen.sum(axis=1)
    out["price_eur_mwh"] = out.price_eur_mwh.interpolate(limit=6)
    out["price_2022_23_eur_mwh"] = smard(4169, "DE", HOURS[0], HOURS[-1]).reindex(HOURS).interpolate(limit=6).values
    out.insert(0, "source_time_utc", want)
    out.index = HOURS
    return out


def noaa_temperature(years):
    """Hourly air temperature at Hamburg airport (NOAA Integrated Surface Database, station 10147)."""
    url = "https://noaa-global-hourly-pds.s3.amazonaws.com/{}/10147099999.csv"
    w = pd.concat([pd.read_csv(url.format(y), usecols=["DATE", "TMP"]) for y in years])
    t = w.TMP.str[:5].astype(float) / 10
    ok = (t < 90) & w.TMP.str[6].isin(list("01459"))
    t.index = pd.to_datetime(w.DATE, utc=True)
    return t[ok.values].resample("h").mean().interpolate(limit=24)


def era5(variable, hours):
    """Hourly ERA5 values near Hamburg. Radiation is the mean of the hour before the time stamp (W/m2).

    Read from the ERA5 copy in the Open-Meteo bucket on AWS, which needs no account.
    """
    import s3fs
    from omfiles import OmFileReader
    bucket = s3fs.S3FileSystem(anon=True, client_kwargs={"region_name": "us-west-2"})
    size = 504
    hour = lambda t: int(t.timestamp() // 3600)
    i, j = round((LAT + 90) / 0.25), round((LON + 180) / 0.25)

    def read(c):
        path = f"openmeteo/data/copernicus_era5/{variable}/chunk_{c}.om"
        with OmFileReader.from_fsspec(bucket, path) as r:
            v = np.asarray(r[i, j, :]).ravel()
        return pd.Series(v, index=pd.date_range(pd.Timestamp(c * size * 3600, unit="s", tz="UTC"), periods=len(v), freq="h"))

    with ThreadPoolExecutor(6) as pool:
        return pd.concat(pool.map(read, range(hour(hours[0]) // size, (hour(hours[-1]) + 1) // size + 1)))


def solar_yield(hours, ghi, temp):
    """kWh per kWp and hour for a roof facing south at 30 degrees, with 14% system losses."""
    import pvlib
    mid = hours + pd.Timedelta(minutes=30)
    sun = pvlib.solarposition.get_solarposition(mid, LAT, LON)
    ghi = ghi.reindex(hours + pd.Timedelta(hours=1)).set_axis(mid).clip(lower=0)  # mean of the hour that starts at each time stamp
    split = pvlib.irradiance.erbs(ghi, sun.zenith, mid)
    plane = pvlib.irradiance.get_total_irradiance(30, 180, sun.apparent_zenith, sun.azimuth, split.dni, ghi, split.dhi)
    g = plane.poa_global.fillna(0)
    cell = pvlib.temperature.faiman(g, temp.reindex(hours).values, 2)
    return (g / 1000 * (1 - 0.004 * (cell - 25)) * 0.86).clip(lower=0).set_axis(HOURS)


if __name__ == "__main__":
    e = electricity()
    temp = noaa_temperature([2022, 2023])
    e["outdoor_temp_c"] = temp.reindex(HOURS)
    # solar output comes from the same days as the prices, because sunny hours push the price down
    price_hours = HOURS + pd.Timedelta(days=PRICE_SHIFT_DAYS)
    e["pv_kwh_per_kwp"] = solar_yield(price_hours, era5("shortwave_radiation", price_hours), era5("temperature_2m", price_hours))
    e["pv_2022_23_kwh_per_kwp"] = solar_yield(HOURS, era5("shortwave_radiation", HOURS), temp)
    # a cold winter for the stress test: the same calendar weeks of 2009/10
    cold = noaa_temperature([2009, 2010])
    e["cold_winter_temp_c"] = cold.reindex(HOURS - pd.Timedelta(days=13 * 364 + 14)).values
    assert not e.isna().any().any(), e.isna().sum()
    e.round({c: 4 for c in e.columns.drop("source_time_utc")}).rename_axis("time_utc").to_csv(INPUT / "hourly_inputs.csv")
    pd.read_csv(COSTS_URL).to_csv(INPUT / "technology_costs_2025.csv", index=False)
    print(e.describe().T.round(2).to_string(), "\nPV kWh per kWp:", round(e.pv_kwh_per_kwp.sum()), round(e.pv_2022_23_kwh_per_kwp.sum()),
          "\nvalue of solar power on the exchange, EUR/MWh:", round((e.pv_kwh_per_kwp * e.price_eur_mwh).sum() / e.pv_kwh_per_kwp.sum(), 1))
