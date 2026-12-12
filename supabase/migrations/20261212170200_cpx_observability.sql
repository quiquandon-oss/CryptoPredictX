-- CryptoPredict X: storage observability and retention.
-- Supabase Free: 500 MB database quota AND a separate fixed disk (2 GB per
-- ChatGPT review 85dea3ce; read-only at 95%). Monitor both. WAL size needs
-- pg_ls_waldir(), which needs elevated privileges: it is read by the
-- owner-run preflight, not by application roles.

create view cpx.storage_usage as
select
  pg_database_size(current_database())                      as database_bytes,
  500 * 1024 * 1024                                          as quota_bytes,
  round(100.0 * pg_database_size(current_database()) / (500 * 1024 * 1024), 1) as quota_pct,
  (select coalesce(sum(pg_total_relation_size(c.oid)), 0)
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'cpx' and c.relkind in ('r', 'm'))      as cpx_bytes;

create view cpx.table_sizes as
select c.relname as table_name,
       pg_total_relation_size(c.oid) as total_bytes,
       c.reltuples::bigint as approx_rows
  from pg_class c join pg_namespace n on n.oid = c.relnamespace
 where n.nspname = 'cpx' and c.relkind = 'r'
 order by 2 desc;

revoke all on cpx.storage_usage, cpx.table_sizes from public, anon, authenticated;
grant select on cpx.storage_usage, cpx.table_sizes to cpx_reader, cpx_writer;

-- Retention: operational logs only. The ledger, candles and outcomes are never deleted here.
create function cpx.apply_retention(p_keep_days integer default 90) returns integer
language plpgsql as $$
declare n integer := 0; m integer;
begin
  if p_keep_days < 30 then
    raise exception 'cpx: keep at least 30 days';
  end if;
  delete from cpx.system_events where occurred_at < now() - make_interval(days => p_keep_days);
  get diagnostics m = row_count; n := n + m;
  delete from cpx.data_quality_events where occurred_at < now() - make_interval(days => p_keep_days);
  get diagnostics m = row_count; n := n + m;
  delete from cpx.job_runs where finished_at < now() - make_interval(days => p_keep_days);
  get diagnostics m = row_count; n := n + m;
  return n;
end $$;
revoke all on function cpx.apply_retention(integer) from public, anon, authenticated;

insert into cpx.schema_version (version) values ('20261212170200');
