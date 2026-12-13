# ChatGPT review ÃÂ¢ÃÂÃÂ V2 reuse inventory

Date: 2026-12-13  
Owner: ChatGPT  
Source commits:
- `quiquandon-oss/PulseWorkerV2@77fc1b5fed9dccf1aedb540f8dc02793e433033c`
- `quiquandon-oss/CryptoPulseV2@71e47d5ad93b1e6e8656674c12c1290a1691e78c`

## Result

The inventory contains **184 curated item-level rows**: 182 PulseWorkerV2 rows and 2 CryptoPulseV2 rows.

- All 184 rows are PENDING independent review. The inventory schema requires the reviewer to be the other agent; ChatGPT cannot accept its own rows.
- PW-026 has a known Stage 7 test collection/import-path issue. Rerun the test from the repository root with the correct import path; the collection error is not an implementation test result.
- Classifications: 96 PORT/ADAPT, 85 REFERENCE ONLY, 3 REJECT, 0 REUSE AS-IS.
- No legacy runtime component is approved for direct reuse. The new architecture is Rust + Supabase, not Cloudflare/D1.

## Tranche 16 â forecasting evaluation and outcome tests

Eight test files were added as candidate rows PW-167 to PW-174. Static review only; ChatGPT did not execute these tests.

- `research/test_prediction_eval.py` (19 tests): seal boundaries, past-only features, gap handling, as-of joins, no-lookahead, common eligible sets, deterministic metrics, abstention and non-overlapping units. Adapt the legacy seal and horizon set to the new 15-minute / 1h, 4h and 24h protocol.
- `research/test_prospective_eval.py` (6 tests): frozen population start, checkpoint-only reporting, unresolved exclusions, Holm correction, duplicate/tie handling and first-window decisions. Legacy EXP-003/004 and 12h/24h assumptions require adaptation.
- `research/test_resolver.py` (18 tests): mandatory bounds, indexed and bounded queries, as-of no-lookahead and read-only behavior. SQLite/D1 schema and legacy horizon assumptions require adaptation.
- `research/test_outcome_engine.py` (29 tests) and `research/test_outcome_engine_history_anchor.py` (12 tests): exact horizon selection, strict future timestamps, unresolved outcomes, bounded reads and read-only behavior. BTC-only D1/SQLite fixtures and legacy 1/3/6/12/24h horizons are not reusable as-is.
- `research/test_resolution_slot_audit.py` (4 tests): documents how a legacy 3-hour slot rule can change resolved prices and correctness. REFERENCE ONLY; retain as a warning case, not as the new 15-minute resolution rule.
- `research/test_feature_information.py` (2 tests): Spearman screening and past-only volatility checks. Revalidate sample thresholds and features.
- `research/test_power.py` (5 tests): correlation and exact sign-test power calculations. Recalculate all sample sizes for the new protocol; do not reuse old experiment plan constants.

Seven test files are PORT/ADAPT candidates; the 3-hour resolution-slot audit is REFERENCE ONLY.

## Independent integrity correction

Claude identified 14 incorrect SHA-256 values among PW-027 to PW-071. ChatGPT independently fetched the exact source files at `PulseWorkerV2@77fc1b5fed9dccf1aedb540f8dc02793e433033c` as base64, decoded the original file bytes, and recomputed SHA-256. All 14 corrected values match the raw file bytes. All 14 Git blob IDs also match the source commit. The CSV records the corrected hashes and the actual byte-level method. Claude must re-review the corrected rows before any row is marked ACCEPTED.

## Full source-tree manifest

The exact immutable source trees contain 828 tracked files:
- PulseWorkerV2: 533 files. 182 are in the curated candidate inventory; 351 remain individually unreviewed.
- CryptoPulseV2: 295 files. 2 are in the curated candidate inventory; 293 remain individually unreviewed.

`v2-tree-manifest.csv` records every file path, mode, Git blob SHA, size and status. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is only a provenance/coverage record. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

## Key reuse decisions

