//! PostgreSQL store (Supabase or plain PostgreSQL 16).
//!
//! Connection: `CPX_DATABASE_URL` (never logged, never committed).
//! TLS: rustls, required. The server certificate and host name are always
//! verified. The trust roots are the operating-system store, or the PEM file
//! in `CPX_DB_CA_FILE` if it is set. A URL with `sslmode=prefer` (the driver
//! default) is changed to `require`, so there is no silent plaintext fallback.
//! Plaintext (`sslmode=disable`) is refused unless every host is a loopback
//! address or a Unix socket. The CI test database (a service container with
//! another host name) needs the cargo feature `plaintext-test-db`, which only
//! the CI test command enables.
//! The connecting role should be a member of `cpx_writer` and nothing more.
//!
//! Fencing: every write of a scheduled run starts a transaction with
//! `cpx.renew_lease(run_key, generation, lease_s)`. If another worker took
//! the run over, that call fails (SQLSTATE CPX01) and nothing is written.

use crate::store::{
    Claim, ClaimOutcome, Lease, Observation, PredictionRow, Put, RunStatus, Store, StoreError,
    Writer, LEASE_LOST,
};
use crate::CODE_VERSION;
use cpx_core::jobs::JobKind;
use cpx_core::EpochMs;
use cpx_ingest::hyperliquid::Instrument;
use cpx_ingest::SourceCandle;
use postgres::config::{Host, SslMode};
use postgres::{Client, Config, NoTls, Transaction};
use rustls::pki_types::pem::PemObject;
use rustls::pki_types::CertificateDer;
use serde_json::Value;
use std::collections::HashMap;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

/// SQLSTATE raised by `cpx.renew_lease` when the generation is not current.
pub const SQLSTATE_LEASE_LOST: &str = "CPX01";

fn e(err: postgres::Error) -> StoreError {
    // The driver error text has no password. Keep the SQLSTATE if any.
    match err.code() {
        Some(c) if c.code() == SQLSTATE_LEASE_LOST => {
            StoreError(format!("{LEASE_LOST}: {err} ({})", c.code()))
        }
        Some(c) => StoreError(format!("{} ({})", err, c.code())),
        None => StoreError(err.to_string()),
    }
}

fn is_loopback_host(h: &Host) -> bool {
    match h {
        Host::Unix(_) => true,
        Host::Tcp(name) => {
            name.eq_ignore_ascii_case("localhost")
                || name
                    .trim_start_matches('[')
                    .trim_end_matches(']')
                    .parse::<std::net::IpAddr>()
                    .is_ok_and(|ip| ip.is_loopback())
        }
    }
}

