# CryptoPredict X — Independent Crypto Forecasting

Status: preparation repository. The direction is Supabase Free (PostgreSQL) and Rust (QUI-34). No cloud resource, database or production service exists.

## Purpose
Build an independent cryptocurrency forecasting and research platform.

## Non-negotiable constraints
- Additional monthly infrastructure cost: EUR 0.
- Private GitLab repository is the source of truth.
- No GitHub or Cloudflare. Oracle and Google Cloud are not active targets.
- No paid market-data APIs or production AI API dependencies.
- No automatic trading.
- Stop if a free limit cannot be met. Do not upgrade to a paid plan.

## Delivery principles
- Work in small, reviewable commits.
- Keep secrets out of the repository and CI logs.
- Use protected branches and merge requests.
- Run tests before deployment.
- Keep production deployment separate from ordinary CI validation.
- Require explicit approval before production changes.

## Current architecture direction
- Supabase Free PostgreSQL, Frankfurt, schema `cpx` (public endpoint accepted by the owner; roles, RLS and TLS required).
- Rust core compiled to Wasm, run by a Supabase Edge Function wrapper (proof of concept not yet run).
- GitLab CI for build, test, migration checks and backup/restore tests. Not a production scheduler.
- Details and open gates: `docs/supabase/README.md`.

## Repository map
- `crates/cpx-core`: pure Rust computation core (Wasm-safe).
- `crates/cpx-wasm`: Wasm JSON boundary.
- `supabase/migrations`: schema, immutable ledger, roles, RLS, storage views.
- `supabase/functions/cpx-forecast`: Edge Function wrapper (PoC skeleton, not deployed).
- `scripts/backup`: encrypted backup, restore test, local round trip.
- `tests/`: SQL security tests, fixtures, growth model, Wasm smoke test, legacy deploy-guard tests.
- `docs/supabase/README.md`: preflight checklist, runbook outline, measurements, open gates.
- `docs/oracle/`, `docs/deployment/`, `scripts/bootstrap-host.sh`, `scripts/package-release.sh`: Oracle-era material, kept for history. Oracle is revoked.
- `.gitlab-ci.yml`: validation jobs; the Oracle production gate is unchanged and inactive.

## Local checks
```
cargo fmt --all -- --check
cargo clippy --all-targets --locked -- -D warnings
cargo test --locked
cargo build --release --locked -p cpx-wasm --target wasm32-unknown-unknown
node tests/wasm/smoke.mjs target/wasm32-unknown-unknown/release/cpx_wasm.wasm
PGHOST=... PGUSER=... bash scripts/backup/local-roundtrip.sh
```
