//! QUI-60 stage 1: read-only ECB / U.S. Treasury macro probe (candidate only, nothing wired).
//!
//! Usage:
//!   cpx-macro-probe <ecb|treasury|all> <start YYYY-MM-DD> <end YYYY-MM-DD> --out <file> [--ecb-timeout-secs <1..=120>]
//!
//! Env:
//!   CPX_ECB_TIMEOUT_SECS  Optional ECB request timeout override in seconds (1..=120, default 60).
//!                         CLI flag `--ecb-timeout-secs` takes precedence.
//!
//! Writes the normalised snapshot to the file named by `--out` (refuses to overwrite) and prints
//! only a redacted summary line per series: source, tenor, count, last date, hash prefix.
//! It never prints a value or a raw body, never writes into a ledger, and is not run by any
//! workflow. Exit 0 only when every selected series was fetched and parsed.
use cpx_ingest::macro_snapshot::{
    build_snapshot_with_transports, ecb_transport, iso_utc_from_unix, parse_ecb_timeout_secs,
    redacted_summary, write_snapshot_file, Selection, DEFAULT_ECB_MAX_RETRIES,
    DEFAULT_ECB_TIMEOUT_SECS,
};
use cpx_ingest::transport::HttpTransport;
use cpx_ingest::IngestError;
use std::cell::Cell;
use std::process::ExitCode;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

fn kind(e: &IngestError) -> String {
    match e {
        IngestError::Http { status } => format!("http_status={status}"),
        IngestError::Transport(k) => format!("transport={k}"),
        IngestError::Parse(m) | IngestError::Mapping(m) => m.clone(),
    }
}

fn main() -> ExitCode {
    let a: Vec<String> = std::env::args().collect();
    let ecb_timeout_raw: Option<&str> = match a.len() {
        6 if a[4] == "--out" => None,
        8 if a[4] == "--out" && a[6] == "--ecb-timeout-secs" => Some(&a[7]),
        _ => {
            eprintln!("usage: cpx-macro-probe <ecb|treasury|all> <start> <end> --out <file> [--ecb-timeout-secs <1..=120>]");
            return ExitCode::from(2);
        }
    };
    let Some(selection) = Selection::parse(&a[1]) else {
        eprintln!("source must be ecb, treasury or all");
        return ExitCode::from(2);
    };
    let env_timeout = std::env::var("CPX_ECB_TIMEOUT_SECS").ok();
    let ecb_timeout = match ecb_timeout_raw.or(env_timeout.as_deref()) {
        Some(raw) => match parse_ecb_timeout_secs(raw) {
            Ok(d) => d,
            Err(e) => {
                eprintln!("invalid ECB timeout: {}", kind(&e));
                return ExitCode::from(2);
            }
        },
        None => Duration::from_secs(DEFAULT_ECB_TIMEOUT_SECS),
    };
    let ecb_http = match ecb_transport(ecb_timeout) {
        Ok(t) => t,
        Err(e) => {
            eprintln!("invalid ECB timeout: {}", kind(&e));
            return ExitCode::from(2);
        }
    };
    // Keep Treasury and all other callers on the default 20 s transport (QUI-72).
    let treasury_http = HttpTransport::default();
    // build_snapshot reads the wall clock before the first request and again after the last
    // response, and asks for the MONOTONIC time elapsed since the first read, so a wall-clock
    // step during the fetch cannot make the retrieval time earlier than the last response.
    let anchor: Cell<Option<Instant>> = Cell::new(None);
    let clock = || {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        if anchor.get().is_none() {
            anchor.set(Some(Instant::now()));
        }
        iso_utc_from_unix(secs)
    };
    let elapsed = || anchor.get().map_or(0.0, |i| i.elapsed().as_secs_f64());
    let snapshot = match build_snapshot_with_transports(
        &ecb_http,
        &treasury_http,
        selection,
        &a[2],
        &a[3],
        &clock,
        &elapsed,
        DEFAULT_ECB_MAX_RETRIES,
        &std::thread::sleep,
    ) {
        Ok(s) => s,
        Err(e) => {
            println!("macro-probe FAIL {}", kind(&e));
            return ExitCode::FAILURE;
        }
    };
    if let Err(e) = write_snapshot_file(std::path::Path::new(&a[5]), &snapshot) {
        println!("macro-probe FAIL {e}");
        return ExitCode::FAILURE;
    }
    println!(
        "macro-probe OK retrieved_at_utc={}",
        snapshot["retrieved_at_utc"].as_str().unwrap_or("")
    );
    for line in redacted_summary(&snapshot) {
        println!("{line}");
    }
    ExitCode::SUCCESS
}
