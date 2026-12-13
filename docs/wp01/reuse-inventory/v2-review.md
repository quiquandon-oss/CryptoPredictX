# ChatGPT review — V2 reuse inventory

Date: 2026-12-13  
Owner: ChatGPT  
Source commits:
- `quiquandon-oss/PulseWorkerV2@77fc1b5fed9dccf1aedb540f8dc02793e433033c`
- `quiquandon-oss/CryptoPulseV2@71e47d5ad93b1e6e8656674c12c1290a1691e78c`

## Result

The inventory contains **268 curated item-level rows**: 198 PulseWorkerV2 rows and 70 CryptoPulseV2 rows.

- All 268 rows are PENDING independent review. The schema requires the reviewer to be the other agent; ChatGPT cannot accept its own rows.
- PW-026 has a known Stage 7 test collection/import-path issue. Rerun the test from the repository root with the correct import path; the collection error is not an implementation test result.
- Classifications: 122 PORT/ADAPT, 143 REFERENCE ONLY, 3 REJECT, 0 REUSE AS-IS.
- No legacy runtime component is approved for direct reuse. The new architecture is Rust + Supabase, not Cloudflare/D1.

## Full source-tree manifest

The exact immutable source trees contain 828 tracked files:
- PulseWorkerV2: 533 files. 198 are in the curated candidate inventory; 335 remain individually unreviewed.
- CryptoPulseV2: 295 files. 70 are in the curated candidate inventory; 225 remain individually unreviewed.

`v2-tree-manifest.csv` records every file path, mode, Git blob SHA, size and status. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is only a provenance/coverage record. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

## Tranche 18 — candle, PEV and event-source tests

Eight test files were added as PW-183 to PW-190. They contain 159 test cases. Static review only; ChatGPT did not execute these tests.

- `research/test_candle_archive.py` (3): append-only candle storage, revision retention, manifest hashes and post-seal request bounds. Adapt to 15-minute candles and Supabase.
- `research/test_pev1_inputs.py` (2): fixed legacy PEV-1 manifest hashes and seal exclusion. REFERENCE ONLY; do not import historical sealed inputs as new training data.
- `research/test_pev1p_guard.py` (24): blocks evaluation before the checkpoint across builders, CLIs and direct model calls. Adapt to the new frozen prospective window and origin contract.
- `research/test_evidence_collector.py` (26): event windows, content hashes, deduplication, bounded retries, feed caps and error propagation. Verify source policy before reusing feed patterns.
- `research/test_event_source_evidence_join.py` (21), `research/test_event_source_reaction.py` (28) and `research/test_event_source_relevance.py` (34): point-in-time event/source interpretation, pre-event relevance, reaction quality and non-causal labels. Synthetic BTC fixtures only.
- `research/test_source_family_discrimination.py` (21): incremental source-family value, chronological holdout, redundancy and family-versus-candidate counts. Other horizons are context, not independent confirmation.

Seven files are PORT/ADAPT candidates; the fixed PEV-1 input manifest test is REFERENCE ONLY.

## Tranche 19 — Stage 7 and statistical diagnostics tests

Eight test files were added as PW-191 to PW-198. They contain 210 test cases. Static review only; ChatGPT did not execute these tests.

- `research/test_stage7_evidence_sufficiency.py` (11): pre/post-event evidence, source relevance, conflict and publisher-independence checks. Do not treat source count or same-window evidence as proof of predictive quality.
- `research/test_stage7_sentiment_recalculation.py` (47): legacy sentiment draft and provenance normalization. REFERENCE ONLY; no validated event-polarity formula exists. Keep scores null unless a separately validated contract is approved.
- `research/test_structural_check_exp009_010.py` (7): structural checks for legacy EXP-009/010, not predictive outcomes. REFERENCE ONLY; old seal dates and batch rules are study-specific.
- `research/test_error_classification.py` (47) and `research/test_error_overlap_analysis.py` (25): bounded error analysis, no-lookahead event matching, sample sufficiency and winner-versus-matched category diagnostics. Keep descriptive overlap separate from causal claims.
- `research/test_movement_distribution.py` (18): descriptive movement distributions, unresolved exclusions and proposed-only buckets. Recalculate thresholds.
- `research/test_stats_utils.py` (30): correlation, Fisher-z confidence intervals, Benjamini-Hochberg, partial correlation, OLS and RMSE edge cases.
- `research/test_fng_24h_robustness.py` (25): chronological 24h walk-forward and future-data isolation. FNG-only and 24h-only scope is not a new-model validation result.

Six files are PORT/ADAPT candidates and two are REFERENCE ONLY. Legacy BTC/V1 thresholds, study-specific constants and Python/D1 dependencies require adaptation.

## Tranche 26 — CryptoPulseV2 legacy browser E2E tests

