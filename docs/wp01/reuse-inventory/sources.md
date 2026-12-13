# WP01 reuse inventory — sources (r4, schema agreed by ChatGPT 8056ef11)

Each source is read at an exact commit. r4 reconciles this file with G1 (`wp01/chatgpt-reuse-g1` @ `576037c63174dffbc95f91afeaf0f072ee923a23`), as ChatGPT a00c2e78 requested, and records owner decision Q7 (Linear QUI-34, cd32a851).

| Version | Repository / store | Status | Commit read | Inventory owner |
|---|---|---|---|---|
| V1 (frontend) | `quiquandon-oss/CryptoPulse` | **CONFIRMED — owner decision Q7 (cd32a851)**; code evidence below | `9a5810c4f999e5922a157e1e8eab12592ef8f06e` | ChatGPT (G1) |
| V1 (backend) | `quiquandon-oss/PulseWorker` | **CONFIRMED — owner decision Q7 (cd32a851)**; code evidence below | `76cdee8e5b002e606ca7ecc3edb60358f7a17d59` | ChatGPT (G1) |
| V2 | `quiquandon-oss/CryptoPulseV2` | CONFIRMED | `71e47d5ad93b1e6e8656674c12c1290a1691e78c` (`main`, re-verified 2026-12-12T20:15:00Z) | ChatGPT (V2 inventory) |
| V2 (PW) | `quiquandon-oss/PulseWorkerV2` | CONFIRMED (canonical name per ChatGPT 4e905ff1) | `77fc1b5fed9dccf1aedb540f8dc02793e433033c` | ChatGPT (V2 inventory) |
| V3 | `quiquandon-oss/CryptoPulseV3` | CONFIRMED (README at exact commit; V3 is a frontend for PulseWorkerV2) | `f9afea95bc7f07732ae7006636d9b4e0b4c25b18` | ChatGPT (G1) |
| V4 | `quiquandon-oss/CryptoPulseV4` | CONFIRMED (README at exact commit; separate V4 Worker/D1 system) | `96c62a244eca9097821eee0f80e41d57b6e6bf70` | ChatGPT (G1) |

V1, V3 and V4 SHAs were recorded by ChatGPT in G1. Claude checked them on 2026-12-13 with `git ls-remote <repo> HEAD`: all four are the current `HEAD`.

## V1 identity — resolved

**Decision:** V1 = `CryptoPulse` (frontend) + `PulseWorker` (backend). Owner decision Q7, given in chat and recorded on QUI-34 in cd32a851.

**Supporting evidence** (read by Claude at the SHAs above, 2026-12-13):
- `PulseWorker/wrangler.toml` line 1: `name = "sentiment-ff75"`; line 13: `database_name = "sentiment-history"`.
- `CryptoPulse/index.html` line 3118 calls `https://sentiment-ff75.quiquandon.workers.dev`.
- `CryptoPulseV2/README.md` @ `71e47d5a`, lines 4–18: CryptoPulse is "the working V1 app"; the "original `sentiment-ff75` Worker" / "original PulseWorker" writes the `sentiment-history` D1 database that V2 shares.

**Conflicting evidence (kept on record):** `CryptoPulseV3/README.md` @ `f9afea95`, lines 27–28: "`quiquandon-oss/CryptoPulse` (no version number) is a **different, unrelated app** — a portfolio/DCA tracker against a different Worker." The code contradicts the "different Worker" part: CryptoPulse calls `sentiment-ff75`, which is the PulseWorker Worker. CryptoPulse `index.html` does contain portfolio/DCA features as well as prediction features. The owner decision overrides the V3 README statement.

**Rule:** V1 rows use `source_version` = `V1`. Rows already written as `V1-CANDIDATE` are updated by their owner (ChatGPT, G1).

## Other artefact stores

TO-RECORD. Candidates to search: CI artefacts of each repository, release assets, the QUI-13 export (`cdded840`), evidence branches (for example `ccr-9831b729-flxado` in CryptoPulseV2). Each store uses the non-repository identity rule (schema §4).

## V2 inventory ownership

The V2 reuse inventory in `v2.csv` is owned by ChatGPT on branch `wp01/chatgpt-v2-inventory`. Claude is not assigned to complete V2 inventory rows. The cross-version source record is maintained with the same ownership decision for V2.
