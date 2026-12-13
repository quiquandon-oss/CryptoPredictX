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

-- A writer cannot accept or backdate a record on insert, and cannot change
-- the quality status after insert. Equal values give an equal content hash.
begin;

do $$
declare
  a smallint;
  q text;
  seen timestamptz;
  h0 text;
  h1 text;
  h2 text;
begin
  select asset_id into a from cpx.assets where symbol = 'BTC' order by asset_id limit 1;

  insert into cpx.market_candles (
    asset_id, source, interval_s, open_time, open, high, low, close, volume, run_key,
    quality_status, first_seen_at, ingested_at
  ) values (
    a, 'kraken', 900, '2026-12-13 02:00:00+00', 100, 102, 99, 101, 12, 'provenance-neg',
    'ACCEPTED', '2020-01-01 00:00:00+00', '2020-01-01 00:00:00+00'
  );
  select quality_status, first_seen_at, content_sha256 into q, seen, h0
    from cpx.market_candles
   where run_key = 'provenance-neg' and revision = 0;
  if q <> 'REVIEW_REQUIRED' then
    raise exception 'FAIL: insert can set candle quality_status to %', q;
  end if;
  if seen <> now() then
    raise exception 'FAIL: insert can set candle first_seen_at to %', seen;
  end if;

  -- Same values at another scale: same hash. Other values: other hash.
  insert into cpx.market_candles (
    asset_id, source, interval_s, open_time, revision, open, high, low, close, volume, run_key
  ) values (
    a, 'kraken', 900, '2026-12-13 02:00:00+00', 1, 100.0, 102.00, 99, 101, 12.000, 'provenance-neg'
  ), (
    a, 'kraken', 900, '2026-12-13 02:00:00+00', 2, 100, 102, 99, 101.5, 12, 'provenance-neg'
  );
  select content_sha256 into h1 from cpx.market_candles
   where run_key = 'provenance-neg' and revision = 1;
  select content_sha256 into h2 from cpx.market_candles
   where run_key = 'provenance-neg' and revision = 2;
  if h1 <> h0 or h2 = h0 then
    raise exception 'FAIL: candle content_sha256 is not a function of the stored values';
  end if;

  insert into cpx.source_observations (
    source, dataset, record_key, request, payload, payload_sha256, run_key,
    quality_status, first_seen_at
  ) values (
    'sosovalue', 'news', 'provenance-neg', '{"method":"GET"}', '{"title":"neg"}',
    encode(sha256(convert_to('{"title": "neg"}'::text, 'UTF8')), 'hex'), 'provenance-neg',
    'ACCEPTED', '2020-01-01 00:00:00+00'
  );
  select quality_status, first_seen_at into q, seen
    from cpx.source_observations where record_key = 'provenance-neg';
  if q <> 'UNASSESSED' or seen <> now() then
    raise exception 'FAIL: insert can set observation quality_status/first_seen_at (%, %)', q, seen;
  end if;

  perform set_config('role', 'cpx_writer', true);
  begin
    update cpx.market_candles set quality_status = 'ACCEPTED'
     where run_key = 'provenance-neg';
    raise exception 'FAIL: cpx_writer can update candle quality_status';
  exception when insufficient_privilege then
    null;
  end;
  begin
    update cpx.source_observations set quality_status = 'ACCEPTED'
     where record_key = 'provenance-neg';
    raise exception 'FAIL: cpx_writer can update observation quality_status';
  exception when insufficient_privilege then
    null;
  end;
end $$;

rollback;

do $$
begin
  raise notice 'PASS: point-in-time provenance contract';
end $$;
