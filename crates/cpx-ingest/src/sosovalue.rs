//! SoSoValue OpenAPI adapter (Free plan).
//!
//! Each dataset records its evidence in `verified_from`. News and ETF flows
//! are verified by the legacy V1 integration. Macro, currency, supply and
//! token-economics contracts come from the official API reference only; no
//! live call has verified them yet.
//!
//! Verified legacy integrations:
//! - News: GET /openapi/v1/news?page_num=1&page_size=15&category_list=...
//!   response envelope data.list; records keyed by id when available.
//! - ETF net flows: GET /openapi/v1/etfs/summary-history?symbol=BTC&country_code=US&limit=30
//!   response envelope data[] with date and total_net_inflow. Supported symbols
//!   evidenced by the V1 collector are BTC, ETH, SOL and LINK. HYPE has no
//!   aggregate ETF history on this endpoint.
//!
//! Do not infer field names or substitute an endpoint.
//! The API key is supplied by the caller and sent only as a request header.
//! It is never included in a URL, request description or error.

use crate::transport::Transport;
use crate::IngestError;
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};

pub const SOURCE: &str = "sosovalue";
pub const BASE_URL: &str = "https://openapi.sosovalue.com";
pub const API_KEY_HEADER: &str = "x-soso-api-key";
pub const ATTRIBUTION: &str = "Credit SoSoValue";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResponseShape {
    DataList,
    DataArray,
    DataObject,
}

/// One archived dataset with an exact, legacy-verified request contract.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Dataset {
    pub name: &'static str,
    pub path: &'static str,
    pub query: &'static [(&'static str, &'static str)],
    pub page_parameter: Option<&'static str>,
    pub response_shape: ResponseShape,
    pub record_key_field: &'static str,
    pub event_date_field: Option<&'static str>,
    pub verified_from: &'static str,
}

pub const NEWS: Dataset = Dataset {
    name: "news",
    path: "/openapi/v1/news",
    query: &[("page_size", "15"), ("category_list", "1,2,3,4,7,13")],
    page_parameter: Some("page_num"),
    response_shape: ResponseShape::DataList,
    record_key_field: "id",
    event_date_field: None,
    verified_from: "CryptoPulse V1 index.html, srcSosoValueNews",
};

const ETF_QUERY_BTC: &[(&str, &str)] =
    &[("symbol", "BTC"), ("country_code", "US"), ("limit", "30")];
const ETF_QUERY_ETH: &[(&str, &str)] =
    &[("symbol", "ETH"), ("country_code", "US"), ("limit", "30")];
const ETF_QUERY_SOL: &[(&str, &str)] =
    &[("symbol", "SOL"), ("country_code", "US"), ("limit", "30")];
const ETF_QUERY_LINK: &[(&str, &str)] =
    &[("symbol", "LINK"), ("country_code", "US"), ("limit", "30")];

pub const ETF_BTC: Dataset = Dataset {
    name: "etf_btc",
    path: "/openapi/v1/etfs/summary-history",
    query: ETF_QUERY_BTC,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "CryptoPulse V1 index.html, fetchSosoEtfFlows",
};
pub const ETF_ETH: Dataset = Dataset {
    name: "etf_eth",
    path: "/openapi/v1/etfs/summary-history",
    query: ETF_QUERY_ETH,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "CryptoPulse V1 index.html, fetchSosoEtfFlows",
};
pub const ETF_SOL: Dataset = Dataset {
    name: "etf_sol",
    path: "/openapi/v1/etfs/summary-history",
    query: ETF_QUERY_SOL,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "CryptoPulse V1 index.html, fetchSosoEtfFlows",
};
pub const ETF_LINK: Dataset = Dataset {
    name: "etf_link",
    path: "/openapi/v1/etfs/summary-history",
    query: ETF_QUERY_LINK,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "CryptoPulse V1 index.html, fetchSosoEtfFlows",
};

