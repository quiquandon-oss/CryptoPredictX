//! SoSoValue OpenAPI adapter (Free plan, owner-approved; QUI-34 comment 3cc7dcf3).
//!
//! Rules:
//! - Only request contracts that are proven by a working legacy integration
//!   are enabled. Today that is the news list used by the CryptoPulse V1
//!   Worker (`GET /openapi/v1/news`, header `x-soso-api-key`, items under
//!   `data.list`). Other datasets (ETF flows, macro, supply) are added to
//!   [`DATASETS`] only with a verified contract. No field name is guessed.
//! - The API key comes from the caller and is sent only as a request header.
//!   It is never part of a URL, a stored request description or an error.
//! - Items are archived as received. Parsing into features is QUI-36 work.
//! - The Free plan requires the credit "SoSoValue" in the product
//!   ([`ATTRIBUTION`]); QUI-40 shows it wherever SoSoValue data is used.

use crate::transport::Transport;
use crate::IngestError;
use serde_json::{json, Value};
use sha2::{Digest, Sha256};

pub const SOURCE: &str = "sosovalue";
pub const BASE_URL: &str = "https://openapi.sosovalue.com";
pub const API_KEY_HEADER: &str = "x-soso-api-key";
/// Attribution that the SoSoValue Free plan requires in the product.
pub const ATTRIBUTION: &str = "Credit SoSoValue";

/// One archived dataset with a verified request contract.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Dataset {
    pub name: &'static str,
    pub path: &'static str,
    /// Fixed query parameters, without the page number.
    pub query: &'static [(&'static str, &'static str)],
    /// Where the contract was proven.
    pub verified_from: &'static str,
}

pub const NEWS: Dataset = Dataset {
    name: "news",
    path: "/openapi/v1/news",
    query: &[("page_size", "15"), ("category_list", "1,2,3,4,7,13")],
    verified_from: "CryptoPulse V1 Worker (worker.js, SoSoValue news source)",
};

/// Datasets the daily archive collects. Add an entry only with a verified
/// contract (endpoint, parameters and response envelope).
pub const DATASETS: &[Dataset] = &[NEWS];

/// One received item, ready to archive.
#[derive(Debug, Clone, PartialEq)]
pub struct Item {
    /// `id:<provider id>` when the item has an `id`, else `sha256:<hex>` of
    /// the item.
    pub record_key: String,
    pub payload: Value,
}

pub fn page_url(d: &Dataset, page: u32) -> String {
    let mut u = format!("{BASE_URL}{}?page_num={page}", d.path);
    for (k, v) in d.query {
        u.push('&');
        u.push_str(k);
        u.push('=');
        u.push_str(v);
    }
    u
}

/// Description of a request, safe to store: no key, no header values.
pub fn request_description(d: &Dataset, page: u32) -> Value {
    let q: serde_json::Map<String, Value> = d
        .query
        .iter()
        .map(|(k, v)| (k.to_string(), Value::from(*v)))
        .collect();
    json!({
        "method": "GET",
        "base_url": BASE_URL,
        "path": d.path,
        "page_num": page,
        "query": q,
        "attribution": ATTRIBUTION,
    })
}

fn sha256_hex(b: &[u8]) -> String {
    Sha256::digest(b)
        .iter()
        .map(|x| format!("{x:02x}"))
        .collect()
}

/// Parse one list page. The envelope is `{"data": {"list": [ ... ]}}`.
/// An empty list is the end of the data.
pub fn parse_list_page(body: &[u8]) -> Result<Vec<Item>, IngestError> {
    let v: Value =
        serde_json::from_slice(body).map_err(|e| IngestError::Parse(format!("sosovalue: {e}")))?;
    let list = v
        .get("data")
        .and_then(|d| d.get("list"))
        .and_then(Value::as_array)
        .ok_or_else(|| IngestError::Parse("sosovalue: response has no data.list".into()))?;
    list.iter()
        .map(|it| {
            if !it.is_object() {
                return Err(IngestError::Parse(
                    "sosovalue: list item is not an object".into(),
                ));
            }
            let record_key = match it.get("id") {
                Some(Value::String(s)) if !s.is_empty() && s.len() <= 100 => format!("id:{s}"),
                Some(Value::Number(n)) => format!("id:{n}"),
                _ => format!("sha256:{}", sha256_hex(it.to_string().as_bytes())),
            };
            Ok(Item {
                record_key,
                payload: it.clone(),
            })
        })
        .collect()
}

/// Fetch one page of a dataset.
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
    parse_list_page(&body)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    #[test]
    fn url_matches_the_legacy_contract() {
        assert_eq!(
            page_url(&NEWS, 1),
            "https://openapi.sosovalue.com/openapi/v1/news?page_num=1&page_size=15&category_list=1,2,3,4,7,13"
        );
    }

    #[test]
    fn request_description_has_no_secret() {
        let d = request_description(&NEWS, 2);
        let t = d.to_string();
        assert!(!t.contains(API_KEY_HEADER) && !t.contains("key"));
        assert_eq!(d["page_num"], 2);
        assert_eq!(d["attribution"], ATTRIBUTION);
    }

    #[test]
    fn items_get_stable_record_keys() {
        let body = br#"{"code":0,"data":{"list":[
            {"id":"a1","title":"x"},{"id":77,"title":"y"},{"title":"no id"}]}}"#;
        let items = parse_list_page(body).unwrap();
        assert_eq!(items[0].record_key, "id:a1");
        assert_eq!(items[1].record_key, "id:77");
        assert!(items[2].record_key.starts_with("sha256:") && items[2].record_key.len() == 71);
        assert_eq!(
            parse_list_page(body).unwrap()[2].record_key,
            items[2].record_key
        );
        assert_eq!(items[0].payload["title"], "x");
    }

    #[test]
    fn bad_envelopes_are_errors() {
        assert!(parse_list_page(b"{}").is_err());
        assert!(parse_list_page(br#"{"data":{"list":{}}}"#).is_err());
        assert!(parse_list_page(br#"{"data":{"list":[1]}}"#).is_err());
        assert!(parse_list_page(b"not json").is_err());
        assert_eq!(parse_list_page(br#"{"data":{"list":[]}}"#).unwrap(), vec![]);
    }

    /// (url, headers) of each call.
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
