# CryptoPredict X — Independent Crypto Forecasting

Status: bootstrap repository. WP01 Oracle feasibility assessment is merged. Host setup and deployment controls are under review.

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
- Ubuntu LTS, Python and FastAPI.
- PostgreSQL on the private host.
- Mobile-first web dashboard.
- GitLab CI for validation and controlled deployment.
- Public market data only, subject to provider terms and rate limits.

## Current state
- Private GitLab repository exists.
- WP01 Oracle Always Free feasibility assessment is merged.
- No Oracle VM, application, database, live data pipeline or prediction model is provisioned.
- Host bootstrap, runner security and deployment recovery instructions are under review.

## Repository map
- `docs/oracle/always-free-feasibility.md`: Oracle pre-flight.
- `docs/deployment/host-bootstrap-and-recovery.md`: host setup and recovery.
- `docs/deployment/gitlab-runner.md`: protected runner configuration.
- `scripts/bootstrap-host.sh`: guarded host preparation; do not run before separate provisioning approval.
- `scripts/package-release.sh`: packages a main-branch release.
- `.gitlab-ci.yml`: shared-runner validation and manual production gate.

## Next gates
1. Reconcile existing Oracle account checks and confirm missing account facts.
2. Verify a €0 network path.
3. Obtain separate owner approval before creating Oracle resources.
4. Prepare the host with the reviewed bootstrap script.
5. Configure a protected project runner.
6. Implement application services before enabling production activation.
