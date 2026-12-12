-- Security and ledger tests. Run as a superuser after migrations and seed.
-- Every block raises an exception if the control fails.
\set ON_ERROR_STOP on

-- 1. anon and authenticated cannot read the schema.
set role anon;
do $$ begin
  perform 1 from cpx.predictions limit 1;
  raise exception 'FAIL: anon can read cpx.predictions';
exception when insufficient_privilege then raise notice 'PASS: anon denied';
end $$;
reset role;
set role authenticated;
do $$ begin
  perform 1 from cpx.market_candles limit 1;
  raise exception 'FAIL: authenticated can read cpx.market_candles';
exception when insufficient_privilege then raise notice 'PASS: authenticated denied';
end $$;
reset role;

-- 2. reader can read, cannot write.
set role cpx_reader;
do $$ begin
  if (select count(*) from cpx.predictions) = 0 then
    raise exception 'FAIL: reader sees no rows (RLS policy missing)';
  end if;
  raise notice 'PASS: reader can read';
  insert into cpx.system_events (kind) values ('x');
  raise exception 'FAIL: reader can insert';
exception when insufficient_privilege then raise notice 'PASS: reader cannot write';
end $$;
reset role;

-- 3. writer can insert, cannot update or delete the ledger.
set role cpx_writer;
do $$ begin
  insert into cpx.system_events (kind) values ('writer-test');
  raise notice 'PASS: writer can insert';
end $$;
do $$ begin
  update cpx.predictions set p_up = 0.9 where horizon = '1h';
  raise exception 'FAIL: writer can update predictions';
exception when insufficient_privilege then raise notice 'PASS: prediction update denied';
end $$;
do $$ begin
  delete from cpx.prediction_outcomes;
  raise exception 'FAIL: writer can delete outcomes';
exception when insufficient_privilege then raise notice 'PASS: outcome delete denied';
end $$;
reset role;

-- 4. Even the owner cannot change the ledger (trigger, not only grants).
do $$ begin
  update cpx.predictions set p_up = 0.9 where horizon = '1h';
  raise exception 'FAIL: owner can update predictions';
exception when insufficient_privilege then raise notice 'PASS: owner update blocked by trigger';
end $$;
do $$ begin
  truncate cpx.predictions cascade;
  raise exception 'FAIL: owner can truncate predictions';
exception when insufficient_privilege then raise notice 'PASS: truncate blocked';
end $$;

-- 5. Retry of the same slot cannot duplicate a ledger row.
do $$ begin
  insert into cpx.predictions (run_key, asset_id, horizon, status, created_at, data_quality, reason)
  values ('forecast_hourly:fixture', 1, '4h', 'NO_PREDICTION', now(), 'stale', 'retry');
  raise exception 'FAIL: duplicate ledger row accepted';
exception when unique_violation then raise notice 'PASS: idempotent ledger';
end $$;

-- 6. Probabilities must sum to 1; NO_PREDICTION cannot carry probabilities.
do $$ begin
  insert into cpx.predictions (run_key, asset_id, horizon, status, created_at, information_cutoff,
    p_down, p_neutral, p_up, confidence, model_version, data_quality)
  values ('forecast_hourly:bad', 1, '1h', 'FORECAST', now(), now(), 0.5, 0.5, 0.5, 0.5, 'baseline-uniform', 'ok');
  raise exception 'FAIL: bad probabilities accepted';
exception when check_violation then raise notice 'PASS: probability check';
end $$;

-- 7. Unfinished-candle protection is in the Rust core; here: OHLC consistency.
do $$ begin
  insert into cpx.market_candles (asset_id, source, interval_s, open_time, open, high, low, close, volume, run_key)
  values (1, 'kraken', 900, '2026-12-03', 100, 99, 98, 100, 1, 'x');
  raise exception 'FAIL: inconsistent candle accepted';
exception when check_violation then raise notice 'PASS: candle range check';
end $$;

-- 8. Observability views work for the reader.
set role cpx_reader;
do $$ begin
  if (select database_bytes from cpx.storage_usage) <= 0 then
    raise exception 'FAIL: storage_usage';
  end if;
  raise notice 'PASS: storage_usage readable';
end $$;
reset role;

select 'ALL SECURITY TESTS PASSED' as result;
