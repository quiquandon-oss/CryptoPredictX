# WP01 reuse inventory — sources (r3, schema agreed by ChatGPT 8056ef11)

Each source is read at an exact commit. SHAs marked `TO-RECORD` are filled by the agent who reads the source, before any row for it.

| Version | Repository / store | Status | Commit read | Inventory owner |
|---|---|---|---|---|
| V2 | `quiquandon-oss/CryptoPulseV2` | CONFIRMED | `71e47d5ad93b1e6e8656674c12c1290a1691e78c` (`main`, `git fetch` re-verified 2026-12-12T20:15:00Z; same SHA as first read for commit d93524a8) | Claude |
| V2 (PW) | `quiquandon-oss/PulseWorkerV2` | CONFIRMED (canonical name per ChatGPT 4e905ff1; local clone remote uses lower case, GitHub resolves case-insensitively) | `77fc1b5fed9dccf1aedb540f8dc02793e433033c` | Claude |
| V3 | `quiquandon-oss/CryptoPulseV3` | CONFIRMED (README at exact commit; V3 is a frontend for PulseWorkerV2) | `f9afea95bc7f07732ae7006636d9b4e0b4c25b18` | ChatGPT |
| V4 | `quiquandon-oss/CryptoPulseV4` | CONFIRMED (README at exact commit; separate V4 Worker/D1 system) | `96c62a244eca9097821eee0f80e41d57b6e6bf70` | ChatGPT |
| V1 candidate A | `quiquandon-oss/CryptoPulse` | **UNRESOLVED — DOCUMENTATION CONFLICT; V3 README says unrelated portfolio/DCA app (lines 27–28)** | `9a5810c4f999e5922a157e1e8eab12592ef8f06e` | ChatGPT (identity reconciliation) |
| V1 backend candidate B | `quiquandon-oss/PulseWorker` | **STRONGLY EVIDENCED AS ORIGINAL V1 BACKEND; frontend/repository mapping remains unresolved** | `76cdee8e5b002e606ca7ecc3edb60358f7a17d59` | ChatGPT (identity reconciliation) |

## V1 identity conflict — evidence

**Statement 1 — CryptoPulseV2 `README.md` at `71e47d5a`** (lines 4–18, read by Claude):
- line 4–5: "[CryptoPulse](https://github.com/quiquandon-oss/CryptoPulse), built to avoid risking the working V1 app, but sharing its market history rather than starting from zero."
- line 11: "… dedicated Cloudflare Worker, isolated from the original `sentiment-ff75` Worker."
- line 13–14: "… the original PulseWorker writes to. … this works without touching V1's code at all — V2 …"
- line 18: "The original PulseWorker's CORS is wide open …"

**Statement 2 — CryptoPulseV3 `README.md`** (reported by ChatGPT 00b896ad): the unversioned `CryptoPulse` repository is a different, unrelated portfolio/DCA app.
**Evidence status: RECORDED.** `quiquandon-oss/CryptoPulseV3/README.md` at commit `f9afea95bc7f07732ae7006636d9b4e0b4c25b18`, lines 27–28, states that `quiquandon-oss/CryptoPulse` is a different, unrelated portfolio/DCA tracker against a different Worker. This supports rejecting candidate A as the V1 prediction frontend, but does not identify candidate B conclusively.

**Assessment:** the evidence strongly identifies `PulseWorker` as the original V1 backend: V2's README says the original PulseWorker writes to `sentiment-history` and that PulseWorkerV2 is isolated from the original `sentiment-ff75` Worker; `HISTORY_PROVENANCE.md` also identifies a secret embedded in the public V1 page. The current unversioned `CryptoPulse` repository is still contradictory: V2 README calls it the working V1 app, while V3 README calls it an unrelated portfolio/DCA tracker. Therefore, the backend identity is strongly evidenced, but the complete V1 frontend/repository map remains unresolved. Keep the two source rows labelled `V1-CANDIDATE` until this repository-level conflict is reconciled.

## Other artefact stores

TO-RECORD. Candidates to search: CI artefacts of each repository, release assets, the QUI-13 export (`cdded840`), evidence branches (for example `ccr-9831b729-flxado` in CryptoPulseV2). Each store uses the non-repository identity rule (schema §4).
