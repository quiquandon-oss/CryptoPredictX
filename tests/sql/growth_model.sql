-- Database growth measurement on synthetic data with the real schema.
-- One year: 10 assets, 15-minute candles from one source, hourly forecasts for
-- 3 horizons, one outcome per forecast. Run on a disposable database only.
\set ON_ERROR_STOP on
insert into cpx.assets (symbol, name)
select 'A' || g, 'asset ' || g from generate_series(1, 10) g;
insert into cpx.model_registry (model_version, feature_set, family, params, trained_from, trained_to, git_sha)
values ('growth-test', 'fs-1', 'softmax', '{}', '2026-01-01', '2026-01-02', repeat('b', 40));
insert into cpx.market_candles (asset_id, source, interval_s, open_time, open, high, low, close, volume, run_key)
select a.asset_id, 'kraken', 900, timestamptz '2025-01-01 00:00+00' + make_interval(mins => 15 * g),
       30000 + g * 0.37, 30010 + g * 0.37, 29990 + g * 0.37, 30005 + g * 0.37, 12.3456789 + g,
       'ingest_15m:' || (1735689600000 + g::bigint * 900000)
  from cpx.assets a cross join generate_series(0, 35039) g;
insert into cpx.predictions (run_key, asset_id, horizon, status, created_at, information_cutoff,
                             p_down, p_neutral, p_up, confidence, model_version, regime, data_quality)
select 'forecast_hourly:' || (1735689600000 + h::bigint * 3600000), a.asset_id, hz, 'FORECAST',
       timestamptz '2025-01-01 00:00+00' + make_interval(hours => h),
       timestamptz '2025-01-01 00:00+00' + make_interval(hours => h),
       0.3, 0.4, 0.3, 0.4, 'growth-test', 'trend_up', 'ok'
  from cpx.assets a cross join generate_series(0, 8759) h cross join unnest(array['1h','4h','24h']) hz;
insert into cpx.prediction_outcomes (prediction_id, resolved_at, outcome, rule_version)
select prediction_id, created_at + interval '1 day', 'NEUTRAL', 'nb-1' from cpx.predictions;
-- job_runs: 90 days kept by retention
insert into cpx.job_runs (run_key, job, slot_start, finished_at, status, code_version, watermark)
select 'ingest_15m:' || g, 'ingest_15m', now() - make_interval(mins => 15 * g), now(), 'succeeded', repeat('c', 40), now()
  from generate_series(1, 8640) g;
vacuum analyze;
select table_name, approx_rows, pg_size_pretty(total_bytes) as size, total_bytes from cpx.table_sizes;
select pg_size_pretty(database_bytes) as database, quota_pct, pg_size_pretty(cpx_bytes) as cpx from cpx.storage_usage;
