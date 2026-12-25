# WP04 — Walk-forward evaluation contract v1

Status: implementation in progress. This document freezes the evaluation rules before test scoring. It does not authorise production dispatch, ledger mutation, model promotion, merge or deployment.

## Scope and model treatment

- Slice A is BTC only. LINK, ETH, SOL and HYPE remain gated.
- Evaluate 1h, 4h and 24h horizons separately.
- Keep B0 always-neutral, B1 class-prior and B2 persistence as market-only reference baselines.
- Evaluate Chronos (C1) and TimesFM 2.5 (C2) independently.
- ETF flows are approved direct prediction inputs under the owner decision of 19 Dec 2026 at approximately 18:25 UTC. E1 is an active ETF-informed prediction model and must be included in the same WP04 evaluation. It is not context-only and does not await approval for input use.
- C3 remains experimental. Do not combine model outputs or promote a default model without a separate owner decision.
- The raw CoinGecko/FRED context-feature stream is **not available**: FRED is dropped and CoinGecko was dropped (23 December 2026). Macro and geopolitical sources remain excluded from prediction inputs pending separate approval.
- No CryptoPulse V1–V4 sentiment, GLM or SoSoValue.

## Time and fold protocol

All timestamps are UTC epoch milliseconds. The initial deterministic schedule is:

| Parameter | Value |
| --- | ---: |
| Training window | 30 days |
| Test window | 7 days |
| Fold step | 7 days |
| Embargo | 24 hours |
| Horizon bars | 1h = 4; 4h = 16; 24h = 96 closed 15m bars |
| Class order | UP, DOWN, NEUTRAL |

For each fold:

1. Set the test interval to [test_start, test_end).
2. Set the training interval to [test_start - 24h - 30d, test_start - 24h).
3. A training outcome is eligible only when its exact target has closed, `resolved_at_ms` (or legacy `resolved_at`) is at or after the target, and the outcome record `created_at_ms` (or legacy `created_at`) is no later than the training cutoff. `resolved_at_ms` is the target-close event time; `created_at_ms` is when the outcome became available. Pre-v1 ledger rows have no `created_at` field; for those rows, use `resolved_at` as the conservative recorded availability time. Parse legacy `target_utc` when `target_ms` is absent. Exclude unresolved, missing, invalid, late-created and post-cutoff observations.
4. Deduplicate outcomes by exact forecast identity. For fitting the neutral-band factor, use one market outcome per origin/horizon; prefer the B0 record when multiple model records share the same outcome.
5. Keep the 24-hour embargo between the training cutoff and test start. Never use a test outcome to fit any transform, feature scaler, neutral-band factor or model parameter in the same fold.
6. Test rows are scored only after their exact target horizon is resolved. Unresolved rows remain unresolved and are not converted to labels.

The rolling schedule may be shortened at the final data boundary. It must not be changed after inspecting test performance.

## Label and neutral-band protocol

For horizon h, with n_h closed 15-minute bars:

- r(t,h) = ln(close(t+h) / close(t)).
- sigma(t) is the sample standard deviation of the last 96 contiguous 15-minute log returns available at the forecast origin.
- Within each fold, calculate k_h from eligible resolved training observations only:

  k_h = percentile_33.3( abs(r(t,h)) / (sigma(t) * sqrt(n_h)) ).

- Freeze k_h for every validation/test label in that fold.
- Label UP when r > k_h * sigma * sqrt(n_h); DOWN when r < -k_h * sigma * sqrt(n_h); otherwise NEUTRAL.
- Freeze final k_h values before opening the untouched final holdout. Never tune k_h from validation, test or holdout outcomes.

The existing production baseline currently recalculates k at every forecast origin from a rolling history. That online behaviour is not a substitute for this fold-frozen offline evaluation contract. The evaluation harness must use its own fold-specific labels and must not rewrite historical production forecast records.

## Model inputs and ETF controls

- E1 uses the approved point-in-time ETF flow features. A private snapshot is visible only after its recorded first-seen timestamp; daily flow values are used only after T+1 publication and before the forecast origin's UTC date.
- Weekend and unpublished trailing zeros are missing, not zero flow.
- Raw ETF rows stay in the private research repository. The public ledger may contain the 3-day flow in steps of 250 million dollars, a private snapshot reference and SHA-256 only (owner decision 132, 25 Dec 2026). Rows of feature set `etf-flow-v1`, written before that, hold exact 1, 3 and 5-day sums and stay unchanged.
- E1 must be evaluated using the same fold boundaries, exact-horizon outcomes and fold-specific neutral labels as the other models. The E1 input approval is not conditional on winning this evaluation.
- Do not let missing/stale ETF input fabricate a prediction. Preserve the existing NO_PREDICTION reason.
- Keep market-only B0–B2 reference results identifiable; do not silently inject ETF features into those baselines.

## Metrics

Report per asset, horizon, model and (where the feature snapshot is accepted) regime:

- sample count and class support;
- accuracy and balanced accuracy;
- multiclass Matthews correlation coefficient (MCC);
- per-class precision and recall;
- multiclass Brier score and log loss;
- 10-bin expected calibration error (ECE);
- confusion matrix;
- 95% day-block bootstrap intervals for balanced accuracy and MCC where enough independent day blocks exist.

Do not report a metric when the denominator is undefined. Show null/NA and the reason instead of manufacturing a value. The day-block interval is a dependence-aware descriptive uncertainty estimate, not proof that days are independent.

## Implementation status

- Added standard-library fold construction, training-only k fitting, frozen test relabelling, class-prior calculation, multiclass metrics and day-block bootstrap primitives in `models/walk_forward.py`.
- Added unit coverage in `tests/test_walk_forward.py`.
- Added read-only verifier: `cargo run --locked --bin cpx-verify -- <copied-ledger-root> BTC`. It validates candle rows and sealed forecast/outcome/technical-feature record hashes, parses ETF feature JSONL and rejects raw provider fields.
- Added read-only evaluator: `python -m models.wp04_evaluate <copied-ledger-root> BTC`. The CLI runs `cpx-verify` first, joins latest forecasts to exact outcomes, and emits input-file SHA-256 values.
- The runner reconstructs B0/B1/B2 probabilities under each fold's frozen k; recalculates C1/C2 probabilities from stored quantiles; scores E1 using the approved flow tilt and point-in-time ETF feature row; and fits multinomial logistic regression with fold-local median imputation/scaling and a 200-sample minimum. `LR-logistic` is marked `offline_only: true` in every report section because it is not issued live or sealed in the ledger.
- E1 report output includes a consistency check comparing each recomputed E1 probability vector with the stored live E1 vector using the same-origin stored B1 base forecast (separate from the fold-local B1 prior used for scoring). It reports the number of comparisons and mean/maximum absolute probability-point differences; it does not alter either record.
- The report includes aggregate metrics and descriptive trend/volatility regime breakdowns. Regime outputs retain `RULE_BASED_UNCALIBRATED` status.
- Remaining WP04 work: run the evaluator against an approved copied ledger after independently verifying the exact current outcome/feature schema; reconcile any schema differences without production access; review calibration and uncertainty implementation; freeze untouched holdout protocol; complete independent review.
- No production ledger was read or modified by this implementation. No production dispatch, model promotion, merge or deployment was performed.
