#!/usr/bin/env python3
"""F1 storage forecast for CryptoPredict X (QUI-34 WP01), r2. MODELLED, not measured.

Scope: owner decision 90a33a57 -- five fixed assets (BTC, LINK, ETH, SOL, HYPE).
Workloads: W1 (BTC) and W5 (all five). W15 is removed from the target.

All per-row sizes and the system reserve are ASSUMPTIONS. Replace them with
measured pg_total_relation_size() values (heap + indexes + TOAST), plus WAL,
system schemas and restore staging, in Step 2.
Run: python3 storage_forecast.py      Test: python3 test_storage_forecast.py
"""
BARS_PER_DAY = 96            # 15-minute bars
FORECASTS_PER_DAY = 24 * 3   # hourly x horizons 1h/4h/24h
DAYS = 365
FREE_DB_MB = 500             # Supabase Free database size per project (official pricing page)
SYSTEM_RESERVE_MB = 50       # ASSUMPTION: Supabase system schemas (auth, storage, cron, net), catalog, bloat headroom

# Assumed bytes per row, including index overhead.
ROW = {
    "raw_ohlcv": 150,          # ts, asset, o/h/l/c/v, source ts, ingest ts, quality
    "forecast": 1200,          # probs, expected return, uncertainty, versions, cutoff, diagnostics
    "component_pred": 2 * 600, # Chronos + TimesFM per forecast: quantiles at the horizon step, health, latency
    "outcome": 120,            # resolution per forecast
    "ops_log": 300,            # ingest + forecast run records
}
OPS_ROWS_PER_DAY = 96 + 24

# 15m history available as of 2026-12-13 (measured listing of the official
# Binance public-data bucket; first monthly 15m spot file per symbol).
BACKFILL_YEARS = {
    "BTC": 9.33,   # BTCUSDT from 2017-08
    "ETH": 9.33,   # ETHUSDT from 2017-08
    "LINK": 7.92,  # LINKUSDT from 2019-01
    "SOL": 6.33,   # SOLUSDT from 2020-08
    "HYPE": 0.25,  # HYPEUSDT spot from 2026-09 (Hyperliquid API: last 5000 x 15m only)
}
WORKLOADS = {"W1": ["BTC"], "W5": ["BTC", "ETH", "LINK", "SOL", "HYPE"]}


def mb(b):
    return b / 1e6


def live_mb_per_asset_year():
    raw = BARS_PER_DAY * DAYS * ROW["raw_ohlcv"]
    fc = FORECASTS_PER_DAY * DAYS * (ROW["forecast"] + ROW["component_pred"] + ROW["outcome"])
    ops = OPS_ROWS_PER_DAY * DAYS * ROW["ops_log"]
    return mb(raw), mb(fc), mb(ops)


def backfill_mb(assets):
    return sum(mb(BACKFILL_YEARS[a] * BARS_PER_DAY * DAYS * ROW["raw_ohlcv"]) for a in assets)


def months_to_limit(assets, backfill_in_db=True):
    """Months of live operation until FREE_DB_MB is reached. 0 if already over."""
    growth = len(assets) * sum(live_mb_per_asset_year())
    used = SYSTEM_RESERVE_MB + (backfill_mb(assets) if backfill_in_db else 0.0)
    free = FREE_DB_MB - used
    return max(0.0, free / growth * 12), used, growth


if __name__ == "__main__":
    raw, fc, ops = live_mb_per_asset_year()
    print(f"Per asset per year (live): raw {raw:.1f} MB, forecasts+components+outcomes {fc:.1f} MB, ops {ops:.1f} MB, total {raw+fc+ops:.1f} MB")
    print(f"Assumed system reserve: {SYSTEM_RESERVE_MB} MB of {FREE_DB_MB} MB")
    for name, assets in WORKLOADS.items():
        bf = backfill_mb(assets)
        m_in, used_in, g = months_to_limit(assets, True)
        m_out, used_out, _ = months_to_limit(assets, False)
        print(f"{name}: backfill {bf:.0f} MB; live growth {g:.0f} MB/year")
        print(f"  backfill in DB : start {used_in:.0f} MB used -> limit after ~{m_in:.1f} months")
        print(f"  backfill archived outside DB: start {used_out:.0f} MB used -> limit after ~{m_out:.1f} months")
