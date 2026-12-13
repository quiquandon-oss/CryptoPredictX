-- CryptoPredict X: ingestion runner support (QUI-43, with QUI-35 sources).
-- Rules:
--   * Additive only. No data is deleted or rewritten.
--   * No asset rows here: the runner inserts missing assets itself.
--   * New objects get the same controls as 20261212170100 (RLS, least privilege).
--   * No secrets in this file.

-- 1. Hyperliquid sources (owner build requirement, QUI-34 comment 3cc7dcf3).
alter table cpx.market_candles drop constraint market_candles_source_check;
alter table cpx.market_candles add constraint market_candles_source_check
  check (source in ('kraken', 'binance', 'hyperliquid_perp', 'hyperliquid_spot'));

-- 2. Instrument mapping evidence. Append-only: a changed mapping is a new row.
create table cpx.instruments (
  instrument_id  bigserial primary key,
  asset_id       smallint not null references cpx.assets,
  source         text not null check (source in ('kraken', 'binance', 'hyperliquid_perp', 'hyperliquid_spot')),
  coin           text not null check (length(coin) between 1 and 32),
  base           text,
  quote          text,
  base_token_id  text,
  first_seen_at  timestamptz not null default now(),
  run_key        text not null
);
create unique index instruments_identity_idx
  on cpx.instruments (asset_id, source, coin, coalesce(base_token_id, ''));

-- 3. Run lease and fencing generation. A run that stops without finishing
--    can be taken over after lease_until. Each claim, retry and takeover
--    adds 1 to lease_gen. Every write of a run must give the generation it
--    holds (cpx.renew_lease, finish), so a worker that was taken over can no
--    longer write or finish the run. The advisory lock in cpx.try_lease is
--    transaction-scoped and cannot cover a run of many transactions.
alter table cpx.job_runs add column lease_until timestamptz;
alter table cpx.job_runs add column lease_gen bigint not null default 0;

-- 4. Claim a run slot. Returns (result, lease_gen). result is one of:
--    claimed     new slot, this caller owns it with lease_gen
--    retried     earlier attempt failed, this caller owns attempt n+1
--    taken_over  earlier attempt is still 'running' but its lease expired
--    busy        another caller holds a valid lease
--    done        slot is succeeded or skipped: do nothing
--    exhausted   3 attempts used: do nothing (the watchdog reports it)
--    The caller owns the run only for claimed, retried and taken_over.
create function cpx.claim_run(p_run_key text, p_job text, p_slot timestamptz,
                              p_code_version text, p_lease_s integer)
returns table (result text, lease_gen bigint)
language plpgsql volatile
set search_path = pg_catalog, cpx
as $$
declare r cpx.job_runs%rowtype;
begin
  if p_lease_s is null or p_lease_s < 30 or p_lease_s > 3600 then
    raise exception 'cpx: lease must be 30..3600 s';
  end if;
  insert into cpx.job_runs (run_key, job, slot_start, code_version, lease_until, lease_gen)
  values (p_run_key, p_job, p_slot, p_code_version, now() + make_interval(secs => p_lease_s), 1)
  on conflict (run_key) do nothing;
  if found then
    return query select 'claimed'::text, 1::bigint;
    return;
  end if;
  select * into r from cpx.job_runs j where j.run_key = p_run_key for update;
  if r.job <> p_job or r.slot_start <> p_slot then
    raise exception 'cpx: run key % does not match job and slot', p_run_key;
  end if;
  if r.status in ('succeeded', 'skipped') then
    return query select 'done'::text, r.lease_gen;
    return;
  end if;
  if r.status = 'running' and coalesce(r.lease_until, '-infinity') > now() then
    return query select 'busy'::text, r.lease_gen;
    return;
  end if;
  if r.attempts >= 3 then
    if r.status = 'running' then
      -- Fence the expired owner before the run is closed.
      update cpx.job_runs j
         set status = 'failed', finished_at = now(), lease_gen = r.lease_gen + 1,
             error = coalesce(j.error, 'lease expired on attempt 3')
       where j.run_key = p_run_key;
      return query select 'exhausted'::text, r.lease_gen + 1;
      return;
    end if;
    return query select 'exhausted'::text, r.lease_gen;
    return;
  end if;
  update cpx.job_runs j
     set attempts = r.attempts + 1, status = 'running', started_at = now(),
         finished_at = null, code_version = p_code_version,
         lease_until = now() + make_interval(secs => p_lease_s),
         lease_gen = r.lease_gen + 1
   where j.run_key = p_run_key;
  return query select (case when r.status = 'running' then 'taken_over' else 'retried' end)::text,
                      r.lease_gen + 1;
end $$;

