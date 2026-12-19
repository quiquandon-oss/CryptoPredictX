# Chronos + TimesFM 2.5 model worker (QUI-38)

## Purpose

This is a persistent local JSON-lines sidecar for model inference. Rust remains the scheduler, data-access and ledger owner. The worker loads both required models once, receives only closed candle series, and returns component quantiles. It does not write to PostgreSQL and does not call ChatGPT, Claude, Gemini, Bedrock or another hosted AI API.

## Initial model candidates

| Component | Checkpoint | Package | Weight licence | Publicly stated size |
|---|---|---|---|---|
| Chronos | `amazon/chronos-3-tiny` | `chronos-forecasting==3.0.0` | Apache-2.0 | 25M parameters; 49.5 MB |
| TimesFM | `google/timesfm-2.5-200m-pytorch` | `timesfm[torch]==2.0.2` | Apache-2.0 | 200M parameters |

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

The worker returns component quantiles at 0.1, 0.5 and 0.9 for each asset/horizon. It does **not** create UP/DOWN/NEUTRAL probabilities. Those require leakage-safe calibration and the governed neutral-band labels in QUI-37. The unified Rust ensemble must retain both component outputs, add approved features/regime context, and produce one calibrated forecast.

If either model fails to load or infer, the worker returns NOT_READY or NO_PREDICTION. It never silently substitutes one model for the other.

## CPU smoke validation

`requirements.in` pins direct dependencies. The resolved Linux/amd64 CPU environment is recorded in `requirements.lock.linux-amd64`, including PyTorch 2.7.1+cpu from the official CPU wheel index; do not install CUDA wheels for this CPU runtime. This lock is not ARM64 evidence; resolve a separate ARM64 lock after target-platform testing. The MR exposes an opt-in manual GitLab CI job, `model_inference_smoke`, which downloads both real checkpoints, runs five synthetic 15-minute series through all three horizons, and records load time, inference time, package versions and peak RSS. It runs only when manually started from the MR pipeline. This is amd64 CPU validation, not an ARM64 or production capacity test.

## Dependency and deployment gates

- `requirements.in` pins the model package versions. A platform-specific, fully resolved lock file is still required before deployment.
- The worker has not been run with downloaded model weights in this CI environment.
- PyTorch/Torch CPU availability and model inference on Linux ARM64 are **UNVERIFIED**.
- Combined resident memory, cold/warm latency, throughput for five assets x three horizons, and the 15-minute/hourly workload are **UNMEASURED**.
- No runtime host or €0 production capacity is selected.
- No production service, cloud resource, model fine-tune or external API is authorised by this change.

Contract tests use only the Python standard library and run in the existing validation job.