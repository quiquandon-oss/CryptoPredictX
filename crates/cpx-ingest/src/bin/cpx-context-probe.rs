//! QUI-66 operational acceptance: one read-only call per context API route.
//!
//! Prints only a redacted line per route (worker, route, result, provider, dataset,
//! observation count, SHA-256 prefix). Never prints the token, a value or a raw body.
//! Usage: cpx-context-probe <v1|v2> <start YYYY-MM-DD> <end YYYY-MM-DD>
//! Env: CPX_CONTEXT_BASE_URL, CPX_CONTEXT_TOKEN.
use cpx_ingest::context::{ContextClient, ContextRecord, Worker};
use cpx_ingest::transport::HttpTransport;
use cpx_ingest::IngestError;
use std::process::ExitCode;

fn count(r: &ContextRecord) -> usize {
    match &r.observations {
        serde_json::Value::Array(a) => a.len(),
        serde_json::Value::Object(o) => o.len(),
        _ => 0,
    }
}

fn line(worker: &str, route: &str, res: Result<ContextRecord, IngestError>) -> bool {
    match res {
        Ok(r) => {
            println!(
                "{worker} {route} OK provider={} dataset={} count={} sha256={}",
                r.provider,
                r.dataset,
                count(&r),
                &r.observations_sha256[..12.min(r.observations_sha256.len())]
            );
            true
        }
        Err(e) => {
            println!("{worker} {route} FAIL {}", redact(&e));
            false
        }
    }
}

/// Error kinds only: the client's messages are fixed text, but keep the probe output minimal.
fn redact(e: &IngestError) -> String {
    match e {
        IngestError::Http { status } => format!("http_status={status}"),
        IngestError::Transport(k) => format!("transport={k}"),
        IngestError::Parse(m) | IngestError::Mapping(m) => m.clone(),
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    if args.len() != 4 {
        eprintln!("usage: cpx-context-probe <v1|v2> <start> <end>");
        return ExitCode::from(2);
    }
    let (worker, label) = match args[1].as_str() {
        "v1" => (Worker::V1, "pulseworker-v1"),
        "v2" => (Worker::V2, "pulseworker-v2"),
        _ => {
            eprintln!("worker must be v1 or v2");
            return ExitCode::from(2);
        }
    };
    let base = std::env::var("CPX_CONTEXT_BASE_URL").unwrap_or_default();
    let token = std::env::var("CPX_CONTEXT_TOKEN").unwrap_or_default();
    let transport = HttpTransport::default();
    let client = match ContextClient::new(&transport, worker, &base, &token) {
        Ok(c) => c,
        Err(e) => {
            println!("{label} setup FAIL {}", redact(&e));
            return ExitCode::FAILURE;
        }
    };
    let (start, end) = (args[2].as_str(), args[3].as_str());
    let mut ok = true;
    for (route, res) in [
        ("health", client.health().map(|_| ())),
        ("sources", client.sources().map(|_| ())),
    ] {
        match res {
            Ok(()) => println!("{label} {route} OK"),
            Err(e) => {
                println!("{label} {route} FAIL {}", redact(&e));
                ok = false;
            }
        }
    }
    let series: &[&str] = match worker {
        Worker::V1 => &["DGS10", "NASDAQCOM", "SP500"],
        Worker::V2 => &["DGS2", "DGS10"],
    };
    for s in series {
        ok &= line(
            label,
            &format!("fred/{s}"),
            client.fred_observations(s, start, end),
        );
    }
    if worker == Worker::V1 {
        ok &= line(label, "coingecko/global", client.coingecko_global());
        ok &= line(
            label,
            "coingecko/markets",
            client.coingecko_markets(&["bitcoin"]),
        );
        ok &= line(
            label,
            "coingecko/market-chart",
            client.coingecko_market_chart("bitcoin", 1),
        );
    }
    if ok {
        ExitCode::SUCCESS
    } else {
        ExitCode::FAILURE
    }
}
