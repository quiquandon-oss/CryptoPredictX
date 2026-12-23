# QUI-60 — Compliant macro-source replacement (WP01.3)

*Updated by **Antigravity** on 20 Dec 2026 (~13:15 UTC) with direct live read-only CSV/XML probes, adapter hardening, and official schedule/policy evidence.*

## FRED restriction (DROPPED)
FRED is **DROPPED** for CryptoPredict X model development and retained ledger/archive use under current FRED legal/API terms (which restrict AI/ML development/training and storing/caching/archiving API content). A PulseWorker relay or successful HTTP response is transport evidence only and does not grant data-use permission. Do not fetch FRED observations for features, training, evaluation, caching, or ledger/archive retention.

Third-party equity indices previously queried via FRED (`NASDAQCOM`, `SP500`) remain **BLOCKED** pending independent source rights and compliance clearance.

## Canonical macro source & API matrix

| Source / Series | Status | Endpoint / Key | Publication schedule (official) | Reuse terms (summary) | Non-equivalence / caveats |
| --- | --- | --- | --- | --- | --- |
| **FRED** `DGS2`, `DGS10` (via PulseWorker V1/V2) | **DROPPED** | `/v1/context/fred/series/{series}/observations` | Daily (H.15) | Prohibited for AI/ML dev & API archiving without written license | Transport only; do not ingest or retain |
| **FRED** `NASDAQCOM`, `SP500` | **DROPPED** | PulseWorker V1 | Daily close | Third-party rights + FRED terms block model/archive use | Separate licensed source required |
| **ECB YC** AAA euro-area spot yields `SR_2Y`, `SR_10Y` | **CANDIDATE (live CSV verified)** | `https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.{SR_2Y,SR_10Y}?startPeriod=...&endPeriod=...` | Every TARGET business day at **12:00 CET** (11:00 UTC winter / 10:00 UTC CEST); daily history from **6 Sep 2004** | Free reuse (commercial & non-commercial) with attribution (`"Source: ECB statistics."`) and **unmodified** statistics/metadata; third-party excluded; revisions possible | Euro-area AAA Svensson zero-coupon spot curve — **not** U.S. Treasury par yields or FRED `DGS2`/`DGS10`. Prior-vintage recovery not yet demonstrated on a revised observation. No published numeric rate limit found. |
| **ECB EST** €STR (`EST.B.EU000A2X2A25.WT`) | **VERIFIED (read-only candidate)** | `https://data-api.ecb.europa.eu/service/data/EST/B.EU000A2X2A25.WT` | 08:00 CET on TARGET2 business days (refers to previous business day) | Same ESCB public statistics reuse policy (`CONF_STATUS=F`) | Overnight short rate, **not** a 2Y/10Y yield-curve substitute |
| **U.S. Treasury** daily nominal par yield curve `BC_2YEAR`, `BC_10YEAR` | **CANDIDATE (live XML verified)** | `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value={year}` | Usually by **6:00 PM Eastern Time** each trading day; daily history from **1990** | Official U.S. federal publication; no API key; formal legal clearance for redistribution/derived model features left open for owner review | Closer U.S. rates benchmark than ECB, but **not** asserted identical to FRED `DGS2`/`DGS10` (indicative bid-side quotes; monotone-convex spline since **6 Dec 2021**). `entry/updated` can reflect later feed updates, not original publication time. |

## Implemented adapter 1: ECB AAA euro-area spot yield curve (`crates/cpx-ingest/src/macro_data.rs`)
- Dataset: ECB `YC`; series keys:
  - 2Y: `B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y`
  - 10Y: `B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y`
