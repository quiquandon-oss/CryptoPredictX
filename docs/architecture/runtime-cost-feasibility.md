# CryptoPredict X — €0 runtime and recovery feasibility (13 Dec 2026)

## Decision

**Production €0 gate: BLOCKED.** The current evidence does not establish an always-on, zero-recurring-cost host capable of running both mandatory foundation models, the Rust scheduler and the backup workflow. Do not provision or deploy on the basis of this report.

## Runtime candidates

| Candidate | Free-tier evidence | Assessment |
|---|---|---|
| Supabase Free database | 500 MB database, shared CPU with 500 MB RAM; Free projects pause after 1 week of inactivity | Suitable as a small data/ledger store subject to measured growth; not a model host |
| Supabase Edge Functions Free | 256 MB memory, 2 seconds CPU per worker, 150 seconds wall-clock duration | **Rejected for model inference**. A real-checkpoint CPU smoke measured 2.23 GB peak RSS for the combined Chronos + TimesFM worker, almost nine times the 256 MB limit, before adding the scheduler, database or API. The 2-second CPU budget is also incompatible with the measured 2.69-second five-asset inference batch. |
| GitLab.com Free shared runners | CI validation runs on ephemeral shared amd64 runners | Suitable for tests/builds, not an always-on hourly production scheduler or persistent model service |
| GitLab Generic Package Registry | Generic package upload limit is 5 GB per file; package registry storage is outside the 10 GiB Git repository/LFS quota | Candidate for encrypted off-provider backup. The public docs do not establish an unlimited free package-storage allowance or retention guarantee. Account usage and retention must be checked before approval. |
| Linux ARM64 host | PyTorch has Linux CPU install guidance, but the generic installation documentation does not prove that the selected Chronos + TimesFM dependency set installs and runs on the target ARM64 distribution | **Unverified** until an actual ARM64 package install, model load, inference and resource test is completed |
| User-owned desktop | Can host the persistent Rust scheduler and Python model worker locally | Possible zero-cloud-bill candidate, but hardware purchase, electricity, internet, local uptime, backup and remote access remain real costs/constraints. Not selected or authorised as production host. |

## Model footprint and execution

- Chronos-3 Tiny: 25M parameters and 49.5 MB checkpoint; publisher identifies it as the fastest CPU option and an edge-device candidate.
- TimesFM 2.5: 200M parameters. At FP32, parameter storage alone is approximately 800 MB (200 million × 4 bytes); even FP16 is approximately 400 MB. This is a lower-bound calculation, not a measured resident-memory result.
- The integrated worker loads both components. The 1h/4h/24h outputs are extracted from a 96-step 15-minute forecast, so the two models can batch eligible assets. This reduces redundant calls but does not remove model memory requirements.
- **Real-checkpoint amd64 CPU smoke passed** in manual GitLab job 18927240745 (pipeline 3192585541): both checkpoints loaded in 13.70 seconds; 512 context bars for each of BTC/LINK/ETH/SOL/HYPE; 15 outputs (five assets × three horizons); inference took 2.69 seconds; peak process RSS was 2,227.42 MB. The run used Python 3.12, PyTorch 2.7.1+cpu, Chronos 3.0.0 and TimesFM 2.0.2. Input candles were synthetic and the test was one batch.
- This is a useful amd64 CPU baseline, not a sustained benchmark. CPU saturation, multiple concurrent workers, real market-data replay, scheduler/database/backup concurrency and ARM64 runtime remain unverified. No ARM64 runtime evidence exists.
- The model worker now loads and invokes both real checkpoints, but it still returns component quantiles only. It is not the calibrated UP/DOWN/NEUTRAL production forecasting model; calibration, baseline comparison, ensemble policy and point-in-time evaluation remain QUI-37/QUI-38 work.

## Supabase Free suitability

Supabase Free is a possible database/API layer only, subject to database size and egress measurements. It is not a valid place to run Chronos + TimesFM. Supabase Free does not include automatic backups; the project must maintain its own encrypted backup and recovery process.

Supabase Free's 500 MB database limit is also a capacity constraint. Candle retention, observation payloads, revisions, forecast ledger and indexes need a measured storage-growth budget before the project can be called production-ready.

## Backup destination

The revised backup script now produces a manifest and `pg_dump` archive from the same exported PostgreSQL snapshot. The local CI round-trip test commits a row after snapshot export and proves that both the dump and manifest exclude it while the live source contains it.

GitLab Generic Package Registry is a reasonable independent-provider candidate for encrypted archives. GitLab docs confirm a 5 GB per-file limit for Generic packages and that package registry storage is not included in the 10 GiB Git repository/LFS quota. They do **not** prove a free unlimited package-storage allowance or guaranteed long-term retention. The account's actual package usage and quota must be checked. The age private key must remain offline with a second owner-controlled recovery copy. No package upload or production backup has been performed.

## Go / no-go

1. Supabase Free DB: **candidate**, pending measured storage/egress and no-pause operating assumptions.
2. Supabase Edge Functions for model inference: **NO-GO** on published memory/CPU limits.
3. GitLab shared CI runners as production scheduler: **NO-GO**; ephemeral validation environment only.
4. ARM64 model host: **BLOCKED** pending real package/runtime tests.
5. Independent backup to GitLab Package Registry: **candidate, not approved** until account quota, retention, access control and restore are verified.
6. End-to-end €0 production runtime: **BLOCKED**; no always-on host has been selected and proven.

## Required evidence to close the gate

- A target host and operating system selected without a paid recurring service.
- Both exact pinned models load together on the selected production architecture (amd64 CPU smoke is now proven; ARM64 remains open).
- Five-asset inference completes for 1h/4h/24h within the 15-minute/hourly schedule under sustained load; one synthetic amd64 batch is now measured at 2.69 seconds inference and 2.23 GB peak RSS.
- Rust scheduler, ingestion, model worker, database and backup run concurrently without resource starvation.
- Supabase storage/egress and GitLab package usage stay within documented free allowances.
- Encrypted backup uploaded to a separate provider and restored into a separate empty environment using the offline recovery key.
- No billing change, overage, paid add-on, trial or hidden compute cost.

## Official references

- Supabase Free pricing and database limits: https://supabase.com/pricing
- Supabase Edge Function runtime limits: https://supabase.com/docs/guides/functions/limits
- Chronos-3 model sizes and CPU guidance: https://github.com/amazon-science/chronos-forecasting
- TimesFM 2.5 model and package: https://github.com/google-research/timesfm
- GitLab storage and package limits: https://docs.gitlab.com/user/gitlab_com/
- GitLab package registry: https://docs.gitlab.com/user/packages/package_registry/
- PyTorch Linux installation: https://docs.pytorch.org/get-started/locally/
- PyTorch additional platforms: https://docs.pytorch.org/get-started/additional-platforms/