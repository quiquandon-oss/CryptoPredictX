//! PostgreSQL store (Supabase or plain PostgreSQL 16).
//!
//! Connection: `CPX_DATABASE_URL` (never logged, never committed).
//! TLS: rustls, always on, except when the URL has `sslmode=disable`
//! (local test databases only). The trust roots are the operating-system
//! store, or the PEM file in `CPX_DB_CA_FILE` if it is set.
//! The connecting role should be a member of `cpx_writer` and nothing more.

use crate::store::{Claim, PredictionRow, Put, RunStatus, Store, StoreError};
use crate::CODE_VERSION;
use cpx_core::jobs::JobKind;
use cpx_core::EpochMs;
use cpx_ingest::hyperliquid::Instrument;
use cpx_ingest::SourceCandle;
use postgres::{Client, NoTls};
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::CertificateDer;
use serde_json::Value;
use std::collections::HashMap;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

fn e(err: postgres::Error) -> StoreError {
    // The driver error text has no password. Keep the SQLSTATE if any.
    match err.code() {
        Some(c) => StoreError(format!("{} ({})", err, c.code())),
        None => StoreError(err.to_string()),
    }
}

fn ts(ms: EpochMs) -> SystemTime {
    if ms >= 0 {
        UNIX_EPOCH + Duration::from_millis(ms as u64)
    } else {
        UNIX_EPOCH - Duration::from_millis(ms.unsigned_abs())
    }
}

fn ms(t: SystemTime) -> EpochMs {
    match t.duration_since(UNIX_EPOCH) {
        Ok(d) => d.as_millis() as EpochMs,
        Err(e) => -(e.duration().as_millis() as EpochMs),
    }
}

fn tls_config() -> Result<rustls::ClientConfig, StoreError> {
    let mut roots = rustls::RootCertStore::empty();
    match std::env::var_os("CPX_DB_CA_FILE") {
        Some(path) => {
            for c in CertificateDer::pem_file_iter(&path)
                .map_err(|e| StoreError(format!("CPX_DB_CA_FILE: {e}")))?
            {
                let c = c.map_err(|e| StoreError(format!("CPX_DB_CA_FILE: {e}")))?;
                roots
                    .add(c)
                    .map_err(|e| StoreError(format!("CPX_DB_CA_FILE: {e}")))?;
            }
        }
        None => {
            for c in rustls_native_certs::load_native_certs().certs {
                let _ = roots.add(c);
            }
        }
    }
    if roots.is_empty() {
        return Err(StoreError("no TLS trust roots".into()));
    }
    // rustls 0.23.48+ marks the ring provider deprecated because it has no
    // post-quantum key exchange. The aws-lc-rs provider needs a C and CMake
    // build in CI. Review item for QUI-43: change provider before production.
    #[allow(deprecated)]
    let provider = rustls::crypto::ring::default_provider();
    Ok(rustls::ClientConfig::builder_with_provider(provider.into())
        .with_safe_default_protocol_versions()
        .map_err(|e| StoreError(e.to_string()))?
        .with_root_certificates(roots)
        .with_no_client_auth())
}

/// Candles per statement in `put_candles`.
pub const PUT_BATCH: usize = 1000;

pub struct PgStore {
    client: Client,
}

impl PgStore {
    pub fn connect(url: &str) -> Result<Self, StoreError> {
        let client = if url.contains("sslmode=disable") {
            Client::connect(url, NoTls).map_err(e)?
        } else {
            let tls = tokio_postgres_rustls::MakeRustlsConnect::new(tls_config()?);
            Client::connect(url, tls).map_err(e)?
        };
        Ok(Self { client })
    }

    pub fn from_env() -> Result<Self, StoreError> {
        let url = std::env::var("CPX_DATABASE_URL")
            .map_err(|_| StoreError("CPX_DATABASE_URL is not set".into()))?;
        Self::connect(&url)
    }

    pub fn client(&mut self) -> &mut Client {
        &mut self.client
    }
}

