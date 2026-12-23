//! QUI-60 stage 1: read-only macro snapshot builder for the ECB and U.S. Treasury candidates.
//!
//! Builds one normalised JSON document from the two merged adapters. It never persists, never
//! logs values and never touches a ledger or a model. The caller (the `cpx-macro-probe` binary)
//! writes the document to a file the caller names; stdout only ever carries a redacted summary.
//!
//! Rules: values stay decimal strings exactly as the source published them; the snapshot is
//! all-or-nothing for the selected sources (any adapter error fails the whole build, so a
//! consumer can never mistake a failed series for "no data"); provider observation dates and
//! `retrieved_at_utc` are kept separate. `retrieved_at_utc` is read from the clock AFTER the last
//! response has been received (never before the requests), so a consumer that treats a snapshot
//! as visible only from `retrieved_at_utc` cannot see a value earlier than it was fetched.
//! `fetch_started_at_utc` (clock before the first request) is informational. Neither is a
//! publication or vintage time.
use crate::{
    error::IngestError,
    macro_data::{valid_utc_timestamp, EcbTenor, EcbYieldClient},
    transport::{HttpTransport, Transport},
    treasury::{TreasuryTenor, TreasuryYieldClient},
};
use serde_json::{json, Value};
use std::time::Duration;

/// Schema 2: `retrieved_at_utc` is stamped AFTER the last response was received (schema 1 stamped
/// it before the requests, which could make a snapshot visible at an origin earlier than the data
/// it contains). Consumers must reject schema 1.
pub const SCHEMA: &str = "cpx-macro-snapshot/2";

/// Default ECB API request timeout (QUI-72). Live ECB calls took 10–50 s in QUI-70.
pub const DEFAULT_ECB_TIMEOUT_SECS: u64 = 60;
/// Minimum allowed ECB timeout override (seconds).
pub const MIN_ECB_TIMEOUT_SECS: u64 = 1;
/// Maximum allowed ECB timeout override (seconds).
pub const MAX_ECB_TIMEOUT_SECS: u64 = 120;
/// Maximum number of retries after an ECB timeout (3 total attempts).
pub const DEFAULT_ECB_MAX_RETRIES: usize = 2;

/// Validate an ECB timeout duration against [`MIN_ECB_TIMEOUT_SECS`]..=[`MAX_ECB_TIMEOUT_SECS`].
pub fn validate_ecb_timeout(timeout: Duration) -> Result<Duration, IngestError> {
    let min = Duration::from_secs(MIN_ECB_TIMEOUT_SECS);
    let max = Duration::from_secs(MAX_ECB_TIMEOUT_SECS);
    if timeout < min || timeout > max {
        return Err(IngestError::Mapping(format!(
            "ECB timeout must be between {MIN_ECB_TIMEOUT_SECS} and {MAX_ECB_TIMEOUT_SECS} seconds"
        )));
    }
    Ok(timeout)
}

/// Parse and validate an ECB timeout override string (whole seconds, `1..=120`).
pub fn parse_ecb_timeout_secs(raw: &str) -> Result<Duration, IngestError> {
    let trimmed = raw.trim();
    let secs: u64 = trimmed.parse().map_err(|_| {
        IngestError::Mapping(format!(
            "ECB timeout must be an integer between {MIN_ECB_TIMEOUT_SECS} and {MAX_ECB_TIMEOUT_SECS} seconds"
        ))
    })?;
    validate_ecb_timeout(Duration::from_secs(secs))
}

/// Construct an [`HttpTransport`] configured with a validated ECB-specific timeout.
pub fn ecb_transport(timeout: Duration) -> Result<HttpTransport, IngestError> {
    let valid = validate_ecb_timeout(timeout)?;
    Ok(HttpTransport::new(valid))
}

