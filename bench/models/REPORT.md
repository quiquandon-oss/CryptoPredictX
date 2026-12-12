# C2 — model runtime benchmark, phase 1 (QUI-34 WP01, plan v2.3)

## 0. Read this first

- **This is NOT a production host.** It is a cloud sandbox. A pass here does **not** prove that a sustainable €0 production host exists (G0 stays BLOCKED).
- **Synthetic data only.** Geometric random-walk price series, seeds 1000+i. No market data, no production data.
- **ARM64 is not measured.**
- **Phase 1 only:** raw model load, inference, memory, CPU and output validity. Phase 2 (Rust stub → Python sidecar over the versioned JSON contract, ensemble stub, failure tests: timeout / memory limit / invalid output / one model down → NO_PREDICTION) is **not yet done**.
- **Driver exit-status defect (found by ChatGPT, 474a3ffc):** the phase 1 driver (`drive_phase1.sh`) captured the exit status of `tail`, not of Python. The `rc` field in `results.jsonl` is therefore **not evidence** that each Python process exited 0. Supporting evidence only: each of the 15 rows holds the complete JSON object that `run_model.py` prints as its last statement, with `all_valid: true`, and `stderr.log` holds no error or traceback. Fixed in `drive.sh` r2 + `run_one.sh`, tested by `test_drive.sh`. Phase 1 raw results are kept unchanged. Phase 2 and any rerun use r3.
- **Evidence protection (ChatGPT, 396a1f48):** `drive.sh` r3 never overwrites an output file. If the file exists, it exits 2 and does not change it. A run without `BENCH_RESULTS` targets the phase 1 `results.jsonl` and therefore always stops. `test_drive.sh` now has 9 cases (7 exit-status + 2 no-overwrite). CI runs `test_drive.sh` in `validate` and ShellCheck on the three driver scripts in `shellcheck`.
- **TimesFM 3.0 weights:** "TimesFM Non-Commercial License v1.0". Benchmarking is a permitted purpose. Production use is BLOCKED (Linear QUI-34 0f249087, verified by ChatGPT 4e905ff1). TimesFM 2.5 (Apache-2.0) is measured as an evaluation candidate (Olivier, in session).

## 1. Environment

| Item | Value |
|---|---|
| CPU | Intel Xeon @ 2.30 GHz, 4 vCPU, 1 thread/core, x86_64 |
| RAM | 16,087 MiB total |
| Kernel | 6.18.44 |
| Python | 3.12.3 (uv venv) |
| torch | 2.15.0 (+cu132 wheel from PyPI; CPU execution; `torch.set_num_threads(4)`) |
| chronos-forecasting | 3.0.0 |
| timesfm | 3.0.2 |
| Full lock | `freeze.txt` (versions only; **package hashes NOT yet recorded** — open item) |

Note: the CPU-only torch index (`download.pytorch.org`) is blocked by the sandbox proxy, so the PyPI wheel with CUDA libraries was installed. It runs on CPU. A production image should use CPU-only wheels to cut disk size (not measured).

## 2. Checkpoints (pinned)

| Model | HF revision | Weight licence | model.safetensors bytes | SHA-256 |
|---|---|---|---|---|
| amazon/chronos-3 | 82143e8cca0640097599f53020829e66423e1f20 | Apache-2.0 | 946,782,092 | ff8ec0605f8fa6114fa8b9a379a016babb547c7dada91c007ac9bea7643a8ccc |
| google/timesfm-3.0-pytorch | 297aa8f81ab7e152fa70c00de64e2da596d50572 | TimesFM Non-Commercial v1.0 | 1,322,898,824 | a7592b0a8432baee54483254e5647856911ce69e09d09a9bb65904b2d98f17da |
| google/timesfm-2.5-200m-pytorch | 1d952420fba87f3c6dee4f240de0f1a0fbc790e3 | Apache-2.0 | 925,181,104 | 2f776efe6245e42b24bc4153ffdf61810140210e4bd3b01fb21f7aa779ab6ce8 |

Download: `HF_HUB_DISABLE_XET=1` (the Xet host is blocked by the sandbox proxy). Anonymous downloads hit HTTP 429. Production must load pinned local copies. Metadata: `checkpoints.json`.

## 3. Method

- `run_model.py <models> <n_assets> 5`: one fresh process per row. Context 2,048 × 15-min bars (~21.3 days). One call per asset per model with prediction length 96; the 1h / 4h / 24h horizons are steps 4 / 16 / 96 of the same output.
- Both models in a pair run sequentially in the same process on the **same input series** (shared cutoff).
- Run 0 = first inference call. Runs 1–5 = warm; median/min/max reported.
- `cold_start_s` = imports + model loads + first inference.
- Before each row, `drive.sh` runs `sync; echo 3 > /proc/sys/vm/drop_caches` (succeeded every time). The sandbox is a VM: host-level storage caching is outside our control. The very first load after download (smoke test, before this matrix) took 65.7 s for Chronos-3 and 44.3 s for TimesFM 2.5, versus 3.4–5.9 s and 1.5–1.7 s in the matrix. **Treat first-boot load as up to ~66 s.**
- Peak RSS = `ru_maxrss` of the process. CPU = process CPU time over the whole row (load + 6 cycles).
- Validity: per asset, 96 steps × 9 quantiles (0.1–0.9), all finite, no quantile crossing.
- Matrix run: 2026-12-12 20:20:54Z – 20:29:40Z UTC. Raw data: `results.jsonl`.

## 4. Results (measured)

