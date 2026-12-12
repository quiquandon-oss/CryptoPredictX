-- CryptoPredict X: access control.
-- Owner decision 12 Dec 2026: the Supabase database endpoint may be public.
-- Controls: no access for anon/authenticated, RLS everywhere, least-privilege roles.

revoke all on schema cpx from public, anon, authenticated;
revoke all on all tables in schema cpx from public, anon, authenticated;
revoke all on all sequences in schema cpx from public, anon, authenticated;
revoke all on all functions in schema cpx from public, anon, authenticated;
alter default privileges in schema cpx revoke all on tables from public, anon, authenticated;
alter default privileges in schema cpx revoke all on sequences from public, anon, authenticated;
alter default privileges in schema cpx revoke all on functions from public, anon, authenticated;

-- RLS on every table. With no policy for a role, that role sees no rows.
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'cpx' loop
    execute format('alter table cpx.%I enable row level security', t.tablename);
    execute format('alter table cpx.%I force row level security', t.tablename);
  end loop;
end $$;

-- Reader: select only.
grant usage on schema cpx to cpx_reader;
grant select on all tables in schema cpx to cpx_reader;
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'cpx' loop
    execute format('create policy reader_select on cpx.%I for select to cpx_reader using (true)', t.tablename);
  end loop;
end $$;

-- Writer: insert into ingestion and ledger tables; update only job_runs.
grant usage on schema cpx to cpx_writer;
grant select on all tables in schema cpx to cpx_writer;
grant insert on cpx.market_candles, cpx.market_regimes, cpx.predictions,
  cpx.prediction_outcomes, cpx.data_quality_events, cpx.system_events,
  cpx.job_runs, cpx.universe_snapshots, cpx.assets to cpx_writer;
grant update (finished_at, status, attempts, watermark, error) on cpx.job_runs to cpx_writer;
grant usage on all sequences in schema cpx to cpx_writer;
grant execute on function cpx.try_lease(text) to cpx_writer;
do $$
declare t record;
begin
  for t in select tablename from pg_tables where schemaname = 'cpx' loop
    execute format('create policy writer_select on cpx.%I for select to cpx_writer using (true)', t.tablename);
    execute format('create policy writer_insert on cpx.%I for insert to cpx_writer with check (true)', t.tablename);
  end loop;
end $$;
create policy writer_update on cpx.job_runs for update to cpx_writer using (true) with check (true);

insert into cpx.schema_version (version) values ('20261212170100');
