"""Low-carbon heat supply dashboard. Run with: streamlit run app.py"""
import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))
RESULTS = ROOT / "data" / "results"
BLUE, ORANGE, AQUA, YELLOW, VIOLET, DARK, GREY = "#257de0", "#f47230", "#00b894", "#f2a600", "#6a4ce2", "#3c4248", "#9aa0a6"
BLUES = [[0, "#e8f2fe"], [.25, "#b6d5f8"], [.5, "#6aabf1"], [.75, "#2370cd"], [1, "#0f4a96"]]
HEAT = {"heat_pump": ("Heat pump", BLUE), "gas_boiler": ("Gas boiler", ORANGE), "electric_heater": ("Electric heater", VIOLET)}
BASE_GRID_CO2 = 344  # g/kWh used in the runs

st.set_page_config(page_title="Low-carbon heat supply", page_icon="♨️", layout="wide", initial_sidebar_state="expanded")
st.markdown("""<style>
.block-container {padding-top: 2.6rem; max-width: 1320px}
.hero {background: linear-gradient(110deg, #0f4a96 0%, #257de0 55%, #00a888 100%); color: #fff; border-radius: 16px; padding: 26px 32px; margin-bottom: 8px}
.hero h1 {color: #fff; font-size: 2rem; margin: 0; padding: 0}
.hero p {margin: 8px 0 0; font-size: 1.05rem; max-width: 60rem}
.cards {display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 10px 0 16px}
.card {background: #fff; border: 1px solid #e3e6ea; border-radius: 12px; padding: 14px 16px}
.card.build {border-top: 4px solid var(--c)}
.card .name {color: #555b61; font-size: .9rem}
.card .value {color: #191919; font-size: 1.75rem; font-weight: 650; line-height: 1.25}
.card .note {color: #555b61; font-size: .85rem}
</style>""", unsafe_allow_html=True)


@st.cache_data
def load(version):  # version changes when the files change
    s = pd.read_csv(RESULTS / "scenarios.csv")
    h = pd.read_parquet(RESULTS / "hourly.parquet")
    h["time"] = h.time_utc.dt.tz_localize("UTC").dt.tz_convert("Europe/Berlin").dt.tz_localize(None)
    return s, h


scenarios, hourly = load(max(p.stat().st_mtime for p in RESULTS.glob("*.*")))


def cards(items, kind=""):
    """items: (name, value, note, colour)"""
    html = "".join(f'<div class="card {kind}" style="--c:{c}"><div class="name">{n}</div><div class="value">{v}</div><div class="note">{t}</div></div>'
                   for n, v, t, c in items)
    st.markdown(f'<div class="cards">{html}</div>', unsafe_allow_html=True)


def panel(title, fig, shows, seen, y=None, x=None, height=340, legend=True):
    """One chart with its title, what it shows and what can be seen in it."""
    fig.update_layout(height=height, margin=dict(l=8, r=8, t=34, b=8), plot_bgcolor="#fff", paper_bgcolor="#fff", showlegend=legend,
                      font=dict(color="#444", size=13), barcornerradius=4, legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, traceorder="normal"))
    fig.update_xaxes(showgrid=False, linecolor="#d0d4d9")
    fig.update_yaxes(gridcolor="#eceef1", zeroline=False)
    if x:
        fig.update_xaxes(title=x)
    if y:
        fig.update_yaxes(title=y)
    with st.container(border=True):
        st.subheader(title)
        st.caption(shows)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=title)
        st.markdown(f"**What we see:** {seen}")


def change(new, old):
    p = 100 * (new / old - 1)
    return f"{abs(p):.0f}% {'more' if p > 0 else 'less'}"


# ------------------------------------------------------------ left panel
with st.sidebar:
    st.title("Filters")
    sub = st.radio("Substation", [1, 2], format_func=lambda s: f"Substation {s}", horizontal=True)
    st.divider()
    st.subheader("Prices")
    co2_price = st.select_slider("CO₂ price on gas (€ per tonne)", [65, 100, 150, 200, 300], value=65, help="65 € is the upper end of the German CO₂ price for 2026 and 2027.")
    factor = st.select_slider("Electricity price", [.6, .8, 1., 1.2, 1.4], value=1., format_func=lambda f: "today" if f == 1 else f"{100 * (f - 1):+.0f}%",
                              help="Changes the full price of electricity from the grid, including fees and taxes.")
    st.divider()
    st.subheader("Emissions")
    grid_g = st.slider("CO₂ of grid electricity (g per kWh)", 0, 500, BASE_GRID_CO2, 4, help="Germany: 344 g in 2025. It falls as more wind and solar are built.")
    st.divider()
    st.caption("Heat demand comes from heat meters. That a gas boiler supplies the heat today is an assumption, because the real source is not known.")

