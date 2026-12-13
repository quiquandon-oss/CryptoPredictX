# SoSoValue source contracts — daily forward archive

## Enabled datasets and exact contracts

| Dataset | Verified request | Response envelope / key fields | Archive behaviour |
|---|---|---|---|
| News | `GET /openapi/v1/news?page_num=1&page_size=15&category_list=1,2,3,4,7,13` | `data.list[]`; provider `id` where present | Paginated, max 20 pages/run |
| ETF BTC, ETH, SOL, LINK | `GET /openapi/v1/etfs/summary-history?symbol=...&country_code=US&limit=30` | `data[]`; `date`, `total_net_inflow` | One request per symbol/day; date-keyed |
| Macro calendar | `GET /openapi/v1/macro/events` | `data[]`; `date`, `events[]` | One request/day |
| Macro event history | `GET /openapi/v1/macro/events/{event}/history?limit=100` | `data[]`; `date`, `actual`, `forecast`, `previous` | Exact names discovered from calendar; at most 20 relevant event histories/day |
| Macro rates | `GET /openapi/v1/macro/rates` | `data[]`; `code`, `latest_date`, `latest_value`, `unit` | One request/day |
| Rate history | `GET /openapi/v1/macro/rates/{code}/history?limit=1000` | `data[]`; `date`, `released_at`, `actual`, `previous` | SOFR, TGCR, BGCR and ON RRP; one request each/day |
| FOMC probabilities | `GET /openapi/v1/macro/fomc-probabilities` | `data{}`; `as_of`, `rate_ranges`, `meetings` | One snapshot/day; keyed by provider `as_of` |
| Currency catalog | `GET /openapi/v1/currencies` | `data[]`; `currency_id`, `symbol`, `name` | One request/day; maps a governed asset only if the symbol matches and the name contains the expected word (bitcoin, chainlink, ethereum, solana, hyperliquid). More than one match gives `sosovalue_currency_ambiguous` and no fetch for that asset |
| Supply history | `GET /openapi/v1/currencies/{currency_id}/supply?page=1&page_size=100` | Paginated `data.list[]`; `date`, `max_supply`, `total_supply`, `circulating_supply` | At most two 100-row pages per listed asset/day |
| Token economics | `GET /openapi/v1/currencies/{currency_id}/token-economics` | `data{}`; `token_allocation`, `token_unlock`, `unlock_timeline` | One current snapshot per listed asset/day; changed payloads append a revision |

## Legacy and official documentation evidence

Legacy evidence was retrieved from `quiquandon-oss/CryptoPulse` `index.html`:
- `srcSosoValueNews()` confirms the News request and `data.list` envelope.
- `fetchSosoEtfFlows()` confirms the ETF endpoint, query, `x-soso-api-key` header and `data[]` response. The legacy supported ETF symbols are BTC, ETH, SOL and LINK.

The macro and currency/supply contracts are based on the official SoSoValue OpenAPI reference:
- All endpoint catalog: https://sosovalue.com/developer/docs/reference
- Macro product and contracts: https://sosovalue.com/developer/data/macro
- Macro events: https://sosovalue.com/developer/docs/reference/macro-events
- Macro event history: https://sosovalue.com/developer/docs/reference/macro-event-history
- Macro rates: https://sosovalue.com/developer/docs/reference/macro-rates
- Macro rate history: https://sosovalue.com/developer/docs/reference/macro-rate-history
- FOMC probabilities: https://sosovalue.com/developer/docs/reference/macro-fomc-probabilities
- Currency product and contracts: https://sosovalue.com/developer/data/currency
- Currency supply: https://sosovalue.com/developer/docs/reference/currency-supply
- Token economics: https://sosovalue.com/developer/docs/reference/currency-token-economics

No new live provider reachability test was performed. Currency IDs are discovered from `/currencies`; no IDs are hard-coded.

## Data handling rules

- The API key is sent only in the `x-soso-api-key` header. It is not stored in URLs, request descriptions, payload metadata or logs.
- The required product attribution is `Credit SoSoValue`.
- Macro event names are read from the calendar and URL-encoded. The selector prioritizes inflation (CPI/PCE/PPI), payroll/unemployment, PMI/GDP, retail sales/jobless claims, FOMC/rates, ISM, consumer confidence/sentiment, housing, durable goods, industrial production, trade balance, personal income and Fed events. It preserves calendar order and caps requests at 20 names per daily run.
- Empty event-history strings are preserved as empty strings; they do not mean zero and may indicate a release that has not occurred.
- FOMC probability values and their `rate_ranges` are preserved as returned; array positions are not reinterpreted in the collector.
- `released_at` is preserved in the original rate-history payload. No timestamp is inferred from ingestion time.
- ON RRP is a liquidity amount, not a policy interest rate.
- Supply pages are limited to the two most recent pages per asset per daily run. This is a forward archive, not an unlimited historical backfill.
- Token economics uses stable record key `current`; each changed snapshot becomes a new append-only revision.
- HYPE ETF aggregate is not supported by the legacy ETF endpoint. HYPE supply/token-economics collection occurs only if the currency catalog returns HYPE.
- No SoSoValue dataset is polled every 15 minutes. All enabled SoSoValue datasets run once per UTC day.

## Free-tier request budget

The approved Free plan allows 10,000 calls/month and 100 calls/minute. With five listed assets, 20 event names and two supply pages per asset:
- Normal upper bound: 48 calls per run, one run per day (about 1,440/month).
- A failed run is retried by later ticks of the same day: at most 3 runs per day, and each run repeats all datasets. Without a limit, the worst case is 3 runs x 201 calls (three attempts per request, 20 News pages) = 603 calls/day, about 18,700/month. This is above the quota.
- Thus each run is limited to `MAX_CALLS_PER_RUN` = 100 calls, retries included (`CallBudget` in `crates/cpx-runner/src/archive.rs`). At most 300 calls/day and 9,300 per 31-day month. A compile-time check keeps this bound. When the limit is reached, the remaining datasets fail without a network call and `archive_call_limit_reached` is recorded.
- 100 calls per run also keeps a run at or below 100 calls/minute.
- A macro event name without history (HTTP 404) gives the quality event `sosovalue_macro_event_history_missing`. It does not fail the run, so it does not cause retries.
- Requests run sequentially; no high-frequency polling.

## Remaining work

- Actual provider payload/field presence has not been re-tested live, per owner instruction. Runtime failures must be recorded per dataset and must not stop Hyperliquid ingestion.
- If HYPE is absent from the currency catalog, the collector records a missing-asset event; other sources must cover HYPE.
- Macro event feature extraction, units/normalization, release-time availability and freshness gates remain QUI-36 work.
- Supply and token-economics feature mapping, unlock event-time semantics and point-in-time treatment remain QUI-36 work.
- News publication timestamp is not inferred; it remains null until the provider field is proven.
- Terms-version evidence remains separate from the provider's API request contract.
