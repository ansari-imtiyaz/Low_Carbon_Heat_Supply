"""Hourly cost optimisation of the heat supply for one substation, built with PyPSA.

Units: kW, kWh, EUR, kg CO2. The model picks the size of every technology and runs it for 8,736 hours (52 weeks) with
perfect foresight, so that heat demand is met in every hour at the lowest total yearly cost.
"""
import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd
import pypsa

from config import HOURS, INPUT

pypsa.options.api.legacy_string_dtype = False
logging.getLogger("linopy").setLevel(logging.ERROR)
logging.getLogger("pypsa").setLevel(logging.ERROR)

HS_TO_HI = 1.109   # gas is billed on the gross calorific value (Hs), boiler efficiency refers to the net value (Hi)
YEARS = 364 / 365  # the model covers 52 weeks


@dataclass(frozen=True)
class Assumptions:
    # prices without VAT
    gas_price: float = 0.0863          # EUR/kWh Hs without CO2 price (BDEW 2026, apartment building)
    co2_price: float = 65.0            # EUR/t, German national CO2 price, upper end for 2026 and 2027
    grid_fees: float = 0.1298          # EUR/kWh on top of the exchange price (BDEW 2026, heat pump levy exemption)
    levies_not_heat_pump: float = 0.0139  # EUR/kWh, KWKG and offshore levies, which heat pumps do not pay
    electricity_factor: float = 1.0    # scales the full price of grid electricity
    grid_co2: float = 0.344            # kg/kWh, German electricity 2025 (UBA)
    price_column: str = "price_eur_mwh"
    solar_column: str = "pv_kwh_per_kwp"
    # technology
    discount_rate: float = 0.07        
    carnot_share: float = 0.45         # share of the ideal (Carnot) COP that a real heat pump reaches
    flow_temp: float | None = None     # None: measured supply temperature
    flow_change: float = 0.0           # degrees added to the measured supply temperature
    storage_eur_m3: float = 1500.0
    storage_spread_k: float = 30.0     # between supply and return, as measured
    storage_loss: float = 0.002        # share of the stored heat lost per hour
    heat_pump_cost_factor: float = 1.0
    pv_max_kw: float = 100.0
    # which technologies may be built
    gas: bool = True
    heat_pump: bool = True
    electric_heater: bool = True
    storage: bool = True
    pv: bool = True
    # other
    co2_weight: float = 0.0            # EUR/kg put on all emissions to find cleaner designs, not counted as a cost
    cold_winter: bool = False


def costs():
    c = pd.read_csv(INPUT / "technology_costs_2025.csv")
    return c.pivot_table(index="technology", columns="parameter", values="value")


def annuity(rate, years):
    return rate / (1 - (1 + rate) ** -years)


def load_inputs(substation):
    x = pd.read_csv(INPUT / "hourly_inputs.csv", index_col=0, parse_dates=True)
    h = pd.read_csv(INPUT / f"heat_demand_substation_{substation}.csv", index_col=0, parse_dates=True)
    x["price_same_weather_eur_mwh"] = x.price_2022_23_eur_mwh * x.price_eur_mwh.mean() / x.price_2022_23_eur_mwh.mean()
    return x.join(h)


def cop(flow, outdoor, carnot_share):
    """Coefficient of performance: heat delivered per kWh of electricity."""
    return carnot_share * (flow + 273.15) / np.maximum(flow - outdoor, 15)


def yearly_cost(c, tech, rate, lifetime=None, fom=None, investment=None):
    inv = c.loc[tech, "investment"] if investment is None else investment
    life = lifetime or c.loc[tech, "lifetime"]
    return inv * (annuity(rate, life) + (c.loc[tech, "FOM"] if fom is None else fom) / 100) * YEARS