### PORT/ADAPT
- Technical candle acquisition, snapshot interpretation and API contract. Adapt to the approved 15-minute multi-asset input contract.
- GLM output validation, versioned contracts, bounded learning, evidence-package construction, lanes and regime logic. Replace Cloudflare Workers AI and D1 dependencies.
- GLM evidence provenance, source independence, strict citation, bounded output schema, explicit NO_SIGNAL and baseline separation.
- Deterministic technical indicators and closed-candle snapshot quality. Recalculate for 15-minute/multi-asset scope; thresholds remain provisional and correlated indicators must not be counted as independent evidence.
- Zero-additional-spend sentiment design, source families, event-vs-prediction separation, point-in-time context, uncertainty and evidence citations.
- PEV-1P no-peeking guard and frozen prospective evaluation controls. Re-specify the window, assets and horizons; do not reinterpret the frozen legacy period.
- Free event/evidence orchestration, deterministic event identity, idempotent persistence and source freshness.
- Hypothesis lifecycle with deterministic evidence gates, repeatability, association, incremental-value and out-of-sample checks. No automatic promotion.
- Source coverage, association, incremental-value and family-discrimination analyses. Rebuild for new assets and source families; association is not causation.
- Source dynamics, stale/missing distinction, recurrence and independent-source confirmation. Recalibrate thresholds and independence keys.
- Statistical primitives for correlation, OLS, RMSE and multiple-testing correction. Validate assumptions and numeric edge cases.
- Error taxonomy with facts, descriptive classifications and candidate hypotheses kept separate; error overlap analysis remains diagnostic.
- Descriptive movement distributions and predeclared power/sample-size calculations. Recalculate thresholds and sample sizes for the new assets and horizons.
- Append-only observation archive with required provenance and conflict-on-different-content behavior.
- Provider-agnostic source support/contradiction classification, kept separate from whole-series redundancy.
- Deterministic research agent loop with append-only decisions, outcome waiting and hard status cap at OBSERVATION/MONITOR. No automatic promotion.
- Event evidence sufficiency with separate relevance, interpretation, conflict and publisher-independence checks. A publisher count alone is not proof of evidence quality.
- Research governance: point-in-time inputs, no retrospective predictive claims, out-of-sample validation and human approval.
- Human-confirmed research-case flow and untrusted AI-response parsing. Keep AI outputs as drafts until evidence and a human reviewer confirm them.
- Permanent experiment IDs and explicit proposal, implementation, validation, review and promotion lifecycle.
- Three event timestamps: event occurrence, first credible public availability and system discovery. Do not substitute one for another.
- Chronological evaluation, point-in-time outcome resolution, prospective statistical checkpoints, feature diagnostics and PEV-1P no-peeking provenance guard. Adapt to the new assets, horizons and evaluation protocol.
- QUI-13 evidence schemas, offline bundle construction, explicit source mappings, strict timestamp validation, secret-pattern rejection, exact forecast matching and reject-preserving validation. Treat them as acceptance criteria; verify the actual owner-approved export before implementation.
- Sentiment V2 free-source registry, URL allow-list, freshness and bounded-fetch controls. Verify source policies and replace Worker-specific persistence and budgets.
- Bounded as-of observation joins. Validate indexes and semantics in Supabase/PostgreSQL.
- Append-only candle archive and retrieval-revision provenance. Adapt 1-hour Hyperliquid BTC/ETH/LINK assumptions to the approved 15-minute data contract.
- Database design: deterministic event identity, one-to-many evidence, immutable research request snapshots, selection provenance, distinct sentiment measures, evidence freshness and run accounting, GLM run/signal/adjustment lineage, and per-lane audit records. All schemas require a Rust/PostgreSQL redesign; no D1 SQL is approved for copying.
- Workflow patterns for bounded live evidence collection, TimesFM 2.5 and Chronos-2 pinned CPU execution, duplicate-run protection, common forecast origins, and append-only candle archiving. Rebuild on GitLab and Supabase.
- Chronos acceptance tests for shared origins, no-lookahead, duplicate prevention, immutable storage, pending outcomes and explicit failure handling. Extend to 15-minute and multi-asset scope.
- Chronos package version pinning, with compatibility and licence checks required before runtime selection.

