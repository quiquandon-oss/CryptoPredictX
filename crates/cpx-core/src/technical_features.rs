//! Time-aware, deterministic technical features.
//!
//! Every feature is computed from closed, contiguous candles whose first-seen
//! time is no later than the supplied information cutoff. Missing windows are
//! represented as None; they are never forward-filled or replaced with zero.

use crate::candle::{self, Candle};
use crate::EpochMs;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const TECHNICAL_FEATURE_SET_VERSION: &str = "technical-v2";
pub const TECHNICAL_REGIME_VERSION: &str = "technical-regime-v1";
pub const REGIME_CALIBRATION_STATUS: &str = "RULE_BASED_UNCALIBRATED";
pub const CORE_FEATURES: [&str; 9] = [
    "ret_15m",
    "ret_1h",
    "ret_4h",
    "ret_24h",
    "realized_vol_1h",
    "realized_vol_4h",
    "realized_vol_24h",
    "atr_14_pct",
    "volume_ratio_20",
];

pub const TECHNICAL_FEATURE_NAMES: [&str; 30] = [
    "ret_15m",
    "ret_1h",
    "ret_4h",
    "ret_24h",
    "realized_vol_1h",
    "realized_vol_4h",
    "realized_vol_24h",
    "atr_14_pct",
    "ema_12_gap",
    "ema_26_gap",
    "ema_12_26_gap",
    "sma_20_gap",
    "sma_50_gap",
    "sma_200_gap",
    "macd_pct",
    "macd_signal_pct",
    "macd_histogram_pct",
    "range_24h_pct",
    "breakout_high_24h_pct",
    "breakout_low_24h_pct",
    "drawdown_24h_pct",
    "drawdown_7d_pct",
    "volume_ratio_20",
    "volume_change_1h",
    "volume_zscore_24h",
    "relative_strength_btc_1h",
    "relative_strength_btc_4h",
    "relative_strength_btc_24h",
    "cross_asset_correlation_24h",
    "market_breadth_24h",
];

const BARS_PER_DAY: usize = 96;
const BARS_PER_WEEK: usize = 672;
const VOLATILITY_REFERENCE_DAYS: usize = 30;
const VOLATILITY_REFERENCE_BARS: usize = BARS_PER_DAY * VOLATILITY_REFERENCE_DAYS;

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct MarketBar {
    pub open_time_ms: EpochMs,
    pub first_seen_ms: EpochMs,
    pub open: f64,
    pub high: f64,
    pub low: f64,
    pub close: f64,
    pub volume: f64,
}

impl MarketBar {
    fn candle(self) -> Candle {
        Candle {
            open_time: self.open_time_ms,
            open: self.open,
            high: self.high,
            low: self.low,
            close: self.close,
            volume: self.volume,
        }
    }

    fn close_time_ms(self, interval_ms: EpochMs) -> EpochMs {
        self.open_time_ms.saturating_add(interval_ms)
    }
}

#[derive(Debug, Clone, Copy)]
pub struct PeerSeries<'a> {
    pub asset: &'a str,
    pub bars: &'a [MarketBar],
}

#[derive(Debug, Clone, Copy)]
pub struct FeatureRequest<'a> {
    pub asset: &'a str,
    pub interval_ms: EpochMs,
    pub origin_ms: EpochMs,
    pub information_cutoff_ms: EpochMs,
    pub now_ms: EpochMs,
    pub max_staleness_ms: EpochMs,
    pub bars: &'a [MarketBar],
    pub benchmark_bars: Option<&'a [MarketBar]>,
    pub peers: &'a [PeerSeries<'a>],
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct TechnicalFeatureSnapshot {
    pub feature_set_version: String,
    pub regime_version: String,
    pub regime_calibration_status: String,
    pub asset: String,
    pub interval_ms: EpochMs,
    pub origin_ms: EpochMs,
    pub information_cutoff_ms: EpochMs,
    pub last_bar_open_time_ms: Option<EpochMs>,
    pub last_bar_close_time_ms: Option<EpochMs>,
    pub input_first_open_time_ms: Option<EpochMs>,
    pub max_first_seen_ms: Option<EpochMs>,
    pub input_bar_count: usize,
    pub excluded_unfinished_bars: usize,
    pub excluded_late_bars: usize,
    pub features: BTreeMap<String, Option<f64>>,
    /// Order: bullish, bearish, sideways. These are rule-based, uncalibrated.
    pub trend_probabilities: Option<[f64; 3]>,
    /// Order: high volatility, low volatility. Requires a 30-day reference.
    pub volatility_probabilities: Option<[f64; 2]>,
    /// Normalised trend-probability entropy; a transition/uncertainty score.
    pub transition_score: Option<f64>,
    pub quality_status: String,
    pub quality_reason: Option<String>,
    pub missing_features: Vec<String>,
}

