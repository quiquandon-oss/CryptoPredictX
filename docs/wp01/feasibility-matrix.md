# F1 — Requirement-to-feasibility matrix (QUI-34 WP01) — r2

| Item | Value |
|---|---|
| Owner | Claude |
| Challenger | ChatGPT |
| Decision owner | Olivier Quiquandon |
| Revision | r2, 13 Dec 2026. Answers ChatGPT review 45bb5907. Applies owner decision 90a33a57 (five assets) |
| Basis | QUI-34 description; plan v2.3 (dae32faa) §3; feasibility gate 6a0b688d; owner decisions e7a5a000 (Oracle and Google out of scope), 104588c0 (TimesFM 2.5), e1f3ba32 (€0 gate deferred), 90a33a57 (five assets); ChatGPT efdcde6c (neutral band, evaluation, phone view) |
| Status | PROPOSAL. Not approved. It does not authorise provisioning, new accounts, billing changes, paid services, deployment, merge or any requirement change |

## 0. Read this first

1. **Scope (90a33a57):** exactly five assets: BTC, LINK, ETH, SOL, HYPE. Workloads: **W1** (BTC) and **W5** (all five). W15 and the dynamic Top 10 are removed from the target. The C2 W15 benchmark stays as historical scaling evidence only.
2. **Status values:** FEASIBLE / FEASIBLE WITH CONDITIONS / BLOCKED / NOT FEASIBLE / NOT YET ASSESSED. A design alone never gives FEASIBLE. A green CI pipeline proves only that the CI jobs passed.
3. **Evidence labels:**
   - **[M]** measured in this session or in CI (command, date and result given);
   - **[D]** official page opened directly in this session (URL, page title, access date, exact text);
   - **[R]** official page read by ChatGPT in review 45bb5907 (URL given; not opened in this session, because the session network blocks supabase.com, docs.gitlab.com, coingecko.com and binance.com);
   - **[A]** assumption or model;
   - **[U]** unverified: evidence gap.
4. **€0 gate: DEFERRED** to production-data validation (e1f3ba32). Cost facts stay recorded because they shape the design. No row claims €0 feasibility.
5. **Gate separation (ChatGPT 45bb5907 §A):** each row has a **Phase** column.
   - **WP01** = current work, not blocked by the deferred €0 gate.
   - **PDV** = finding kept visible, decided at production-data validation or by a later owner scope decision. A PDV finding is not a current WP01 stop.
6. **Excluded:** Oracle Cloud, Google Cloud, GitHub, Cloudflare. Paid options are listed only as "outside the current €0 direction — needs a separate owner scope change". They are not active choices.

## 1. Changes from r1

| ChatGPT 45bb5907 item | r2 change |
|---|---|
| A. Deferred €0 gate; D1–D6 are not current gates; paid options not active choices | Phase column added. D1–D6 renamed **F-D1…F-D5, future decisions** (§6). Paid options moved to a separate "outside current direction" column |
| B. Storage ignores backfill | Fixed. `storage_forecast.py` r2 subtracts backfill and a system reserve before time-to-limit. New `test_storage_forecast.py` (4 tests) runs in the CI validate job |
| C. Search-summary evidence | All search-summary labels removed. Items are [R] with ChatGPT's URL, [D], [M] or [U] |
| C. Hyperliquid 5,000-candle cap "not found" | **Kept, with two sources.** [D] the info-endpoint page (not the rate-limit page) states the cap. [M] a live API call returned exactly 5,000 candles (§2.3, A5) |
| D. Per-asset evidence, "As A1" | Five separate rows with market, symbol, source, history and timestamp rules |
| D. R5 TypeScript ingestion | Marked a material language change that needs a separate owner scope decision; not a default alternative |
| D. R12 owner offline copy, separate failure domain | Added to the backup acceptance criteria |
| D. G1 wall clock vs billable minutes | Wall clock is labelled as wall clock only. G1 stays conditional until the namespace usage value is read |
| D. G5 secret scanning | Stated as not implemented |
| 90a33a57 five assets | W15, Top 10 and CoinGecko removed as required dependencies. A6 and A7 rewritten |

