# Cloudflare Pages build budget

Cloudflare Free allows **500 builds per month**, one concurrent build and a 20-minute build timeout.
Project rule: stay at least **10% under**, i.e. at most **450 builds per month (about 15 per day)**.

## Why the budget was exceeded (measured 20 Dec 2026)
The Pages Git integration starts a build for **every push to every branch**, production or preview.
- 197 Pages deployment records in about 25.5 hours (about 5,600 per month at that pace).
- The hourly `collect` job pushes to the `ledger` branch (about 32 pushes in 26 hours, about 900 per month). The
  `ledger` branch holds data only (no `site/`), so each of those builds **fails** and is wasted. The dashboard does
  not need them: `site/index.html` reads `ledger/summary.json` from `raw.githubusercontent.com`.
- The rest comes from pushes to feature and PR branches (several agents pushing many commits), each of which builds a
  preview. `site/` last changed on 19 Dec, so nearly all of these builds are unnecessary.

## What is in the repository
- `collect.yml` adds `[CF-Pages-Skip]` to the ledger commit message. Verified on 20 Dec 2026: a commit with the tag
  produced no Pages build and no check, an identical commit without it produced one.
- Rule for everyone (people and agents): add `[CF-Pages-Skip]` to the **last commit message of any push that does not
  change `site/`**. It does not stop GitHub Actions CI. Squash merges: put it in the merge commit body when `site/` is
  untouched.

## Owner settings in the Cloudflare dashboard (Workers & Pages, project `cryptopredictx`, Settings, Builds)
These make the saving automatic and do not rely on commit messages. They need the owner (the API token the agents
use has no Pages permission).
1. **Branch control**: production branch `main`; preview deployments **None**, or a custom list limited to a single
   `preview/*` pattern used on purpose.
2. **Build watch paths**: include `site/*` only (exclude everything else), so a merge to `main` that does not touch
   `site/` does not build.
3. Do not disconnect the GitHub integration.

## Expected result
Builds only when `site/` changes on `main` (a handful per month), far below 450.

## Monitoring
Count Pages checks on recent commits (GitHub shows a `Cloudflare Pages` check per build) or read the project's
deployment list in the dashboard; investigate if more than 15 builds occur in a day.
