# QUI-60 — Compliant macro-source replacement

## FRED restriction
FRED is disabled for CryptoPredict X model development and retained ledger/archive use. A PulseWorker relay or successful HTTP response is transport evidence only and does not grant data-use permission. Do not fetch FRED observations for features, training, evaluation, caching, or ledger/archive retention.

## Implemented candidate: ECB AAA euro-area spot yield curve
Dataset: ECB YC. Series keys:
- 2Y: `B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y`
- 10Y: `B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y`

API: `https://data-api.ecb.europa.eu/service/data/YC/{series-key}?startPeriod=YYYY-MM-DD&endPeriod=YYYY-MM-DD`
Representation: CSV via `Accept: text/csv`. Frequency: daily businessweek. Unit: percent per annum. Collection indicator: end of period. Method: ECB Svensson-modelled spot zero-coupon yield curve, continuous compounding. ECB methodology says daily data availability from 6 September 2004.

The adapter uses the existing `cpx_ingest::Transport`, makes bounded read-only requests (maximum 400-day range), records observation date separately from caller-supplied UTC retrieval time, skips the ECB dot missing-value marker, rejects malformed dates/values, and has no persistence/cache/archive/model side effects.

## Non-equivalence
ECB AAA euro-area spot zero-coupon rates are not US Treasury par yields and are not FRED DGS2/DGS10 equivalents. They represent a euro-area rates signal. Preserve geography, issuer-quality scope, methodology, tenor, unit and observation date in any future feature contract. No direct replacement mapping is asserted.

## U.S. Treasury candidate
Treasury publishes daily par yield curve rates based on indicative closing market bid quotations on the most recently auctioned Treasury securities. Official XML feed:
`https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value=all`
Treasury Fiscal Data API is open, free and documents unrestricted use, but the exact dataset endpoint and fields for daily par-yield observations still require verification. Treasury par yields are methodologically distinct from ECB Svensson spot yields. Keep Treasury as CANDIDATE until schema/history evidence is captured.

## Known gaps before production/model use
- GitHub Actions Rust fmt, Clippy and tests must pass.
- A controlled read-only live ECB probe for both tenors is still required.
- Exact ECB key dimensions and project-level terms disposition require independent source-register confirmation.
- ECB historical-vintage/revision retrieval is not yet demonstrated; API-level `includeHistory` support alone is insufficient.
- ECB quotas/rate limits have not been quantified.
- Verify Treasury's current XML/API schema, 2Y/10Y fields, history and usage terms before implementing a second adapter.
- Keep macro features disabled until a separate governance decision approves definitions and point-in-time treatment.

## Official sources
- ECB yield curve methodology: https://data.ecb.europa.eu/methodology/yield-curves
- ECB YC metadata: https://data.ecb.europa.eu/data/datasets/YC/data-information
- ECB API data retrieval: https://data.ecb.europa.eu/help/api/data
- ECB content negotiation: https://data.ecb.europa.eu/help/api/content-negotiation
- U.S. Treasury interest-rate statistics: https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics
- U.S. Treasury XML feed: https://home.treasury.gov/treasury-daily-interest-rate-xml-feed
- U.S. Treasury Fiscal Data API: https://fiscaldata.treasury.gov/api-documentation/


## Official series-key confirmation — 20 Dec 2026

The ECB Data Portal's official series pages confirm both exact keys and definitions:
- 2Y: `YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y` — AAA yield curve 2-year spot rate, daily businessweek, percent per annum, end-of-period.
- 10Y: `YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y` — AAA yield curve 10-year spot rate, daily businessweek, percent per annum, end-of-period.

Official series pages: https://data.ecb.europa.eu/data/datasets/YC/YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y and https://data.ecb.europa.eu/data/datasets/YC/YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y.