runs = scenarios[scenarios.substation_id == sub].set_index("scenario")


def with_grid(r):
    """Emissions follow the chosen grid electricity. The runs minimise cost only, so the design does not change."""
    r = r.copy()
    r["co2_grid_kg"] *= grid_g / BASE_GRID_CO2
    r["co2_kg"] = r.co2_gas_kg + r.co2_grid_kg
    return r


def at_co2_price(r):
    """The gas-only design never changes, so another CO2 price only changes its CO2 cost."""
    r = r.copy()
    new = r.co2_gas_kg * co2_price / 1000
    r["cost_total"] += new - r.cost_co2
    r["cost_co2"] = new
    r["cost_per_mwh"] = r.cost_total / r.heat_kwh * 1000
    return r


gas = with_grid(at_co2_price(runs.loc["gas_only"]))
best = with_grid(runs.loc["cheapest" if (co2_price, factor) == (65, 1) else f"grid_{co2_price}_{factor}"])
no_gas = with_grid(runs.loc["no_gas" if factor == 1 else f"nogas_65_{factor}"])
systems = {"Gas boiler only": gas, "Cheapest mix": best, "No gas at all": no_gas}
hp_share = best.heat_heat_pump_kwh / best.heat_kwh

# ------------------------------------------------------------ right panel
st.markdown("""<div class="hero"><h1>Low-carbon heat supply for a district heating substation</h1>
<p>Which mix of heat pump, gas boiler, electric heater, storage and solar covers the measured heat demand at the lowest cost, and how much CO₂ does it save?</p></div>""",
            unsafe_allow_html=True)
cards([("Heat cost of the cheapest mix", f"{best.cost_per_mwh:.0f} €/MWh", f"gas boiler only: {gas.cost_per_mwh:.0f} €/MWh", ""),
       ("Saved per year", f"{round(gas.cost_total - best.cost_total, -2):,.0f} €", f"{change(best.cost_total, gas.cost_total)} than gas only, investment included", ""),
       ("CO₂ per year", f"{best.co2_kg / 1000:.0f} t", f"{change(best.co2_kg, gas.co2_kg)} than gas only ({gas.co2_kg / 1000:.0f} t)", ""),
       ("Heat from the heat pump", f"{100 * hp_share:.0f}%", f"{best.heat_pump_cop:.1f} kWh of heat per kWh of electricity" if hp_share > .01 else "not worth building at these prices", "")])

tab_mix, tab_prices, tab_hours, tab_risk, tab_own, tab_notes = st.tabs(
    ["What to build", "If prices change", "Hour by hour", "Risks and trade-offs", "Try your own", "Assumptions"])

