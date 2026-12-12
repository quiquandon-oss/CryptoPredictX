//! OHLCV candle validation and gap detection.

use crate::EpochMs;
use serde::{Deserialize, Serialize};

/// One OHLCV candle. `open_time` is the start of the interval.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct Candle {
    pub open_time: EpochMs,
    pub open: f64,
    pub high: f64,
    pub low: f64,
    pub close: f64,
    pub volume: f64,
}

/// A reason to reject a candle. The caller records it as a data-quality event.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum CandleIssue {
    /// The interval has not ended. Never treat an unfinished candle as complete.
    NotClosed { open_time: EpochMs },
    /// `open_time` is not aligned to the interval grid.
    Misaligned { open_time: EpochMs },
    /// A price or the volume is not finite, or a price is not positive, or volume is negative.
    InvalidValue { open_time: EpochMs },
    /// High is below a body price, or low is above a body price.
    InconsistentRange { open_time: EpochMs },
    /// The same `open_time` appears twice in one batch.
    Duplicate { open_time: EpochMs },
    /// Candles are not in ascending `open_time` order.
    OutOfOrder { open_time: EpochMs },
}

/// A missing range of intervals between two accepted candles.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct Gap {
    /// First missing `open_time`.
    pub from: EpochMs,
    /// Number of missing intervals.
    pub missing: i64,
}

/// Result of a batch validation.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct Validated {
    pub accepted: Vec<Candle>,
    pub issues: Vec<CandleIssue>,
    pub gaps: Vec<Gap>,
}

fn price_ok(v: f64) -> bool {
    v.is_finite() && v > 0.0
}

/// Check one candle in isolation.
pub fn check(c: &Candle, interval_ms: EpochMs, now: EpochMs) -> Option<CandleIssue> {
    let t = c.open_time;
    if interval_ms <= 0 || t.rem_euclid(interval_ms) != 0 {
        return Some(CandleIssue::Misaligned { open_time: t });
    }
    // A candle is closed only when its full interval is in the past.
    if t.saturating_add(interval_ms) > now {
        return Some(CandleIssue::NotClosed { open_time: t });
    }
    if !(price_ok(c.open) && price_ok(c.high) && price_ok(c.low) && price_ok(c.close))
        || !c.volume.is_finite()
        || c.volume < 0.0
    {
        return Some(CandleIssue::InvalidValue { open_time: t });
    }
    let body_hi = c.open.max(c.close);
    let body_lo = c.open.min(c.close);
    if c.high < body_hi || c.low > body_lo || c.low > c.high {
        return Some(CandleIssue::InconsistentRange { open_time: t });
    }
    None
}

/// Validate a batch. The batch must be sorted by `open_time`.
/// Rejected candles do not break gap detection: a gap is reported only
/// between accepted candles.
pub fn validate_batch(candles: &[Candle], interval_ms: EpochMs, now: EpochMs) -> Validated {
    let mut out = Validated::default();
    let mut last_seen: Option<EpochMs> = None;
    for c in candles {
        if let Some(prev) = last_seen {
            if c.open_time == prev {
                out.issues.push(CandleIssue::Duplicate {
                    open_time: c.open_time,
                });
                continue;
            }
            if c.open_time < prev {
                out.issues.push(CandleIssue::OutOfOrder {
                    open_time: c.open_time,
                });
                continue;
            }
        }
        last_seen = Some(c.open_time);
        if let Some(issue) = check(c, interval_ms, now) {
            out.issues.push(issue);
            continue;
        }
        if let Some(prev) = out.accepted.last() {
            let step = c.open_time - prev.open_time;
            if step > interval_ms {
                out.gaps.push(Gap {
                    from: prev.open_time + interval_ms,
                    missing: step / interval_ms - 1,
                });
            }
        }
        out.accepted.push(*c);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::INTERVAL_15M_MS as I;

    fn c(t: EpochMs, close: f64) -> Candle {
        Candle {
            open_time: t,
            open: 100.0,
            high: 110.0_f64.max(close),
            low: 90.0_f64.min(close),
            close,
            volume: 1.0,
        }
    }

    #[test]
    fn rejects_unfinished_candle() {
        let now = 10 * I + 1;
        assert_eq!(
            check(&c(10 * I, 101.0), I, now),
            Some(CandleIssue::NotClosed { open_time: 10 * I })
        );
        assert_eq!(check(&c(9 * I, 101.0), I, now), None);
    }

    #[test]
    fn candle_closing_exactly_now_is_closed() {
        assert_eq!(check(&c(9 * I, 101.0), I, 10 * I), None);
    }

    #[test]
    fn rejects_bad_values_and_ranges() {
        let mut x = c(0, 101.0);
        x.volume = -1.0;
        assert!(matches!(
            check(&x, I, I),
            Some(CandleIssue::InvalidValue { .. })
        ));
        let mut y = c(0, 101.0);
        y.high = 99.0;
        assert!(matches!(
            check(&y, I, I),
            Some(CandleIssue::InconsistentRange { .. })
        ));
        let mut z = c(0, 101.0);
        z.close = f64::NAN;
        assert!(matches!(
            check(&z, I, I),
            Some(CandleIssue::InvalidValue { .. })
        ));
        assert!(matches!(
            check(&c(1, 101.0), I, I * 2),
            Some(CandleIssue::Misaligned { .. })
        ));
    }

    #[test]
    fn detects_duplicates_order_and_gaps() {
        let batch = [
            c(0, 1.0),
            c(0, 1.0),
            c(I, 1.0),
            c(4 * I, 1.0),
            c(2 * I, 1.0),
        ];
        let v = validate_batch(&batch, I, 100 * I);
        assert_eq!(v.accepted.len(), 3);
        assert_eq!(
            v.gaps,
            vec![Gap {
                from: 2 * I,
                missing: 2
            }]
        );
        assert!(v.issues.contains(&CandleIssue::Duplicate { open_time: 0 }));
        assert!(v
            .issues
            .contains(&CandleIssue::OutOfOrder { open_time: 2 * I }));
    }

    #[test]
    fn validation_is_deterministic() {
        let batch: Vec<Candle> = (0..50).map(|i| c(i * I, 100.0 + i as f64)).collect();
        assert_eq!(
            validate_batch(&batch, I, 60 * I),
            validate_batch(&batch, I, 60 * I)
        );
    }
}
