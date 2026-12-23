//! DeFiLlama stablecoin data (QUI-56, QUI-63). Free host, no API key.
//!
//! Candidate predictive input (owner decision, 21 Dec 2026): not active, and no
//! production use until point-in-time and incremental-value evaluation plus
//! owner promotion.
//!
//! Limits: one snapshot per UTC day (the first valid one), stamped with our
//! retrieval time, because the provider gives no observation time. The history
//! endpoint is not called. So this is a daily retrieval series, not the hourly
//! or revised provider history.
//!
//! Documented contract (free API, `https://stablecoins.llama.fi`):
//! - `GET /stablecoins?includePrices=true` ->
//!   `{"peggedAssets":[{"id","name","symbol","pegType","pegMechanism",
//!   "circulating":{<pegType>:n},"circulatingPrevDay":{..},"circulatingPrevWeek":{..},
//!   "circulatingPrevMonth":{..},"chainCirculating":{<chain>:{"current":{..},..}},
//!   "price":n|null,"priceSource":s|null,..}],"chains":[..]}`.
//!   Supply is read from `circulating[pegType]`: not every asset is USD-pegged.
//!   A null price stays null; zero supply is a real value, not a gap.
//! - `GET /stablecoinchains` -> `[{"name","totalCirculatingUSD":{<pegType>:n}}]`.
//!
//! Never falls back to the paid host. A 402/429 or other failure is returned
//! to the caller, which records a source-health event and leaves the context
//! unavailable.

use crate::transport::Transport;
use crate::IngestError;
use serde_json::{Map, Value};
use std::collections::{BTreeMap, HashSet};
use std::time::Duration;

pub const API_BASE: &str = "https://stablecoins.llama.fi";
pub const SOURCE: &str = "defillama-stablecoins";
pub const SCHEMA_VERSION: u32 = 1;
pub const ASSETS_PATH: &str = "/stablecoins?includePrices=true";
pub const CHAINS_PATH: &str = "/stablecoinchains";
/// Attempts per endpoint, including the first.
pub const MAX_ATTEMPTS: u32 = 3;

/// One stablecoin, as reported. `None` means the provider gave no value.
#[derive(Debug, Clone, PartialEq)]
pub struct StablecoinAsset {
    pub id: String,
    pub name: String,
    pub symbol: String,
    pub peg_type: String,
    pub peg_mechanism: Option<String>,
    pub circulating: Option<f64>,
    pub circulating_prev_day: Option<f64>,
    pub circulating_prev_week: Option<f64>,
    pub circulating_prev_month: Option<f64>,
    /// Current supply per chain, in the asset's own peg unit.
    pub chain_circulating: BTreeMap<String, Option<f64>>,
    pub price: Option<f64>,
    pub price_source: Option<String>,
}

impl StablecoinAsset {
    /// Market value in USD, only when the peg is USD and the price is known.
    pub fn usd_value(&self) -> Option<f64> {
        if self.peg_type != "peggedUSD" {
            return None;
        }
        Some(self.circulating? * self.price?)
    }
}

/// Stablecoin supply on one chain, per peg type.
#[derive(Debug, Clone, PartialEq)]
pub struct ChainAggregate {
    pub name: String,
    pub total_circulating: BTreeMap<String, f64>,
}

/// A parsed asset list. `rejected` lists every asset that failed validation,
/// with its id (or index) and reason: nothing is dropped silently.
#[derive(Debug, Clone, PartialEq)]
pub struct AssetsParse {
    pub assets: Vec<StablecoinAsset>,
    pub rejected: Vec<(String, String)>,
}

fn number(v: Option<&Value>, what: &str) -> Result<Option<f64>, String> {
    match v {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Number(n)) => match n.as_f64() {
            Some(x) if x.is_finite() => Ok(Some(x)),
            _ => Err(format!("{what}: not a finite number")),
        },
        Some(_) => Err(format!("{what}: expected number or null")),
    }
}

