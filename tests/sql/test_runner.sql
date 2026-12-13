-- Runner support tests (QUI-43). Run as a superuser after migrations and seed.
-- Every block raises an exception if the control fails.
\set ON_ERROR_STOP on

-- 1. Run claims and leases, as the writer role.
set role cpx_writer;
do $$
declare s timestamptz := '2026-12-13 14:00+00';
begin
  if cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v1', 60) <> 'claimed' then
    raise exception 'FAIL: first claim';
  end if;
  if cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v1', 60) <> 'busy' then
    raise exception 'FAIL: second claim with a valid lease must be busy';
  end if;
  begin
    perform cpx.claim_run('ingest_15m:t1', 'forecast_hourly', s, 'v1', 60);
    raise exception 'FAIL: key reused for another job';
  exception when raise_exception then
    if sqlerrm like 'FAIL%' then raise; end if;
  end;
  begin
    perform cpx.claim_run('ingest_15m:t9', 'ingest_15m', s, 'v1', 5);
    raise exception 'FAIL: lease below 30 s accepted';
  exception when raise_exception then
    if sqlerrm like 'FAIL%' then raise; end if;
  end;
  raise notice 'PASS: claim and busy';
end $$;
reset role;

-- Expire the lease (the owner simulates a stopped runner).
update cpx.job_runs set lease_until = now() - interval '1 s' where run_key = 'ingest_15m:t1';

set role cpx_writer;
do $$
declare s timestamptz := '2026-12-13 14:00+00'; n int;
begin
  if cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) <> 'taken_over' then
    raise exception 'FAIL: expired lease must be taken over';
  end if;
  select attempts into n from cpx.job_runs where run_key = 'ingest_15m:t1';
  if n <> 2 then raise exception 'FAIL: attempts after takeover = %', n; end if;
  update cpx.job_runs set status = 'failed', finished_at = now(), error = 'x'
   where run_key = 'ingest_15m:t1';
  if cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) <> 'retried' then
    raise exception 'FAIL: failed run must be retried';
  end if;
  update cpx.job_runs set status = 'failed', finished_at = now() where run_key = 'ingest_15m:t1';
  if cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) <> 'exhausted' then
    raise exception 'FAIL: fourth attempt must be refused';
  end if;
  if cpx.claim_run('ingest_15m:t2', 'ingest_15m', s + interval '15 min', 'v2', 60) <> 'claimed' then
    raise exception 'FAIL: claim t2';
  end if;
  update cpx.job_runs set status = 'succeeded', finished_at = now() where run_key = 'ingest_15m:t2';
  if cpx.claim_run('ingest_15m:t2', 'ingest_15m', s + interval '15 min', 'v2', 60) <> 'done' then
    raise exception 'FAIL: succeeded run must be done';
  end if;
  raise notice 'PASS: takeover, retry, exhausted, done';
end $$;
reset role;

-- An expired lease on attempt 3 is closed as failed.
set role cpx_writer;
select cpx.claim_run('ingest_15m:t3', 'ingest_15m', '2026-12-13 15:00+00', 'v1', 60);
reset role;
update cpx.job_runs set attempts = 3, lease_until = now() - interval '1 s' where run_key = 'ingest_15m:t3';
set role cpx_writer;
do $$ declare r text; begin
  r := cpx.claim_run('ingest_15m:t3', 'ingest_15m', '2026-12-13 15:00+00', 'v1', 60);
  if r <> 'exhausted' or (select status from cpx.job_runs where run_key = 'ingest_15m:t3') <> 'failed' then
    raise exception 'FAIL: stale attempt 3 not closed (%)', r;
  end if;
  raise notice 'PASS: stale attempt 3 closed as failed';
end $$;
reset role;

