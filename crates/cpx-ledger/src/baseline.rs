//! Baselines B0–B2 and outcome resolution (Notion C4 rules, protocol `c4-slice-a-1`).
//!
//! Times: an origin `t` is a bar boundary. `close_at(t)` is the close of the
//! bar that ends at `t` (its `open_time` is `t - 15m`). Only closed, stored
//! bars are used, so nothing after `t` can enter a forecast for `t`.
//!
//! - r(t,h) = ln(close_at(t+h) / close_at(t))
//! - sigma(t) = sample standard deviation of the last 96 15-minute log returns
//! - band(t,h) = k_h × sigma(t) × sqrt(n_h), n_h = 4, 16, 96
//! - k_h = 33.3rd percentile of |r(s,h)| / (sigma(s) × sqrt(n_h)) over hourly
//!   training origins s with s + h <= t (outcome already known at t), in the
//!   `TRAIN_DAYS` before t. Recomputed at every origin from the past only.
//! - Probabilities are smoothed: a deterministic call gets 1 - 2·EPS.

use cpx_core::{EpochMs, INTERVAL_15M_MS as I};
use std::collections::BTreeMap;

pub const PROTOCOL: &str = "c4-slice-a-1";
pub const HOUR: EpochMs = 3_600_000;
pub const HORIZONS: [(&str, i64); 3] = [("1h", 4), ("4h", 16), ("24h", 96)];
pub const SIGMA_BARS: i64 = 96;
pub const TRAIN_DAYS: i64 = 30;
pub const MIN_TRAIN: usize = 200;
pub const EPS: f64 = 0.01;
pub const MODELS: [&str; 3] = ["B0-always-neutral", "B1-class-prior", "B2-persistence"];

/// Class order everywhere: UP, DOWN, NEUTRAL.
pub const CLASSES: [&str; 3] = ["UP", "DOWN", "NEUTRAL"];

pub struct Series {
    /// close by bar end time (= open_time + 15m)
    close: BTreeMap<EpochMs, f64>,
}

impl Series {
    /// `bars`: (open_time, close).
    pub fn new(bars: impl IntoIterator<Item = (EpochMs, f64)>) -> Self {
        Self {
            close: bars.into_iter().map(|(t, c)| (t + I, c)).collect(),
        }
    }

    pub fn close_at(&self, t: EpochMs) -> Option<f64> {
        self.close.get(&t).copied()
    }

    pub fn last_end(&self) -> Option<EpochMs> {
        self.close.keys().next_back().copied()
    }

    pub fn ret(&self, t: EpochMs, bars: i64) -> Option<f64> {
        Some((self.close_at(t + bars * I)? / self.close_at(t)?).ln())
    }

    /// Needs all 97 closes; a gap gives `None` (never filled).
    pub fn sigma(&self, t: EpochMs) -> Option<f64> {
        let r: Vec<f64> = (0..SIGMA_BARS)
            .map(|j| self.ret(t - (j + 1) * I, 1))
            .collect::<Option<_>>()?;
        let n = r.len() as f64;
        let mean = r.iter().sum::<f64>() / n;
        let var = r.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / (n - 1.0);
        let s = var.sqrt();
        (s > 0.0).then_some(s)
    }
}

pub fn label(r: f64, band: f64) -> usize {
    if r > band {
        0
    } else if r < -band {
        1
    } else {
        2
    }
}

/// Linear-interpolation percentile, `q` in [0, 1].
pub fn percentile(mut v: Vec<f64>, q: f64) -> f64 {
    v.sort_by(f64::total_cmp);
    let pos = q * (v.len() - 1) as f64;
    let (lo, hi) = (pos.floor() as usize, pos.ceil() as usize);
    v[lo] + (v[hi] - v[lo]) * (pos - lo as f64)
}

fn onehot(c: usize) -> [f64; 3] {
    let mut p = [EPS; 3];
    p[c] = 1.0 - 2.0 * EPS;
    p
}

#[derive(Debug, Clone, PartialEq)]
pub struct Forecast {
    pub origin: EpochMs,
    pub horizon: &'static str,
    pub n_bars: i64,
    pub model: &'static str,
    pub probs: [f64; 3],
    pub k: f64,
    pub sigma: f64,
    pub band: f64,
    pub n_train: usize,
}

/// Why no forecast was made for an origin and horizon.
#[derive(Debug, Clone, PartialEq)]
pub enum NoPrediction {
    MissingInput,
    TooFewTraining(usize),
}