-- 4b. Prove ownership inside the caller's transaction and extend the lease.
--     Raises SQLSTATE CPX01 if the run is not 'running' with this generation.
--     The row lock is held until the caller's transaction ends, so a takeover
--     waits for the caller's writes to commit and then fences them out.
create function cpx.renew_lease(p_run_key text, p_lease_gen bigint, p_lease_s integer)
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
     set lease_until = greatest(j.lease_until, now() + make_interval(secs => p_lease_s))
   where j.run_key = p_run_key and j.status = 'running' and j.lease_gen = p_lease_gen
  returning j.lease_until into u;
  if not found then
    raise exception using errcode = 'CPX01',
      message = format('cpx: lease lost for run %s (generation %s)', p_run_key, p_lease_gen);
  end if;
  return u;
end $$;

-- 5. Store one closed candle. Returns inserted, unchanged or revised.
--    A provider correction never overwrites: it adds revision n+1 and a
--    data-quality event with the old and new values.
--    A transaction-scoped advisory lock per candle identity serializes
--    concurrent writers of the same candle. Each statement below takes a new
--    snapshot (volatile function, read committed), so the second writer sees
--    the first writer's committed revision and does not collide on the key.
--    Callers that write many candles in one transaction must give them in
--    open_time order, so two writers take the locks in the same order.
create function cpx.put_candle(p_asset_id smallint, p_source text, p_interval_s integer,
                               p_open_time timestamptz, p_open numeric, p_high numeric,
                               p_low numeric, p_close numeric, p_volume numeric,
                               p_run_key text)
returns text
language plpgsql volatile
set search_path = pg_catalog, cpx
as $$
declare c cpx.market_candles%rowtype;
begin
  perform pg_advisory_xact_lock(hashtext('cpx.market_candles'),
    hashtext(format('%s|%s|%s|%s', p_asset_id, p_source, p_interval_s,
                    extract(epoch from p_open_time)::bigint)));
  select * into c from cpx.market_candles
   where asset_id = p_asset_id and source = p_source and interval_s = p_interval_s
     and open_time = p_open_time
   order by revision desc limit 1;
  if not found then
    insert into cpx.market_candles (asset_id, source, interval_s, open_time, revision,
                                    open, high, low, close, volume, run_key)
    values (p_asset_id, p_source, p_interval_s, p_open_time, 0,
            p_open, p_high, p_low, p_close, p_volume, p_run_key);
    return 'inserted';
  end if;
  -- Compare at the stored scale, so trailing zeros are not a revision.
  if c.open = p_open::numeric(24, 10) and c.high = p_high::numeric(24, 10)
     and c.low = p_low::numeric(24, 10) and c.close = p_close::numeric(24, 10)
     and c.volume = p_volume::numeric(30, 10) then
    return 'unchanged';
  end if;
  insert into cpx.market_candles (asset_id, source, interval_s, open_time, revision,
                                  open, high, low, close, volume, run_key)
  values (p_asset_id, p_source, p_interval_s, p_open_time, c.revision + 1,
          p_open, p_high, p_low, p_close, p_volume, p_run_key);
  insert into cpx.data_quality_events (asset_id, kind, detail)
  values (p_asset_id, 'candle_revision', jsonb_build_object(
    'source', p_source, 'interval_s', p_interval_s, 'open_time', p_open_time,
    'revision', c.revision + 1, 'run_key', p_run_key,
    'old', jsonb_build_object('o', c.open, 'h', c.high, 'l', c.low, 'c', c.close, 'v', c.volume),
    'new', jsonb_build_object('o', p_open, 'h', p_high, 'l', p_low, 'c', p_close, 'v', p_volume)));
  return 'revised';
end $$;

-- 5b. External source archive (owner build requirement: SoSoValue daily,
--     forward only). One row per received payload of one dataset and key.
--     The payload is kept as received. A changed payload for the same key is
--     a new revision, never an overwrite. Provenance: source time (event_date
--     or published_at when the source gives it), first_seen_at, ingested_at,
--     request description, payload hash and run key.
alter table cpx.job_runs drop constraint job_runs_job_check;
alter table cpx.job_runs add constraint job_runs_job_check
  check (job in ('ingest_15m', 'forecast_hourly', 'report_daily', 'archive_sosovalue_daily'));

create table cpx.source_observations (
  observation_id  bigserial primary key,
  source          text not null check (source in ('sosovalue')),
  dataset         text not null check (dataset ~ '^[a-z0-9_.-]{1,64}$'),
  record_key      text not null check (length(record_key) between 1 and 200),
  revision        integer not null default 0 check (revision >= 0),
  event_date      date,
  published_at    timestamptz,
  first_seen_at   timestamptz not null default now(),
  ingested_at     timestamptz not null default now(),
  request         jsonb not null,
  payload         jsonb not null,
  payload_sha256  text not null check (payload_sha256 ~ '^[0-9a-f]{64}$'),
  run_key         text not null,
  unique (source, dataset, record_key, revision)
);
create index source_observations_dataset_idx
  on cpx.source_observations (source, dataset, event_date);

