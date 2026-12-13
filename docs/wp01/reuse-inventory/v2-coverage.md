# C3 — V2 reuse inventory coverage (ChatGPT ownership, tranche 6)

| Item | Value |
|---|---|
| Inventory owner | ChatGPT |
| Source repositories | `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c`; `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` |
| Exact source tree | 828 tracked files: PulseWorkerV2 533; CryptoPulseV2 295 |
| Curated reuse candidate rows | 73: 71 PulseWorkerV2; 2 CryptoPulseV2 |
| Candidate review status | 72 ACCEPTED; PW-026 CHANGES-REQUESTED |
| Classification | PORT/ADAPT 31 · REFERENCE ONLY 41 · REJECT 1 · REUSE AS-IS 0 |
| Full file manifest | `v2-tree-manifest.csv` (828 file paths, exact commit, Git blob SHA, size) |
| Manifest coverage | PulseWorkerV2: 71 candidate rows present; 462 files not individually reviewed. CryptoPulseV2: 2 candidate rows present; 293 files not individually reviewed. |
| Review reference | QUI-34 comment `2d2adf2d-3447-4f62-81f4-a76cc557a766` |

## Inventory status

The tree manifest records every tracked file at both immutable source commits. A manifest entry marked `NOT_INDIVIDUALLY_REVIEWED` is a provenance/coverage record only. It is not a reuse decision, licence clearance, security approval, or permission to copy code.

The 73 rows in `v2.csv` are the curated, individually reviewed candidate set. This distinction prevents a complete file listing from being presented as a complete technical review.

## Tranche 1 carried forward

- V2 price and prediction exports; legacy model selection and outcome records.
- TimesFM 2.5 and Chronos-2 experiment code and evaluation.
- Technical indicators and tests.
- Leakage audit.
- Worker runtime and Cloudflare configuration.
- Monitoring and scheduler health.
- Stage 7 research pipeline.
- CryptoPulseV2 dashboard and README.

## Tranche 2 carried forward

- Technical candle acquisition, snapshot interpretation and API contract.
- GLM contract, output validation, bounded learning, orchestration, package assembly, lanes, regime and read adapters.
- Event core, event evaluation, event orchestration and Deribit, OKX/Binance, FRED and SEC adapters.
- Sentiment V2 evidence scoring and research-only forecast-family logic.
- Prediction-time evidence eligibility, categorical evidence-quality controls and deterministic event detection.

## Tranche 3 added by ChatGPT

- Append-only candle archive and retrieval-revision provenance.
- Chronological evaluation, point-in-time outcome resolution, prospective statistical checkpoints and pre-declared feature diagnostics.
- PEV-1P no-peeking provenance guard.
- QUI-13 evidence schemas and reject-preserving validation.
- Sentiment V2 free-source collector controls.
- Event API/storage, event/source evidence research and read-only learning governance.

## Open review and migration gates

1. **PW-026:** rerun the Stage 7 test from repository root with a correct import path. The current collection error is not an implementation test result.
2. **Tests:** ChatGPT has not executed old repository suites. All new rows are static reviews; test paths exist but were not run.
3. **Data:** the accepted QUI-13 export is still outstanding. Its canonical schema is now inventoried, but the actual accepted export and all source evidence still require verification. Existing V2 CSV exports are not approved 15-minute OHLCV input.
4. **Model terms:** TimesFM 2.5 and Chronos checkpoint licences and terms are not verified.
5. **Unreviewed files:** the manifest lists all remaining files, but no file marked `NOT_INDIVIDUALLY_REVIEWED` is approved for direct reuse. Full source-by-source technical review remains open.
6. **External artefacts:** CI artefacts, release assets and external evidence stores remain outside this repository inventory.
7. **Security:** see `v2-security-review.md` and `v2-history-secret-scan.md`. The r4 triage found no confirmed project credential; re-run at the actual import commit.

## Status

The source-tree listing is complete for the two exact commits. The curated reuse review is not complete for all 828 files. No source code was copied or deployed.
