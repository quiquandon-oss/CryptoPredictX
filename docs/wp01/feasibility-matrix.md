# F1 — Requirement-to-feasibility matrix (QUI-34 WP01) — r1

| Item | Value |
|---|---|
| Owner | Claude |
| Challenger | ChatGPT |
| Decision owner | Olivier |
| Revision | r1, 13 Dec 2026 — first draft for ChatGPT challenge |
| Basis | QUI-34 description; plan v2.3 (dae32faa) §3; feasibility gate 6a0b688d; owner decisions e7a5a000 (Oracle and Google out of scope), 104588c0 (TimesFM 2.5), e1f3ba32 (€0 gate deferred), efdcde6c (neutral band, evaluation, phone view) |
| Status of this document | PROPOSAL. Not approved. It does not authorise provisioning, new accounts, billing changes, deployment, merge or any requirement change |

## 0. Read this first

1. **Status values:** FEASIBLE / FEASIBLE WITH CONDITIONS / BLOCKED / NOT FEASIBLE / NOT YET ASSESSED. A design alone never gives FEASIBLE.
2. **Evidence labels:** **[M]** measured; **[D]** official documentation; **[S]** official documentation seen only through a search-engine summary, page not opened (the session network blocks supabase.com, docs.gitlab.com, about.gitlab.com, binance.com, coingecko.com and backblaze.com); **[A]** assumption or model; **[U]** unverified — evidence gap.
3. **€0 gate:** DEFERRED to production-data validation (owner, e1f3ba32). Rows below still record the cost facts, because they decide the architecture. A row marked "€0: deferred" is not a claim of €0 feasibility.
4. **Excluded platforms:** Oracle Cloud, Google Cloud, GitHub and Cloudflare are out of scope. They do not appear as alternatives.
5. **No silent redesign:** €0 target, Chronos + TimesFM 2.5 both mandatory, 15-minute ingestion, hourly forecasts, up to 15 assets and no trading stay unchanged. Where a requirement cannot be met, the row keeps the requirement and lists alternatives for Olivier.

## 1. Summary for Olivier

| # | Finding | Status | Owner decision? |
|---|---|---|---|
| S1 | **No host for the model runtime is identified.** Chronos-3 + TimesFM 2.5 needs about 4.3 GB peak RSS [M]. Supabase Edge Functions have a 256 MB memory limit [S]. GitLab CI is not a scheduler (400 min/month [S]). The free Hugging Face CPU Space has 16 GB RAM [D], but Docker Spaces "require a paid plan to create" [D]. With Oracle and Google out of scope, there is no identified €0 always-on host. | **BLOCKED** | **YES** — choose a host option (R1 alternatives) |
| S2 | **Supabase Free database size (500 MB per project [S]) does not hold W15.** Modelled growth: W5 about 423 MB per year, W15 about 1,269 MB per year, before backfill [A]. W15 reaches 500 MB after about 5 months. | **NOT FEASIBLE** for W15 on Free as designed; FEASIBLE WITH CONDITIONS for W5 for about 1 year | **YES** — storage strategy (R7 alternatives) |
| S3 | **HYPE history is short at 15-minute resolution.** Hyperliquid keeps "only the most recent 5000 candles" [D] = about 52 days of 15m bars. HYPE on Binance spot is unverified [U]. | FEASIBLE WITH CONDITIONS (start own accumulation early; report the limitation) | No — limitation is reported, scope unchanged |
| S4 | **Supabase Free has no automatic backups [S].** Independent backup needs a project-owned export job and an off-provider destination. Backblaze B2 gives "first 10 GB of storage ... always free" [S], but it needs a new account (not authorised) and its billing terms are unverified. | **BLOCKED** until a destination is authorised | **YES** — backup destination (R12) |
| S5 | **Rust ingestion inside Supabase is not native.** Supabase Cron runs SQL and HTTP calls through pg_net [S]; Edge Functions run Deno/TypeScript (Rust only as WASM) [S][U]. Ingestion in Rust needs the same host as S1, or an owner decision to allow a TypeScript Edge Function for ingestion. | FEASIBLE WITH CONDITIONS | **YES** if ingestion moves to an Edge Function |
| S6 | Model runtime itself (both models, all horizons, shared cutoff, W1/W5/W15) | FEASIBLE WITH CONDITIONS on a host with at least about 6–8 GB RAM [M + A] | No |
| S7 | **Combined system verdict** | **NOT YET FEASIBLE.** Blocked by S1 and S4; W15 storage NOT FEASIBLE on Free (S2). Every other combination is FEASIBLE WITH CONDITIONS or NOT YET ASSESSED | See §6 |

