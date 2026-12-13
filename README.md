# CryptoPredict X — Independent Crypto Forecasting

**Status:** WP01 preparation in progress. Oracle Cloud and Google Cloud are out of scope. No cloud infrastructure is provisioned or authorised.

## Purpose
Build an independent cryptocurrency forecasting and research platform. The production model must combine Chronos and TimesFM 2.5 in one governed forecasting path.

## Non-negotiable constraints
- Target additional recurring infrastructure cost: EUR 0.
- Supabase Free is the selected managed PostgreSQL direction, subject to measured validation.
- Rust is the core application and orchestration language.
- Private GitLab is the source of truth for code, issues, merge requests and CI.
- No Oracle Cloud, Google Cloud, GitHub or Cloudflare infrastructure.
- No paid market-data APIs or production AI API dependencies.
- No paid upgrade, billing change, new account, expenditure, resource provisioning or production deployment without separate owner approval.
- No automatic trading.
- The full €0 cost and capacity gate is deferred to production-data validation. Do not claim €0 feasibility before measured testing.

## Delivery principles
- Work in small, reviewable commits.
- Keep secrets out of the repository and CI logs.
- Use protected branches and merge requests.
- Run tests before integration.
- Keep production deployment separate from ordinary CI validation.
- Require explicit approval before production changes.

## Active architecture direction
- Supabase managed PostgreSQL, Free plan, Frankfurt region, subject to quota, pause, backup, runtime and cost verification.
- Rust modular monolith for application logic, data contracts, orchestration, API and ensemble/calibration where practical.
- Chronos + TimesFM 2.5 as mandatory components of one integrated production forecasting model.
- A model-supported runtime interface where either model requires it.
- GitLab CI for validation. CI is not the production scheduler.
- Authenticated phone-only application access, server-side controls and tested Row Level Security.
- Independent encrypted backup and tested restore remain mandatory.

## Current state
- Private GitLab repository exists.
- Oracle and Google Cloud workstreams are closed and out of scope.
- Oracle feasibility, host bootstrap and self-hosted runner material is retained only for historical traceability. It is superseded and must not be executed.
- No cloud resource, live database, application service, live data pipeline or prediction model is provisioned.
- WP01 reuse inventory, architecture evidence, CI/security controls and backup design remain active.

## Repository map
- `docs/oracle/always-free-feasibility.md`: superseded historical record; do not execute.
- `docs/deployment/host-bootstrap-and-recovery.md`: superseded host procedure; do not execute.
- `docs/deployment/gitlab-runner.md`: superseded self-hosted runner procedure; do not execute.
- `scripts/bootstrap-host.sh`: disabled fail-closed historical script.
- `.gitlab-ci.yml`: validation-only pipeline. No host packaging or production deployment job.

## Next gates
1. Complete WP01 source reuse and independent evidence review.
2. Verify Supabase Free limits, region, pause behaviour, runtime compatibility and backup feasibility.
3. Measure Chronos + TimesFM 2.5 resource requirements with representative production data at the later validation gate.
4. Implement and test the Rust application, data ingestion and integrated forecasting path.
5. Verify an independent €0 backup destination and restore procedure.
6. Obtain separate owner approval before any account, resource, billing or production action.
