# `QUI-66` — PulseWorker V1 / V2 → CryptoPredict X Source Coverage Matrix

> **CURRENT OWNER DECISION (24 Dec 2026). It replaces every older statement below.**
>
> - All V1 and V2 sources are reused **raw** in CryptoPredict X, including CoinGecko, FRED, Fear & Greed and Foufi (title, AI summary and up/down opinion).
> - V1/V2 scores, composites, risk regime and forecasts are not used.
> - The data comes from `GET /v1/context/raw` on the V1 Worker, which serves both V1 and V2 because they use one database.
> - Every source is tested once a day before the forecast model uses it (`models/source_weights.py`).
> - The current source list is `RAW_SOURCES` in `PulseWorker/cpx-raw.js`. The Sources page shows each one as OK or STALE.
>
> **From raw source to S1.** Each source becomes one number (`SIGNALS` in `models/raw_sources.py`).
>
> | Source | Number used | How it is read |
> | -- | -- | -- |
> | `funding` | mean funding of BTC, ETH | 24 h mean |
> | `longshort` | mean funding of BTC, ETH, HYPE, SOL, LINK | 24 h mean |
> | `hypefunding` | HYPE funding | 24 h mean |
> | `open_interest` | Bitcoin open interest | 24 h change |
> | `okx_liquidations` | long minus short liquidations | 24 h mean |
> | `deribit_dvol` | Bitcoin volatility index | 24 h change |
> | `deribit_options` | put open interest divided by call open interest | last value |
> | `oil`, `usd`, `gold` | price | 24 h change |
> | `yield10y`, `yield2y` | yield | 5-day change |
> | `nasdaq`, `sp500` | index | 5-day change |
> | `ninemag`, `strc` | mean price of the stocks | 5-day change |
> | `global`, `coinmarketcap` | crypto market size | 24 h change |
> | `onchain` | expected Bitcoin difficulty change | last value |
> | `usdt_supply` | USDT supply | 24 h change |
> | `fng` | Fear & Greed value | last value |
> | `foufi` | mean of three parts: Bitcoin score (else overall opinion); macro, micro and tradfi opinions; tone of the AI summary | 2-day mean |
> | `cryptonews`, `macrogeo`, `geopolitics`, `regulatory`, `decrypt`, `cryptoslate` | tone of the headlines | 24 h mean |
> | `sec_press`, `cftc_press`, `fed_press`, `ecb_press` | tone of the headlines | 3-day mean |
> | `mstr_8k` | number of filings | count over 3 days |
> | `btc` | no own signal: it is the price that is forecast, and B1 already uses it | - |
> | `sosovalue` | none: never collected, no API key | - |
> | `bitcoinmagazine`, `gdelt_geo_shock`, `binance_liquidation_sample` | none: never collected, switched off in V2 | - |
>
> Foufi fields not used: title (French), link, video type, scores of other coins.
>
> Everything below is history.

> **Source-evidence snapshot (read-only source verification `2026-12-22T20:27Z`; initial snapshot `2026-12-22T04:47Z`):**
> - `quiquandon-oss/PulseWorker` @ `3470771e035ffed33464703adb1b28640931e105` (`2026-12-20T08:26:21Z` — `CPX_CONTEXT_API.md`, `cpx-context-api.js`, `wrangler.toml`)
> - `quiquandon-oss/PulseWorkerV2` @ `45e4c5f9379add3b8bdeff1588eefd08971974fd` (`2026-12-22T15:44:05Z` — `CPX_CONTEXT_API.md`, `cpx-context-api.js`, `wrangler.toml`)
> - `quiquandon-oss/CryptoPredictX` (`crates/cpx-ingest/src/context.rs`, `main` `b76c84a`)
> - **Note:** Deployed Worker versions are **not** verified by this source-repository inspection (only Git commits were read).
>
> **Owner decision, 23 Dec 2026: CoinGecko is DROPPED.** This supersedes every statement below that CoinGecko is approved, eligible or pending wiring; those rows and test results are kept as history. CoinGecko API Terms (5 Sept 2025), clause 6.2, restrict storing and deriving from the data. PR #55 was closed without merge and nothing reached the ledger. Coverage: price and history come from the Hyperliquid perpetual (BTC live). **Global market-cap change and BTC dominance have no replacement.** DeFiLlama stablecoins is a different signal. It is a separately gated **candidate** predictive input (owner decision 21 Dec, QUI-63): not active and not in any model; its public output is blocked (Terms of Use §8.7). CoinMarketCap stays excluded (its licence restricts redistribution).

