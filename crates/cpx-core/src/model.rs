//! Multinomial logistic regression (softmax) for DOWN / NEUTRAL / UP.
//!
//! Training is deterministic: zero initial weights, full-batch gradient
//! descent, fixed iteration count, no randomness. Training is meant to run in
//! GitLab CI (native). Inference also runs inside the Wasm module.

use serde::{Deserialize, Serialize};

/// Class order for every probability vector: DOWN, NEUTRAL, UP.
pub const CLASSES: [&str; 3] = ["DOWN", "NEUTRAL", "UP"];

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SoftmaxModel {
    /// Immutable model identifier, for example `logreg-fs-1-<sha>`.
    pub model_version: String,
    /// Feature set version the model was trained on.
    pub feature_set: String,
    /// Per-feature standardisation, learned on training data only.
    pub mean: Vec<f64>,
    pub scale: Vec<f64>,
    /// weights[class][feature]
    pub weights: Vec<Vec<f64>>,
    pub bias: Vec<f64>,
}

#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct TrainConfig {
    pub learning_rate: f64,
    pub iterations: usize,
    pub l2: f64,
}

impl Default for TrainConfig {
    fn default() -> Self {
        Self {
            learning_rate: 0.1,
            iterations: 500,
            l2: 1e-3,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub enum ModelError {
    EmptyTrainingSet,
    DimensionMismatch,
    LabelOutOfRange,
    NonFiniteInput,
}

fn softmax(z: &[f64]) -> Vec<f64> {
    let m = z.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
    let e: Vec<f64> = z.iter().map(|v| (v - m).exp()).collect();
    let s: f64 = e.iter().sum();
    e.iter().map(|v| v / s).collect()
}

impl SoftmaxModel {
    pub fn n_features(&self) -> usize {
        self.mean.len()
    }

    /// Probabilities in `CLASSES` order. Fails on a dimension mismatch or a non-finite input.
    pub fn predict_proba(&self, x: &[f64]) -> Result<[f64; 3], ModelError> {
        if x.len() != self.n_features() || self.weights.len() != 3 || self.bias.len() != 3 {
            return Err(ModelError::DimensionMismatch);
        }
        if x.iter().any(|v| !v.is_finite()) {
            return Err(ModelError::NonFiniteInput);
        }
        let xs: Vec<f64> = x
            .iter()
            .zip(&self.mean)
            .zip(&self.scale)
            .map(|((v, m), s)| (v - m) / s)
            .collect();
        let z: Vec<f64> = (0..3)
            .map(|k| {
                self.bias[k]
                    + self.weights[k]
                        .iter()
                        .zip(&xs)
                        .map(|(w, v)| w * v)
                        .sum::<f64>()
            })
            .collect();
        let p = softmax(&z);
        Ok([p[0], p[1], p[2]])
    }

    /// Train on rows `x` with labels `y` in {0, 1, 2}.
    pub fn train(
        model_version: &str,
        feature_set: &str,
        x: &[Vec<f64>],
        y: &[u8],
        cfg: TrainConfig,
    ) -> Result<Self, ModelError> {
        let n = x.len();
        if n == 0 {
            return Err(ModelError::EmptyTrainingSet);
        }
        if y.len() != n {
            return Err(ModelError::DimensionMismatch);
        }
        let d = x[0].len();
        if x.iter().any(|r| r.len() != d) {
            return Err(ModelError::DimensionMismatch);
        }
        if y.iter().any(|c| *c > 2) {
            return Err(ModelError::LabelOutOfRange);
        }
        if x.iter().flatten().any(|v| !v.is_finite()) {
            return Err(ModelError::NonFiniteInput);
        }
        let nf = n as f64;
        let mean: Vec<f64> = (0..d)
            .map(|j| x.iter().map(|r| r[j]).sum::<f64>() / nf)
            .collect();
        let scale: Vec<f64> = (0..d)
            .map(|j| {
                let s = (x.iter().map(|r| (r[j] - mean[j]).powi(2)).sum::<f64>() / nf).sqrt();
                if s > 1e-12 {
                    s
                } else {
                    1.0
                }
            })
            .collect();
        let xs: Vec<Vec<f64>> = x
            .iter()
            .map(|r| (0..d).map(|j| (r[j] - mean[j]) / scale[j]).collect())
            .collect();
        let mut w = vec![vec![0.0; d]; 3];
        let mut b = vec![0.0; 3];
        for _ in 0..cfg.iterations {
            let mut gw = vec![vec![0.0; d]; 3];
            let mut gb = [0.0; 3];
            for (row, &label) in xs.iter().zip(y) {
                let z: Vec<f64> = (0..3)
                    .map(|k| b[k] + w[k].iter().zip(row).map(|(a, v)| a * v).sum::<f64>())
                    .collect();
                let p = softmax(&z);
                for k in 0..3 {
                    let err = p[k] - if label as usize == k { 1.0 } else { 0.0 };
                    gb[k] += err;
                    for j in 0..d {
                        gw[k][j] += err * row[j];
                    }
                }
            }
            for k in 0..3 {
                b[k] -= cfg.learning_rate * gb[k] / nf;
                for j in 0..d {
                    w[k][j] -= cfg.learning_rate * (gw[k][j] / nf + cfg.l2 * w[k][j]);
                }
            }
        }
        Ok(Self {
            model_version: model_version.to_string(),
            feature_set: feature_set.to_string(),
            mean,
            scale,
            weights: w,
            bias: b,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn toy() -> (Vec<Vec<f64>>, Vec<u8>) {
        let mut x = Vec::new();
        let mut y = Vec::new();
        for i in 0..90 {
            let v = (i % 30) as f64 / 10.0 - 1.5; // -1.5 .. 1.4
            x.push(vec![v, 0.5]);
            y.push(if v < -0.5 {
                0
            } else if v > 0.5 {
                2
            } else {
                1
            });
        }
        (x, y)
    }

    #[test]
    fn probabilities_sum_to_one() {
        let (x, y) = toy();
        let m = SoftmaxModel::train("t", "fs-1", &x, &y, TrainConfig::default()).unwrap();
        for r in &x {
            let p = m.predict_proba(r).unwrap();
            assert!((p.iter().sum::<f64>() - 1.0).abs() < 1e-12);
            assert!(p.iter().all(|v| *v > 0.0 && *v < 1.0));
        }
    }

    #[test]
    fn learns_separable_classes() {
        let (x, y) = toy();
        let m = SoftmaxModel::train("t", "fs-1", &x, &y, TrainConfig::default()).unwrap();
        let argmax = |p: [f64; 3]| (0..3).max_by(|a, b| p[*a].total_cmp(&p[*b])).unwrap();
        assert_eq!(argmax(m.predict_proba(&[-1.4, 0.5]).unwrap()), 0);
        assert_eq!(argmax(m.predict_proba(&[0.0, 0.5]).unwrap()), 1);
        assert_eq!(argmax(m.predict_proba(&[1.4, 0.5]).unwrap()), 2);
    }

    #[test]
    fn training_is_bitwise_deterministic() {
        let (x, y) = toy();
        let a = SoftmaxModel::train("t", "fs-1", &x, &y, TrainConfig::default()).unwrap();
        let b = SoftmaxModel::train("t", "fs-1", &x, &y, TrainConfig::default()).unwrap();
        assert_eq!(a, b);
    }

    #[test]
    fn rejects_bad_input() {
        let (x, y) = toy();
        let m = SoftmaxModel::train("t", "fs-1", &x, &y, TrainConfig::default()).unwrap();
        assert_eq!(m.predict_proba(&[1.0]), Err(ModelError::DimensionMismatch));
        assert_eq!(
            m.predict_proba(&[f64::NAN, 0.0]),
            Err(ModelError::NonFiniteInput)
        );
        assert_eq!(
            SoftmaxModel::train("t", "fs-1", &[], &[], TrainConfig::default()),
            Err(ModelError::EmptyTrainingSet)
        );
        assert_eq!(
            SoftmaxModel::train("t", "fs-1", &[vec![1.0]], &[3], TrainConfig::default()),
            Err(ModelError::LabelOutOfRange)
        );
    }
}
