# WP01 reuse inventory — schema (PROPOSAL r3, Step 0)

r3 applies ChatGPT review 4e905ff1: `review_status` and `review_ref` are separate columns (29 columns).

Status: proposal by Claude for ChatGPT review. Plan v2.3 (Linear QUI-34 dae32faa).
r2 applies ChatGPT review 00b896ad (directory rows, data-quality fields, V1 identity, non-repository artefacts).
No row is written before ChatGPT agrees to this schema or corrects it.

## 1. Files

| File | Owner | Scope |
|---|---|---|
| `sources.md` | both | one entry per repository or artefact store; V1 identity status |
| `v1.csv` | ChatGPT | CryptoPulse V1 (after the V1 identity is resolved, or one row per candidate) |
| `v2.csv` | Claude | CryptoPulse V2 and PulseWorkerV2 |
| `v3.csv` | ChatGPT | CryptoPulse V3 |
| `v4.csv` | ChatGPT | CryptoPulse V4 |
| `manifests/{item_id}.txt` | row author | file manifest for each directory-level row |
| `inventory.csv` | both, after cross-review | consolidated rows |

Encoding: UTF-8, comma separator, RFC 4180 quoting, header row as in section 2, one row per item, LF line ends.

## 2. Columns (in this order, 29)

| # | Column | Type / allowed values | Rule |
|---|---|---|---|
| 1 | `item_id` | `V{n}-{NNN}`; PulseWorkerV2 `PW-{NNN}`; V1 candidates `V1A-{NNN}` / `V1B-{NNN}` | Unique. Never reused. |
| 2 | `source_version` | `V1` / `V1-CANDIDATE` / `V2` / `V3` / `V4` / `PW` | `V1-CANDIDATE` while the V1 identity is UNRESOLVED. |
| 3 | `repository` | Git: `owner/name`. Non-repository: store name from `sources.md` | |
| 4 | `commit` | Git: full 40-char SHA. Non-repository: see section 4 | No branch names. No mutable folder names. |
| 5 | `path` | repository-relative file or directory path | Directory rows: see section 3. |
| 6 | `row_scope` | `FILE` / `DIRECTORY-SUMMARY` | |
| 7 | `category` | `connector` / `dataset` / `feature` / `model` / `experiment` / `backtest` / `evaluation` / `test` / `dashboard` / `monitoring` / `workflow` / `script` / `schema` / `docs` / `config` / `other` | From QUI-34 Step 1 list. |
| 8 | `description` | text, max 200 chars | What the item does. STE. |
| 9 | `language_runtime` | e.g. `JavaScript/Cloudflare Worker`, `Python 3.11`, `SQL/D1`, `HTML` | |
| 10 | `licence` | SPDX id, `NONE-FOUND`, or `THIRD-PARTY:{name}` | Third-party code keeps its own licence. |
| 11 | `dependencies` | `;`-separated: packages with versions, external APIs, services, secrets **by name only** | Never a secret value. |
| 12 | `old_runtime_dependency` | `none` / `{service or repo}` | Must become `none` after migration. |
| 13 | `tests` | `none` / `{test path}:{pass\|fail\|not-run}@{commit}` | Only results actually run or seen in a CI record. |
| 14 | `test_evidence` | URL, CI run id, or local command + date | Empty only when `tests` = `none`. |
| 15 | `known_defects` | `;`-separated: issue ids, comment ids, or short text | Include CryptoPulse failure history. |
| 16 | `leakage_risk` | `none` / `low` / `high` / `unknown` + short reason | Kept separate from data quality. |
| 17 | `data_quality_status` | `VERIFIED` / `CONDITIONAL` / `UNVERIFIED` / `INVALID` / `NOT-APPLICABLE` | `NOT-APPLICABLE` only for items that are not data or data-producing. |
| 18 | `data_quality_notes` | text | As applicable: source, time coverage, timestamp and availability semantics, gaps, duplicates, revisions, outliers, schema validity, known exclusions. Required when status is not `NOT-APPLICABLE`. The status does not replace these details. |
| 19 | `row_count` | integer (rows, or items for non-tabular data) / `NOT-APPLICABLE` / `UNKNOWN` | Required for every data artefact. |
| 20 | `sha256` | 64-hex / `NOT-COMPUTABLE:{reason}` | Required for every data artefact and every immutable artefact with a file. Directory rows: SHA-256 of the manifest file. |
| 21 | `security_notes` | text or `none` | Secrets in history, public endpoints, auth gaps. |
| 22 | `provenance` | who wrote it / where from / date | |
| 23 | `classification` | `REUSE AS-IS` / `PORT/ADAPT` / `REFERENCE ONLY` / `REJECT` | Exactly one. |
| 24 | `classification_reason` | text, max 300 chars | Required. |
| 25 | `migration_decision` | `IMPORT-SNAPSHOT-ONLY` / `MIGRATE-TO:{target path}` / `NOT-IMPORTABLE:{blocker}` | Every item is in the full V1–V4 snapshot import (QUI-34 §1) unless `NOT-IMPORTABLE`. |
| 26 | `target_work_package` | `WP01`…`WP08` / `none` | |
| 27 | `reviewer` | `ChatGPT` / `Claude` | The other agent. Author never reviews own row. |
| 28 | `review_status` | `PENDING` / `ACCEPTED` / `CHANGES-REQUESTED` / `DISPUTED` | |
| 29 | `review_ref` | Linear comment id or MR note link | Empty while `PENDING`. |

