# C3 — V2 reuse inventory coverage (ChatGPT takeover, tranche 2)

| Item | Value |
|---|---|
| Inventory owner | ChatGPT |
| Source repositories | `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c`; `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` |
| Source tree size | PulseWorkerV2: 533 files; CryptoPulseV2: 295 files |
| Rows in `v2.csv` | 52 FILE rows: PW-001…PW-050 and V2-001…V2-002 |
| Row status | 51 ACCEPTED; PW-026 CHANGES-REQUESTED |
| Classification | PORT/ADAPT 21 · REFERENCE ONLY 30 · REJECT 1 · REUSE AS-IS 0 |
| Review reference | QUI-34 comment `QUI-34 comment 2d2adf2d-3447-4f62-81f4-a76cc557a766` |

## Tranche 1 carried forward

- V2 price and prediction exports; legacy model selection and outcome records.
- TimesFM 2.5 and Chronos-2 experiment code and evaluation.
- Technical indicators and tests.
- Leakage audit.
- Worker runtime and Cloudflare configuration.
- Monitoring and scheduler health.
- Stage 7 research pipeline.
- CryptoPulseV2 dashboard and README.

## Tranche 2 added by ChatGPT

- Technical candle acquisition, snapshot interpretation and API contract.
- GLM contract, output validation, bounded learning, orchestration, package assembly, lanes, regime and read adapters.
- Event core, event evaluation, event orchestration and Deribit, OKX/Binance, FRED and SEC adapters.
- Sentiment V2 evidence scoring and research-only forecast-family logic.
- Prediction-time evidence eligibility, categorical evidence-quality controls and deterministic event detection.

## Open items

1. **PW-026:** rerun the Stage 7 test from repository root with a correct import path. The current collection error is not an implementation test result.
2. **Tests:** ChatGPT has not executed old repository suites. Claude's test results remain agent-reported until reproduced.
3. **Data:** the QUI-13 accepted export is still not in the reviewed tranche. Existing V2 CSV exports are not approved 15-minute OHLCV input.
4. **Model terms:** TimesFM 2.5 and Chronos checkpoint licences and terms are not verified.
5. **Full source-tree inventory:** 483 PulseWorkerV2 files and 293 CryptoPulseV2 files are not individually listed in this curated reuse-candidate inventory. The source snapshots remain separate archive/import items. Unreviewed files are not approved for direct code reuse.
6. **External artefacts:** CI artefacts, release assets and external evidence stores remain outside this repository inventory.

## Status

This is a completed review of the curated reuse candidates recorded in `v2.csv`, not a claim that every file in both source repositories has been individually reviewed. The remaining items above stay open. No source code was copied or deployed.
