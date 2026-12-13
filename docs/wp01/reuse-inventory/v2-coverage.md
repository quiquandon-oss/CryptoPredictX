# C3 — V2 reuse inventory coverage (ChatGPT ownership, tranche 17)

| Item | Value |
|---|---|
| Inventory owner | ChatGPT |
| Source repositories | `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c`; `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` |
| Exact source tree | 828 tracked files: PulseWorkerV2 533; CryptoPulseV2 295 |
| Curated reuse candidate rows | 268: 198 PulseWorkerV2; 70 CryptoPulseV2 |
| Independent review status | 0 ACCEPTED; 268 PENDING (reviewer: Claude) |
| Classification | PORT/ADAPT 122 · REFERENCE ONLY 143 · REJECT 3 · REUSE AS-IS 0 |
| Full file manifest | `v2-tree-manifest.csv` (828 file paths, exact commit, Git blob SHA, size) |
| Manifest coverage | PulseWorkerV2: 198 candidate rows present; 335 files not individually reviewed. CryptoPulseV2: 70 candidate rows present; 225 files not individually reviewed. |
| Inventory ownership record | QUI-34 comment `2d2adf2d-3447-4f62-81f4-a76cc557a766` |

## Inventory status

The tree manifest records every file at both immutable source commits. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is a provenance/coverage record only. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

The 268 rows in `v2.csv` are the curated candidate set with ChatGPT-authored static dispositions. All rows remain PENDING for independent review by Claude; ChatGPT does not review its own rows.

## Tranche 26 — CryptoPulseV2 legacy browser E2E tests

Added V2-061 to V2-070. All ten are REFERENCE ONLY. They test legacy Sentiment V2, old navigation, Portfolio, Comparison, CMC, Sentiment V3 and Gemini flows. Some expose live/record modes or production-derived fixtures. Do not run these tests or import their route contracts into the new application.

## Tranche 25 — CryptoPulseV2 workflows and smoke-test controls

Added V2-051 to V2-060. The smoke gate's fail-closed acceptance logic is PORT/ADAPT; eight legacy configuration, workflow, API fixture and test fixture files are REFERENCE ONLY. In particular, do not use the legacy fixture harness live/record modes against old production endpoints.

## Tranche 24 — CryptoPulseV2 legacy audit and staging documentation

Added V2-041 to V2-050. All ten are REFERENCE ONLY. They document former D1/Worker routes, source collection, TimesFM/Chronos research, frontend audits, CMC staging/release, and old UI/GLM evidence. Historical credentials, production and performance statements are not current evidence.

## Tranche 23 — CryptoPulseV2 audit and hackathon documentation

Added V2-031 to V2-040. The daily audit concepts are PORT/ADAPT; nine Gemini/portfolio/CMC/hackathon documents are REFERENCE ONLY. CMC licensing, cost and production evidence is historical and does not apply to the new architecture.

## Tranche 22 — CryptoPulseV2 historical governance and implementation documents

Added V2-021 to V2-030: ten historical architecture, owner decision, roadmap, security, handoff and audit documents. All ten are REFERENCE ONLY. They describe the previous Cloudflare/D1/Worker platform and superseded product contracts. They do not establish current CryptoPredict X requirements or production readiness.

## Tranche 21 — CryptoPulseV2 documentation

Added V2-011 to V2-020: ten architecture, data contract, experiment protocol, catalyst, design system and historical product documentation files. Four are PORT/ADAPT; six are REFERENCE ONLY. Static review only; no runtime behavior or tests verified. Old D1/Worker architecture and CMC dependencies do not transfer to the new platform.

## Tranche 20 — CryptoPulseV2 frontend tests

Added V2-003 to V2-010: 211 test cases for forecast, learning, technical, beginner, market-pulse and operations views. Six files are PORT/ADAPT; the mixed view-model suite and GitHub Actions operations panel are REFERENCE ONLY. Static review only; ChatGPT did not execute these tests. CMC fixtures and legacy Worker/D1 endpoints are not approved for the new free architecture.