fn empty_features() -> BTreeMap<String, Option<f64>> {
    TECHNICAL_FEATURE_NAMES
        .iter()
        .map(|name| ((*name).to_string(), None))
        .collect()
}

fn set(features: &mut BTreeMap<String, Option<f64>>, name: &str, value: Option<f64>) {
    features.insert(name.to_string(), value.filter(|v| v.is_finite()));
}

fn missing(features: &BTreeMap<String, Option<f64>>) -> Vec<String> {
    features
        .iter()
        .filter_map(|(name, value)| value.is_none().then_some(name.clone()))
        .collect()
}

fn validate_bar_order(bars: &[MarketBar]) -> Result<(), String> {
    let mut previous = None;
    for bar in bars {
        if let Some(prev) = previous {
            if bar.open_time_ms == prev {
                return Err(format!("duplicate candle open_time_ms {}", bar.open_time_ms));
            }
            if bar.open_time_ms < prev {
                return Err(format!("out-of-order candle open_time_ms {}", bar.open_time_ms));
            }
        }
        previous = Some(bar.open_time_ms);
    }
    Ok(())
}

fn eligible_bars(
    bars: &[MarketBar],
    interval_ms: EpochMs,
    origin_ms: EpochMs,
    information_cutoff_ms: EpochMs,
) -> Result<(Vec<MarketBar>, usize, usize), String> {
    validate_bar_order(bars)?;
    let mut eligible = Vec::new();
    let mut unfinished = 0;
    let mut late = 0;
    for bar in bars {
        if bar.open_time_ms < 0 || bar.first_seen_ms < 0 {
            return Err("negative candle or first-seen timestamp".into());
        }
        if bar.open_time_ms.rem_euclid(interval_ms) != 0 {
            return Err(format!("misaligned candle open_time_ms {}", bar.open_time_ms));
        }
        if bar.close_time_ms(interval_ms) > origin_ms {
            unfinished += 1;
            continue;
        }
        if bar.first_seen_ms > information_cutoff_ms {
            late += 1;
            continue;
        }
        if bar.first_seen_ms < bar.close_time_ms(interval_ms) {
            return Err(format!(
                "first-seen time precedes candle close at {}",
                bar.open_time_ms
            ));
        }
        if !bar.open.is_finite()
            || !bar.high.is_finite()
            || !bar.low.is_finite()
            || !bar.close.is_finite()
            || !bar.volume.is_finite()
            || bar.open <= 0.0
            || bar.high <= 0.0
            || bar.low <= 0.0
            || bar.close <= 0.0
            || bar.volume < 0.0
        {
            return Err(format!("invalid OHLCV values at {}", bar.open_time_ms));
        }
        if let Some(issue) = candle::check(&bar.candle(), interval_ms, origin_ms) {
            return Err(format!("invalid eligible candle: {issue:?}"));
        }
        eligible.push(*bar);
    }
    Ok((eligible, unfinished, late))
}

fn contiguous_tail<'a>(
    bars: &'a [MarketBar],
    count: usize,
    interval_ms: EpochMs,
) -> Option<&'a [MarketBar]> {
    if count == 0 || bars.len() < count {
        return None;
    }
    let tail = &bars[bars.len() - count..];
    if tail
        .windows(2)
        .any(|pair| pair[1].open_time_ms - pair[0].open_time_ms != interval_ms)
    {
        return None;
    }
    Some(tail)
}

fn log_returns(bars: &[MarketBar]) -> Vec<f64> {
    bars.windows(2)
        .map(|pair| (pair[1].close / pair[0].close).ln())
        .collect()
}

