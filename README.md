# CryptoPredict X — Independent Crypto Forecasting

Status: bootstrap repository.

## Purpose

Build an independent cryptocurrency forecasting and research platform.

## Non-negotiable constraints

- Additional monthly infrastructure cost: EUR 0.
- Oracle Cloud Infrastructure Always Free only.
- Private GitLab repository is the source of truth.
- No Google, GitHub, or Cloudflare services.
- No paid market-data APIs or production AI API dependencies.
- No automatic trading.
- Stop if Always Free capacity is unavailable. Do not upgrade to a paid plan.

## Delivery principles

- Work in small, reviewable commits.
- Keep secrets out of the repository and CI logs.
- Use protected branches and merge requests.
- Run tests before deployment.
- Keep production deployment separate from ordinary CI validation.
- Require explicit approval before production changes.

## Planned architecture

- Oracle Always Free ARM64 virtual machine, subject to capacity.
- Ubuntu LTS.
- Python application and FastAPI.
- PostgreSQL on the private host.
- Mobile-first web dashboard.
- GitLab CI for validation and controlled deployment.
- Public market data only, subject to provider terms and rate limits.

## Current state

The repository is being initialized. No application code or production infrastructure is present yet.

## Next gates

1. Confirm Oracle Always Free account and home region.
2. Provision an eligible Always Free VM only.
3. Establish secure SSH access and host hardening.
4. Configure the application runtime and private PostgreSQL.
5. Implement data ingestion, forecasting, evaluation, and monitoring.
