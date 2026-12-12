-- Synthetic fixture for local tests. Not market data.
insert into cpx.assets (symbol, name) values ('BTC', 'Bitcoin'), ('ETH', 'Ether');
insert into cpx.model_registry (model_version, feature_set, family, params, trained_from, trained_to, git_sha)
values ('baseline-uniform', 'fs-1', 'softmax', '{"weights":"zero"}',
        '2026-01-01', '2026-06-30', repeat('a', 40));
insert into cpx.market_candles (asset_id, source, interval_s, open_time, open, high, low, close, volume, run_key)
select a.asset_id, 'kraken', 900,
       timestamptz '2026-12-01 00:00+00' + make_interval(mins => 15 * g),
       100 + g, 101 + g, 99 + g, 100.5 + g, 10, 'ingest_15m:fixture'
  from cpx.assets a cross join generate_series(0, 95) g;
insert into cpx.predictions (run_key, asset_id, horizon, status, created_at, information_cutoff,
                             p_down, p_neutral, p_up, confidence, model_version, data_quality)
select 'forecast_hourly:fixture', asset_id, '1h', 'FORECAST', '2026-12-02 00:00+00', '2026-12-02 00:00+00',
       0.25, 0.5, 0.25, 0.5, 'baseline-uniform', 'ok'
  from cpx.assets;
insert into cpx.predictions (run_key, asset_id, horizon, status, created_at, data_quality, reason)
select 'forecast_hourly:fixture', asset_id, '4h', 'NO_PREDICTION', '2026-12-02 00:00+00', 'stale', 'input data is stale'
  from cpx.assets;
insert into cpx.prediction_outcomes (prediction_id, resolved_at, outcome, rule_version)
select prediction_id, '2026-12-02 01:00+00', 'NEUTRAL', 'nb-1' from cpx.predictions where horizon = '1h';