with tab_mix:
    st.subheader("The cheapest mix")
    cards([("Heat pump", f"{best.size_heat_pump_kw:.0f} kW", "heat output at 7 °C outside", BLUE),
           ("Gas boiler", f"{best.size_gas_boiler_kw:.0f} kW", f"covers {100 * best.heat_gas_boiler_kwh / best.heat_kwh:.0f}% of the heat", ORANGE),
           ("Electric heater", f"{best.size_electric_heater_kw:.0f} kW", f"covers {100 * best.heat_electric_heater_kwh / best.heat_kwh:.0f}% of the heat", VIOLET),
           ("Hot water storage", f"{best.size_storage_m3:.1f} m³", f"{best.size_storage_kwh:.0f} kWh of heat", AQUA),
           ("Solar panels", f"{best.size_solar_kwp:.0f} kWp", f"{100 * (1 - best.export_kwh / best.solar_kwh):.0f}% used on site" if best.solar_kwh > 1 else "not built", YELLOW)], "build")
    left, right = st.columns(2)
    names = list(systems)
    with left:
        parts = {"Equipment": (["cost_gas_boiler", "cost_heat_pump", "cost_electric_heater", "cost_solar", "cost_storage"], GREY),
                 "Gas": (["cost_gas_fuel"], ORANGE), "Electricity": (["cost_electricity"], VIOLET), "CO₂ price": (["cost_co2"], DARK),
                 "Solar power sold": (["income_export"], YELLOW)}
        fig = go.Figure()
        for part, (cols, colour) in parts.items():
            fig.add_bar(x=names, y=[r[cols].sum() / r.heat_kwh * 1000 for r in systems.values()], name=part, marker=dict(color=colour, line=dict(color="#fff", width=2)),
                        width=.55, hovertemplate="%{y:.1f} €/MWh")
        for k, r in systems.items():
            top = (r.cost_total - r.income_export) / r.heat_kwh * 1000
            fig.add_annotation(x=k, y=top, text=f"<b>{r.cost_per_mwh:.0f} €/MWh</b>", showarrow=False, yshift=13, font=dict(color="#191919"))
        fig.update_layout(barmode="relative", hovermode="x unified")
        fig.update_yaxes(range=[None, max((r.cost_total - r.income_export) / r.heat_kwh for r in systems.values()) * 1120])
        gap = no_gas.cost_per_mwh - gas.cost_per_mwh
        panel("Cost of heat", fig, "All costs per MWh of heat, with the investment spread over the lifetime at 7% interest. The label is the total after solar income.",
              f"the cheapest mix costs {change(best.cost_per_mwh, gas.cost_per_mwh)} than gas only. Doing without gas costs {abs(gap):.0f} €/MWh "
              f"{'more' if gap > 0 else 'less'} than gas only.", "€ per MWh of heat")
    with right:
        fig = go.Figure()
        fig.add_bar(x=names, y=[r.co2_gas_kg / 1000 for r in systems.values()], name="From burning gas", width=.55, marker=dict(color=ORANGE, line=dict(color="#fff", width=2)), hovertemplate="%{y:.1f} t")
        fig.add_bar(x=names, y=[r.co2_grid_kg / 1000 for r in systems.values()], name="From grid electricity", width=.55, marker=dict(color=VIOLET, line=dict(color="#fff", width=2)), hovertemplate="%{y:.1f} t")
        for k, r in systems.items():
            fig.add_annotation(x=k, y=r.co2_kg / 1000, text=f"<b>{r.co2_kg / 1000:.0f} t</b>", showarrow=False, yshift=13, font=dict(color="#191919"))
        fig.update_layout(barmode="stack", hovermode="x unified")
        fig.update_yaxes(range=[0, max(r.co2_kg for r in systems.values()) / 1000 * 1.12])
        panel("CO₂ emissions", fig, f"Tonnes per year, with grid electricity at {grid_g} g per kWh. Solar power that is sold gets no credit.",
              f"without gas, emissions are {change(no_gas.co2_kg, gas.co2_kg)} than with gas only. What remains comes from grid electricity, so it falls as the grid gets cleaner.", "Tonnes of CO₂ per year")

with tab_prices:
    grid = runs[runs.index.str.startswith("grid_") | (runs.index == "cheapest")]
    left, right = st.columns(2)
    labels = ["today" if f == 1 else f"{100 * (f - 1):+.0f}%" for f in sorted(grid.electricity_factor.unique())]

    def heatmap(values, unit):
        t = values.unstack("electricity_factor").sort_index()
        fig = go.Figure(go.Heatmap(z=t.values, x=labels, y=[str(int(c)) for c in t.index], colorscale=BLUES, xgap=3, ygap=3, showscale=False, zmin=0, zmax=max(t.values.max(), 1),
                                   texttemplate="%{z:.0f}" + unit, textfont=dict(size=14), hovertemplate="CO₂ price %{y} €/t, electricity %{x}: %{z:.0f}" + unit + "<extra></extra>"))
        i, j = list(t.index).index(co2_price), list(t.columns).index(factor)
        fig.add_shape(type="rect", x0=j - .5, x1=j + .5, y0=i - .5, y1=i + .5, line=dict(color="#191919", width=3))
        fig.update_xaxes(type="category")
        fig.update_yaxes(type="category")
        return fig, t

    g = grid.set_index(["co2_price", "electricity_factor"])
    with left:
        fig, t = heatmap(100 * g.heat_heat_pump_kwh / g.heat_kwh, "%")
        panel("Share of heat from the heat pump", fig, "Each cell is one optimised system. The outlined cell is your choice on the left.",
              f"at today's CO₂ price the heat pump covers {t.loc[65, 0.6]:.0f}% of the heat with 40% cheaper electricity and {t.loc[65, 1.4]:.0f}% with 40% more expensive electricity.",
              "CO₂ price (€ per tonne)", "Electricity price", legend=False)
    with right:
        base = runs.loc["gas_only"]
        gas_cost = (base.cost_total - base.cost_co2 + base.co2_gas_kg * g.index.get_level_values("co2_price") / 1000)
        fig, t = heatmap((gas_cost - g.cost_total) / 1000, "k€")
        panel("Saved per year against gas only", fig, "Thousand euros per year at the same prices, investment included.",
              f"the cheapest mix saves between {t.values.min():.1f} and {t.values.max():.1f} thousand euros per year in these cases.",
              "CO₂ price (€ per tonne)", "Electricity price", legend=False)

