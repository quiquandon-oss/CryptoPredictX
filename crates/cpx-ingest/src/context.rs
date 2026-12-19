//! Isolated raw-provider context client for the owner-approved PulseWorker exception.
//!
//! This module does not feed candles, features, forecasts, or the public forecast ledger.
//! It only fetches original FRED/CoinGecko values and retains provenance + a canonical hash.
use crate::{error::IngestError, transport::Transport};
use serde_json::Value;
use sha2::{Digest, Sha256};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Worker {
    V1,
    V2,
}

impl Worker {
    fn name(self) -> &'static str {
        match self {
            Self::V1 => "pulseworker-v1",
            Self::V2 => "pulseworker-v2",
        }
    }
}

#[derive(Debug, Clone, PartialEq)]
pub struct ContextRecord {
    pub schema_version: String,
    pub worker: String,
    pub provider: String,
    pub dataset: String,
    pub request_id: String,
    pub retrieved_at: String,
    pub provider_time_semantics: String,
    /// Original provider payload as embedded by the Worker API. Missing markers and nulls are preserved.
    pub observations: Value,
    pub provenance: Value,
    /// SHA-256 of compact canonical JSON serialization of observations.
    pub observations_sha256: String,
}

pub struct ContextClient<'a, T: Transport> {
    transport: &'a T,
    worker: Worker,
    base_url: String,
    token: String,
}

impl<'a, T: Transport> ContextClient<'a, T> {
    pub fn new(
        transport: &'a T,
        worker: Worker,
        base_url: &str,
        token: &str,
    ) -> Result<Self, IngestError> {
        let base = base_url.trim_end_matches('/');
        if !base.starts_with("https://")
            || base.contains('?')
            || base.contains('#')
            || base.len() <= 8
        {
            return Err(IngestError::Mapping(
                "context API base URL must be an HTTPS origin".into(),
            ));
        }
        if token.len() < 32 || token.chars().any(char::is_whitespace) {
            return Err(IngestError::Mapping(
                "context API token must be at least 32 non-whitespace characters".into(),
            ));
        }
        Ok(Self {
            transport,
            worker,
            base_url: base.to_string(),
            token: token.to_string(),
        })
    }

    fn get_value(&self, path: &str) -> Result<Value, IngestError> {
        if !path.starts_with("/v1/context/") || path.contains("..") || path.contains('#') {
            return Err(IngestError::Mapping("invalid context API path".into()));
        }
        let url = format!("{}{}", self.base_url, path);
        let auth = format!("Bearer {}", self.token);
        let bytes = self
            .transport
            .get_with_headers(&url, &[("Authorization", auth.as_str())])?;
        serde_json::from_slice(&bytes)
            .map_err(|_| IngestError::Parse("context API returned invalid JSON".into()))
    }

    pub fn health(&self) -> Result<Value, IngestError> {
        let v = self.get_value("/v1/context/health")?;
        self.require_ok(&v)?;
        Ok(v)
    }

    pub fn sources(&self) -> Result<Value, IngestError> {
        let v = self.get_value("/v1/context/sources")?;
        self.require_ok(&v)?;
        Ok(v)
    }

    pub fn fred_observations(
        &self,
        series: &str,
        start: &str,
        end: &str,
    ) -> Result<ContextRecord, IngestError> {
        let allowed = match self.worker {
            Worker::V1 => ["DGS10", "NASDAQCOM", "SP500"].as_slice(),
            Worker::V2 => ["DGS2", "DGS10"].as_slice(),
        };
        if !allowed.contains(&series) || !valid_date(start) || !valid_date(end) {
            return Err(IngestError::Mapping(
                "FRED series or date is outside the worker allowlist".into(),
            ));
        }
        // Client-side bound, in addition to the Worker's own 400-day limit.
        if end < start || days_between(start, end).is_none_or(|d| d > 400) {
            return Err(IngestError::Mapping(
                "FRED date range exceeds the API bound".into(),
            ));
        }
        let path = format!(
            "/v1/context/fred/series/{series}/observations?observation_start={start}&observation_end={end}"
        );
        self.record(self.get_value(&path)?)
    }

