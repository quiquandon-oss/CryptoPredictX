# WP01 reuse inventory — sources (r3, schema agreed by ChatGPT 8056ef11)

Each source is read at an exact commit. SHAs marked `TO-RECORD` are filled by the agent who reads the source, before any row for it.

| Version | Repository / store | Status | Commit read | Inventory owner |
|---|---|---|---|---|
| V2 | `quiquandon-oss/CryptoPulseV2` | CONFIRMED | `71e47d5ad93b1e6e8656674c12c1290a1691e78c` (`main`, `git fetch` re-verified 2026-12-12T20:15:00Z; same SHA as first read for commit d93524a8) | Claude |
| V2 (PW) | `quiquandon-oss/PulseWorkerV2` | CONFIRMED (canonical name per ChatGPT 4e905ff1; local clone remote uses lower case, GitHub resolves case-insensitively) | `77fc1b5fed9dccf1aedb540f8dc02793e433033c` | Claude |
| V3 | `quiquandon-oss/CryptoPulseV3` | CONFIRMED (README at exact commit; V3 is a frontend for PulseWorkerV2) | `f9afea95bc7f07732ae7006636d9b4e0b4c25b18` | ChatGPT |
| V4 | `quiquandon-oss/CryptoPulseV4` | CONFIRMED (README at exact commit; separate V4 Worker/D1 system) | `96c62a244eca9097821eee0f80e41d57b6e6bf70` | ChatGPT |
| V1 (frontend) | `quiquandon-oss/CryptoPulse` | **OWNER-CONFIRMED V1 COMPONENT; current snapshot needs file-level reconciliation** | `9a5810c4f999e5922a157e1e8eab12592ef8f06e` | ChatGPT |
| V1 (backend) | `quiquandon-oss/PulseWorker` | **OWNER-CONFIRMED V1 COMPONENT; original backend strongly evidenced** | `76cdee8e5b002e606ca7ecc3edb60358f7a17d59` | ChatGPT |

## V1 identity — owner decision and evidence

**Owner decision Q7 — 13 Dec 2026:** V1 consists of both `quiquandon-oss/CryptoPulse` and `quiquandon-oss/PulseWorker`; one version was split across two repositories. This resolves the repository-level identity question. The two exact source commits are recorded above.

**Evidence that still requires reconciliation at file level:**

- CryptoPulseV2 README at `71e47d5ad93b1e6e8656674c12c1290a1691e78c`, lines 4–18, links `quiquandon-oss/CryptoPulse` as the working V1 app and distinguishes the original `sentiment-ff75` Worker.
- CryptoPulseV3 README at `f9afea95bc7f07732ae7006636d9b4e0b4c25b18`, lines 27–28, describes the unversioned `CryptoPulse` repository as a different, unrelated portfolio/DCA tracker against a different Worker.
- The current `CryptoPulse/index.html` snapshot was inspected and presents a portfolio/DCA interface. This does not overturn the owner's repository-level V1 identity decision. It means the historical V1 frontend files, routes, or version history still need to be identified.
- V2 README identifies the original `PulseWorker` as the writer to `sentiment-history` and distinguishes it from `PulseWorkerV2`. `HISTORY_PROVENANCE.md` also references the public V1 page and an embedded app secret. Do not copy secret values.

**G1 treatment:** keep both V1 repositories in the inventory. Classify the current CryptoPulse frontend snapshot as REFERENCE ONLY pending file-level reconciliation, not as a rejected V1 repository. Classify the PulseWorker backend as REFERENCE ONLY because its Cloudflare Worker/D1 runtime does not directly fit the Rust/PostgreSQL target. No code is approved for import by this identity decision.

## Other artefact stores

TO-RECORD. Candidates to search: CI artefacts of each repository, release assets, the QUI-13 export (`cdded840`), evidence branches (for example `ccr-9831b729-flxado` in CryptoPulseV2). Each store uses the non-repository identity rule (schema §4).
