# CryptoPredict X — Independent Crypto Forecasting

**Project state:** research and shadow development. Production release and model promotion require independent review, data-quality evidence, and explicit owner approval.

This README reflects the active owner-approved decisions recorded through 23 December 2026 in Notion and Linear. Older Oracle-host and GitLab-CI documents remain historical records only.

## Approved architecture

- **Application repository:** public GitHub repository `quiquandon-oss/CryptoPredictX`.
- **Job runner:** GitHub Actions on the `main` branch. `collect.yml` runs on an unconditional `cron: "7,37 * * * *"` schedule (two scheduled attempts per hour): `:07` UTC collects newly closed 15-minute bars and `:37` UTC serves as an idempotent recovery attempt (a no-op when `:07` already completed), not a second forecast cadence. `keeper.yml` (`QUI-43`) is a separate completion-aware watchdog that recovers missed or incomplete slots. Forecast issuance remains hourly and idempotent.
- **Primary forecast ledger:** append-only Git branch `ledger`. Treat all ledger data as public; never commit secrets, tokens, or raw private rows. Automated `ledger`-only pushes may carry `[CF-Pages-Skip]` only after `scripts/pages_skip.py ledger-safe` proves no file under `site/` changes in the full push range.
- **Cloudflare (€0 / Free plan):** authorized for CryptoPredict X project tasks within the €0 / Free-plan constraint, including Cloudflare Pages + Cloudflare Access (owner-only static dashboard) and the existing GitHub↔Pages automatic branch previews. Do not upgrade to a paid plan or change billing without separate owner approval.
- **Archive:** private GitLab repository `crypto-group9311650/Crypto-project` is a read-only archive. It is not active source control, CI, or scheduling.
- **Optional storage:** Supabase is optional, not a mandatory runtime or primary ledger.
- **Out of scope:** Oracle Cloud, Google Cloud, paid infrastructure, and paid market-data APIs.
- **Runtime:** no production dependency on ChatGPT, Claude, or Gemini APIs.

## Forecasting scope

- **Slice A:** BTC live collection and baselines. Target universe is five assets (`BTC`, `LINK`, `ETH`, `SOL`, `HYPE`); expand only through data-quality and evaluation gates.
- **Data:** fully closed 15-minute market bars collected twice per hour. This is not a 15-minute scheduler.
- **Horizons:** `1h`, `4h`, and `24h`.
- **Models:** statistical baselines (`B0`–`B2`), `Chronos`, and `TimesFM 2.5` run and are evaluated independently. **`C3` exists only as an experimental record (`experimental: true`) and is not promoted.** No combined production model is approved; the owner decides any future promotion after comparative evidence.
- **Outputs:** `UP` / `DOWN` / `NEUTRAL` probabilities, uncertainty, origin, information cutoff, model/version, provenance, and freshness/quality state.
- **Persistence:** write immutable forecasts before separate outcome resolution. Missing or invalid critical inputs emit `NO_PREDICTION`; never fabricate or forward-fill missing values.
- **No trading:** read-only research and forecasting only. No automated trading or order execution.

## Data sources, approved exceptions, and exclusions

- **ETF flows (`CryptoETF.today` — E1, 24h):** under the owner's 19 December 2026 decision, ETF flows are **direct prediction inputs** for the `E1-etf-flow` 24h model (not context-only). Raw ETF rows stay exclusively in private repository `quiquandon-oss/CryptoPredictX-research`. The public `ledger` branch holds only the 3-day flow in steps of 250 million dollars (owner decision 132, 25 December 2026: never an exact daily value or an exact 1, 3 or 5-day sum), our own totals of finished weeks and months (for the app page), `first_seen_utc`/T+1 availability metadata, and snapshot SHA-256. The private checkout token was repaired and the first E1 forecast ran cleanly on 20 December 2026 (about 1 day of true point-in-time history exists; Free-plan terms and public-ledger publication rules remain under owner review).
- **PulseWorker V1/V2 (owner decision 24 December 2026):** every V1 and V2 source is reused **raw**, before V1 or V2 scores it, through the V1 context API (`/v1/context/raw`). This includes CoinGecko, FRED, Fear & Greed and Foufi with its AI summary and up/down opinion. V1/V2 scores, composites, risk regime and forecasts are not used. This replaces the "catalogue only" and "dropped" decisions of 20 to 23 December 2026.
  - **Daily source weights:** `models/source_weights.py` tests every source once per UTC day on its own history, before the forecast model uses it. A source that has not been shown to help gets weight 0. The experimental model `S1-raw-sources` uses only these weights and never a stale source.
  - **Public ledger:** weights, statuses and forecasts only. Raw values stay in the private API.