pub const MACRO_EVENTS: Dataset = Dataset {
    name: "macro_events",
    path: "/openapi/v1/macro/events",
    query: &[],
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "SoSoValue API Docs: GET /macro/events",
};
pub const MACRO_RATES: Dataset = Dataset {
    name: "macro_rates",
    path: "/openapi/v1/macro/rates",
    query: &[],
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "code",
    event_date_field: Some("latest_date"),
    verified_from: "SoSoValue API Docs: GET /macro/rates",
};
pub const FOMC_PROBABILITIES: Dataset = Dataset {
    name: "macro_fomc_probabilities",
    path: "/openapi/v1/macro/fomc-probabilities",
    query: &[],
    page_parameter: None,
    response_shape: ResponseShape::DataObject,
    record_key_field: "as_of",
    event_date_field: None,
    verified_from: "SoSoValue API Docs: GET /macro/fomc-probabilities",
};

const RATE_HISTORY_LIMIT: &[(&str, &str)] = &[("limit", "1000")];
pub const RATE_HISTORY_SOFR: Dataset = Dataset {
    name: "macro_rate_history_sofr",
    path: "/openapi/v1/macro/rates/sofr/history",
    query: RATE_HISTORY_LIMIT,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "SoSoValue API Docs: GET /macro/rates/{code}/history",
};
pub const RATE_HISTORY_TGCR: Dataset = Dataset {
    name: "macro_rate_history_tgcr",
    path: "/openapi/v1/macro/rates/tgcr/history",
    query: RATE_HISTORY_LIMIT,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "SoSoValue API Docs: GET /macro/rates/{code}/history",
};
pub const RATE_HISTORY_BGCR: Dataset = Dataset {
    name: "macro_rate_history_bgcr",
    path: "/openapi/v1/macro/rates/bgcr/history",
    query: RATE_HISTORY_LIMIT,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "SoSoValue API Docs: GET /macro/rates/{code}/history",
};
pub const RATE_HISTORY_ON_RRP: Dataset = Dataset {
    name: "macro_rate_history_on_rrp",
    path: "/openapi/v1/macro/rates/on-rrp/history",
    query: RATE_HISTORY_LIMIT,
    page_parameter: None,
    response_shape: ResponseShape::DataArray,
    record_key_field: "date",
    event_date_field: Some("date"),
    verified_from: "SoSoValue API Docs: GET /macro/rates/{code}/history",
};

/// Static daily datasets. Macro event history is handled dynamically from
/// the exact names returned by MACRO_EVENTS; HYPE ETF coverage is unsupported.
pub const DATASETS: &[Dataset] = &[
    NEWS,
    ETF_BTC,
    ETF_ETH,
    ETF_SOL,
    ETF_LINK,
    MACRO_RATES,
    FOMC_PROBABILITIES,
    RATE_HISTORY_SOFR,
    RATE_HISTORY_TGCR,
    RATE_HISTORY_BGCR,
    RATE_HISTORY_ON_RRP,
];

#[derive(Debug, Clone, PartialEq)]
pub struct Item {
    pub record_key: String,
    /// YYYY-MM-DD when the verified source contract provides a date.
    pub event_date: Option<String>,
    pub payload: Value,
}

pub fn page_url(d: &Dataset, page: u32) -> String {
    let mut params: Vec<String> = Vec::new();
    if let Some(parameter) = d.page_parameter {
        params.push(format!("{parameter}={page}"));
    }
    for (key, value) in d.query {
        params.push(format!("{key}={value}"));
    }
    let base = format!("{BASE_URL}{}", d.path);
    if params.is_empty() {
        base
    } else {
        format!("{base}?{}", params.join("&"))
    }
}

/// Description of a request, safe to store: no key or header values.
pub fn request_description(d: &Dataset, page: u32) -> Value {
    let mut query = Map::new();
    for (key, value) in d.query {
        query.insert((*key).to_string(), Value::from(*value));
    }
    if let Some(parameter) = d.page_parameter {
        query.insert(parameter.to_string(), Value::from(page));
    }
    json!({
        "method": "GET",
        "base_url": BASE_URL,
        "path": d.path,
        "query": query,
        "attribution": ATTRIBUTION,
        "verified_from": d.verified_from,
    })
}