/// Decide the transport for a parsed URL. Returns true for plaintext.
/// `allow_remote_plaintext` is true only in builds with the
/// `plaintext-test-db` feature (the CI test command).
pub fn plaintext_policy(cfg: &Config, allow_remote_plaintext: bool) -> Result<bool, StoreError> {
    if cfg.get_ssl_mode() != SslMode::Disable {
        return Ok(false);
    }
    let local = !cfg.get_hosts().is_empty()
        && cfg.get_hosts().iter().all(is_loopback_host)
        && cfg.get_hostaddrs().iter().all(|a| a.is_loopback());
    if local || allow_remote_plaintext {
        Ok(true)
    } else {
        Err(StoreError(
            "sslmode=disable is allowed only for a loopback or Unix-socket host".into(),
        ))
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
        // Do not show the URL in the error: it can contain a password.
        let mut cfg: Config = url
            .parse()
            .map_err(|_| StoreError("CPX_DATABASE_URL is not a valid connection URL".into()))?;
        let client = if plaintext_policy(&cfg, cfg!(feature = "plaintext-test-db"))? {
            cfg.connect(NoTls).map_err(e)?
        } else {
            cfg.ssl_mode(SslMode::Require);
            let tls = tokio_postgres_rustls::MakeRustlsConnect::new(tls_config()?);
            cfg.connect(tls).map_err(e)?
        };
        Ok(Self { client })
    }

    /// Run `f` in one transaction. For a scheduled run, prove the lease
    /// generation first (and extend the lease). The row lock on the run is
    /// held until commit, so a takeover waits and then fences this worker.
    fn fenced<T>(
        &mut self,
        w: &Writer,
        f: impl FnOnce(&mut Transaction<'_>) -> Result<T, StoreError>,
    ) -> Result<T, StoreError> {
        let mut tx = self.client.transaction().map_err(e)?;
        if let Writer::Run(l) = w {
            tx.query_one(
                "select cpx.renew_lease($1, $2, $3)",
                &[&l.run_key, &l.generation, &l.lease_s],
            )
            .map_err(e)?;
        }
        let out = f(&mut tx)?;
        tx.commit().map_err(e)?;
        Ok(out)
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
    ) -> Result<ClaimOutcome, StoreError> {
        let row = self
            .client
            .query_one(
                "select c.result, c.lease_gen from cpx.claim_run($1, $2, $3, $4, $5) c",
                &[&run_key, &job.name(), &ts(slot), &CODE_VERSION, &lease_s],
            )
            .map_err(e)?;
        let claim = Claim::parse(row.get::<_, &str>(0))?;
        let lease = claim.owns().then(|| Lease {
            run_key: run_key.into(),
            generation: row.get::<_, i64>(1),
            lease_s,
        });
        Ok(ClaimOutcome { claim, lease })
    }

    fn finish_run(
        &mut self,
        lease: &Lease,
        status: RunStatus,
        watermark: Option<EpochMs>,
        error: Option<&str>,
    ) -> Result<(), StoreError> {
        let n = self
            .client
            .execute(
                "update cpx.job_runs set status = $2, finished_at = now(), watermark = $3, error = $4
                  where run_key = $1 and status = 'running' and lease_gen = $5",
                &[&lease.run_key, &status.as_str(), &watermark.map(ts), &error, &lease.generation],
            )
            .map_err(e)?;
        if n != 1 {
            return Err(StoreError(format!(
                "{LEASE_LOST}: run {} is not running with generation {}",
                lease.run_key, lease.generation
            )));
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
        w: &Writer,
    ) -> Result<(), StoreError> {
        let run_key = w.run_key().to_string();
        self.fenced(w, |tx| {
            tx.execute(
                "insert into cpx.instruments (asset_id, source, coin, base, quote, base_token_id, run_key)
                 values ($1, $2, $3, $4, $5, $6, $7)
                 on conflict (asset_id, source, coin, coalesce(base_token_id, '')) do nothing",
                &[&asset_id, &i.source(), &i.coin, &i.base, &i.quote, &i.base_token_id, &run_key],
            )
            .map_err(e)?;
            Ok(())
        })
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
        w: &Writer,
    ) -> Result<Put, StoreError> {
        let run_key = w.run_key().to_string();
        self.fenced(w, |tx| {
            // Decimal text goes to numeric without a float step.
            let row = tx
                .query_one(
                    "select cpx.put_candle($1, $2, $3, $4, $5::text::numeric, $6::text::numeric,
                                           $7::text::numeric, $8::text::numeric, $9::text::numeric, $10)",
                    &[&asset_id, &source, &interval_s, &ts(c.open_time), &c.open, &c.high, &c.low, &c.close, &c.volume, &run_key],
                )
                .map_err(e)?;
            Put::parse(row.get::<_, &str>(0))
        })
    }

    fn put_candles(
        &mut self,
        asset_id: i16,
        source: &str,
        interval_s: i32,
        candles: &[SourceCandle],
        w: &Writer,
    ) -> Result<Vec<Put>, StoreError> {
        // One round trip per 1,000 candles. The rows are applied in open_time
        // order by cpx.put_candle, so the rules are the same as one by one,
        // and two writers take the per-candle locks in the same order.
        if candles.windows(2).any(|p| p[0].open_time >= p[1].open_time) {
            return Err(StoreError(
                "put_candles: candles must be in strictly increasing open_time order".into(),
            ));
        }
        let run_key = w.run_key().to_string();
        self.fenced(w, |tx| {
        let mut out = Vec::with_capacity(candles.len());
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
        Ok(out)
        })
    }

    fn quality_event(
        &mut self,
        asset_id: Option<i16>,
        kind: &str,
        detail: &Value,
        w: &Writer,
    ) -> Result<(), StoreError> {
        self.fenced(w, |tx| {
            tx.execute(
                "insert into cpx.data_quality_events (asset_id, kind, detail) values ($1, $2, $3)",
                &[&asset_id, &kind, detail],
            )
            .map_err(e)?;
            Ok(())
        })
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

    fn insert_prediction(&mut self, lease: &Lease, p: &PredictionRow) -> Result<bool, StoreError> {
        if p.run_key != lease.run_key {
            return Err(StoreError("prediction run_key is not the lease run".into()));
        }
        let status = if p.probabilities.is_some() {
            "FORECAST"
        } else {
            "NO_PREDICTION"
        };
        let [d, n, u] = match p.probabilities {
            Some(x) => x.map(Some),
            None => [None; 3],
        };
        let rows = self.fenced(&Writer::Run(lease), |tx| {
            tx.execute(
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
            .map_err(e)
        })?;
        Ok(rows == 1)
    }

    fn put_observation(&mut self, w: &Writer, o: &Observation) -> Result<Put, StoreError> {
        let run_key = w.run_key().to_string();
        self.fenced(w, |tx| {
            let row = tx
                .query_one(
                    "select cpx.put_observation($1, $2, $3, $4::text::date, $5, $6, $7, $8)",
                    &[
                        &o.source,
                        &o.dataset,
                        &o.record_key,
                        &o.event_date,
                        &o.published_at.map(ts),
                        o.request,
                        o.payload,
                        &run_key,
                    ],
                )
                .map_err(e)?;
            Put::parse(row.get::<_, &str>(0))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn cfg(url: &str) -> Config {
        url.parse().unwrap()
    }

    #[test]
    fn plaintext_only_for_loopback_unless_test_feature() {
        for ok in [
            "postgresql://u@localhost/db?sslmode=disable",
            "postgresql://u@127.0.0.1:5432/db?sslmode=disable",
            "postgresql://u@[::1]:5432/db?sslmode=disable",
            "host=/var/run/postgresql user=u dbname=db sslmode=disable",
        ] {
            assert_eq!(plaintext_policy(&cfg(ok), false), Ok(true), "{ok}");
        }
        for bad in [
            "postgresql://u@db.example.supabase.co/db?sslmode=disable",
            "postgresql://u@pg:5432/db?sslmode=disable",
            "postgresql://u@10.0.0.5/db?sslmode=disable",
            "host=localhost hostaddr=10.0.0.5 user=u dbname=db sslmode=disable",
        ] {
            assert!(plaintext_policy(&cfg(bad), false).is_err(), "{bad}");
        }
        // The CI test build may use the service container host.
        assert_eq!(
            plaintext_policy(&cfg("postgresql://u@pg:5432/db?sslmode=disable"), true),
            Ok(true)
        );
    }

    #[test]
    fn tls_is_used_for_every_other_mode() {
        for url in [
            "postgresql://u@db.example.supabase.co/db",
            "postgresql://u@db.example.supabase.co/db?sslmode=prefer",
            "postgresql://u@db.example.supabase.co/db?sslmode=require",
            "postgresql://u@localhost/db",
        ] {
            assert_eq!(plaintext_policy(&cfg(url), true), Ok(false), "{url}");
        }
    }

    #[test]
    fn lease_lost_sqlstate_is_recognised() {
        let e = StoreError(format!("{LEASE_LOST}: x ({SQLSTATE_LEASE_LOST})"));
        assert!(e.is_lease_lost());
        assert!(!StoreError("other".into()).is_lease_lost());
    }
}
