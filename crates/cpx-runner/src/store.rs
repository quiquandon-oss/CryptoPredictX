//! Storage interface. `pg::PgStore` is the PostgreSQL implementation.
//! Unit tests use `mem::MemStore`.

use cpx_core::jobs::JobKind;
use cpx_core::EpochMs;
use cpx_ingest::hyperliquid::Instrument;
use cpx_ingest::SourceCandle;
use serde_json::Value;
use std::collections::HashMap;
use std::fmt;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StoreError(pub String);

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "store: {}", self.0)
    }
}

impl std::error::Error for StoreError {}

/// Result of `cpx.claim_run`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Claim {
    Claimed,
    Retried,
    TakenOver,
    Busy,
    Done,
    Exhausted,
}

impl Claim {
    pub fn parse(s: &str) -> Result<Self, StoreError> {
        Ok(match s {
            "claimed" => Claim::Claimed,
            "retried" => Claim::Retried,
            "taken_over" => Claim::TakenOver,
            "busy" => Claim::Busy,
            "done" => Claim::Done,
            "exhausted" => Claim::Exhausted,
            other => return Err(StoreError(format!("unknown claim result {other:?}"))),
        })
    }

    /// True if this caller now owns the run and must finish it.
    pub fn owns(self) -> bool {
        matches!(self, Claim::Claimed | Claim::Retried | Claim::TakenOver)
    }
}

/// Result of `cpx.put_candle`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Put {
    Inserted,
    Unchanged,
    Revised,
}

impl Put {
    pub fn parse(s: &str) -> Result<Self, StoreError> {
        Ok(match s {
            "inserted" => Put::Inserted,
            "unchanged" => Put::Unchanged,
            "revised" => Put::Revised,
            other => return Err(StoreError(format!("unknown put result {other:?}"))),
        })
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RunStatus {
    Succeeded,
    Failed,
}

impl RunStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            RunStatus::Succeeded => "succeeded",
            RunStatus::Failed => "failed",
        }
    }
}

/// One ledger row. Exactly one of `probabilities` or `reason` is set.
#[derive(Debug, Clone, PartialEq)]
pub struct PredictionRow {
    pub run_key: String,
    pub asset_id: i16,
    pub horizon: &'static str,
    pub created_at: EpochMs,
    pub information_cutoff: EpochMs,
    /// `[p_down, p_neutral, p_up]` for a FORECAST.
    pub probabilities: Option<[f64; 3]>,
    pub confidence: Option<f64>,
    pub model_version: Option<String>,
    pub data_quality: &'static str,
    pub reason: Option<String>,
}

pub trait Store {
    fn claim_run(
        &mut self,
        run_key: &str,
        job: JobKind,
        slot: EpochMs,
        lease_s: i32,
    ) -> Result<Claim, StoreError>;
    fn finish_run(
        &mut self,
        run_key: &str,
        status: RunStatus,
        watermark: Option<EpochMs>,
        error: Option<&str>,
    ) -> Result<(), StoreError>;
    /// Insert a `skipped` row for a slot that has no row. Returns false if a
    /// row already exists (it is not changed).
    fn record_skipped(
        &mut self,
        run_key: &str,
        job: JobKind,
        slot: EpochMs,
        reason: &str,
    ) -> Result<bool, StoreError>;
    /// Latest slot with a `job_runs` row for this job, in any status.
    fn last_slot(&mut self, job: JobKind) -> Result<Option<EpochMs>, StoreError>;
    /// Insert missing assets, then return the id of each symbol.
    fn ensure_assets(
        &mut self,
        assets: &[(&str, &str)],
    ) -> Result<HashMap<String, i16>, StoreError>;
    fn record_instrument(
        &mut self,
        asset_id: i16,
        inst: &Instrument,
        run_key: &str,
    ) -> Result<(), StoreError>;
    /// Latest stored `open_time` for an asset, source and interval.
    fn latest_open_time(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
    ) -> Result<Option<EpochMs>, StoreError>;
    fn put_candle(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        c: &SourceCandle,
        run_key: &str,
    ) -> Result<Put, StoreError>;
    /// Store many candles of one series. Same result as `put_candle` for
    /// each candle, in input order. Implementations can batch round trips.
    fn put_candles(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        candles: &[SourceCandle],
        run_key: &str,
    ) -> Result<Vec<Put>, StoreError> {
        candles
            .iter()
            .map(|c| self.put_candle(asset_id, source, interval_s, c, run_key))
            .collect()
    }
    fn quality_event(
        &mut self,
        asset_id: Option<i16>,
        kind: &str,
        detail: &Value,
    ) -> Result<(), StoreError>;
    fn system_event(&mut self, kind: &str, detail: &Value) -> Result<(), StoreError>;
    /// Returns false if the row exists already (same run, asset and horizon).
    fn insert_prediction(&mut self, p: &PredictionRow) -> Result<bool, StoreError>;
}

/// In-memory store with the same rules as the SQL functions. Tests only.
#[cfg(test)]
pub mod mem {
    use super::*;
    use std::collections::BTreeMap;

    #[derive(Debug, Clone)]
    pub struct Run {
        pub job: JobKind,
        pub slot: EpochMs,
        pub status: &'static str,
        pub attempts: u8,
        pub watermark: Option<EpochMs>,
        pub error: Option<String>,
    }