fn std_dev(values: &[f64]) -> Option<f64> {
    if values.len() < 2 || values.iter().any(|v| !v.is_finite()) {
        return None;
    }
    let n = values.len() as f64;
    let mean = values.iter().sum::<f64>() / n;
    Some((values.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / (n - 1.0)).sqrt())
}

fn ema_series(values: &[f64], span: usize) -> Option<Vec<f64>> {
    if values.is_empty() || span == 0 || values.iter().any(|v| !v.is_finite()) {
        return None;
    }
    let alpha = 2.0 / (span as f64 + 1.0);
    let mut out = Vec::with_capacity(values.len());
    let mut value = values[0];
    out.push(value);
    for next in values.iter().skip(1) {
        value = alpha * next + (1.0 - alpha) * value;
        out.push(value);
    }
    Some(out)
}

fn sma(values: &[f64]) -> Option<f64> {
    (!values.is_empty() && values.iter().all(|v| v.is_finite()))
        .then(|| values.iter().sum::<f64>() / values.len() as f64)
}

fn atr_pct(
    bars: &[MarketBar],
    count: usize,
    interval_ms: EpochMs,
    close: f64,
) -> Option<f64> {
    let window = contiguous_tail(bars, count + 1, interval_ms)?;
    let ranges: Vec<f64> = window
        .windows(2)
        .map(|pair| {
            let current = pair[1];
            let previous_close = pair[0].close;
            (current.high - current.low)
                .max((current.high - previous_close).abs())
                .max((current.low - previous_close).abs())
        })
        .collect();
    Some(sma(&ranges)? / close)
}

fn correlation(a: &[f64], b: &[f64]) -> Option<f64> {
    if a.len() != b.len() || a.len() < 2 {
        return None;
    }
    let mean_a = sma(a)?;
    let mean_b = sma(b)?;
    let cov = a
        .iter()
        .zip(b)
        .map(|(x, y)| (x - mean_a) * (y - mean_b))
        .sum::<f64>()
        / (a.len() - 1) as f64;
    let sd_a = std_dev(a)?;
    let sd_b = std_dev(b)?;
    (sd_a > 0.0 && sd_b > 0.0).then_some(cov / (sd_a * sd_b))
}

fn softmax3(logits: [f64; 3]) -> Option<[f64; 3]> {
    if logits.iter().any(|v| !v.is_finite()) {
        return None;
    }
    let max = logits.into_iter().fold(f64::NEG_INFINITY, f64::max);
    let exps = logits.map(|v| (v - max).exp());
    let sum = exps.iter().sum::<f64>();
    (sum > 0.0 && sum.is_finite()).then(|| exps.map(|v| v / sum))
}

fn sigmoid(value: f64) -> Option<f64> {
    if !value.is_finite() {
        return None;
    }
    let x = value.clamp(-30.0, 30.0);
    Some(1.0 / (1.0 + (-x).exp()))
}

fn entropy_score(probabilities: [f64; 3]) -> Option<f64> {
    let entropy = probabilities
        .iter()
        .filter(|p| **p > 0.0)
        .map(|p| -p * p.ln())
        .sum::<f64>();
    Some((entropy / 3.0_f64.ln()).clamp(0.0, 1.0))
}

fn median(mut values: Vec<f64>) -> Option<f64> {
    if values.is_empty() || values.iter().any(|v| !v.is_finite()) {
        return None;
    }
    values.sort_by(f64::total_cmp);
    let middle = values.len() / 2;
    if values.len().is_multiple_of(2) {
        Some((values[middle - 1] + values[middle]) / 2.0)
    } else {
        Some(values[middle])
    }
}

fn volatility_reference_30d(bars: &[MarketBar], interval_ms: EpochMs) -> Option<f64> {
    let required = VOLATILITY_REFERENCE_BARS + BARS_PER_DAY;
    let window = contiguous_tail(bars, required, interval_ms)?;
    let closes: Vec<f64> = window.iter().map(|bar| bar.close).collect();
    let returns: Vec<f64> = closes
        .windows(2)
        .map(|pair| (pair[1] / pair[0]).ln())
        .collect();
    let rolling: Vec<f64> = returns
        .windows(BARS_PER_DAY)
        .map(std_dev)
        .collect::<Option<Vec<_>>>()?;
    median(rolling)
}

