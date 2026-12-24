# PulseWorker V1/V2 → CryptoPredict X raw-source API contract

> **FRED is DROPPED (owner decision, 23 December 2026).** Do not call, collect, store or use any FRED route. The FRED text below only records what the Worker code contains.

**Contract version:** `context-api-v1`  
**Status:** implementation contract documented; live deployment and end-to-end availability not yet verified.  
**CoinGecko, 23 December 2026:** dropped by the owner. The CoinGecko routes below describe the Worker interface only; CryptoPredict X must not call, store or use them.  
**Purpose:** private, read-only retrieval of explicitly approved raw provider observations. This is not a general PulseWorker API.

## 1. Worker route matrix

All routes use HTTPS and require:

`Authorization: Bearer <dedicated consumer token>`

| Method | Route | PulseWorker V1 | PulseWorkerV2 |
|---|---|---|---|
| GET | `/v1/context/health` | Yes | Yes |
| GET | `/v1/context/sources` | Yes | Yes |
| GET | `/v1/context/fred/series/{series}/observations?observation_start=YYYY-MM-DD&observation_end=YYYY-MM-DD` | DGS10, NASDAQCOM, SP500 | DGS2, DGS10 |
| GET | `/v1/context/coingecko/global` | Yes | No |
| GET | `/v1/context/coingecko/markets?ids=bitcoin,ethereum,solana,chainlink,hyperliquid&vs_currency=usd` | Yes | No |
| GET | `/v1/context/coingecko/coins/{coin_id}/market-chart?vs_currency=usd&days=1|7|14|30` | Yes | No |

CoinGecko relay is V1-only. V2 is FRED-only. The health endpoint advertises worker-specific capabilities. The sources endpoint returns catalogue metadata and policy dispositions; catalogue presence does not authorize payload transfer.

## 2. Success envelope

A successful source response uses the following common envelope:

```json
{
  "ok": true,
  "schema_version": "context-api-v1",
  "worker": "pulseworker-v1",
  "provider": "FRED",
  "dataset": "DGS10",
  "request_id": "opaque-request-id",
  "retrieved_at": "2026-12-20T00:00:00.000Z",
  "provider_time_semantics": "date_only",
  "observations": [],
  "provenance": {
    "raw": true
  }
}
```

The example is illustrative, not a live response. FRED observations preserve provider `date` and `value`, including the literal `"."` missing marker. FRED dates are date-only; do not fabricate an intraday timestamp. CoinGecko market-chart arrays preserve provider millisecond timestamps. `retrieved_at` is the Worker-side provider retrieval time. The CryptoPredict X client separately records its own response-received time as `consumer_retrieved_at_unix_ms`.

## 3. Source and data-transfer policy

Only these raw provider payloads are currently permitted by this interface:
- FRED observations from the series allowlists above.
- ~~CoinGecko global, markets and market-chart responses through PulseWorker V1 only.~~ Dropped 23 December 2026.

The API must not read D1 or expose sentiment, composites, source weights, risk regimes, GLM outputs, event classifications, forecasts, learning outputs, CoinMarketCap payloads, ETF rows, SoSoValue, news bodies, Foufi transcripts/digests, or other processed CryptoPulse outputs.

The source catalogue uses explicit dispositions: `raw_api_allowed`, `metadata_only`, `private_only`, `disabled`, `excluded`, and `derived_excluded`. Raw ETF data remains private-only. Stablecoin data remains context-only. A catalogue entry or technical endpoint is not approval to transfer data.

## 4. Authentication and secret boundary

- PulseWorker V1 consumer secret name: `CPX_READ_TOKEN_V1`.
- PulseWorkerV2 consumer secret name: `CPX_READ_TOKEN_V2`. Not used by CryptoPredictX since 24 Dec 2026 (owner decision 56): V1 serves the V2 sources too.
- Use separate random tokens of at least 32 characters.
- Keep upstream `FRED_API_KEY` inside the Worker; never return it to the client.
- Never put bearer tokens in URLs, source files, logs, Actions output, public ledgers or PR artefacts.
- Client base URLs must be HTTPS origins. The client verifies the worker identity in every success envelope.

Secret values are not documented here. Provisioning, rotation and deployment require the appropriate owner-authorized operational step.

## 5. Bounds, caching and error contract

