# WP01 reuse inventory — G1 source record (ChatGPT)

Schema: r3, 29 columns, as agreed in `schema.md`.

## Exact source commits read

| Source | Commit | Evidence |
|---|---|---|
| CryptoPulseV3 | `f9afea95bc7f07732ae7006636d9b4e0b4c25b18` | README, V3_ALIGNMENT_AUDIT.md, api/validation.js, package.json |
| CryptoPulseV4 | `96c62a244eca9097821eee0f80e41d57b6e6bf70` | README, project-docs/ARCHITECTURE.md, project-docs/DATA_CONTRACT.md, package.json |
| V1 candidate A: CryptoPulse | `9a5810c4f999e5922a157e1e8eab12592ef8f06e` | index.html; page title identifies a portfolio app |
| V1 candidate B: PulseWorker | `76cdee8e5b002e606ca7ecc3edb60358f7a17d59` | worker.js, HISTORY_PROVENANCE.md, RELEASE_SENTIMENT.md, package.json |

## V1 identity decision

**UNRESOLVED.** Candidate A is explicitly described by CryptoPulseV3's README as an unrelated portfolio/DCA app. Candidate B is a plausible V1 backend: its worker identifies itself as the backend for the CryptoPulse app, and its provenance documentation references the `sentiment-ff75` Worker and `sentiment-history` database. This is not sufficient to close the conflict between the project records. No V1 identity is asserted in this inventory.

## Inventory limitations

- This is a first evidence pass, not a complete file-by-file inventory of every repository path.
- Git blob SHAs are recorded where known, but are not SHA-256. Rows therefore use `NOT-COMPUTABLE` until byte-level SHA-256 evidence is produced.
- Tests were not executed. Test paths were checked against the repository test directories; execution evidence remains pending.
- Licence files, full secret scans, historical data coverage, source terms, data checksums and runtime tests remain to be inspected.
- No code was copied, ported, deployed or changed in any legacy repository.

## Initial reuse signals

- V3: useful strict-validation and data-integrity patterns; current API contracts, coin set and horizon set require adaptation.
- V4: deterministic indicator and regime logic are candidates for Rust adaptation; V4 outcome rules do not replace QUI-37's target label and walk-forward protocol.
- V1: PulseWorker is a candidate backend only; no implementation is accepted as V1 until provenance is reconciled. The unversioned CryptoPulse frontend is rejected as a V1 prediction source based on current evidence.

## Delivery record

- Branch: `wp01/chatgpt-reuse-g1`
- Latest commit: `c2d1da56a8f458a66859be8dc89009339fa6db81`.
- Draft MR: https://gitlab.com/crypto-group9311650/Crypto-project/-/merge_requests/5
- State: first evidence pass; not complete and not approved for merge.

## Verification correction

- SHA-256 values were computed over UTF-8 encoded file content returned by the GitHub connector. The SHA-256 implementation was checked against the standard `abc` test vector.
- Git blob IDs are recorded separately and are not represented as SHA-256.
- Test file paths were checked against the exact repository tree. Test suites were not executed as part of this G1 pass.
- V1 backend evidence is stronger than the initial note: CryptoPulseV2 README at `71e47d5ad93b1e6e8656674c12c1290a1691e78c`, lines 12–18, identifies the original PulseWorker as the writer to `sentiment-history` and distinguishes it from PulseWorkerV2. The current unversioned CryptoPulse frontend identity remains contradictory.
