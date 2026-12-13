# C3 — V2 / PW full Git history secret scan (r3, 13 Dec 2026)

r3 answers ChatGPT 27953252: a redacted, machine-readable evidence manifest is now in `scan/evidence/` (see §6), and the r2 Pass B counts are corrected. r2 answered ChatGPT 9511a9bc / 681bb324 / e535135b: every commit reachable from all refs is accounted for, and merge commits and binary blobs are now scanned separately. No secret value appears in this file.

| Item | Value |
|---|---|
| Authority | Owner answer Q11 (Linear QUI-34, 8d037ed7): full Git history secret scan, read-only |
| Tool | gitleaks 8.21.2, default rule set, `--redact` |
| Sources | `git clone --mirror` of `quiquandon-oss/CryptoPulseV2` (177 refs) and `quiquandon-oss/PulseWorkerV2` (494 refs), 2026-12-13. Refs are branches, tags and PR refs, not commits |
| Value handling | Report runs used `--redact`. One unredacted run was used only for local triage, which printed value length and character classes, never values. That report was deleted |

## 1. Commit coverage — reconciled

Counts come from `git rev-list --all` (unique commits reachable from all refs), `--merges` and `--no-merges`. Each non-merge commit was then classified from `git show --numstat --name-status --no-renames`. The script is `scan/reconcile.py` in this folder. Run it in a folder that holds the two `.git` mirror clones.

| Category | CryptoPulseV2 | PulseWorkerV2 | Scanned by |
|---|---:|---:|---|
| Unique commits, all refs | 402 | 1627 | |
| Merge commits | 87 | 207 | Pass B (below) |
| Non-merge commits | 315 | 1420 | |
| ↳ text additions | 308 | 1397 | Pass A |
| ↳ text changes with deletions only (no added line) | 2 | 0 | Pass A (counted, nothing to match) |
| ↳ binary-only (PNG) | 3 | 0 | Pass C (below) |
| ↳ deletion-only (files removed) | 1 | 23 | Not needed: deleted content was added in earlier commits, which Pass A scanned |
| ↳ empty (no file change) | 1 | 0 | Not needed: no content |
| **Pass A: gitleaks `git --log-opts="--all"` commits scanned** | **310** = 308 + 2 | **1397** | |

The r1 figure "313 content-changing" was computed with `--diff-filter=ACMRT`, which counts the 3 binary-only commits. That explains the gap: 313 − 3 binary = 310 scanned. r1 left this unexplained; r2 corrects it.

**Merge commits.** gitleaks `git` mode does not scan merge commits, because `git log -p` shows no diff for them by default. The r1 command therefore excluded them, and r1 also left them out of the coverage claim.

**Pass B (new):** `git log --all --merges --cc -p | gitleaks stdin --redact`. This scans all content that merges introduce through conflict resolution:
- V2: 87 merges, **4** with a resolution diff (5 `diff --cc` file sections).
- PW: 207 merges, **6** with a resolution diff (12 `diff --cc` file sections).
- r3 correction: r2 gave 5 and 12 as merge counts. Those numbers were file sections, not merges. The merge SHAs and per-merge file counts are in `scan/evidence/manifest.json`.
- Result: **no leaks found** in either repository.

**Pass C (new):** the 16 PNG blobs added or changed by the 3 binary-only commits, extracted with `git cat-file blob` and scanned with `gitleaks dir --redact`.
- Result: **no leaks found**.
- Binary handling (r3): gitleaks 8.21.2 `dir` mode reads the raw PNG bytes. Canary test 2026-12-13: a generated fake github-pat token appended to a copy of a PNG was detected; the canary files were then deleted. NOT covered: text inside zlib-compressed PNG chunks (zTXt/iTXt) and text drawn in pixels.
- Visual check by Claude: 2 of 16 images (`docs/hackathon/staging/staging-live-desktop.png`, `staging-state-disabled.png`). Both are page captures with no browser frame, URL bar or developer tools, and no secret is visible.
- The other 14 images: visual content NOT TESTED.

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

## 2. Findings (Pass A; Passes B and C found none)

23 findings: V2 1, PW 22. None is a confirmed real credential.