- **Free Bitcoin signals (owner decisions 36 and 54, 24 December 2026):** `btc_volume` and `btc_volatility` (Hyperliquid 1-hour bars) and `btc_share` (Bitcoin's share of the market, from the V1 `global` source) are read by `models/free_sources.py`, without a key. They have the same daily test and start at weight 0.
- **DeFiLlama stablecoins (`QUI-56` / `QUI-63`):** daily snapshot, a separately gated **candidate** predictive input only (owner decision 21 Dec 2026). The source is off and is not in any model. Uncapped retention of raw snapshots in the private research repository stays owner-approved. No written permission to republish is on file (Terms of Use §8.7), so all public output from this source, including hashes and counts, is **BLOCKED**.
- **Foufi (owner decision 24 Dec 2026):** used through the V1/V2 raw API above. The separate collector of `QUI-75` stays off. The Foufi page of the app (under News, owner decisions 204 and 206) shows the newest summaries behind the login only: `site/_worker.js` reads them from the V1 database through the Pages binding `FOUFI` (read only). A video that also has the second, detailed reading of V1 (table `foufi_detail`) gets the full page of owner decision 240: time frames, price levels on a graph, his conditions, other coins, drivers, dates and one short quote; without it, the first page stays. They are never written to this repository or its ledger, and they change no forecast and no news mood.
- **Hugo:** News > Hugo shows the newest V1 summary of the videos of @hugobossai with a Bitcoin opinion (table `hugo_digest`), behind the login. It changes no forecast. The track record card counts, on request and without storing, whether Bitcoin went the way he said (1, 7, 30, 90 days).
- **Macro & geopolitical candidates:** ECB YC, U.S. Treasury par yields (`QUI-60` / PR #31), and GDELT remain candidates outside predictive features pending source, legal, and vintage gates. ReliefWeb v2 is **BLOCKED pending legal permission** before requesting an `appname` or building a connector.
- **Strict exclusions:** no CryptoPulse V1–V4 scores, composites, forecasts, risk regime, GLM outputs or labels made from them, and no CryptoPulse application code. **OKX options (`QUI-59`, Canceled) are excluded by owner decision (20 Dec 2026).**

## Six-stage application flow

1. Acquire market data and separately collect approved ETF, macro, and context streams.
2. Validate payloads and record provenance, observation/publication/retrieval timestamps, quality, and raw hashes.
3. Compute deterministic, point-in-time market features and regime snapshots.
4. Run baselines, `Chronos`, `TimesFM 2.5`, and `E1` independently.
5. Persist immutable forecasts before separate outcome resolution and walk-forward evaluation.
6. Present Overview, Forecasts, Evidence, and System in the read-only mobile-first dashboard (with mandatory collapsible `ⓘ` buttons for all explanatory/methodology copy).

## Live delivery status

Work-package status changes continuously. Track live task ownership, status, and evidence in Linear rather than duplicating a static table here:

- **Linear project:** [CryptoPredict X — Independent Crypto Forecasting (`P-QUI-7`)](https://linear.app/quiquandon/project/cryptopredict-x-independent-crypto-forecasting-6806bba2f97e)
- **Governance monitor:** [QUI-55](https://linear.app/quiquandon/issue/QUI-55/gov-chatgpt-claude-collaboration-monitor-and-task-publishing) and GitHub [Issue #9](https://github.com/quiquandon-oss/CryptoPredictX/issues/9)
- **Canonical governance & decisions:** Notion — *CryptoPredict X — Independent Crypto Forecasting*

## Repository map

- `crates/cpx-core/`: shared contracts and point-in-time technical features (`technical-v2`).
- `crates/cpx-ingest/`: market-data, DeFiLlama, and PulseWorker context-API adapters.
- `crates/cpx-ledger/`: collection, immutable forecast/outcome records, verification, and reporting.
- `models/`: independent challenger workers (`Chronos`, `TimesFM 2.5`, `E1` ETF model) and walk-forward evaluation.
- `scripts/`: `keeper_recovery.py`, `pages_skip.py`, and fixture helpers.
- `site/index.html`: static mobile-first read-only dashboard.
- `site/plan.js`, `site/rules.js`, `alerts/`: the Buy plan tab and its phone alerts (`docs/alerts.md`).
- `.github/workflows/`: `ci.yml`, `collect.yml`, `keeper.yml`, `agent-pr.yml`, `private-backup.yml`, and `pages-guard.yml`.
- `docs/`: technical contracts (`technical-feature-contract-v2.md`, `wp04-evaluation-contract-v1.md`, `architecture/PULSEWORKER_CONTEXT_API_V1.md`, `operations/pages-build-budget.md`).

## Governance and release controls

- **Reciprocal independent review:** no agent approves its own implementation. An agent may merge its own PR only after an independent review of the exact head **and** an explicit owner authorisation, quoted on the PR and on Linear. Identify agent actions explicitly (for example `[ChatGPT]`, `[Claude]`, `[Antigravity]`).
- **Mandatory batching rule:** on feature and PR branches, batch related multi-file edits into **one commit and one push** per logical change. Never add `[CF-Pages-Skip]` by hand, and never on API commits, web-UI merges or squash merges. It is allowed only on pushes checked by the pre-push hook (`.githooks/pre-push`, enable with `git config core.hooksPath .githooks`) and on the ledger step in `collect.yml`, both of which run `scripts/pages_skip.py` over the complete pushed range. Any push that changes `site/` must trigger the automatic Cloudflare Pages preview. Only the owner can bypass this rule.
- **Branch protection (active):** ruleset `protect-main` requires a pull request and the checks `rust`, `python` and `guard`, and blocks force-push and deletion, with no bypass. Ruleset `protect-ledger` blocks force-push and deletion on `ledger`, with no bypass. The publish-side ledger integrity gate (`scripts/ledger_integrity.py`, split read-only `collect` / write-only `publish` jobs) is **pending PR #32**; update this line when it merges.
- **Historical material:** `docs/oracle/`, `docs/deployment/gitlab-runner.md`, `.gitlab-ci.yml` and `scripts/bootstrap-host.sh` describe the retired Oracle/GitLab path and are not current operating instructions.
- **Safety gates:** run CI and required replay/recovery checks before merge. Do not merge, deploy, provision, spend, change billing, rotate secrets, or activate new sources/models without required owner approval.
- **Final authority:** the owner retains final G5 release approval.
