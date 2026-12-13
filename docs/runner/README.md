# Job runner (QUI-43, Claude part)

Crate: `crates/cpx-runner`. Binary: `cpx-runner`.

## Commands

| Command | Database | Network | Use |
|---|---|---|---|
| `cpx-runner tick` | yes | Hyperliquid | One scheduler tick. Run every 15 minutes. |
| `cpx-runner plan` | no | no | Print the current slots. |
| `cpx-runner resolve` | no | Hyperliquid | Print the instrument mapping. |
| `cpx-runner import-kraken-csv ASSET FILE` | yes | no | Store a Kraken OHLCVT 15-minute file. |

Exit code: 0 done, 1 run failed, 2 usage or configuration error.

Environment:

- `CPX_DATABASE_URL`: connection string. Set it only in the runtime host's
  secret store. Never put it in GitLab, Linear, Notion or chat.
- `CPX_DB_CA_FILE` (optional): PEM file with the database CA. Without it, the
  operating-system trust store is used. TLS is always on, except when the URL
  has `sslmode=disable` (local test databases only).
- The database role must be a member of `cpx_writer` only.

The scheduler is not chosen yet (open gate in QUI-34). GitLab CI only
validates. It does not run `tick`.

## What one tick does

1. **Ingest** the current 15-minute slot (`ingest_15m:<slot ms>`):
   - Claim the slot with `cpx.claim_run`. Lease 600 s. Maximum 3 attempts.
     A second runner gets `busy`. A finished slot gets `done`.
   - Resolve the Hyperliquid instruments from live metadata. Record them in
     `cpx.instruments` (append-only evidence).
   - For each instrument: read from the latest stored bar minus 2 bars (first
     run: 5,000 bars, about 52 days). Validate. Store with `cpx.put_candle`.
   - The forming bar is not stored. A gap is recorded as a `candle_gap`
     event and is not filled. A changed bar becomes revision n+1 and a
     `candle_revision` event. History is not overwritten.
   - Transient errors (transport, 429, 5xx) are retried 3 times at most.
     A failure of one instrument is a system event. It does not stop the
     others. The run fails only if all instruments fail.
2. **Missed hourly slots** are recorded as `skipped` with the reason
   `missed: not backdated`. A missed slot is never computed later.
3. **Forecast** the current hourly slot only if the tick starts at most
   10 minutes after the slot start:
   - One ledger row per asset and horizon (5 x 3 = 15 rows).
   - `information_cutoff` = slot start. `created_at` = slot start.
   - If the latest closed perpetual bar ends before the slot start, the row
     is NO_PREDICTION with `data_quality = 'stale'`.
   - Until QUI-38 integrates the models, every row is NO_PREDICTION with the
     reason `forecast components not integrated (QUI-38)`. A forecast is
     never invented. A forecaster output that fails validation becomes
     NO_PREDICTION.

## Database changes (`20261213140000_cpx_ingest_runner.sql`)

- `market_candles.source` allows `hyperliquid_perp` and `hyperliquid_spot`.
- New table `cpx.instruments` with RLS, reader select, writer select and insert.
- `job_runs.lease_until`. The writer can update `started_at`, `code_version`
  and `lease_until` in addition to the earlier columns.
- Functions `cpx.claim_run` and `cpx.put_candle` (security invoker, execute
  for `cpx_writer` only).

## Evidence

- Unit tests: `cargo test -p cpx-runner` (planner, retry, gaps, revisions,
  lease results, partial failure, no backdating).
- SQL tests: `tests/sql/test_runner.sql`.
- End-to-end on PostgreSQL as a `cpx_writer` member:
  `cargo test -p cpx-runner --test pg -- --ignored` (CI job `runner_db`).

## Open items

- Scheduler and runtime host: owner decision (QUI-34).
- TLS provider: rustls `ring` is marked deprecated (no post-quantum key
  exchange). Change to `aws-lc-rs` before production. This needs a C and
  CMake build in CI.
- Outcome resolution is QUI-37. Forecast models are QUI-38.