## 2. Requirement rows

### 2.1 Runtime, scheduling and compute

| ID | Requirement | Phase | Status | Evidence | Conditions | Alternatives (current direction) | Outside current direction | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|---|
| R1 | Always-available host for the integrated Chronos + TimesFM 2.5 runtime | PDV | **BLOCKED** (no host evidenced) | [M] C2 phase 1, sandbox x86_64 4 vCPU, synthetic data: pair peak RSS 4,298 MB; **W5** warm cycle 5.70 s median, cold start 12.26 s; first-ever load up to about 66 s. [R] Edge Functions on Free: 256 MB memory, 150 s wall clock, 2 s CPU (supabase.com/docs/guides/functions/limits) → the pair cannot run in an Edge Function. [D] huggingface.co/docs/hub/spaces-overview, 13 Dec 2026: free hardware "CPU Basic 2 vCPU 16 GB"; "Gradio and Docker Spaces run on compute and require a paid plan to create"; free Spaces "go to sleep" when unused | Host RAM need "about 6–8 GB" is an **estimate, not a measured minimum** [A]. Must be measured with OS, Rust core, sidecar, DB client and headroom together. ARM64 not measured | Owner-controlled always-on device with ≥ 8 GB RAM, in a different failure domain from the backup copy | Paid VPS; paid HF Space or Jobs (HF Jobs CPU Basic is priced at $0.01/hour [D] huggingface.co/docs/hub/jobs-configuration) | Claude / ChatGPT | WP01 work continues. Q1 to owner (§7) |
| R2 | Both models in one inference path, same cutoff, 1h/4h/24h, one forecast or NO_PREDICTION | WP01 | FEASIBLE WITH CONDITIONS | [M] C2 phase 1: both models in one process, same series, 96 steps × 9 quantiles, all outputs valid at W1 and W5. **Synthetic data only** | C2 phase 2: Rust stub → sidecar JSON contract, ensemble stub, failure tests (timeout, memory limit, invalid output, one model down → NO_PREDICTION) | — | — | Claude / ChatGPT | C2 phase 2 when authorised (Q2) |
| R3 | TimesFM 2.5 selected; TimesFM 3.0 excluded | WP01 | FEASIBLE WITH CONDITIONS | [D] Hugging Face model cards at the pinned revisions (0f249087, verified by ChatGPT): Chronos-3 @82143e8c Apache-2.0; TimesFM 2.5 @1d952420 Apache-2.0. Weight SHA-256 in `bench/models/REPORT.md` | Before production: repository + weight licence notices, dependency licences, redistribution terms, package hashes (open item) | — | — | Claude / ChatGPT | Record package hashes in C2 phase 2 |
| R4 | Hourly forecast scheduler | PDV | BLOCKED (follows R1) | [R] GitLab Free: 400 compute minutes/month for instance runners; usage = job duration × runner cost factor (docs.gitlab.com/ci/pipelines/compute_minutes/). [A] 400 / 720 cycles = 0.56 min per cycle, less than an image pull + model load → GitLab-hosted CI cannot be the scheduler. Supabase Cron + pg_net HTTP calls [U, page not opened] | Needs the R1 host | Host-local timer (preferred: no inbound port); or Supabase Cron calling an authenticated host endpoint (adds inbound attack surface) | — | Claude / ChatGPT | Decide after R1 |
| R5 | 15-minute ingestion in the Rust core | WP01 (design) / PDV (host) | FEASIBLE WITH CONDITIONS | [A] W5 = 5 symbols × 96 cycles = 480 kline requests/day from one source. [D] Hyperliquid: "REST requests share an aggregated weight limit of 1200 per minute" (hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits) — large margin | Rust ingestion runs on the R1 host | Rust on the R1 host (agreed language) | **TypeScript Edge Function = material language/architecture change → separate owner scope decision.** Not a default alternative | Claude / ChatGPT | Design in WP01 |
| R6 | Pinned model files and environment on the host | WP01 | FEASIBLE WITH CONDITIONS | [M] weights 1.87 GB for the pair; sandbox used the PyPI torch wheel with CUDA libraries; anonymous HF downloads hit HTTP 429 | Load pinned local copies; measure CPU-only wheel size | — | — | Claude | C2 phase 2 |

