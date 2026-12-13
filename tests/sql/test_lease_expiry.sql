-- A lease cannot be renewed after its deadline, even before takeover.
-- Run as a superuser after migrations and seed.
\set ON_ERROR_STOP on
set role cpx_writer;
do $$
declare
  s timestamptz := '2026-12-13 18:00+00';
  g bigint;
begin
  select c.lease_gen into g
    from cpx.claim_run('ingest_15m:expired-renewal', 'ingest_15m', s, 'test', 60) c;
  if g is null or g <> 1 then
    raise exception 'FAIL: expected initial generation 1, got %', g;
  end if;
  update cpx.job_runs
     set lease_until = now() - interval '1 second'
   where run_key = 'ingest_15m:expired-renewal';
  begin
    perform cpx.renew_lease('ingest_15m:expired-renewal', g, 60);
    raise exception 'FAIL: expired lease was renewed before takeover';
  exception when sqlstate 'CPX01' then
    null;
  end;
  raise notice 'PASS: expired lease cannot be renewed before takeover';
end $$;
reset role;
select 'LEASE EXPIRY TEST PASSED' as result;
