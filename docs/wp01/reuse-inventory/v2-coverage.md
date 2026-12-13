# C3 — V2 reuse inventory coverage (ChatGPT ownership, tranche 10)

| Item | Value |
|---|---|
| Inventory owner | ChatGPT |
| Source repositories | `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c`; `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` |
| Exact source tree | 828 tracked files: PulseWorkerV2 533; CryptoPulseV2 295 |
| Curated reuse candidate rows | 123: 121 PulseWorkerV2; 2 CryptoPulseV2 |
| Candidate review status | 122 ACCEPTED; PW-026 CHANGES-REQUESTED |
| Classification | PORT/ADAPT 60 · REFERENCE ONLY 60 · REJECT 3 · REUSE AS-IS 0 |
| Full file manifest | `v2-tree-manifest.csv` (828 file paths, exact commit, Git blob SHA, size) |
| Manifest coverage | PulseWorkerV2: 121 candidate rows present; 412 files not individually reviewed. CryptoPulseV2: 2 candidate rows present; 293 files not individually reviewed. |
| Review reference | QUI-34 comment `2d2adf2d-3447-4f62-81f4-a76cc557a766` |

## Inventory status

The tree manifest records every file at both immutable source commits. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is a provenance/coverage record only. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

The 123 rows in `v2.csv` are the curated, individually reviewed candidate set. This distinction prevents a complete file listing from being presented as a complete technical review.

## Tranche 10 — GLM and Sentiment design contracts

- GLM evidence provenance, source independence, strict citation and structured-output rules.
- Deterministic technical indicators, closed-candle snapshots, quality metadata and bounded decision memory.
- Legacy regime-lane learning, abstention and baseline-vs-adjusted evaluation (reference only; not validated).
- Zero-additional-spend sentiment design, information families, event intelligence, point-in-time context and AI uncertainty.
- Legacy architecture, implementation and operations documentation retained as historical references only.

## Open review and migration gates

1. **PW-026:** rerun the Stage 7 test from repository root with a correct import path. The current collection error is not an implementation test result.
2. **Tests:** ChatGPT has not executed old JavaScript or Python tests. All added source, test, migration, workflow and design-document rows are static reviews.
3. **Data:** the QUI-13 evidence bundle is designed to work offline. Its schema and validation logic are inventoried, but the actual accepted export is still outstanding. The optional D1 path consumes already-exported JSON files; it does not connect to D1. No source is accepted as 15-minute OHLCV input until the owner-approved export is received and validated.
4. **Prospective evaluation:** the current Chronos and TimesFM sources do not carry explicit `origin_ts_utc`. The bundle correctly blocks prospective scoring and keeps descriptive results separate. Do not infer the origin from issuance or input timestamps.
5. **Model terms:** TimesFM 2.5 and Chronos checkpoint licences and terms are not verified.
6. **Unreviewed files:** the manifest lists all remaining files, but no file marked `NOT_INDIVIDUALLY_REVIEWED` is approved for direct reuse. Full source-by-source technical review remains open.
7. **Security:** see `v2-security-review.md` and `v2-history-secret-scan.md`. The r4 triage found no confirmed project credential; re-run the scan at the actual import commit.

## Status

The source-tree listing is complete for the two exact commits. The curated reuse review is not complete for all 828 files. No old test suite was executed, no migration was applied, no source code was copied, and no deployment occurred.