with tab_hours:
    a, b = st.columns([1, 2])
    which = a.selectbox("System", ["Cheapest mix", "No gas at all"], help="Hourly results are shown for today's prices.")
    data = hourly[(hourly.substation_id == sub) & (hourly.scenario == {"Cheapest mix": "cheapest", "No gas at all": "no_gas"}[which])].set_index("time")
    weeks = list(pd.date_range("2022-08-29", periods=52, freq="7D"))
    week = b.select_slider("Week", weeks, value=pd.Timestamp("2022-12-12"), format_func=lambda d: f"{d:%d %b %Y}")
    w = data[(data.index >= week) & (data.index < week + pd.Timedelta(days=7))]
    prices = pd.read_csv(ROOT / "data" / "input" / "hourly_inputs.csv", usecols=["price_eur_mwh", "outdoor_temp_c"]).set_index(data.index)
    p = prices.loc[w.index]
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[.56, .22, .22], vertical_spacing=.05)
    for col, (label, colour) in HEAT.items():
        fig.add_scatter(x=w.index, y=w[f"{col}_kw"].clip(lower=0), name=label, stackgroup="heat", line=dict(width=0, shape="hv"), fillcolor=colour, hovertemplate="%{y:.0f} kW", row=1, col=1)
    fig.add_scatter(x=w.index, y=w.storage_kw.clip(lower=0), name="From storage", stackgroup="heat", line=dict(width=0, shape="hv"), fillcolor=AQUA, hovertemplate="%{y:.0f} kW", row=1, col=1)
    fig.add_scatter(x=w.index, y=w.heat_demand_kw, name="Heat demand", line=dict(color="#191919", width=2, shape="hv"), hovertemplate="%{y:.0f} kW", row=1, col=1)
    fig.add_scatter(x=w.index, y=w.storage_level_kwh, name="Heat in storage", line=dict(color=AQUA, width=2), showlegend=False, hovertemplate="%{y:.0f} kWh", row=2, col=1)
    fig.add_scatter(x=p.index, y=p.price_eur_mwh / 10, name="Exchange price", line=dict(color=VIOLET, width=2), showlegend=False, hovertemplate="%{y:.1f} ct/kWh", row=3, col=1)
    fig.update_layout(hovermode="x unified")
    for i, t in enumerate(["Heat (kW)", "Storage (kWh)", "Price (ct/kWh)"], 1):
        fig.update_yaxes(title=t, row=i, col=1)
    fig.update_xaxes(tickformat="%a %d %b")
    top = w[[f"{c}_kw" for c in HEAT]].sum()
    panel("One week of operation", fig, "Heat supply against demand, the heat held in storage, and the exchange price of electricity (from the same week three years later). Supply above the black line fills the storage.",
          f"it was {p.outdoor_temp_c.mean():.0f} °C on average. The heat pump supplied {100 * top.iloc[0] / top.sum():.0f}% of the heat, the gas boiler {100 * top.iloc[1] / top.sum():.0f}% "
          f"and the electric heater {100 * top.iloc[2] / top.sum():.0f}%.", height=560)
    m = data[[f"{c}_kw" for c in HEAT]].groupby(data.index.to_period("M").start_time).sum() / 1000
    m = m[m.index >= "2022-09-01"]
    fig = go.Figure()
    for col, (label, colour) in HEAT.items():
        fig.add_bar(x=m.index, y=m[f"{col}_kw"], name=label, marker=dict(color=colour, line=dict(color="#fff", width=1)), hovertemplate="%{y:.1f} MWh")
    fig.update_layout(barmode="stack", hovermode="x unified")
    fig.update_xaxes(tickformat="%b %Y", dtick="M1")
    share = m.div(m.sum(axis=1), axis=0).iloc[:, 0]
    panel("Heat by month", fig, "Heat produced by each technology. August 2023 stops on the 27th.",
          f"the heat pump's share is highest in {share.idxmax():%B} ({100 * share.max():.0f}%) and lowest in {share.idxmin():%B} ({100 * share.min():.0f}%).", "MWh")

