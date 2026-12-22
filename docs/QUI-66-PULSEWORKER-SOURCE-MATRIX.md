# `QUI-66` — PulseWorker V1 / V2 → CryptoPredict X Source Coverage Matrix

> **Verified from source repositories (read-only, 2026-12-22T04:47Z):**
> - `quiquandon-oss/PulseWorker` (`CPX_CONTEXT_API.md`, `cpx-context-api.js`)
> - `quiquandon-oss/PulseWorkerV2` (`CPX_CONTEXT_API.md`, `cpx-context-api.js`)
> - `quiquandon-oss/CryptoPredictX` (`crates/cpx-ingest/src/context.rs`, `main` `b76c84a`)
>
> **Important policy note:** Listing a source in `/v1/context/sources` does **not** authorize payload transfer. **FRED is fully EXCLUDED/BLOCKED** by owner policy (20 Dec 2026; `QUI-69` disabled `fred_observations()`). Sentiment and derived outputs are excluded by policy.

---

## 1. Executive Summary & Route Coverage

| Route | V1 (`pulseworker-v1`) | V2 (`pulseworker-v2`) | `ContextClient` (`context.rs`) | Disposition |
|---|---|---|---|---|
| `GET /v1/context/health` | yes | yes | `health()` | Control-plane only |
| `GET /v1/context/sources` | yes | yes | `sources()` | Control-plane catalogue only |
| `GET /v1/context/coingecko/global` | yes | **no** *(omitted from V2 docs & JS)* | `coingecko_global()` (V1 only) | **Authorized, client tested; live wiring `BLOCKED` (no `CPX_READ_TOKEN_V1` / prod URL authorized)** |
| `GET /v1/context/coingecko/markets?ids=bitcoin,ethereum,solana,chainlink,hyperliquid&vs_currency=usd` | yes | no | `coingecko_markets()` (V1 only) | **Authorized, client tested; live wiring `BLOCKED` (no `CPX_READ_TOKEN_V1` / prod URL authorized)** |
| `GET /v1/context/coingecko/coins/{coin_id}/market-chart?vs_currency=usd&days=1\|7\|14\|30` | yes | no | `coingecko_market_chart()` (V1 only) | **Authorized, client tested; live wiring `BLOCKED` (no `CPX_READ_TOKEN_V1` / prod URL authorized)** |
| `GET /v1/context/fred/series/{series}/observations` | DGS10, NASDAQCOM, SP500 | DGS2, DGS10 | `fred_observations()` (**deprecated, hard-disabled, never calls transport**) | **EXCLUDED / BLOCKED by owner policy (`QUI-69`)** |

**Key findings:**
1. **V2 is control-plane only.** Once FRED (`DGS2`, `DGS10`) is excluded, PulseWorker V2 has **zero** usable raw data-plane routes.
2. **V1 ↔ V2 catalogue drift found:** V2's copy of `V1_CATALOG` in `cpx-context-api.js` omits `coingecko_markets` and `coingecko_market_chart`, and V2's `CPX_CONTEXT_API.md` omits `/v1/context/coingecko/global`.
3. **Existing `ContextClient` already implements all 3 permitted V1 CoinGecko routes** with HTTPS-origin checks, ≥32-char token checks, coin/day allowlists, `Worker::V1` enforcement, `schema_version == "context-api-v1"`, `consumer_retrieved_at_unix_ms`, and canonical `observations_sha256`.
4. **Live collection not wired:** No production Worker endpoint or `CPX_READ_TOKEN_V1` is authorized in this task; per handoff `1bd53238`, live fetching stops at **`BLOCKED`** with fixture/contract tests passing (`cargo test -p cpx-ingest --lib context`: **7/7 OK**).

---

## 2. Bounds, Auth, and Failure Behavior (both Workers)