def build(x, a: Assumptions, sizes=None):
    """sizes: fixed sizes from an earlier run. Then only the operation is optimised and unmet heat is allowed at a high cost."""
    c, r = costs(), a.discount_rate
    temp = x.cold_winter_temp_c if a.cold_winter else x.outdoor_temp_c
    demand = x.heat_cold_winter_kw if a.cold_winter else x.heat_demand_kw
    flow = x.flow_temp_c + a.flow_change if a.flow_temp is None else pd.Series(a.flow_temp, x.index)
    cops = cop(flow, temp, a.carnot_share)
    rated = cop(flow.mean(), 7, a.carnot_share)  # heat pumps are sized by heat output at 7 degrees outside
    spot = x[a.price_column] / 1000
    buy = (spot + a.grid_fees) * a.electricity_factor
    co2_kwh = x.co2_shape_kg_kwh / x.co2_shape_kg_kwh.mean() * a.grid_co2

    n = pypsa.Network()
    n.set_snapshots(x.index.tz_localize(None))
    S = lambda s: pd.Series(np.asarray(s, float), n.snapshots)
    n.add("Bus", ["electricity", "heat", "gas", "market", "solar", "co2"])
    n.add("Load", "heat demand", bus="heat", p_set=S(demand))
    n.add("Generator", "market supply", bus="market", p_nom=1e4, p_min_pu=-1)
    n.add("Generator", "gas supply", bus="gas", p_nom=1e4)
    n.add("Generator", "co2 to air", bus="co2", p_nom=1e4, p_min_pu=-1, p_max_pu=0, marginal_cost=-a.co2_weight)

    def size(name, cost):
        if sizes is None:
            return dict(p_nom_extendable=True, capital_cost=cost)
        return dict(p_nom=max(sizes.get(name, 0), 0), capital_cost=cost)

    n.add("Link", "grid import", bus0="market", bus1="electricity", bus2="co2", p_nom=1e4, marginal_cost=S(buy), efficiency2=S(co2_kwh))
    # only solar power can be sold, never electricity bought from the grid
    n.add("Link", "solar to site", bus0="solar", bus1="electricity", p_nom=1e4)
    n.add("Link", "grid export", bus0="solar", bus1="market", p_nom=1e4, marginal_cost=S(-spot))
    if a.gas:
        eff = c.loc["decentral gas boiler", "efficiency"]
        fuel = a.gas_price * HS_TO_HI + c.loc["gas", "CO2 intensity"] * a.co2_price / 1000
        n.add("Link", "gas boiler", bus0="gas", bus1="heat", bus2="co2", efficiency=eff, efficiency2=c.loc["gas", "CO2 intensity"],
              marginal_cost=fuel, **size("gas boiler", yearly_cost(c, "decentral gas boiler", r) * eff))
    if a.heat_pump:
        hp = "decentral air-sourced heat pump"
        inv = c.loc[hp, "investment"]
        cost = inv * a.heat_pump_cost_factor * annuity(r, c.loc[hp, "lifetime"]) + inv * c.loc[hp, "FOM"] / 100
        n.add("Link", "heat pump", bus0="electricity", bus1="heat", efficiency=S(cops), **size("heat pump", cost * YEARS * rated))
    if a.electric_heater:
        eff = c.loc["central resistive heater", "efficiency"]
        n.add("Link", "electric heater", bus0="electricity", bus1="heat", efficiency=eff, marginal_cost=a.levies_not_heat_pump,
              **size("electric heater", yearly_cost(c, "decentral resistive heater", r) * eff))
    if a.pv:
        n.add("Generator", "solar", bus="solar", p_max_pu=S(x[a.solar_column]), p_nom_max=a.pv_max_kw,
              **size("solar", yearly_cost(c, "solar-rooftop commercial", r)))
    if a.storage:
        kwh_m3 = 1.163 * a.storage_spread_k
        cost = yearly_cost(c, "decentral water tank storage", r, investment=a.storage_eur_m3 / kwh_m3)
        fixed = dict(e_nom_extendable=True) if sizes is None else dict(e_nom=sizes.get("storage", 0))
        n.add("Store", "storage", bus="heat", e_cyclic=True, standing_loss=a.storage_loss, capital_cost=cost, **fixed)
    if sizes is not None:
        n.add("Generator", "unmet heat", bus="heat", p_nom=1e4, marginal_cost=100)
    n.meta = {"rated_cop": float(rated), "kwh_m3": 1.163 * a.storage_spread_k}
    return n


def solve(x, a=Assumptions(), sizes=None):
    """Returns the yearly summary and the hourly table."""
    n = build(x, a, sizes)
    status, condition = n.optimize(solver_name="highs", solver_options={"output_flag": False, "solver": "ipm", "run_crossover": "off", "threads": 1},
                                   include_objective_constant=False, progress=False)
    if status != "ok":
        raise RuntimeError(f"{status} {condition}")
    return summarise(n, x, a, sizes)


