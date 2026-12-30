"""Solve all scenarios for both substations and save the results. Takes about 20 minutes on 4 cores.

Finished scenarios are kept in data/results/cache, so a stopped run continues where it left off.
Delete that folder after changing the model or its inputs.
"""
import json
import multiprocessing as mp
import sys

import pandas as pd

from config import RESULTS
from model import Assumptions, load_inputs, solve

CACHE = RESULTS / "cache"
CO2_PRICES = [65, 100, 150, 200, 300]
ELECTRICITY = [0.6, 0.8, 1.0, 1.2, 1.4]
GAS_ONLY = dict(heat_pump=False, electric_heater=False, storage=False, pv=False)
SAVE_HOURLY = ["gas_only", "cheapest", "no_gas", "cold_fixed", "cold_fixed_no_gas"]

NAMED = {  # name: (changed assumptions, name of the scenario whose sizes are kept)
    "gas_only": (GAS_ONLY, None),
    "cheapest": ({}, None),
    "no_gas": (dict(gas=False), None),
    "no_storage": (dict(storage=False), None),
    "no_solar": (dict(pv=False), None),
    "low_flow_temp": (dict(flow_temp=60.0), None),
    "grant": (dict(heat_pump_cost_factor=0.6), None),
    "heat_pump_expensive": (dict(heat_pump_cost_factor=1.5), None),
    "gas_cheap": (dict(gas_price=0.0863 * 0.75), None),
    "gas_expensive": (dict(gas_price=0.0863 * 1.25), None),
    "same_weather_prices": (dict(price_column="price_same_weather_eur_mwh", solar_column="pv_2022_23_kwh_per_kwp"), None),
    "cold_winter": (dict(cold_winter=True), None),
    "cold_gas_only": (dict(cold_winter=True, **GAS_ONLY), None),
    "cold_fixed": (dict(cold_winter=True), "cheapest"),
    "cold_fixed_no_gas": (dict(cold_winter=True, gas=False), "no_gas"),
}
SCENARIOS = dict(NAMED)
SCENARIOS |= {f"grid_{c}_{e}": (dict(co2_price=float(c), electricity_factor=e), None)
              for c in CO2_PRICES for e in ELECTRICITY if (c, e) != (65, 1.0)}
SCENARIOS |= {f"nogas_65_{e}": (dict(gas=False, electricity_factor=e), None) for e in ELECTRICITY if e != 1.0}
SCENARIOS |= {f"clean_{w}": (dict(co2_weight=w), None) for w in (0.1, 0.2, 0.4, 1.0, 5.0)}


def job(args):
    s, name = args
    file = CACHE / f"{s}_{name}.json"
    if file.exists():
        return
    changes, base = SCENARIOS[name]
    sizes = json.loads((CACHE / f"{s}_{base}.json").read_text())["sizes"] if base else None
    summary, hourly = solve(load_inputs(s), Assumptions(**changes), sizes)
    if name in SAVE_HOURLY:
        hourly.round(3).to_parquet(CACHE / f"{s}_{name}.parquet")
    file.write_text(json.dumps(summary, default=float))
    print(s, name, round(summary["cost_per_mwh"], 1), flush=True)


def collect():
    rows, hourly = [], []
    for s in (1, 2):
        for name in SCENARIOS:
            r = json.loads((CACHE / f"{s}_{name}.json").read_text())
            r.pop("sizes")
            c, e = (name.split("_")[1:] if name.startswith(("grid_", "nogas_")) else (65, 1.0))
            rows.append({"substation_id": s, "scenario": name, "co2_price": float(c), "electricity_factor": float(e), **r})
            if name in SAVE_HOURLY:
                h = pd.read_parquet(CACHE / f"{s}_{name}.parquet").rename_axis("time_utc").reset_index()
                hourly.append(h.assign(substation_id=s, scenario=name))
    pd.DataFrame(rows).round(3).to_csv(RESULTS / "scenarios.csv", index=False)
    h = pd.concat(hourly)
    h[h.select_dtypes("float").columns] = h.select_dtypes("float").astype("float32")
    h.to_parquet(RESULTS / "hourly.parquet", index=False)


if __name__ == "__main__":
    CACHE.mkdir(parents=True, exist_ok=True)
    jobs = [(s, n) for n in SCENARIOS for s in (1, 2)]
    first, second = [j for j in jobs if not SCENARIOS[j[1]][1]], [j for j in jobs if SCENARIOS[j[1]][1]]
    with mp.get_context("spawn").Pool(int(sys.argv[1]) if len(sys.argv) > 1 else mp.cpu_count()) as pool:
        for batch in (first, second):  # the second batch needs the sizes from the first
            list(pool.imap_unordered(job, batch, chunksize=1))
    collect()
