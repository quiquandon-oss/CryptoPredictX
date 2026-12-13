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

-- 3. Run lease. A run that stops without finishing can be taken over after
--    lease_until. The advisory lock in cpx.try_lease is transaction-scoped and
--    cannot cover a run of many transactions.
alter table cpx.job_runs add column lease_until timestamptz;

-- 4. Claim a run slot. Returns one of:
--    claimed     new slot, this caller owns it
--    retried     earlier attempt failed, this caller owns attempt n+1
--    taken_over  earlier attempt is still 'running' but its lease expired
--    busy        another caller holds a valid lease
--    done        slot is succeeded or skipped: do nothing
--    exhausted   3 attempts used: do nothing (the watchdog reports it)
create function cpx.claim_run(p_run_key text, p_job text, p_slot timestamptz,
                              p_code_version text, p_lease_s integer)
returns text
language plpgsql volatile
set search_path = pg_catalog, cpx
as $$
declare r cpx.job_runs%rowtype;
begin
  if p_lease_s is null or p_lease_s < 30 or p_lease_s > 3600 then
    raise exception 'cpx: lease must be 30..3600 s';
  end if;
  insert into cpx.job_runs (run_key, job, slot_start, code_version, lease_until)
  values (p_run_key, p_job, p_slot, p_code_version, now() + make_interval(secs => p_lease_s))
  on conflict (run_key) do nothing;
  if found then
    return 'claimed';
  end if;
  select * into r from cpx.job_runs where run_key = p_run_key for update;
  if r.job <> p_job or r.slot_start <> p_slot then
    raise exception 'cpx: run key % does not match job and slot', p_run_key;
  end if;
  if r.status in ('succeeded', 'skipped') then
    return 'done';
  end if;
  if r.status = 'running' and coalesce(r.lease_until, '-infinity') > now() then
    return 'busy';
  end if;
  if r.attempts >= 3 then
    if r.status = 'running' then
      update cpx.job_runs
         set status = 'failed', finished_at = now(),
             error = coalesce(error, 'lease expired on attempt 3')
       where run_key = p_run_key;
    end if;
    return 'exhausted';
  end if;
  update cpx.job_runs
     set attempts = r.attempts + 1, status = 'running', started_at = now(),
         finished_at = null, code_version = p_code_version,
         lease_until = now() + make_interval(secs => p_lease_s)
   where run_key = p_run_key;
  return case when r.status = 'running' then 'taken_over' else 'retried' end;
end $$;

-- 5. Store one closed candle. Returns inserted, unchanged or revised.
--    A provider correction never overwrites: it adds revision n+1 and a
--    data-quality event with the old and new values.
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
grant update (started_at, code_version, lease_until) on cpx.job_runs to cpx_writer;

revoke all on function cpx.claim_run(text, text, timestamptz, text, integer) from public, anon, authenticated;
revoke all on function cpx.put_candle(smallint, text, integer, timestamptz, numeric, numeric,
                                      numeric, numeric, numeric, text) from public, anon, authenticated;
grant execute on function cpx.claim_run(text, text, timestamptz, text, integer) to cpx_writer;
grant execute on function cpx.put_candle(smallint, text, integer, timestamptz, numeric, numeric,
                                         numeric, numeric, numeric, text) to cpx_writer;

insert into cpx.schema_version (version) values ('20261213140000');