def summarise(n, x, a, sizes=None):
    zero = pd.Series(0.0, n.snapshots)
    out = lambda k: -n.links_t.p1[k] if k in n.links.index else zero   # delivered
    inp = lambda k: n.links_t.p0[k] if k in n.links.index else zero    # used
    links = n.links.p_nom_opt
    demand = n.loads_t.p_set["heat demand"] if "heat demand" in n.loads_t.p_set else n.loads_t.p["heat demand"]
    pv = n.generators_t.p["solar"] if "solar" in n.generators.index else zero
    store = "storage" in n.stores.index
    h = pd.DataFrame({
        "heat_demand_kw": demand, "gas_boiler_kw": out("gas boiler"), "heat_pump_kw": out("heat pump"),
        "electric_heater_kw": out("electric heater"), "storage_kw": n.stores_t.p["storage"] if store else zero,
        "storage_level_kwh": n.stores_t.e["storage"] if store else zero, "solar_kw": pv, "grid_import_kw": inp("grid import"),
        "grid_export_kw": inp("grid export"), "heat_pump_electricity_kw": inp("heat pump"),
        "electric_heater_electricity_kw": inp("electric heater"),
        "unmet_heat_kw": n.generators_t.p["unmet heat"] if "unmet heat" in n.generators.index else zero})
    mc = n.get_switchable_as_dense("Link", "marginal_cost")
    run = lambda k: float((inp(k) * mc[k]).sum()) if k in n.links.index else 0.0
    cap = lambda k: float(links[k] * n.links.capital_cost[k]) if k in n.links.index else 0.0
    gas_kwh = float(inp("gas boiler").sum())
    co2_gas = gas_kwh * float(n.links.efficiency2["gas boiler"]) if a.gas else 0.0
    co2_grid = float((inp("grid import") * n.links_t.efficiency2["grid import"]).sum())
    co2_cost = co2_gas * a.co2_price / 1000
    parts = {
        "cost_gas_boiler": cap("gas boiler"), "cost_heat_pump": cap("heat pump"), "cost_electric_heater": cap("electric heater"),
        "cost_solar": float(n.generators.p_nom_opt["solar"] * n.generators.capital_cost["solar"]) if a.pv else 0.0,
        "cost_storage": float(n.stores.e_nom_opt["storage"] * n.stores.capital_cost["storage"]) if store else 0.0,
        "cost_gas_fuel": run("gas boiler") - co2_cost, "cost_co2": co2_cost,
        "cost_electricity": run("grid import") + run("electric heater"), "income_export": run("grid export")}
    heat = float(demand.sum())
    size = lambda k, f=1: float(links[k] * f) if k in n.links.index else 0.0
    s = {
        "size_gas_boiler_kw": size("gas boiler", n.links.efficiency.get("gas boiler", 1)),
        "size_heat_pump_kw": size("heat pump", n.meta["rated_cop"]),
        "size_electric_heater_kw": size("electric heater", n.links.efficiency.get("electric heater", 1)),
        "size_solar_kwp": float(n.generators.p_nom_opt["solar"]) if a.pv else 0.0,
        "size_storage_kwh": float(n.stores.e_nom_opt["storage"]) if store else 0.0,
        **parts, "cost_total": sum(parts.values()), "heat_kwh": heat, "gas_kwh": gas_kwh,
        "heat_gas_boiler_kwh": h.gas_boiler_kw.sum(), "heat_heat_pump_kwh": h.heat_pump_kw.sum(),
        "heat_electric_heater_kwh": h.electric_heater_kw.sum(), "import_kwh": h.grid_import_kw.sum(), "export_kwh": h.grid_export_kw.sum(),
        "solar_kwh": pv.sum(), "co2_gas_kg": co2_gas, "co2_grid_kg": co2_grid, "co2_kg": co2_gas + co2_grid,
        "unmet_heat_kwh": h.unmet_heat_kw.sum(), "unmet_peak_kw": h.unmet_heat_kw.max(), "unmet_hours": int((h.unmet_heat_kw > .01).sum()),
        "heat_pump_cop": h.heat_pump_kw.sum() / max(h.heat_pump_electricity_kw.sum(), 1e-9) if h.heat_pump_kw.sum() > 1 else np.nan}
    s["size_storage_m3"] = s["size_storage_kwh"] / n.meta["kwh_m3"]
    s["cost_per_mwh"] = s["cost_total"] / heat * 1000
    s["sizes"] = {**{k: float(links[k]) for k in ("gas boiler", "heat pump", "electric heater") if k in links},
                  "solar": s["size_solar_kwp"], "storage": s["size_storage_kwh"]}
    # checks: heat is balanced in every hour, and the parts add up to what the solver minimised
    supply = h.gas_boiler_kw + h.heat_pump_kw + h.electric_heater_kw + h.storage_kw + h.unmet_heat_kw
    assert (supply - h.heat_demand_kw).abs().max() < 0.05
    used = h.heat_pump_electricity_kw + h.electric_heater_electricity_kw
    assert (h.grid_import_kw + h.solar_kw - h.grid_export_kw - used).abs().max() < 0.05 and (h.grid_import_kw - used).max() < 0.05
    extra = s["co2_kg"] * a.co2_weight + s["unmet_heat_kwh"] * 100
    if sizes is not None:  # with fixed sizes the solver only sees the running costs
        extra -= sum(v for k, v in parts.items() if k in ("cost_gas_boiler", "cost_heat_pump", "cost_electric_heater", "cost_solar", "cost_storage"))
    assert abs(n.objective - extra - s["cost_total"]) < 1 + 1e-4 * abs(n.objective)
    return s, h
