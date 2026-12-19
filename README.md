# CryptoPredict X — Independent Crypto Forecasting

**Project state:** research/shadow development. Production release and model promotion remain gated by independent review, data-quality evidence and explicit owner approval.

This README reflects the owner-approved architecture and decisions recorded on 19 December 2026. Older Oracle-host and GitLab-CI documents are retained as historical design material and are not the active deployment plan.

## Approved architecture

- **Application repository:** public GitHub repository `quiquandon-oss/CryptoPredictX`.
- **Job runner:** GitHub Actions; primary collection trigger :07 UTC plus the owner-approved :37 UTC recovery trigger for GitHub-dropped schedules. Forecast issuance remains hourly because same-origin re-runs are idempotent; missed cycles are recovered with the collector's 8-bar overlap. Continue to verify free-tier capacity and repository isolation.
- **Primary ledger:** append-only Git data branch. Treat all ledger data as public; never store secrets or private information in it.
- **Static dashboard:** Cloudflare Pages + Cloudflare Access Free, owner-only, read-only static hosting. Cloudflare is not an ingestion, database, scheduler, model-runtime, backend or API platform for this project.
- **Archive:** private GitLab project `crypto-group9311650/Crypto-project` is read-only archive only; it is not the active CI or scheduler.
- **Optional storage:** Supabase is not a mandatory runtime or primary ledger.
- **Out of scope:** Oracle Cloud, Google Cloud, paid infrastructure and paid market-data APIs. Do not upgrade or provision paid resources.
- **Runtime:** no ChatGPT, Claude or Gemini API dependency in production.

The approved architecture has a €0 additional monthly infrastructure-cost constraint. Verify free-tier limits and capacity before expanding usage.

## Forecasting scope

- **Slice A:** BTC only. LINK, ETH, SOL and HYPE are target assets for later expansion after the BTC data-quality and evaluation gates pass.
- **Data:** fully closed 15-minute market bars. The job runner operates hourly and collects all newly closed bars since the last successful collection; this is not a 15-minute scheduler.
- **Horizons:** 1h, 4h and 24h.
- **Independent models:** statistical baselines, Chronos and TimesFM 2.5 are run and evaluated separately. No combined model/ensemble is approved.
- **Outputs:** UP / DOWN / NEUTRAL probabilities, uncertainty, origin, information cutoff, model/version, provenance and freshness/quality state.
- **Persistence:** write immutable forecasts before outcome resolution. Resolve separately only after the exact horizon closes with valid data. Missing/invalid outcomes remain unresolved.
- **Safety:** stale, missing or invalid critical market inputs produce `NO_PREDICTION`; never fabricate or silently substitute stale data.
- **No trading:** no automated trading or execution controls.

## Context data and prohibited inputs

ETF-flow, macroeconomic and geopolitical information remains separate context until predictive value is demonstrated by a pre-registered, leakage-safe evaluation and the owner explicitly approves integration. FOUFI is a distinct YouTube video-derived information stream, not a sentiment feed: its public RSS metadata is reachable, but compliant transcript access and category extraction remain unverified. Keep it as context-only and outside predictive features until separately evaluated and approved.

Do not use CryptoPulse V1–V4 code, data, services, databases, workers, secrets, infrastructure, pipelines, sentiment, model outputs or archives. CryptoPulse-origin sentiment and sentiment-derived labels are prohibited. GLM is excluded. SoSoValue is removed. Independent external sentiment is not approved.

## Six-stage application flow

1. Acquire market data and separately collect ETF, macro and geopolitical context.
2. Validate data and store provenance, timestamps, quality and revisions.
3. Calculate point-in-time market features and regime snapshots.
4. Run baselines, Chronos and TimesFM 2.5 independently.
5. Persist forecasts before separate outcome resolution and historical evaluation.
6. Present Overview, Forecasts, Evidence and System in the read-only dashboard.

## Current delivery status — 19 December 2026

| Work package | Current status |
|---|---|
| WP01 — source/API register and €0 verification | In progress. CoinGecko covers the five target assets; DeFiLlama free stablecoin snapshots (491 assets / 219 chains) are verified with connector handoff QUI-56; OKX options were probed for one expiry only; UN News RSS is a context-only candidate; FOUFI RSS metadata works; GDELT is rate-limited; ECB series response, secure raw FRED access and a primary raw ETF-flow source remain unverified. |
| WP02 — ingestion and immutable ledger contract | Core ingestion and immutable ledger contract marked Done in Linear; DeFiLlama context connector follow-up QUI-56 is in progress. |
| WP03 — point-in-time features and regimes | Draft PR #12; latest CI #97 passed. Actual sealed-WP02 copied-ledger compatibility replay and Claude's complete independent review remain release blockers. |
| WP04 — baselines and walk-forward evaluation | Blocked by WP03. Existing B0/B1/B2 code is present; frozen neutral-band protocol and complete walk-forward metrics remain to be implemented. |
| WP06 — hourly orchestration | Owner-approved PR #16 is merged: :07 primary + :37 recovery trigger; forecast issuance remains hourly because reruns are idempotent. PR #16 CI #93 and merge CI #96 passed. Partial C1/C2 recovery follow-up QUI-57 is in draft PR #19; latest CI #108 passed, Claude review pending. PR #17 (remove recovery trigger) was closed as superseded, not merged. |
| WP07 — static mobile dashboard | Draft PR #15; CI #94 passed, including static site-contract tests. Browser-based Android/desktop layout, touch and keyboard verification remains outstanding. |
| WP08 — independent audit and release gate | Backlog; requires WP07 and the upstream evidence gates. |

## Repository map

- `crates/cpx-ingest/`: public market-data adapters and validation.
- `crates/cpx-ledger/`: collection, forecast/outcome records, append-only ledger and reporting.
- `crates/cpx-core/`: shared contracts and point-in-time technical features.
- `models/`: independent challenger model workers.
- `site/index.html`: static mobile-first dashboard.
- `.github/workflows/collect.yml`: scheduled collection/forecast/report workflow.
- `docs/technical-feature-contract-v2.md`: WP03 feature and regime contract.

## Governance and release controls

- Keep changes small, reviewable and tied to Linear work packages.
- ChatGPT and Claude must independently review each other's work; no self-approval.
- Run CI and required replay/recovery tests before merge.
- Keep production deployment separate from ordinary CI.
- Do not merge, deploy, provision, spend, change billing, or activate new sources/models without the required owner approval.
- G5 release approval remains with the owner. Until then, the project stays in research/shadow state.