with tab_risk:
    left, right = st.columns(2)
    today = runs.loc["cheapest"]
    with left:
        cases = {"low_flow_temp": "Supply water at 60 °C", "grant": "40% grant on the heat pump", "heat_pump_expensive": "Heat pump 50% more expensive", "gas_cheap": "Gas 25% cheaper",
                 "gas_expensive": "Gas 25% more expensive", "no_solar": "No solar panels", "no_storage": "No storage", "same_weather_prices": "Price pattern of 2022/23", "cold_winter": "Cold winter, sized for it"}
        d = pd.Series({v: runs.loc[k].cost_per_mwh - today.cost_per_mwh for k, v in cases.items()}).sort_values()
        fig = go.Figure(go.Bar(x=d.values, y=d.index, orientation="h", marker_color=[AQUA if v < 0 else ORANGE for v in d], text=[f"{v:+.1f}" for v in d], textposition="outside",
                               hovertemplate="%{y}: %{x:+.1f} €/MWh<extra></extra>"))
        pad = d.abs().max() * .45
        fig.update_xaxes(range=[min(d.min(), 0) - pad, max(d.max(), 0) + pad])
        fig.add_vline(x=0, line=dict(color="#9aa0a6", width=1))
        panel("What moves the cost most?", fig, f"Change against the cheapest mix at today's prices ({today.cost_per_mwh:.0f} €/MWh). Each case is optimised again.",
              f"\"{d.index[0].lower()}\" helps most ({d.iloc[0]:+.1f} €/MWh) and \"{d.index[-1].lower()}\" costs most ({d.iloc[-1]:+.1f} €/MWh).", x="€ per MWh of heat", height=420, legend=False)
    with right:
        front = pd.concat([runs.loc[["cheapest"]], runs[runs.index.str.startswith("clean_")]])
        front = front.apply(with_grid, axis=1).sort_values("co2_kg") if grid_g != BASE_GRID_CO2 else front.sort_values("co2_kg")
        fig = go.Figure()
        fig.add_scatter(x=front.co2_kg / 1000, y=front.cost_per_mwh, mode="lines+markers", name="Optimised mixes", line=dict(color=BLUE, width=2), marker=dict(size=9), hovertemplate="%{x:.0f} t, %{y:.0f} €/MWh<extra></extra>")
        start = with_grid(runs.loc["gas_only"])
        fig.add_scatter(x=[start.co2_kg / 1000], y=[start.cost_per_mwh], mode="markers+text", name="Gas boiler only", text=["Gas boiler only"], textposition="bottom left", marker=dict(size=12, color=ORANGE),
                        hovertemplate="%{x:.0f} t, %{y:.0f} €/MWh<extra></extra>")
        fig.update_xaxes(rangemode="tozero")
        low, cheap = front.iloc[0], with_grid(today)
        panel("What does less CO₂ cost?", fig, "Each blue point is a mix that weighs CO₂ more heavily. Today's prices, further left is cleaner.",
              f"going from {cheap.co2_kg / 1000:.0f} t to {low.co2_kg / 1000:.0f} t per year raises the heat cost from {cheap.cost_per_mwh:.0f} to {low.cost_per_mwh:.0f} €/MWh.",
              "€ per MWh of heat", "Tonnes of CO₂ per year", height=420, legend=False)
    cold = hourly[(hourly.substation_id == sub) & hourly.scenario.isin(["cold_fixed", "cold_fixed_no_gas"])]
    c1 = cold[cold.scenario == "cold_fixed"].set_index("time")
    r1, r2 = runs.loc["cold_fixed"], runs.loc["cold_fixed_no_gas"]
    mid = c1.unmet_heat_kw.rolling(24).sum().idxmax()
    z = c1[(c1.index > mid - pd.Timedelta(days=4)) & (c1.index < mid + pd.Timedelta(days=2))]
    fig = go.Figure()
    fig.add_scatter(x=z.index, y=z.heat_demand_kw - z.unmet_heat_kw, name="Heat supplied", fill="tozeroy", line=dict(width=0), fillcolor="#b6d5f8", hovertemplate="%{y:.0f} kW")
    fig.add_scatter(x=z.index, y=z.heat_demand_kw, name="Heat demand in a cold winter", line=dict(color="#191919", width=2), hovertemplate="%{y:.0f} kW")
    fig.update_layout(hovermode="x unified")
    fig.update_yaxes(rangemode="tozero")
    fig.update_xaxes(tickformat="%d %b")
    panel("Would the cheapest mix survive a cold winter?", fig, "The mix sized for 2022/23, run through the winter of 2009/10 (down to −15.5 °C in Hamburg). White gaps under the black line are missing heat.",
          f"no, not fully. Up to {r1.unmet_peak_kw:.0f} kW would be missing in {r1.unmet_hours:.0f} hours of the year. Without gas it is {r2.unmet_peak_kw:.0f} kW in {r2.unmet_hours:.0f} hours. "
          "A real plant needs a reserve, for example a larger gas boiler or electric heater.", "kW")

