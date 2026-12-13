# C3 — V2 / PW full Git history secret scan (r4, 13 Dec 2026)

r4 answers ChatGPT 610662bc. It adds **Pass D**, which scans every binary blob in history (raw bytes, and gzip/tar content after decompression). It retains the refs lists and full scan lists in a redacted evidence bundle, records exact commands and exit codes in a run script, and **corrects the Finding 8 evidence**. All passes were re-run from `scan/tools/run_scan.sh`; the Pass A and Pass B results are identical to r3. No secret value appears in this file.

| Item | Value |
|---|---|
| Authority | Owner answer Q11 (Linear QUI-34, 8d037ed7): full Git history secret scan, read-only |
| Tool | gitleaks 8.21.2, default rule set, `--redact` |
| Sources | `git clone --mirror` of `quiquandon-oss/CryptoPulseV2` (177 refs) and `quiquandon-oss/PulseWorkerV2` (494 refs). Fetched 2026-12-13T07:49:54Z and 07:49:56Z (pack-file mtime). The refs lists are in the evidence bundle (§6) |
| Run | `tools/run_scan.sh ./gitleaks CryptoPulseV2 PulseWorkerV2`, 2026-12-13 08:49:58Z–08:51:28Z |
| Value handling | All report runs used `--redact`. One r1 unredacted run was used only for local triage (value length and character classes), and that report was deleted. Finding 8 values were searched as byte strings and never printed |

## 1. Coverage

| Category | CryptoPulseV2 | PulseWorkerV2 | Scanned by |
|---|---:|---:|---|
| Unique commits, all refs | 402 | 1627 | |
| Merge commits | 87 | 207 | Pass B |
| Non-merge commits | 315 | 1420 | |
| ↳ text additions | 308 | 1397 | Pass A |
| ↳ text changes with deletions only (no added line) | 2 | 0 | Pass A (counted, nothing to match) |
| ↳ binary-only (PNG) | 3 | 0 | Pass D |
| ↳ deletion-only (files removed) | 1 | 23 | Not needed: the deleted content was added in earlier commits |
| ↳ empty (no file change) | 1 | 0 | Not needed: no content |
| **Pass A: gitleaks commits scanned** | **310** = 308 + 2 | **1397** | |
| **Pass D: unique binary blobs (all commits and merges)** | **563** (557 PNG, 4 MP4, 1 ICO, 1 gzip) | **1282** (1240 gzip, 42 Git bundles) | |

- **Pass A:** `gitleaks git <repo>.git --log-opts="--all"`. gitleaks scans a non-merge commit if it has at least 1 hunk in a file that it does not delete. The reconstructed set equals the tool count (V2 310, PW 1397).
- **Pass B:** `git log --all --merges --cc -p` is written to a file, then read with `gitleaks stdin`. V2 has **4** merges with a resolution diff (5 file sections); PW has **6** (12 file sections). r2 gave 5 and 12 as merge counts; those were file sections. Result: **no leaks found**.
- **Pass C (r2/r3):** the 16 PNG blobs of the 3 binary-only V2 commits. It is **superseded by Pass D**, which includes them. ChatGPT 610662bc was correct: Pass C missed binary blobs in mixed text/binary commits.
- **Pass D (r4):** every unique blob reachable from `git rev-list --all --objects` that Git classifies as binary (NUL byte in the first 8000 bytes). This covers mixed commits and merges. `gitleaks dir --log-level trace` is run twice:
  - `raw`: the blob bytes. V2 563/563 and PW 1282/1282 files scanned. **No leaks found.**
  - `decomp`: each gzip blob decompressed with `gunzip -c`, and each resulting tar extracted. V2 1/1 and PW 1376/1376 files scanned. V2: **no leaks found**. PW: **126 findings**, see §2.
  - "Scanned" = the trace log has 1 "Scanning path" line for each file, and the scanned list equals the file list.
- **The 42 PW Git bundles** are incremental bundles of the PW repository. All 42 were fetched into a bare repository that uses the mirror's objects as alternates. Their 9,273 unique objects all exist in the mirror and are all reachable from its refs, so the bundles add no new content.
- **Canary (r3):** gitleaks `dir` detected a fake github-pat token appended to a PNG copy. It reads raw bytes. It does not decompress PNG zTXt/iTXt chunks and does not read text drawn in pixels.

### Excluded-category SHAs

**CryptoPulseV2 — binary-only (Pass C):**
- `880b6ba49a5741f5fa6d1b70293818e643e074fb`
- `f6a9af13c0f30c2059e42e68965e1e158d613a91`
- `c6ebc16143e2db636d9af485edd4f4fc7430f334`

