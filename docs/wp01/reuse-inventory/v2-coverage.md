# C3 — V2 reuse inventory: coverage (tranche 1, r2)

| Item | Value |
|---|---|
| Owner / reviewer | Claude / ChatGPT |
| Authority | Owner decision 32890f85 (13 Dec 2026): C3 inventory and documentation only |
| Sources read | `quiquandon-oss/CryptoPulseV2` @ `71e47d5ad93b1e6e8656674c12c1290a1691e78c` (295 files); `quiquandon-oss/PulseWorkerV2` @ `77fc1b5fed9dccf1aedb540f8dc02793e433033c` (533 files). Both fetched by exact SHA, read-only |
| Rows in `v2.csv` | 28 FILE rows (PW-001…PW-026, V2-001…V2-002). All `review_status` = PENDING |
| Revision | r2: corrections from ChatGPT review a00c2e78 (full 40-char SHAs in `tests` and `provenance`, exact ops test paths, model-checkpoint licence gate, `sources.md` r4) |
| Classification count | PORT/ADAPT 8 · REFERENCE ONLY 19 · REJECT 1 · REUSE AS-IS 0 |

## Tranche 1 scope (priority: items that feed the new architecture)

- All 11 `data-exports/*.csv` datasets (row counts, SHA-256, time coverage, acceptance status).
- Foundation-model experiments: EXP-004 TimesFM 2.5, EXP-008 Chronos-2.
- Technical indicators and their tests.
- Leakage audit document.
- Core runtime (`worker.js`, `wrangler.toml`) as single reference/reject rows.
- Ops staleness, scheduler-gap, alert-state and D1-usage checks.
- Stage 7 pipeline (test failure recorded).
- V2 front end and README.

## Evidence produced in this tranche

| Check | Command | Result |
|---|---|---|
| EXP-004 tests | `python3 -m pytest -q` in `exp004-timesfm`, Python 3.13.18 | 30 passed, 1 skipped |
| EXP-008 tests | same, in `exp008-chronos` | 18 passed, 1 skipped |
| Ops tests | same, in `ops` | 56 passed (suite-level: 6 test files; rows PW-022…025 name their exact test file) |
| Stage 7 tests | same, in `stage7-research-pipeline` | **FAIL**: collection error, `No module named 'event_detector'` |
| Indicator tests | `npm ci --ignore-scripts` then `npx vitest run tests/technical-indicators.test.js` | 17 passed |
| Secret-pattern scan | `git grep` in both HEAD trees; then gitleaks 8.21.2 over full history, all refs (`v2-history-secret-scan.md`) | HEAD: 3 hits, all fixtures or dummy values. History: 23 findings, 0 real credentials |
| Licence | search for LICENSE files | none in either repository → `NONE-FOUND` on every row |

## Not yet inventoried (no omission: each area gets rows in later tranches)

| Repository | Area | Files | Note |
|---|---|---|---|
| PulseWorkerV2 | `research/` | 133 | heterogeneous research code and data |
| PulseWorkerV2 | `tests/` (except indicator test) | 114 | vitest suite; full run not done |
| PulseWorkerV2 | `docs/`, `.ai/`, `learning/` (except leakage audit) | 112 | governance and design documents |
| PulseWorkerV2 | `.github/` | 32 | CI/CD workflows, GitHub Actions (excluded platform) |
| PulseWorkerV2 | `scripts/`, `artifacts/`, `events/`, `glm/`, `cmc/`, `sentiment-v2/`, `sentiment-v3/`, `dispatcher/`, `observability/`, `comparison/`, `qui11/`, `exp005`, `exp009`, `exp010` | ~100 | source adapters, audits, experiments |
| PulseWorkerV2 | remaining `ops/`, `exp004`/`exp008` support files, `data-exports/README.md`, `STATUS.md`, `scripts/convert.js` | ~20 | |
| CryptoPulseV2 | `docs/` | 205 | mostly `docs/qui18` (125), `docs/qui17` (33), `docs/hackathon` (30) |
| CryptoPulseV2 | `tests/`, `reports/`, `.ai/`, `assets/`, `.github/`, others | 88 | |

## Blockers and open items

1. **Repository licence:** no licence file in either repository (`NONE-FOUND`). The owner confirmed rights to all V2 code and data (Q9, QUI-34 8d037ed7). This is an owner statement, not a legal review.
2. **Model checkpoint licence (separate gate):** the repository licence does not cover the TimesFM 2.5 (`google/timesfm-2.5-200m-pytorch`) or Chronos checkpoints. Their licence and terms are NOT VERIFIED. This gate must close before production use (PW-012, PW-014).
3. **Data acceptance:** the `data-exports` CSVs are not the accepted QUI-13 export (`cdded840`). They stay UNACCEPTED evidence (schema §6).
4. **Git history:** DONE 2026-12-13 (Q11): 0 real credentials in 23 findings (`v2-history-secret-scan.md`). Merge commits and non-repository stores NOT TESTED. Re-run at the import commit before any snapshot import.
5. **Other artefact stores** (CI artefacts, release assets, evidence branches such as `ccr-9831b729-flxado`): not inventoried yet (sources.md).
