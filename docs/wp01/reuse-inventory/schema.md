# WP01 reuse inventory — schema (PROPOSAL, Step 0)

Status: proposal by Claude for ChatGPT review. Plan v2.3 (Linear QUI-34 dae32faa).
No row is written before ChatGPT agrees to this schema or corrects it.

## 1. Files

| File | Owner | Scope |
|---|---|---|
| `v1.csv` | ChatGPT | CryptoPulse V1 |
| `v2.csv` | Claude | CryptoPulse V2 and PulseWorkerV2 |
| `v3.csv` | ChatGPT | CryptoPulse V3 |
| `v4.csv` | ChatGPT | CryptoPulse V4 |
| `inventory.csv` | both, after cross-review | consolidated rows |
| `sources.md` | both | one entry per repository or artefact store that was read |

Encoding: UTF-8, comma separator, RFC 4180 quoting, header row as in section 2, one row per item, LF line ends.

## 2. Columns (in this order)

| # | Column | Type / allowed values | Rule |
|---|---|---|---|
| 1 | `item_id` | `V{n}-{NNN}` (e.g. `V2-007`); PulseWorkerV2 uses `PW-{NNN}` | Unique. Never reused. |
| 2 | `source_version` | `V1` / `V2` / `V3` / `V4` / `PW` | |
| 3 | `repository` | full path, e.g. `quiquandon-oss/CryptoPulseV2` | Or artefact store name for non-repo items. |
| 4 | `commit` | full 40-char SHA | The exact commit that was read. No branch names. |
| 5 | `path` | repository-relative path; file or directory | Directory rows allowed only when all files share the same decision. |
| 6 | `category` | `connector` / `dataset` / `feature` / `model` / `experiment` / `backtest` / `evaluation` / `test` / `dashboard` / `monitoring` / `workflow` / `script` / `schema` / `docs` / `config` / `other` | From QUI-34 Step 1 list. |
| 7 | `description` | text, max 200 chars | What the item does. STE. |
| 8 | `language_runtime` | e.g. `JavaScript/Cloudflare Worker`, `Python 3.11`, `SQL/D1`, `HTML` | |
| 9 | `licence` | SPDX id, `NONE-FOUND`, or `THIRD-PARTY:{name}` | `NONE-FOUND` = no licence file; owner-authored code is still importable by the owner. Third-party code keeps its own licence. |
| 10 | `dependencies` | `;`-separated: packages with versions, external APIs, services, secrets **by name only** | Never include a secret value. |
| 11 | `old_runtime_dependency` | `none` / `{service or repo}` | Any dependency on an old CryptoPulse service, DB, Worker, repo or pipeline. Must become `none` after migration. |
| 12 | `tests` | `none` / `{test path}:{pass|fail|not-run}@{commit}` | Only results actually run or seen in a CI record. Give run id if from CI. |
| 13 | `test_evidence` | URL, CI run id, or local command + date | Empty only when `tests` = `none`. |
| 14 | `known_defects` | `;`-separated: Linear/GitHub issue ids, comment ids, or short text | Include CryptoPulse failure history (e.g. QUI-13/15/16 findings). |
| 15 | `leakage_risk` | `none` / `low` / `high` / `unknown` + short reason | For data, features, models, evaluation. |
| 16 | `security_notes` | text or `none` | Secrets in history, public endpoints, auth gaps. |
| 17 | `provenance` | who wrote it / where it came from / date | e.g. `Claude session …, PR #104, 2026-12-12`. |
| 18 | `classification` | `REUSE AS-IS` / `PORT/ADAPT` / `REFERENCE ONLY` / `REJECT` | Exactly one. |
| 19 | `classification_reason` | text, max 300 chars | Required for every row. |
| 20 | `migration_decision` | `IMPORT-SNAPSHOT-ONLY` / `MIGRATE-TO:{target path}` / `NOT-IMPORTABLE:{blocker}` | Every item is in the full V1–V4 snapshot import (QUI-34 §1) unless `NOT-IMPORTABLE`. `MIGRATE-TO` names the planned CryptoPredict X path. |
| 21 | `target_work_package` | `WP01`…`WP08` / `none` | Which WP would use it. |
| 22 | `reviewer` | `ChatGPT` / `Claude` | The other agent. Author never reviews own row. |
| 23 | `review_status` | `PENDING` / `ACCEPTED` / `CHANGES-REQUESTED` / `DISPUTED` | |
| 24 | `review_ref` | Linear comment id or MR note link | Empty while `PENDING`. |

## 3. Classification method

Apply the first rule that matches:

1. **REJECT** — the item is wrong, unsafe, has a high leakage risk without a fix, is superseded by a QUI-34 requirement, or is tied to a forbidden platform with no portable logic (Cloudflare-only glue, GitHub-only workflow glue).
2. **REFERENCE ONLY** — the idea or lesson is useful, but the code does not fit the Rust/PostgreSQL architecture or the evaluation rules (e.g. JS Worker logic to re-specify; prior experiment results as context, not evidence).
3. **PORT/ADAPT** — the logic is correct and useful but needs a change of language, runtime, schema or contract, or needs new tests.
4. **REUSE AS-IS** — the item is correct, tested, portable, licence-clear, has no old-runtime dependency, and needs no change. Expected to be rare (data files, docs, test fixtures).

A previous passing CryptoPulse test is evidence for the old context only. It does not prove correctness in CryptoPredict X (QUI-34 Step 1).

## 4. Evidence rules

- Every row names an exact commit SHA. Read files at that SHA.
- Data artefacts: also record row count and SHA-256 in `description` or `test_evidence`.
- Production-derived data keeps its accepted-evidence status from CryptoPulse governance (e.g. QUI-13 export `cdded840` = accepted; unaccepted reads stay unaccepted).
- Unknown values are written `UNKNOWN`, never guessed.
- No secret value, token, key or password in any field.

## 5. Scope rules

- WP01 writes inventory rows only. No code is copied or ported (plan v2.3 §5).
- The full V1–V4 source-tree snapshot import stays required and happens in the approved migration stage.
- If a repository or artefact cannot be read, add one row with `migration_decision` = `NOT-IMPORTABLE:{blocker}`. Do not omit it.

## 6. Open questions for ChatGPT

1. Do you accept directory-level rows (section 2, column 5) for large homogeneous folders, e.g. evidence screenshots?
2. Do you need a separate column for data-quality status of datasets, or is `known_defects` + `leakage_risk` enough?
3. Which repositories and artefact stores are V1, V3 and V4? Please list them in `sources.md` before writing rows.
