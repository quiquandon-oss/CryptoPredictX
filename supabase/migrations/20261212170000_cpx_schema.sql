-- CryptoPredict X: initial schema (Notion §9).
-- Target: Supabase Free (PostgreSQL 15+) and plain PostgreSQL 16 for local tests.
-- Rules:
--   * All application objects live in schema cpx.
--   * Predictions and outcomes are immutable (trigger below).
--   * Features are recomputed from candles and are NOT stored (storage quota).
--   * No secrets in this file. Role passwords are set outside migrations.

create schema if not exists cpx;

-- Local PostgreSQL has no Supabase API roles. Create them as NOLOGIN so the
-- same REVOKE statements work locally and on Supabase.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'anon') then
    create role anon nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'authenticated') then
    create role authenticated nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'cpx_writer') then
    create role cpx_writer nologin;
  end if;
  if not exists (select 1 from pg_roles where rolname = 'cpx_reader') then
    create role cpx_reader nologin;
  end if;
end $$;

create table cpx.schema_version (
  version     text primary key,
  applied_at  timestamptz not null default now()
);

create table cpx.assets (
  asset_id    smallserial primary key,
  symbol      text not null unique check (symbol ~ '^[A-Z0-9]{2,15}$'),
  name        text not null,
  is_stable   boolean not null default false,
  created_at  timestamptz not null default now()
);

create table cpx.universe_snapshots (
  snapshot_id  bigserial primary key,
  taken_at     timestamptz not null,
  method       text not null,
  members      smallint[] not null,
  source_note  text,
  unique (taken_at, method)
);

-- Candles: one row per (asset, source, interval, open_time, revision).
-- A correction inserts a new revision; history is never overwritten.
create table cpx.market_candles (
  asset_id     smallint not null references cpx.assets,
  source       text not null check (source in ('kraken', 'binance')),
  interval_s   integer not null check (interval_s > 0),
  open_time    timestamptz not null,
  revision     smallint not null default 0 check (revision >= 0),
  open         numeric(24, 10) not null check (open > 0),
  high         numeric(24, 10) not null check (high > 0),
  low          numeric(24, 10) not null check (low > 0),
  close        numeric(24, 10) not null check (close > 0),
  volume       numeric(30, 10) not null check (volume >= 0),
  ingested_at  timestamptz not null default now(),
  run_key      text not null,
  primary key (asset_id, source, interval_s, open_time, revision),
  check (high >= greatest(open, close) and low <= least(open, close))
);

create table cpx.market_regimes (
  asset_id     smallint not null references cpx.assets,
  as_of        timestamptz not null,
  regime       text not null,
  method       text not null,
  primary key (asset_id, as_of, method)
);

create table cpx.model_registry (
  model_version  text primary key,
  feature_set    text not null,
  family         text not null,
  params         jsonb not null,
  trained_from   timestamptz not null,
  trained_to     timestamptz not null,
  git_sha        text not null check (git_sha ~ '^[0-9a-f]{40}$'),
  status         text not null default 'experimental'
                 check (status in ('experimental', 'promoted', 'retired')),
  created_at     timestamptz not null default now()
);

create table cpx.training_runs (
  run_id         bigserial primary key,
  model_version  text not null references cpx.model_registry,
  started_at     timestamptz not null,
  finished_at    timestamptz,
  ci_pipeline_id bigint,
  metrics        jsonb
);

-- Immutable forecast ledger.
create table cpx.predictions (
  prediction_id        bigserial primary key,
  run_key              text not null,
  asset_id             smallint not null references cpx.assets,
  horizon              text not null check (horizon in ('1h', '4h', '24h')),
  status               text not null check (status in ('FORECAST', 'NO_PREDICTION')),
  created_at           timestamptz not null,
  executed_at          timestamptz not null default now(),
  information_cutoff   timestamptz,
  p_down               double precision,
  p_neutral            double precision,
  p_up                 double precision,
  confidence           double precision,
  model_version        text references cpx.model_registry,
  regime               text,
  data_quality         text not null,
  reason               text,
  -- one ledger row per slot, asset and horizon: retries cannot duplicate
  unique (run_key, asset_id, horizon),
  check (
    (status = 'FORECAST'
       and p_down is not null and p_neutral is not null and p_up is not null
       and abs(p_down + p_neutral + p_up - 1) < 1e-9
       and information_cutoff is not null and model_version is not null)
    or
    (status = 'NO_PREDICTION' and reason is not null
       and p_down is null and p_neutral is null and p_up is null)
  )
);

create table cpx.prediction_outcomes (
  prediction_id  bigint primary key references cpx.predictions,
  resolved_at    timestamptz not null,
  outcome        text not null check (outcome in ('DOWN', 'NEUTRAL', 'UP')),
  rule_version   text not null
);

create table cpx.model_metrics (
  model_version  text not null references cpx.model_registry,
  horizon        text not null,
  window_end     timestamptz not null,
  metric         text not null,
  value          double precision not null,
  primary key (model_version, horizon, window_end, metric)
);

create table cpx.data_quality_events (
  event_id     bigserial primary key,
  occurred_at  timestamptz not null default now(),
  asset_id     smallint references cpx.assets,
  kind         text not null,
  detail       jsonb not null default '{}'
);

create table cpx.system_events (
  event_id     bigserial primary key,
  occurred_at  timestamptz not null default now(),
  kind         text not null,
  detail       jsonb not null default '{}'
);

-- Job runs: idempotency key is unique; a lease prevents overlap.
create table cpx.job_runs (
  run_key      text primary key,
  job          text not null check (job in ('ingest_15m', 'forecast_hourly', 'report_daily')),
  slot_start   timestamptz not null,
  started_at   timestamptz not null default now(),
  finished_at  timestamptz,
  status       text not null default 'running'
               check (status in ('running', 'succeeded', 'failed', 'skipped')),
  attempts     smallint not null default 1 check (attempts between 1 and 3),
  code_version text not null,
  watermark    timestamptz,
  error        text
);

create index market_candles_time_idx on cpx.market_candles (open_time);
create index predictions_asset_time_idx on cpx.predictions (asset_id, created_at);

-- Immutability: forecasts and outcomes cannot change or disappear.
create function cpx.forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception 'cpx: % on %.% is not allowed (immutable ledger)',
    tg_op, tg_table_schema, tg_table_name
    using errcode = 'insufficient_privilege';
end $$;

create trigger predictions_immutable
  before update or delete on cpx.predictions
  for each row execute function cpx.forbid_change();
create trigger predictions_no_truncate
  before truncate on cpx.predictions
  for each statement execute function cpx.forbid_change();
create trigger outcomes_immutable
  before update or delete on cpx.prediction_outcomes
  for each row execute function cpx.forbid_change();
create trigger outcomes_no_truncate
  before truncate on cpx.prediction_outcomes
  for each statement execute function cpx.forbid_change();

-- Lease: take a transaction-scoped advisory lock for a job slot.
-- Returns false if another run holds the slot.
create function cpx.try_lease(p_run_key text) returns boolean
language sql volatile as $$
  select pg_try_advisory_xact_lock(hashtextextended(p_run_key, 0))
$$;

insert into cpx.schema_version (version) values ('20261212170000');
