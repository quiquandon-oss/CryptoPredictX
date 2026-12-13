-- CryptoPredict X: point-in-time provenance contract (QUI-36/QUI-38).
-- Additive only. Existing rows remain valid; new writers must populate the
-- optional source/model metadata before any forecast is promoted.
--
-- Candle event_time is the canonical end of the bar (open + interval).
-- source_record_id is stable across revisions; content_sha256 fingerprints
-- the canonical stored candle values, not the raw HTTP response bytes.
alter table cpx.market_candles
  add column first_seen_at timestamptz,
  add column event_time timestamptz,
  add column source_record_id text,
  add column content_sha256 text,
  add column source_terms_version text,
  add column quality_status text not null default 'REVIEW_REQUIRED'
    check (quality_status in ('ACCEPTED', 'REVIEW_REQUIRED'));

-- Backfill first_seen_at from the existing ingestion timestamp. Do not assign
-- the migration time to historical rows, because that would rewrite history.
update cpx.market_candles
   set first_seen_at = ingested_at,
       event_time = open_time + make_interval(secs => interval_s),
       source_record_id = source || ':' || asset_id::text || ':' || interval_s::text || ':' ||
         (extract(epoch from open_time) * 1000)::bigint::text,
       content_sha256 = encode(sha256(convert_to(jsonb_build_object(
         'asset_id', asset_id,
         'source', source,
         'interval_s', interval_s,
         'open_time_epoch_ms', (extract(epoch from open_time) * 1000)::bigint,
         'open', open,
         'high', high,
         'low', low,
         'close', close,
         'volume', volume
       )::text, 'UTF8')), 'hex');

alter table cpx.market_candles
  alter column first_seen_at set not null,
  alter column event_time set not null,
  alter column source_record_id set not null,
  alter column content_sha256 set not null;

-- Trigger-maintained rather than generated: PostgreSQL classifies timestamptz
-- arithmetic as non-immutable, so a generated event_time column is invalid.
create function cpx.set_market_candle_provenance()
returns trigger
language plpgsql
set search_path = pg_catalog, cpx
as $$
begin
  -- Point-in-time: the database, not the writer, records when a revision was
  -- first seen, and a new revision always starts as REVIEW_REQUIRED. A writer
  -- cannot backdate a candle or accept it on insert.
  if tg_op = 'INSERT' then
    new.first_seen_at := now();
    new.quality_status := 'REVIEW_REQUIRED';
  end if;
  new.event_time := new.open_time + make_interval(secs => new.interval_s);
  new.source_record_id := new.source || ':' || new.asset_id::text || ':' ||
    new.interval_s::text || ':' ||
    (extract(epoch from new.open_time) * 1000)::bigint::text;
  new.content_sha256 := encode(sha256(convert_to(jsonb_build_object(
    'asset_id', new.asset_id,
    'source', new.source,
    'interval_s', new.interval_s,
    'open_time_epoch_ms', (extract(epoch from new.open_time) * 1000)::bigint,
    'open', new.open,
    'high', new.high,
    'low', new.low,
    'close', new.close,
    'volume', new.volume
  )::text, 'UTF8')), 'hex');
  -- Changed values are not the values that were reviewed.
  if tg_op = 'UPDATE' and new.content_sha256 is distinct from old.content_sha256 then
    new.quality_status := 'REVIEW_REQUIRED';
  end if;
  return new;
end $$;

create trigger market_candles_provenance
before insert or update of asset_id, source, interval_s, open_time, open, high, low, close, volume
on cpx.market_candles
for each row execute function cpx.set_market_candle_provenance();

create index market_candles_source_record_idx
  on cpx.market_candles (source_record_id, revision);

-- SoSoValue observations already carry event_date, published_at, first_seen_at,
-- ingested_at, record_key, payload hash and request metadata. Add explicit
-- source-time/terms/quality slots without guessing provider fields.
alter table cpx.source_observations
  add column source_time timestamptz,
  add column source_terms_version text,
  add column quality_status text not null default 'UNASSESSED'
    check (quality_status in ('UNASSESSED', 'ACCEPTED', 'REVIEW_REQUIRED', 'REJECTED'));

-- Same rule as candles: the database sets first_seen_at, and a new
-- observation is always UNASSESSED. The writer cannot set either on insert.
-- cpx_writer has no UPDATE grant on this table; only the owner can assess.
create function cpx.set_source_observation_provenance()
returns trigger
language plpgsql
set search_path = pg_catalog, cpx
as $$
begin
  new.first_seen_at := now();
  new.quality_status := 'UNASSESSED';
  return new;
end $$;

create trigger source_observations_provenance
before insert on cpx.source_observations
for each row execute function cpx.set_source_observation_provenance();

-- Forecast ledger must be able to identify the exact input and every component
-- used by a future integrated model. Defaults preserve existing NO_PREDICTION
-- and baseline rows; the worker/ensemble must populate these before promotion.
alter table cpx.predictions
  add column input_snapshot_sha256 text
    check (input_snapshot_sha256 is null or input_snapshot_sha256 ~ '^[0-9a-f]{64}$'),
  add column feature_version text,
  add column component_versions jsonb not null default '{}'::jsonb
    check (jsonb_typeof(component_versions) = 'object'),
  add column component_health jsonb not null default '{}'::jsonb
    check (jsonb_typeof(component_health) = 'object'),
  add column calibration_version text,
  add column diagnostics jsonb not null default '{}'::jsonb
    check (jsonb_typeof(diagnostics) = 'object');

comment on column cpx.market_candles.event_time is
  'Canonical bar end time: open_time + interval_s; forming bars are excluded.';
comment on column cpx.market_candles.source_record_id is
  'Stable candle identity across revisions; revision remains a separate column.';
comment on column cpx.market_candles.content_sha256 is
  'SHA-256 of canonical stored candle identity and OHLCV values, not raw provider bytes.';
comment on column cpx.market_candles.source_terms_version is
  'Nullable until the exact provider terms version is recorded; null is not proof of permission.';
comment on column cpx.source_observations.source_time is
  'Exact source timestamp only when the provider supplies one; never inferred from ingested_at.';
comment on column cpx.source_observations.source_terms_version is
  'Nullable until provider terms version is recorded.';
comment on column cpx.predictions.input_snapshot_sha256 is
  'SHA-256 of the exact point-in-time input snapshot used by the forecast.';
comment on column cpx.predictions.component_versions is
  'Version/checkpoint identifiers for Chronos, TimesFM and any calibration/feature components.';
comment on column cpx.predictions.component_health is
  'Per-component availability, freshness and quality state at forecast time.';
comment on column cpx.predictions.diagnostics is
  'Auditable forecast diagnostics, including horizon windows, regime and quality gates.';

insert into cpx.schema_version (version) values ('20261213180000');
