#!/usr/bin/env python3
"""F1 storage forecast for CryptoPredict X (QUI-34 WP01). MODELLED, not measured.

All per-row sizes are ASSUMPTIONS (PostgreSQL heap tuple + index overhead,
rounded up). Replace them with measured pg_total_relation_size() values in
Step 2. Run: python3 storage_forecast.py
"""
BARS_PER_DAY = 96            # 15-minute bars
FORECASTS_PER_DAY = 24 * 3   # hourly x horizons 1h/4h/24h
DAYS = 365

# Assumed bytes per row, including index overhead.
ROW = {
    "raw_ohlcv": 150,          # ts, asset, o/h/l/c/v, source ts, ingest ts, quality
    "forecast": 1200,          # probs, expected return, uncertainty, versions, cutoff, diagnostics
    "component_pred": 2 * 600, # Chronos + TimesFM per forecast: 9 quantiles at the horizon step, health, latency
    "outcome": 120,            # resolution per forecast
    "ops_log": 300,            # one ingest + one forecast run record per cycle and asset
}
OPS_ROWS_PER_DAY = 96 + 24

BACKFILL_YEARS = {"BTC": 8.0, "ETH": 8.0, "LINK": 6.5, "SOL": 5.0, "HYPE": 0.05}  # HYPE: API keeps last 5000 candles (~52 days)
FREE_DB_MB = 500

def per_asset_year():
    raw = BARS_PER_DAY * DAYS * ROW["raw_ohlcv"]
    fc = FORECASTS_PER_DAY * DAYS * (ROW["forecast"] + ROW["component_pred"] + ROW["outcome"])
    ops = OPS_ROWS_PER_DAY * DAYS * ROW["ops_log"]
    return raw, fc, ops

mb = lambda b: b / 1e6
raw, fc, ops = per_asset_year()
print(f"Per asset per year: raw {mb(raw):.1f} MB, forecasts+components+outcomes {mb(fc):.1f} MB, ops {mb(ops):.1f} MB, total {mb(raw+fc+ops):.1f} MB")
for n in (1, 5, 15):
    y = n * (raw + fc + ops)
    months = FREE_DB_MB / mb(y) * 12
    print(f"W{n}: {mb(y):.0f} MB per year of live operation -> 500 MB reached after ~{months:.1f} months (no backfill, features not stored)")
bf5 = sum(BACKFILL_YEARS.values()) * BARS_PER_DAY * DAYS * ROW["raw_ohlcv"]
bf15 = bf5 + 10 * 5.0 * BARS_PER_DAY * DAYS * ROW["raw_ohlcv"]  # assume 10 extra assets x 5 years
print(f"Raw 15m backfill: 5 portfolio assets {mb(bf5):.0f} MB; 15 assets (10 extra x 5 y assumed) {mb(bf15):.0f} MB")