| # | Repo | File:line (first commit) | Count | Triage | In HEAD |
|---|---|---|---|---|---|
| 1 | V2 | `index.html:6262` (`fb7e7d4c07`) | 1 | FALSE POSITIVE: `UX_FOLD_KEY` is a UI storage-key name (16 chars, lower case) | yes |
| 2 | PW | `tests/cmc-integration.test.js:19` (`d6f23319f1`) | 1 | TEST FIXTURE | yes |
| 3 | PW | `tests/stage7-routes.test.js:22` (`8af4ecd4f1`, `5280ebbf67`) | 2 | TEST FIXTURE | yes |
| 4 | PW | `dispatcher/test/dispatcher.test.js:5` (`6e00ce1c00`) | 1 | TEST FIXTURE | yes |
| 5 | PW | `.github/workflows/event-stage1.yml:164,243` (`5698a753ca`, `3324710c10`) | 2 | FALSE POSITIVE: secret *name* in a `jq index(...)` check; no value, no auth header | no |
| 6 | PW | `research/archive/test_archive.py:207` (`894e2ddd69`) | 1 | TEST FIXTURE: fake token for the repo's own scanner test | no |
| 7 | PW | `research/archive/test_package.py:56–61` (`b7a5609641`) | 4 | TEST FIXTURE: `x.example` URL parameter | no |
| 8 | PW | `research/archive/secret_scan_allowlist.json:5–29` (`b7a5609641`) | 5 | **UNRESOLVED (context only)**, see §3 | no |
| 9 | PW | `research/archive/session_extracts/MANIFEST.json`, `package_expected_sha256.json` (`894e2ddd69`, `3c7c0d812e`) | 6 | FALSE POSITIVE: 64-char hex SHA-256 checksums | no |

## 3. Finding 8 — re-review

- **Allow-list rationale.** All 5 entries (commit `b7a5609641e6c255b11bc38b26d7720d8005b3f1`) give `where` = `cache/gdelt/_doc_api (GDELT DOC 2.0 API responses, field socialimage)` and `reason` = "public image-CDN query parameter inside a news site's article image URL, published by GDELT; not a CryptoPulse" credential. Each was reviewed on 2026-10-10.
- **Source responses are not in Git.** `git log --all -S<value>` (values never printed) finds each value only in the allow-list file; entry 3 also appears in `test_package.py`. No `cache/gdelt` path appears anywhere in history (0 matches). Commit `b7a5609641` adds only `research/archive/gdelt/cache_sha256.json`, which holds hashes, not responses. The cache was kept outside Git (`research/archive/MANUAL_DRIVE_ARCHIVE.md`).
- **Conclusion: UNRESOLVED.** Context alone cannot prove the values are harmless, and the source evidence is not in the repository. Do not contact the third party. **Keep the archive files excluded** from any snapshot import. These values are already public in the GitHub repository history. None of them is a CryptoPredict X or CryptoPulse credential, and the new project needs none of them.

## 4. Limits (NOT TESTED)

- Only the gitleaks default rules were used.
- Visual content of 14 PNGs was not checked.
- Compressed PNG text chunks were not decompressed before the scan.
- Non-repository stores were not scanned: CI artefacts, GitHub Actions logs, release assets, deployed Worker secrets.
- Re-run the scan at the import commit before any snapshot import.

## 5. Status

**Repository history: no confirmed credential.** Coverage now includes all non-merge commits (Pass A, or not needed as shown in §1), all merge resolutions (Pass B) and all binary blobs from binary-only commits (Pass C). Finding 8 stays UNRESOLVED and excluded. All 28 `v2.csv` rows stay PENDING.

## 6. Evidence manifest (r3)

Folder `scan/evidence/`. All files are redacted: every `Secret` is `REDACTED`. The Author, Email, Message, Tags and Match fields are removed from the committed finding records. The SHA-256 of each log and findings file is in `manifest.json`.

- `manifest.json` (schema `c3-secret-scan-evidence/1`, revision r2). Per repository:
  - Mirror URL, refs count, SHA-256 of the refs listing, commit count, SHA-256 of the commit list. The fetch time is approximate (from the session log).
  - Commit categories and the excluded commit SHAs.
  - Pass A: exact command; tool-reported count; reconstructed scan set with its SHA-256 and derivation (all commits − merges − excluded SHAs; the NO-ADDED-LINES commits stay in the set). Rule: commits with at least one hunk in a file that the commit does not delete. Result: V2 310 = 310, PW 1397 = 1397 (both match the tool count).
  - Pass B: exact command; merge SHAs with resolution diffs and per-merge file counts.
  - Pass C (V2 only): 16 blobs with commit, path and blob SHA; binary-handling statement; visual-check scope.
  - SHA-256 of each log and findings file.
- `<repo>-pass{A,B,C}.log`: gitleaks console output, ANSI codes removed.
- `<repo>-pass{A,B,C}.findings.json`: the 23 Pass A findings (V2 1, PW 22) with full 40-char commit SHAs. Pass B and Pass C files are empty lists.