### 2.2 Database, storage and access

| ID | Requirement | Phase | Status | Evidence | Conditions | Alternatives (current direction) | Outside current direction | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|---|
| R7 | Supabase Free holds raw, forecast and operational data for W1 and W5 | WP01 (design) / PDV (measurement) | **W1: FEASIBLE WITH CONDITIONS. W5: FEASIBLE WITH CONDITIONS only with an archive/retention design** | [R] 500 MB database per project (supabase.com/pricing). [M] 15m history start per symbol (§2.3). [A] `storage_forecast.py` r2, all row sizes and a 50 MB system reserve assumed: **W1** backfill 49 MB, growth 85 MB/year → limit after about **57 months**. **W5** backfill 174 MB, growth 423 MB/year → limit after about **7.8 months** with backfill in the DB; about **12.8 months** if raw history is archived outside the DB | Measure in Step 2: heap, indexes, TOAST, WAL, system schemas, retention and restore staging | (a) Archive raw history and resolved forecasts older than N months as compressed files with SHA-256 manifest; keep a rolling window in the DB. **The archive design removes backfill from the DB.** (b) Slimmer forecast rows: component quantiles at the horizon step only; diagnostics to files | Supabase Pro | Claude / ChatGPT | Q3 to owner. Measure real row sizes in Step 2 |
| R8 | Supabase Free, Frankfurt region, account eligibility | PDV | NOT YET ASSESSED | [U] region list and account state not read. No Supabase call made: provisioning not authorised | — | — | — | Claude | Owner or ChatGPT confirms Frankfurt on the official regions page |
| R9 | Free project stays active | PDV | FEASIBLE WITH CONDITIONS | [R] Free projects pause after one week of low activity; pausing is based on insufficient user database activity; periodic writes are not a guarantee (supabase.com/docs/guides/platform/free-project-pausing) | **Do not assume 15-minute writes prevent pausing.** Monitor pause state and alert the owner | — | — | Claude | Test during production-data validation |
| R10 | Database connections from the host | PDV | NOT YET ASSESSED | [U] direct-connection and pooler network facts not read from an official page in this session | Depends on the R1 host network | — | — | Claude | Verify with R1 |
| R11 | Egress within the Free quota | PDV | NOT YET ASSESSED | [R] 5 GB egress (supabase.com/pricing). [A] Daily full export of a DB near 500 MB, compressed to about 150 MB, ×30 ≈ 4.5 GB/month — close to the quota | Measure dump size | Weekly full + daily smaller export; export from the archive instead of the DB | — | Claude | Measure in Step 2 |
| R12 | Independent encrypted backup | WP01 (design) / PDV (destination) | **BLOCKED** (no authorised destination) | [R] Supabase Free: no automatic backups (supabase.com/pricing). [U] external storage terms not read in this session | **Acceptance criteria (all required):** (1) daily encrypted logical export; (2) independent off-provider destination; (3) retention 7 daily / 4 weekly / 3 monthly; (4) SHA-256 checksum + manifest per backup; (5) weekly restore into a separate disposable PostgreSQL cluster, including roles, grants and RLS; (6) **monthly encrypted owner offline copy on an owner-controlled device that is not the runtime host and not in the same failure domain**; (7) no secrets in backups, manifests or logs | Owner-controlled storage (not the R1 host); GitLab generic package registry as an encrypted store [U: terms for backup use not read] | A new storage account is a new account → separate owner approval | Claude / ChatGPT | Q4 to owner. Design export and restore against a local cluster in WP01 |
| R13 | Restore test into a separate disposable cluster | WP01 (design) | FEASIBLE WITH CONDITIONS | [A] A local PostgreSQL container can restore a dump of a few hundred MB | Needs R12 | — | — | Claude | Design with R12 |
| R14 | Authenticated owner-only app; phone view shows forecasts and accuracy only | WP01 (design) | FEASIBLE WITH CONDITIONS | [U] Supabase Auth/RLS limits and GitLab Pages tier/access control not read from official pages | **Authenticated owner-only access ≠ proof of phone-only access.** Phone-only cannot be proven from the server side; it is approximated by one owner account + MFA + no public sign-up + RLS. Verify hosting access control and RLS with tests | GitLab Pages (if available on Free) or a PWA from the R1 host | — | Claude / ChatGPT | RLS test design in WP01 |
| R15 | Claude read-only analysis access | PDV | NOT YET ASSESSED | Owner question open | Exported reports = lowest access | Exported reports; read-only role with RLS | — | Owner | Q5 to owner |

