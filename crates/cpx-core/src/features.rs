//! Deterministic features from closed candles.
//!
//! Features are recomputed from stored candles. They are not stored in the
//! database. This keeps the database inside the Supabase Free quota.

use serde::{Deserialize, Serialize};

/// Version of the feature definitions. Change it when any formula changes.
pub const FEATURE_SET_VERSION: &str = "fs-1";

/// Names of the features, in vector order.
pub const FEATURE_NAMES: [&str; 6] = [
    "ret_1",    // log return over 1 bar (15 min)
    "ret_4",    // log return over 4 bars (1 h)
    "ret_16",   // log return over 16 bars (4 h)
    "vol_16",   // std dev of 1-bar log returns over 16 bars
    "ema_gap",  // close / EMA(16) - 1
    "range_16", // (max high - min low) / close over 16 bars
];

/// Number of closes needed to compute one feature vector.
pub const LOOKBACK: usize = 17;

/// Input for one feature vector: the most recent `LOOKBACK` bars, oldest first.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Window {
    pub close: Vec<f64>,
    pub high: Vec<f64>,
    pub low: Vec<f64>,
}

fn log_ret(close: &[f64], bars: usize) -> f64 {
    let n = close.len();
    (close[n - 1] / close[n - 1 - bars]).ln()
}

/// Exponential moving average with smoothing 2 / (span + 1), seeded with the first value.
pub fn ema(values: &[f64], span: usize) -> Option<f64> {
    let first = *values.first()?;
    let alpha = 2.0 / (span as f64 + 1.0);
    Some(
        values
            .iter()
            .skip(1)
            .fold(first, |acc, v| alpha * v + (1.0 - alpha) * acc),
    )
}

/// Population standard deviation.
pub fn std_dev(values: &[f64]) -> Option<f64> {
    if values.is_empty() {
        return None;
    }
    let n = values.len() as f64;
    let mean = values.iter().sum::<f64>() / n;
    Some((values.iter().map(|v| (v - mean).powi(2)).sum::<f64>() / n).sqrt())
}

/// Compute the feature vector. Returns `None` if the window is too short,
/// the series lengths differ, or any value is not finite and positive.
pub fn compute(w: &Window) -> Option<Vec<f64>> {
    let n = w.close.len();
    if n < LOOKBACK || w.high.len() != n || w.low.len() != n {
        return None;
    }
    let all = w.close.iter().chain(&w.high).chain(&w.low);
    if all.clone().any(|v| !v.is_finite() || *v <= 0.0) {
        return None;
    }
    let close = &w.close[n - LOOKBACK..];
    let rets: Vec<f64> = close.windows(2).map(|p| (p[1] / p[0]).ln()).collect();
    let last = close[LOOKBACK - 1];
    let hi = w.high[n - 16..].iter().cloned().fold(f64::MIN, f64::max);
    let lo = w.low[n - 16..].iter().cloned().fold(f64::MAX, f64::min);
    let v = vec![
        log_ret(close, 1),
        log_ret(close, 4),
        log_ret(close, 16),
        std_dev(&rets[rets.len() - 16..])?,
        last / ema(&close[1..], 16)? - 1.0,
        (hi - lo) / last,
    ];
    v.iter().all(|x| x.is_finite()).then_some(v)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn flat(n: usize, p: f64) -> Window {
        Window {
            close: vec![p; n],
            high: vec![p; n],
            low: vec![p; n],
        }
    }

    #[test]
    fn flat_market_gives_zero_features() {
        let f = compute(&flat(LOOKBACK, 50.0)).unwrap();
        assert_eq!(f.len(), FEATURE_NAMES.len());
        assert!(f.iter().all(|x| x.abs() < 1e-12), "{f:?}");
    }

    #[test]
    fn rejects_short_or_invalid_windows() {
        assert!(compute(&flat(LOOKBACK - 1, 50.0)).is_none());
        let mut w = flat(LOOKBACK, 50.0);
        w.close[3] = 0.0;
        assert!(compute(&w).is_none());
        let mut w = flat(LOOKBACK, 50.0);
        w.high.pop();
        assert!(compute(&w).is_none());
    }

    #[test]
    fn returns_have_expected_values() {
        let close: Vec<f64> = (0..LOOKBACK)
            .map(|i| 100.0 * 1.01_f64.powi(i as i32))
            .collect();
        let w = Window {
            high: close.clone(),
            low: close.clone(),
            close,
        };
        let f = compute(&w).unwrap();
        assert!((f[0] - 1.01_f64.ln()).abs() < 1e-12);
        assert!((f[1] - 4.0 * 1.01_f64.ln()).abs() < 1e-12);
        assert!((f[2] - 16.0 * 1.01_f64.ln()).abs() < 1e-12);
        assert!(
            f[3].abs() < 1e-12,
            "constant growth has zero return volatility"
        );
        assert!(f[4] > 0.0, "price above its EMA in an uptrend");
    }

    #[test]
    fn ema_matches_hand_calculation() {
        // span 3 -> alpha 0.5: 1 -> 1.5 -> 2.25
        assert!((ema(&[1.0, 2.0, 3.0], 3).unwrap() - 2.25).abs() < 1e-12);
    }
}