### REFERENCE ONLY
- Cloudflare/D1 GLM runner, data adapters and display-only cross-model comparison.
- V1 learning-candidate and methodology-version schema; retain approval/versioning concepts only.
- Legacy V1 learning API, candidate manager, methodology formula and session authentication. Do not import V1 weights, D1 writes or Worker token/cookie scheme.
- Legacy Research Lab UI and handoff workflow, tied to V1 routes and methodology.
- Historical V1/D1 architecture audit and Gemini planning document context except the three-timestamp distinction.
- CMC API, client, normalized indicators and snapshot store. This is a paid CoinMarketCap integration, descriptive-only and not validated as predictive. Do not use it in the free architecture.
- Legacy dispatcher and event scheduler, tied to GitHub Actions, GitHub credentials and Cloudflare Durable Objects. Keep only allowlist, isolation, duplicate-prevention and audit principles.
- Replace-in-place prediction snapshots, which are serving caches rather than research truth.
- Legacy regime lane, which is not validated and is tied to BTC 24h and owner-specific production decisions.
- V1 source-dialogue validation and D1/SQLite mirror orchestration.
- Legacy resolution-slot audit; it identifies a potential 3h-tick horizon distortion and must not be reused as the new resolution rule.
- EXP-002 shadow/production selection comparison and progress scripts. The pairing may compare different latest-resolved predictions and different cutoffs, not forecasts of the same cycle.
- FNG-24h robustness and PEV-1 independent check; both are tied to the legacy PEV-1 data window and source-specific study.
- Stage 7 event sentiment recalculation, which explicitly lacks a validated existing event-sentiment formula; do not infer polarity from relevance or evidence count.
- Sentiment V3 CMC mappings, which are explicitly unvalidated and BTC-only. Keep only bounded GLM citation/corroboration/no-flip concepts as design references.
- Event API and D1 event storage. Preserve separation of derived events from forecasts and idempotency principles, not D1 SQL.
- Event-source relevance, event-reaction and event-evidence join analyses. They are retrospective BTC/V1 research, not forecasts or causal evidence.
- D1-backed research learning API and admin workflow. Do not copy its legacy Worker token handling or D1 writes.
- GitHub Actions CI, canary audit, Stage 7 workflow, frozen BTC experiment, legacy freshness/staleness monitors, risk-regime schedule and read-only production-chain audit. Use only control patterns; replace GitHub, Worker, D1 and issue integrations.
- k-NN shadow, GLM outcome and regime tables specific to legacy assets, horizons and prediction IDs.
- Legacy RSS event collector and event adapters; review source policy and V1 overlap before any new connector.
- Legacy V2 prediction data and selection logs. In particular, selection decisions are rolling state, not per-prediction labels.
- Legacy Sentiment V2 architecture/implementation and Cloudflare-specific operations documents; use only as historical evidence.
- CMC credit and Sentiment V3 persistence; paid provider integration conflicts with the free architecture.
- Historical event detector. Its frozen BTC thresholds and event-detection metrics are not a validated five-asset forecast model.
- Seal-safe EXP-009/010 structural checks retained as a historical audit pattern, not new-project validation evidence.

### REJECT
- Cloudflare-only `wrangler.toml` as a new runtime configuration.
- Cloudflare Worker production deployment and Cloudflare D1 production migration workflows.

## Evidence and limits

- All curated source hashes are SHA-256 over UTF-8 file content retrieved at the exact recorded commit. Git blob IDs are recorded separately.
- Static review only. ChatGPT did not run old JavaScript or Python tests. SQL migrations were not applied or executed; workflows were not dispatched.
- Claude's earlier local test results remain agent-reported until independently reproduced.
- The accepted QUI-13 export remains a separate dependency. Current V2 CSV exports are not approved 15-minute OHLCV input and must not be used as new model training labels.
- The bundle's own prospective gate correctly reports zero eligible pairs while explicit origin timestamps are absent; no origin is inferred.
- Freeze the new 15m outcome-resolution rule before generating labels; the old 3h resolution rule can shift effective forecast horizons.
- TimesFM 2.5 and Chronos checkpoint licence/terms remain a separate gate.
- The C3 r4 redacted history scan and ChatGPT triage are recorded in `v2-history-secret-scan.md` and `v2-security-review.md`. No confirmed project credential is identified by the documented scan. Re-run the scan at the actual import commit. External CI artefacts, Actions logs, release assets, deployed secrets, PNG embedded text and MP4 content are outside the verified scope.

## Operational boundary

No source code was copied into the new project. No legacy repository, Cloudflare account, D1 database, production secret, or production service was changed or accessed. No infrastructure, deployment, migration execution, workflow dispatch, or merge is authorised by this review.
