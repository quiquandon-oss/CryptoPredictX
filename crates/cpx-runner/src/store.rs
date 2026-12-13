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

/// Start of the error text when a run's lease generation is no longer valid.
pub const LEASE_LOST: &str = "lease lost";

impl StoreError {
    /// True if the run was taken over (or finished) by another worker. The
    /// caller must stop writing for that run and must not finish it.
    pub fn is_lease_lost(&self) -> bool {
        self.0.starts_with(LEASE_LOST)
    }
}

/// Ownership of one run: the key and the fencing generation from
/// `cpx.claim_run`. Every write of the run proves this generation.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Lease {
    pub run_key: String,
    pub generation: i64,
    /// Lease length used when a write extends the lease.
    pub lease_s: i32,
}

/// Result of `claim_run`. `lease` is set only when the caller owns the run.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ClaimOutcome {
    pub claim: Claim,
    pub lease: Option<Lease>,
}

/// Who writes data rows.
/// - `Run`: a scheduled run. Each write checks the lease generation in the
///   same transaction, so a worker that was taken over cannot write.
/// - `Manual`: an operator command that is not a scheduled run (Kraken CSV
///   import). It has no lease; its rows carry its own key.
#[derive(Debug, Clone, Copy)]
pub enum Writer<'a> {
    Run(&'a Lease),
    Manual(&'a str),
}

impl Writer<'_> {
    pub fn run_key(&self) -> &str {
        match self {
            Writer::Run(l) => &l.run_key,
            Writer::Manual(k) => k,
        }
    }
}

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

/// One archived source record (see `cpx.put_observation`).
#[derive(Debug, Clone, PartialEq)]
pub struct Observation<'a> {
    pub source: &'a str,
    pub dataset: &'a str,
    pub record_key: &'a str,
    /// `YYYY-MM-DD`, when the source gives a date for the record.
    pub event_date: Option<&'a str>,
    pub published_at: Option<EpochMs>,
    /// The request that returned the record. Never contains a secret.
    pub request: &'a Value,
    pub payload: &'a Value,
}