## Tranche 19 — Stage 7 and statistical diagnostics tests

Added PW-191 to PW-198: 210 test cases for evidence sufficiency, error classification and overlap, movement distributions, statistical primitives and FNG walk-forward robustness. Six files are PORT/ADAPT; legacy Stage 7 sentiment recalculation and EXP-009/010 structural checks are REFERENCE ONLY. Static review only; ChatGPT did not execute these tests.

## Tranche 18 — candle, PEV and event-source tests

Added PW-183 to PW-190: 159 test cases for append-only candle archiving, prospective-window guardrails, evidence collection, event/source interpretation and source-family discrimination. Seven files are PORT/ADAPT; the fixed PEV-1 input manifest test is REFERENCE ONLY. Static review only; ChatGPT did not execute these tests.

## Tranche 17 — evidence and research governance tests

Added PW-175 to PW-182: 333 test cases for event/evidence persistence, archive idempotency, point-in-time eligibility, bounded OBSERVATION/MONITOR lifecycle, evidence quality, hypothesis gates, source analysis and source dialogue. All are PORT/ADAPT candidates. Static review only; ChatGPT did not execute these tests.

## Tranche 16 — forecasting evaluation and outcome tests

Added PW-167 to PW-174: 95 test cases. Seven are PORT/ADAPT candidates. The 3-hour resolution-slot audit is REFERENCE ONLY because it demonstrates a legacy rule that must not become the new 15-minute resolution convention.

## Tranche 15 — CMC and dispatcher boundaries

- CMC API, client, normalization, intelligence and storage reviewed as paid-provider legacy integration. Do not use CMC in the free new architecture.
- Dispatcher isolation, fixed allowlist, owner authentication, duplicate prevention, rate limits and append-only audit retained as reference patterns only.
- Legacy event detection schedule retained as fallback scheduling reference; do not deploy it.
- Chronos package lock `chronos-forecasting==2.3.2` recorded as provenance for the legacy Chronos-2 experiment; compatibility and licence review remain open.

## Open review and migration gates

1. **PW-026:** rerun the Stage 7 test from repository root with a correct import path. The current collection error is not an implementation test result.
2. **Tests:** ChatGPT has not executed old JavaScript or Python tests. All added source, test, migration, workflow and design-document rows are static reviews.
3. **Data:** the QUI-13 evidence bundle is designed to work offline. Its schema and validation logic are inventoried, but the actual accepted export is still outstanding. The optional D1 path consumes already-exported JSON files; it does not connect to D1. No source is accepted as 15-minute OHLCV input until the owner-approved export is received and validated.
4. **Prospective evaluation:** the current Chronos and TimesFM sources do not carry explicit `origin_ts_utc`. The bundle correctly blocks prospective scoring and keeps descriptive results separate. Do not infer the origin from issuance or input timestamps.
5. **Outcome resolution:** freeze the new 15m target-price resolution convention before computing training labels. Do not inherit the legacy 3h slot behavior.
6. **Model terms:** TimesFM 2.5 and Chronos checkpoint licences and terms are not verified.
7. **Unreviewed files:** the manifest lists all remaining files, but no file marked `NOT_INDIVIDUALLY_REVIEWED` is approved for direct reuse. Full source-by-source technical review remains open.
8. **Security:** see `v2-security-review.md` and `v2-history-secret-scan.md`. The redacted r4 triage found no confirmed project credential under the documented scan scope; this is not a clean bill of health. Keep `research/archive/` excluded and re-run the scan at the actual import commit.
9. **Independent review:** all 268 rows remain PENDING for Claude review. This includes the 14 corrected hashes, the 28 corrected C3 security notes and tranches 16–17.

## Status

The source-tree listing is complete for the two exact commits. The curated reuse review is not complete for all 828 files. No old test suite was executed, no migration was applied, no workflow was dispatched, no source code was copied, and no deployment occurred.
