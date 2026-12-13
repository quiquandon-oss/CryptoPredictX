# ChatGPT review — V2 reuse inventory

Date: 2026-12-13  
Owner: ChatGPT  
Source commits:
- `quiquandon-oss/PulseWorkerV2@77fc1b5fed9dccf1aedb540f8dc02793e433033c`
- `quiquandon-oss/CryptoPulseV2@71e47d5ad93b1e6e8656674c12c1290a1691e78c`

## Result

The inventory now contains **52 item-level rows**: 50 PulseWorkerV2 rows and 2 CryptoPulseV2 rows. It includes the original 28 tranche-1 rows and 24 additional source rows for technical features, GLM, event evidence, sentiment research and evidence-quality controls.

- 51 rows are ACCEPTED as inventory decisions.
- PW-026 is CHANGES-REQUESTED because its test invocation failed during collection. The import path must be corrected and the test rerun from the repository root.
- All existing and new rows retain their explicit classifications and migration decisions.
- No row is marked REUSE AS-IS. The new architecture is Rust + Supabase, not Cloudflare/D1.

## Key reuse decisions

### PORT/ADAPT
- Technical candle retrieval and deterministic snapshot structure. Add 15-minute input and recalibrate provisional thresholds.
- GLM output validation, versioned contracts, bounded learning, evidence-package construction, lanes and regime logic. Replace Cloudflare Workers AI and D1 dependencies.
- Event identity, robust baselines and deterministic event-quality logic. Keep event detection separate from prediction.
- Prediction-time evidence eligibility and categorical evidence-quality checks. Port the cutoff rules to Rust.

### REFERENCE ONLY
- Cloudflare/D1 GLM runner and data adapters.
- Event evaluation and adapters whose coverage is venue-limited or whose provider inputs are unavailable.
- V1 sentiment lexicon and research-only forecast-family score.
- Historical event detector. Its frozen BTC thresholds and event-detection metrics are not a validated five-asset forecast model.
- Legacy V2 prediction data and selection logs.

### REJECT
- Cloudflare-only `wrangler.toml` as a new runtime configuration.

## Evidence and limits

- All new source hashes are SHA-256 over UTF-8 file content retrieved at the exact recorded commit. Git blob IDs are recorded separately.
- Static review only. ChatGPT did not run the old JavaScript or Python tests.
- Claude's earlier local test results remain agent-reported. The inventory records test paths and known results; it does not claim independent reproduction.
- The accepted QUI-13 export remains a separate dependency. The current CSV exports are not approved 15-minute OHLCV input and must not be used as new model training labels.
- TimesFM 2.5 and Chronos checkpoint licence/terms remain a separate gate.
- The full source trees contain 533 PulseWorkerV2 files and 295 CryptoPulseV2 files. This is a curated reuse-candidate inventory, not a line-by-line inventory of every tracked file. The full source snapshots remain separate archive/import items; unreviewed files are not approved for direct reuse.

## Operational boundary

No source code was copied into the new project. No legacy repository, Cloudflare account, D1 database, production secret, or production service was changed or accessed. No infrastructure, deployment, or merge is authorised by this review.
