# GitHub Support Purge Request Template — `CryptoPredictX-foufi-private` (TEMPLATE ONLY)

> **DO NOT SUBMIT AUTOMATICALLY.**
> This file is a prepared template for **Olivier Quiquandon** under `QUI-75` (R1 retention/takedown runbook). Complete placeholders and submit manually through GitHub Support only after completing the owner-authorized rewrite and verifying that `FOUFI_ENABLED=false` and the single-writer guard are active.

---

**Subject:** Request to garbage-collect unreachable commits and cached views after repository history rewrite (`quiquandon-oss/CryptoPredictX-foufi-private`)

**Repository:** `https://github.com/quiquandon-oss/CryptoPredictX-foufi-private` (private, owner-only)

**Request summary:**
We performed an authorized history rewrite on the private repository above to remove specific records under our 180-day retention and takedown policy (R1). All affected branches and tags have been rewritten and force-pushed, and automated collection is disabled (`FOUFI_ENABLED=false`) with no active writers.

Please purge cached views and run server-side garbage collection for the following unreachable pre-rewrite commits/objects:

- **Affected refs rewritten:** `<list branches and tags, e.g., main>`
- **Pre-rewrite commit SHA(s):** `<before-sha-1>, ...`
- **Post-rewrite commit SHA(s):** `<after-sha-1>, ...`
- **Date/time (UTC) of force-push:** `<YYYY-MM-DDTHH:MM:SSZ>`
- **Associated pull requests/cached views (if any):** `<PR numbers or "none">`

**Confirmations:**
- Repository is private and owner-only.
- The writer workflow/kill-switch is disabled (`FOUFI_ENABLED=false`) and no concurrent writer is active.
- Local backups/copies containing the removed records have been expired/deleted per R1.
- Please do **not** delete the repository or modify the rewritten current refs.

Thank you,
`<owner name>`
