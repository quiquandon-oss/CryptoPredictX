# C3 — V2 / PW full Git history secret scan (13 Dec 2026)

| Item | Value |
|---|---|
| Authority | Owner answer Q11 (Linear QUI-34, 8d037ed7): full Git history secret scan, read-only |
| Tool | gitleaks 8.21.2, default rule set, `gitleaks git <mirror> --log-opts="--all" --redact` |
| Sources | `git clone --mirror` of `quiquandon-oss/CryptoPulseV2` (177 refs, 402 commits) and `quiquandon-oss/PulseWorkerV2` (494 refs, 1627 commits), 2026-12-13 |
| Coverage | All refs, including PR refs. Commits scanned: V2 310, PW 1397. Content-changing non-merge commits: V2 313, PW 1397. Merge commits (V2 87, PW 207) are not scanned by gitleaks. The 3-commit gap in V2 is not explained yet (probably binary-only changes) |
| Value handling | Report run with `--redact`. A second, unredacted run was used only for local triage, which printed value length and character classes but never the value. That report was deleted after triage. No secret value is recorded here, on Linear, or in chat |

## Result

**No real credential found.** 23 findings (V2 1, PW 22), all triaged as non-credentials.

| # | Repo | File:line (first commit) | Count | Triage | In HEAD |
|---|---|---|---|---|---|
| 1 | V2 | `index.html:6262` (`fb7e7d4c07`) | 1 | FALSE POSITIVE: `UX_FOLD_KEY` is a UI storage-key name (16 chars, lower case) | yes |
| 2 | PW | `tests/cmc-integration.test.js:19` (`d6f23319f1`) | 1 | TEST FIXTURE: test file; value contains test markers | yes |
| 3 | PW | `tests/stage7-routes.test.js:22` (`8af4ecd4f1`, `5280ebbf67`) | 2 | TEST FIXTURE: test file constant | yes |
| 4 | PW | `dispatcher/test/dispatcher.test.js:5` (`6e00ce1c00`) | 1 | TEST FIXTURE: test file; value contains test markers | yes |
| 5 | PW | `.github/workflows/event-stage1.yml:164,243` (`5698a753ca`, `3324710c10`) | 2 | FALSE POSITIVE: the match is a secret *name* checked with `jq index(...)`; no value or auth header | no |
| 6 | PW | `research/archive/test_archive.py:207` (`894e2ddd69`) | 1 | TEST FIXTURE: writes a fake token to test the repo's own scanner | no |
| 7 | PW | `research/archive/test_package.py:56–61` (`b7a5609641`) | 4 | TEST FIXTURE: `x.example` URL parameter for the repo's own allow-list test | no |
| 8 | PW | `research/archive/secret_scan_allowlist.json:5–29` (`b7a5609641`) | 5 | LOW / PLAUSIBLE NON-CREDENTIAL: `api_key=` parameters inside third-party public image URLs, already reviewed and allow-listed by the repo's archive scanner. Not project credentials. Removed from HEAD | no |
| 9 | PW | `research/archive/session_extracts/MANIFEST.json`, `package_expected_sha256.json` (`894e2ddd69`, `3c7c0d812e`) | 6 | FALSE POSITIVE: 64-char hex SHA-256 checksums | no |

## Limits

- One tool and one rule set. Custom or provider-specific formats outside the gitleaks defaults are NOT TESTED.
- Merge commits are not scanned.
- Non-repository stores (CI artefacts, release assets, GitHub Actions logs, deployed Worker secrets) are NOT TESTED.
- Finding 8 rests on context, not on contact with the third-party service. Do not import those archive files without re-review.

## Effect on `v2.csv`

`security_notes` on all 28 rows now cite this scan in place of "history not scanned". Before any snapshot import, re-run the scan at the import commit.
