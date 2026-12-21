//! QUI-66 operational acceptance: one read-only call per permitted non-FRED context API route.
//!
//! Historical note (QUI-69): FRED is BLOCKED by owner policy and has been removed from this probe.
//! Prints only a redacted line per route (worker, route, result, provider, dataset,
//! observation count, SHA-256 prefix). Never prints the token, a value or a raw body.
//! Usage: cpx-context-probe <v1|v2>
//! Env: CPX_CONTEXT_BASE_URL, CPX_CONTEXT_TOKEN.
use cpx_ingest::context::{ContextClient, ContextRecord, Worker};
use cpx_ingest::transport::HttpTransport;
use cpx_ingest::IngestError;
use std::process::ExitCode;

const V1_ROUTES: &[&str] = &[
    "health",
    "sources",
    "coingecko/global",
    "coingecko/markets",
    "coingecko/market-chart",
];
const V2_ROUTES: &[&str] = &["health", "sources"];

fn planned_routes(worker: Worker) -> &'static [&'static str] {
    match worker {
        Worker::V1 => V1_ROUTES,
        Worker::V2 => V2_ROUTES,
    }
}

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
    if args.len() != 2 {
        eprintln!("usage: cpx-context-probe <v1|v2>");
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
    let mut ok = true;
    for route in planned_routes(worker) {
        match *route {
            "health" => match client.health() {
                Ok(_) => println!("{label} health OK"),
                Err(e) => {
                    println!("{label} health FAIL {}", redact(&e));
                    ok = false;
                }
            },
            "sources" => match client.sources() {
                Ok(_) => println!("{label} sources OK"),
                Err(e) => {
                    println!("{label} sources FAIL {}", redact(&e));
                    ok = false;
                }
            },
            "coingecko/global" => {
                ok &= line(label, "coingecko/global", client.coingecko_global());
            }
            "coingecko/markets" => {
                ok &= line(
                    label,
                    "coingecko/markets",
                    client.coingecko_markets(&["bitcoin"]),
                );
            }
            "coingecko/market-chart" => {
                ok &= line(
                    label,
                    "coingecko/market-chart",
                    client.coingecko_market_chart("bitcoin", 1),
                );
            }
            other => {
                println!("{label} {other} FAIL unsupported_route");
                ok = false;
            }
        }
    }
    if ok {
        ExitCode::SUCCESS
    } else {
        ExitCode::FAILURE
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn planned_routes_contain_only_permitted_non_fred_routes() {
        assert_eq!(
            planned_routes(Worker::V1),
            &[
                "health",
                "sources",
                "coingecko/global",
                "coingecko/markets",
                "coingecko/market-chart",
            ]
        );
        assert_eq!(planned_routes(Worker::V2), &["health", "sources"]);
        for worker in [Worker::V1, Worker::V2] {
            for route in planned_routes(worker) {
                let lower = route.to_ascii_lowercase();
                assert!(
                    !lower.contains("fred"),
                    "FRED route must never appear in probe: {route}"
                );
            }
        }
    }
}
