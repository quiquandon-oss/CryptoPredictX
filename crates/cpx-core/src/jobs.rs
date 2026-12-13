//! Job slots and idempotency keys.
//!
//! Every scheduled run maps to exactly one slot. The database stores the key
//! with a UNIQUE constraint, so a retry of the same slot cannot create a
//! second ledger entry.

use crate::EpochMs;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum JobKind {
    Ingest15m,
    ForecastHourly,
    ReportDaily,
    /// Daily forward archive of SoSoValue datasets (owner build requirement).
    ArchiveSosovalueDaily,
}

impl JobKind {
    pub fn period_ms(self) -> EpochMs {
        match self {
            JobKind::Ingest15m => 15 * 60 * 1000,
            JobKind::ForecastHourly => 60 * 60 * 1000,
            JobKind::ReportDaily | JobKind::ArchiveSosovalueDaily => 24 * 60 * 60 * 1000,
        }
    }

    pub fn name(self) -> &'static str {
        match self {
            JobKind::Ingest15m => "ingest_15m",
            JobKind::ForecastHourly => "forecast_hourly",
            JobKind::ReportDaily => "report_daily",
            JobKind::ArchiveSosovalueDaily => "archive_sosovalue_daily",
        }
    }
}

/// Start of the slot that contains `t` (UTC, floor).
pub fn slot_start(kind: JobKind, t: EpochMs) -> EpochMs {
    t - t.rem_euclid(kind.period_ms())
}

/// Idempotency key: `<job>:<slot start ms>`. A late or retried run keeps the
/// key of its slot. It records its real execution time separately.
pub fn idempotency_key(kind: JobKind, t: EpochMs) -> String {
    format!("{}:{}", kind.name(), slot_start(kind, t))
}

/// Slots between two times (exclusive of `to`). Used by the watchdog to list
/// missed cycles.
pub fn slots_between(kind: JobKind, from: EpochMs, to: EpochMs) -> Vec<EpochMs> {
    let p = kind.period_ms();
    let mut s = slot_start(kind, from);
    if s < from {
        s += p;
    }
    let mut out = Vec::new();
    while s < to {
        out.push(s);
        s += p;
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const M: EpochMs = 60 * 1000;

    #[test]
    fn retry_in_same_slot_has_same_key() {
        let a = idempotency_key(JobKind::Ingest15m, 15 * M + 3);
        let b = idempotency_key(JobKind::Ingest15m, 29 * M);
        assert_eq!(a, b);
        assert_eq!(a, format!("ingest_15m:{}", 15 * M));
        assert_ne!(a, idempotency_key(JobKind::Ingest15m, 30 * M));
    }

    #[test]
    fn monthly_slot_counts_match_plan() {
        let month = 31 * 24 * 60 * M;
        assert_eq!(slots_between(JobKind::Ingest15m, 0, month).len(), 2976);
        assert_eq!(slots_between(JobKind::ForecastHourly, 0, month).len(), 744);
        assert_eq!(slots_between(JobKind::ReportDaily, 0, month).len(), 31);
    }

    #[test]
    fn negative_times_floor_correctly() {
        assert_eq!(slot_start(JobKind::Ingest15m, -1), -15 * M);
    }
}