/// All baseline forecasts for `origin` and one horizon, from past data only.
pub fn forecast(
    s: &Series,
    origin: EpochMs,
    horizon: &'static str,
    n: i64,
) -> Result<Vec<Forecast>, NoPrediction> {
    let sigma = s.sigma(origin).ok_or(NoPrediction::MissingInput)?;
    let last = s.ret(origin - n * I, n).ok_or(NoPrediction::MissingInput)?;
    let sq = (n as f64).sqrt();
    // Training origins: hourly, outcome known at `origin`.
    let mut train = Vec::new();
    let mut o = origin - n * I;
    o -= o.rem_euclid(HOUR);
    while o >= origin - TRAIN_DAYS * 86_400_000 {
        if let (Some(sg), Some(r)) = (s.sigma(o), s.ret(o, n)) {
            train.push((r, sg));
        }
        o -= HOUR;
    }
    if train.len() < MIN_TRAIN {
        return Err(NoPrediction::TooFewTraining(train.len()));
    }
    let k = percentile(
        train.iter().map(|(r, sg)| r.abs() / (sg * sq)).collect(),
        1.0 / 3.0,
    );
    let mut counts = [1.0; 3]; // +1 smoothing
    for (r, sg) in &train {
        counts[label(*r, k * sg * sq)] += 1.0;
    }
    let total: f64 = counts.iter().sum();
    let band = k * sigma * sq;
    let probs = [
        onehot(2),
        [counts[0] / total, counts[1] / total, counts[2] / total],
        onehot(label(last, band)),
    ];
    Ok(MODELS
        .iter()
        .zip(probs)
        .map(|(model, probs)| Forecast {
            origin,
            horizon,
            n_bars: n,
            model,
            probs,
            k,
            sigma,
            band,
            n_train: train.len(),
        })
        .collect())
}

/// Log loss and Brier score of `probs` for the true class `c`.
pub fn scores(probs: [f64; 3], c: usize) -> (f64, f64) {
    let brier = (0..3)
        .map(|i| (probs[i] - if i == c { 1.0 } else { 0.0 }).powi(2))
        .sum();
    (-probs[c].ln(), brier)
}

#[cfg(test)]
mod tests {
    use super::*;

    const T0: EpochMs = 1_798_761_600_000; // 2027-01-01T00:00Z

    /// A random-walk-like series with alternating moves of varying size.
    fn series(bars: i64) -> Series {
        let mut c = 100.0;
        Series::new((0..bars).map(|i| {
            let step =
                0.001 * (1.0 + (i % 7) as f64) * if (i * 31 + i / 3) % 2 == 0 { 1.0 } else { -1.0 };
            c *= 1.0 + step;
            (T0 + i * I, c)
        }))
    }

    #[test]
    fn percentile_and_labels() {
        assert_eq!(percentile(vec![3.0, 1.0, 2.0], 0.5), 2.0);
        assert!((percentile(vec![0.0, 1.0], 1.0 / 3.0) - 1.0 / 3.0).abs() < 1e-12);
        assert_eq!(label(0.02, 0.01), 0);
        assert_eq!(label(-0.02, 0.01), 1);
        assert_eq!(label(0.01, 0.01), 2);
    }

    #[test]
    fn sigma_needs_97_closes_and_no_gap() {
        let s = series(200);
        assert!(s.sigma(T0 + 97 * I).is_some());
        assert!(s.sigma(T0 + 96 * I).is_none());
        let gap = Series::new(
            series(200)
                .close
                .into_iter()
                .filter(|(t, _)| *t != T0 + 150 * I)
                .map(|(t, c)| (t - I, c)),
        );
        assert!(gap.sigma(T0 + 160 * I).is_none());
    }

    #[test]
    fn forecasts_use_only_the_past_and_are_valid() {
        let s = series(40 * 96);
        let origin = T0 + 35 * 96 * I;
        for (h, n) in HORIZONS {
            let f = forecast(&s, origin, h, n).unwrap();
            assert_eq!(f.len(), 3);
            for x in &f {
                assert!((x.probs.iter().sum::<f64>() - 1.0).abs() < 1e-9);
                assert!(x.probs.iter().all(|p| *p > 0.0));
                assert!(x.k > 0.0 && x.n_train >= MIN_TRAIN);
            }
            // Changing data after the origin does not change the forecast.
            let mut future = series(40 * 96);
            for (t, c) in future.close.iter_mut() {
                if *t > origin {
                    *c *= 3.0;
                }
            }
            assert_eq!(forecast(&future, origin, h, n).unwrap(), f);
        }
    }

    #[test]
    fn about_one_third_neutral_in_training() {
        let s = series(40 * 96);
        let f = forecast(&s, T0 + 35 * 96 * I, "4h", 16).unwrap();
        let p_neutral = f[1].probs[2];
        assert!((0.25..0.42).contains(&p_neutral), "{p_neutral}");
    }

    #[test]
    fn too_little_history_is_no_prediction() {
        let s = series(5 * 96);
        assert!(matches!(
            forecast(&s, T0 + 4 * 96 * I, "1h", 4),
            Err(NoPrediction::TooFewTraining(_))
        ));
        assert_eq!(
            forecast(&s, T0 + 10 * I, "1h", 4),
            Err(NoPrediction::MissingInput)
        );
    }

    #[test]
    fn scoring() {
        let (ll, br) = scores([0.98, 0.01, 0.01], 0);
        assert!((ll - (-0.98f64.ln())).abs() < 1e-12);
        assert!((br - (0.02f64.powi(2) + 2.0 * 0.0001)).abs() < 1e-12);
    }
}