fn sha256_hex(b: &[u8]) -> String {
    Sha256::digest(b)
        .iter()
        .map(|x| format!("{x:02x}"))
        .collect()
}

fn scalar_text(value: &Value) -> Option<String> {
    match value {
        Value::String(s) if !s.is_empty() && s.len() <= 100 => Some(s.clone()),
        Value::Number(n) => Some(n.to_string()),
        _ => None,
    }
}

fn valid_iso_date(value: &str) -> bool {
    let b = value.as_bytes();
    b.len() == 10
        && b[4] == b'-'
        && b[7] == b'-'
        && b.iter()
            .enumerate()
            .all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit())
}

/// Parse one response using the response envelope proven for this dataset.
pub fn parse_response(body: &[u8], d: &Dataset) -> Result<Vec<Item>, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("sosovalue: {e}")))?;
    let data = v
        .get("data")
        .ok_or_else(|| IngestError::Parse("sosovalue: response has no data".into()))?;
    let list = match d.response_shape {
        ResponseShape::DataList => data.get("list").and_then(Value::as_array),
        ResponseShape::DataArray => data.as_array(),
        ResponseShape::DataObject => {
            if data.is_object() {
                return Ok(vec![Item {
                    record_key: data
                        .get(d.record_key_field)
                        .and_then(scalar_text)
                        .map(|value| format!("{}:{value}", d.record_key_field))
                        .unwrap_or_else(|| {
                            format!("sha256:{}", sha256_hex(data.to_string().as_bytes()))
                        }),
                    event_date: None,
                    payload: data.clone(),
                }]);
            }
            return Err(IngestError::Parse(format!(
                "sosovalue {}: response data is not an object",
                d.name
            )));
        }
    }
    .ok_or_else(|| IngestError::Parse("sosovalue: response data has the wrong shape".into()))?;

    list.iter()
        .map(|item| {
            if !item.is_object() {
                return Err(IngestError::Parse(
                    "sosovalue: list item is not an object".into(),
                ));
            }
            let key = item
                .get(d.record_key_field)
                .and_then(scalar_text)
                .map(|value| format!("{}:{value}", d.record_key_field))
                .unwrap_or_else(|| format!("sha256:{}", sha256_hex(item.to_string().as_bytes())));
            let event_date = match d.event_date_field {
                Some(field) => item
                    .get(field)
                    .and_then(Value::as_str)
                    .filter(|value| valid_iso_date(value))
                    .map(str::to_string),
                None => None,
            };
            if d.event_date_field.is_some() && event_date.is_none() {
                return Err(IngestError::Parse(format!(
                    "sosovalue {}: record has no valid event date",
                    d.name
                )));
            }
            Ok(Item {
                record_key: key,
                event_date,
                payload: item.clone(),
            })
        })
        .collect()
}

/// URL-encode one provider path segment. Event names can contain spaces and '&'.
pub fn encode_path_segment(value: &str) -> String {
    let mut out = String::new();
    for byte in value.bytes() {
        if byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.' | b'~') {
            out.push(byte as char);
        } else {
            out.push_str(&format!("%{byte:02X}"));
        }
    }
    out
}

/// Parse a dynamic SoSoValue data[] response using the documented row identity.
pub fn parse_dynamic_array(
    body: &[u8],
    dataset_name: &str,
    record_key_field: &str,
    event_date_field: Option<&str>,
) -> Result<Vec<Item>, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("sosovalue: {e}")))?;
    let list = v.get("data").and_then(Value::as_array).ok_or_else(|| {
        IngestError::Parse(format!("sosovalue {dataset_name}: data is not an array"))
    })?;
    list.iter()
        .map(|item| {
            if !item.is_object() {
                return Err(IngestError::Parse(format!(
                    "sosovalue {dataset_name}: item is not an object"
                )));
            }
            let key = item
                .get(record_key_field)
                .and_then(scalar_text)
                .map(|value| format!("{record_key_field}:{value}"))
                .unwrap_or_else(|| format!("sha256:{}", sha256_hex(item.to_string().as_bytes())));
            let event_date = match event_date_field {
                Some(field) => item
                    .get(field)
                    .and_then(Value::as_str)
                    .filter(|value| valid_iso_date(value))
                    .map(str::to_string),
                None => None,
            };
            if event_date_field.is_some() && event_date.is_none() {
                return Err(IngestError::Parse(format!(
                    "sosovalue {dataset_name}: item has no valid event date"
                )));
            }
            Ok(Item {
                record_key: key,
                event_date,
                payload: item.clone(),
            })
        })
        .collect()
}

