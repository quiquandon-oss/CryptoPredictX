//! Pure slot planning. The caller supplies the current time.

use cpx_core::jobs::{slot_start, slots_between, JobKind};
use cpx_core::EpochMs;

/// A forecast slot is computed only if the tick starts within this time after
/// the slot start. Later, the slot is recorded as skipped.
pub const DEFAULT_FORECAST_GRACE_MS: EpochMs = 10 * 60 * 1000;

/// Most missed slots recorded by one tick. Older misses are counted in one
/// system event, so a long outage cannot flood the job table.
pub const MAX_MISSED_RECORDED: usize = 48;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TickPlan {
    /// Current 15-minute slot. Ingestion always runs for this slot only.
    pub ingest_slot: EpochMs,
    /// Current hourly slot, if the tick is inside the grace window.
    pub forecast_slot: Option<EpochMs>,
    /// Hourly slots with no run, to record as skipped (oldest first).
    pub missed_forecast_slots: Vec<EpochMs>,
    /// Missed slots not recorded because of the cap.
    pub missed_not_recorded: usize,
}

/// Plan one tick. `last_forecast_slot` is the latest hourly slot that has a
/// `job_runs` row, in any status. With no history, no slot is called missed.
pub fn plan_tick(now: EpochMs, last_forecast_slot: Option<EpochMs>, grace_ms: EpochMs) -> TickPlan {
    let hour = JobKind::ForecastHourly.period_ms();
    let fs = slot_start(JobKind::ForecastHourly, now);
    let in_grace = now - fs <= grace_ms;
    let already = last_forecast_slot.is_some_and(|l| l >= fs);
    let forecast_slot = (in_grace && !already).then_some(fs);
    // A slot is missed if it is older than the current one, or if it is the
    // current one and the grace window has ended.
    let end = if in_grace { fs } else { fs + hour };
    let mut missed = match last_forecast_slot {
        Some(l) => slots_between(JobKind::ForecastHourly, l + hour, end),
        None if !in_grace => vec![fs],
        None => Vec::new(),
    };
    let mut not_recorded = 0;
    if missed.len() > MAX_MISSED_RECORDED {
        not_recorded = missed.len() - MAX_MISSED_RECORDED;
        missed.drain(..not_recorded);
    }
    TickPlan {
        ingest_slot: slot_start(JobKind::Ingest15m, now),
        forecast_slot,
        missed_forecast_slots: missed,
        missed_not_recorded: not_recorded,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const M: EpochMs = 60 * 1000;
    const H: EpochMs = 60 * M;
    const G: EpochMs = DEFAULT_FORECAST_GRACE_MS;

    #[test]
    fn on_time_tick_forecasts_current_slot() {
        let p = plan_tick(10 * H + 2 * M, Some(9 * H), G);
        assert_eq!(p.ingest_slot, 10 * H);
        assert_eq!(p.forecast_slot, Some(10 * H));
        assert!(p.missed_forecast_slots.is_empty());
    }

    #[test]
    fn quarter_ticks_do_not_repeat_the_forecast() {
        let p = plan_tick(10 * H + 15 * M, Some(10 * H), G);
        assert_eq!(p.ingest_slot, 10 * H + 15 * M);
        assert_eq!(p.forecast_slot, None);
        assert!(p.missed_forecast_slots.is_empty());
    }

    #[test]
    fn late_tick_skips_and_never_backdates() {
        // Last run 07:00. Tick at 10:20: 08:00, 09:00 and 10:00 are missed.
        let p = plan_tick(10 * H + 20 * M, Some(7 * H), G);
        assert_eq!(p.forecast_slot, None);
        assert_eq!(p.missed_forecast_slots, vec![8 * H, 9 * H, 10 * H]);
    }

    #[test]
    fn outage_after_gap_forecasts_now_and_records_misses() {
        let p = plan_tick(10 * H + M, Some(7 * H), G);
        assert_eq!(p.forecast_slot, Some(10 * H));
        assert_eq!(p.missed_forecast_slots, vec![8 * H, 9 * H]);
    }

    #[test]
    fn first_run_has_no_history_of_misses() {
        assert!(plan_tick(10 * H + M, None, G)
            .missed_forecast_slots
            .is_empty());
        assert_eq!(
            plan_tick(10 * H + 30 * M, None, G).missed_forecast_slots,
            vec![10 * H]
        );
    }

    #[test]
    fn long_outage_is_capped() {
        let p = plan_tick(1000 * H + M, Some(0), G);
        assert_eq!(p.missed_forecast_slots.len(), MAX_MISSED_RECORDED);
        assert_eq!(p.missed_not_recorded, 999 - MAX_MISSED_RECORDED);
        assert_eq!(*p.missed_forecast_slots.last().unwrap(), 999 * H);
    }

    #[test]
    fn grace_boundary_is_inclusive() {
        assert_eq!(
            plan_tick(10 * H + G, Some(9 * H), G).forecast_slot,
            Some(10 * H)
        );
        assert_eq!(
            plan_tick(10 * H + G + 1, Some(9 * H), G).forecast_slot,
            None
        );
    }
}