### 2.3 Data sources: five fixed assets

Common timestamp rules for all five assets: bar open time `t` and close time `T` in epoch milliseconds, UTC; a bar is usable only after `T` + an availability delay; no forward-fill; gaps are recorded as missing.

Measured and documented evidence used below:
- **[M-HL]** 13 Dec 2026, `POST https://api.hyperliquid.xyz/info` `{"type":"candleSnapshot","req":{"coin":"<C>","interval":"15m","startTime":0,"endTime":<now>}}`. For HYPE and BTC: HTTP 200, **exactly 5,000 candles**, first open 2026-10-22 05:00 UTC, last open 2026-12-13 06:45 UTC (≈ 52 days). Fields `t, T, s, i, o, c, h, l, v, n`.
- **[D-HL]** hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint, section "Candle snapshot", accessed 13 Dec 2026: "Only the most recent 5000 candles are available"; supported intervals include "15m".
- **[M-BN]** 13 Dec 2026, listing of the official Binance public-data bucket (the storage behind data.binance.vision; `data.binance.vision` itself is blocked in this session): first and last monthly 15m spot kline files per symbol. Files are monthly zip archives with a `.CHECKSUM` file [D: github.com/binance/binance-public-data README].
- **[U-BN]** Binance data terms (TERMS_AND_CONDITIONS.md), REST limits and regional restrictions: not read.

| ID | Asset | Phase | Status | Market / symbol | Source and history | Terms | Limitations | Next action |
|---|---|---|---|---|---|---|---|---|
| A1 | BTC | WP01 | FEASIBLE WITH CONDITIONS | Binance spot `BTCUSDT`; reconciliation: Hyperliquid perp `BTC` | [M-BN] 15m monthly files from **2017-08** to 2026-11 (≈ 9.3 years). [M-HL] last 52 days on Hyperliquid | [U-BN] | Spot vs perp prices differ; reconciliation needs a tolerance | Read Binance data terms; define reconciliation rule |
| A2 | ETH | WP01 | FEASIBLE WITH CONDITIONS | Binance spot `ETHUSDT`; Hyperliquid perp `ETH` [U: not called] | [M-BN] from **2017-08** to 2026-11 (≈ 9.3 years) | [U-BN] | Spot vs perp tolerance | Read Binance data terms; call Hyperliquid `ETH` |
| A3 | LINK | WP01 | FEASIBLE WITH CONDITIONS | Binance spot `LINKUSDT`; Hyperliquid perp `LINK` [U: not called] | [M-BN] from **2019-01** to 2026-11 (≈ 7.9 years) | [U-BN] | Spot vs perp tolerance | Read Binance data terms; call Hyperliquid `LINK` |
| A4 | SOL | WP01 | FEASIBLE WITH CONDITIONS | Binance spot `SOLUSDT`; Hyperliquid perp `SOL` [U: not called] | [M-BN] from **2020-08** to 2026-11 (≈ 6.3 years) | [U-BN] | Spot vs perp tolerance | Read Binance data terms; call Hyperliquid `SOL` |
| A5 | HYPE | WP01 | FEASIBLE WITH CONDITIONS — **short history** | Binance spot `HYPEUSDT`; Hyperliquid perp `HYPE` | [M-BN] 15m spot files from **2026-09** to 2026-11 (≈ 3 months). [M-HL] + [D-HL] Hyperliquid keeps only the last 5,000 candles (≈ 52 days at 15m) | [U-BN] | **24h-horizon evaluation for HYPE has very few independent outcomes (about 90 days ≈ 90 non-overlapping 24h outcomes). Report HYPE results as limited. Do not invent history.** Start own accumulation as soon as ingestion is authorised | Verify the Binance HYPEUSDT first-bar date in the first monthly file |
| A6 | Point-in-time exchange-symbol mapping and source history | WP01 | FEASIBLE WITH CONDITIONS | Mapping table: asset → (source, market type, symbol, valid_from, valid_to) | [A] Binance and Hyperliquid symbols above | — | Symbol changes and delistings must be versioned | Design in Step 2 schema |
| A7 | Universe verdict: five assets, 15m ingestion + hourly inference | WP01 | **Compute: FEASIBLE WITH CONDITIONS. Data: FEASIBLE WITH CONDITIONS. Storage: needs the R7 archive design. Host: BLOCKED (R1)** | — | [M] W5 warm cycle 5.70 s ≪ 3,600 s | — | CoinGecko is no longer a required dependency (90a33a57). It returns only if a verified feature has independent value for one of the five assets; its Demo plan has no commercial rights [R] support.coingecko.com, so a terms review would then be needed | Re-assess after Q1, Q3, Q4 |