/// Parse a documented v1 page-number response: data.list[].
pub fn parse_dynamic_list(
    body: &[u8],
    dataset_name: &str,
    record_key_field: &str,
    event_date_field: Option<&str>,
) -> Result<Vec<Item>, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("sosovalue: {e}")))?;
    let list = v
        .get("data")
        .and_then(|d| d.get("list"))
        .and_then(Value::as_array)
        .ok_or_else(|| {
            IngestError::Parse(format!("sosovalue {dataset_name}: data.list is missing"))
        })?;
    parse_rows(list, dataset_name, record_key_field, event_date_field)
}

/// Parse a documented v1 single-object response. The caller supplies a stable
/// record key (for current token-economics snapshots this is "current").
pub fn parse_dynamic_object(
    body: &[u8],
    dataset_name: &str,
    fixed_record_key: &str,
) -> Result<Vec<Item>, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("sosovalue: {e}")))?;
    let data = v
        .get("data")
        .filter(|value| value.is_object())
        .ok_or_else(|| {
            IngestError::Parse(format!("sosovalue {dataset_name}: data object is missing"))
        })?;
    Ok(vec![Item {
        record_key: fixed_record_key.to_string(),
        event_date: None,
        payload: data.clone(),
    }])
}

fn parse_rows(
    list: &[Value],
    dataset_name: &str,
    record_key_field: &str,
    event_date_field: Option<&str>,
) -> Result<Vec<Item>, IngestError> {
    list.iter()
        .map(|item| {
            if !item.is_object() {
                return Err(IngestError::Parse(format!(
                    "sosovalue {dataset_name}: item is not an object"
                )));
            }
            let key = item
                .get(record_key_field)
                .and_then(scalar_text)
                .map(|value| format!("{record_key_field}:{value}"))
                .unwrap_or_else(|| format!("sha256:{}", sha256_hex(item.to_string().as_bytes())));
            let event_date = match event_date_field {
                Some(field) => item
                    .get(field)
                    .and_then(Value::as_str)
                    .filter(|value| valid_iso_date(value))
                    .map(str::to_string),
                None => None,
            };
            if event_date_field.is_some() && event_date.is_none() {
                return Err(IngestError::Parse(format!(
                    "sosovalue {dataset_name}: item has no valid event date"
                )));
            }
            Ok(Item {
                record_key: key,
                event_date,
                payload: item.clone(),
            })
        })
        .collect()
}