- Representation: SDMX CSV via `Accept: text/csv`. Unit: `PCPA` (percent per annum). Frequency: daily businessweek (`B`). Collection indicator: end of period (`E`). Methodology: Svensson model, continuous compounding.
- Hardening & provenance:
  - Uses existing `cpx_ingest::Transport`; bounded 400-day range; strict RFC3339 UTC timestamp validation.
  - Treats **zero-byte**, whitespace-only, and header-only HTTP 200 CSV responses as `Ok(vec![])` (matching live ECB behavior for empty weekend/holiday windows). Malformed non-empty CSV remains an error.
  - Skips explicit ECB missing markers (`.` or empty) without forward filling; rejects non-numeric values.
  - Rejects duplicate `TIME_PERIOD` rows and sorts output chronologically by `observation_date`.
  - Preserves `obs_status` (`OBS_STATUS`), `obs_conf` (`OBS_CONF`), `raw_response_sha256` (lowercase hex SHA-256 of raw response bytes), and caller-supplied `retrieved_at_utc`.
  - Read-only; no persistence, cache, archive writes, or model activation.

## Implemented adapter 2: U.S. Treasury daily par yield curve (`crates/cpx-ingest/src/treasury.rs`)
- Official Atom/OData XML feed (`daily_treasury_yield_curve`), queried per bounded calendar year (`field_tdr_date_value={year}`).
- Maps exact named XML properties only (never positional):
  - Observation date: `d:NEW_DATE` (date-only midnight check).
  - 2Y: `d:BC_2YEAR`.
  - 10Y: `d:BC_10YEAR`.
  - Bulk feed update timestamp: Atom `updated` stored as `feed_updated_at_utc` (bulk feed re-stamp metadata, **not** an original publication or vintage timestamp; verified across 2025 where all 250 entries share one `<updated>` value).
- Hardening & provenance:
  - Exact XML tag-name boundary matching (`>`, `/`, or ASCII whitespace) so prefix collisions like `d:BC_2YEARDISPLAY` / `d:BC_30YEARDISPLAY` cannot interfere.
  - Handles omitted optional tenor elements (per the official Treasury XML changes notice) as well as explicit OData null / self-closing tenor tags (`<d:BC_2YEAR m:null="true" />`, `<d:BC_10YEAR m:null="true"/>`) as missing values (skipped without failing the whole year and never forward-filled or zero-filled). Fails closed with a schema error if a non-empty yearly response omits the requested tenor element from **every** entry (distinguishing schema/field-name changes from legitimate null/empty missing values). Required `d:NEW_DATE` and `updated` tags remain fail-closed.
  - Fails closed if a response hits the documented **300-row** page cap (**primary truncation guard** — the live Treasury feed paginates by numeric `page` param and omits `rel="next"`). Also checks defensively for `<link rel="next">` including optional whitespace around `=`.
  - Rejects duplicate `observation_date` entries and sorts chronologically.
  - Labels observations on/after **6 Dec 2021** as `monotone_convex_spline` and earlier observations as `quasi_cubic_hermite_spline`.
  - Records `raw_response_sha256` of the raw XML body bytes.
  - Read-only; no persistence, cache, archive writes, or model activation.

## Reproducible live probe evidence — Antigravity, 20 Dec 2026 (~13:14 UTC)

All probes were unauthenticated, read-only HTTPS GETs. No observations were persisted or activated.

### ECB YC SDMX CSV (`data-api.ecb.europa.eu`)
1. **2Y (`SR_2Y`, `startPeriod=2026-12-01&endPeriod=2026-12-20`, `format=csvdata`)**
   - HTTP/2 `200`, `content-type: text/csv`, `7622` bytes, `14` lines (1 header + 13 obs: `2026-12-01`..`2026-12-17`).
   - `last-modified: Fri, 18 Dec 2026 11:00:00 GMT` (matches official 12:00 CET TARGET business-day schedule).
   - Latest row: `2026-12-17`, `OBS_VALUE=2.9694385018`, `OBS_STATUS=A`, `OBS_CONF=F`, `COLLECTION=E`, `TIME_FORMAT=P1D`, `UNIT=PCPA`, `DECIMALS=6`.
   - Response SHA-256: `d2da17d2be9cde38f6de78f32becbeb2e43016ead9b4bce9972a61d419b25240`.