fn opt_text(v: Option<&Value>, what: &str) -> Result<Option<String>, String> {
    match v {
        None | Some(Value::Null) => Ok(None),
        Some(Value::String(s)) => Ok(Some(s.clone())),
        Some(_) => Err(format!("{what}: expected text or null")),
    }
}

fn req_text(o: &Map<String, Value>, key: &str) -> Result<String, String> {
    match o.get(key) {
        Some(Value::String(s)) if !s.is_empty() => Ok(s.clone()),
        _ => Err(format!("{key}: missing or empty")),
    }
}

/// A finite number or null that must not be negative (supply, totals, price).
/// Zero is a real value; null stays null.
fn non_negative(v: Option<&Value>, what: &str) -> Result<Option<f64>, String> {
    match number(v, what)? {
        Some(x) if x < 0.0 => Err(format!("{what}: negative ({x})")),
        x => Ok(x),
    }
}

/// Supply in the asset's peg unit from a `{<pegType>: n}` object.
fn pegged(o: &Map<String, Value>, key: &str, peg: &str) -> Result<Option<f64>, String> {
    match o.get(key) {
        None | Some(Value::Null) => Ok(None),
        Some(Value::Object(m)) => non_negative(m.get(peg), &format!("{key}.{peg}")),
        Some(_) => Err(format!("{key}: expected object")),
    }
}

fn parse_asset(v: &Value) -> Result<StablecoinAsset, String> {
    let o = v.as_object().ok_or("asset: expected object")?;
    let id = match o.get("id") {
        Some(Value::String(s)) if !s.is_empty() => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        _ => return Err("id: missing".into()),
    };
    let peg_type = req_text(o, "pegType")?;
    let mut chain_circulating = BTreeMap::new();
    match o.get("chainCirculating") {
        None | Some(Value::Null) => {}
        Some(Value::Object(chains)) => {
            for (chain, c) in chains {
                let c = c
                    .as_object()
                    .ok_or_else(|| format!("chainCirculating.{chain}: expected object"))?;
                chain_circulating.insert(
                    chain.clone(),
                    pegged(c, "current", &peg_type)
                        .map_err(|m| format!("chainCirculating.{chain}.{m}"))?,
                );
            }
        }
        Some(_) => return Err("chainCirculating: expected object".into()),
    }
    Ok(StablecoinAsset {
        name: req_text(o, "name")?,
        symbol: req_text(o, "symbol")?,
        peg_mechanism: opt_text(o.get("pegMechanism"), "pegMechanism")?,
        circulating: pegged(o, "circulating", &peg_type)?,
        circulating_prev_day: pegged(o, "circulatingPrevDay", &peg_type)?,
        circulating_prev_week: pegged(o, "circulatingPrevWeek", &peg_type)?,
        circulating_prev_month: pegged(o, "circulatingPrevMonth", &peg_type)?,
        chain_circulating,
        price: non_negative(o.get("price"), "price")?,
        price_source: opt_text(o.get("priceSource"), "priceSource")?,
        id,
        peg_type,
    })
}

/// Parse `/stablecoins?includePrices=true`. A wrong top-level shape or a
/// duplicate id fails the whole response; a malformed asset is listed in
/// `rejected`.
pub fn parse_assets(body: &[u8]) -> Result<AssetsParse, IngestError> {
    let v: Value = serde_json::from_slice(body)
        .map_err(|e| IngestError::Parse(format!("defillama stablecoins: {e}")))?;
    let list = v
        .get("peggedAssets")
        .and_then(Value::as_array)
        .ok_or_else(|| IngestError::Parse("defillama stablecoins: no peggedAssets array".into()))?;
    let mut out = AssetsParse {
        assets: Vec::new(),
        rejected: Vec::new(),
    };
    let mut seen = HashSet::new();
    for (i, item) in list.iter().enumerate() {
        match parse_asset(item) {
            Ok(a) => {
                if !seen.insert(a.id.clone()) {
                    return Err(IngestError::Parse(format!(
                        "defillama stablecoins: duplicate id {}",
                        a.id
                    )));
                }
                out.assets.push(a);
            }
            Err(reason) => {
                let id = item
                    .get("id")
                    .map(|x| x.to_string().trim_matches('"').to_string())
                    .unwrap_or_else(|| format!("#{i}"));
                out.rejected.push((id, reason));
            }
        }
    }
    Ok(out)
}