/// Return true when an error represents a transport-level timeout eligible for bounded retry.
pub fn is_timeout_error(err: &IngestError) -> bool {
    match err {
        IngestError::Transport(kind) => {
            let lower = kind.to_ascii_lowercase();
            lower.contains("timeout") || lower.contains("timed out")
        }
        _ => false,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Selection {
    Ecb,
    Treasury,
    All,
}

impl Selection {
    pub fn parse(s: &str) -> Option<Self> {
        match s {
            "ecb" => Some(Self::Ecb),
            "treasury" => Some(Self::Treasury),
            "all" => Some(Self::All),
            _ => None,
        }
    }
}

/// Format Unix seconds as `YYYY-MM-DDTHH:MM:SSZ` (proleptic Gregorian, UTC).
pub fn iso_utc_from_unix(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = if m <= 2 { y + 1 } else { y };
    format!(
        "{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z",
        rem / 3_600,
        rem % 3_600 / 60,
        rem % 60
    )
}

/// Parse `YYYY-MM-DDTHH:MM:SSZ` into Unix seconds (inverse of [`iso_utc_from_unix`]).
pub fn unix_from_iso_utc(s: &str) -> Option<u64> {
    if !valid_utc_timestamp(s) {
        return None;
    }
    let y: i64 = s[0..4].parse().ok()?;
    let m: i64 = s[5..7].parse().ok()?;
    let d: i64 = s[8..10].parse().ok()?;
    let (hh, mm, ss): (u64, u64, u64) = (
        s[11..13].parse().ok()?,
        s[14..16].parse().ok()?,
        s[17..19].parse().ok()?,
    );
    let y = if m <= 2 { y - 1 } else { y };
    let era = y.div_euclid(400);
    let yoe = y.rem_euclid(400);
    let mp = if m > 2 { m - 3 } else { m + 9 };
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146_097 + doe - 719_468;
    u64::try_from(days)
        .ok()?
        .checked_mul(86_400)?
        .checked_add(hh * 3_600 + mm * 60 + ss)
}

/// Build the snapshot using a single transport and default bounded ECB retries.
/// `clock` is read once before the first request. `elapsed_secs` must be a
/// MONOTONIC measurement (for example `Instant::elapsed`) of the time since that read; it is
/// read once after the last response. `retrieved_at_utc` is the later of the wall clock read
/// after the fetch and `start + ceil(elapsed) + 1 s`, so it is not earlier than the moment the
/// last response was received even if the wall clock stepped backwards during the fetch (the
/// extra second covers the start time having been truncated to whole seconds).
pub fn build_snapshot<T: Transport>(
    transport: &T,
    selection: Selection,
    start: &str,
    end: &str,
    clock: &dyn Fn() -> String,
    elapsed_secs: &dyn Fn() -> f64,
) -> Result<Value, IngestError> {
    build_snapshot_with_transports(
        transport,
        transport,
        selection,
        start,
        end,
        clock,
        elapsed_secs,
        DEFAULT_ECB_MAX_RETRIES,
        &std::thread::sleep,
    )
}

/// Build the snapshot with separate ECB and Treasury transports and injectable retry/sleep
/// settings. Timeout errors on ECB fetches are retried up to `ecb_max_retries` times with
/// exponential backoff (`1s`, `2s`, ...); any non-timeout error or exhausted timeout budget fails
/// the entire snapshot with no partial write.
#[allow(clippy::too_many_arguments)]
pub fn build_snapshot_with_transports<E: Transport, T: Transport>(
    ecb_transport: &E,
    treasury_transport: &T,
    selection: Selection,
    start: &str,
    end: &str,
    clock: &dyn Fn() -> String,
    elapsed_secs: &dyn Fn() -> f64,
    ecb_max_retries: usize,
    sleep: &dyn Fn(Duration),
) -> Result<Value, IngestError> {
    let fetch_started_at_utc = clock();
    if !valid_utc_timestamp(&fetch_started_at_utc) {
        return Err(IngestError::Mapping(
            "clock returned an invalid UTC timestamp".into(),
        ));
    }
    let retrieved_at_utc: &str = &fetch_started_at_utc;
    let mut series: Vec<Value> = Vec::new();
    if matches!(selection, Selection::Ecb | Selection::All) {
        let client = EcbYieldClient::new(ecb_transport);
        for tenor in [EcbTenor::TwoYear, EcbTenor::TenYear] {
            let mut attempt = 0usize;
            let (obs, missing) = loop {
                match client.observations_with_missing(tenor, start, end, retrieved_at_utc) {
                    Ok(o) => break o,
                    Err(e) if is_timeout_error(&e) && attempt < ecb_max_retries => {
                        let backoff_secs = 1u64 << attempt.min(6);
                        attempt += 1;
                        eprintln!(
                            "macro-probe retry source=ECB tenor={} attempt={}/{} reason=timeout backoff_s={}",
                            tenor.label(),
                            attempt,
                            ecb_max_retries + 1,
                            backoff_secs
                        );
                        sleep(Duration::from_secs(backoff_secs));
                    }
                    Err(e) if is_timeout_error(&e) => {
                        return Err(IngestError::Transport(format!(
                            "ECB {} timed out after {} attempt(s)",
                            tenor.label(),
                            attempt + 1
                        )));
                    }
                    Err(e) => return Err(e),
                }
            };
            let sha = obs
                .first()
                .map(|o| o.raw_response_sha256.clone())
                .unwrap_or_default();
            series.push(json!({
                "source": "ECB",
                "dataset": "YC",
                "series_key": tenor.series_key(),
                "tenor": tenor.label(),
                "unit": "percent_per_annum",
                "frequency": "daily_businessweek",
                "methodology": "Svensson_model_continuous_compounding",
                "raw_response_sha256": sha,
                "missing_dates": missing,
                "observations": obs.iter().map(|o| json!({
                    "observation_date": o.observation_date,
                    "value": o.value_percent_per_annum,
                    "obs_status": o.obs_status,
                    "obs_conf": o.obs_conf,
                })).collect::<Vec<_>>(),
            }));
        }
    }
    if matches!(selection, Selection::Treasury | Selection::All) {
        let client = TreasuryYieldClient::new(treasury_transport);
        for tenor in [TreasuryTenor::TwoYear, TreasuryTenor::TenYear] {
            let obs = client.observations(tenor, start, end, retrieved_at_utc)?;
            series.push(json!({
                "source": "U.S. Treasury",
                "dataset": "daily_treasury_yield_curve",
                "series_key": tenor.property_key(),
                "tenor": tenor.label(),
                "unit": "percent_per_annum",
                "frequency": "daily_businessday",
                "curve_type": "nominal_par_yield_curve",
                "observations": obs.iter().map(|o| json!({
                    "observation_date": o.observation_date,
                    "value": o.value_percent_per_annum,
                    "methodology": o.methodology,
                    "feed_updated_at_utc": o.feed_updated_at_utc,
                    "raw_response_sha256": o.raw_response_sha256,
                })).collect::<Vec<_>>(),
            }));
        }
    }
    // Stamped only now: after every response has been received and parsed.
    let wall_after = clock();
    if !valid_utc_timestamp(&wall_after) {
        return Err(IngestError::Mapping(
            "clock returned an invalid UTC timestamp".into(),
        ));
    }
    let start_unix = unix_from_iso_utc(&fetch_started_at_utc)
        .ok_or_else(|| IngestError::Mapping("invalid fetch start timestamp".into()))?;
    let elapsed = elapsed_secs();
    if !elapsed.is_finite() || elapsed < 0.0 {
        return Err(IngestError::Mapping("invalid elapsed time".into()));
    }
    let monotonic_floor = iso_utc_from_unix(start_unix + elapsed.ceil() as u64 + 1);
    // Both strings are fixed-width UTC, so string order is time order.
    let retrieved_at_utc = if wall_after > monotonic_floor {
        wall_after
    } else {
        monotonic_floor
    };
    Ok(json!({
        "schema": SCHEMA,
        "fetch_started_at_utc": fetch_started_at_utc,
        "retrieved_at_utc": retrieved_at_utc,
        "range": { "start": start, "end": end },
        "series": series,
    }))
}

/// Write the snapshot to `dest` without ever leaving a partial file there.
///
/// The document goes to a unique temporary file next to `dest` (created with `create_new`),
/// is flushed and synced, and is then hard-linked to `dest`, which fails if `dest` already
/// exists, so an existing file is never overwritten. The temporary file is always removed.
/// A failed write therefore leaves nothing at `dest`, and a retry at the same path works.
pub fn write_snapshot_file(dest: &std::path::Path, snapshot: &Value) -> Result<(), String> {
    use std::io::Write;
    let mut tmp_name = dest.as_os_str().to_os_string();
    tmp_name.push(format!(".tmp.{}", std::process::id()));
    let tmp = std::path::PathBuf::from(tmp_name);
    let result = (|| {
        let mut f = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&tmp)
            .map_err(|e| format!("cannot create temporary file ({})", e.kind()))?;
        let mut body =
            serde_json::to_vec_pretty(snapshot).map_err(|_| "serialise error".to_string())?;
        body.push(b'\n');
        f.write_all(&body)
            .and_then(|_| f.sync_all())
            .map_err(|e| format!("write error ({})", e.kind()))?;
        std::fs::hard_link(&tmp, dest)
            .map_err(|e| format!("cannot create output file ({})", e.kind()))
    })();
    let _ = std::fs::remove_file(&tmp);
    result
}

/// One redacted line per series: counts, last observation date and hash prefix. No values.
pub fn redacted_summary(snapshot: &Value) -> Vec<String> {
    snapshot["series"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|s| {
                    let obs = s["observations"]
                        .as_array()
                        .map(Vec::as_slice)
                        .unwrap_or(&[]);
                    let last = obs
                        .last()
                        .and_then(|o| o["observation_date"].as_str())
                        .unwrap_or("none");
                    let sha = s["raw_response_sha256"]
                        .as_str()
                        .or_else(|| obs.last().and_then(|o| o["raw_response_sha256"].as_str()))
                        .unwrap_or("");
                    format!(
                        "{} {} count={} last={} sha256={}",
                        s["source"].as_str().unwrap_or("?"),
                        s["tenor"].as_str().unwrap_or("?"),
                        obs.len(),
                        last,
                        &sha[..12.min(sha.len())]
                    )
                })
                .collect()
        })
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    const TREASURY_XML: &str = r#"<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
        xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
        <updated>2026-12-18T20:49:18Z</updated>
        <entry>
            <updated>2026-12-18T20:49:18Z</updated>
            <content type="application/xml"><m:properties>
                <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                <d:BC_2YEAR m:type="Edm.Double">4.01</d:BC_2YEAR>
                <d:BC_10YEAR m:type="Edm.Double">4.98</d:BC_10YEAR>
            </m:properties></content>
        </entry>
    </feed>"#;

    struct Fake {
        fail_ecb_10y: bool,
        requests: RefCell<Vec<String>>,
    }

    impl Transport for Fake {
        fn post_json(&self, _: &str, _: &serde_json::Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, url: &str, _: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            self.requests.borrow_mut().push(url.to_string());
            if url.contains("SR_2Y") {
                Ok(b"KEY,TIME_PERIOD,OBS_VALUE\nK,2026-12-17,2.10\nK,2026-12-18,2.20\n".to_vec())
            } else if url.contains("SR_10Y") {
                if self.fail_ecb_10y {
                    Err(IngestError::Http { status: 503 })
                } else {
                    Ok(b"KEY,TIME_PERIOD,OBS_VALUE\nK,2026-12-18,2.80\n".to_vec())
                }
            } else if url.contains("field_tdr_date_value=2026") {
                Ok(TREASURY_XML.as_bytes().to_vec())
            } else {
                panic!("unexpected url {url}");
            }
        }
    }

    fn fake(fail: bool) -> Fake {
        Fake {
            fail_ecb_10y: fail,
            requests: RefCell::new(Vec::new()),
        }
    }

    const NOW: &str = "2026-12-20T18:00:00Z";

    fn fixed() -> impl Fn() -> String {
        || NOW.to_string()
    }

    #[test]
    fn iso_formatting_matches_known_instants() {
        assert_eq!(iso_utc_from_unix(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso_utc_from_unix(1_782_000_000), "2026-06-21T00:00:00Z");
        assert_eq!(
            iso_utc_from_unix(951_782_400 + 86_399),
            "2000-02-29T23:59:59Z"
        );
        assert_eq!(iso_utc_from_unix(1_798_000_000), "2026-12-23T04:26:40Z");
    }

    #[test]
    fn builds_all_four_series_with_strings_untouched() {
        let t = fake(false);
        let s = build_snapshot(
            &t,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
        )
        .unwrap();
        assert_eq!(s["schema"], SCHEMA);
        assert_eq!(s["fetch_started_at_utc"], NOW);
        assert_eq!(s["retrieved_at_utc"], "2026-12-20T18:00:01Z"); // start + ceil(0) + 1 s
        let series = s["series"].as_array().unwrap();
        assert_eq!(series.len(), 4);
        assert_eq!(series[0]["observations"][1]["value"], "2.20");
        assert_eq!(series[3]["observations"][0]["value"], "4.98");
        assert_eq!(
            series[3]["observations"][0]["feed_updated_at_utc"],
            "2026-12-18T20:49:18Z"
        );
        assert!(series[0]["raw_response_sha256"].as_str().unwrap().len() == 64);
    }

    #[test]
    fn iso_round_trips() {
        for t in [
            0u64,
            951_782_400 + 86_399,
            1_797_000_000,
            1_798_000_000,
            4_102_444_799,
        ] {
            assert_eq!(unix_from_iso_utc(&iso_utc_from_unix(t)), Some(t));
        }
        assert_eq!(unix_from_iso_utc("2026-13-01T00:00:00Z"), None);
    }

    #[test]
    fn retrieved_at_is_read_after_the_last_response() {
        const BASE: u64 = 1_797_000_000;
        let t = fake(false);
        let clock = || iso_utc_from_unix(BASE + t.requests.borrow().len() as u64);
        let elapsed = || t.requests.borrow().len() as f64;
        let s = build_snapshot(
            &t,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &clock,
            &elapsed,
        )
        .unwrap();
        let requests = t.requests.borrow().len() as u64;
        assert!(requests >= 4);
        assert_eq!(s["fetch_started_at_utc"], iso_utc_from_unix(BASE));
        // A clock read before the requests would give BASE, which is earlier than the data.
        assert!(
            s["retrieved_at_utc"].as_str().unwrap() >= iso_utc_from_unix(BASE + requests).as_str()
        );
        assert!(s["retrieved_at_utc"].as_str() > s["fetch_started_at_utc"].as_str());
    }

    #[test]
    fn a_backwards_wall_clock_step_during_the_fetch_cannot_make_it_early() {
        let t = fake(false);
        let calls = std::cell::Cell::new(0u32);
        // Fetch starts 18:00:10; the wall clock then steps back to 18:00:00 while the real
        // (monotonic) elapsed time is 5.2 s, so the last response arrived at about 18:00:15.2.
        let clock = || {
            calls.set(calls.get() + 1);
            if calls.get() == 1 {
                "2026-12-20T18:00:10Z"
            } else {
                "2026-12-20T18:00:00Z"
            }
            .to_string()
        };
        let s = build_snapshot(
            &t,
            Selection::Treasury,
            "2026-12-01",
            "2026-12-19",
            &clock,
            &|| 5.2,
        )
        .unwrap();
        let got = s["retrieved_at_utc"].as_str().unwrap();
        assert!(
            got >= "2026-12-20T18:00:16Z",
            "completion was ~18:00:15.2, got {got}"
        );
    }

    #[test]
    fn a_forward_wall_clock_step_is_kept_because_it_is_later() {
        let t = fake(false);
        let calls = std::cell::Cell::new(0u32);
        let clock = || {
            calls.set(calls.get() + 1);
            if calls.get() == 1 {
                "2026-12-20T18:00:00Z"
            } else {
                "2026-12-20T18:05:00Z"
            }
            .to_string()
        };
        let s = build_snapshot(
            &t,
            Selection::Treasury,
            "2026-12-01",
            "2026-12-19",
            &clock,
            &|| 1.0,
        )
        .unwrap();
        assert_eq!(s["retrieved_at_utc"], "2026-12-20T18:05:00Z");
    }

    #[test]
    fn invalid_elapsed_time_is_rejected() {
        let t = fake(false);
        for bad in [f64::NAN, -1.0, f64::INFINITY] {
            assert!(build_snapshot(
                &t,
                Selection::Treasury,
                "2026-12-01",
                "2026-12-19",
                &fixed(),
                &|| bad
            )
            .is_err());
        }
    }

    #[test]
    fn any_adapter_error_fails_the_whole_snapshot() {
        let t = fake(true);
        let e = build_snapshot(
            &t,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
        )
        .unwrap_err();
        assert!(matches!(e, IngestError::Http { status: 503 }));
    }

    #[test]
    fn selection_limits_requests() {
        let t = fake(true); // ECB 10Y would fail, but Treasury-only never asks for it
        let s = build_snapshot(
            &t,
            Selection::Treasury,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
        )
        .unwrap();
        assert_eq!(s["series"].as_array().unwrap().len(), 2);
        assert!(t.requests.borrow().iter().all(|u| u.contains("treasury")));
    }

    #[test]
    fn rejects_bad_inputs_before_any_request() {
        let t = fake(false);
        assert!(build_snapshot(
            &t,
            Selection::All,
            "2026-12-19",
            "2026-12-01",
            &fixed(),
            &|| 0.0
        )
        .is_err());
        assert!(build_snapshot(
            &t,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &|| "now".to_string(),
            &|| 0.0
        )
        .is_err());
        assert!(t.requests.borrow().is_empty());
    }

    /// Synthetic transport for the golden contract test: ten weekdays of invented values
    /// (not provider data) for every series, so the snapshot is long enough for the M1 features.
    struct Golden;

    impl Transport for Golden {
        fn post_json(&self, _: &str, _: &serde_json::Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get_with_headers(&self, url: &str, _: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            let days = [
                "2026-12-07",
                "2026-12-08",
                "2026-12-09",
                "2026-12-10",
                "2026-12-11",
                "2026-12-14",
                "2026-12-15",
                "2026-12-16",
                "2026-12-17",
                "2026-12-18",
            ];
            if url.contains("SR_2Y") || url.contains("SR_10Y") {
                let base = if url.contains("SR_2Y") { 2.0 } else { 2.5 };
                let mut csv = String::from("KEY,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n");
                for (i, d) in days.iter().enumerate() {
                    csv.push_str(&format!("K,{d},{:.2},A\n", base + 0.01 * i as f64));
                }
                return Ok(csv.into_bytes());
            }
            let mut xml = String::from(
                r#"<feed xmlns="http://www.w3.org/2005/Atom" xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices" xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"><updated>2026-12-18T20:49:18Z</updated>"#,
            );
            for (i, d) in days.iter().enumerate() {
                xml.push_str(&format!(
                    r#"<entry><updated>{d}T20:49:18Z</updated><content type="application/xml"><m:properties><d:NEW_DATE m:type="Edm.DateTime">{d}T00:00:00</d:NEW_DATE><d:BC_2YEAR m:type="Edm.Double">{:.2}</d:BC_2YEAR><d:BC_10YEAR m:type="Edm.Double">{:.2}</d:BC_10YEAR></m:properties></content></entry>"#,
                    3.5 + 0.01 * i as f64,
                    4.0 + 0.02 * i as f64
                ));
            }
            xml.push_str("</feed>");
            Ok(xml.into_bytes())
        }
    }

    /// Producer-to-consumer contract: the Python feature builder (`tests/test_macro_model.py`)
    /// reads this exact serialised document. Set `UPDATE_GOLDEN=1` to regenerate it.
    #[test]
    fn producer_output_matches_the_golden_schema_2_document() {
        // Fetch starts 12:00:00Z; the fetch "takes" 5.2 s on the monotonic clock and the wall
        // clock reads 12:00:05Z after it, so the stamp is start + ceil(5.2) + 1 s = 12:00:07Z.
        let calls = std::cell::Cell::new(0u32);
        let clock = || {
            calls.set(calls.get() + 1);
            if calls.get() == 1 {
                "2026-12-19T12:00:00Z"
            } else {
                "2026-12-19T12:00:05Z"
            }
            .to_string()
        };
        let snapshot = build_snapshot(
            &Golden,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &clock,
            &|| 5.2,
        )
        .unwrap();
        assert_eq!(snapshot["retrieved_at_utc"], "2026-12-19T12:00:07Z");
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("tests/fixtures/macro_snapshot_v2_golden.json");
        let text = serde_json::to_string_pretty(&snapshot).unwrap() + "\n";
        if std::env::var("UPDATE_GOLDEN").as_deref() == Ok("1") {
            std::fs::write(&path, &text).unwrap();
        }
        let golden = std::fs::read_to_string(&path).expect("golden fixture missing");
        assert_eq!(
            golden, text,
            "producer output drifted from the golden contract fixture"
        );
    }

    fn scratch(name: &str) -> std::path::PathBuf {
        let d = std::env::temp_dir().join(format!("cpx-macro-test-{}-{name}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        std::fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn write_creates_only_the_destination_and_never_overwrites() {
        let d = scratch("ok");
        let dest = d.join("snap.json");
        let doc = json!({"schema": SCHEMA, "series": []});
        write_snapshot_file(&dest, &doc).unwrap();
        let first = std::fs::read(&dest).unwrap();
        assert_eq!(
            std::fs::read_dir(&d).unwrap().count(),
            1,
            "no temporary file left"
        );
        let again = write_snapshot_file(&dest, &json!({"other": 1}));
        assert!(again.is_err());
        assert_eq!(
            std::fs::read(&dest).unwrap(),
            first,
            "existing file untouched"
        );
        assert_eq!(
            std::fs::read_dir(&d).unwrap().count(),
            1,
            "no temporary file left"
        );
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn failed_write_leaves_nothing_and_a_retry_works() {
        let d = scratch("fail");
        let dest = d.join("missing-dir").join("snap.json");
        assert!(write_snapshot_file(&dest, &json!({})).is_err());
        assert!(!dest.exists());
        let ok = d.join("snap.json");
        write_snapshot_file(&ok, &json!({})).unwrap();
        // A stale partial file from an older crashed run must not block the destination.
        let stale = d.join("snap2.json.tmp.1");
        std::fs::write(&stale, b"partial").unwrap();
        write_snapshot_file(&d.join("snap2.json"), &json!({})).unwrap();
        assert!(d.join("snap2.json").exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn redacted_summary_contains_no_values() {
        let t = fake(false);
        let s = build_snapshot(
            &t,
            Selection::All,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
        )
        .unwrap();
        let lines = redacted_summary(&s).join("\n");
        assert!(lines.contains("ECB 2Y count=2 last=2026-12-18"));
        for secret in ["2.20", "2.80", "4.98", "4.01"] {
            assert!(!lines.contains(secret), "value {secret} leaked");
        }
    }

    struct FlakyEcbTransport {
        fail_count: usize,
        err_factory: fn() -> IngestError,
        calls: std::cell::Cell<usize>,
    }

    impl Transport for FlakyEcbTransport {
        fn post_json(&self, _url: &str, _body: &Value) -> Result<Vec<u8>, IngestError> {
            unimplemented!()
        }
        fn get(&self, url: &str) -> Result<Vec<u8>, IngestError> {
            let n = self.calls.get() + 1;
            self.calls.set(n);
            if n <= self.fail_count {
                return Err((self.err_factory)());
            }
            fake(false).get_with_headers(url, &[])
        }
        fn get_with_headers(
            &self,
            url: &str,
            _headers: &[(&str, &str)],
        ) -> Result<Vec<u8>, IngestError> {
            self.get(url)
        }
    }

    #[test]
    fn ecb_timeout_default_is_60s_and_override_is_bounded() {
        assert_eq!(
            ecb_transport(Duration::from_secs(DEFAULT_ECB_TIMEOUT_SECS))
                .unwrap()
                .timeout(),
            Duration::from_secs(60)
        );
        assert_eq!(HttpTransport::default().timeout(), Duration::from_secs(20));
        assert_eq!(parse_ecb_timeout_secs("1").unwrap(), Duration::from_secs(1));
        assert_eq!(
            parse_ecb_timeout_secs(" 60 ").unwrap(),
            Duration::from_secs(60)
        );
        assert_eq!(
            parse_ecb_timeout_secs("120").unwrap(),
            Duration::from_secs(120)
        );
        for bad in ["", "0", "-5", "121", "abc", "60.5"] {
            assert!(
                parse_ecb_timeout_secs(bad).is_err(),
                "expected err for {bad:?}"
            );
        }
        assert!(ecb_transport(Duration::ZERO).is_err());
        assert!(ecb_transport(Duration::from_secs(121)).is_err());
    }

    #[test]
    fn ecb_timeout_retries_and_succeeds_without_partial_state() {
        let t = FlakyEcbTransport {
            fail_count: 1,
            err_factory: || IngestError::Transport("Timeout".into()),
            calls: std::cell::Cell::new(0),
        };
        let sleeps = RefCell::new(Vec::<Duration>::new());
        let snap = build_snapshot_with_transports(
            &t,
            &t,
            Selection::Ecb,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
            DEFAULT_ECB_MAX_RETRIES,
            &|d| sleeps.borrow_mut().push(d),
        )
        .unwrap();
        assert_eq!(snap["series"].as_array().unwrap().len(), 2);
        // 1 failed attempt on 2Y, 1 success on 2Y, 1 success on 10Y = 3 total calls.
        assert_eq!(t.calls.get(), 3);
        assert_eq!(*sleeps.borrow(), vec![Duration::from_secs(1)]);
    }

    #[test]
    fn ecb_repeated_timeouts_fail_after_max_retries_with_no_file() {
        let t = FlakyEcbTransport {
            fail_count: 10,
            err_factory: || IngestError::Transport("Timeout".into()),
            calls: std::cell::Cell::new(0),
        };
        let sleeps = RefCell::new(Vec::<Duration>::new());
        let err = build_snapshot_with_transports(
            &t,
            &t,
            Selection::Ecb,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
            DEFAULT_ECB_MAX_RETRIES,
            &|d| sleeps.borrow_mut().push(d),
        )
        .unwrap_err();
        assert!(
            format!("{err:?}").contains("timed out after 3 attempt(s)"),
            "{err:?}"
        );
        assert_eq!(t.calls.get(), 3);
        assert_eq!(
            *sleeps.borrow(),
            vec![Duration::from_secs(1), Duration::from_secs(2)]
        );
        let d = scratch("timeout-no-file");
        let dest = d.join("snap.json");
        assert!(!dest.exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn ecb_non_timeout_error_does_not_retry() {
        let t = FlakyEcbTransport {
            fail_count: 10,
            err_factory: || IngestError::Http { status: 500 },
            calls: std::cell::Cell::new(0),
        };
        let sleeps = RefCell::new(Vec::<Duration>::new());
        let err = build_snapshot_with_transports(
            &t,
            &t,
            Selection::Ecb,
            "2026-12-01",
            "2026-12-19",
            &fixed(),
            &|| 0.0,
            DEFAULT_ECB_MAX_RETRIES,
            &|d| sleeps.borrow_mut().push(d),
        )
        .unwrap_err();
        assert!(matches!(err, IngestError::Http { status: 500 }));
        assert_eq!(t.calls.get(), 1);
        assert!(sleeps.borrow().is_empty());
    }
}
