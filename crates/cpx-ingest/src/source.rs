//! Provider-neutral candle record.

use cpx_core::candle::{validate_batch, Candle, CandleIssue, Gap};
use cpx_core::EpochMs;
use std::collections::HashMap;

/// One candle as the provider sent it.
///
/// Prices and volume keep the provider's decimal text, so the database can
/// store them as `numeric` without float rounding. `candle` holds the same
/// values as `f64` for validation only.
#[derive(Debug, Clone, PartialEq)]
pub struct SourceCandle {
    pub open_time: EpochMs,
    pub open: String,
    pub high: String,
    pub low: String,
    pub close: String,
    pub volume: String,
    /// Number of trades, if the provider gives it.
    pub trades: Option<i64>,
    pub candle: Candle,
}

fn num(field: &str, s: &str) -> Result<f64, crate::IngestError> {
    // Accept only plain decimal text. Reject exponents, signs other than a
    // leading '-', spaces, "NaN" and "inf".
    let ok = !s.is_empty()
        && s.chars()
            .enumerate()
            .all(|(i, c)| c.is_ascii_digit() || c == '.' || (i == 0 && c == '-'))
        && s.chars().filter(|c| *c == '.').count() <= 1
        && s.chars().any(|c| c.is_ascii_digit());
    if !ok {
        return Err(crate::IngestError::Parse(format!(
            "{field}: not a decimal: {s:?}"
        )));
    }
    s.parse::<f64>()
        .map_err(|_| crate::IngestError::Parse(format!("{field}: not a number: {s:?}")))
}

impl SourceCandle {
    pub fn new(
        open_time: EpochMs,
        open: &str,
        high: &str,
        low: &str,
        close: &str,
        volume: &str,
        trades: Option<i64>,
    ) -> Result<Self, crate::IngestError> {
        let candle = Candle {
            open_time,
            open: num("open", open)?,
            high: num("high", high)?,
            low: num("low", low)?,
            close: num("close", close)?,
            volume: num("volume", volume)?,
        };
        Ok(Self {
            open_time,
            open: open.to_string(),
            high: high.to_string(),
            low: low.to_string(),
            close: close.to_string(),
            volume: volume.to_string(),
            trades,
            candle,
        })
    }
}

/// Result of validating a provider batch with the shared `cpx-core` rules.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct SourceBatch {
    /// Closed, valid candles in ascending `open_time` order.
    pub accepted: Vec<SourceCandle>,
    /// Rejections other than "not closed". Record each as a data-quality event.
    pub issues: Vec<CandleIssue>,
    /// Number of candles rejected only because the interval has not ended.
    /// This is normal for the newest bar and is not a quality event.
    pub not_closed: usize,
    /// Missing intervals between accepted candles. Never filled.
    pub gaps: Vec<Gap>,
}

/// Sort by `open_time`, then apply `cpx_core::candle::validate_batch`.
/// The still-forming candle is removed here (H1 in Claude review 69868985).
pub fn validate(mut candles: Vec<SourceCandle>, interval_ms: EpochMs, now: EpochMs) -> SourceBatch {
    candles.sort_by_key(|c| c.open_time);
    let plain: Vec<Candle> = candles.iter().map(|c| c.candle).collect();
    let v = validate_batch(&plain, interval_ms, now);
    // validate_batch keeps the first candle for a duplicated open_time.
    let mut first: HashMap<EpochMs, SourceCandle> = HashMap::new();
    for c in candles {
        first.entry(c.open_time).or_insert(c);
    }
    let accepted = v
        .accepted
        .iter()
        .map(|c| {
            first
                .remove(&c.open_time)
                .expect("accepted candle comes from the input")
        })
        .collect();
    let mut out = SourceBatch {
        accepted,
        gaps: v.gaps,
        ..Default::default()
    };
    for i in v.issues {
        match i {
            CandleIssue::NotClosed { .. } => out.not_closed += 1,
            other => out.issues.push(other),
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use cpx_core::INTERVAL_15M_MS as I;

    fn sc(t: EpochMs, close: &str) -> SourceCandle {
        SourceCandle::new(t, "100", "110", "90", close, "1.5", Some(3)).unwrap()
    }

    #[test]
    fn rejects_non_decimal_text() {
        for bad in ["", "1e3", "NaN", "inf", " 1", "1.2.3", "+1", "-", "."] {
            assert!(
                SourceCandle::new(0, bad, "1", "1", "1", "1", None).is_err(),
                "{bad:?} accepted"
            );
        }
        assert!(SourceCandle::new(0, "0.001", "1", "0.0001", "1", "0", None).is_ok());
    }

    #[test]
    fn keeps_decimal_text_and_drops_forming_bar() {
        let b = validate(
            vec![sc(2 * I, "101.25"), sc(0, "100"), sc(I, "100.5")],
            I,
            2 * I + 5,
        );
        assert_eq!(b.accepted.len(), 2);
        assert_eq!(b.accepted[1].close, "100.5");
        assert_eq!(b.not_closed, 1);
        assert!(b.issues.is_empty());
        assert!(b.gaps.is_empty());
    }

    #[test]
    fn reports_gaps_and_duplicates() {
        let b = validate(
            vec![sc(0, "100"), sc(0, "105"), sc(3 * I, "100")],
            I,
            10 * I,
        );
        assert_eq!(b.accepted.len(), 2);
        assert_eq!(
            b.accepted[0].close, "100",
            "first copy of a duplicate is kept"
        );
        assert_eq!(
            b.gaps,
            vec![Gap {
                from: I,
                missing: 2
            }]
        );
        assert_eq!(b.issues, vec![CandleIssue::Duplicate { open_time: 0 }]);
    }
}
