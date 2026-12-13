# Point-in-time provenance contract (QUI-36 / QUI-38)

## Candle provenance

- `open_time` remains the canonical bar-open key.
- `event_time` is trigger-maintained as `open_time + interval_s` and represents the canonical end of the bar.
- `source_record_id` is trigger-maintained and stable across revisions; `revision` remains separate.
- `content_sha256` is trigger-maintained and fingerprints canonical stored identity + OHLCV values. It is not a hash of the raw HTTP payload.
- `first_seen_at` records when this revision was first stored. The insert trigger always sets it to the database time `now()`; a value given by the writer is ignored. Existing `ingested_at` remains the ingestion timestamp. Historical rows keep `first_seen_at = ingested_at` from the backfill.
- `source_terms_version` is nullable until the exact provider terms version is recorded. Null does not imply permission.
- `quality_status` is always `REVIEW_REQUIRED` on insert; a value given by the writer is ignored. An update that changes the content hash sets it back to `REVIEW_REQUIRED`. `cpx_writer` has no UPDATE grant, so only the table owner can set `ACCEPTED`. A trusted quality gate must explicitly accept a candle before it can feed features. Rejected records should not be inserted into the canonical candle table.
- Not yet enforced: no feature or forecast reader filters on `quality_status` yet.
- Open owner decision: acceptance is now an in-place UPDATE of an append-only history table. An alternative is a separate append-only review table (record key, revision, content hash, status, reviewer, time). Decide before a quality gate is built.

## External observations

`source_observations` already contains source/dataset/record key/revision, event date, published time, first-seen time, ingested time, request description, payload and payload SHA-256. The migration adds `source_time`, `source_terms_version` and `quality_status`. The insert trigger always sets `first_seen_at` to `now()` and `quality_status` to `UNASSESSED`; values given by the writer are ignored. A missing provider publication time remains null; ingestion time must never be substituted.

For SoSoValue ETF rows, the verified provider `date` is stored as `event_date`. News publication time remains unknown until the actual provider payload field is evidenced.

## Forecast provenance

The immutable prediction ledger gains:
- `input_snapshot_sha256`: exact point-in-time input snapshot fingerprint.
- `feature_version`: version of horizon-specific feature generation.
- `component_versions`: Chronos, TimesFM and calibration versions/checkpoints.
- `component_health`: freshness/availability/quality of each required component.
- `calibration_version`: version of the probability calibration layer.
- `diagnostics`: context length, horizon steps, regime and quality/eligibility diagnostics.

Existing columns already include `information_cutoff`, `regime`, `data_quality` and `model_version`.

## Not yet closed

This is a schema foundation only. Current Rust ingestion does not yet populate all optional source metadata; the model worker does not yet create input snapshots, feature versions or component diagnostics; and no calibrated integrated forecasts are emitted. These fields must be populated and verified by QUI-35/36/37/38 before any forecast is promoted.

Do not infer `published_at`, terms version, or quality approval when the provider does not supply evidence. Point-in-time replay must use `information_cutoff` and source availability timestamps, and must reject any observation first seen after the cutoff.