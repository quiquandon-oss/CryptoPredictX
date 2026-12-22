# GitHub Support Purge Request Template — `CryptoPredictX` public `ledger` branch (TEMPLATE ONLY)

> **DO NOT SUBMIT AUTOMATICALLY.**
> Prepared for **Olivier Quiquandon** under `QUI-63` (owner-approved historical purge of DeFiLlama raw/full normalized data from public `origin/ledger`). Submit manually through GitHub Support **only after** (1) the private/public split PR is merged and verified, (2) the private pre-rewrite `git bundle` backup is verified inside `CryptoPredictX-research`, (3) the bounded `git filter-repo` rewrite has been force-pushed inside the owner-approved window, and (4) `protect-ledger` is re-enabled.

---

**Subject:** Request to garbage-collect unreachable commits and cached views after history rewrite (`quiquandon-oss/CryptoPredictX`, `ledger` branch)

**Repository:** `https://github.com/quiquandon-oss/CryptoPredictX` (public, `ledger` branch only)

**Request summary:**
We completed an authorized history rewrite on the `ledger` branch only to remove historical third-party data files under `context/defillama-stablecoins/` (2 commits, 5 paths, 6 blobs, `920,685` bytes total; `main` and all other branches untouched). The rewritten `ledger` branch has been force-pushed, `protect-ledger` is re-enabled, and the data collector pause/split is in place so removed paths cannot be reintroduced.

Please purge cached views and run server-side garbage collection for the following unreachable pre-rewrite commits/objects:

- **Branch rewritten:** `ledger` only (`main` and all other refs unchanged)
- **Pre-rewrite `ledger` tip SHA:** `<pre-rewrite-sha>` (recorded baseline: `d95e728d21...` — update to exact tip at rewrite time)
- **Post-rewrite `ledger` tip SHA:** `<post-rewrite-sha>`
- **First removed commit SHA:** `adc55d459df45ee73a2039f8f772cd1c532999a4` (and `07419ccd851e9e0fb3d81adc2e8200eb3e6ff672`)
- **Date/time (UTC) of force-push:** `<YYYY-MM-DDTHH:MM:SSZ>`
- **Associated pull requests/cached views (if any):** `<PR numbers or "none">`

**Confirmations:**
- Only `context/defillama-stablecoins/*` was removed from `ledger` history; no other branches or sources were modified.
- Pre-rewrite backup is stored privately and access-controlled in `CryptoPredictX-research`.
- `protect-ledger` ruleset has been restored.
- Please do **not** delete the repository or modify `main` or the rewritten `ledger` tip.

Thank you,
`<owner name>`
