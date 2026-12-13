# Market-data ingestion: Hyperliquid and Kraken adapters (QUI-35, Claude part)

Crate: `crates/cpx-ingest`. Pure parse and request functions, plus one HTTP
transport. No database access. No API key.

## Instrument mapping (resolved from live metadata at each run)

| Asset | Hyperliquid perpetual (`coin`) | Hyperliquid spot (`coin`) | Kraken REST altname |
|---|---|---|---|
| BTC  | `BTC`  | not mapped (only wrapped `UBTC`) | `XBTUSD` |
| LINK | `LINK` | not mapped (no LINK pair; `LINK0` is a different token) | `LINKUSD` |
| ETH  | `ETH`  | not mapped (only wrapped `UETH`) | `ETHUSD` |
| SOL  | `SOL`  | not mapped (only wrapped `USOL`) | `SOLUSD` |
| HYPE | `HYPE` | `@107` (HYPE/USDC, token id `0x0d01dc56dcaaca66ad901c959b4011ec`) | `HYPEUSD`, if `AssetPairs` lists it |

Rules:

- The perpetual must match exactly one listed entry in `meta.universe`. A
  delisted, missing or duplicated entry stops the mapping (fail closed).
- The spot pair is found by exact base and quote token names in `spotMeta`.
  Token references are `index` values. The pair name (`@107`) comes from the
  metadata. It is never built from a ticker.
- Kraken coverage is checked with `AssetPairs`. An asset with no Kraken pair is
  "not covered". It is not replaced by another market.

## Candle rules

- 15-minute bars. `open_time` is the interval start, UTC milliseconds.
- The still-forming bar is removed before storage (`cpx_core::candle`), for
  Hyperliquid (`T` in the future) and for Kraken (the last OHLC row is the
  uncommitted frame and is always removed).
- Prices and volume keep the provider's decimal text for `numeric` storage.
  Exponents, `NaN` and `inf` are rejected.
- A missing interval is a gap. It is never filled. Kraken has no row for an
  interval with no trades.
- Hyperliquid `candleSnapshot` returns at most 5,000 bars (about 52 days).
  Requests are split into windows of 5,000 bars. Older history must come from
  forward archiving (QUI-43) or from Kraken OHLCVT files.

## Evidence

- `cargo test -p cpx-ingest`: unit tests on real Hyperliquid responses recorded
  on 13 Dec 2026 (`tests/fixtures`, trimmed) and on synthetic Kraken responses
  in the documented format.
- `cargo run -p cpx-ingest --example hyperliquid_live_smoke`: manual live check.
  Not run in CI.
