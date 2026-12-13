# Job runner (QUI-43, Claude part)

Crate: `crates/cpx-runner`. Binary: `cpx-runner`.

## Commands

| Command | Database | Network | Use |
|---|---|---|---|
| `cpx-runner tick` | yes | Hyperliquid; SoSoValue once a day | One scheduler tick. Run every 15 minutes. |
| `cpx-runner plan` | no | no | Print the current slots. |
| `cpx-runner resolve` | no | Hyperliquid | Print the instrument mapping. |
| `cpx-runner import-kraken-csv ASSET FILE` | yes | no | Store a Kraken OHLCVT 15-minute file. |

Exit code: 0 done, 1 run failed, 2 usage or configuration error.

Environment:

- `CPX_DATABASE_URL`: connection string. Set it only in the runtime host's
  secret store. Never put it in GitLab, Linear, Notion or chat.
- `CPX_DB_CA_FILE` (optional): PEM file with the database CA. Without it, the
  operating-system trust store is used.
- TLS is required. The certificate and host name are always verified.
  `sslmode=prefer` (the driver default) is changed to `require`, so there is
  no silent plaintext fallback. `sslmode=disable` is refused unless every
  host is a loopback address or a Unix socket. Only the CI test build
  (cargo feature `plaintext-test-db`, job `runner_db`) can use plaintext to
  its throw-away service container.
- `CPX_SOSOVALUE_API_KEY` (optional): SoSoValue Free-plan key. Set it only in
  the runtime host's secret store. It is sent only as the `x-soso-api-key`
  header. It is never logged, stored or put in an error. Without it, the
  daily archive is recorded as `skipped` with a "not configured" reason.
- The database role must be a member of `cpx_writer` only.

The scheduler is not chosen yet (open gate in QUI-34). GitLab CI only
validates. It does not run `tick`.

## Run ownership and fencing

- Each step of a tick is one run with its own key, claim and lease.
- `cpx.claim_run` returns a result and a **lease generation**. Each claim,
  retry and takeover adds 1 to the generation.
- Every data write of a run (candles, instruments, quality events, ledger
  rows, source observations) is one transaction that starts with
  `cpx.renew_lease(run_key, generation, lease_s)`. The call extends the lease
  and locks the run row until commit. If the generation is not current, it
  fails with SQLSTATE `CPX01` and nothing is written.
- `finish_run` updates the run only if the generation is current.
- So a worker that paused longer than its lease and was taken over cannot
  write or finish. It stops that run, records a `run_lease_lost` system
  event and leaves the run to the new owner. A takeover that starts during
  a write waits for the write to commit, then fences the old worker.
- The operator command `import-kraken-csv` is not a scheduled run. It has no
  lease. Its rows carry its own key.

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
   - Two writers of the same candle are serialized by a transaction-scoped
     advisory lock per candle identity. The second writer waits, then sees
     the first revision and stores the next one. Batches are written in
     open_time order, so writers take the locks in the same order.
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
4. **SoSoValue daily archive** (`archive_sosovalue_daily:<UTC day ms>`),
   once per UTC day, at or after 02:00 UTC, after the forecast step:
   - Datasets: only those with a contract proven by a working legacy
     integration (`cpx_ingest::sosovalue::DATASETS`). Today: `news`
     (`GET /openapi/v1/news`, from the CryptoPulse V1 Worker).
   - Each item is stored as received in `cpx.source_observations` with
     `first_seen_at`, `ingested_at`, the request description (no key), the
     SHA-256 of the normalized payload and the run key. A changed item is
     revision n+1 and an `observation_revision` event.
   - Quota (Free: 10,000 calls a month): at most 20 pages per dataset and
     3 attempts per page; paging stops at the first page without a new item.
     Worst case 60 calls a day (about 1,860 a month). No 15-minute polling.
   - A failure fails only this run. Later ticks of the same day retry it
     (3 attempts). Hyperliquid ingestion and the ledger are not affected.
   - The Free plan requires the credit "SoSoValue" in the product
     (`ATTRIBUTION`). QUI-40 shows it.

## Database changes (`20261213140000_cpx_ingest_runner.sql`)

- `market_candles.source` allows `hyperliquid_perp` and `hyperliquid_spot`.
- New table `cpx.instruments` with RLS, reader select, writer select and insert.
- `job_runs.lease_until` and `job_runs.lease_gen`. The writer can update
  `started_at`, `code_version`, `lease_until` and `lease_gen` in addition to
  the earlier columns.
- `job_runs.job` allows `archive_sosovalue_daily`.
- New table `cpx.source_observations` (append-only, RLS forced, reader
  select, writer select and insert).
- Functions `cpx.claim_run` (returns result and generation),
  `cpx.renew_lease`, `cpx.put_candle` (with the per-candle lock) and
  `cpx.put_observation`. All are security invoker with a fixed search_path,
  and only `cpx_writer` can execute them.

## Evidence

- Unit tests: `cargo test -p cpx-runner` (planner, retry, gaps, revisions,
  lease results, partial failure, no backdating).
- SQL tests: `tests/sql/test_runner.sql`.
- End-to-end on PostgreSQL as a `cpx_writer` member:
  `cargo test -p cpx-runner --features plaintext-test-db --test pg -- --ignored`
  (CI job `runner_db`). It includes: worker A taken over by worker B (A's
  candle, event, observation and finish are refused); two concurrent
  writers of one candle (the second waits and stores revision 2); the daily
  archive.

## Open items

- Scheduler and runtime host: owner decision (QUI-34).
- TLS provider: rustls `ring` stays for development (owner answer on
  QUI-43). Revisit only with a documented security requirement and build
  evidence.
- SoSoValue ETF flows, macro and supply datasets: add them to `DATASETS`
  when the request contract is verified (ChatGPT owns the SoSoValue connector
  design and quota plan; QUI-34 split).
- Source-time fields (`event_date`, `published_at`) are filled only when the
  verified contract names them. Today they are empty for news.
- Outcome resolution is QUI-37. Forecast models are QUI-38.