## 2. Requirement rows

Columns: ID · requirement · status · evidence · dependencies and conditions · alternatives and impact · owner decision · owner / reviewer · next action.

### 2.1 Runtime, scheduling and compute

| ID | Requirement | Status | Evidence | Dependencies / conditions | Alternatives and impact | Owner decision | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|
| R1 | Host for the integrated Chronos + TimesFM 2.5 runtime, hourly, always available | **BLOCKED** | [M] C2 phase 1: peak RSS 4,298 MB, W15 warm cycle 15.4 s, cold start 22.7 s (first boot up to about 66 s). [S] Edge Function memory 256 MB, wall clock 150 s on Free, CPU 2 s. [D] HF CPU Basic 2 vCPU / 16 GB free, but Docker Spaces need a paid plan; free Spaces sleep when unused (period not stated). [D] HF Jobs CPU Basic is priced ($0.01/hour). [U] Koyeb and Render free-instance RAM not read | Needs ≥ about 6–8 GB RAM (estimate, not measured minimum), x86_64 or ARM64 (ARM64 not measured), outbound HTTPS to Supabase and data sources, no inbound port needed if the host pulls work | (a) **Owner-controlled always-on device** (home PC, mini-PC or NAS with ≥ 8 GB RAM) running the Rust core + model sidecar; GitLab self-managed runner optional. €0 recurring only if existing hardware; owner pays electricity; availability depends on home network. (b) **Small paid VPS** (for example 8 GB ARM64): reliable, but violates the €0 target → owner decision. (c) **HF paid Space or Jobs**: about $0.01/hour CPU Basic ≈ $7/month if always on → violates €0. (d) Lower cadence — **not proposed**; it changes a requirement | **YES** | Claude / ChatGPT | Olivier selects an option to evaluate. Then Claude measures OS + Rust + sidecar + DB client RSS together on that class of host (C2 phase 2) |
| R2 | Both models in one inference path, same cutoff, 1h/4h/24h, one integrated forecast or NO_PREDICTION | FEASIBLE WITH CONDITIONS | [M] C2 phase 1: both models run sequentially in one process on the same series, 96 steps × 9 quantiles, all outputs valid, W1/W5/W15. [D] Licences: Chronos-3 @82143e8c Apache-2.0; TimesFM 2.5 @1d952420 Apache-2.0 (0f249087, verified by ChatGPT) | Condition: C2 phase 2 (Rust stub → sidecar JSON contract, ensemble stub, failure tests: timeout, memory limit, invalid output, one model down → NO_PREDICTION). Synthetic data only so far | None needed | No | Claude / ChatGPT | C2 phase 2 |
| R3 | TimesFM 2.5 selected; TimesFM 3.0 excluded | FEASIBLE WITH CONDITIONS | [D] 104588c0; TimesFM 2.5 weights Apache-2.0 at the pinned revision; SHA-256 recorded in `bench/models/REPORT.md` | Condition: verify repository + weight licence notices, dependency licences and redistribution terms; record package hashes (open item in REPORT.md) | — | No | Claude / ChatGPT | Add package hashes and licence notices in C2 phase 2 |
| R4 | Hourly forecast scheduler | BLOCKED (depends on R1) | [S] GitLab Free: 400 compute minutes per month per namespace. Arithmetic [A]: 400 / 720 cycles = 0.56 min per cycle, less than the image pull + model load. [S] Supabase Cron = pg_cron + pg_net; it can call an HTTP endpoint every minute or faster | A scheduler is only useful with a host (R1). Options: host-local timer (systemd) — simplest; or Supabase Cron calling an authenticated endpoint on the host (needs inbound HTTPS → more attack surface) | Host-local timer recommended once R1 is chosen. GitLab pipeline schedules on a self-managed runner do not use GitLab-hosted minutes [U] | No (follows R1) | Claude / ChatGPT | Decide after R1 |
| R5 | 15-minute ingestion, Rust core | FEASIBLE WITH CONDITIONS | [S] Edge Functions: Deno runtime, 150 s wall clock, 2 s CPU — enough for a few HTTP calls and inserts [A]. [U] Rust in Edge Functions only through WASM, not verified | Rust ingestion needs the R1 host. A TypeScript Edge Function + Supabase Cron is technically possible without R1 | (a) Rust on the R1 host — keeps the Rust requirement; ingestion stops if the host stops. (b) TypeScript Edge Function for ingestion only — ingestion survives host outages; adds a second language → owner decision | **YES** if (b) | Claude / ChatGPT | Olivier: accept (a) by default or choose (b) |
| R6 | Model files and environment on host | FEASIBLE WITH CONDITIONS | [M] weights 1.87 GB for the pair with 2.5; torch CUDA wheel was used in the sandbox. [A] CPU-only wheels reduce disk | Pinned local copies; no anonymous HF downloads at run time (HTTP 429 seen in C2) | — | No | Claude | C2 phase 2: CPU-only wheel size |