Ten files were added as V2-061 to V2-070. All ten are REFERENCE ONLY. They cover the former Sentiment V2 Forecast, nine-area navigation, old Forecast/Learning screens, Portfolio, Comparison, Market Pulse, CMC beginner view, CMC, Sentiment V3 and Gemini Trader Analysis. Several tests expose LIVE or RECORD modes, production-derived fixtures or legacy V1/Worker calls. Do not execute or import these tests into the new system. Preserve only high-level test scenarios such as responsive layout, unavailable states and explicit no-network behavior; implement fresh synthetic-only tests for the new app.

## Tranche 25 — CryptoPulseV2 workflows and smoke-test controls

Ten files were added as V2-051 to V2-060. The generic smoke runner and its unit tests (V2-057/058) are PORT/ADAPT for fail-closed acceptance: non-zero exit, explicit FAIL, failed summary or missing PASS evidence must fail the gate. Eight files are REFERENCE ONLY: Claude-specific permissions, GitHub Pages deploy/test workflows, old PWA manifest, API fixture interceptor (including live mode), portfolio backup smoke test and two Node fixture scripts. Do not reuse the API fixture live/record modes; they can call legacy production endpoints. New tests must use synthetic fixtures and block external network by default.

## Tranche 24 — CryptoPulseV2 legacy audit and staging documentation

Ten files were added as V2-041 to V2-050. All ten are REFERENCE ONLY: Phase A route/D1, collector, forecasting/PEV-1P and frontend audits; CMC release-readiness, staging deployment and staging E2E reports; a historical Portfolio Capital/Planning UI handoff; old GLM orchestration evidence; and legacy Sentiment V2 screenshot evidence. These records describe prior systems and dates. Old production routes, model runs, CMC staging results and credentials are not current evidence or authorisation. No secret values were copied.

## Tranche 23 — CryptoPulseV2 audit and hackathon documentation

Ten files were added as V2-031 to V2-040. `.ai/DAILY_AUDIT.md` is PORT/ADAPT for its daily dataset-health, proper-scoring-rule, calibration and regime-analysis concepts; its old Worker schedule, D1 endpoints and confidence buckets are not reused. The other nine files are REFERENCE ONLY: historical Gemini market-intelligence role, portfolio projection, CMC hackathon submission, DoraHacks form, voiceover, credit usage, licensing, production release and safety audit. CMC is excluded from the new free architecture; historical cost, licence and production statements are not current evidence.

## Tranche 22 — CryptoPulseV2 governance and historical documentation

Ten historical documents were added as V2-021 to V2-030. All ten are REFERENCE ONLY. They cover the former Cloudflare/D1/Worker architecture, owner decisions, implementation roadmap, security register, backend handoff, Phase 0 readiness/closure, Phase A audit, and historical Aurora Learning and portfolio screen handoffs. Their access, production, quota, endpoint, model and design claims are time-bound or superseded. They do not establish current CryptoPredict X requirements, current production state or permission to access legacy services. Preserve only historical provenance and selected UI validation principles.

## Tranche 21 — CryptoPulseV2 architecture, data and design documentation

Ten documentation files were added as V2-011 to V2-020. Static review only; no runtime behavior or tests were verified.

- `.ai/AI_COLLABORATION.md` and `.ai/ARCHITECTURE.md`: REFERENCE ONLY. Their old ownership split and Cloudflare D1/Worker design do not control the current project.
- `.ai/DATA_CONTRACT.md`: PORT/ADAPT. Preserve immutable prediction snapshots, separate outcomes, source freshness and model/Git provenance. Add explicit origin and cutoff timestamps; do not retain legacy k-NN fields or horizons as requirements.
- `.ai/EXPERIMENT_PROTOCOL.md`: PORT/ADAPT. Preserve hypothesis, baseline, temporal validation, leakage review, multiple-testing awareness, challenger duration and human approval.
- `.ai/IMPLEMENTATION_PLAN.md`: REFERENCE ONLY. Its D1/Worker endpoints and migrations do not transfer unchanged.
- `.ai/MARKET_CATALYST.md`: PORT/ADAPT. Preserve event, first-public and discovery timestamps; unknown first-public time stays unknown. AI attribution is not ground truth or a forecast feature by default.
- `docs/DESIGN_SYSTEM.md`: PORT/ADAPT. Reuse accessibility and responsive-design principles, not legacy CSS or data components.
- `docs/BEGINNER_VIEW.md`: REFERENCE ONLY. CMC data and legacy Worker endpoints are excluded from the new free architecture.
- `docs/SENTIMENT_V2_BUILD_SPEC.md` and `docs/SENTIMENT_V2_TECHNICAL_REPORT.md`: REFERENCE ONLY. They document the previous Cloudflare/D1 Sentiment V2 system, not the new Rust + Supabase platform.

