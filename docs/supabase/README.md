# Supabase + Rust preparation (QUI-34)

Status: **preparation only**. No Supabase project, cloud resource, billing setting or credential exists. Nothing in this branch is deployed.

Owner decisions in force (Linear QUI-34):

- Supabase Free is the PostgreSQL direction. Preferred region: Frankfurt (`eu-central-1`).
- Rust is the application language.
- 12 Dec 2026, 17:16 UTC: the owner accepts a public database endpoint ("I agree to go public"). Access controls below stay mandatory.
- EUR 0 recurring cost. No GitHub, Cloudflare, Oracle or Google Cloud. No automatic trading.

## 1. Repository layout

| Path | Content |
|---|---|
| `crates/cpx-core` | Pure Rust core: candle validation, features, softmax model, forecast contract, job slots. No I/O. Compiles to Wasm. |
| `crates/cpx-wasm` | Wasm boundary. JSON in, JSON out. Raw C ABI, no wasm-bindgen. |
| `supabase/migrations` | Schema `cpx`, immutable ledger, roles, RLS, storage views, retention. |
| `supabase/functions/cpx-forecast` | Deno/TypeScript Edge Function wrapper. PoC skeleton, not deployed. |
| `scripts/backup` | Encrypted backup, restore test, local round trip. |
| `tests/sql`, `tests/fixtures`, `tests/wasm` | Security tests, synthetic fixture, growth model, Wasm smoke test. |

## 2. Corrections from the ChatGPT review (85dea3ce)

1. Rust does **not** run natively in an Edge Function. It runs as a Wasm module inside a TypeScript/Deno wrapper. All database and network I/O stays in the wrapper.
2. The 500 MB database quota and the fixed Free disk (2 GB per the review, read-only at 95%, WAL included) are separate limits. Monitor both.
3. The GitLab Generic Package Registry is a **candidate** backup destination only. It is not proven durable or unlimited.
4. Numbers in this document are labelled **measured** or **estimate**. Estimates are not evidence.
5. The production runtime gate and the independent-backup gate stay **BLOCKED**.

## 3. Access controls (public endpoint accepted)

- TLS on every connection (`sslmode=require`).
- Roles: `cpx_writer` (insert into ingestion and ledger tables, update `job_runs` status only), `cpx_reader` (select only). No application uses `postgres`.
- `anon` and `authenticated` have no grant on schema `cpx`. The schema is not exposed through the REST API (`supabase/config.toml`).
- RLS is enabled and forced on every `cpx` table.
- Predictions and outcomes are immutable: a trigger blocks UPDATE, DELETE and TRUNCATE, also for the table owner.
- "Accessible only from my phone" is an authentication control (one owner account, no sign-up), not an IP allow-list. Phones change IP addresses. Design belongs to WP07.
- Secrets (database passwords, service-role key, `CPX_CRON_SECRET`) live only in Supabase secrets or masked, protected GitLab CI variables. Never in this repository.

Evidence: `tests/sql/test_security.sql` (13 checks) runs in CI on a disposable PostgreSQL 16 and again on the restored backup copy.

## 4. Measured numbers (synthetic data, real schema, PostgreSQL 16)

| Item | Value | Status |
|---|---|---|
| 1 year, 10 assets, 15-min candles, 1 source (350,400 rows) | 81 MB | measured |
| 1 year hourly forecasts, 3 horizons (262,800 rows) | 73 MB | measured |
| 1 year outcomes (262,800 rows) | 21 MB | measured |
| `cpx` schema after 1 year (1 source) | 176 MB (36.9% of 500 MB with an empty local database) | measured |
| Add a second candle source (Binance) | +81 MB per year | estimate |
| Supabase system schemas on a new project | unknown | UNVERIFIED |
| Encrypted backup of 1 synthetic year | 4.2 MB | measured; real data compresses less |
| Wasm module size | 133 KB | measured |
| 1,000 forecasts through the Wasm ABI (Node 22, V8) | 35 ms local, 44.6 ms in CI | measured; not on Supabase |
| New CI jobs, cold Rust cache | about 1.6 compute minutes per pipeline (rust 71 s, db_backup_restore 15 s, wasm_smoke 9 s); validate and shellcheck not measured | measured from job log timestamps, pipeline 3190160652 |

Consequence: with one candle source, the 500 MB quota lasts about 2 years before Supabase system usage. Features are recomputed and not stored. `cpx.apply_retention()` deletes only operational logs older than 90 days. A candle downsampling rule is needed before year 2. Alarm at 70% of both quota and disk.