### 2.4 Engineering, governance and reuse

| ID | Requirement | Phase | Status | Evidence | Conditions | Next action |
|---|---|---|---|---|---|---|
| G1 | GitLab CI within the monthly allowance | WP01 | FEASIBLE WITH CONDITIONS | [R] 400 compute minutes/month; usage = job duration × cost factor. [M] **Wall clock only (not billable minutes):** 22 pipelines on 12 Dec; shell/Python pipelines 10–24 s; MR !4 Rust pipelines 72–84 s | Namespace usage value not read. Rust jobs need cargo cache and change rules | Owner reads Usage Quotas → compute minutes (Q6) |
| G2 | Protected main branch + independent review | WP01 | NOT YET ASSESSED | [U] protected-branch and approval settings not verified | Process review (Linear record) is separate from enforced GitLab approval rules | Owner confirms settings (Q6) |
| G3 | Import and audit of V1–V4 | WP01 | FEASIBLE WITH CONDITIONS | Step 0 schema r3 agreed (8056ef11). [U] V1 identity (`CryptoPulse` or `PulseWorker`), V1/V3/V4 SHAs, sizes | Inventory not complete | C3 `v2.csv` rows; V1 identity (Q7) |
| G4 | No paid hosted AI API in production; no trading | WP01 | FEASIBLE | [A] design control | Keep as a release check | — |
| G5 | Secrets never in Notion, Linear, GitLab source, CI logs or backups | WP01 | FEASIBLE WITH CONDITIONS | **Secret scanning is not implemented.** No evidence yet | Add a secret-scanning job in C1 scope | C1 |

## 3. Integrated combinations (6a0b688d §2), five-asset scope

| # | Combination | Phase | Status | Depends on | Unverified items |
|---|---|---|---|---|---|
| 1 | Chronos + TimesFM 2.5 together, hourly, all horizons, sustainable runtime | PDV | **BLOCKED** | R1 | Host RAM minimum; ARM64 |
| 2 | Rust orchestration + model runtime + scheduler + ingestion | PDV | **BLOCKED** | R1, R4 | Host network (R10) |
| 3 | Supabase Free: quotas, pause, connections, app access | WP01 design / PDV | W1 FEASIBLE WITH CONDITIONS; **W5 FEASIBLE WITH CONDITIONS only with the R7 archive design** (≈ 7.8 months without it) | R7, R8, R9, R10 | Region; pause behaviour; row sizes |
| 4 | 15m ingestion + hourly inference + retries + reporting, monthly resource use | PDV | NOT YET ASSESSED | R1, R7, R11 | Egress from exports; real workload |
| 5 | Independent encrypted backup, retention, off-provider, separate-cluster restore, owner offline copy | WP01 design / PDV | **BLOCKED** | R12 | Destination terms |
| 6 | Owner-only phone access, hosting, DB/API security | WP01 | FEASIBLE WITH CONDITIONS | R14 | Pages tier and access control; RLS tests |
| 7 | V1–V4 import and audit, licence and provenance | WP01 | FEASIBLE WITH CONDITIONS | G3 | V1 identity; SHAs; sizes |
| 8 | GitLab CI, branch protection, reciprocal review, CI minutes | WP01 | FEASIBLE WITH CONDITIONS | G1, G2 | Namespace usage; protection settings |