Four files are PORT/ADAPT; six are REFERENCE ONLY.

## Tranche 20 — CryptoPulseV2 frontend tests

Eight frontend test files were added as V2-003 to V2-010. They contain 211 test cases. Static review only; ChatGPT did not execute these tests.

- `tests/qui17-forecast-screen.test.mjs` (9): forecast navigation, shared TimesFM/Chronos renderer, actual-at-target labels, NO SIGNAL wording and non-ranking comparisons.
- `tests/qui17-learning-p6-graph.test.mjs` (7): display-only chart, gap preservation, axes and non-performance wording.
- `tests/qui17-learning-screen.test.mjs` (9): Learning navigation, read-only view loading, scale and Wilson interval helpers. Replace legacy Worker endpoints.
- `tests/technical-view.test.mjs` (10): technical view states, stale/unavailable handling and no invented interpretation.
- `tests/beginner-view.test.mjs` (8): beginner-facing summaries and missing-model handling. CMC fixtures are paid legacy data and are excluded.
- `tests/market-pulse.test.mjs` (12): market-pulse classification and stale/missing states. Legacy 45/55 thresholds and 36h freshness rules are not approved.
- `tests/view-models.test.mjs` (142): large mixed legacy suite across V1/V2, CMC, D1, portfolio, alerts, GLM and old horizons. REFERENCE ONLY; select only individually approved behaviors.
- `tests/ops-panel.test.mjs` (14): GitHub Actions cron and workflow-usage display. REFERENCE ONLY; the new scheduler is not GitHub Actions.

Six files are PORT/ADAPT; two are REFERENCE ONLY. The repo's only directly reviewed application file remains the legacy `index.html`; these tests do not approve its Worker or D1 runtime.

## Independent integrity correction

Claude identified 14 incorrect SHA-256 values among PW-027 to PW-071. ChatGPT independently fetched the exact 14 source files at the pinned PulseWorkerV2 commit as base64, decoded the original file bytes and recomputed SHA-256. All 14 corrected values match the raw bytes, and all 14 Git blob IDs match. The CSV records the corrected hashes and byte-level method. Claude must re-review these corrections before any row is accepted.

## Tranche 16 — forecasting evaluation and outcome tests

Eight test files were added as PW-167 to PW-174. They contain 95 test cases. Static review only; ChatGPT did not execute these tests. Seven files are PORT/ADAPT candidates for past-only features, as-of joins, no-lookahead, exact outcome resolution, bounded reads, prospective checkpoints and power calculations. `test_resolution_slot_audit.py` is REFERENCE ONLY because it demonstrates a legacy 3-hour slot rule that must not become the new 15-minute resolution convention. Legacy SQLite/D1 fixtures and 1/3/6/12/24-hour horizons require adaptation.

## Tranche 17 — evidence and research governance tests

Eight test files were added as PW-175 to PW-182. They contain 333 test cases. Static review only; ChatGPT did not execute these tests. The files cover event/evidence persistence, archive idempotency, point-in-time eligibility, bounded OBSERVATION/MONITOR lifecycle, evidence quality, hypothesis gates, source analysis and source dialogue. All eight are PORT/ADAPT candidates. Keep human approval and no automatic promotion. Legacy D1/SQLite schemas, BTC/V1 thresholds and Python implementation require adaptation.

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

- SHA-256 values are recorded per row. Fourteen values in PW-036/037/038/041/050 and PW-063 to PW-071 were recomputed from base64-decoded source-file bytes at the exact commit and verified. Other hashes remain subject to independent review. Git blob IDs are recorded separately.
- Static review only. ChatGPT did not run old JavaScript or Python tests. SQL migrations were not applied or executed; workflows were not dispatched.
- Claude's earlier local test results remain agent-reported until independently reproduced.
- The accepted QUI-13 export remains a separate dependency. Current V2 CSV exports are not approved 15-minute OHLCV input and must not be used as new model training labels.
- The bundle's own prospective gate correctly reports zero eligible pairs while explicit origin timestamps are absent; no origin is inferred.
- Freeze the new 15m outcome-resolution rule before generating labels; the old 3h resolution rule can shift effective forecast horizons.
- TimesFM 2.5 and Chronos checkpoint licence/terms remain a separate gate.
- The C3 r4 redacted history scan and ChatGPT triage are recorded in `v2-history-secret-scan.md` and `v2-security-review.md`. No confirmed project credential is identified by the documented scan. Re-run the scan at the actual import commit. External CI artefacts, Actions logs, release assets, deployed secrets, PNG embedded text and MP4 content are outside the verified scope.

## Operational boundary

No source code was copied into the new project. No legacy repository, Cloudflare account, D1 database, production secret, or production service was changed or accessed. No infrastructure, deployment, migration execution, workflow dispatch, or merge is authorised by this review.