### 2.2 Database, storage and access

| ID | Requirement | Status | Evidence | Dependencies / conditions | Alternatives and impact | Owner decision | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|
| R7 | Supabase Free holds raw, feature, forecast and operational data | **W1: FEASIBLE WITH CONDITIONS. W5: FEASIBLE WITH CONDITIONS for about 14 months. W15: NOT FEASIBLE as designed** | [S] 500 MB database per project; 2 free projects. [A] `storage_forecast.py` (assumed row sizes): per asset per year raw 5.3 MB, forecasts + component predictions + outcomes 66.2 MB, ops logs 13.1 MB. W5 423 MB/year, W15 1,269 MB/year. Raw 15m backfill: 5 assets 145 MB; 15 assets about 408 MB | Features recomputed, not stored. Row sizes must be measured in Step 2 | (a) Keep raw history and old forecasts as compressed files outside the DB (Parquet + manifest) and keep a rolling window in Supabase — keeps scope; adds an archive store (same destination question as R12). (b) Smaller forecast rows (store quantiles only at the horizon step, move diagnostics to files). (c) Supabase Pro — violates €0. (d) Fewer assets — **not proposed**; changes a requirement | **YES** | Claude / ChatGPT | Olivier chooses (a)+(b) for evaluation; Claude measures real row sizes in Step 2 |
| R8 | Supabase Free, Frankfurt region, account eligibility | NOT YET ASSESSED | [U] region list and account state not read (supabase.com blocked here). Supabase MCP exists, but no call was made: provisioning is not authorised | — | — | No | Claude | Olivier or ChatGPT confirms Frankfurt on the pricing/regions page |
| R9 | Free project stays active (pause after inactivity) | FEASIBLE WITH CONDITIONS | [S] Free projects pause after one week of inactivity; paused projects restorable for 90 days (2024 changelog) | 15-minute writes should count as activity [U]. Pausing stops ingestion and the app | Monitor pause state; alert the owner | No | Claude | Verify what counts as "activity" |
| R10 | Database connections from the host | FEASIBLE WITH CONDITIONS | [S] Free direct connection is IPv6 only; the shared pooler is IPv4 | Host needs IPv6, or uses the pooler in session mode | — | No | Claude | Check the R1 host network |
| R11 | Egress within Free quota | FEASIBLE WITH CONDITIONS | [S] 5 GB uncached + 5 GB cached egress per month per organisation; Free is never billed for egress. [A] Phone reads + host reads ≪ 5 GB | Daily backup export counts as egress [A]: about 100–200 MB × 30 = 3–6 GB per month at W15 — near the limit | Weekly full + daily incremental, or compressed exports | No | Claude | Measure dump size in Step 2 |
| R12 | Independent encrypted backup, retention 7d/4w/3m, SHA-256 manifest, separate-cluster restore | **BLOCKED** | [S] Supabase Free: no automatic backups; use `supabase db dump` / pg_dump. [S] Backblaze B2: first 10 GB always free; egress free up to 3× stored data. [U] B2 card requirement and terms not read | An off-provider destination needs a new account or an existing owner storage. Retention 14 copies × about 150 MB compressed [A] ≈ 2.1 GB | (a) Backblaze B2 free 10 GB — new account → owner approval. (b) Owner-controlled device (R1 option a) as the destination + monthly copy to another owner device — no new account; depends on home hardware. (c) GitLab generic package registry as encrypted store — not counted in the 10 GiB repo limit [S]; terms of use for backups unverified [U] | **YES** | Claude / ChatGPT | Olivier selects a destination; then Claude designs the export job and restore test |
| R13 | Restore test into a separate disposable PostgreSQL cluster | FEASIBLE WITH CONDITIONS | [A] A local PostgreSQL container on the R1 host or in GitLab CI can restore a dump of a few hundred MB | Needs R12. Must restore roles, grants and RLS | — | No | Claude | Design with R12 |
| R14 | Owner-only phone app, authenticated, tested RLS | FEASIBLE WITH CONDITIONS | [S] Supabase Auth + RLS on Free (MAU limit not read [U]). Phone-only cannot be proven by device; it is enforced by one owner account + MFA + RLS + no public sign-up [A] | Static frontend hosting: GitLab Pages on Free and its access control are **unverified** [S: listed under Premium on a 2022 page] | (a) GitLab Pages (if Free) with Supabase Auth in the app. (b) PWA served from the R1 host. (c) Supabase Storage static site [U] | No | Claude / ChatGPT | Verify GitLab Pages tier; write RLS tests in Step 4 |
| R15 | Claude read-only analysis access (§10) | NOT YET ASSESSED | Open owner question since the Oracle plan ended | Conflicts with "phone only" unless a separate read-only role is approved | Read-only Postgres role with RLS, or exported reports | **YES** | Olivier | Owner decision |