2. **10Y (`SR_10Y`, `startPeriod=2026-12-01&endPeriod=2026-12-20`, `format=csvdata`)**
   - HTTP/2 `200`, `content-type: text/csv`, `7676` bytes, `14` lines (1 header + 13 obs: `2026-12-01`..`2026-12-17`).
   - `last-modified: Fri, 18 Dec 2026 11:00:00 GMT`.
   - Latest row: `2026-12-17`, `OBS_VALUE=3.2139250102`, `OBS_STATUS=A`, `OBS_CONF=F`, `UNIT=PCPA`.
   - Response SHA-256: `0351653c17fdaa71c02e661927abd3acde3bf8a6dca80990812544eeac4e2f5e`.
3. **Empty weekend window (`SR_2Y`, `startPeriod=2026-12-19&endPeriod=2026-12-20`, `format=csvdata`)**
   - HTTP/2 `200`, `content-type: text/csv`, **`0` bytes** (`last-modified: Fri, 18 Dec 2026 11:00:00 GMT`). Confirms the empty-200 fix in `macro_data.rs`.
4. **Delta (`updatedAfter=2026-12-18T00:00:00Z`, `Accept: text/csv`)**
   - HTTP `200`, `1015` bytes, `2` lines (header with `ACTION` column + 1 row: `2026-12-17`, `ACTION=Replace`).
5. **History (`includeHistory=true`, `2026-12-15`..`2026-12-17`, `Accept: text/csv`)**
   - HTTP `200`, `2104` bytes, `4` lines (header + 3 rows); parameter accepted, but no older revisions exposed in this sample.

### U.S. Treasury XML (`home.treasury.gov`)
1. **Single-year feed (`data=daily_treasury_yield_curve&field_tdr_date_value=2026`)**
   - HTTP/2 `200`, `content-type: application/xml`, `374545` bytes, **`242` entries** (`2026-01-02`..`2026-12-18`), no `<link rel="next">`.
   - `last-modified: Fri, 18 Dec 2026 20:50:54 GMT` (~15:50 EST; consistent with the official "usually by 6:00 PM ET" guideline).
   - Latest entry (`2026-12-18`): `d:BC_2YEAR=4.81`, `d:BC_10YEAR=4.98`, `updated=2026-12-18T20:49:18Z`.
   - Observed schema note: `d:BC_30YEARDISPLAY` is present alongside `d:BC_30YEAR` in the live feed (confirming the need for exact tag-boundary matching). Zero null values in `BC_2YEAR`/`BC_10YEAR` in 2026.
   - Vintage caveat: the `2026-01-02` entry carries `<updated>2026-11-24T08:56:12Z</updated>` (18 distinct `updated` timestamps across 242 entries), proving `entry/updated` is **not** guaranteed to be original publication time.
   - Response SHA-256: `e692aa69426056df5da118399b958d220917710cbd813c26e2a6dbbcb54cf8cd`.
2. **Pagination check (`data=daily_treasury_yield_curve&field_tdr_date_value=all&page=0`)**
   - HTTP `200`, `385575` bytes, **`300` entries** (`1990-01-02`..`1991-03-14`), **`rel="next"` absent**. Confirms official zero-based numeric pagination docs and justifies failing closed at `>= 300` rows.

## Point-in-time contract for future collector integration
Before any macro series enters a feature pipeline or ledger:
- Store `first_seen_utc` (set by the collector, never the adapter) and `raw_response_sha256` (plus HTTP `last-modified` header when archived).
- Do not expose an observation before its fixed conservative UTC `available_at` timestamp (until summer DST release-time evidence exists): **ECB YC = next TARGET business day at `13:00 UTC`** (winter observed `11:00 UTC`); **U.S. Treasury = same observation date at `23:00 UTC`** (observed `20:50 UTC` EST); or `first_seen_utc` if later.
- Treat `feed_updated_at_utc` (Treasury Atom `updated`) and `last-modified` (ECB) as bulk metadata signals only, not original-vintage guarantees.