/// Parse `/stablecoinchains`. Any malformed row fails the response.
pub fn parse_chains(body: &[u8]) -> Result<Vec<ChainAggregate>, IngestError> {
    let v: Value = serde_json::from_slice(body)
        .map_err(|e| IngestError::Parse(format!("defillama chains: {e}")))?;
    let list = v
        .as_array()
        .ok_or_else(|| IngestError::Parse("defillama chains: expected array".into()))?;
    let mut seen = HashSet::new();
    let mut out = Vec::with_capacity(list.len());
    for (i, row) in list.iter().enumerate() {
        let bad = |m: &str| IngestError::Parse(format!("defillama chains #{i}: {m}"));
        let o = row.as_object().ok_or_else(|| bad("expected object"))?;
        let name = req_text(o, "name").map_err(|m| bad(&m))?;
        if !seen.insert(name.clone()) {
            return Err(bad(&format!("duplicate chain {name}")));
        }
        let mut total = BTreeMap::new();
        match o.get("totalCirculatingUSD") {
            Some(Value::Object(m)) => {
                for (peg, n) in m {
                    let x = non_negative(Some(n), peg)
                        .map_err(|m| bad(&m))?
                        .ok_or_else(|| bad(&format!("{peg}: null")))?;
                    total.insert(peg.clone(), x);
                }
            }
            _ => return Err(bad("totalCirculatingUSD: expected object")),
        }
        out.push(ChainAggregate {
            name,
            total_circulating: total,
        });
    }
    Ok(out)
}

/// GET with bounded retries on transient errors. Never changes host.
pub fn get_with_retry<T: Transport>(
    t: &T,
    url: &str,
    backoff: Duration,
) -> Result<Vec<u8>, IngestError> {
    let mut attempt = 1;
    loop {
        match t.get(url) {
            Ok(b) => return Ok(b),
            Err(e) if e.is_transient() && attempt < MAX_ATTEMPTS => {
                std::thread::sleep(backoff * attempt);
                attempt += 1;
            }
            Err(e) => return Err(e),
        }
    }
}

