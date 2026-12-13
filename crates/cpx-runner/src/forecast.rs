//! Forecast step for one hourly slot. The model components (Chronos,
//! TimesFM, baseline) are integrated in QUI-38. Until then the default
//! forecaster gives an explicit NO_PREDICTION. A forecast is never invented.

use cpx_core::forecast::Horizon;
use cpx_core::EpochMs;

pub const HORIZONS: [Horizon; 3] = [Horizon::H1, Horizon::H4, Horizon::H24];

pub fn horizon_str(h: Horizon) -> &'static str {
    match h {
        Horizon::H1 => "1h",
        Horizon::H4 => "4h",
        Horizon::H24 => "24h",
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum Prediction {
    Forecast {
        /// `[p_down, p_neutral, p_up]`, sum 1.
        probabilities: [f64; 3],
        confidence: f64,
        /// Must exist in `cpx.model_registry`.
        model_version: String,
    },
    NoPrediction {
        reason: String,
    },
}

/// A forecaster sees only data with `open_time + interval <= cutoff`.
pub trait Forecaster {
    fn forecast(&mut self, asset: &str, horizon: Horizon, cutoff: EpochMs) -> Prediction;
}

pub const NOT_INTEGRATED: &str = "forecast components not integrated (QUI-38)";

/// Default forecaster until QUI-38: always NO_PREDICTION.
pub struct Unavailable;

impl Forecaster for Unavailable {
    fn forecast(&mut self, _a: &str, _h: Horizon, _c: EpochMs) -> Prediction {
        Prediction::NoPrediction {
            reason: NOT_INTEGRATED.into(),
        }
    }
}

/// Check a forecaster result before it goes to the ledger. A bad result
/// becomes NO_PREDICTION; the ledger never gets an invalid FORECAST.
pub fn checked(p: Prediction) -> Prediction {
    match &p {
        Prediction::Forecast {
            probabilities,
            confidence,
            model_version,
        } => {
            let ok = probabilities
                .iter()
                .all(|x| x.is_finite() && (0.0..=1.0).contains(x))
                && (probabilities.iter().sum::<f64>() - 1.0).abs() < 1e-9
                && confidence.is_finite()
                && !model_version.is_empty();
            if ok {
                p
            } else {
                Prediction::NoPrediction {
                    reason: "forecaster output failed validation".into(),
                }
            }
        }
        Prediction::NoPrediction { .. } => p,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_forecast_becomes_no_prediction() {
        let bad = Prediction::Forecast {
            probabilities: [0.5, 0.5, 0.5],
            confidence: 0.5,
            model_version: "m".into(),
        };
        assert!(matches!(checked(bad), Prediction::NoPrediction { .. }));
        let nan = Prediction::Forecast {
            probabilities: [f64::NAN, 0.5, 0.5],
            confidence: 0.5,
            model_version: "m".into(),
        };
        assert!(matches!(checked(nan), Prediction::NoPrediction { .. }));
        let ok = Prediction::Forecast {
            probabilities: [0.2, 0.5, 0.3],
            confidence: 0.5,
            model_version: "m".into(),
        };
        assert_eq!(checked(ok.clone()), ok);
    }

    #[test]
    fn default_is_explicit_no_prediction() {
        assert_eq!(
            Unavailable.forecast("BTC", Horizon::H1, 0),
            Prediction::NoPrediction {
                reason: NOT_INTEGRATED.into()
            }
        );
    }
}