impl Store for PgStore {
    fn claim_run(
        &mut self,
        run_key: &str,
        job: JobKind,
        slot: EpochMs,
        lease_s: i32,
    ) -> Result<Claim, StoreError> {
        let row = self
            .client
            .query_one(
                "select cpx.claim_run($1, $2, $3, $4, $5)",
                &[&run_key, &job.name(), &ts(slot), &CODE_VERSION, &lease_s],
            )
            .map_err(e)?;
        Claim::parse(row.get::<_, &str>(0))
    }

    fn finish_run(
        &mut self,
        run_key: &str,
        status: RunStatus,
        watermark: Option<EpochMs>,
        error: Option<&str>,
    ) -> Result<(), StoreError> {
        let n = self
            .client
            .execute(
                "update cpx.job_runs set status = $2, finished_at = now(), watermark = $3, error = $4
                  where run_key = $1 and status = 'running'",
                &[&run_key, &status.as_str(), &watermark.map(ts), &error],
            )
            .map_err(e)?;
        if n != 1 {
            return Err(StoreError(format!("run {run_key} is not running")));
        }
        Ok(())
    }

    fn record_skipped(
        &mut self,
        run_key: &str,
        job: JobKind,
        slot: EpochMs,
        reason: &str,
    ) -> Result<bool, StoreError> {
        let n = self
            .client
            .execute(
                "insert into cpx.job_runs (run_key, job, slot_start, started_at, finished_at, status, code_version, error)
                 values ($1, $2, $3, now(), now(), 'skipped', $4, $5)
                 on conflict (run_key) do nothing",
                &[&run_key, &job.name(), &ts(slot), &CODE_VERSION, &reason],
            )
            .map_err(e)?;
        Ok(n == 1)
    }

    fn last_slot(&mut self, job: JobKind) -> Result<Option<EpochMs>, StoreError> {
        let row = self
            .client
            .query_one(
                "select max(slot_start) from cpx.job_runs where job = $1",
                &[&job.name()],
            )
            .map_err(e)?;
        Ok(row.get::<_, Option<SystemTime>>(0).map(ms))
    }

    fn ensure_assets(
        &mut self,
        assets: &[(&str, &str)],
    ) -> Result<HashMap<String, i16>, StoreError> {
        let mut out = HashMap::new();
        for (sym, name) in assets {
            self.client
                .execute(
                    "insert into cpx.assets (symbol, name) values ($1, $2) on conflict (symbol) do nothing",
                    &[sym, name],
                )
                .map_err(e)?;
            let row = self
                .client
                .query_one("select asset_id from cpx.assets where symbol = $1", &[sym])
                .map_err(e)?;
            out.insert(sym.to_string(), row.get::<_, i16>(0));
        }
        Ok(out)
    }

    fn record_instrument(
        &mut self,
        asset_id: i16,
        i: &Instrument,
        run_key: &str,
    ) -> Result<(), StoreError> {
        self.client
            .execute(
                "insert into cpx.instruments (asset_id, source, coin, base, quote, base_token_id, run_key)
                 values ($1, $2, $3, $4, $5, $6, $7)
                 on conflict (asset_id, source, coin, coalesce(base_token_id, '')) do nothing",
                &[&asset_id, &i.source(), &i.coin, &i.base, &i.quote, &i.base_token_id, &run_key],
            )
            .map_err(e)?;
        Ok(())
    }

    fn latest_open_time(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
    ) -> Result<Option<EpochMs>, StoreError> {
        let row = self
            .client
            .query_one(
                "select max(open_time) from cpx.market_candles
                  where asset_id = $1 and source = $2 and interval_s = $3",
                &[&asset_id, &source, &interval_s],
            )
            .map_err(e)?;
        Ok(row.get::<_, Option<SystemTime>>(0).map(ms))
    }

