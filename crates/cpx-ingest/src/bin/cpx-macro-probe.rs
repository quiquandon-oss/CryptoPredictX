//! QUI-60 stage 1: read-only ECB / U.S. Treasury macro probe (candidate only, nothing wired).
//!
//! Usage: cpx-macro-probe <ecb|treasury|all> <start YYYY-MM-DD> <end YYYY-MM-DD> --out <file>
//!
//! Writes the normalised snapshot to the file named by `--out` (refuses to overwrite) and prints
//! only a redacted summary line per series: source, tenor, count, last date, hash prefix.
//! It never prints a value or a raw body, never writes into a ledger, and is not run by any
//! workflow. Exit 0 only when every selected series was fetched and parsed.
use cpx_ingest::macro_snapshot::{
    build_snapshot, iso_utc_from_unix, redacted_summary, write_snapshot_file, Selection,
};
use cpx_ingest::transport::HttpTransport;
use cpx_ingest::IngestError;
use std::cell::Cell;
use std::process::ExitCode;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

fn kind(e: &IngestError) -> String {
    match e {
        IngestError::Http { status } => format!("http_status={status}"),
        IngestError::Transport(k) => format!("transport={k}"),
        IngestError::Parse(m) | IngestError::Mapping(m) => m.clone(),
    }
}

fn main() -> ExitCode {
    let a: Vec<String> = std::env::args().collect();
    if a.len() != 6 || a[4] != "--out" {
        eprintln!("usage: cpx-macro-probe <ecb|treasury|all> <start> <end> --out <file>");
        return ExitCode::from(2);
    }
    let Some(selection) = Selection::parse(&a[1]) else {
        eprintln!("source must be ecb, treasury or all");
        return ExitCode::from(2);
    };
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
    let transport = HttpTransport::default();
    let snapshot = match build_snapshot(&transport, selection, &a[2], &a[3], &clock, &elapsed) {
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