with tab_own:
    st.subheader("Try your own assumptions")
    st.caption("This solves the full model again for all 8,736 hours of the chosen substation. It takes about half a minute.")
    with st.form("own"):
        a, b, c = st.columns(3)
        gas_ct = a.number_input("Gas price without CO₂ (ct per kWh)", 2.0, 25.0, 8.63, .1)
        own_co2 = a.number_input("CO₂ price (€ per tonne)", 0, 500, 65, 5)
        fees = b.number_input("Fees and taxes on electricity (ct per kWh)", 0.0, 30.0, 12.98, .5)
        flow = b.number_input("Change in supply temperature (°C)", -30, 10, 0, 5, help=f"Measured average: {75 if sub == 1 else 78} °C. Cooler water makes the heat pump more efficient.")
        grant = c.number_input("Grant on the heat pump (%)", 0, 80, 0, 5)
        roof = c.number_input("Largest solar system (kWp)", 0, 500, 100, 10)
        allowed = st.multiselect("Technologies that may be built", ["Heat pump", "Gas boiler", "Electric heater", "Storage", "Solar"], default=["Heat pump", "Gas boiler", "Electric heater", "Storage", "Solar"])
        go_on = st.form_submit_button("Find the cheapest mix", type="primary")
    if go_on:
        if not {"Heat pump", "Gas boiler", "Electric heater"} & set(allowed):
            st.error("Choose at least one technology that makes heat.")
        else:
            with st.spinner("Solving the full year..."):
                from model import Assumptions, load_inputs, solve
                r, _ = solve(load_inputs(sub), Assumptions(gas_price=gas_ct / 100, co2_price=own_co2, grid_fees=fees / 100, flow_change=float(flow), heat_pump_cost_factor=1 - grant / 100, pv_max_kw=float(roof),
                                                           heat_pump="Heat pump" in allowed, gas="Gas boiler" in allowed, electric_heater="Electric heater" in allowed, storage="Storage" in allowed, pv="Solar" in allowed))
            st.session_state["own_result"] = (sub, r)
    if "own_result" in st.session_state and st.session_state["own_result"][0] == sub:
        r = with_grid(pd.Series(st.session_state["own_result"][1]))
        cards([("Heat cost", f"{r.cost_per_mwh:.0f} €/MWh", f"cheapest mix at today's prices: {today.cost_per_mwh:.0f} €/MWh", ""), ("CO₂ per year", f"{r.co2_kg / 1000:.0f} t", f"cheapest mix at today's prices: {with_grid(today).co2_kg / 1000:.0f} t", "")])
        cards([("Heat pump", f"{r.size_heat_pump_kw:.0f} kW", f"{100 * r.heat_heat_pump_kwh / r.heat_kwh:.0f}% of the heat", BLUE), ("Gas boiler", f"{r.size_gas_boiler_kw:.0f} kW", f"{100 * r.heat_gas_boiler_kwh / r.heat_kwh:.0f}% of the heat", ORANGE),
               ("Electric heater", f"{r.size_electric_heater_kw:.0f} kW", f"{100 * r.heat_electric_heater_kwh / r.heat_kwh:.0f}% of the heat", VIOLET), ("Hot water storage", f"{r.size_storage_m3:.1f} m³", f"{r.size_storage_kwh:.0f} kWh of heat", AQUA),
               ("Solar panels", f"{r.size_solar_kwp:.0f} kWp", f"{r.solar_kwh / 1000:.0f} MWh per year", YELLOW)], "build")

with tab_notes:
    st.subheader("What the results rest on")
    st.table(pd.read_csv(ROOT / "data" / "input" / "assumptions.csv").set_index("Topic"))
    st.subheader("All scenario results")
    st.dataframe(scenarios, hide_index=True, width="stretch")