- **Auth:** `Authorization: Bearer <token>` (≥32 non-whitespace chars; V1 secret `CPX_READ_TOKEN_V1`, V2 secret `CPX_READ_TOKEN_V2`).
- **Limits:** upstream timeout `15s`; max response body `2 MiB`; FRED max window `400` days (disabled); per-isolate rate ceiling `60/min` (platform-level rate limit required before production).
- **Cache/headers:** `no-store`; upstream error bodies never forwarded.
- **Error envelopes:** `{"ok":false,"error":"<code>"}` reported cleanly by `ContextClient::require_ok()`. Upstream `429` returned as `429` with `Retry-After` when supplied.
- **Timestamp semantics:** provider observation/update time is preserved separately from Worker `retrieved_at` and consumer `consumer_retrieved_at_unix_ms`. Missing markers (`"."`, `null`) are preserved without fabrication.
- **Licence / attribution:** CoinGecko routes are for private, personal-use CryptoPredict X only; preserve `provenance.attribution_notice` and `attribution_url`. Commercial use requires a paid CoinGecko agreement.

---

## 3. Complete V1 Source Catalogue (`PulseWorker/cpx-context-api.js`)

| ID | Provider | Family | Kind | Policy Disposition | Cadence | Timestamp Semantics | Notes |
|---|---|---|---|---|---|---|---|
| `global` | CoinGecko | market | raw | `raw_api_allowed` | provider update | `last_updated` | V1 API route; live wiring `BLOCKED` on token/URL |
| `coingecko_markets` | CoinGecko | market_prices | raw | `raw_api_allowed` | provider update | `last_updated` | V1 API route; missing in V2 copy |
| `coingecko_market_chart` | CoinGecko | market_history | raw | `raw_api_allowed` | ms timestamps | provider timestamp | V1 API route; missing in V2 copy |
| `yield10y` | FRED | macro | raw | `raw_api_allowed` *(in Worker)* → **BLOCKED** | daily | date-only | Excluded by owner policy (20 Dec 2026) |
| `nasdaq` | FRED | macro_market | raw | `raw_api_allowed` *(in Worker)* → **BLOCKED** | daily | date-only | Excluded by owner policy (20 Dec 2026) |
| `sp500` | FRED | macro_market | raw | `raw_api_allowed` *(in Worker)* → **BLOCKED** | daily | date-only | Excluded by owner policy (20 Dec 2026) |
| `fng` | Alternative.me | market_sentiment | raw | `excluded` | daily | provider timestamp | Sentiment excluded by project policy |
| `sosovalue` | SoSoValue | market_context | raw | `excluded` | unknown | unknown | Removed by project decision |
| `etfflows` | CryptoETF.today | etf | raw | `private_only` | T+1 | provider date | Tracked separately in `QUI-61` |
| `funding`, `longshort`, `hypefunding` | Hyperliquid | derivatives | raw | `metadata_only` | hourly | provider obs. time | No raw API transfer |
| `oil`, `usd`, `gold` | Hyperliquid | macro_market | raw | `metadata_only` | hourly | provider obs. time | No raw API transfer |
| `onchain` | mempool.space | onchain | raw | `metadata_only` | provider cadence | provider timestamp | No raw API transfer |
| `ninemag`, `strc` | Yahoo Finance | equities | raw | `metadata_only` | provider cadence | provider timestamp | No raw API transfer |
| `cryptonews`, `macrogeo`, `geopolitics`, `regulatory` | CoinTelegraph / Investing.com / BBC / CoinDesk+The Block | news | raw | `metadata_only` | feed cadence | `published_at` | No raw API transfer |
| `foufi` | YouTube | video_information | raw | `metadata_only` | per publication | `published_at` | Tracked separately in `QUI-74`/`QUI-75` |
| `hloi`, `riskregime`, `v1_composite`, `foufi_digest`, `source_weights` | PulseWorker V1 | derived | derived | `derived_excluded` | hourly/periodic | snapshot/calc time | Excluded from transfer |

---