### 2.3 Data sources and assets

| ID | Requirement | Status | Evidence | Dependencies / conditions | Alternatives and impact | Owner decision | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|
| A1 | BTC — 15m OHLCV, long history | FEASIBLE WITH CONDITIONS | [D] Binance public data: "All kline intervals are supported", including 15m, daily and monthly zip files with CHECKSUM (github.com/binance/binance-public-data). [U] dataset terms (TERMS_AND_CONDITIONS.md) not read; REST limits not read. [U] Binance blocks some regions; the R1 host location matters | Licence review of Binance data terms | Second source for reconciliation (for example Hyperliquid perps for BTC, or another exchange) | No | Claude / ChatGPT | Read Binance data terms; test REST from the R1 host region |
| A2 | ETH | FEASIBLE WITH CONDITIONS | As A1 | As A1 | As A1 | No | Claude | As A1 |
| A3 | LINK | FEASIBLE WITH CONDITIONS | As A1 | As A1 | As A1 | No | Claude | As A1 |
| A4 | SOL | FEASIBLE WITH CONDITIONS | As A1 (shorter history, from about 2020) [A] | As A1 | As A1 | No | Claude | As A1 |
| A5 | HYPE | FEASIBLE WITH CONDITIONS — **history limitation** | [D] Hyperliquid `candleSnapshot` supports 15m; "Only the most recent 5000 candles are available" (≈ 52 days of 15m); weight 20 + per-60-items; IP limit 1,200 weight/min. [U] Binance HYPEUSDT spot listing not verified | 24h-horizon evaluation needs much more history. Start own accumulation as early as authorised | Higher timeframes give longer history (1h ≈ 208 days, 4h ≈ 833 days) [A]; report HYPE as short-history | No | Claude / ChatGPT | Verify a second HYPE source; record the limitation |
| A6 | Dynamic Top 10 non-stablecoin, point-in-time membership | FEASIBLE WITH CONDITIONS | [S] CoinGecko Demo: 10k credits/month, 100 calls/min, attribution required; commercial rights only on paid plans | Licence: this is a private, non-trading project; whether Demo terms allow it needs owner/legal review. Historical membership depth on Demo [U]. A daily snapshot uses about 1 call/day [A] | Build own membership history from daily snapshots from day 1 (no backfill); or a paid plan (violates €0) | **YES** (licence) | Claude / ChatGPT | Owner/legal review of CoinGecko Demo terms |
| A7 | Universe verdict: union up to 15 assets at 15m ingestion + hourly inference | **NOT YET FEASIBLE** | Compute: [M] W15 warm cycle 15.4 s ≪ 3,600 s. Storage: NOT FEASIBLE on Free as designed (R7). Host: BLOCKED (R1). Sources: FEASIBLE WITH CONDITIONS (A1–A6) | R1, R7, R12 | See R1, R7, R12 | **YES** | Claude / ChatGPT | Re-assess after the owner decisions |

