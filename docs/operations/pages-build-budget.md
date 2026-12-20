# Cloudflare Pages build budget

The documented Cloudflare Free limit is **500 builds per month**, with one concurrent build and a 20-minute build
timeout. This account's actual plan has **not** been verified (the agents' API token cannot read billing), so treat
500 as the documented Free-plan figure, not a confirmed entitlement. Project target: stay at least 10% under it,
i.e. at most 450 builds per month.

## What was measured (20 Dec 2026)
Pushes and deployment records are different things; the numbers below are kept apart on purpose.
- **Deployment records** (Pages dashboard listing, read-only, 19 Dec 09:02Z to 20 Dec 10:34Z, about 25.5 hours):
  197 records, of which 181 preview and 16 production. **26** were triggered by the `ledger` branch (about 1 per hour,
  about 734 per month if sustained).
- **Ledger pushes** (git history, a different 26-hour window): about 32 pushes. This is a push count, not a build
  count.
- Cause: the Pages Git integration builds pushes to branches. The hourly `collect` push goes to the data-only
  `ledger` branch (no `site/`), so those builds are wasted. The dashboard does not need them: `site/index.html`
  reads `ledger/summary.json` from `raw.githubusercontent.com`.

## What this change does
`collect.yml` starts the ledger commit message with `[CF-Pages-Skip]`. This applies to the automated ledger push
only. Cloudflare documents the marker as a prefix of the commit message, so the prefix form is used.

Verified on a throwaway branch with empty commits (20 Dec 2026): an untagged commit built (Cloudflare Pages check
`success`); a commit with the marker as a prefix produced no build; so did a marker at the end of the subject and one
in the body only; a second untagged control run afterwards built again, so Pages was responding throughout. GitHub
Actions CI is not affected by the marker.

## What this change does not do
- It removes the measured ledger share (26 of 197 records, about 13% in that window). The other 171 records in the
  window come from branch and PR pushes and `main` merges and are **not** addressed here.
- It changes **no** Cloudflare dashboard setting. **Automatic branch previews stay enabled for all non-production
  branches.** No preview restriction and no build watch paths are proposed or applied by this PR.
- It does not tag, and must not be read as permission to tag, arbitrary pushes. Cloudflare reads the head commit of a
  push, so tagging the last commit of a multi-commit push could hide a needed preview of an earlier `site/` change.

## Open owner decision (separate from this PR)
Whether and how to reduce the remaining preview builds is a policy question for the owner, for example: a rule that
a push is tagged only when no commit in it touches `site/`; or Pages build watch paths limited to `site/*` (a
dashboard change that would need a test that a site-changing PR still gets its preview). Nothing in this note
applies either option.

## Monitoring
Count `Cloudflare Pages` checks on recent commits, or read the project's deployment list in the dashboard, and
investigate if builds in a day approach the budget (450 per month is about 15 per day).