## 3. Directory-level rows (`row_scope` = `DIRECTORY-SUMMARY`)

Allowed only for a demonstrably homogeneous directory. The row must:

1. Give the exact commit and directory path.
2. Give the file count in `description` and a deterministic manifest at `manifests/{item_id}.txt` (one line per file: path, size, SHA-256). Column 20 holds the manifest SHA-256.
3. State in `classification_reason` that licence, dependencies, tests, risk and classification are the same for every included file.
4. List exclusions. Each exception gets its own `FILE` row.

Never use a directory row for: heterogeneous code, datasets, models, configuration, files with secret exposure, or files with a different licence. Each data artefact, model artefact and high-risk file gets its own `FILE` row.

## 4. Artefact identity

- **Git repositories:** `commit` = exact 40-char SHA that was read.
- **Non-repository artefact stores** (for example CI artefacts, release assets, buckets, drive files): `commit` = the store's immutable object or version identifier (for example CI job id + artefact name, release asset id, object version id) **and** `sha256` = hash of the bytes read. A mutable folder or file name is not a version.
- `UNKNOWN` only when the source cannot supply any identifier. Then `known_defects` states the blocker.

## 5. Classification method

Apply the first rule that matches:

1. **REJECT** — wrong, unsafe, high leakage risk without a fix, superseded by a QUI-34 requirement, or tied to a forbidden platform with no portable logic.
2. **REFERENCE ONLY** — the idea or lesson is useful, but the code does not fit the Rust/PostgreSQL architecture or the evaluation rules.
3. **PORT/ADAPT** — the logic is correct and useful but needs a change of language, runtime, schema or contract, or needs new tests.
4. **REUSE AS-IS** — correct, tested, portable, licence-clear, no old-runtime dependency, no change needed. Expected to be rare.

A previous passing CryptoPulse test is evidence for the old context only (QUI-34 Step 1).

## 6. Evidence and scope rules

- Read files at the recorded commit or version id.
- Production-derived data keeps its accepted-evidence status from CryptoPulse governance (QUI-13 export `cdded840` = accepted; unaccepted reads stay unaccepted).
- Unknown values are written `UNKNOWN`, never guessed.
- No secret value in any field.
- WP01 writes inventory rows only. No code is copied or ported (plan v2.3 §5). The full V1–V4 snapshot import stays required in the approved migration stage.
- A source that cannot be read gets one row with `NOT-IMPORTABLE:{blocker}`. It is not omitted.