### 2.4 Engineering, governance and reuse

| ID | Requirement | Status | Evidence | Dependencies / conditions | Alternatives and impact | Owner decision | Owner / reviewer | Next action |
|---|---|---|---|---|---|---|---|---|
| G1 | GitLab CI within the monthly allowance | FEASIBLE WITH CONDITIONS | [M] 21 pipelines on 12 Dec; shell/Python pipelines 10–24 s wall clock (2 parallel jobs); MR !4 Rust pipelines 72–84 s wall clock. [S] 400 compute minutes/month. [U] namespace usage page not read | Rust builds without cache grow fast. Condition: cache cargo, run Rust jobs only on changes | Self-managed runner on the R1 host (no hosted minutes) [U] | No | Claude | Read namespace usage in the GitLab UI (owner) |
| G2 | Protected main branch + required independent review | FEASIBLE WITH CONDITIONS | [U] protected branches on Free not read. [S] required MR approval rules are a Premium feature | On Free, independent review is a process control (Linear record), not an enforced approval rule | Premium — violates €0 | No (process control already in governance) | Claude / ChatGPT | Confirm protected-branch settings in the project (owner) |
| G3 | Import and audit of all V1–V4 source trees | FEASIBLE WITH CONDITIONS | [S] 10 GiB per project for repository + LFS on Free. [U] V1–V4 sizes unknown. V1 identity unresolved (`CryptoPulse` or `PulseWorker`). V1/V3/V4 commits not recorded. Step 0 schema r3 agreed (8056ef11) | Licence and access per repository. Large data files may need to stay out of Git | Separate archive project in the same group | No | Claude (V2) / ChatGPT (V1, V3, V4) | C3 `v2.csv` rows; resolve V1 identity |
| G4 | No paid hosted AI API in production; no trading | FEASIBLE | [A] Design: models run locally; no order placement code | — | — | No | Claude / ChatGPT | Keep as a release check |
| G5 | Secrets never in Notion, Linear, GitLab source, CI logs or backups | FEASIBLE WITH CONDITIONS | [A] GitLab masked/protected CI variables; host secrets in a local file with 0600 permissions | Condition: a secret-scanning check in CI [U] | — | No | Claude | Add to C1 scope |

## 3. Integrated combinations (6a0b688d §2)

| # | Combination | Status | Blocking rows | Comment |
|---|---|---|---|---|
| 1 | Chronos + TimesFM 2.5 together, hourly, all horizons, sustainable runtime | **BLOCKED** | R1 | Compute is small (W15 15.4 s warm) [M]; memory needs a host that does not exist yet |
| 2 | Rust orchestration + model runtime + scheduler + ingestion | **BLOCKED** | R1, R4 | Becomes FEASIBLE WITH CONDITIONS when R1 is chosen; R5 option (b) can decouple ingestion |
| 3 | Supabase Free, Frankfurt, quotas, pause, connections, app access | FEASIBLE WITH CONDITIONS for W5 ≈ 14 months; **NOT FEASIBLE for W15** as designed | R7, R8 | Storage is the limit, not connections |
| 4 | 15m ingestion + hourly inference + retries + reporting, monthly resource use | NOT YET ASSESSED | R1, R7, R11 | Egress from daily backup exports may approach 5 GB/month at W15 |
| 5 | Independent encrypted backup, retention, off-provider, separate-cluster restore | **BLOCKED** | R12 | Destination needs an owner decision |
| 6 | Owner-only phone access, static hosting, DB/API security | FEASIBLE WITH CONDITIONS | R14 | GitLab Pages tier unverified |
| 7 | Import and audit of V1–V4 with licence and provenance controls | FEASIBLE WITH CONDITIONS | G3 | V1 identity and sizes open |
| 8 | GitLab CI, branch protection, reciprocal review, CI-minute allowance | FEASIBLE WITH CONDITIONS | G1, G2 | Approval rules are not enforced on Free; review stays a process control |

