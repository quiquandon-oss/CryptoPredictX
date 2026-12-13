# C3 — V2 reuse inventory coverage (ChatGPT ownership, tranche 7)

| Item | Value |
|---|---|
| Inventory owner | ChatGPT |
| Source repositories | `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c`; `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` |
| Exact source tree | 828 tracked files: PulseWorkerV2 533; CryptoPulseV2 295 |
| Curated reuse candidate rows | 88: 86 PulseWorkerV2; 2 CryptoPulseV2 |
| Candidate review status | 87 ACCEPTED; PW-026 CHANGES-REQUESTED |
| Classification | PORT/ADAPT 38 · REFERENCE ONLY 49 · REJECT 1 · REUSE AS-IS 0 |
| Full file manifest | `v2-tree-manifest.csv` (828 file paths, exact commit, Git blob SHA, size) |
| Manifest coverage | PulseWorkerV2: 86 candidate rows present; 447 files not individually reviewed. CryptoPulseV2: 2 candidate rows present; 293 files not individually reviewed. |
| Review reference | QUI-34 comment `2d2adf2d-3447-4f62-81f4-a76cc557a766` |

## Inventory status

The tree manifest records every file at both immutable source commits. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is a provenance/coverage record only. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

The 88 rows in `v2.csv` are the curated, individually reviewed candidate set. This distinction prevents a complete file listing from being presented as a complete technical review.

## Tranche 7 — database and persistence review

- Research event and observation schema, deterministic event identity, and one-to-many evidence linkage.
- Stage 7 immutable request/response lifecycle and evidence snapshot.
- Human-reviewed learning and methodology versioning (V1-specific; reference only).
- Prediction response cache (serving-only; reference only).
- Model-selection provenance and distinction between cycle values and latest resolved values.
- Sentiment V2 result separation, idempotency, evidence freshness and budget reservation.
- GLM run, signal, adjustment and per-lane audit records.
- k-NN shadow comparison, GLM outcome linking and regime-learning schemas (legacy-specific; reference only).
- CMC credit and Sentiment V3 persistence (paid provider; reference only).

## Open review and migration gates

1. **PW-026:** rerun the Stage 7 test from repository root with a correct import path. The current collection error is not an implementation test result.
2. **Tests:** ChatGPT has not executed old JavaScript or Python tests. All added SQL rows are static reviews; no legacy migration was applied or executed.
3. **Data:** the accepted QUI-13 export remains outstanding. The schema is inventoried, but the actual accepted export and source evidence still require verification. Existing V2 CSV exports are not approved 15-minute OHLCV input.
4. **Model terms:** TimesFM 2.5 and Chronos checkpoint licences and terms are not verified.
5. **Unreviewed files:** the manifest lists all remaining files, but no file marked `NOT_INDIVIDUALLY_REVIEWED` is approved for direct reuse. Full source-by-source technical review remains open.
6. **External artefacts:** CI artefacts, release assets and external evidence stores remain outside this repository inventory.
7. **Security:** see `v2-security-review.md` and `v2-history-secret-scan.md`. The r4 triage found no confirmed project credential; re-run the scan at the actual import commit.

## Status

The source-tree listing is complete for the two exact commits. The curated reuse review is not complete for all 828 files. No migration was executed, no source code was copied, and no deployment occurred.
