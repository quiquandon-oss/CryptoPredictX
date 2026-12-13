-- CryptoPredict X: point-in-time provenance contract (QUI-36/QUI-38).
-- Additive only. Existing rows remain valid; new writers must populate the
-- optional source/model metadata before any forecast is promoted.
--
-- Candle event_time is the canonical end of the bar (open + interval).
-- source_record_id is stable across revisions; content_sha256 fingerprints
-- the canonical stored candle values, not the raw HTTP response bytes.
alter table cpx.market_candles
  add column first_seen_at timestamptz not null default now(),
  add column event_time timestamptz generated always as
    (open_time + make_interval(secs => interval_s)) stored,
  add column source_record_id text generated always as
    (source || ':' || asset_id::text || ':' || interval_s::text || ':' ||
     (extract(epoch from open_time) * 1000)::bigint::text) stored,
  add column content_sha256 text generated always as
    (encode(sha256(convert_to(jsonb_build_object(
      'asset_id', asset_id,
      'source', source,
      'interval_s', interval_s,
      'open_time_epoch_ms', (extract(epoch from open_time) * 1000)::bigint,
      'open', open,
      'high', high,
      'low', low,
      'close', close,
      'volume', volume
    )::text, 'UTF8')), 'hex')) stored,
  add column source_terms_version text,
  add column quality_status text not null default 'ACCEPTED'
    check (quality_status in ('ACCEPTED', 'REVIEW_REQUIRED'));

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