## 4. Complete V2 Source Catalogue (`PulseWorkerV2/cpx-context-api.js`)

| ID | Provider | Family | Kind | Policy Disposition | Cadence | Timestamp Semantics | Notes |
|---|---|---|---|---|---|---|---|
| `fred_dgs2`, `fred_dgs10` | FRED | macro | raw | `raw_api_allowed` *(in Worker)* → **BLOCKED** | daily | date-only | Excluded by owner policy (`QUI-69`) |
| `fred_release_calendar`, `macro_fred`, `fred_release_dates` | FRED | macro_calendar | raw | `metadata_only` *(FRED)* → **BLOCKED** | schedule/daily | date-only | Excluded by owner policy |
| `fng` | Alternative.me | market_sentiment | raw | `excluded` | daily | provider timestamp | Sentiment excluded |
| `coinmarketcap` | CoinMarketCap | market_context | raw | `excluded` | provider cadence | provider timestamp | Licence restricts redistribution |
| `bitcoinmagazine` | Bitcoin Magazine | news | raw | `disabled` | feed cadence | `published_at` | Feed redirects to HTTP |
| `binance_liquidation_sample` | Binance | derivatives | raw | `disabled` | bounded sample | event timestamp | Disabled unless explicitly enabled |
| `gdelt_geo_shock` | GDELT | geopolitical_research | raw | `disabled` | offline archive | event pub. time | Research branch only |
| `cryptoetf`, `v1_etfflows` | CryptoETF.today | etf | raw | `private_only` | T+1 | provider date | Private research repo only (`QUI-61`) |
| `decrypt`, `cryptoslate`, `sec_press`, `cftc_press`, `fed_press`, `ecb_press` | publishers | news/regulatory | raw | `metadata_only` | publisher cadence | `published_at` | No raw API transfer |
| `sec_edgar`, `mstr_8k` | SEC EDGAR | filings | raw | `metadata_only` | filing/12h | filing acceptance | Metadata only; no filing bodies |
| `deribit_dvol`, `deribit_options`, `deribit_options_oi`, `okx_liquidations`, `hyperliquid_market` | Deribit / OKX / Hyperliquid | derivatives/market | raw | `metadata_only` | provider/stream | provider/event time | No raw API transfer |
| `defillama_usdt_supply` | DeFiLlama | stablecoins | raw | `metadata_only` | provider cadence | provider timestamp | Separate connector tracked in `QUI-63` |
| `v1_funding`, `v1_hloi`, `v1_macro_proxies`, `v1_onchain` | V1 refs | various | raw | `metadata_only` | various | various | Not re-collected by V2 |
| `v2_sentiment_evidence`, `v2_event_classifications`, `v2_glm_outputs`, `v2_forecasts_and_learning`, `v1_riskregime` | PulseWorker V1/V2 | derived | derived | `derived_excluded` | various | calc time | Excluded from transfer |

---

## 5. Verification Evidence

- Command: `cargo test -p cpx-ingest --lib context`
- Result: **7 passed; 0 failed** (`fred_observations_is_disabled_and_never_calls_transport`, `rejects_non_https_and_short_tokens`, `v2_cannot_read_coingecko`, `validates_coin_allowlists_before_network`, `wrong_worker_schema_or_dataset_is_rejected`, `real_worker_error_envelopes_report_their_code`, `real_worker_envelopes_parse_on_every_permitted_route`).
- **No tokens provisioned, no production endpoint called, no FRED retrieval, no Worker secrets changed, no deployment or public ledger write.**

## 6. Decisions Needed Before Live V1 CoinGecko Wiring
1. Owner provision of `CPX_READ_TOKEN_V1` + authorized V1 HTTPS origin (or explicit decision to keep CoinGecko unused/offline).
2. Confirm whether V2's stale `V1_CATALOG` and `CPX_CONTEXT_API.md` should be reconciled in a separate `PulseWorkerV2` PR (outside `CryptoPredictX`).