## Remaining open gates before model/ledger activation
- Independent exact-head review of PR #31 (reciprocal review rule; Antigravity does not self-approve/merge).
- Formal source-terms/legal sign-off on derived model features & public-ledger retention for both ECB (unmodified-statistics clause) and U.S. Treasury.
- Prior-vintage revision demonstration (neither ECB `includeHistory=true` nor Treasury XML has yet demonstrated recovering an older value for a known revised date).
- Operational rate-limit policy (no numeric limit published in the reviewed ECB API docs; keep polling bounded to once per business day after release).
- **Value-semantics gate before model use:** define an allowed `OBS_STATUS` list (e.g., `A`), explicit missing-vs-unpublished handling (the adapter drops `M` empty rows and keeps `E` rows; `models/macro_features.py` uses only `A` for the ECB change and leaves it null otherwise; the adapter itself is unchanged), and numeric range checks (preventing implausible outliers such as `99999`).
- Separate owner governance decision to enable macro features and define exact feature contracts (keep macro features disabled until then).
- Reconcile architecture README documentation in PR #18 (removed from PR #31 to avoid conflict and stale Cloudflare wording).

## Official references
- ECB yield curves & publication time (12:00 CET): https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_area_yield_curves/html/index.en.html
- ECB yield curve methodology: https://data.ecb.europa.eu/methodology/yield-curves
- ECB ESCB statistics reuse policy: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html
- ECB YC series pages: https://data.ecb.europa.eu/data/datasets/YC/YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y and https://data.ecb.europa.eu/data/datasets/YC/YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y
- ECB API help: https://data.ecb.europa.eu/help/api/data and https://data.ecb.europa.eu/help/api/content-negotiation
- U.S. Treasury yield curve methodology (6:00 PM ET / monotone-convex spline): https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology
- U.S. Treasury XML feed documentation (0-based pagination, 300-row cap): https://home.treasury.gov/treasury-daily-interest-rate-xml-feed
- U.S. Treasury XML changes notice: https://home.treasury.gov/developer-notice-xml-changes
- U.S. Treasury site policies & notices: https://home.treasury.gov/subfooter/site-policies-and-notices
- FRED API Terms of Use (dropped): https://fred.stlouisfed.org/docs/api/terms_of_use.html

## Stage 1 probe (candidate only, not run by any workflow)

`cpx-macro-probe <ecb|treasury|all> <start> <end> --out <file>` fetches the selected series through the merged adapters and writes one `cpx-macro-snapshot/1` JSON document to the named file (it refuses to overwrite). Stdout carries only a redacted line per series (count, last date, hash prefix), never a value or raw body. All-or-nothing per selection: any adapter error fails the run, so a failed series is never mistaken for "no data". Values stay decimal strings as published; `retrieved_at_utc` is the later of the wall clock read after the last response and the start time plus the MONOTONIC elapsed time (rounded up, plus 1 s), so a wall-clock step during the fetch cannot make it earlier than the last response (schema `cpx-macro-snapshot/2`; schema 1 stamped it before the requests and must be rejected by consumers), `fetch_started_at_utc` is the clock before the first request; neither is a vintage time. No ledger, model or workflow uses it. Raw snapshots must not go to the public repository or logs; storage location is an open owner/legal gate.

## Stage 2: `M1-macro-rates` (candidate only, disabled by default)