pub fn fetch_page<T: Transport>(
    t: &T,
    api_key: &str,
    d: &Dataset,
    page: u32,
) -> Result<Vec<Item>, IngestError> {
    if api_key.is_empty() {
        return Err(IngestError::Mapping("sosovalue: API key is empty".into()));
    }
    let body = t.get_with_headers(&page_url(d, page), &[(API_KEY_HEADER, api_key)])?;
    parse_response(&body, d)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[test]
    fn news_url_matches_the_legacy_contract() {
        assert_eq!(
            page_url(&NEWS, 1),
            "https://openapi.sosovalue.com/openapi/v1/news?page_num=1&page_size=15&category_list=1,2,3,4,7,13"
        );
    }

    #[test]
    fn etf_urls_match_the_legacy_contract_and_are_single_request() {
        assert_eq!(
            page_url(&ETF_BTC, 1),
            "https://openapi.sosovalue.com/openapi/v1/etfs/summary-history?symbol=BTC&country_code=US&limit=30"
        );
        assert_eq!(
            page_url(&ETF_ETH, 1)
                .split("symbol=")
                .nth(1)
                .unwrap()
                .split('&')
                .next(),
            Some("ETH")
        );
        assert_eq!(
            page_url(&ETF_SOL, 1)
                .split("symbol=")
                .nth(1)
                .unwrap()
                .split('&')
                .next(),
            Some("SOL")
        );
        assert_eq!(
            page_url(&ETF_LINK, 1)
                .split("symbol=")
                .nth(1)
                .unwrap()
                .split('&')
                .next(),
            Some("LINK")
        );
        assert!(ETF_BTC.page_parameter.is_none());
    }

    #[test]
    fn request_description_has_attribution_and_no_secret() {
        let d = request_description(&NEWS, 2);
        let text = d.to_string();
        assert!(!text.contains(API_KEY_HEADER) && !text.contains("SECRET"));
        assert_eq!(d["query"]["page_num"], 2);
        assert_eq!(d["attribution"], ATTRIBUTION);
        let etf = request_description(&ETF_BTC, 1);
        assert!(etf.get("page_num").is_none());
        assert_eq!(etf["query"]["symbol"], "BTC");
    }

    #[test]
    fn macro_urls_and_response_shapes_match_official_contracts() {
        assert_eq!(
            page_url(&MACRO_EVENTS, 1),
            "https://openapi.sosovalue.com/openapi/v1/macro/events"
        );
        assert_eq!(
            page_url(&MACRO_RATES, 1),
            "https://openapi.sosovalue.com/openapi/v1/macro/rates"
        );
        assert_eq!(
            page_url(&RATE_HISTORY_SOFR, 1),
            "https://openapi.sosovalue.com/openapi/v1/macro/rates/sofr/history?limit=1000"
        );
        assert_eq!(
            page_url(&RATE_HISTORY_ON_RRP, 1),
            "https://openapi.sosovalue.com/openapi/v1/macro/rates/on-rrp/history?limit=1000"
        );

        let calendar = br#"{"code":0,"data":[{"date":"2026-12-14","events":["CPI (YoY)"]}]}"#;
        let items = parse_response(calendar, &MACRO_EVENTS).unwrap();
        assert_eq!(items[0].record_key, "date:2026-12-14");
        assert_eq!(items[0].event_date.as_deref(), Some("2026-12-14"));

        let rates = br#"{"code":0,"data":[{"code":"sofr","unit":"percent","latest_date":"2026-12-12","latest_value":"3.65"}]}"#;
        let items = parse_response(rates, &MACRO_RATES).unwrap();
        assert_eq!(items[0].record_key, "code:sofr");
        assert_eq!(items[0].event_date.as_deref(), Some("2026-12-12"));

        let fomc =
            br#"{"code":0,"data":{"as_of":1790000000000,"rate_ranges":["300-325"],"meetings":[]}}"#;
        let items = parse_response(fomc, &FOMC_PROBABILITIES).unwrap();
        assert_eq!(items.len(), 1);
        assert_eq!(items[0].record_key, "as_of:1790000000000");
    }

    #[test]
    fn dynamic_macro_event_contract_encodes_names_and_preserves_values() {
        assert_eq!(
            encode_path_segment("S&P Global Services PMI"),
            "S%26P%20Global%20Services%20PMI"
        );
        let body = br#"{"code":0,"data":[
            {"date":"2026-07-14","actual":"3.5%","forecast":"3.8%","previous":"4.2%"},
            {"date":"2026-06-14","actual":"","forecast":"3.9%","previous":"3.7%"}
        ]}"#;
        let items = parse_dynamic_array(body, "macro_event_cpi_yoy", "date", Some("date")).unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].record_key, "date:2026-07-14");
        assert_eq!(items[0].event_date.as_deref(), Some("2026-07-14"));
        assert_eq!(items[0].payload["actual"], "3.5%");
        assert_eq!(items[1].payload["actual"], "");
    }

    #[test]
    fn dynamic_supply_and_token_economics_shapes_are_preserved() {
        let supply = br#"{"code":0,"data":{"list":[
            {"date":"2026-12-12","max_supply":"1000","total_supply":"900","circulating_supply":800}
        ],"page":1,"page_size":100,"total":1}}"#;
        let items = parse_dynamic_list(supply, "supply_btc", "date", Some("date")).unwrap();
        assert_eq!(items[0].record_key, "date:2026-12-12");
        assert_eq!(items[0].payload["max_supply"], "1000");
        assert_eq!(items[0].payload["circulating_supply"], 800);

        let token = br#"{"code":0,"data":{"token_allocation":[
            {"holder":"Community Reserve","percentage":38}
        ],"token_unlock":{"unlocked":"40500000","total_locked":"1000000"},"unlock_timeline":[]}}"#;
        let items = parse_dynamic_object(token, "token_economics_btc", "current").unwrap();
        assert_eq!(items[0].record_key, "current");
        assert_eq!(items[0].payload["token_unlock"]["unlocked"], "40500000");
    }

    #[test]
    fn news_records_get_stable_ids_and_keep_payloads() {
        let body = br#"{"code":0,"data":{"list":[
            {"id":"a1","title":"x"},{"id":77,"title":"y"},{"title":"no id"}]}}"#;
        let items = parse_response(body, &NEWS).unwrap();
        assert_eq!(items[0].record_key, "id:a1");
        assert_eq!(items[1].record_key, "id:77");
        assert!(items[2].record_key.starts_with("sha256:") && items[2].record_key.len() == 71);
        assert_eq!(items[0].payload["title"], "x");
        assert!(items[0].event_date.is_none());
    }

    #[test]
    fn etf_rows_are_keyed_by_date_and_expose_event_date() {
        let body = br#"{"code":0,"message":"success","data":[
            {"date":"2026-12-12","total_net_inflow":123456.78},
            {"date":"2026-12-11","total_net_inflow":-987.5}]}"#;
        let items = parse_response(body, &ETF_BTC).unwrap();
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].record_key, "date:2026-12-12");
        assert_eq!(items[0].event_date.as_deref(), Some("2026-12-12"));
        assert_eq!(items[0].payload["total_net_inflow"], 123456.78);
    }

    #[test]
    fn bad_envelopes_and_invalid_etf_dates_are_errors() {
        assert!(parse_response(b"{}", &NEWS).is_err());
        assert!(parse_response(br#"{"data":{"list":{}}}"#, &NEWS).is_err());
        assert!(parse_response(br#"{"data":{"list":[1]}}"#, &NEWS).is_err());
        assert!(parse_response(b"not json", &NEWS).is_err());
        assert_eq!(
            parse_response(br#"{"data":{"list":[]}}"#, &NEWS).unwrap(),
            vec![]
        );
        assert!(parse_response(
            br#"{"data":[{"date":"12/12/2026","total_net_inflow":1}]}"#,
            &ETF_BTC
        )
        .is_err());
    }

    type Call = (String, Vec<(String, String)>);
    struct Rec(RefCell<Vec<Call>>);
    impl Transport for Rec {
        fn post_json(&self, _u: &str, _b: &Value) -> Result<Vec<u8>, IngestError> {
            unreachable!()
        }
        fn get(&self, _u: &str) -> Result<Vec<u8>, IngestError> {
            unreachable!("the key must go in a header")
        }
        fn get_with_headers(&self, u: &str, h: &[(&str, &str)]) -> Result<Vec<u8>, IngestError> {
            self.0.borrow_mut().push((
                u.into(),
                h.iter()
                    .map(|(a, b)| (a.to_string(), b.to_string()))
                    .collect(),
            ));
            Err(IngestError::Http { status: 401 })
        }
    }

    #[test]
    fn key_goes_only_in_the_header_and_not_in_errors() {
        let t = Rec(RefCell::new(vec![]));
        let err = fetch_page(&t, "SECRET-123", &NEWS, 1).unwrap_err();
        assert!(!err.to_string().contains("SECRET-123"));
        let calls = t.0.borrow();
        assert!(!calls[0].0.contains("SECRET-123"));
        assert_eq!(
            calls[0].1,
            vec![(API_KEY_HEADER.to_string(), "SECRET-123".to_string())]
        );
        assert!(fetch_page(&t, "", &NEWS, 1).is_err());
    }
}