    #[derive(Default)]
    pub struct MemStore {
        pub runs: BTreeMap<String, Run>,
        pub assets: BTreeMap<String, i16>,
        pub instruments: Vec<(i16, String, String)>,
        /// (asset, source, interval, open_time) -> revisions (close text)
        pub candles: BTreeMap<(i16, String, i32, EpochMs), Vec<SourceCandle>>,
        pub quality: Vec<(Option<i16>, String, Value)>,
        pub system: Vec<(String, Value)>,
        pub predictions: Vec<PredictionRow>,
        /// Make the next claim return this value (lease tests).
        pub force_claim: Option<Claim>,
    }

    impl Store for MemStore {
        fn claim_run(
            &mut self,
            k: &str,
            job: JobKind,
            slot: EpochMs,
            _l: i32,
        ) -> Result<Claim, StoreError> {
            if let Some(c) = self.force_claim.take() {
                return Ok(c);
            }
            match self.runs.get_mut(k) {
                None => {
                    self.runs.insert(
                        k.into(),
                        Run {
                            job,
                            slot,
                            status: "running",
                            attempts: 1,
                            watermark: None,
                            error: None,
                        },
                    );
                    Ok(Claim::Claimed)
                }
                Some(r) if r.status == "succeeded" || r.status == "skipped" => Ok(Claim::Done),
                Some(r) if r.status == "running" => Ok(Claim::Busy),
                Some(r) if r.attempts >= 3 => Ok(Claim::Exhausted),
                Some(r) => {
                    r.attempts += 1;
                    r.status = "running";
                    Ok(Claim::Retried)
                }
            }
        }
        fn finish_run(
            &mut self,
            k: &str,
            s: RunStatus,
            w: Option<EpochMs>,
            e: Option<&str>,
        ) -> Result<(), StoreError> {
            let r = self
                .runs
                .get_mut(k)
                .ok_or_else(|| StoreError("no run".into()))?;
            r.status = s.as_str();
            r.watermark = w;
            r.error = e.map(str::to_string);
            Ok(())
        }
        fn record_skipped(
            &mut self,
            k: &str,
            job: JobKind,
            slot: EpochMs,
            reason: &str,
        ) -> Result<bool, StoreError> {
            if self.runs.contains_key(k) {
                return Ok(false);
            }
            self.runs.insert(
                k.into(),
                Run {
                    job,
                    slot,
                    status: "skipped",
                    attempts: 1,
                    watermark: None,
                    error: Some(reason.into()),
                },
            );
            Ok(true)
        }
        fn last_slot(&mut self, job: JobKind) -> Result<Option<EpochMs>, StoreError> {
            Ok(self
                .runs
                .values()
                .filter(|r| r.job == job)
                .map(|r| r.slot)
                .max())
        }
        fn ensure_assets(
            &mut self,
            a: &[(&str, &str)],
        ) -> Result<HashMap<String, i16>, StoreError> {
            for (s, _) in a {
                let n = self.assets.len() as i16 + 1;
                self.assets.entry(s.to_string()).or_insert(n);
            }
            Ok(self.assets.iter().map(|(k, v)| (k.clone(), *v)).collect())
        }
        fn record_instrument(
            &mut self,
            id: i16,
            i: &Instrument,
            _k: &str,
        ) -> Result<(), StoreError> {
            let row = (id, i.source().to_string(), i.coin.clone());
            if !self.instruments.contains(&row) {
                self.instruments.push(row);
            }
            Ok(())
        }
        fn latest_open_time(
            &mut self,
            id: i16,
            src: &str,
            iv: i32,
        ) -> Result<Option<EpochMs>, StoreError> {
            Ok(self
                .candles
                .keys()
                .filter(|(a, s, i, _)| *a == id && s == src && *i == iv)
                .map(|k| k.3)
                .max())
        }
        fn put_candle(
            &mut self,
            id: i16,
            src: &str,
            iv: i32,
            c: &SourceCandle,
            k: &str,
        ) -> Result<Put, StoreError> {
            let revs = self
                .candles
                .entry((id, src.to_string(), iv, c.open_time))
                .or_default();
            match revs.last() {
                None => {
                    revs.push(c.clone());
                    Ok(Put::Inserted)
                }
                Some(l) if l.candle == c.candle => Ok(Put::Unchanged),
                Some(_) => {
                    revs.push(c.clone());
                    self.quality.push((
                        Some(id),
                        "candle_revision".into(),
                        serde_json::json!({"run_key": k}),
                    ));
                    Ok(Put::Revised)
                }
            }
        }
        fn quality_event(
            &mut self,
            id: Option<i16>,
            kind: &str,
            d: &Value,
        ) -> Result<(), StoreError> {
            self.quality.push((id, kind.into(), d.clone()));
            Ok(())
        }
        fn system_event(&mut self, kind: &str, d: &Value) -> Result<(), StoreError> {
            self.system.push((kind.into(), d.clone()));
            Ok(())
        }
        fn insert_prediction(&mut self, p: &PredictionRow) -> Result<bool, StoreError> {
            let dup = self.predictions.iter().any(|q| {
                q.run_key == p.run_key && q.asset_id == p.asset_id && q.horizon == p.horizon
            });
            if !dup {
                self.predictions.push(p.clone());
            }
            Ok(!dup)
        }
    }
}
