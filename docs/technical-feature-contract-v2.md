# Technical feature contract v2

Status: implementation contract for WP03 / QUI-36. This feature set uses market OHLCV data only. It does not consume ETF, macroeconomic, geopolitical, CryptoPulse sentiment, GLM, or SoSoValue data.

## Point-in-time rules

- Bar interval: 15 minutes.
- `origin_ms`: close time of the last candle used for the forecast.
- `information_cutoff_ms`: actual information-availability cutoff for the run. It may be later than the origin.
- A candle is eligible only when `open_time_ms + interval_ms <= origin_ms` and `first_seen_ms <= information_cutoff_ms`.
- Unfinished candles are excluded. Late-arriving candles after the information cutoff are excluded.
- Input bars must be ordered, unique and interval-aligned. Every feature window must be contiguous. Gaps are never forward-filled.
- A window that is too short or contains a gap produces `null` for that feature. Missing critical features produce `NO_PREDICTION`.
- The snapshot records the origin, information cutoff, first and last eligible bar, maximum first-seen time, excluded unfinished/late bar counts, feature version, regime version, input snapshot reference/hash and workflow commit.

## Feature definitions

Returns are natural-log returns over the named horizon using 15-minute closes:

| Feature | Definition / lookback |
|---|---|
| `ret_15m`, `ret_1h`, `ret_4h`, `ret_24h` | `ln(close_t / close_(t-n))`, with n = 1, 4, 16, 96 bars |
| `realized_vol_1h`, `realized_vol_4h`, `realized_vol_24h` | Sample standard deviation of 4, 16, 96 contiguous 15-minute log returns |
| `atr_14_pct` | Mean true range over 14 bars, divided by current close |
| `ema_12_gap`, `ema_26_gap` | Current close divided by EMA(12/26), minus 1; EMA warm-up is 5 times its span |
| `ema_12_26_gap` | EMA(12) divided by EMA(26), minus 1 |
| `sma_20_gap`, `sma_50_gap`, `sma_200_gap` | Current close divided by the corresponding simple moving average, minus 1 |
| `macd_pct` | (EMA12 - EMA26) / close; 130-bar contiguous warm-up |
| `macd_signal_pct` | EMA(9) of the last nine MACD values, divided by close |
| `macd_histogram_pct` | (MACD - MACD signal) / close |
| `range_24h_pct` | (maximum high - minimum low) over the last 96 bars, divided by close |
| `breakout_high_24h_pct`, `breakout_low_24h_pct` | Current close relative to the prior 96-bar high/low, excluding the current bar |
| `drawdown_24h_pct`, `drawdown_7d_pct` | Current close relative to the maximum high over 96 / 672 bars, minus 1 |
| `volume_ratio_20` | Current volume divided by the mean volume of the preceding 20 bars |
| `volume_change_1h` | Sum of the most recent four volumes divided by the preceding four-volume sum, minus 1 |
| `volume_zscore_24h` | Current volume z-score against the last 96 volumes |
| `relative_strength_btc_1h/4h/24h` | Asset log return minus aligned BTC log return. BTC relative strength is 0 by definition. |
| `cross_asset_correlation_24h` | Mean Pearson correlation of 96 aligned 15-minute returns against available peer series |
| `market_breadth_24h` | Fraction of aligned peer assets with a positive 24-hour return |

Cross-asset correlation and breadth remain `null` when aligned peer series are not available. No value is fabricated.

## Rule-based regime representation

Regime outputs are derived only from the technical feature set and are labelled `RULE_BASED_UNCALIBRATED`. They are not validated trading probabilities and must not be presented as calibrated confidence.

- Compute `z_4h = ret_4h / (realized_vol_4h * sqrt(16))`.
- Compute `z_24h = ret_24h / (realized_vol_24h * sqrt(96))`.
- Trend score is `clamp(0.6*z_4h + 0.4*z_24h, -5, 5)`.
- Apply softmax to `[score, -score, 0]`. Order: bullish, bearish, sideways.
- The transition score is normalised entropy of the three trend probabilities (0 = concentrated; 1 = diffuse).
- High/low volatility probabilities require a 30-day reference: median of 2,880 rolling 24-hour realised-volatility windows. The reference requires 2,976 contiguous 15-minute bars.
- `p_high = sigmoid((current_24h_vol / median_30d_24h_vol - 1.5) * 2)`; `p_low = 1 - p_high`.

Thresholds and weights are fixed in `technical-regime-v1`; no thresholds are fitted on evaluation data. Any future calibration requires a separately versioned change and fold-local validation.

## Critical feature gate

A snapshot is `ACCEPTED` only when the latest eligible bar ends exactly at the origin, the origin is not stale, and all of the following are present:

- 15m, 1h, 4h and 24h returns;
- 1h, 4h and 24h realised volatility;
- ATR(14) percentage;
- 20-bar volume ratio;
- trend-regime probabilities.

Otherwise the snapshot is recorded as `NO_PREDICTION` with an explicit reason. Optional warm-up features remain `null`.

A feature snapshot with `NO_PREDICTION` must not supply regime probabilities to a forecast record. The forecast record carries the feature quality status/reason and null regime probabilities. A standalone baseline may still be recorded only when its own raw-market inputs pass its separate quality gate; baselines do not consume this feature vector. Any model that consumes the feature vector must abstain when the snapshot is `NO_PREDICTION`.

## Slice A asset boundary

Slice A runs BTC only. BTC-relative-strength features are 0 by definition for BTC. Cross-asset correlation and market breadth remain `null` until the owner-approved multi-asset expansion gate is passed and aligned peer snapshots are available. Do not discover or add assets dynamically. The target universe remains the five fixed assets BTC, LINK, ETH, SOL and HYPE; expansion follows data-quality and evaluation gates.

## Persistence and model separation

- Feature snapshots are immutable, append-only records in `features/{asset}/YYYY-MM.jsonl`.
- Each record carries `technical-v2`, `technical-regime-v1`, input snapshot SHA-256, record ID/hash, information cutoff, actual first-seen metadata, run ID, workflow commit and optional supersession link.
- Every forecast record references the feature snapshot record ID/hash and carries the regime version/probabilities available at its cutoff.
- B0/B1/B2 remain raw-candle baselines; their `feature_set_version` remains `none-baseline`. The presence of a feature snapshot does not mean a baseline consumed it.
- Chronos and TimesFM remain independent raw-market model candidates. Feature use by any model requires explicit, separately evaluated evidence.
- ETF, macroeconomic and geopolitical datasets remain separate context datasets until their incremental value is demonstrated and approved.