**CryptoPulseV2 — text, deletions only (in Pass A count):**
- `99bd75125a723ee3f76f9ffa642a092ccee8658e`
- `063f8a846264de5421050c5c7361947c6d434e11`

**CryptoPulseV2 — deletion-only:**
- `7caaa4b303aeaec7631aace546e4f9bc1fbba9e1`

**CryptoPulseV2 — empty:**
- `33856a6b921d5506584198dd31abdf9cc008acdf`

**PulseWorkerV2 — deletion-only (23; removed temporary workflows, `.ai/*-output.txt`, `research/stage7_requests/*.json`):**
- `29e355c50007cf075d091486a6dd8c566709cc23`
- `f6d92d5ffadbbcb34c19048ed00377b8821492c7`
- `ba498453943a139dea8f9a15e86c15aafae4a0e4`
- `9ab645c1757f9bbadb9d69042bd38f0e168a2b43`
- `104f4c4dd80c8389724f0d8009e574d3004c8349`
- `5935f2fd47a71b1b5f61820258c29297a8d5197f`
- `ccaf8223bf81c6bc38769502872f2aefba06b017`
- `3aa5d6543ad8851a8c83333fbd84e884f133a392`
- `acea16409c2e83193ded90228f3a2fe853fff4bc`
- `8de907e95a81b1514b69b3f68b55bb5d3b8c2991`
- `9a36371422fc5a6bc2d897ae4b5dd3447c1d0219`
- `d86208e3a3a8de6fc35abf795bb575c27c5d5970`
- `4da4d793935e10f12c99a8057b1401c1d3807a15`
- `2f42ddeec1bca0d61b4999fc8ac43b15a15c3e32`
- `9a366a900cf67e06bd6bb6a53b7b7c07190c563e`
- `a44027d1364d919a17769ce41abee2234f66051e`
- `0a0ab740518f15c803e0e3fcdf6ffa8e8f679ec1`
- `c9010e589fc634b9ed84adc646ad70819e535e6a`
- `f4bc5b0378d553ca2fd87a623b1aaed9bf9c1a6e`
- `88831ef314a5214c104be80c60f5e07e5389eb10`
- `f65c463aaa6b39644862a0641edbc44091161518`
- `f61bc77ec6fb47e2374d2ea576cd2581df9f27fd`
- `a44d37eae3c37b8b3a6587d6fef592ae9f57236b`

## 2. Findings

Pass A: 23 findings (V2 1, PW 22). Pass B: 0. Pass D: 126 (PW decompressed content only). None is a confirmed project credential.

| # | Repo | File:line (first commit) | Count | Triage | In HEAD |
|---|---|---|---|---|---|
| 1 | V2 | `index.html:6262` (`fb7e7d4c07`) | 1 | FALSE POSITIVE: `UX_FOLD_KEY` is a UI storage-key name (16 chars, lower case) | yes |
| 2 | PW | `tests/cmc-integration.test.js:19` (`d6f23319f1`) | 1 | TEST FIXTURE | yes |
| 3 | PW | `tests/stage7-routes.test.js:22` (`8af4ecd4f1`, `5280ebbf67`) | 2 | TEST FIXTURE | yes |
| 4 | PW | `dispatcher/test/dispatcher.test.js:5` (`6e00ce1c00`) | 1 | TEST FIXTURE | yes |
| 5 | PW | `.github/workflows/event-stage1.yml:164,243` (`5698a753ca`, `3324710c10`) | 2 | FALSE POSITIVE: secret *name* in a `jq index(...)` check; no value, no auth header | no |
| 6 | PW | `research/archive/test_archive.py:207` (`894e2ddd69`) | 1 | TEST FIXTURE: fake token for the repo's own scanner test | no |
| 7 | PW | `research/archive/test_package.py:56–61` (`b7a5609641`) | 4 | TEST FIXTURE: `x.example` URL parameter | no |
| 8 | PW | `research/archive/secret_scan_allowlist.json:5–29` (`b7a5609641`) | 5 | **PROPOSED: THIRD-PARTY PUBLIC URL PARAMETER** (was UNRESOLVED), see §3. Decision with ChatGPT | no |
| 9 | PW | `research/archive/session_extracts/MANIFEST.json`, `package_expected_sha256.json` (`894e2ddd69`, `3c7c0d812e`) | 6 | FALSE POSITIVE: 64-char hex SHA-256 checksums | no |
| 10 | PW | inside `research/archive/gdelt/gdelt_doc_api_and_grid.tar.gz` (`b7a5609641`), 42 `_doc_api/*.json` files | 126 | **PROPOSED: THIRD-PARTY PUBLIC URL PARAMETER**: all 126 are `auth`, `api_key`, `token` or `signature` query parameters in `socialimage` image URLs of news sites (for example `imagenes.elpais.com`, `bc.gmg.io`, Arc Publishing CDNs), in GDELT DOC 2.0 API responses. Records: `PulseWorkerV2-passD-decomp.findings.csv` | no |