fn empty_snapshot(
    request: &FeatureRequest<'_>,
    reason: &str,
    input_bar_count: usize,
    excluded_unfinished_bars: usize,
    excluded_late_bars: usize,
    last_bar: Option<MarketBar>,
    first_bar: Option<MarketBar>,
    max_first_seen_ms: Option<EpochMs>,
) -> TechnicalFeatureSnapshot {
    TechnicalFeatureSnapshot {
        feature_set_version: TECHNICAL_FEATURE_SET_VERSION.into(),
        regime_version: TECHNICAL_REGIME_VERSION.into(),
        regime_calibration_status: REGIME_CALIBRATION_STATUS.into(),
        asset: request.asset.into(),
        interval_ms: request.interval_ms,
        origin_ms: request.origin_ms,
        information_cutoff_ms: request.information_cutoff_ms,
        last_bar_open_time_ms: last_bar.map(|bar| bar.open_time_ms),
        last_bar_close_time_ms: last_bar.map(|bar| bar.close_time_ms(request.interval_ms)),
        input_first_open_time_ms: first_bar.map(|bar| bar.open_time_ms),
        max_first_seen_ms,
        input_bar_count,
        excluded_unfinished_bars,
        excluded_late_bars,
        features: empty_features(),
        trend_probabilities: None,
        volatility_probabilities: None,
        transition_score: None,
        quality_status: "NO_PREDICTION".into(),
        quality_reason: Some(reason.into()),
        missing_features: TECHNICAL_FEATURE_NAMES
            .iter()
            .map(|name| (*name).to_string())
            .collect(),
    }
}

