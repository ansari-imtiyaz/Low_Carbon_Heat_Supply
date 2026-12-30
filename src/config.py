from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
INPUT, RESULTS = ROOT / "data" / "input", ROOT / "data" / "results"
LAT, LON = 53.63, 9.99  # Hamburg airport (assumed location)
HOURS = pd.date_range("2022-08-29", periods=52 * 168, freq="h", tz="UTC")  # 52 weeks of meter data
PRICE_SHIFT_DAYS = 156 * 7  # electricity prices of the same weeks three years later (Aug 2025 to Aug 2026)
COSTS_URL = "https://raw.githubusercontent.com/PyPSA/technology-data/v0.16.0/outputs/costs_2025.csv"
