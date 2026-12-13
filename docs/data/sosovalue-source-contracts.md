# SoSoValue source contracts — legacy evidence and forward archive

## Enabled daily datasets

| Dataset | Verified legacy request | Response | Archive identity / event time | Coverage |
|---|---|---|---|---|
| News | `GET /openapi/v1/news?page_num=1&page_size=15&category_list=1,2,3,4,7,13` | `data.list[]` | Provider `id` where available; publication date/time not extracted yet | Global news; feature parsing remains QUI-36 |
| ETF BTC | `GET /openapi/v1/etfs/summary-history?symbol=BTC&country_code=US&limit=30` | `data[]` with `date`, `total_net_inflow` | `date:YYYY-MM-DD`; event_date populated | BTC US spot ETF aggregate |
| ETF ETH | Same path, `symbol=ETH` | `data[]` | Date-keyed | ETH US spot ETF aggregate |
| ETF SOL | Same path, `symbol=SOL` | `data[]` | Date-keyed | SOL US spot ETF aggregate |
| ETF LINK | Same path, `symbol=LINK` | `data[]` | Date-keyed | LINK US spot ETF aggregate |

Legacy evidence was retrieved from `quiquandon-oss/CryptoPulse` `index.html`: `fetchSosoEtfFlows()` documents the exact ETF endpoint, query, `x-soso-api-key` header and `data` array response. It aggregates daily rows by `date` and `total_net_inflow`. The legacy symbol allow-list is `BTC`, `ETH`, `SOL`, `LINK`. The same file's `srcSosoValueNews()` confirms the News request and `data.list` envelope.

## Explicit exclusions

- HYPE ETF aggregate is not supported by the legacy provider enum; no HYPE value is fabricated.
- ETF macro, ETF supply and other SoSoValue datasets are not enabled because no exact legacy request/response contract was evidenced.
- News publication timestamp is not inferred. `published_at` remains null until the provider field is proven from a real legacy payload or a source schema.

## Quota and scheduling

The collector runs once per UTC day. Normal steady-state is one News request plus four ETF requests (five calls/day). The first News archive may require an additional empty page; worst-case with 20 News pages and three attempts per request is 72 calls/day, about 2,160 calls/month. This is below the approved Free quota of 10,000 calls/month and avoids 15-minute polling.

All requests use the key only in the `x-soso-api-key` header. The key is not stored in request metadata, URLs, payloads, logs or tests. The product must show the required attribution `Credit SoSoValue` wherever these data are used.

## Limitations

The API contract is grounded in the existing legacy code; this change does not perform new live provider verification. The collector stores the received payload and date. Mapping `total_net_inflow` into features, source freshness/quality rules, and point-in-time treatment belong to QUI-36. News publication-time extraction remains outstanding.