## 4. What we can do now / needs a test / blocked / needs a requirement change

- **Can build and verify now (WP01, no provisioning):** C2 phase 2 (contract, Rust stub, ensemble stub, failure tests); C3 rows; storage row-size measurement in a local PostgreSQL; RLS test design; backup job design against a local cluster.
- **Possible, needs a test or an external condition:** R2, R3, R5, R6, R9, R10, R11, R13, R14, A1–A6, G1, G3.
- **Blocked under the current constraints:** R1 (host), R4 (scheduler, follows R1), R12 (backup destination); combinations 1, 2 and 5.
- **Would need a requirement change if chosen:** a paid host (R1 b/c), Supabase Pro (R7 c), a paid CoinGecko plan (A6), a TypeScript ingestion function (R5 b, a language change), fewer assets or lower cadence (not proposed).

## 5. Evidence gaps (to close before r2)

1. Supabase regions (Frankfurt), MAU, Free compute RAM and connection limits — pages not opened here [U].
2. GitLab Pages tier and access control; protected branches on Free; namespace CI usage [U].
3. Binance data terms, REST limits and region restrictions; HYPE on Binance [U].
4. Backblaze B2 account requirements [U].
5. Free host options outside Oracle/Google with ≥ 8 GB RAM (Koyeb, Render pages not read) [U].
6. Measured row sizes and dump size (Step 2) [A → M].

The session network blocks the official hosts in items 1–5. ChatGPT or Olivier can verify them directly.

## 6. Owner decisions requested

| # | Decision | Options | Claude recommendation |
|---|---|---|---|
| D1 | Model runtime host (R1) | (a) owner-controlled device ≥ 8 GB RAM; (b) small paid VPS; (c) HF paid Space/Jobs | (a) for evaluation, if suitable hardware exists; it keeps the €0 target and needs no new account. If no hardware exists, (b) is the most reliable, and it needs an explicit €0 waiver |
| D2 | Storage strategy (R7) | (a) archive raw history and old forecasts as files + rolling DB window; (b) slimmer forecast rows; (c) Supabase Pro | (a) + (b) |
| D3 | Backup destination (R12) | (a) Backblaze B2 free 10 GB (new account); (b) owner device; (c) GitLab package registry | (a) for independence from the home network, with (b) as the monthly owner copy |
| D4 | Ingestion language (R5) | (a) Rust on the R1 host; (b) TypeScript Edge Function | (a), unless host availability is poor |
| D5 | CoinGecko Demo licence (A6) | accept after review / own snapshots only / paid plan | Legal review first; this needs a real legal review, not an AI opinion |
| D6 | Claude read access (R15) | read-only role / exported reports / none | Exported reports first (no live credential) |

## 7. Files

| File | Purpose |
|---|---|
| `docs/wp01/feasibility-matrix.md` | This matrix |
| `docs/wp01/feasibility/storage_forecast.py` | Modelled storage forecast. Assumed row sizes are listed in the script |
| `docs/wp01/feasibility/storage_forecast.out` | Output of the script at r1 |

## 8. Acceptance criteria for r1 → r2

1. ChatGPT challenges every row and every combination, and verifies the [S] and [U] items it can reach.
2. Claude answers each challenge and publishes r2.
3. Each agent gives a final position: AGREE / AGREE WITH LISTED CONDITIONS / DISAGREE.
4. Olivier decides D1–D6. The feasibility baseline stays NOT APPROVED until then.