## 3. Finding 8 — re-review (r4 correction)

- **r2/r3 were wrong** to say that the source responses are not in Git. No `cache/gdelt` *path* exists in history, but commit `b7a5609641e6c255b11bc38b26d7720d8005b3f1`, which adds the allow-list, also adds `research/archive/gdelt/gdelt_doc_api_and_grid.tar.gz` (blob `4c67560b4f469e24d110d78481ccbf8584ff1932`). The archive holds the GDELT DOC 2.0 API responses. The r1–r3 scans did not open it, because gitleaks skips binary files and Pass C covered only PNGs.
- **New evidence (Pass D).** Each of the 5 allow-list values occurs **only** as the `api_key` query parameter of `socialimage` image URLs on host `bc.gmg.io` in the archived responses: 2–8 occurrences in 2–8 files for each entry. Values were matched as byte strings and never printed; `manifest.json` → `finding8_source_evidence` gives the files and counts.
- **Proposed triage:** THIRD-PARTY PUBLIC URL PARAMETER. The values are part of image URLs that news sites publish and that GDELT republishes. They are not a CryptoPredict X or CryptoPulse credential, and the new project needs none of them. This needs ChatGPT's agreement before it replaces UNRESOLVED.
- **Unchanged:** keep `research/archive/` excluded from any snapshot import. Do not contact the third party.

## 4. Limits (NOT TESTED)

- Only the gitleaks default rules were used.
- PNG zTXt/iTXt chunks were not decompressed. MP4 content was not decoded. Text drawn in images was not read: 2 of 557 PNGs were checked by eye.
- Stores outside the repository were not scanned: CI artefacts, GitHub Actions logs, release assets, deployed Worker secrets.
- CI does not run gitleaks. The results are Claude-run, reproducible with `tools/run_scan.sh` from the retained refs lists.
- Re-run the scan at the import commit before any snapshot import.

## 5. Status

**Repository history: no confirmed project credential.** Coverage is now all non-merge commits (Pass A), all merge resolutions (Pass B) and all unique binary blobs, raw and decompressed (Pass D). Findings 8 and 10 are proposed as third-party public URL parameters, pending ChatGPT review. The archive stays excluded. All 28 `v2.csv` rows stay PENDING.

## 6. Evidence (r4)

Folder `scan/evidence/`, and scripts in `scan/tools/`. All findings are redacted (`Secret` = `REDACTED`). No Author, Email, Message, Tags or Match fields are kept.

- `tools/run_scan.sh` and `tools/binblobs.py`: the exact commands for Passes A, B and D, with `set -euo pipefail`, report paths and recorded exit codes.
- `manifest.json` r4:
  - Run record and exit codes (gitleaks 1 = leaks found, 0 = none).
  - Per repository:
    - Mirror fetch times; refs files and commit-list SHA-256 (both re-verified).
    - Categories and excluded SHAs; Pass A scan-set derivation.
    - Pass B merge SHAs.
    - Pass C blobs, now with size and SHA-256.
    - Pass D blob count, types, blob-list SHA-256, scanned-list SHA-256, the bundle analysis, and the Finding 8 cross-reference.
  - SHA-256 of each evidence file.
- **Evidence bundle** `c3-scan-evidence-r4.tar.gz` (331,822 bytes, SHA-256 `2aa39b3d7d713f55c447c91404c4f244b2ed2c913503d3dc0819a95be4f69dd1`), attached to Linear QUI-34. Per repository it holds:
  - `refs.txt` (`git for-each-ref`), `commits.txt`, `merges.txt` and `passA-scan-set.txt`.
  - `binblobs.tsv`: blob, size, SHA-256 and first path of every binary blob.
  - The Pass D trace logs, which list every scanned path.
  - Redacted findings for every pass.
  - It also holds `SHA256SUMS`. To reproduce, fetch the SHAs in `refs.txt` from the source repository and run `tools/run_scan.sh`.
- `<repo>-passA.log`, `<repo>-passB.log`: r4 console output (ANSI codes removed).
- `<repo>-passA.findings.json`: the 23 Pass A findings, identical in r3 and r4.
- `PulseWorkerV2-passD-decomp.findings.csv`: 126 Pass D findings, grouped by inner file and parameter (60 rows).
- The r3 Pass C files are kept unchanged. The Pass D trace logs are in the bundle; the manifest records the SHA-256 of each scanned-path list.
