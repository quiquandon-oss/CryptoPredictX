# PulseWorker V1/V2 → CryptoPredict X raw-source API contract

**Contract version:** `context-api-v1`  
**Status:** implementation contract documented; live deployment and end-to-end availability not yet verified.  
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

The example is illustrative, not a live response. FRED observations preserve provider `date` and `value`, including the literal `"." ` missing marker. FRED dates are date-only; do not fabricate an intraday timestamp. CoinGecko market-chart arrays preserve provider millisecond timestamps. `retrieved_at` is the Worker-side provider retrieval time. The CryptoPredict X client separately records its own response-received time as `consumer_retrieved_at_unix_ms`.

## 3. Source and data-transfer policy

Only these raw provider payloads are currently permitted by this interface:
- FRED observations from the series allowlists above.
- CoinGecko global, markets and market-chart responses through PulseWorker V1 only.

The API must not read D1 or expose sentiment, composites, source weights, risk regimes, GLM outputs, event classifications, forecasts, learning outputs, CoinMarketCap payloads, ETF rows, SoSoValue, news bodies, Foufi transcripts/digests, or other processed CryptoPulse outputs.

The source catalogue uses explicit dispositions: `raw_api_allowed`, `metadata_only`, `private_only`, `disabled`, `excluded`, and `derived_excluded`. Raw ETF data remains private-only. Stablecoin data remains context-only. A catalogue entry or technical endpoint is not approval to transfer data.

## 4. Authentication and secret boundary

- PulseWorker V1 consumer secret name: `CPX_READ_TOKEN_V1`.
- PulseWorkerV2 consumer secret name: `CPX_READ_TOKEN_V2`.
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

The Rust client in `crates/cpx-ingest/src/context.rs` supports health, source catalogue, FRED observations and V1-only CoinGecko retrieval. It preserves the raw observations, provenance, provider timestamp semantics and a SHA-256 hash of canonical observation JSON. It also records the client-side response-received timestamp.

The client remains isolated: it is not wired into scheduled ingestion, candle collection, feature generation, forecasting, outcome resolution or the public forecast ledger. No source context is activated as a model feature by this contract.

## 7. Deployment and verification status

As checked on 20 December 2026:
- PulseWorker PR #13: open, draft; latest implementation branch `cpx/raw-context-api-v1`.
- PulseWorkerV2 PR #272: open, draft; latest implementation branch `cpx/raw-context-api-v1`.
- CryptoPredictX PR #21: merged; client code exists but remains isolated.

The Worker PRs explicitly exclude consumer-secret provisioning and Worker deployment. The exact authoritative deployed base URLs, deployed code revisions, secret presence and live endpoint responses have not been independently verified. Therefore **live source recovery remains BLOCKED / NOT VERIFIED** until a separately authorized read-only end-to-end test succeeds for each Worker.

No merge, production secret provisioning, Worker deployment, production invocation, schedule change, public ledger write or model activation is authorized by this document.
