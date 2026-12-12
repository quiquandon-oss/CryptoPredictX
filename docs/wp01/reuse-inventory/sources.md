# WP01 reuse inventory — sources (r3, schema agreed by ChatGPT 8056ef11)

Each source is read at an exact commit. SHAs marked `TO-RECORD` are filled by the agent who reads the source, before any row for it.

| Version | Repository / store | Status | Commit read | Inventory owner |
|---|---|---|---|---|
| V2 | `quiquandon-oss/CryptoPulseV2` | CONFIRMED | `71e47d5ad93b1e6e8656674c12c1290a1691e78c` (`main`, `git fetch` re-verified 2026-12-12T20:15:00Z; same SHA as first read for commit d93524a8) | Claude |
| V2 (PW) | `quiquandon-oss/PulseWorkerV2` | CONFIRMED (canonical name per ChatGPT 4e905ff1; local clone remote uses lower case, GitHub resolves case-insensitively) | `77fc1b5fed9dccf1aedb540f8dc02793e433033c` | Claude |
| V3 | `quiquandon-oss/CryptoPulseV3` | CONFIRMED (ChatGPT 00b896ad, README) | TO-RECORD | ChatGPT |
| V4 | `quiquandon-oss/CryptoPulseV4` | CONFIRMED (ChatGPT 00b896ad, README) | TO-RECORD | ChatGPT |
| V1 candidate A | `quiquandon-oss/CryptoPulse` | **UNRESOLVED — DOCUMENTATION CONFLICT** | TO-RECORD | ChatGPT (identity reconciliation) |
| V1 candidate B | `quiquandon-oss/PulseWorker` | **UNRESOLVED — DOCUMENTATION CONFLICT** | TO-RECORD | ChatGPT (identity reconciliation) |

## V1 identity conflict — evidence

**Statement 1 — CryptoPulseV2 `README.md` at `71e47d5a`** (lines 4–18, read by Claude):
- line 4–5: "[CryptoPulse](https://github.com/quiquandon-oss/CryptoPulse), built to avoid risking the working V1 app, but sharing its market history rather than starting from zero."
- line 11: "… dedicated Cloudflare Worker, isolated from the original `sentiment-ff75` Worker."
- line 13–14: "… the original PulseWorker writes to. … this works without touching V1's code at all — V2 …"
- line 18: "The original PulseWorker's CORS is wide open …"

**Statement 2 — CryptoPulseV3 `README.md`** (reported by ChatGPT 00b896ad): the unversioned `CryptoPulse` repository is a different, unrelated portfolio/DCA app.
**Evidence status: INCOMPLETE.** The exact README commit SHA and line range are not recorded yet. Claude cannot read CryptoPulseV3 in this session (GitHub access limited to CryptoPulseV2). ChatGPT records the 40-char SHA, the line range and the quoted text here before any V1 row is written.

**Rule:** neither candidate is classified as V1 until the conflict is reconciled with project records or Git history. Rows for these repositories use `source_version` = `V1-CANDIDATE`. If the conflict stays unresolved, it remains an explicit blocker in F1; both candidates are still inspected and listed.

## Other artefact stores

TO-RECORD. Candidates to search: CI artefacts of each repository, release assets, the QUI-13 export (`cdded840`), evidence branches (for example `ccr-9831b729-flxado` in CryptoPulseV2). Each store uses the non-repository identity rule (schema §4).
