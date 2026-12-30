<div align="center">

# Low-carbon heat supply for a district heating substation

**Finds the cheapest mix of heat pump, gas boiler, electric heater, storage and solar for two real substations, and shows how much CO₂ it saves.**

Python · PyPSA · HiGHS · Streamlit · Plotly

[Key results](#key-results) · [How it works](#how-it-works) · [Run it yourself](#run-it-yourself) · [Limitations](#limitations)

![Dashboard demo](docs/dashboard_demo.gif)

</div>

> **What is real and what is assumed:** the heat demand comes from heat meters. The real heat source of the substations is not known, so "gas boiler only" is an assumed starting point.

## Key results

- **The cheapest system is a mix, not a single technology.** It costs about 15% less than a gas boiler alone, with the investment included, and emits about 40% less CO₂.
- **Heating without gas is also cheaper than gas only.** It costs 10 to 12% less and cuts CO₂ by 47 to 48%. The rest comes from grid electricity, so it falls as the grid gets cleaner.
- **Cooler supply water helps a lot.** At 60 °C instead of 75 to 78 °C, heat costs another 10 to 13% less, because the heat pump works more efficiently.
- **The cheapest design has no reserve.** In a winter as cold as 2009/10, up to 44 kW of heat would be missing at Substation 1 for 212 hours, so a real plant needs a backup.

| At today's prices       | Substation 1 |              |         | Substation 2 |              |         |
|:------------------------|-------------:|-------------:|--------:|-------------:|-------------:|--------:|
|                         | **Gas only** | **Cheapest** | **No gas** | **Gas only** | **Cheapest** | **No gas** |
| Heat cost (€/MWh)       |          133 |      **113** |     119 |          129 |      **110** |     114 |
| CO₂ (tonnes per year)   |           67 |       **41** |      36 |           72 |       **41** |      37 |
| Heat pump (kW)          |            – |           35 |      74 |            – |           39 |      72 |
| Gas boiler (kW)         |          108 |           41 |       – |           93 |           33 |       – |
| Electric heater (kW)    |            – |           23 |      22 |            – |           33 |      17 |
| Hot water storage (m³)  |            – |          5.5 |      10 |            – |          6.8 |      10 |
| Solar panels (kWp)      |            – |           82 |     100 |            – |          100 |     100 |

### What changes the answer

The heat pump supplies 62% of the heat at Substation 1 today. That share depends mostly on prices:

| CO₂ price on gas | Electricity 40% cheaper | Today's electricity price | Electricity 40% more expensive |
|:-----------------|------------------------:|--------------------------:|-------------------------------:|
| 65 €/t (today)   |                     92% |                   **62%** |                            28% |
| 150 €/t          |                     94% |                       83% |                            39% |
| 300 €/t          |                     94% |                       95% |                            74% |

## Why I built this

My [first project](#credits) forecast how much heat these substations need. This one asks the next question: how should that heat be supplied? Heating has to move away from gas, but the right size of a heat pump or a storage tank is hard to guess. It depends on every hour of the year, so I let an optimisation model work it out.

## How it works

```mermaid
flowchart LR
    A[Measured heat demand] --> D[PyPSA model, 8,736 hours]
    B[Electricity prices, weather] --> D
    C[Technology costs, gas and CO₂ price] --> D
    D --> E[Cheapest size of each technology]
    E --> F[96 scenario runs]
    F --> G[Streamlit dashboard]
```

1. **Demand:** hourly heat from the meters, for 52 weeks from August 2022.
2. **Prices and weather:** electricity exchange prices from August 2025 to August 2026, outdoor temperature and solar radiation for Hamburg.
3. **Optimise:** the model chooses the size of each technology and runs it hour by hour, so that demand is always met at the lowest total cost. The investment is spread over the lifetime at 7% interest.
4. **Test:** the model is solved again for other CO₂ and electricity prices, a cold winter, cooler supply water, a grant and more.

<details>
<summary><b>Main assumptions and sources</b></summary>

<br>

| Input                   | Value                                                       | Source                                            |
|:------------------------|:------------------------------------------------------------|:--------------------------------------------------|
| Electricity price       | hourly, 9.8 ct/kWh on average, plus 13.0 ct fees and taxes   | [SMARD](https://www.smard.de), [BDEW 2026](https://www.vbew.de/fileadmin/user_upload/Dokumente/BDEW_Strompreisanalyse_042026.pdf) |
| Gas price               | 8.63 ct/kWh without VAT and CO₂ price                        | [BDEW, October 2026](https://www.bdew.de/media/documents/BDEW_Gaspreisanalyse_102026_1.pdf) |
| CO₂ price               | 65 €/t, upper end for 2026 and 2027                          | [Bundestag](https://www.bundestag.de/dokumente/textarchiv/2026/kw39-de-brennstoffemissionshandelsgesetz-1211312) |
| CO₂ of grid electricity | 344 g/kWh, changing by hour                                  | [Umweltbundesamt](https://www.umweltbundesamt.de/themen/co2-emissionen-pro-kilowattstunde-strom-2025-nur), SMARD |
| Technology costs        | heat pump 1,196 €/kW, boiler 407 €/kW, solar 904 €/kWp       | [PyPSA technology-data](https://github.com/PyPSA/technology-data) v0.16.0 |
| Heat pump efficiency    | 45% of the ideal (Carnot) value, about 2.4 kWh heat per kWh  | typical range from [Arpagaus et al.](https://www.ost.ch/fileadmin/dateiliste/3_forschung_dienstleistung/institute/ies/projekte/projekte_tes/204_bfe_annex_48/arpagaus_et_al._2017_review_on_high_temperature_heat_pumps_european_heat_pump_summit_24_oct_2017.pdf) |
| Hot water storage       | 1,500 €/m³                                                   | own assumption based on [list prices](https://www.carmen-ev.de/wp-content/uploads/2020/07/Marktuebersicht_Waermespeicher_2017_Web.pdf) |
| Roof space              | at most 100 kWp of solar                                     | own assumption                                    |

The full list is in [`data/input/assumptions.csv`](data/input/assumptions.csv) and in the dashboard.

</details>

## Run it yourself

You need Python 3.11 or newer (tested on 3.13).

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

In the tab **Try your own** you can change the prices and technologies and solve the full model again. This takes about half a minute.

<details>
<summary><b>Rebuild all results (optional, about 20 minutes)</b></summary>

<br>

```bash
pip install -r requirements-data.txt
python src/01_get_data.py
python src/02_prepare_demand.py "path/to/substation_heat_hourly.csv"   # from the forecasting project
python src/03_run_scenarios.py
```

</details>

## Project structure

```text
├── app.py               Streamlit dashboard
├── src/
│   ├── 01_get_data.py        Prices, weather and technology costs
│   ├── 02_prepare_demand.py  Heat demand, also for a cold winter
│   ├── 03_run_scenarios.py   All scenario runs
│   └── model.py              The PyPSA model
├── data/
│   ├── input/           Hourly inputs and assumptions
│   └── results/         Scenario table and hourly operation
└── docs/                Dashboard GIF
```

## What I learned

- **Check results that look too good.** With cheaper electricity, the first version earned money by buying grid power and selling it straight back. Now only solar power can be sold.
- **Match the weather to the prices.** Sunny hours push the electricity price down, so solar output and prices have to come from the same days.
- **A cost-optimal design is not a safe design.** The model knows the whole year in advance and leaves no reserve.

## Limitations

- **The model knows the future.** It plans with perfect knowledge of demand and prices, so real costs will be somewhat higher.
- **Demand and prices come from different years.** Heat demand is from 2022/23 and prices are from 2025/26. Using the 2022/23 price pattern at today's price level changes the cost by less than 1 €/MWh.
- **Part of the demand is estimated.** 14 to 19% of the hours were not measured and were filled in during cleaning.
- **Costs are typical values.** They are not quotes, and leave out planning, noise protection and a stronger grid connection.
- **The electricity mix stays as it is today.** The heat pump would save more CO₂ over its lifetime if the grid gets cleaner. You can test this with a slider in the dashboard.

## Credits
- **Electricity:** Bundesnetzagentur, SMARD.de (CC BY 4.0).
- **Weather:** NOAA Integrated Surface Database, and ERA5 (Copernicus Climate Change Service) through the Open-Meteo open data bucket.