-- 2. Candle storage with revisions, as the writer role.
set role cpx_writer;
do $$
declare t timestamptz := '2026-12-13 10:00+00'; n int;
begin
  if cpx.put_candle(1::smallint, 'hyperliquid_perp', 900, t, 100.5, 101, 99, 100.25, 7, 'ingest_15m:c') <> 'inserted' then
    raise exception 'FAIL: insert';
  end if;
  if cpx.put_candle(1::smallint, 'hyperliquid_perp', 900, t, 100.50, 101.000, 99, 100.25, 7.0, 'ingest_15m:c') <> 'unchanged' then
    raise exception 'FAIL: same values with trailing zeros must be unchanged';
  end if;
  if cpx.put_candle(1::smallint, 'hyperliquid_perp', 900, t, 100.5, 101, 99, 100.3, 7, 'ingest_15m:c') <> 'revised' then
    raise exception 'FAIL: changed close must be a revision';
  end if;
  select count(*) into n from cpx.market_candles
   where asset_id = 1 and source = 'hyperliquid_perp' and open_time = t;
  if n <> 2 then raise exception 'FAIL: expected 2 revisions, got %', n; end if;
  select count(*) into n from cpx.data_quality_events where kind = 'candle_revision';
  if n <> 1 then raise exception 'FAIL: expected 1 revision event, got %', n; end if;
  if cpx.put_candle(1::smallint, 'hyperliquid_perp', 900, t, 100.5, 101, 99, 100.3, 7, 'ingest_15m:c') <> 'unchanged' then
    raise exception 'FAIL: latest revision must be the comparison base';
  end if;
  perform cpx.put_candle(2::smallint, 'hyperliquid_spot', 900, t, 1, 1, 1, 1, 0, 'ingest_15m:c');
  raise notice 'PASS: candle insert, unchanged, revised';
end $$;
do $$ begin
  perform cpx.put_candle(1::smallint, 'coinbase', 900, '2026-12-13 10:00+00', 1, 1, 1, 1, 1, 'x');
  raise exception 'FAIL: unknown source accepted';
exception when check_violation then raise notice 'PASS: source check';
end $$;
do $$ begin
  delete from cpx.market_candles;
  raise exception 'FAIL: writer can delete candles';
exception when insufficient_privilege then raise notice 'PASS: candle delete denied';
end $$;
reset role;

-- 3. Instruments: writer inserts, reader reads, anon is denied.
set role cpx_writer;
insert into cpx.instruments (asset_id, source, coin, base, quote, base_token_id, run_key)
values (1, 'hyperliquid_perp', 'BTC', null, null, null, 'ingest_15m:c')
on conflict (asset_id, source, coin, coalesce(base_token_id, '')) do nothing;
insert into cpx.instruments (asset_id, source, coin, base, quote, base_token_id, run_key)
values (1, 'hyperliquid_perp', 'BTC', null, null, null, 'ingest_15m:c2')
on conflict (asset_id, source, coin, coalesce(base_token_id, '')) do nothing;
do $$ begin
  update cpx.instruments set coin = 'X';
  raise exception 'FAIL: writer can update instruments';
exception when insufficient_privilege then raise notice 'PASS: instruments are append-only for the writer';
end $$;
reset role;
set role cpx_reader;
do $$ begin
  if (select count(*) from cpx.instruments) <> 1 then
    raise exception 'FAIL: reader must see exactly 1 instrument row';
  end if;
  raise notice 'PASS: reader sees instruments, duplicate ignored';
end $$;
reset role;
set role anon;
do $$ begin
  perform 1 from cpx.instruments;
  raise exception 'FAIL: anon can read instruments';
exception when insufficient_privilege then raise notice 'PASS: anon denied instruments';
end $$;
do $$ begin
  perform cpx.claim_run('x', 'ingest_15m', now(), 'v', 60);
  raise exception 'FAIL: anon can claim a run';
exception when insufficient_privilege then raise notice 'PASS: anon cannot claim';
end $$;
reset role;

select 'ALL RUNNER TESTS PASSED' as result;