`models/macro_features.py` builds point-in-time features from `cpx-macro-snapshot/2` documents (the schema-2 producer `cpx-macro-probe` merged in #37; schema 1 is rejected); `models/macro_model.py` tilts the B1 class prior by `-0.05 * tanh(d10y_5d_pp / 0.25)` (UP/DOWN only, NEUTRAL unchanged, nothing fitted; the sign is a hypothesis, scored like every model, no promotion without evidence and an owner decision). Spread and ECB changes are recorded as evidence and do not enter the tilt.

Visibility at an origin requires all of: snapshot `retrieved_at_utc` at or before the origin (stamped by the producer as the later of the post-fetch wall clock and start + monotonic elapsed + 1 s, so never earlier than the last response; schema 2 only; schema 1 stamped it before the requests and is rejected; back-filled snapshots are invisible); observation past its availability time (Treasury date D at D 23:00 UTC; ECB date D at the next weekday 13:00 UTC); latest visible vintage wins and changed values are counted in `revisions_seen`. Missing, stale (> 4 days), short (< 6 observations), malformed, out-of-range (-5 to 30 percent), duplicated or structurally invalid data (including a corrupt JSONL line) gives a status and one `no_prediction` event per model, asset and origin, never a fill. A failed evaluation stores no feature row, so a late or corrected snapshot can still recover the same origin inside the 45-minute window; only an OK row is stored and reused.

The fixed availability times are assumptions kept as a second guard; the real point-in-time guard is the retrieval-time rule. Treasury evidence: in the 8 real yearly feeds the feed `updated` stamp is never earlier than 19.8 h after 00:00 UTC of the observation date (3 h margin to 23:00 UTC; the stamp is feed metadata, not proof of first publication). ECB publication time is unverified (the CSV carries none); tighten both from collector first-seen data.

`python -m models.macro_model` does nothing unless `CPX_M1_ENABLED=1`; no workflow sets it. Activation needs the ECB/Treasury terms, vintage and storage decisions (QUI-60). Only derived values may ever reach the public ledger, and only after legal clearance; raw snapshots stay in the private store.

**`no_prediction` events are attempt history.** Each event records that one evaluation of one asset at one origin could not produce an M1 forecast (`"semantics": "attempt_history"`). It is not the final disposition of the origin: if a late or corrected snapshot lets a later run in the same 45-minute window write the forecast, the earlier event stays (the ledger is append-only) and the forecast is the outcome. At most one event is written per model, asset and origin. No consumer in this repository reads events to decide an origin's outcome (the report, verifier and dashboard use forecasts and outcomes only); a regression test pins that, so a future consumer must treat events as attempts.

## Terms check of 23 Dec 2026 (not legal advice)
Read from the official pages on 23 Dec 2026.

| Source | What the page says | Effect for this project |
|---|---|---|
| [ESCB statistics reuse policy](https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html) | Free access and reuse of publicly released statistics, commercial or not. Conditions: quote the source (e.g. "Source: ECB statistics.") and do not modify the statistics or metadata. No third-party data without permission from the originator. No continuity promise. | The general policy supports reuse under these conditions. It is **not** a blanket approval of every API, series, metadata field, third-party component or caching practice. The exact series and endpoint still need a check. |
| [ECB disclaimer and copyright](https://www.ecb.europa.eu/services/using-our-site/disclaimer/html/index.en.html) | Accurate reproduction with the ECB cited. "If the information is modified by the user (e.g. by seasonal adjustment of statistical data or calculation of growth rates) this must be stated explicitly." In documents that are sold, buyers must be told that the information is free on the ECB site. | Keep raw observations unmodified. Label derived features (changes, spreads) as computed by this project. Assess the buyer notice before any paid product uses the data. |
| [data.gov entry, Daily Treasury Yield Curve Rates](https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates) (identifier `015-DO-020`, publisher Treasury, Office of Debt Management, modified 2025-02-11) | `license`: [CC0 1.0](http://creativecommons.org/publicdomain/zero/1.0/); `accessLevel`: public. | The agency's catalog record dedicates this dataset to the public domain. **Limit:** the record points to the Treasury HTML rates page (old URL), not to the XML feed that this project reads. |
| [Treasury site policies](https://home.treasury.gov/subfooter/site-policies-and-notices), [privacy policy](https://home.treasury.gov/subfooter/privacy-policy), [XML feed page](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed) | No reuse or licence statement found on these pages. | No conflicting term found. |
| [USAGov copyright guidance](https://www.usa.gov/government-copyright) | Not everything on a federal website is a government work; check with the agency. U.S. law may not protect government works abroad, but other jurisdictions may. | This project operates outside the U.S.: a legal reading stays useful before a paid product uses the data. |

Treasury dataset and endpoint in scope: daily nominal par yield curve (`BC_2YEAR`, `BC_10YEAR`), `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve`. Reuse basis recorded: the CC0 data.gov record above. That the XML feed is the same dataset is an inference from the content, not a statement by Treasury.

Controls: ECB and U.S. Treasury stay **CANDIDATE**. `CPX_M1_ENABLED` stays unset. No series status change, collection, storage activation, model feature activation or public-ledger publication. Legal and owner review stay open.
