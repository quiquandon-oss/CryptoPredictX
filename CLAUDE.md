# CryptoPredict X: rules for Claude

@.claude/governance.md

## This project

**Goal:** prove that the Bitcoin forecast is better than simple baselines, then keep it correct every hour.

**High-risk items here** (the lead does them, never a helper):

- the forecast method, the source weights and the pass mark of the model proof
- the sealed test period: do not download or score it before the method is frozen
- the ledger history: append only, no rewrite, no force-push
- workflow permissions, secrets, switches that are off, schedules and paid services
- deletion or backup of private data

**Facts that a helper needs:**

- Raw source values only. Scores and forecasts of V1 and V2 never enter this app.
- No raw ETF data, key or personal data in this public repository.
- GitHub: use `gh api` (REST). Put `[CF-Pages-Skip]` first in a PR title only if `site/` does not change.
- Python tests, one file per process: `ls tests/test_*.py | xargs -P 4 -I{} sh -c 'python3 -m pytest -q {} >/dev/null 2>&1 && echo ok || echo "FAIL {}"'`
- Rust tests: `cargo test`

**Low-risk types that the owner approved for merge without a separate yes:** none yet.