| Models | Assets | Load s | Cold start s | Warm cycle s (median / max) | Peak RSS MB | Valid |
|---|---|---|---|---|---|---|
| chronos3 | 1 | 5.87 | 8.54 | 0.68 / 0.85 | 3,433 | yes |
| tfm25 | 1 | 1.60 | 3.92 | 0.37 / 0.42 | 2,283 | yes |
| tfm3 | 1 | 2.61 | 4.94 | 0.36 / 0.41 | 3,045 | yes |
| **chronos3 + tfm25** | **1 (W1)** | 3.54 + 1.64 | 8.34 | 1.09 / 1.15 | **4,298** | yes |
| **chronos3 + tfm3** | **1 (W1)** | 3.56 + 2.56 | 9.22 | 1.18 / 1.45 | **5,057** | yes |
| chronos3 | 5 | 3.44 | 9.01 | 3.73 / 4.21 | 3,433 | yes |
| tfm25 | 5 | 1.70 | 5.65 | 1.61 / 1.88 | 2,283 | yes |
| tfm3 | 5 | 2.37 | 5.03 | 1.06 / 1.21 | 3,045 | yes |
| **chronos3 + tfm25** | **5 (W5)** | 3.61 + 1.61 | 12.26 | 5.70 / 5.79 | **4,298** | yes |
| **chronos3 + tfm3** | **5 (W5)** | 4.26 + 3.08 | 14.25 | 5.37 / 5.92 | **5,057** | yes |
| chronos3 | 15 | 3.89 | 17.43 | 12.07 / 13.15 | 3,434 | yes |
| tfm25 | 15 | 1.74 | 9.09 | 5.10 / 5.58 | 2,284 | yes |
| tfm3 | 15 | 2.33 | 6.78 | 2.64 / 2.82 | 3,045 | yes |
| **chronos3 + tfm25** | **15 (W15)** | 3.83 + 1.48 | 22.66 | 15.39 / 17.72 | **4,298** | yes |
| **chronos3 + tfm3** | **15 (W15)** | 3.91 + 2.23 | 20.20 | 11.49 / 13.58 | **5,057** | yes |

W1, W5 and W15 are separate measurements. W5 is not evidence for W15.

## 5. What this shows, and what it does not

**Shows (this sandbox, synthetic data):**
1. Both pairs run together, all horizons, shared input, all outputs valid, at W1, W5 and W15.
2. Model compute is small against an hourly budget: W15 pair warm cycle 11.5–15.4 s, cold start 20–23 s (first boot up to ~66 s), i.e. < 1 % of a 3,600 s hour.
3. **Memory is the binding resource:** peak RSS 4.3 GB (Chronos-3 + TimesFM 2.5) or 5.1 GB (Chronos-3 + TimesFM 3.0), independent of asset count. A host needs about 6–8 GB RAM with OS and the Rust runner. **This is an estimate, not a measured minimum.** OS, Rust runner, sidecar, database client and headroom must be measured together on the candidate host (F1/phase 2).
4. **Disk:** weights 1.87 GB (pair with 2.5) or 2.27 GB (pair with 3.0), plus the Python environment.

**Does not show:**
- Any €0 host or scheduler. Arithmetic only: 400 GitLab CI min/month ÷ 720 hourly cycles = 0.56 min per cycle, before image pull, environment install and a ~1.9 GB model download. GitLab CI as the hourly scheduler is therefore NOT FEASIBLE on the measured workload (to be confirmed in F1 with job overhead).
- Supabase Edge Functions: no measurement possible here; official limits to be cited in F1. A 4–5 GB process is outside any Edge Function model (UNVERIFIED until cited).
- Phase 2 items (contract, Rust stub, ensemble stub, failure tests).
- Real-market accuracy. That is WP04/Step 3.

## 6. Files

| File | SHA-256 |
|---|---|
| run_model.py | e654fbe7e48712616c3c85bcf3ccd5581582e92e11e8b2959bfa6410dd3c3e0a |
| drive_phase1.sh (r1, produced results.jsonl; was drive.sh) | 98849e1991be64df9cc599dfd4d0268b9dc0a4d28a26c5a90fb7fc36bd72b59b |
| drive.sh (r3) | 93f8134f0772b1dc482e113ba6734eeee80ea260a8febb5e0ea41808283904ea |
| run_one.sh | 3f8d27b3055c7037fd1dcca73237730a266db5866efbbb5a58c3b93a56f45ff0 |
| test_drive.sh | 4a2b94467629076bfb16bd94beb5e9efd8f25919fb34e08d3deb4f1b37067b22 |
| results.jsonl | f52b9257d3157d62e7e38dbe0dd1c45087ede7ed4853304770e5331e9a9c49cd |
| freeze.txt | cfcc94462f1fac48754ac7e1ba5809b25c023044b3212ef374b058013ec88677 |
| env.txt | a6bbd91d9c6fa3d13a5ef6e0bff59370ff2667de15fbc050ff326e9a7f9d04c7 |

`checkpoints.json` here is the metadata without local cache paths (hash differs from the sandbox copy).

## 7. Reproduce

```
uv venv -p 3.12 .venv && . .venv/bin/activate
uv pip install chronos-forecasting==3.0.0 timesfm==3.0.2 psutil
export HF_HOME=$PWD/hf HF_HUB_DISABLE_XET=1
# download the three pinned revisions (see checkpoints.json), then:
export HF_HUB_OFFLINE=1 TFM3_PATH=$HF_HOME/hub/models--google--timesfm-3.0-pytorch/snapshots/297aa8f81ab7e152fa70c00de64e2da596d50572
./test_drive.sh   # must print passed=9 failed=0
BENCH_RESULTS=results-$(date -u +%Y%m%dT%H%M%SZ).jsonl ./drive.sh
                  # new file each run; exits 2 if the file exists,
                  # non-zero if any run has ok=false
```
