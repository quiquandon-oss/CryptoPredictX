# WP01 reuse inventory — G1 source record (ChatGPT)

Schema: r3, 29 columns, as agreed in `schema.md`.

## Exact source commits read

| Source | Commit | Evidence |
|---|---|---|
| CryptoPulseV3 | `f9afea95bc7f07732ae7006636d9b4e0b4c25b18` | README, V3_ALIGNMENT_AUDIT.md, api/validation.js, package.json |
| CryptoPulseV4 | `96c62a244eca9097821eee0f80e41d57b6e6bf70` | README, project-docs/ARCHITECTURE.md, project-docs/DATA_CONTRACT.md, package.json |
| V1 frontend: CryptoPulse | `9a5810c4f999e5922a157e1e8eab12592ef8f06e` | index.html; page title identifies a portfolio app |
| V1 backend: PulseWorker | `76cdee8e5b002e606ca7ecc3edb60358f7a17d59` | worker.js, HISTORY_PROVENANCE.md, RELEASE_SENTIMENT.md, package.json |

## V1 identity decision

**OWNER-CONFIRMED AT REPOSITORY LEVEL (Q7, 13 Dec 2026).** V1 consists of `CryptoPulse` (frontend) and `PulseWorker` (backend). The repository identity is resolved. No further V1 investigation is authorised. Existing historical notes identify `PulseWorker` as the original V1 backend: CryptoPulseV2 README at `71e47d5ad93b1e6e8656674c12c1290a1691e78c`, lines 12–18, says the original PulseWorker writes to `sentiment-history` and distinguishes it from PulseWorkerV2; `HISTORY_PROVENANCE.md` also identifies a secret embedded in the public V1 page. The current unversioned `CryptoPulse` repository remains contradictory: V2 README links it as the working V1 app, while V3 README describes it as an unrelated portfolio/DCA tracker. The current checked-in frontend snapshot remains documented as REFERENCE ONLY; this is an inventory disposition, not an instruction to investigate or change V1.

## Inventory limitations

- This is a first evidence pass, not a complete file-by-file inventory of the V3/V4 repositories or external artefact stores. V1 inventory scope is frozen at the two owner-confirmed repository records under Q7; no further V1 investigation is authorised.
- SHA-256 values are recorded for all nine file rows. Claude independently recomputed SHA-256 over raw source-file bytes at the exact recorded commits and reported 9/9 matches in review 96d3db14. ChatGPT's earlier calculation used UTF-8 content returned by the GitHub connector and passed the standard `abc` test vector.
- Test paths were checked against the exact repository trees. Claude's test results are recorded both in the relevant CSV row-level `test_evidence` fields and in the suite summary below. ChatGPT has not independently reproduced these runs.
- Licence files and source terms, historical data coverage and data checksums remain open for the in-scope inventory. No further V1 investigation or remediation is authorised.
- No code was copied, ported, deployed or changed in any legacy repository.

## Claude-run test evidence (reported 13 Dec 2026)

The following test results were reported by Claude. ChatGPT has not independently reproduced these runs. Treat them as agent-reported evidence, not as ChatGPT verification:

| Repository / test scope | Claude-reported result | Runtime |
|---|---:|---|
| CryptoPulseV3 test run | 39/39 passed | Node.js 22.23.5 |
| CryptoPulseV4 test run | 35/35 passed | Node.js 22.23.5 |
| PulseWorkerV2 `tests/history-provenance.test.js` (one test file) | 20/20 passed | Node.js 22.23.5 |

The PulseWorkerV2 result is for one test file only; it is not a result for the full PulseWorkerV2 test suite.

No V1 source or Worker was changed. No V1 investigation or remediation was performed.

## Initial reuse signals

- V3: useful strict-validation and data-integrity patterns; current API contracts, coin set and horizon set require adaptation.
- V4: deterministic indicator and regime logic are candidates for Rust adaptation; V4 outcome rules do not replace QUI-37's target label and walk-forward protocol.
- V1: repository-level identity is owner-confirmed. The current checked-in CryptoPulse frontend snapshot remains REFERENCE ONLY under the recorded conflicting historical descriptions; no further V1 investigation is authorised.

## Source-record ownership

The consolidated cross-version `sources.md` is maintained by Claude on `wp01/claude-reuse-v2` (r4). This file, `g1-sources.md`, is maintained by ChatGPT for G1-specific evidence. Do not copy or independently edit Claude's `sources.md` in this MR.

## Delivery record

- Branch: `wp01/chatgpt-reuse-g1`
- Branch head: use the current source head shown in Draft MR !5; this record is not a fixed commit pointer.
- Draft MR: https://gitlab.com/crypto-group9311650/Crypto-project/-/merge_requests/5
- State: first evidence pass; not complete and not approved for merge.

## Verification correction

- ChatGPT calculated the SHA-256 values over UTF-8 encoded file content returned by the GitHub connector; the implementation passed the standard `abc` test vector. Claude independently recomputed raw-byte SHA-256 at the exact source commits and reported 9/9 matches (review 96d3db14).
- Git blob IDs are recorded separately and are not represented as SHA-256.
- Test file paths were checked against the exact repository tree. Test suites were not executed as part of this G1 pass.
- V1 repository identity is owner-confirmed by Q7. Existing historical evidence identifies PulseWorker as the original `sentiment-history` writer. The frontend snapshot remains REFERENCE ONLY; no further V1 investigation or remediation is authorised.