pub trait Store {
    fn claim_run(
        &mut self,
        run_key: &str,
        job: JobKind,
        slot: EpochMs,
        lease_s: i32,
    ) -> Result<ClaimOutcome, StoreError>;
    /// Finish a run. Fails with a lease-lost error if the generation is not
    /// the current one, or the run is no longer running.
    fn finish_run(
        &mut self,
        lease: &Lease,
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
        w: &Writer,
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
        w: &Writer,
    ) -> Result<Put, StoreError>;
    /// Store many candles of one series, in open_time order. Same result as
    /// `put_candle` for each candle, in input order. Implementations can
    /// batch round trips.
    fn put_candles(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        candles: &[SourceCandle],
        w: &Writer,
    ) -> Result<Vec<Put>, StoreError> {
        candles
            .iter()
            .map(|c| self.put_candle(asset_id, source, interval_s, c, w))
            .collect()
    }
    fn quality_event(
        &mut self,
        asset_id: Option<i16>,
        kind: &str,
        detail: &Value,
        w: &Writer,
    ) -> Result<(), StoreError>;
    /// Operational event. Not fenced: a worker that lost its lease must still
    /// be able to report it.
    fn system_event(&mut self, kind: &str, detail: &Value) -> Result<(), StoreError>;
    /// Returns false if the row exists already (same run, asset and horizon).
    fn insert_prediction(&mut self, lease: &Lease, p: &PredictionRow) -> Result<bool, StoreError>;
    /// Archive one source record. Same rules as `put_candle`: a changed
    /// payload is a new revision, never an overwrite.
    fn put_observation(&mut self, w: &Writer, o: &Observation) -> Result<Put, StoreError>;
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
        pub generation: i64,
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
        /// (source, dataset, record_key) -> payload revisions
        pub observations: BTreeMap<(String, String, String), Vec<Value>>,
        /// Make the next claim return this value (lease tests).
        pub force_claim: Option<Claim>,
        /// Simulate a takeover: when this many fenced writes have been made,
        /// another worker takes over the run that makes the next write.
        pub take_over_after_writes: Option<usize>,
        pub fenced_writes: usize,
    }

    impl MemStore {
        /// Another worker takes over `k`: its generation goes up by 1.
        pub fn take_over(&mut self, k: &str) {
            if let Some(r) = self.runs.get_mut(k) {
                r.generation += 1;
            }
        }

        fn fence(&mut self, w: &Writer) -> Result<(), StoreError> {
            let Writer::Run(l) = w else { return Ok(()) };
            if self.take_over_after_writes == Some(self.fenced_writes) {
                self.take_over_after_writes = None;
                self.take_over(&l.run_key);
            }
            self.fenced_writes += 1;
            match self.runs.get(&l.run_key) {
                Some(r) if r.status == "running" && r.generation == l.generation => Ok(()),
                _ => Err(StoreError(format!("{LEASE_LOST}: {}", l.run_key))),
            }
        }
    }

    impl Store for MemStore {
        fn claim_run(
            &mut self,
            k: &str,
            job: JobKind,
            slot: EpochMs,
            l: i32,
        ) -> Result<ClaimOutcome, StoreError> {
            if let Some(c) = self.force_claim.take() {
                return Ok(ClaimOutcome {
                    claim: c,
                    lease: None,
                });
            }
            let claim = match self.runs.get_mut(k) {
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
                            generation: 1,
                        },
                    );
                    Claim::Claimed
                }
                Some(r) if r.status == "succeeded" || r.status == "skipped" => Claim::Done,
                Some(r) if r.status == "running" => Claim::Busy,
                Some(r) if r.attempts >= 3 => Claim::Exhausted,
                Some(r) => {
                    r.attempts += 1;
                    r.status = "running";
                    r.generation += 1;
                    Claim::Retried
                }
            };
            let lease = claim.owns().then(|| Lease {
                run_key: k.into(),
                generation: self.runs[k].generation,
                lease_s: l,
            });
            Ok(ClaimOutcome { claim, lease })
        }
        fn finish_run(
            &mut self,
            lease: &Lease,
            s: RunStatus,
            w: Option<EpochMs>,
            e: Option<&str>,
        ) -> Result<(), StoreError> {
            let r = self
                .runs
                .get_mut(&lease.run_key)
                .ok_or_else(|| StoreError("no run".into()))?;
            if r.status != "running" || r.generation != lease.generation {
                return Err(StoreError(format!("{LEASE_LOST}: {}", lease.run_key)));
            }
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
                    generation: 0,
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
            w: &Writer,
        ) -> Result<(), StoreError> {
            self.fence(w)?;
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
            w: &Writer,
        ) -> Result<Put, StoreError> {
            self.fence(w)?;
            let k = w.run_key();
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
            w: &Writer,
        ) -> Result<(), StoreError> {
            self.fence(w)?;
            self.quality.push((id, kind.into(), d.clone()));
            Ok(())
        }
        fn system_event(&mut self, kind: &str, d: &Value) -> Result<(), StoreError> {
            self.system.push((kind.into(), d.clone()));
            Ok(())
        }
        fn insert_prediction(
            &mut self,
            lease: &Lease,
            p: &PredictionRow,
        ) -> Result<bool, StoreError> {
            self.fence(&Writer::Run(lease))?;
            if p.run_key != lease.run_key {
                return Err(StoreError("prediction run_key is not the lease run".into()));
            }
            let dup = self.predictions.iter().any(|q| {
                q.run_key == p.run_key && q.asset_id == p.asset_id && q.horizon == p.horizon
            });
            if !dup {
                self.predictions.push(p.clone());
            }
            Ok(!dup)
        }
        fn put_observation(&mut self, w: &Writer, o: &Observation) -> Result<Put, StoreError> {
            self.fence(w)?;
            let revs = self
                .observations
                .entry((o.source.into(), o.dataset.into(), o.record_key.into()))
                .or_default();
            Ok(match revs.last() {
                None => {
                    revs.push(o.payload.clone());
                    Put::Inserted
                }
                Some(p) if p == o.payload => Put::Unchanged,
                Some(_) => {
                    revs.push(o.payload.clone());
                    Put::Revised
                }
            })
        }
    }
}
