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

## Where the skip marker is allowed (QUI-67, enforced paths only)
Automatic previews stay enabled for all non-production branches. Cloudflare evaluates the head commit message at push
time, so a wrongly marked push loses its preview before anything in this repository can react: **prevention has to
happen before the push, and anything that cannot be checked before the push must stay unmarked.**

| Path | Marker | Why |
|---|---|---|
| Automated ledger push in `collect.yml` | only after `pages_skip.py ledger-safe` passes against the **actual remote `ledger` SHA**: every commit in `remote..HEAD`, merges against every parent, the net diff and the staged paths must have no `site/` path, and the remote base must be reachable and an ancestor of HEAD. Any failure or doubt: the data is committed **without** the marker, with a workflow warning | the `ledger` branch holds data only; the check makes that a per-push assertion over the whole range, not a snapshot (`pages-guard.yml` and the hook both skip `ledger`, so this is the only control on that path) |
| `git push` with the repository pre-push hook enabled | allowed | the hook **refuses the push** if the head commit starts with the marker while **any commit in the pushed range** changes `site/` (merges against every parent, plus the net diff; a range that cannot be inspected counts as a violation) |
| API commits (one file per call), web-UI merges and squash merges, pushes without the hook | **not allowed** | nothing checks the range first; their previews are built |

Enable the hook once per clone: `git config core.hooksPath .githooks`. Helper for pushes made with the hook:
`python3 scripts/pages_skip.py ensure [--apply]` adds the marker to the head commit when no commit in the range changes
`site/`, and strips it when one does (without `--apply` it only reports).

`pages-guard.yml` (read-only, builds nothing, ignores `ledger`) is a **detector only**: if it fails, the preview was
already skipped and the guard cannot restore it. Fix by re-pushing the head commit without the marker
(`python3 scripts/pages_skip.py ensure --apply --base <the push's "before" sha>`, then `git push --force-with-lease`
on your own branch).

## What this does and does not save (20 Dec 2026)
About 23 hours: 179 builds (GitHub check runs, not a dashboard export): 135 branch previews, 28 ledger, 16 `main`; only
7 touched `site/`. By branch prefix, `chatgpt/*` branches had 63 builds, `claude/*` 18, other branches 54 (author not
recorded), `main` merges 16. One branch alone produced 49 builds, mostly one-file-per-commit API writes seconds
apart.
- **Saved by the enforced paths:** the ledger share (28) plus pushes made with the hook. Pushes through the API or the
  web UI keep building, so the reduction from marking is **limited**; it does not by itself reach the 450 per month
  target.
- **Not a suppression and therefore not restricted:** fewer, larger pushes. Writing many files in one commit and
  pushing once per logical change turns N builds into 1 without hiding any preview. This is the largest remaining
  lever for the API-commit bursts.
- Any further reduction that needs a preview-policy or dashboard change is for the owner to decide separately.

## Re-measurement of 22 Dec 2026 (estimate, not a dashboard count)
The agents cannot read Pages deployments (no token permission), and GitHub holds no deployment records for this
repository. `scripts/pages_push_budget.py` therefore estimates builds from GitHub push events. Calibration: in the
PR #33 window the events feed held about 112 pushes where the dashboard listed 197 deployments, so builds are about
1.8 times feed pushes (`--factor`, range 1.6 to 2.0). Replace the factor with a real dashboard count when one exists.

Non-ledger pushes in the feed (UTC): 19 Dec 81, 20 Dec 39, 21 Dec 4, 22 Dec to 10:37Z 5. The 171 non-ledger records
of the PR #33 baseline came from the 19-20 Dec burst of stacked branches. The projection depends strongly on the
window: from 21 Dec onward it is about 210 to 430 builds per 30 days; a rolling 48 hours that still contains part of
the 20 Dec burst projects about 945. The risk is bursts, not the steady rate. One day like 19 Dec (about 145 builds)
uses about 29% of the month.

The 171 (PR #33 measurement) and 177 (owner estimate) counts are **not reconciled by agents**; a firm answer needs the
dashboard deployment list for both windows (owner-read).

The projection divides by the time the feed covers (oldest to newest event of any type), not by the time between the first
and last push: a quiet stretch with only comments is real coverage with no builds. With fewer than two valid timestamps
there is no projection.

Run it: `gh api -X GET "repos/OWNER/REPO/events?per_page=100&page=N"` for N = 1..3 into files, then
`python3 scripts/pages_push_budget.py ev1.json ev2.json ev3.json`.

Zero-cost levers that remain, in order: one logical change per push; the enforced skip paths above; deleting stale
merged branches (owner action: agents cannot delete branches through the session proxy; the GitHub repository setting
"Automatically delete head branches" prevents new ones). Dashboard-side options (build watch paths `site/*`, or
deploying `site/` with GitHub Actions and Direct Upload) change Cloudflare or preview behaviour and stay owner
decisions.

## Measured 23 Dec 2026 (Cloudflare Pages deployment records, read-only)
Source: the Pages API for project `cryptopredictx`, all 402 records, 19 Dec 09:02Z to 23 Dec 06:28Z.
"Built" means `is_skipped=false`; it includes failed and canceled builds.

| Window | Records | Built | Skipped | Ledger records | Non-ledger records |
|---|---|---|---|---|---|
| 19 Dec 09:02Z to 20 Dec 10:34Z (PR #33 baseline) | 197 | 194 | 3 | 26 | 171 |
| 19 Dec (from 09:02Z) | 156 | 153 | 3 | 13 | 143 |
| 20 Dec | 122 | 88 | 34 | 28 | 94 |
| 21 Dec | 50 | 22 | 28 | 28 | 22 |
| 22 Dec | 60 | 27 | 33 | 28 | 32 |
| 23 Dec (to 06:28Z) | 14 | 3 | 11 | 8 | 6 |
| All | 402 | 293 | 109 | 105 | 297 |

- The **171** baseline is confirmed: 197 records = 16 production + 181 preview; 26 `ledger`; 171 others.
- The **177** owner figure matches none of the windows above. It stays unexplained.
- Since 21 Dec, no ledger record was built. There were 52 non-ledger builds in about 2.27 days, about
  **23 a day or 690 per 30 days**. This is **over** the 450 target and the documented 500 Free-plan figure.
  It is a short window that includes active development, so it is not a forecast.
- **The push-event estimator under-counts.** For 19 Dec 11:45Z to 23 Dec 06:30Z the GitHub events feed held 98
  non-ledger pushes; Pages built 264 non-ledger deployments (ratio 2.7, not 1.8). Since 21 Dec the gap is larger.
  Do not use `scripts/pages_push_budget.py` to say that the project is within budget. Use the Pages API.

## Still not decided here
Any change to preview policy or to Cloudflare dashboard settings (branch control, build watch paths). Not proposed by
this note; it needs a separate owner decision and review.

## Monitoring
Count `Cloudflare Pages` checks on recent commits, or read the project's deployment list in the dashboard, and
investigate if builds in a day approach the budget (450 per month is about 15 per day).