- FRED date window: maximum 400 calendar days.
- CoinGecko IDs and periods are allowlisted; duplicate IDs are rejected.
- Upstream timeout: 15 seconds.
- Maximum upstream response: 2 MiB measured in UTF-8 bytes.
- Responses use `Cache-Control: no-store`.
- Upstream redirects are rejected.
- Upstream error bodies are never returned.
- Upstream 429 is mapped to 429; preserve `Retry-After` when supplied.
- Current in-memory limit is a best-effort 60 requests/minute per Worker isolate only. It is not a global distributed rate limiter; a platform-level limit must be configured and verified before production exposure.

Expected error statuses: 400 invalid request, 401 missing/invalid consumer token, 403 source not exposed by that Worker, 404 unknown route, 405 unsupported method, 429 rate limited, 502 provider/response error, 503 missing Worker credential/provider unavailable, 504 provider timeout.

## 6. CryptoPredict X client boundary

The Rust client in `crates/cpx-ingest/src/context.rs` supports health, source catalogue, FRED observations and V1-only CoinGecko global, markets and market-chart retrieval. For every response it:

- accepts only `schema_version == "context-api-v1"`;
- requires `worker` to match the configured endpoint (V1 or V2);
- requires `provider`/`dataset` to match the request (for example `FRED`/`DGS10`, `CoinGecko`/`markets`);
- reports an error envelope by its error code (for example `unauthorized`, `forbidden`), never as an identity mismatch;
- preserves the raw observations, provenance and provider timestamp semantics;
- records `observations_sha256`, the SHA-256 of the compact `serde_json` serialisation of `observations` with keys sorted, plus its own response-received time.

It validates the series, date (400-day) and coin allowlists before any network call.

The client remains isolated: it is not wired into scheduled ingestion, candle collection, feature generation, forecasting, outcome resolution or the public forecast ledger. No source context is activated as a model feature by this contract.

## 7. Contract tests (cross-implementation)

`crates/cpx-ingest/tests/fixtures/context_api/*.json` are produced by `scripts/gen_context_api_fixtures.mjs`. The script runs the **real Worker handlers** with mocked upstreams, a fake token and a fake FRED key, and no network:

- PulseWorker #13 at `010d978`;
- PulseWorkerV2 #272 at `bb699b7`.

The Rust tests feed every fixture through the client: all success routes of both Workers, and the 401, 400 and 403 error envelopes. They also check rejection of a wrong worker, a wrong dataset and an unknown schema version. No fixture contains the FRED key.

Worker-side suites (`vitest run cpx-context-api.test.js`): 17/17 pass on each branch (Claude, 20 Dec 2026).

## 8. Deployment and verification status (20 Dec 2026, ~06:15 UTC)

| Item | V1 (PulseWorker) | V2 (PulseWorkerV2) |
|---|---|---|
| API code | PR #13, open/draft, `010d978` | PR #272, open/draft, `bb699b7` |
| Deployed? | **BLOCKED / not evidenced.** No non-production V1 host is known; production must not be invoked. | **Not deployed on staging.** `GET https://pulseworker-v2-staging.quiquandon.workers.dev/v1/context/health` returned V2's generic `404 not_found`. A deployed handler checks auth before routing, so it would answer 401 or 503, never 404. Production: **BLOCKED / not evidenced.** |
| Consumer secret present? | **BLOCKED.** The Cloudflare API token available to Claude has no Workers-read permission (empty script list), so secret names cannot be listed. | **BLOCKED**, same reason. |
| Live E2E retrieval | **BLOCKED** until deployed and authorised | **BLOCKED** until deployed and authorised |

**Prerequisites for live verification** (each an owner-authorised operational step, not part of this contract):
1. Merge and deploy #13 and #272.
2. Set `CPX_READ_TOKEN_V1` and `CPX_READ_TOKEN_V2` (32+ random characters, separate values) as Worker secrets, and the V1 value as a CryptoPredictX GitHub secret. CryptoPredictX does not need the V2 value since 24 Dec 2026.
3. Configure a platform-level rate limit.
4. Run one read-only call per route from CryptoPredictX and record a redacted result.

**Known divergence (non-blocking):** the two Workers carry separate copies of `cpx-context-api.js` whose source catalogues differ. For example, Fear & Greed is `excluded` in V1's copy but `metadata_only` in V2's copy; sentiment is excluded project-wide, so V2 should say `excluded`. The routes, envelope and auth logic are identical.

No merge, production secret provisioning, Worker deployment, production invocation, schedule change, public ledger write or model activation is authorised by this document.
