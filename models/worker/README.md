# Chronos + TimesFM 2.5 model worker (QUI-38)

## Purpose

Python model worker for the Slice B challengers. It is called once per hourly origin by `models/challengers.py` inside the `collect` GitHub Actions job (it can also run as a JSON-lines sidecar via `python -m models.worker.worker`). It receives only closed candle series ending at the information cutoff and returns per-component decile forecasts of the log return. It does not write to any database and does not call any hosted AI API.

## Initial model candidates

| Component | Checkpoint | Pinned HF revision | Package | Weight licence | Size |
|---|---|---|---|---|---|
| Chronos (C1) | `amazon/chronos-3-tiny` | `54f1ce6f9b179e4d276c025ba91ccb17c93df235` | `chronos-forecasting==3.0.0` | Apache-2.0 | 25M parameters; 49.5 MB |
| TimesFM (C2) | `google/timesfm-2.5-200m-pytorch` | `1d952420fba87f3c6dee4f240de0f1a0fbc790e3` | `timesfm[torch]==2.0.2` | Apache-2.0 | 200M parameters |

Revisions are passed to `from_pretrained(revision=...)` and recorded in every forecast's `model_versions`. Changing a revision is a model change and needs its own PR.

Chronos-3 Tiny is the first Chronos candidate because its publisher describes it as the fastest CPU option and an edge-device model. It is a provisional resource candidate, not a final production pin until target-architecture measurements pass. TimesFM 2.5 remains mandatory; TimesFM 3.0 weights are excluded by the owner decision and their separate non-commercial/non-production licence.

Official model references:
- https://huggingface.co/amazon/chronos-3-tiny
- https://huggingface.co/google/timesfm-2.5-200m-pytorch
- https://github.com/amazon-science/chronos-forecasting
- https://github.com/google-research/timesfm

## Input contract

- `schema_version` is 1.
- `forecast_origin_ms` and `information_cutoff_ms` must match.
- The worker requires all three horizons: 1h, 4h and 24h.
- Each supplied asset must be one of BTC, LINK, ETH, SOL or HYPE.
- Each series must contain at least 256 contiguous, fully closed 15-minute candles.
- The final candle close time must equal the information cutoff. Future, duplicate, missing or out-of-order bars are rejected.
- The worker uses up to 1,024 latest log-close observations per asset.

Both components forecast 96 future 15-minute log-close steps. The worker reads steps 4, 16 and 96 for the three product horizons and converts model quantiles to log returns relative to the last observed log close.

## Output and governance

For each asset and horizon the worker returns `chronos_log_return_quantiles` and `timesfm_log_return_quantiles` at the nine deciles 0.1 … 0.9 (relative to the last observed log close). `models/challengers.py` turns each into UP / DOWN / NEUTRAL probabilities with the same training-only neutral band as the baselines B0–B2 (protocol `c4-slice-a-1`) and writes:

- **C1** `C1-chronos3-tiny` — Chronos alone;
- **C2** `C2-timesfm2.5` — TimesFM alone;
- **C3** `C3-chronos+timesfm-equal` — **experimental** equal-weight average of C1 and C2, written only when both succeeded and flagged `"experimental": true`.

C1 and C2 are evaluated independently against B0–B2 on resolved outcomes. No model, C3 included, is promoted, selected or shown as a default forecast without independent evaluation and an explicit owner decision.

**Failure isolation.** Each component is loaded and run independently. If one fails (load or inference), the worker returns status `PARTIAL` with `component_errors` naming it; the other component's forecast is still written, and a `no_prediction` event is logged for the failed component and for C3. One model never replaces the other. If both fail, status is `NO_PREDICTION` and nothing is written.

## CPU smoke validation

`requirements.in` pins direct dependencies; `requirements.lock.linux-amd64` is the resolved Linux/amd64 CPU environment (PyTorch 2.7.1+cpu from the official CPU index). The real-checkpoint smoke test (`python -m models.worker.smoke_test`: five synthetic series, three horizons, nine deciles, pinned revisions) runs as the manual `model-smoke` job of the `ci` workflow (Actions → ci → Run workflow).

Measured on GitHub's ubuntu-latest amd64 runner (19 Dec 2026, live BTC, 1,024 bars): both models load in about 11 s; inference about 0.4–0.6 s per hourly origin.

## Open gates

- Lock file has no `--hash` pins yet.
- ARM64 and memory/throughput for five assets are unmeasured.
- No production host, model promotion or external API is authorised by this worker.
