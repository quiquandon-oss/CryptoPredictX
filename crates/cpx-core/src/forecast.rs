//! Forecast contract (Notion §8). Stale or invalid input gives NO_PREDICTION.

use crate::features::{self, Window, FEATURE_SET_VERSION};
use crate::model::SoftmaxModel;
use crate::EpochMs;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Horizon {
    #[serde(rename = "1h")]
    H1,
    #[serde(rename = "4h")]
    H4,
    #[serde(rename = "24h")]
    H24,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ForecastRequest {
    pub asset: String,
    pub horizon: Horizon,
    /// Time the caller runs the forecast (UTC ms). Supplied by the caller.
    pub now: EpochMs,
    /// `open_time` of the last closed candle in `window`.
    pub last_candle_open_time: EpochMs,
    pub interval_ms: EpochMs,
    /// Maximum allowed age of the last candle close, in ms.
    pub max_staleness_ms: EpochMs,
    pub window: Window,
    pub model: SoftmaxModel,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "status", rename_all = "SCREAMING_SNAKE_CASE")]
pub enum ForecastOutcome {
    Forecast {
        asset: String,
        horizon: Horizon,
        /// Information cutoff: close time of the last candle used.
        information_cutoff: EpochMs,
        p_down: f64,
        p_neutral: f64,
        p_up: f64,
        /// Highest class probability. Calibration is a later work package.
        confidence: f64,
        model_version: String,
        feature_set: String,
    },
    NoPrediction {
        asset: String,
        horizon: Horizon,
        reason: String,
    },
}

fn no_prediction(r: &ForecastRequest, reason: &str) -> ForecastOutcome {
    ForecastOutcome::NoPrediction {
        asset: r.asset.clone(),
        horizon: r.horizon,
        reason: reason.to_string(),
    }
}

/// Produce a forecast or an explicit NO_PREDICTION. Never fabricate a normal forecast.
pub fn run(r: &ForecastRequest) -> ForecastOutcome {
    let cutoff = r.last_candle_open_time.saturating_add(r.interval_ms);
    if cutoff > r.now {
        return no_prediction(r, "last candle is not closed");
    }
    if r.now - cutoff > r.max_staleness_ms {
        return no_prediction(r, "input data is stale");
    }
    if r.model.feature_set != FEATURE_SET_VERSION {
        return no_prediction(r, "model feature set does not match");
    }
    let Some(x) = features::compute(&r.window) else {
        return no_prediction(r, "feature window is invalid or too short");
    };
    match r.model.predict_proba(&x) {
        Ok(p) => ForecastOutcome::Forecast {
            asset: r.asset.clone(),
            horizon: r.horizon,
            information_cutoff: cutoff,
            p_down: p[0],
            p_neutral: p[1],
            p_up: p[2],
            confidence: p.iter().cloned().fold(0.0, f64::max),
            model_version: r.model.model_version.clone(),
            feature_set: r.model.feature_set.clone(),
        },
        Err(_) => no_prediction(r, "model rejected the input"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::features::LOOKBACK;
    use crate::INTERVAL_15M_MS as I;

    fn model() -> SoftmaxModel {
        SoftmaxModel {
            model_version: "baseline-uniform".into(),
            feature_set: FEATURE_SET_VERSION.into(),
            mean: vec![0.0; 6],
            scale: vec![1.0; 6],
            weights: vec![vec![0.0; 6]; 3],
            bias: vec![0.0; 3],
        }
    }

    fn req(now: EpochMs) -> ForecastRequest {
        ForecastRequest {
            asset: "BTC".into(),
            horizon: Horizon::H1,
            now,
            last_candle_open_time: 100 * I,
            interval_ms: I,
            max_staleness_ms: 2 * I,
            window: Window {
                close: vec![100.0; LOOKBACK],
                high: vec![101.0; LOOKBACK],
                low: vec![99.0; LOOKBACK],
            },
            model: model(),
        }
    }

    #[test]
    fn fresh_input_gives_forecast() {
        match run(&req(101 * I + 1000)) {
            ForecastOutcome::Forecast {
                p_up,
                information_cutoff,
                ..
            } => {
                assert!((p_up - 1.0 / 3.0).abs() < 1e-12);
                assert_eq!(information_cutoff, 101 * I);
            }
            other => panic!("unexpected {other:?}"),
        }
    }

    #[test]
    fn stale_or_open_input_gives_no_prediction() {
        assert!(matches!(
            run(&req(104 * I)),
            ForecastOutcome::NoPrediction { .. }
        ));
        assert!(matches!(
            run(&req(100 * I + 5)),
            ForecastOutcome::NoPrediction { .. }
        ));
    }

    #[test]
    fn feature_set_mismatch_gives_no_prediction() {
        let mut r = req(101 * I);
        r.model.feature_set = "fs-0".into();
        assert!(matches!(run(&r), ForecastOutcome::NoPrediction { .. }));
    }

    #[test]
    fn json_contract_is_stable() {
        let j = serde_json::to_value(run(&req(101 * I))).unwrap();
        assert_eq!(j["status"], "FORECAST");
        assert_eq!(j["horizon"], "1h");
        let j = serde_json::to_value(run(&req(110 * I))).unwrap();
        assert_eq!(j["status"], "NO_PREDICTION");
    }
}