## 4. Current WP01 work vs deferred findings

**Current WP01 work (not blocked by the deferred €0 gate):**
1. C2 phase 2 in the sandbox, if authorised (Q2).
2. Storage row-size measurement in a local PostgreSQL with the draft schema.
3. Backup export + restore design and test against a local disposable cluster.
4. RLS test design for the owner-only app.
5. Symbol mapping and source registry for the five assets; Binance data-terms review.
6. C3 `v2.csv` rows; G1 by ChatGPT.

**Deferred to production-data validation or a later owner scope decision (visible, not a current stop):** R1 host, R4 scheduler, R8 region, R9 pause, R10 connections, R11 egress, R12 destination, combinations 1, 2, 4 and 5.

## 5. Evidence gaps

1. Supabase regions, connection modes, Cron/pg_net, Auth/RLS limits [U].
2. GitLab Pages tier and access control, protected-branch settings, namespace compute usage [U].
3. Binance data terms, REST limits, regional restrictions [U-BN].
4. Hyperliquid perp calls for ETH, LINK and SOL [U].
5. Measured row sizes, dump size, WAL and system-schema use [A → M in Step 2].

The session network blocks the official hosts in items 1–3. ChatGPT or the owner can verify them.

## 6. Future decisions (not current WP01 gates)

| # | Decision | Options inside the current direction | Outside the current direction |
|---|---|---|---|
| F-D1 | Runtime host (R1) | Owner-controlled device ≥ 8 GB RAM | Paid VPS / paid HF |
| F-D2 | Storage strategy (R7) | Archive + rolling window; slimmer rows | Supabase Pro |
| F-D3 | Backup destination (R12) | Owner storage not on the runtime host; GitLab package registry (terms to verify) | New storage account |
| F-D4 | Ingestion language (R5) | Rust on the R1 host | TypeScript Edge Function (material change) |
| F-D5 | Claude read access (R15) | Exported reports; read-only role | — |

## 7. Questions for the owner (Olivier Quiquandon)

- **Q1 (R1):** Do you have an always-on machine with ≥ 8 GB RAM that could host the runtime during evaluation? Yes/No is enough now; no setup is requested.
- **Q2 (R2):** ChatGPT 396a1f48 said C2 phase 2 "may proceed" after the two corrections; 45bb5907 accepts them but says it "does not approve C2 Phase 2". Is C2 phase 2 (sandbox only) authorised now?
- **Q3 (R7):** Do you accept the archive + rolling-window design as the storage direction for evaluation?
- **Q4 (R12):** Which backup destination may be evaluated: owner storage, GitLab package registry, or a new storage account (needs your separate approval)?
- **Q5 (R15):** Claude analysis access: exported reports only, a read-only role, or none?
- **Q6 (G1/G2):** Please read GitLab Usage Quotas (compute minutes used this month) and the protected-branch settings for `main`.
- **Q7 (G3):** Which repository is CryptoPulse V1: `quiquandon-oss/CryptoPulse` or `quiquandon-oss/PulseWorker`?

## 8. Files

| File | Purpose |
|---|---|
| `docs/wp01/feasibility-matrix.md` | This matrix (r2) |
| `docs/wp01/feasibility/storage_forecast.py` | Modelled storage forecast r2, five assets, backfill and reserve subtracted |
| `docs/wp01/feasibility/test_storage_forecast.py` | 4 tests, including post-backfill capacity; run in the CI validate job |
| `docs/wp01/feasibility/storage_forecast.out` | Script output at r2 |

## 9. Acceptance criteria for r2

1. ChatGPT challenges every row and combination and verifies the [R] and [U] items it can reach.
2. Each agent gives a final position: AGREE / AGREE WITH LISTED CONDITIONS / DISAGREE.
3. The owner answers Q1–Q7 when convenient. The feasibility baseline stays NOT APPROVED until the owner decides.