/// Compute a reproducible snapshot using only eligible bars at the supplied
/// information cutoff. Missing lookbacks remain null; critical gaps fail closed.
pub fn compute_point_in_time(
    request: &FeatureRequest<'_>,
) -> Result<TechnicalFeatureSnapshot, String> {
    if request.asset.trim().is_empty() {
        return Err("asset is required".into());
    }
    if request.interval_ms <= 0
        || request.origin_ms != request.information_cutoff_ms
        || request.information_cutoff_ms < request.origin_ms
        || request.information_cutoff_ms > request.now_ms
        || request.max_staleness_ms < 0
    {
        return Err("invalid feature request timing or interval".into());
    }

    let (bars, excluded_unfinished, excluded_late) =
        eligible_bars(
            request.bars,
            request.interval_ms,
            request.origin_ms,
            request.information_cutoff_ms,
        )?;
    let last = bars.last().copied();
    let first = bars.first().copied();
    let max_first_seen = bars.iter().map(|bar| bar.first_seen_ms).max();

    if bars.is_empty() {
        return Ok(empty_snapshot(
            request,
            "no closed, point-in-time eligible bars",
            0,
            excluded_unfinished,
            excluded_late,
            None,
            None,
            None,
        ));
    }
    let last_close_time = last.unwrap().close_time_ms(request.interval_ms);
    if last_close_time != request.origin_ms {
        return Ok(empty_snapshot(
            request,
            "latest eligible candle does not end at the information cutoff",
            bars.len(),
            excluded_unfinished,
            excluded_late,
            last,
            first,
            max_first_seen,
        ));
    }
    if request.now_ms - request.origin_ms > request.max_staleness_ms {
        return Ok(empty_snapshot(
            request,
            "latest eligible candle is stale",
            bars.len(),
            excluded_unfinished,
            excluded_late,
            last,
            first,
            max_first_seen,
        ));
    }

    let mut features = empty_features();
    let close = last.unwrap().close;
    for (name, periods) in [
        ("ret_15m", 1usize),
        ("ret_1h", 4),
        ("ret_4h", 16),
        ("ret_24h", 96),
    ] {
        let value = contiguous_tail(&bars, periods + 1, request.interval_ms)
            .map(log_returns)
            .and_then(|r| r.last().copied())
            .filter(|v| v.is_finite());
        set(&mut features, name, value);
    }

    for (name, periods) in [
        ("realized_vol_1h", 4usize),
        ("realized_vol_4h", 16),
        ("realized_vol_24h", 96),
    ] {
        let value = contiguous_tail(&bars, periods + 1, request.interval_ms)
            .map(log_returns)
            .and_then(|r| std_dev(&r))
            .filter(|v| v.is_finite());
        set(&mut features, name, value);
    }

    set(
        &mut features,
        "atr_14_pct",
        atr_pct(&bars, 14, request.interval_ms, close).filter(|v| v.is_finite()),
    );

    for (name, span) in [("ema_12_gap", 12usize), ("ema_26_gap", 26)] {
        let warmup = span * 5;
        let value = contiguous_tail(&bars, warmup, request.interval_ms)
            .and_then(|window| {
                let values: Vec<f64> = window.iter().map(|bar| bar.close).collect();
                ema_series(&values, span)
                    .and_then(|series| series.last().copied())
                    .map(|ema| close / ema - 1.0)
            });
        set(&mut features, name, value);
    }
    let ema12 = features["ema_12_gap"].map(|gap| close / (1.0 + gap));
    let ema26 = features["ema_26_gap"].map(|gap| close / (1.0 + gap));
    set(
        &mut features,
        "ema_12_26_gap",
        ema12.zip(ema26).map(|(a, b)| a / b - 1.0),
    );

    for (name, count) in [
        ("sma_20_gap", 20usize),
        ("sma_50_gap", 50),
        ("sma_200_gap", 200),
    ] {
        let value = contiguous_tail(&bars, count, request.interval_ms)
            .and_then(|window| {
                let values: Vec<f64> = window.iter().map(|bar| bar.close).collect();
                sma(&values).map(|mean| close / mean - 1.0)
            });
        set(&mut features, name, value);
    }

    if let Some(window) = contiguous_tail(&bars, 130, request.interval_ms) {
        let values: Vec<f64> = window.iter().map(|bar| bar.close).collect();
        let ema12_series = ema_series(&values, 12).unwrap();
        let ema26_series = ema_series(&values, 26).unwrap();
        let macd: Vec<f64> = ema12_series
            .iter()
            .zip(&ema26_series)
            .map(|(a, b)| a - b)
            .collect();
        let current_macd = *macd.last().unwrap();
        let signal = ema_series(&macd[macd.len() - 9..], 9).and_then(|v| v.last().copied());
        set(&mut features, "macd_pct", Some(current_macd / close));
        set(
            &mut features,
            "macd_signal_pct",
            signal.map(|v| v / close),
        );
        set(
            &mut features,
            "macd_histogram_pct",
            signal.map(|v| (current_macd - v) / close),
        );
    }

    if let Some(window) = contiguous_tail(&bars, BARS_PER_DAY, request.interval_ms) {
        let high = window.iter().map(|bar| bar.high).fold(f64::MIN, f64::max);
        let low = window.iter().map(|bar| bar.low).fold(f64::MAX, f64::min);
        set(&mut features, "range_24h_pct", Some((high - low) / close));
        set(
            &mut features,
            "drawdown_24h_pct",
            Some(close / high - 1.0),
        );
    }
    if let Some(window) = contiguous_tail(&bars, BARS_PER_DAY + 1, request.interval_ms) {
        let prior = &window[..window.len() - 1];
        let high = prior.iter().map(|bar| bar.high).fold(f64::MIN, f64::max);
        let low = prior.iter().map(|bar| bar.low).fold(f64::MAX, f64::min);
        set(
            &mut features,
            "breakout_high_24h_pct",
            Some(close / high - 1.0),
        );
        set(
            &mut features,
            "breakout_low_24h_pct",
            Some(close / low - 1.0),
        );
    }
    if let Some(window) = contiguous_tail(&bars, BARS_PER_WEEK, request.interval_ms) {
        let high = window.iter().map(|bar| bar.high).fold(f64::MIN, f64::max);
        set(&mut features, "drawdown_7d_pct", Some(close / high - 1.0));
    }

    if let Some(window) = contiguous_tail(&bars, 21, request.interval_ms) {
        let prior_volume = sma(
            &window[..window.len() - 1]
                .iter()
                .map(|bar| bar.volume)
                .collect::<Vec<_>>(),
        );
        set(
            &mut features,
            "volume_ratio_20",
            prior_volume.filter(|v| *v > 0.0).map(|v| window.last().unwrap().volume / v),
        );
    }
    if let Some(window) = contiguous_tail(&bars, 8, request.interval_ms) {
        let prior = window[..4].iter().map(|bar| bar.volume).sum::<f64>();
        let recent = window[4..].iter().map(|bar| bar.volume).sum::<f64>();
        set(
            &mut features,
            "volume_change_1h",
            (prior > 0.0).then(|| recent / prior - 1.0),
        );
    }
    if let Some(window) = contiguous_tail(&bars, BARS_PER_DAY, request.interval_ms) {
        let values: Vec<f64> = window.iter().map(|bar| bar.volume).collect();
        let mean = sma(&values);
        let sd = std_dev(&values);
        set(
            &mut features,
            "volume_zscore_24h",
            mean.zip(sd)
                .filter(|(_, sd)| *sd > 0.0)
                .map(|(mean, sd)| (window.last().unwrap().volume - mean) / sd),
        );
    }

    if request.asset.eq_ignore_ascii_case("BTC") {
        for name in [
            "relative_strength_btc_1h",
            "relative_strength_btc_4h",
            "relative_strength_btc_24h",
        ] {
            set(&mut features, name, Some(0.0));
        }
    } else if let Some(benchmark) = request.benchmark_bars {
        let (benchmark, _, _) =
            eligible_bars(
                benchmark,
                request.interval_ms,
                request.origin_ms,
                request.information_cutoff_ms,
            )?;
        for (name, periods) in [
            ("relative_strength_btc_1h", 4usize),
            ("relative_strength_btc_4h", 16),
            ("relative_strength_btc_24h", 96),
        ] {
            let asset_return = contiguous_tail(&bars, periods + 1, request.interval_ms)
                .and_then(|w| {
                    let closes: Vec<f64> = w.iter().map(|bar| bar.close).collect();
                    Some((closes[periods] / closes[0]).ln())
                });
            let benchmark_window = contiguous_tail(&benchmark, periods + 1, request.interval_ms);
            let aligned = contiguous_tail(&bars, periods + 1, request.interval_ms)
                .zip(benchmark_window)
                .is_some_and(|(asset_window, benchmark_window)| {
                    asset_window
                        .iter()
                        .zip(benchmark_window)
                        .all(|(a, b)| a.open_time_ms == b.open_time_ms)
                });
            let benchmark_return = aligned
                .then(|| benchmark_window.unwrap())
                .and_then(|w| {
                    let closes: Vec<f64> = w.iter().map(|bar| bar.close).collect();
                    Some((closes[periods] / closes[0]).ln())
                });
            set(
                &mut features,
                name,
                asset_return.zip(benchmark_return).map(|(a, b)| a - b),
            );
        }
    }

    let mut correlations = Vec::new();
    let mut positive_peers = 0usize;
    let mut valid_peers = 0usize;
    for peer in request
        .peers
        .iter()
        .filter(|peer| !peer.asset.eq_ignore_ascii_case(request.asset))
    {
        let (peer_bars, _, _) =
            eligible_bars(
                peer.bars,
                request.interval_ms,
                request.origin_ms,
                request.information_cutoff_ms,
            )?;
        let Some(asset_window) = contiguous_tail(&bars, BARS_PER_DAY + 1, request.interval_ms)
        else {
            continue;
        };
        let Some(peer_window) =
            contiguous_tail(&peer_bars, BARS_PER_DAY + 1, request.interval_ms)
        else {
            continue;
        };
        if asset_window
            .iter()
            .zip(peer_window)
            .any(|(a, b)| a.open_time_ms != b.open_time_ms)
        {
            continue;
        }
        let asset_returns = log_returns(asset_window);
        let peer_returns = log_returns(peer_window);
        if let Some(corr) = correlation(&asset_returns, &peer_returns) {
            correlations.push(corr);
        }
        let peer_return = (peer_window.last().unwrap().close
            / peer_window.first().unwrap().close)
            .ln();
        valid_peers += 1;
        if peer_return > 0.0 {
            positive_peers += 1;
        }
    }
    set(
        &mut features,
        "cross_asset_correlation_24h",
        sma(&correlations),
    );
    set(
        &mut features,
        "market_breadth_24h",
        (valid_peers > 0).then(|| positive_peers as f64 / valid_peers as f64),
    );

    let trend_probabilities = features["ret_4h"]
        .zip(features["ret_24h"])
        .zip(features["realized_vol_4h"])
        .zip(features["realized_vol_24h"])
        .and_then(|(((ret_4h, ret_24h), vol_4h), vol_24h)| {
            if vol_4h <= 0.0 || vol_24h <= 0.0 {
                return None;
            }
            let z_4h = ret_4h / (vol_4h * 16.0_f64.sqrt());
            let z_24h = ret_24h / (vol_24h * 96.0_f64.sqrt());
            let score = (0.6 * z_4h + 0.4 * z_24h).clamp(-5.0, 5.0);
            softmax3([score, -score, 0.0])
        });
    let transition_score = trend_probabilities.and_then(entropy_score);

    let volatility_probabilities = features["realized_vol_24h"]
        .zip(volatility_reference_30d(&bars, request.interval_ms))
        .and_then(|(current, reference)| {
            if reference <= 0.0 {
                return None;
            }
            let high = sigmoid((current / reference - 1.5) * 2.0)?;
            Some([high, 1.0 - high])
        });

    let missing_features = missing(&features);
    let missing_core: Vec<_> = CORE_FEATURES
        .iter()
        .filter(|name| features.get(**name).is_none_or(Option::is_none))
        .copied()
        .collect();
    let quality_status = if missing_core.is_empty() && trend_probabilities.is_some() {
        "ACCEPTED"
    } else {
        "NO_PREDICTION"
    };
    let quality_reason = (quality_status == "NO_PREDICTION").then(|| {
        let mut missing = missing_core
            .iter()
            .map(|name| (*name).to_string())
            .collect::<Vec<_>>();
        if trend_probabilities.is_none() {
            missing.push("trend_regime_probabilities".into());
        }
        format!("critical feature warm-up or interval gap: {}", missing.join(", "))
    });

    Ok(TechnicalFeatureSnapshot {
        feature_set_version: TECHNICAL_FEATURE_SET_VERSION.into(),
        regime_version: TECHNICAL_REGIME_VERSION.into(),
        regime_calibration_status: REGIME_CALIBRATION_STATUS.into(),
        asset: request.asset.into(),
        interval_ms: request.interval_ms,
        origin_ms: request.origin_ms,
        information_cutoff_ms: request.information_cutoff_ms,
        last_bar_open_time_ms: last.map(|bar| bar.open_time_ms),
        last_bar_close_time_ms: last.map(|bar| bar.close_time_ms(request.interval_ms)),
        input_first_open_time_ms: first.map(|bar| bar.open_time_ms),
        max_first_seen_ms: max_first_seen,
        input_bar_count: bars.len(),
        excluded_unfinished_bars: excluded_unfinished,
        excluded_late_bars: excluded_late,
        features,
        trend_probabilities,
        volatility_probabilities,
        transition_score,
        quality_status: quality_status.into(),
        quality_reason,
        missing_features,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::INTERVAL_15M_MS as I;

    fn bars(n: usize, origin: EpochMs, step: f64) -> Vec<MarketBar> {
        (0..n)
            .map(|i| {
                let open_time_ms = origin - (n as i64 - i as i64) * I;
                let close = 100.0 * (1.0 + step).powi(i as i32);
                MarketBar {
                    open_time_ms,
                    first_seen_ms: open_time_ms + I,
                    open: close,
                    high: close * 1.001,
                    low: close * 0.999,
                    close,
                    volume: 100.0 + i as f64,
                }
            })
            .collect()
    }

    fn request<'a>(data: &'a [MarketBar], origin: EpochMs) -> FeatureRequest<'a> {
        FeatureRequest {
            asset: "BTC",
            interval_ms: I,
            origin_ms: origin,
            information_cutoff_ms: origin + 60_000,
            now_ms: origin + 60_000,
            max_staleness_ms: I,
            bars: data,
            benchmark_bars: None,
            peers: &[],
        }
    }

    #[test]
    fn feature_snapshot_is_deterministic_and_point_in_time() {
        let origin = 2_000 * I;
        let data = bars(700, origin, 0.001);
        let req = request(&data, origin);
        let a = compute_point_in_time(&req).unwrap();
        let b = compute_point_in_time(&req).unwrap();
        assert_eq!(a, b);
        assert_eq!(a.quality_status, "ACCEPTED");
        assert_eq!(a.information_cutoff_ms, origin + 60_000);
        assert_eq!(a.last_bar_close_time_ms, Some(origin));
        assert!(a.features["ret_24h"].is_some());
        assert!(a.features["sma_200_gap"].is_some());
        assert!(a.trend_probabilities.is_some());
    }

    #[test]
    fn includes_closed_bars_ingested_after_origin_but_before_cutoff() {
        let origin = 2_000 * I;
        let mut data = bars(300, origin, 0.001);
        data.last_mut().unwrap().first_seen_ms = origin + 30_000;
        let snapshot = compute_point_in_time(&request(&data, origin)).unwrap();
        assert_eq!(snapshot.quality_status, "ACCEPTED");
        assert_eq!(snapshot.max_first_seen_ms, Some(origin + 30_000));
        assert_eq!(snapshot.information_cutoff_ms, origin + 60_000);
    }

    #[test]
    fn excludes_unfinished_and_late_ingested_bars() {
        let origin = 2_000 * I;
        let mut data = bars(300, origin, 0.001);
        let mut unfinished = *data.last().unwrap();
        unfinished.open_time_ms = origin;
        unfinished.first_seen_ms = origin;
        unfinished.high = f64::NAN;
        data.push(unfinished);
        data[data.len() - 2].first_seen_ms = origin + 60_001;
        let req = request(&data, origin);
        let snapshot = compute_point_in_time(&req).unwrap();
        assert_eq!(snapshot.excluded_unfinished_bars, 1);
        assert_eq!(snapshot.excluded_late_bars, 1);
        assert_eq!(snapshot.quality_status, "NO_PREDICTION");
    }

    #[test]
    fn rejects_unsorted_duplicate_and_invalid_bars() {
        let origin = 2_000 * I;
        let mut data = bars(300, origin, 0.001);
        data.swap(1, 2);
        assert!(compute_point_in_time(&request(&data, origin))
            .unwrap_err()
            .contains("out-of-order"));
        let mut data = bars(300, origin, 0.001);
        data[1].open_time_ms = data[0].open_time_ms;
        assert!(compute_point_in_time(&request(&data, origin))
            .unwrap_err()
            .contains("duplicate"));
        let mut data = bars(300, origin, 0.001);
        data[10].high = f64::NAN;
        assert!(compute_point_in_time(&request(&data, origin)).is_err());
    }

    #[test]
    fn gaps_and_warmup_are_not_forward_filled() {
        let origin = 2_000 * I;
        let mut data = bars(300, origin, 0.001);
        data.remove(250);
        let snapshot = compute_point_in_time(&request(&data, origin)).unwrap();
        assert_eq!(snapshot.quality_status, "NO_PREDICTION");
        assert!(snapshot.features["ret_24h"].is_none());
        let short = bars(40, origin, 0.001);
        let snapshot = compute_point_in_time(&request(&short, origin)).unwrap();
        assert_eq!(snapshot.quality_status, "NO_PREDICTION");
        assert!(snapshot.features["sma_200_gap"].is_none());
    }

    #[test]
    fn cross_asset_features_are_optional_and_btc_relative_strength_is_zero() {
        let origin = 2_000 * I;
        let data = bars(300, origin, 0.001);
        let snapshot = compute_point_in_time(&request(&data, origin)).unwrap();
        assert_eq!(snapshot.features["relative_strength_btc_1h"], Some(0.0));
        assert!(snapshot.features["cross_asset_correlation_24h"].is_none());
        assert!(snapshot.features["market_breadth_24h"].is_none());
    }

    #[test]
    fn stale_cutoff_returns_no_prediction() {
        let origin = 2_000 * I;
        let data = bars(300, origin, 0.001);
        let mut req = request(&data, origin);
        req.now_ms = origin + 2 * I;
        let snapshot = compute_point_in_time(&req).unwrap();
        assert_eq!(snapshot.quality_status, "NO_PREDICTION");
        assert_eq!(snapshot.quality_reason.as_deref(), Some("latest eligible candle is stale"));
    }
}