/// Raw bodies of both endpoints. The caller hashes and stores them.
pub fn fetch_raw<T: Transport>(
    t: &T,
    backoff: Duration,
) -> Result<(Vec<u8>, Vec<u8>), IngestError> {
    let assets = get_with_retry(t, &format!("{API_BASE}{ASSETS_PATH}"), backoff)?;
    let chains = get_with_retry(t, &format!("{API_BASE}{CHAINS_PATH}"), backoff)?;
    Ok((assets, chains))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    const ASSETS: &[u8] = include_bytes!("../tests/fixtures/defillama_stablecoins.json");
    const CHAINS: &[u8] = include_bytes!("../tests/fixtures/defillama_stablecoinchains.json");

    #[test]
    fn parses_fixture_assets_with_nulls_and_non_usd_pegs() {
        let p = parse_assets(ASSETS).unwrap();
        assert!(p.rejected.is_empty());
        assert_eq!(p.assets.len(), 3);
        let usdt = &p.assets[0];
        assert_eq!((usdt.id.as_str(), usdt.symbol.as_str()), ("1", "USDT"));
        assert!(usdt.circulating.unwrap() > 0.0 && usdt.price.is_some());
        assert_eq!(usdt.chain_circulating.len(), 2);
        let volt = p.assets.iter().find(|a| a.id == "39").unwrap();
        assert_eq!(volt.peg_type, "peggedVAR");
        assert_eq!(
            volt.circulating,
            Some(0.0),
            "zero supply is a value, not a gap"
        );
        assert_eq!(volt.usd_value(), None, "non-USD peg has no USD value");
        let usdx = p.assets.iter().find(|a| a.id == "214").unwrap();
        assert_eq!(usdx.price, None, "null price stays null");
        assert_eq!(usdx.usd_value(), None);
    }

    #[test]
    fn parses_fixture_chains() {
        let c = parse_chains(CHAINS).unwrap();
        assert_eq!(c.len(), 3);
        assert!(c[0].total_circulating.contains_key("peggedUSD"));
    }

    #[test]
    fn malformed_asset_is_rejected_not_dropped() {
        let body = br#"{"peggedAssets":[
            {"id":"1","name":"A","symbol":"A","pegType":"peggedUSD","circulating":{"peggedUSD":1}},
            {"id":"2","name":"B","symbol":"B","pegType":"peggedUSD","circulating":{"peggedUSD":"x"}},
            {"name":"C","symbol":"C","pegType":"peggedUSD"}]}"#;
        let p = parse_assets(body).unwrap();
        assert_eq!(p.assets.len(), 1);
        assert_eq!(p.rejected.len(), 2);
        assert_eq!(p.rejected[0].0, "2");
        assert_eq!(p.rejected[1].0, "#2");
    }

    #[test]
    fn duplicate_ids_and_bad_shape_fail() {
        let dup = br#"{"peggedAssets":[
            {"id":"1","name":"A","symbol":"A","pegType":"peggedUSD"},
            {"id":"1","name":"A","symbol":"A","pegType":"peggedUSD"}]}"#;
        assert!(matches!(parse_assets(dup), Err(IngestError::Parse(_))));
        assert!(parse_assets(b"[]").is_err());
        assert!(parse_chains(br#"{"name":"x"}"#).is_err());
        assert!(
            parse_chains(br#"[{"name":"x","totalCirculatingUSD":{"peggedUSD":null}}]"#).is_err()
        );
    }

    #[test]
    fn negative_values_are_rejected_and_null_stays_distinct_from_zero() {
        let body = br#"{"peggedAssets":[
            {"id":"1","name":"A","symbol":"A","pegType":"peggedUSD","circulating":{"peggedUSD":-1}},
            {"id":"2","name":"B","symbol":"B","pegType":"peggedUSD","circulating":{"peggedUSD":5},
             "chainCirculating":{"Ethereum":{"current":{"peggedUSD":-0.5}}}},
            {"id":"3","name":"C","symbol":"C","pegType":"peggedUSD","price":-0.99},
            {"id":"4","name":"D","symbol":"D","pegType":"peggedUSD","circulating":{"peggedUSD":0},
             "chainCirculating":{"Ethereum":{"current":{"peggedUSD":null}},"Tron":{"current":{"peggedUSD":0}}},
             "price":null}]}"#;
        let p = parse_assets(body).unwrap();
        let why: Vec<_> = p
            .rejected
            .iter()
            .map(|(id, r)| (id.as_str(), r.as_str()))
            .collect();
        assert_eq!(why.len(), 3);
        assert!(why[0].0 == "1" && why[0].1.contains("negative"));
        assert!(why[1].0 == "2" && why[1].1.contains("chainCirculating.Ethereum"));
        assert!(why[2].0 == "3" && why[2].1.contains("price"));
        let d = &p.assets[0];
        assert_eq!(d.circulating, Some(0.0));
        assert_eq!(d.price, None);
        assert_eq!(
            d.chain_circulating["Ethereum"], None,
            "null chain supply stays null"
        );
        assert_eq!(
            d.chain_circulating["Tron"],
            Some(0.0),
            "zero chain supply stays zero"
        );
    }

    #[test]
    fn negative_or_non_finite_chain_totals_fail_the_response() {
        assert!(parse_chains(br#"[{"name":"x","totalCirculatingUSD":{"peggedUSD":-3}}]"#).is_err());
        assert!(
            parse_chains(br#"[{"name":"x","totalCirculatingUSD":{"peggedUSD":1e400}}]"#).is_err()
        );
        assert!(
            parse_chains(br#"[{"name":"x","totalCirculatingUSD":{"peggedUSD":"NaN"}}]"#).is_err()
        );
        assert!(parse_chains(br#"[{"name":"x","totalCirculatingUSD":{"peggedUSD":0}}]"#).is_ok());
    }

    #[test]
    fn non_finite_asset_value_is_not_stored() {
        // JSON has no NaN/Infinity: an overflowing number is a parse error for
        // the whole body, never a stored infinity.
        let body = br#"{"peggedAssets":[{"id":"1","name":"A","symbol":"A","pegType":"peggedUSD",
            "circulating":{"peggedUSD":1e400}}]}"#;
        match parse_assets(body) {
            Err(_) => {}
            Ok(p) => assert!(p.assets.is_empty() && p.rejected.len() == 1),
        }
    }

    #[test]
    fn supply_is_read_in_the_asset_peg_unit() {
        let body = br#"{"peggedAssets":[{"id":"9","name":"E","symbol":"EURx","pegType":"peggedEUR",
            "circulating":{"peggedUSD":999,"peggedEUR":42},
            "chainCirculating":{"Ethereum":{"current":{"peggedUSD":999,"peggedEUR":40}}},"price":1.08}]}"#;
        let a = &parse_assets(body).unwrap().assets[0];
        assert_eq!(a.circulating, Some(42.0));
        assert_eq!(a.chain_circulating["Ethereum"], Some(40.0));
        assert_eq!(a.usd_value(), None, "EUR peg has no USD value here");
    }

    struct Fake(
        RefCell<Vec<Result<Vec<u8>, IngestError>>>,
        RefCell<Vec<String>>,
    );
    impl Transport for Fake {
        fn post_json(&self, _: &str, _: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, url: &str) -> Result<Vec<u8>, IngestError> {
            self.1.borrow_mut().push(url.to_string());
            self.0.borrow_mut().remove(0)
        }
    }

    #[test]
    fn rate_limit_is_retried_then_reported_without_paid_fallback() {
        let f = Fake(
            RefCell::new(vec![Err(IngestError::Http { status: 429 }); 3]),
            RefCell::new(vec![]),
        );
        let e = get_with_retry(&f, "https://stablecoins.llama.fi/x", Duration::ZERO).unwrap_err();
        assert_eq!(e, IngestError::Http { status: 429 });
        assert_eq!(f.1.borrow().len(), MAX_ATTEMPTS as usize);
        assert!(f.1.borrow().iter().all(|u| u.starts_with(API_BASE)));
    }

    #[test]
    fn payment_required_is_not_retried() {
        let f = Fake(
            RefCell::new(vec![Err(IngestError::Http { status: 402 })]),
            RefCell::new(vec![]),
        );
        assert!(get_with_retry(&f, "u", Duration::ZERO).is_err());
        assert_eq!(f.1.borrow().len(), 1);
    }

    /// Manual smoke test on a full live response saved to a file:
    /// `CPX_DEFILLAMA_ASSETS=coins.json CPX_DEFILLAMA_CHAINS=chains.json cargo test -- --ignored`.
    #[test]
    #[ignore]
    fn full_live_payload_has_no_truncation() {
        let a = std::fs::read(std::env::var("CPX_DEFILLAMA_ASSETS").unwrap()).unwrap();
        let c = std::fs::read(std::env::var("CPX_DEFILLAMA_CHAINS").unwrap()).unwrap();
        let raw: Value = serde_json::from_slice(&a).unwrap();
        let p = parse_assets(&a).unwrap();
        assert_eq!(
            p.assets.len() + p.rejected.len(),
            raw["peggedAssets"].as_array().unwrap().len()
        );
        println!(
            "assets={} rejected={:?} chains={}",
            p.assets.len(),
            p.rejected,
            parse_chains(&c).unwrap().len()
        );
    }
}
