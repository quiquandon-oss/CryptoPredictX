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

## Repository-side rules for the remaining builds (QUI-67)
Automatic previews stay enabled for all non-production branches. The rule below only skips a build when it is
**provable** that the push cannot change the site, and it never relies on the last commit's message alone.

**The rule:** a push may start its head commit with `[CF-Pages-Skip]` only if **no commit in the whole pushed range
changes a file under `site/`** (checked commit by commit, merges against their first parent, plus the net diff).
Cloudflare reads only the head commit of the push, so a marked head commit on a push that also carries a site change
would silently drop that preview.

Tools (all in this repository; rollback = delete them, the marker is otherwise harmless):
- `python3 scripts/pages_skip.py ensure [--apply]` before `git push`: compares the commits you are about to push with
  the remote branch (or the merge-base with `origin/main` for a new branch), adds the marker to the head commit when
  safe, and strips it when the range touches `site/`. Without `--apply` it only reports. It refuses to amend with
  staged changes.
- `python3 scripts/pages_skip.py paths-prefix <paths...>` for **API commits that write files** (one commit per call):
  prints `[CF-Pages-Skip] ` when none of the paths is under `site/`, else nothing. Prefer one batched commit over many
  one-file commits: every pushed head commit is a separate build.
- Squash merges: use `paths-prefix` on the files of the PR (`gh api repos/<owner>/<repo>/pulls/<n>/files`) and put the
  marker at the start of the squash title only when none is under `site/`.
- `pages-guard.yml` runs on every push except to `ledger`. It fails when the head commit starts with the marker but
  the pushed range changes `site/` (a skipped preview that was needed: re-push the head without the marker), and
  prints a notice for non-site pushes that could have carried it. It builds nothing and has read-only permissions.

## What 20 Dec 2026 showed (QUI-67 measurement)
About 23 hours: 179 builds (135 branch previews, 28 ledger, 16 `main`). Only 7 builds were for a commit that touched
`site/`. One branch alone produced 49 builds, mostly one-file-per-commit API writes seconds apart. If every push with
no `site/` change in its whole range were skipped, about 7 builds per day would remain. This estimate rests on GitHub
check runs (the Cloudflare token cannot read Pages deployments), so it can undercount; the dashboard remains the
authority.

## Still not decided here
Any change to preview policy or to Cloudflare dashboard settings (branch control, build watch paths). Not proposed by
this note; it needs a separate owner decision and review.

## Monitoring
Count `Cloudflare Pages` checks on recent commits, or read the project's deployment list in the dashboard, and
investigate if builds in a day approach the budget (450 per month is about 15 per day).
# qui-67 non-site test 1797771056
# qui-67 B-Y
# hook test