-- Store one observation. Returns inserted, unchanged or revised.
create function cpx.put_observation(p_source text, p_dataset text, p_record_key text,
                                    p_event_date date, p_published_at timestamptz,
                                    p_request jsonb, p_payload jsonb, p_run_key text)
returns text
language plpgsql volatile
set search_path = pg_catalog, cpx
as $$
declare
  o cpx.source_observations%rowtype;
  -- jsonb text is normalized (key order, spacing), so equal content has an
  -- equal hash whatever the provider's key order was.
  p_payload_sha256 text := encode(sha256(convert_to(p_payload::text, 'UTF8')), 'hex');
begin
  perform pg_advisory_xact_lock(hashtext('cpx.source_observations'),
    hashtext(format('%s|%s|%s', p_source, p_dataset, p_record_key)));
  select * into o from cpx.source_observations
   where source = p_source and dataset = p_dataset and record_key = p_record_key
   order by revision desc limit 1;
  if not found then
    insert into cpx.source_observations (source, dataset, record_key, revision, event_date,
                                         published_at, request, payload, payload_sha256, run_key)
    values (p_source, p_dataset, p_record_key, 0, p_event_date, p_published_at,
            p_request, p_payload, p_payload_sha256, p_run_key);
    return 'inserted';
  end if;
  if o.payload_sha256 = p_payload_sha256 then
    return 'unchanged';
  end if;
  insert into cpx.source_observations (source, dataset, record_key, revision, event_date,
                                       published_at, first_seen_at, request, payload,
                                       payload_sha256, run_key)
  values (p_source, p_dataset, p_record_key, o.revision + 1, p_event_date, p_published_at,
          now(), p_request, p_payload, p_payload_sha256, p_run_key);
  insert into cpx.data_quality_events (asset_id, kind, detail)
  values (null, 'observation_revision', jsonb_build_object(
    'source', p_source, 'dataset', p_dataset, 'record_key', p_record_key,
    'revision', o.revision + 1, 'run_key', p_run_key,
    'old_sha256', o.payload_sha256, 'new_sha256', p_payload_sha256));
  return 'revised';
end $$;

-- 6. Access control for the new objects (same model as 20261212170100).
revoke all on cpx.instruments from public, anon, authenticated;
revoke all on sequence cpx.instruments_instrument_id_seq from public, anon, authenticated;
alter table cpx.instruments enable row level security;
alter table cpx.instruments force row level security;
grant select on cpx.instruments to cpx_reader;
create policy reader_select on cpx.instruments for select to cpx_reader using (true);
grant select, insert on cpx.instruments to cpx_writer;
grant usage on sequence cpx.instruments_instrument_id_seq to cpx_writer;
create policy writer_select on cpx.instruments for select to cpx_writer using (true);
create policy writer_insert on cpx.instruments for insert to cpx_writer with check (true);

-- The functions run with the caller's rights (security invoker). The writer
-- needs these job_runs columns to claim and take over a run.
grant update (started_at, code_version, lease_until, lease_gen) on cpx.job_runs to cpx_writer;

revoke all on cpx.source_observations from public, anon, authenticated;
revoke all on sequence cpx.source_observations_observation_id_seq from public, anon, authenticated;
alter table cpx.source_observations enable row level security;
alter table cpx.source_observations force row level security;
grant select on cpx.source_observations to cpx_reader;
create policy reader_select on cpx.source_observations for select to cpx_reader using (true);
grant select, insert on cpx.source_observations to cpx_writer;
grant usage on sequence cpx.source_observations_observation_id_seq to cpx_writer;
create policy writer_select on cpx.source_observations for select to cpx_writer using (true);
create policy writer_insert on cpx.source_observations for insert to cpx_writer with check (true);

revoke all on function cpx.claim_run(text, text, timestamptz, text, integer) from public, anon, authenticated;
revoke all on function cpx.put_candle(smallint, text, integer, timestamptz, numeric, numeric,
                                      numeric, numeric, numeric, text) from public, anon, authenticated;
revoke all on function cpx.renew_lease(text, bigint, integer) from public, anon, authenticated;
revoke all on function cpx.put_observation(text, text, text, date, timestamptz, jsonb, jsonb,
                                           text) from public, anon, authenticated;
grant execute on function cpx.claim_run(text, text, timestamptz, text, integer) to cpx_writer;
grant execute on function cpx.renew_lease(text, bigint, integer) to cpx_writer;
grant execute on function cpx.put_observation(text, text, text, date, timestamptz, jsonb, jsonb,
                                              text) to cpx_writer;
grant execute on function cpx.put_candle(smallint, text, integer, timestamptz, numeric, numeric,
                                         numeric, numeric, numeric, text) to cpx_writer;

insert into cpx.schema_version (version) values ('20261213140000');