## 5. Wasm runtime PoC design (gate: BLOCKED until a project is authorised)

1. Supabase Cron runs `net.http_post` every 15 minutes (ingest), every hour (forecast) and daily (report), with header `x-cpx-cron-secret`.
2. The Edge Function reads the slot with `cpx_core::jobs::idempotency_key` semantics, takes `cpx.try_lease(run_key)`, fetches closed Kraken candles, calls `cpx_validate`, inserts candles and quality events.
3. The hourly call reads the promoted model row, builds feature windows, calls `cpx_forecast` per asset and horizon, and inserts ledger rows. `UNIQUE (run_key, asset_id, horizon)` makes retries safe.
4. Training runs weekly in GitLab CI (native Rust) and writes a new `model_registry` row. The Edge Function never trains.

PoC acceptance (to measure on Supabase, not locally): CPU time per call below 1 s (half the 2 s limit), memory below 128 MB, cold start, bundle size, failure and retry behaviour, and whether Cron activity prevents the 7-day pause.

## 6. Backup design

- `scripts/backup/backup.sh`: `pg_dump --format=custom --schema=cpx`, encrypted in the pipe with `age` to a public recipient. No plaintext on disk. Manifest: UTC time, git SHA, schema version, row counts, size, SHA-256. No secrets.
- `scripts/backup/restore-test.sh`: checks SHA-256, refuses a non-empty target, decrypts, restores, compares row counts, checks ledger triggers, RLS and schema version.
- `scripts/backup/local-roundtrip.sh`: CI test. Throw-away key, wrong-key test, corrupted-file test, full restore, security tests on the restored copy.
- The decryption identity is created offline by the owner and never stored in GitLab, Supabase or chat. Only the public recipient goes into a CI variable.

Destination comparison:

| Destination | Independent of Supabase | Cost | Status |
|---|---|---|---|
| GitLab Generic Package Registry | yes | outside the 10 GiB project limit per GitLab docs (via ChatGPT review) | CANDIDATE. Limits, retention and enforcement UNVERIFIED |
| GitLab CI artifacts | yes | expire | REJECTED as backup |
| Supabase Storage (same project) | no | 1 GB Free | REJECTED as only copy |
| Owner phone or device (monthly download) | yes | EUR 0 | REQUIRED second copy |

Retention budget (7 daily + 4 weekly + 3 monthly = 14 files): 14 x 4.2 MB = 59 MB with synthetic data. Real data must be measured.

## 7. Read-only preflight checklist (owner, before any project is created)

1. Supabase account: Free plan, no payment method required. Do not add one.
2. Free project count: fewer than 2 active projects.
3. Region list shows Frankfurt (`eu-central-1`). Region cannot change later.
4. Plan page shows: 500 MB database, 5 GB egress, 1 GB file storage, 7-day pause, no backups.
5. Network Restrictions: record whether the Free plan allows them.
6. Edge Functions limits page: CPU 2 s, wall clock 150 s, memory 256 MB, invocation quota.
7. Supabase Cron and `pg_net` are available on Free.
8. STOP if any screen asks for payment or an upgrade.

## 8. Deployment runbook outline (not authorised)

1. Create the project (Frankfurt). Record the project ref, not the keys.
2. Apply migrations in file order with the Supabase CLI.
3. In the SQL editor, enable LOGIN with a password for `cpx_writer` and `cpx_reader` (`alter role ... login password ...`). The migrations create them as NOLOGIN. Store the passwords only in approved secret storage.
4. Deploy `cpx-forecast` with `cpx_wasm.wasm` from a CI artifact; verify its SHA-256.
5. Create 3 Cron jobs. Verify one run each. Check CPU and memory in the function logs.
6. Run `backup.sh` from CI and `restore-test.sh` against a local database.

Rollback: disable the Cron jobs, then pause or delete the project. The ledger is restored from the last verified backup.

## 9. Open gates

| Gate | Status |
|---|---|
| Public endpoint | ACCEPTED BY OWNER (17:16 UTC) |
| Production runtime (Wasm on Edge Functions) | BLOCKED: PoC needs an authorised project |
| Independent backup destination | BLOCKED: package registry limits and retention UNVERIFIED |
| CI minutes | new jobs about 1.6 min per pipeline (cold cache); measure validate and shellcheck and the warm-cache case next |
| Inactivity pause | UNVERIFIED |
| Notion §2 and §17 | still state the old rules; owner update needed |
