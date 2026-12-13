-- Point-in-time provenance schema contract. Run after all migrations and seed.
\set ON_ERROR_STOP on
begin;

do $$
declare
  a smallint;
  candle_event_time timestamptz;
  candle_id text;
  candle_hash text;
  candle_quality text;
  observation_quality text;
  prediction_versions jsonb;
  prediction_health jsonb;
  prediction_diagnostics jsonb;
begin
  select asset_id into a from cpx.assets where symbol = 'BTC';
  if a is null then raise exception 'FAIL: BTC seed asset missing'; end if;

  insert into cpx.market_candles (
    asset_id, source, interval_s, open_time, open, high, low, close, volume, run_key
  ) values (
    a, 'kraken', 900, '2026-12-13 00:00:00+00', 100, 102, 99, 101, 12, 'provenance-test'
  );

  select event_time, source_record_id, content_sha256, quality_status
    into candle_event_time, candle_id, candle_hash, candle_quality
    from cpx.market_candles
   where asset_id = a and source = 'kraken'
     and open_time = '2026-12-13 00:00:00+00' and revision = 0;

  if candle_event_time <> '2026-12-13 00:15:00+00'
     or candle_id is null or length(candle_hash) <> 64
     or candle_quality <> 'REVIEW_REQUIRED' then
    raise exception 'FAIL: candle provenance generated columns/defaults invalid';
  end if;

  insert into cpx.source_observations (
    source, dataset, record_key, request, payload, payload_sha256, run_key
  ) values (
    'sosovalue', 'news', 'provenance-test',
    '{"method":"GET","attribution":"Credit SoSoValue"}',
    '{"title":"test"}',
    encode(sha256(convert_to('{"title": "test"}'::text, 'UTF8')), 'hex'),
    'provenance-test'
  );

  select quality_status into observation_quality
    from cpx.source_observations
   where source = 'sosovalue' and dataset = 'news' and record_key = 'provenance-test';

  if observation_quality <> 'UNASSESSED' then
    raise exception 'FAIL: source observation quality default invalid';
  end if;

  insert into cpx.predictions (
    run_key, asset_id, horizon, status, created_at, information_cutoff,
    data_quality, reason
  ) values (
    'provenance-test', a, '1h', 'NO_PREDICTION', now(), now(),
    'TEST', 'provenance schema check'
  );

  select component_versions, component_health, diagnostics
    into prediction_versions, prediction_health, prediction_diagnostics
    from cpx.predictions
   where run_key = 'provenance-test' and asset_id = a and horizon = '1h';

  if jsonb_typeof(prediction_versions) <> 'object'
     or jsonb_typeof(prediction_health) <> 'object'
     or jsonb_typeof(prediction_diagnostics) <> 'object' then
    raise exception 'FAIL: forecast provenance JSON defaults invalid';
  end if;
end $$;

rollback;
do $
begin
  raise notice 'PASS: point-in-time provenance contract';
end $;