> **Important policy note:** Listing a source in `/v1/context/sources` does **not** authorize payload transfer. Owner direction (recorded on QUI-66, [20 Dec 2026](https://linear.app/quiquandon/issue/QUI-66/wp019-finalize-and-verify-pulseworker-v1v2-cryptopredict-x-raw-source#comment-92d4ef64); **superseded 23 Dec 2026: catalogue only**): all eligible V1/V2 sources are to be used for prediction, and **FRED is fully EXCLUDED/DROPPED** (`QUI-69` disabled `fred_observations()`). Sentiment and derived outputs are excluded by policy. CoinGecko, approved on 20 Dec, is **no longer eligible** (see the 23 Dec decision above).

---

## 1. Executive Summary & Route Coverage

| Route | V1 (`pulseworker-v1`) | V2 (`pulseworker-v2`) | `ContextClient` (`context.rs`) | Disposition |
|---|---|---|---|---|
| `GET /v1/context/health` | yes | yes | `health()` | Control-plane only (**V1 & V2 live PASS** — runs `50602843823`, `50609250820`) |
| `GET /v1/context/sources` | yes | yes | `sources()` | Control-plane catalogue only (**V1 & V2 live PASS** — runs `50602843823`, `50609250820`) |
| `GET /v1/context/coingecko/global` | yes | **no** *(omitted from `PulseWorkerV2/CPX_CONTEXT_API.md` — **verified** at `45e4c5f9`)* | `coingecko_global()` (V1 only) | **DROPPED 23 Dec 2026** (history: transport test PASS, `50602843823`) |
| `GET /v1/context/coingecko/markets?ids=bitcoin,ethereum,solana,chainlink,hyperliquid&vs_currency=usd` | yes | no | `coingecko_markets()` (V1 only) | **DROPPED 23 Dec 2026** (history: transport test PASS, `50602843823`) |
| `GET /v1/context/coingecko/coins/{coin_id}/market-chart?vs_currency=usd&days=1\|7\|14\|30` | yes | no | `coingecko_market_chart()` (V1 only) | **DROPPED 23 Dec 2026** (history: transport test PASS, `50602843823`) |
| `GET /v1/context/fred/series/{series}/observations` | DGS10, NASDAQCOM, SP500 | DGS2, DGS10 | `fred_observations()` (**deprecated, hard-disabled, never calls transport**) | **EXCLUDED / DROPPED by owner policy (`QUI-69`)** |

**Key findings:**
1. **V2 is control-plane only — zero permitted non-FRED V2 data routes (verified at `45e4c5f9`).** In `PulseWorkerV2/cpx-context-api.js`, the only `V2_CATALOG` entries with `policy === "raw_api_allowed"` are `fred_dgs2` (L60) and `fred_dgs10` (L61). Once FRED is excluded, PulseWorker V2 has **zero** usable raw data-plane routes. V2 deployment run **`50601770278`** (`4a5b53fd6395378f18b97dee4931bab24abd44f9`) completed **`success`** on `2026-12-20T09:44:11Z` (Worker version `72be57ae-ee98-4dbb-89ec-fbca35a50024`). Fresh acceptance run **`50609250820`** confirmed V1 PASS and V2 **`health`/`sources` PASS**, while V2 FRED `DGS2`/`DGS10` returned HTTP 503 (intentional non-operational state). *(Current deployed Worker versions are **not** verified by this Git source inspection.)*
2. **V1 ↔ V2 catalogue & doc drift (verified at `3470771e` vs `45e4c5f9`):**
   - `V1_CATALOG`: `PulseWorker` (`cpx-context-api.js` L15–45) has **`28`** entries; `PulseWorkerV2` (`cpx-context-api.js` L15–43) has **`26`** entries — omitting **`coingecko_markets`** and **`coingecko_market_chart`**.
   - `V2_CATALOG`: `PulseWorker` (`cpx-context-api.js` L51–76) has **`23`** entries; `PulseWorkerV2` (`cpx-context-api.js` L49–86) has **`35`** entries. Only in `PulseWorker` (1): `binance_force_orders`. Only in `PulseWorkerV2` (13): `binance_liquidation_sample`, `deribit_options`, `fng`, `fred_release_dates`, `gdelt_geo_shock`, `macro_fred`, `mstr_8k`, `v1_etfflows`, `v1_funding`, `v1_hloi`, `v1_macro_proxies`, `v1_onchain`, `v1_riskregime`.
   - `CPX_CONTEXT_API.md`: `PulseWorker` L18–23 lists 6 routes (including `GET /v1/context/coingecko/global` at L21); `PulseWorkerV2` L18–22 lists 5 routes and omits `/v1/context/coingecko/global`.
3. **Existing `ContextClient` already implements all 3 V1 CoinGecko routes (**dropped 23 Dec 2026; do not call them**)** with HTTPS-origin checks, ≥32-char token checks, coin/day allowlists, `Worker::V1` enforcement, `schema_version == "context-api-v1"`, `consumer_retrieved_at_unix_ms`, and canonical `observations_sha256`.
4. **V1 live transport is already accepted (8/8 routes PASS):** `CryptoPredictX` run **`50602843823`** (`2026-12-20T08:37Z`; overall conclusion `failure` only because V2 returned 503 prior to deploy `50601770278`) proved all 3 CoinGecko routes, rotated `CPX_READ_TOKEN_V1`, and `CPX_RATE_LIMITER` work end-to-end. This is historical transport evidence only: CoinGecko was **dropped on 23 Dec 2026** and must not be wired.

---

## 2. Bounds, Auth, and Failure Behavior (both Workers)

- **Auth:** `Authorization: Bearer <token>` (≥32 non-whitespace chars; V1 secret `CPX_READ_TOKEN_V1`, V2 secret `CPX_READ_TOKEN_V2`; both rotated and uploaded).
- **Limits:** upstream timeout `15s`; max response body `2 MiB`; FRED max window `400` days (disabled); platform-level **`CPX_RATE_LIMITER`** Workers Rate Limiting binding is **verified in source** on both V1 (`PulseWorker/wrangler.toml` L20–26: `namespace_id = "7411"`, `simple = { limit = 60, period = 60 }`) and V2 (`PulseWorkerV2/wrangler.toml` L212–217: `namespace_id = "7421"`, `simple = { limit = 60, period = 60 }`), failing closed on missing/throwing limiter (`503`) or refusal (`429`) in `cpx-context-api.js` (V1 L165, V2 L175). The per-isolate `60/min` counter stays as a second ceiling (V1 L98, V2 L108). *(Deployed bindings are not verified by source inspection alone.)*
- **Cache/headers:** `no-store`; upstream error bodies never forwarded.
- **Error envelopes:** `{"ok":false,"error":"<code>"}` reported cleanly by `ContextClient::require_ok()`. Upstream `429` returned as `429` with `Retry-After` when supplied.
- **Timestamp semantics:** provider observation/update time is preserved separately from Worker `retrieved_at` and consumer `consumer_retrieved_at_unix_ms`. Missing markers (`"."`, `null`) are preserved without fabrication.
- **Licence / attribution:** CoinGecko is **dropped** (23 Dec 2026); no CoinGecko data may be collected, stored or used.

---

## 3. Complete V1 Source Catalogue (`PulseWorker/cpx-context-api.js`)

| ID | Provider | Family | Kind | Technical Availability | Policy / Legal Eligibility | Ingestion / Collection Status | Actual Prediction Use | Cadence / Timestamp |
|---|---|---|---|---|---|---|---|---|
| `global` | CoinGecko | market | raw | historical transport PASS; not to be used | **excluded** *(DROPPED 23 Dec 2026)* | **none** | **no** *(DROPPED)* | provider update / `last_updated` |
| `coingecko_markets` | CoinGecko | market_prices | raw | historical transport PASS; not to be used | **excluded** *(DROPPED 23 Dec 2026)* | **none** | **no** *(DROPPED)* | provider update / `last_updated` |
| `coingecko_market_chart` | CoinGecko | market_history | raw | historical transport PASS; not to be used | **excluded** *(DROPPED 23 Dec 2026)* | **none** | **no** *(DROPPED)* | ms timestamps / provider ts |
| `yield10y` | FRED | macro | raw | Route exists | **DROPPED** *(owner policy, 20 Dec 2026)* | **none** | **no** | daily / date-only |
| `nasdaq` | FRED | macro_market | raw | Route exists | **DROPPED** *(owner policy, 20 Dec 2026)* | **none** | **no** | daily / date-only |
| `sp500` | FRED | macro_market | raw | Route exists | **DROPPED** *(owner policy, 20 Dec 2026)* | **none** | **no** | daily / date-only |
| `fng` | Alternative.me | market_sentiment | raw | Catalogue only | `excluded` *(sentiment excluded)* | **none** | **no** | daily / provider ts |
| `sosovalue` | SoSoValue | market_context | raw | Catalogue only | `excluded` *(removed)* | **none** | **no** | unknown / unknown |
| `etfflows` | CryptoETF.today | etf | raw | Catalogue only *(separate private repo `QUI-61`)* | `private_only` *(raw private; rounded sums public per `QUI-61`)* | **none via Worker** *(collected directly via `cryptopredictx-org/CryptoPredictX-research`)* | **path wired via `QUI-61` E1** *(not via Worker; ~19 resolved 24h outcomes — insufficient for skill claim)* | T+1 / provider date |
| `funding`, `longshort`, `hypefunding` | Hyperliquid | derivatives | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no raw API transfer)* | **none via Worker** | **no** | hourly / provider obs. time |
| `oil`, `usd`, `gold` | Hyperliquid | macro_market | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no raw API transfer)* | **none via Worker** | **no** | hourly / provider obs. time |
| `onchain` | mempool.space | onchain | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no raw API transfer)* | **none via Worker** | **no** | provider cadence / provider ts |
| `ninemag`, `strc` | Yahoo Finance | equities | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no raw API transfer)* | **none via Worker** | **no** | provider cadence / provider ts |
| `cryptonews`, `macrogeo`, `geopolitics`, `regulatory` | CoinTelegraph / Investing.com / BBC / CoinDesk+The Block | news | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no raw API transfer)* | **none via Worker** | **no** | feed cadence / `published_at` |
| `foufi` | YouTube | video_information | raw | Catalogue only *(tracked in `QUI-74`/`QUI-75`)* | `metadata_only` *(Storage B split required)* | **none** *(scaffolding disabled in PR #44)* | **no** | per publication / `published_at` |
| `hloi`, `riskregime`, `v1_composite`, `foufi_digest`, `source_weights` | PulseWorker V1 | derived | derived | Catalogue only | `derived_excluded` | **none** | **no** | hourly/periodic / calc time |

---

## 4. Complete V2 Source Catalogue (`PulseWorkerV2/cpx-context-api.js`)

| ID | Provider | Family | Kind | Technical Availability | Policy / Legal Eligibility | Ingestion / Collection Status | Actual Prediction Use | Cadence / Timestamp |
|---|---|---|---|---|---|---|---|---|
| `fred_dgs2`, `fred_dgs10` | FRED | macro | raw | HTTP 503 in `50609250820` *(non-operational)* | **DROPPED** *(owner policy `QUI-69`)* | **none** | **no** | daily / date-only |
| `fred_release_calendar`, `macro_fred`, `fred_release_dates` | FRED | macro_calendar | raw | Catalogue only | **DROPPED** *(owner policy `QUI-69`)* | **none** | **no** | schedule/daily / date-only |
| `fng` | Alternative.me | market_sentiment | raw | Catalogue only | `excluded` *(sentiment excluded)* | **none** | **no** | daily / provider ts |
| `coinmarketcap` | CoinMarketCap | market_context | raw | Catalogue only | `excluded` *(licence restricts redistribution)* | **none** | **no** | provider cadence / provider ts |
| `bitcoinmagazine` | Bitcoin Magazine | news | raw | Disabled *(redirects to HTTP)* | `disabled` | **none** | **no** | feed cadence / `published_at` |
| `binance_liquidation_sample` | Binance | derivatives | raw | Disabled | `disabled` | **none** | **no** | bounded sample / event ts |
| `gdelt_geo_shock` | GDELT | geopolitical_research | raw | Disabled *(research branch only)* | `disabled` | **none** | **no** | offline archive / event pub. time |
| `cryptoetf`, `v1_etfflows` | CryptoETF.today | etf | raw | Catalogue only *(separate private repo `QUI-61`)* | `private_only` | **none via Worker** *(direct private repo in `QUI-61`)* | **path wired via `QUI-61` E1** *(not via Worker; ~19 resolved 24h outcomes — insufficient for skill claim)* | T+1 / provider date |
| `decrypt`, `cryptoslate`, `sec_press`, `cftc_press`, `fed_press`, `ecb_press` | publishers | news/regulatory | raw | Catalogue only *(no Worker raw route)* | `metadata_only` | **none** | **no** | publisher cadence / `published_at` |
| `sec_edgar`, `mstr_8k` | SEC EDGAR | filings | raw | Catalogue only *(no Worker raw route)* | `metadata_only` *(no filing bodies)* | **none** | **no** | filing/12h / filing acceptance |
| `deribit_dvol`, `deribit_options`, `deribit_options_oi`, `okx_liquidations`, `hyperliquid_market` | Deribit / OKX / Hyperliquid | derivatives/market | raw | Catalogue only *(no Worker raw route)* | `metadata_only` | **none** | **no** | provider/stream / event time |
| `defillama_usdt_supply` | DeFiLlama | stablecoins | raw | Catalogue only *(separate connector `QUI-63`)* | `metadata_only` *(split merged: PR #46/#50)* | **paused** *(`CPX_CONTEXT_ENABLED` unset; PR #45)* | **no** · **candidate** predictive input via its separate connector, **not active** (owner, 21 Dec); public output **blocked** (Terms of Use §8.7) | provider cadence / provider ts |
| `v1_funding`, `v1_hloi`, `v1_macro_proxies`, `v1_onchain` | V1 refs | various | raw | Catalogue only *(not re-collected by V2)* | `metadata_only` | **none** | **no** | various / various |
| `v2_sentiment_evidence`, `v2_event_classifications`, `v2_glm_outputs`, `v2_forecasts_and_learning`, `v1_riskregime` | PulseWorker V1/V2 | derived | derived | Catalogue only | `derived_excluded` | **none** | **no** | various / calc time |

**History (superseded 23 Dec 2026: catalogue only, no wiring) — owner direction of 20 Dec & integration boundary:** Owner direction stated that **all eligible V1/V2 sources are to be used for prediction, and FRED is descoped**. Implementation and collection status remain **`not yet wired`** until each source has implementation-specific approval, ingestion, and verification evidence. Today, **none** of the PulseWorker V1 or V2 context API routes is wired into the CryptoPredict X ledger or model-feature path (V1 CoinGecko routes passed a transport test but were dropped on 23 Dec 2026). CryptoETF.today ETF flows are collected separately through the private `QUI-61` E1 path; they are not transferred through these Worker APIs.

---

## 5. Verification Evidence

- **Local contract tests:** `cargo test -p cpx-ingest --lib context` — **7 passed; 0 failed** (`fred_observations_is_disabled_and_never_calls_transport`, `rejects_non_https_and_short_tokens`, `v2_cannot_read_coingecko`, `validates_coin_allowlists_before_network`, `wrong_worker_schema_or_dataset_is_rejected`, `real_worker_error_envelopes_report_their_code`, `real_worker_envelopes_parse_on_every_permitted_route`).
- **Live acceptance history (verified in `QUI-66` thread + `gh run view`):**
  - V1 acceptance: `CryptoPredictX` run **`50602843823`** (`2026-12-20T08:37Z`) — **8/8 V1 routes PASS** (overall run failed only because V2 returned 503 prior to deploy `50601770278`).
  - V2 deploy: `PulseWorkerV2` run **`50601770278`** (`4a5b53fd6395378f18b97dee4931bab24abd44f9`) — **`success`** (`2026-12-20T09:44:11Z`, version `72be57ae-ee98-4dbb-89ec-fbca35a50024`).
  - Post-deploy V2 acceptance: `CryptoPredictX` run **`50609250820`** — V1 PASS, V2 `health`/`sources` PASS, V2 FRED `DGS2`/`DGS10` HTTP 503 (expected non-operational state).
- **No tokens provisioned, no production endpoint called by this PR, no FRED retrieval, no Worker secrets changed, no deployment or public ledger write.**

---

## 6. History: Direction of 20 Dec 2026 (superseded 23 Dec 2026)

**Nothing in this section is open work.** PulseWorker V1 and V2 are catalogue only.

- **Direction of 20 Dec (superseded):** All eligible V1/V2 sources are to be used for prediction; **FRED is descoped/DROPPED** (`QUI-69`).
  - Source comments on QUI-66: [owner decision, 2026-12-20 18:40:57Z](https://linear.app/quiquandon/issue/QUI-66/wp019-finalize-and-verify-pulseworker-v1v2-cryptopredict-x-raw-source#comment-92d4ef64) and [owner-approved V1 CoinGecko inputs, 2026-12-20 18:42:06Z](https://linear.app/quiquandon/issue/QUI-66/wp019-finalize-and-verify-pulseworker-v1v2-cryptopredict-x-raw-source#comment-4969fae9). The first scopes validation to operational, policy-eligible non-FRED sources and directs wiring eligible operational sources into prediction; the second names the V1 CoinGecko `global`, `markets` and `market_chart` inputs as owner-approved. Neither authorises implementation, collection or model activation by itself. **Superseded for CoinGecko on 23 Dec 2026: dropped.**
- **Items listed at that time (all closed by the catalogue-only decision):**
  1. **(a) CoinGecko wiring:** **closed, not to be done** (source dropped 23 Dec 2026).
  2. **(b) V2 scope:** Confirm the role of PulseWorker V2, given it has **zero** non-FRED operational data-plane routes (control-plane `health`/`sources` only).
  3. **(c) `ContextClient` / model feature wiring:** Implement and review each eligible source's ingestion and feature contract before enabling collection.
  4. **V2 catalogue drift (verified in source `2026-12-22T20:27Z`):** Source evidence for `V1_CATALOG` (`28` vs `26`), `V2_CATALOG` (`23` vs `35`), `CPX_CONTEXT_API.md` (V2 omits `/v1/context/coingecko/global`), and `CPX_RATE_LIMITER` bindings (`7411`/`7421`) is now recorded above from `PulseWorker` @ `3470771e` and `PulseWorkerV2` @ `45e4c5f9`. Reconciling V2's `V1_CATALOG` / `CPX_CONTEXT_API.md` remains a separate `PulseWorkerV2` PR if desired. *(Deployed Worker versions are not verified by source inspection.)*