    fn put_candle(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        c: &SourceCandle,
        run_key: &str,
    ) -> Result<Put, StoreError> {
        // Decimal text goes to numeric without a float step.
        let row = self
            .client
            .query_one(
                "select cpx.put_candle($1, $2, $3, $4, $5::text::numeric, $6::text::numeric,
                                       $7::text::numeric, $8::text::numeric, $9::text::numeric, $10)",
                &[&asset_id, &source, &interval_s, &ts(c.open_time), &c.open, &c.high, &c.low, &c.close, &c.volume, &run_key],
            )
            .map_err(e)?;
        Put::parse(row.get::<_, &str>(0))
    }

    fn put_candles(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        candles: &[SourceCandle],
        run_key: &str,
    ) -> Result<Vec<Put>, StoreError> {
        // One round trip per 1,000 candles. The rows are applied in open_time
        // order by cpx.put_candle, so the rules are the same as one by one.
        let mut out = Vec::with_capacity(candles.len());
        let mut tx = self.client.transaction().map_err(e)?;
        for chunk in candles.chunks(PUT_BATCH) {
            let t: Vec<SystemTime> = chunk.iter().map(|c| ts(c.open_time)).collect();
            let col = |f: fn(&SourceCandle) -> &String| -> Vec<&str> {
                chunk.iter().map(|c| f(c).as_str()).collect()
            };
            let (o, h, l, c, v) = (
                col(|c| &c.open),
                col(|c| &c.high),
                col(|c| &c.low),
                col(|c| &c.close),
                col(|c| &c.volume),
            );
            let rows = tx
                .query(
                    "select cpx.put_candle($1, $2, $3, u.t, u.o::numeric, u.h::numeric,
                                           u.l::numeric, u.c::numeric, u.v::numeric, $4)
                       from unnest($5::timestamptz[], $6::text[], $7::text[], $8::text[],
                                   $9::text[], $10::text[]) with ordinality as u(t, o, h, l, c, v, n)
                      order by u.n",
                    &[&asset_id, &source, &interval_s, &run_key, &t, &o, &h, &l, &c, &v],
                )
                .map_err(e)?;
            if rows.len() != chunk.len() {
                return Err(StoreError("put_candles: row count mismatch".into()));
            }
            for r in rows {
                out.push(Put::parse(r.get::<_, &str>(0))?);
            }
        }
        tx.commit().map_err(e)?;
        Ok(out)
    }

    fn quality_event(
        &mut self,
        asset_id: Option<i16>,
        kind: &str,
        detail: &Value,
    ) -> Result<(), StoreError> {
        self.client
            .execute(
                "insert into cpx.data_quality_events (asset_id, kind, detail) values ($1, $2, $3)",
                &[&asset_id, &kind, detail],
            )
            .map_err(e)?;
        Ok(())
    }

    fn system_event(&mut self, kind: &str, detail: &Value) -> Result<(), StoreError> {
        self.client
            .execute(
                "insert into cpx.system_events (kind, detail) values ($1, $2)",
                &[&kind, detail],
            )
            .map_err(e)?;
        Ok(())
    }

    fn insert_prediction(&mut self, p: &PredictionRow) -> Result<bool, StoreError> {
        let status = if p.probabilities.is_some() {
            "FORECAST"
        } else {
            "NO_PREDICTION"
        };
        let [d, n, u] = match p.probabilities {
            Some(x) => x.map(Some),
            None => [None; 3],
        };
        let rows = self
            .client
            .execute(
                "insert into cpx.predictions (run_key, asset_id, horizon, status, created_at,
                    information_cutoff, p_down, p_neutral, p_up, confidence, model_version,
                    data_quality, reason)
                 values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                 on conflict (run_key, asset_id, horizon) do nothing",
                &[
                    &p.run_key,
                    &p.asset_id,
                    &p.horizon,
                    &status,
                    &ts(p.created_at),
                    &ts(p.information_cutoff),
                    &d,
                    &n,
                    &u,
                    &p.confidence,
                    &p.model_version,
                    &p.data_quality,
                    &p.reason,
                ],
            )
            .map_err(e)?;
        Ok(rows == 1)
    }
}
