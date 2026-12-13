-- CryptoPredict X: strict lease expiry fencing (QUI-43).
-- A worker must not resurrect its lease after the deadline, even when no
-- replacement worker has claimed the run yet. Once expired, only claim_run
-- may grant a new generation through retry/takeover.
create or replace function cpx.renew_lease(p_run_key text, p_lease_gen bigint, p_lease_s integer)
returns timestamptz
language plpgsql volatile
set search_path = pg_catalog, cpx
as $$
declare u timestamptz;
begin
  if p_lease_s is null or p_lease_s < 30 or p_lease_s > 3600 then
    raise exception 'cpx: lease must be 30..3600 s';
  end if;
  update cpx.job_runs j
     set lease_until = now() + make_interval(secs => p_lease_s)
   where j.run_key = p_run_key
     and j.status = 'running'
     and j.lease_gen = p_lease_gen
     and j.lease_until > now()
  returning j.lease_until into u;
  if not found then
    raise exception using errcode = 'CPX01',
      message = format('cpx: lease lost or expired for run %s (generation %s)', p_run_key, p_lease_gen);
  end if;
  return u;
end $$;

insert into cpx.schema_version (version) values ('20261213170000');