    pub fn coingecko_markets(&self, ids: &[&str]) -> Result<ContextRecord, IngestError> {
        if self.worker != Worker::V1 {
            return Err(IngestError::Mapping(
                "CoinGecko relay is available through V1 only".into(),
            ));
        }
        validate_coin_ids(ids)?;
        let path = format!(
            "/v1/context/coingecko/markets?ids={}&vs_currency=usd",
            ids.join(",")
        );
        self.record(self.get_value(&path)?)
    }

    pub fn coingecko_market_chart(
        &self,
        coin: &str,
        days: u8,
    ) -> Result<ContextRecord, IngestError> {
        if self.worker != Worker::V1 || !valid_coin(coin) || ![1, 7, 14, 30].contains(&days) {
            return Err(IngestError::Mapping(
                "CoinGecko asset or period is outside the allowlist".into(),
            ));
        }
        let path =
            format!("/v1/context/coingecko/coins/{coin}/market-chart?vs_currency=usd&days={days}");
        self.record(self.get_value(&path)?)
    }

    fn require_ok(&self, value: &Value) -> Result<(), IngestError> {
        if value.get("worker").and_then(Value::as_str) != Some(self.worker.name()) {
            return Err(IngestError::Mapping(
                "context API worker identity does not match configured endpoint".into(),
            ));
        }
        if value.get("ok").and_then(Value::as_bool) == Some(true) {
            Ok(())
        } else {
            Err(IngestError::Parse(
                "context API returned a non-success envelope".into(),
            ))
        }
    }

    fn record(&self, value: Value) -> Result<ContextRecord, IngestError> {
        self.require_ok(&value)?;
        let observations = value
            .get("observations")
            .cloned()
            .ok_or_else(|| IngestError::Parse("context envelope has no observations".into()))?;
        let canonical = serde_json::to_vec(&observations).map_err(|_| {
            IngestError::Parse("could not canonicalize provider observations".into())
        })?;
        let hash = Sha256::digest(&canonical)
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>();
        let string = |k: &str| {
            value
                .get(k)
                .and_then(Value::as_str)
                .map(str::to_string)
                .ok_or_else(|| IngestError::Parse(format!("context envelope missing {k}")))
        };
        Ok(ContextRecord {
            schema_version: string("schema_version")?,
            worker: string("worker")?,
            provider: string("provider")?,
            dataset: string("dataset")?,
            request_id: string("request_id")?,
            retrieved_at: string("retrieved_at")?,
            provider_time_semantics: string("provider_time_semantics")?,
            observations,
            provenance: value.get("provenance").cloned().unwrap_or(Value::Null),
            observations_sha256: hash,
        })
    }
}

fn valid_coin(s: &str) -> bool {
    matches!(
        s,
        "bitcoin" | "ethereum" | "solana" | "chainlink" | "hyperliquid"
    )
}

fn validate_coin_ids(ids: &[&str]) -> Result<(), IngestError> {
    let unique: std::collections::HashSet<&&str> = ids.iter().collect();
    if ids.is_empty()
        || ids.len() > 5
        || unique.len() != ids.len()
        || ids.iter().any(|x| !valid_coin(x))
    {
        return Err(IngestError::Mapping(
            "CoinGecko asset IDs are outside the allowlist".into(),
        ));
    }
    Ok(())
}

fn valid_date(s: &str) -> bool {
    let b = s.as_bytes();
    if b.len() != 10 || b[4] != b'-' || b[7] != b'-' {
        return false;
    }
    if !b
        .iter()
        .enumerate()
        .all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit())
    {
        return false;
    }
    let y: i32 = s[0..4].parse().unwrap_or(0);
    let m: u32 = s[5..7].parse().unwrap_or(0);
    let d: u32 = s[8..10].parse().unwrap_or(0);
    if y == 0 || !(1..=12).contains(&m) {
        return false;
    }
    let leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
    let max = match m {
        2 if leap => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    };
    (1..=max).contains(&d)
}

