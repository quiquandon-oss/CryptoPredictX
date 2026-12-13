-- Runner support tests (QUI-43). Run as a superuser after migrations and seed.
-- Every block raises an exception if the control fails.
\set ON_ERROR_STOP on

-- 1. Run claims and leases, as the writer role.
set role cpx_writer;
do $$
declare s timestamptz := '2026-12-13 14:00+00';
begin
  if (select c.result from cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v1', 60) c) <> 'claimed' then
    raise exception 'FAIL: first claim';
  end if;
  if (select c.result from cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v1', 60) c) <> 'busy' then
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
  if (select c.result from cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) c) <> 'taken_over' then
    raise exception 'FAIL: expired lease must be taken over';
  end if;
  select attempts into n from cpx.job_runs where run_key = 'ingest_15m:t1';
  if n <> 2 then raise exception 'FAIL: attempts after takeover = %', n; end if;
  update cpx.job_runs set status = 'failed', finished_at = now(), error = 'x'
   where run_key = 'ingest_15m:t1';
  if (select c.result from cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) c) <> 'retried' then
    raise exception 'FAIL: failed run must be retried';
  end if;
  update cpx.job_runs set status = 'failed', finished_at = now() where run_key = 'ingest_15m:t1';
  if (select c.result from cpx.claim_run('ingest_15m:t1', 'ingest_15m', s, 'v2', 60) c) <> 'exhausted' then
    raise exception 'FAIL: fourth attempt must be refused';
  end if;
  if (select c.result from cpx.claim_run('ingest_15m:t2', 'ingest_15m', s + interval '15 min', 'v2', 60) c) <> 'claimed' then
    raise exception 'FAIL: claim t2';
  end if;
  update cpx.job_runs set status = 'succeeded', finished_at = now() where run_key = 'ingest_15m:t2';
  if (select c.result from cpx.claim_run('ingest_15m:t2', 'ingest_15m', s + interval '15 min', 'v2', 60) c) <> 'done' then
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
  r := (select c.result from cpx.claim_run('ingest_15m:t3', 'ingest_15m', '2026-12-13 15:00+00', 'v1', 60) c);
  if r <> 'exhausted' or (select status from cpx.job_runs where run_key = 'ingest_15m:t3') <> 'failed' then
    raise exception 'FAIL: stale attempt 3 not closed (%)', r;
  end if;
  raise notice 'PASS: stale attempt 3 closed as failed';
end $$;
reset role;

-- 1b. Fencing generation: a worker that was taken over cannot write or finish.
set role cpx_writer;
do $$
declare s timestamptz := '2026-12-13 16:00+00'; a bigint; b bigint; r text;
begin
  select c.result, c.lease_gen into r, a from cpx.claim_run('ingest_15m:f1', 'ingest_15m', s, 'v1', 60) c;
  if r <> 'claimed' or a <> 1 then raise exception 'FAIL: first claim gen (%, %)', r, a; end if;
  perform cpx.renew_lease('ingest_15m:f1', a, 60);
  begin
    perform cpx.renew_lease('ingest_15m:f1', a + 1, 60);
    raise exception 'FAIL: wrong generation renewed';
  exception when sqlstate 'CPX01' then null;
  end;
  raise notice 'PASS: generation 1 owns the run, a wrong generation is refused';
end $$;
reset role;
update cpx.job_runs set lease_until = now() - interval '1 s' where run_key = 'ingest_15m:f1';
set role cpx_writer;
do $$
declare s timestamptz := '2026-12-13 16:00+00'; b bigint; r text; n int;
begin
  select c.result, c.lease_gen into r, b from cpx.claim_run('ingest_15m:f1', 'ingest_15m', s, 'v1', 60) c;
  if r <> 'taken_over' or b <> 2 then raise exception 'FAIL: takeover gen (%, %)', r, b; end if;
  -- Worker A (generation 1) resumes: it must be fenced out.
  begin
    perform cpx.renew_lease('ingest_15m:f1', 1, 60);
    raise exception 'FAIL: stale worker renewed after takeover';
  exception when sqlstate 'CPX01' then null;
  end;
  update cpx.job_runs set status = 'succeeded', finished_at = now()
   where run_key = 'ingest_15m:f1' and status = 'running' and lease_gen = 1;
  get diagnostics n = row_count;
  if n <> 0 then raise exception 'FAIL: stale worker finished the run'; end if;
  -- Worker B (generation 2) can renew and finish.
  perform cpx.renew_lease('ingest_15m:f1', b, 60);
  update cpx.job_runs set status = 'succeeded', finished_at = now()
   where run_key = 'ingest_15m:f1' and status = 'running' and lease_gen = b;
  get diagnostics n = row_count;
  if n <> 1 then raise exception 'FAIL: owner could not finish'; end if;
  begin
    perform cpx.renew_lease('ingest_15m:f1', b, 60);
    raise exception 'FAIL: finished run renewed';
  exception when sqlstate 'CPX01' then null;
  end;
  raise notice 'PASS: takeover fences the old generation; the new owner finishes';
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

-- 4. External source observations (SoSoValue archive), as the writer role.
set role cpx_writer;
do $$
declare n int;
begin
  if cpx.put_observation('sosovalue', 'news', 'n1', null, '2026-12-13 08:00+00',
       '{"path":"/x"}', '{"title":"a","id":1}', 'archive_sosovalue_daily:1') <> 'inserted' then
    raise exception 'FAIL: observation insert';
  end if;
  if cpx.put_observation('sosovalue', 'news', 'n1', null, '2026-12-13 08:00+00',
       '{"path":"/x"}', '{"id":1, "title":"a"}', 'archive_sosovalue_daily:2') <> 'unchanged' then
    raise exception 'FAIL: same payload (other key order) must be unchanged';
  end if;
  if cpx.put_observation('sosovalue', 'news', 'n1', null, '2026-12-13 08:00+00',
       '{"path":"/x"}', '{"title":"b","id":1}', 'archive_sosovalue_daily:2') <> 'revised' then
    raise exception 'FAIL: changed payload must be a revision';
  end if;
  select count(*) into n from cpx.source_observations
   where record_key = 'n1' and payload_sha256 ~ '^[0-9a-f]{64}$';
  if n <> 2 then raise exception 'FAIL: expected 2 observation revisions, got %', n; end if;
  select count(*) into n from cpx.data_quality_events where kind = 'observation_revision';
  if n <> 1 then raise exception 'FAIL: expected 1 observation revision event, got %', n; end if;
  begin
    perform cpx.put_observation('coinbase', 'news', 'n2', null, null, '{}', '{}', 'x');
    raise exception 'FAIL: unknown observation source accepted';
  exception when check_violation then null;
  end;
  begin
    update cpx.source_observations set payload = '{}';
    raise exception 'FAIL: writer can update observations';
  exception when insufficient_privilege then null;
  end;
  raise notice 'PASS: observation insert, unchanged, revised, append-only';
end $$;
reset role;
set role anon;
do $$ begin
  perform 1 from cpx.source_observations;
  raise exception 'FAIL: anon can read observations';
exception when insufficient_privilege then raise notice 'PASS: anon denied observations';
end $$;
do $$ begin
  perform cpx.renew_lease('x', 1, 60);
  raise exception 'FAIL: anon can renew a lease';
exception when insufficient_privilege then raise notice 'PASS: anon cannot renew';
end $$;
reset role;

select 'ALL RUNNER TESTS PASSED' as result;