fn days_between(start: &str, end: &str) -> Option<i64> {
    fn days(s: &str) -> i64 {
        let y = s[0..4].parse::<i64>().unwrap();
        let m = s[5..7].parse::<i64>().unwrap();
        let d = s[8..10].parse::<i64>().unwrap();
        let y = y - if m <= 2 { 1 } else { 0 };
        let era = y.div_euclid(400);
        let yoe = y - era * 400;
        let mp = m + if m > 2 { -3 } else { 9 };
        let doy = (153 * mp + 2) / 5 + d - 1;
        let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
        era * 146097 + doe
    }
    if valid_date(start) && valid_date(end) {
        Some(days(end) - days(start))
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    struct FakeTransport {
        response: Vec<u8>,
        seen: RefCell<Vec<(String, String)>>,
    }

    impl Transport for FakeTransport {
        fn post_json(&self, _: &str, _: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }

        fn get(&self, _: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }

        fn get_with_headers(
            &self,
            url: &str,
            headers: &[(&str, &str)],
        ) -> Result<Vec<u8>, IngestError> {
            self.seen.borrow_mut().push((
                url.to_string(),
                headers
                    .iter()
                    .find(|x| x.0 == "Authorization")
                    .unwrap()
                    .1
                    .to_string(),
            ));
            Ok(self.response.clone())
        }
    }

    fn fake(body: &str) -> FakeTransport {
        FakeTransport {
            response: body.as_bytes().to_vec(),
            seen: RefCell::new(Vec::new()),
        }
    }

    const TOKEN: &str = "unit-test-token-longer-than-thirty-two-characters";

    #[test]
    fn rejects_non_https_and_short_tokens() {
        let t = fake("{}");
        assert!(ContextClient::new(&t, Worker::V1, "http://example.test", TOKEN).is_err());
        assert!(ContextClient::new(&t, Worker::V1, "https://example.test", "short").is_err());
    }

    #[test]
    fn preserves_fred_dot_marker_and_hashes_observations() {
        let t = fake(
            r#"{"ok":true,"schema_version":"context-api-v1","worker":"pulseworker-v1","provider":"FRED","dataset":"DGS10","request_id":"r1","retrieved_at":"2026-12-19T10:00:00.000Z","provider_time_semantics":"date_only","observations":[{"date":"2026-12-19","value":"."}],"provenance":{"raw":true}}"#,
        );
        let c = ContextClient::new(&t, Worker::V1, "https://worker.test/", TOKEN).unwrap();
        let r = c
            .fred_observations("DGS10", "2026-12-19", "2026-12-19")
            .unwrap();
        assert_eq!(r.observations[0]["value"], ".");
        assert_eq!(r.provider_time_semantics, "date_only");
        assert_eq!(r.observations_sha256.len(), 64);
        assert_eq!(t.seen.borrow()[0].1, format!("Bearer {TOKEN}"));
    }

    #[test]
    fn v2_can_read_dgs2_but_cannot_read_coingecko() {
        let t = fake(
            r#"{"ok":true,"schema_version":"context-api-v1","worker":"pulseworker-v2","provider":"FRED","dataset":"DGS2","request_id":"r2","retrieved_at":"2026-12-19T10:00:00.000Z","provider_time_semantics":"date_only","observations":[]}"#,
        );
        let c = ContextClient::new(&t, Worker::V2, "https://worker.test", TOKEN).unwrap();
        assert!(c
            .fred_observations("DGS2", "2026-12-19", "2026-12-19")
            .is_ok());
        assert!(c.coingecko_markets(&["bitcoin"]).is_err());
    }

    #[test]
    fn validates_coin_and_date_allowlists_before_network() {
        let t = fake("{}");
        let c = ContextClient::new(&t, Worker::V1, "https://worker.test", TOKEN).unwrap();
        assert!(c.coingecko_markets(&["bitcoin", "not-a-coin"]).is_err());
        assert!(c
            .fred_observations("DGS10", "2026-02-31", "2026-03-01")
            .is_err());
        assert!(c
            .fred_observations("DGS10", "2025-01-01", "2026-12-19")
            .is_err());
        assert!(c
            .fred_observations("DGS10", "2026-12-19", "2026-12-18")
            .is_err());
        assert!(c.coingecko_markets(&["bitcoin", "bitcoin"]).is_err());
        assert!(t.seen.borrow().is_empty());
    }
}
