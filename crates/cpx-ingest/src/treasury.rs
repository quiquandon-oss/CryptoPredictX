//! Read-only U.S. Treasury daily par-yield curve adapter.
//!
//! The XML parser maps the named OData properties NEW_DATE, BC_2YEAR and
//! BC_10YEAR. It never relies on field position and does not persist data.
use crate::{
    error::IngestError,
    macro_data::{date_ordinal, sha256_hex, valid_decimal, valid_utc_timestamp},
    transport::Transport,
};
use std::collections::HashSet;

const BASE: &str =
    "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml";
const MC_METHOD_START: &str = "2021-12-06";
/// Official Treasury XML feed caps unpaginated / `all` pages at 300 rows without rel="next".
const TREASURY_PAGE_CAP: usize = 300;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TreasuryTenor {
    TwoYear,
    TenYear,
}

impl TreasuryTenor {
    pub fn label(self) -> &'static str {
        match self {
            Self::TwoYear => "2Y",
            Self::TenYear => "10Y",
        }
    }

    pub fn property_key(self) -> &'static str {
        match self {
            Self::TwoYear => "BC_2YEAR",
            Self::TenYear => "BC_10YEAR",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TreasuryYieldObservation {
    pub source: &'static str,
    pub dataset: &'static str,
    pub series_key: &'static str,
    pub tenor: &'static str,
    pub observation_date: String,
    pub value_percent_per_annum: String,
    pub frequency: &'static str,
    pub curve_type: &'static str,
    pub quote_basis: &'static str,
    pub methodology: &'static str,
    /// Bulk Atom feed `<updated>` metadata, NOT an original publication or vintage timestamp.
    /// Collectors must rely on `first_seen_utc` and `raw_response_sha256` for point-in-time safety.
    pub feed_updated_at_utc: String,
    pub raw_response_sha256: String,
    pub retrieved_at_utc: String,
}

struct RawEntry {
    observation_date: String,
    two_year: Option<String>,
    ten_year: Option<String>,
    updated_at_utc: String,
}

pub struct TreasuryYieldClient<'a, T: Transport> {
    transport: &'a T,
}

impl<'a, T: Transport> TreasuryYieldClient<'a, T> {
    pub fn new(transport: &'a T) -> Self {
        Self { transport }
    }

    /// Fetch one Treasury par-yield tenor over a bounded date range.
    /// No persistence, cache, archive or model side effects.
    pub fn observations(
        &self,
        tenor: TreasuryTenor,
        start: &str,
        end: &str,
        retrieved_at_utc: &str,
    ) -> Result<Vec<TreasuryYieldObservation>, IngestError> {
        let start_day = date_ordinal(start)
            .ok_or_else(|| IngestError::Mapping("invalid Treasury start date".into()))?;
        let end_day = date_ordinal(end)
            .ok_or_else(|| IngestError::Mapping("invalid Treasury end date".into()))?;
        if end_day < start_day || end_day - start_day > 400 {
            return Err(IngestError::Mapping(
                "Treasury date range is reversed or exceeds 400 days".into(),
            ));
        }
        if !valid_utc_timestamp(retrieved_at_utc) {
            return Err(IngestError::Mapping(
                "retrieved_at_utc must be an RFC3339 UTC timestamp".into(),
            ));
        }

        let start_year = start[0..4]
            .parse::<i32>()
            .map_err(|_| IngestError::Mapping("invalid Treasury start year".into()))?;
        let end_year = end[0..4]
            .parse::<i32>()
            .map_err(|_| IngestError::Mapping("invalid Treasury end year".into()))?;
        let mc_start =
            date_ordinal(MC_METHOD_START).expect("constant Treasury methodology date is valid");

        let mut seen_dates = HashSet::new();
        let mut out = Vec::new();
        for year in start_year..=end_year {
            let url = format!("{BASE}?data=daily_treasury_yield_curve&field_tdr_date_value={year}");
            let body = self
                .transport
                .get_with_headers(&url, &[("Accept", "application/atom+xml")])?;
            let raw_response_sha256 = sha256_hex(&body);
            let entries = parse_entries(&body)?;
            if !entries.is_empty()
                && !entries.iter().any(|entry| match tenor {
                    TreasuryTenor::TwoYear => entry.two_year.is_some(),
                    TreasuryTenor::TenYear => entry.ten_year.is_some(),
                })
            {
                return Err(IngestError::Parse(format!(
                    "Treasury XML response omitted requested {} property in every entry",
                    tenor.property_key()
                )));
            }
            for entry in entries {
                let day = date_ordinal(&entry.observation_date).ok_or_else(|| {
                    IngestError::Parse("Treasury XML contains an invalid observation date".into())
                })?;
                if !seen_dates.insert(entry.observation_date.clone()) {
                    return Err(IngestError::Parse(
                        "Treasury XML contains duplicate observation date".into(),
                    ));
                }
                if day < start_day || day > end_day {
                    continue;
                }

                let Some(value) = (match tenor {
                    TreasuryTenor::TwoYear => entry.two_year,
                    TreasuryTenor::TenYear => entry.ten_year,
                }) else {
                    continue;
                };
                if value.is_empty() || value == "." {
                    continue;
                }
                if !valid_decimal(&value) {
                    return Err(IngestError::Parse(
                        "Treasury XML contains a non-numeric par-yield value".into(),
                    ));
                }

                out.push(TreasuryYieldObservation {
                    source: "U.S. Treasury",
                    dataset: "daily_treasury_yield_curve",
                    series_key: tenor.property_key(),
                    tenor: tenor.label(),
                    observation_date: entry.observation_date,
                    value_percent_per_annum: value,
                    frequency: "daily_businessday",
                    curve_type: "nominal_par_yield_curve",
                    quote_basis: "indicative_bid_side_quotations",
                    methodology: if day >= mc_start {
                        "monotone_convex_spline"
                    } else {
                        "quasi_cubic_hermite_spline"
                    },
                    feed_updated_at_utc: entry.updated_at_utc,
                    raw_response_sha256: raw_response_sha256.clone(),
                    retrieved_at_utc: retrieved_at_utc.to_string(),
                });
            }
        }
        out.sort_by(|a, b| a.observation_date.cmp(&b.observation_date));
        Ok(out)
    }
}

fn parse_entries(body: &[u8]) -> Result<Vec<RawEntry>, IngestError> {
    let xml = std::str::from_utf8(body)
        .map_err(|_| IngestError::Parse("Treasury response is not UTF-8 XML".into()))?;
    if !xml.contains("<feed") {
        return Err(IngestError::Parse(
            "Treasury response is not an Atom feed".into(),
        ));
    }
    if has_next_link(xml) {
        return Err(IngestError::Parse(
            "Treasury XML response contains pagination link rel=next".into(),
        ));
    }

    let mut remaining = xml;
    let mut rows = Vec::new();
    while let Some(start) = find_opening_tag(remaining, "entry") {
        let after_start = &remaining[start..];
        let end = after_start
            .find("</entry>")
            .ok_or_else(|| IngestError::Parse("Treasury XML has an unterminated entry".into()))?;
        let entry = &after_start[..end + "</entry>".len()];

        let raw_date = tag_value(entry, "d:NEW_DATE", false)?;
        let (date, time) = raw_date
            .split_once('T')
            .ok_or_else(|| IngestError::Parse("Treasury NEW_DATE is not a date-time".into()))?;
        if time != "00:00:00" || date_ordinal(date).is_none() {
            return Err(IngestError::Parse(
                "Treasury NEW_DATE is not a valid date-only observation".into(),
            ));
        }

        let updated_at_utc = tag_value(entry, "updated", false)?;
        if !valid_utc_timestamp(&updated_at_utc) {
            return Err(IngestError::Parse(
                "Treasury entry updated timestamp is invalid".into(),
            ));
        }

        rows.push(RawEntry {
            observation_date: date.to_string(),
            two_year: optional_tag_value(entry, "d:BC_2YEAR")?,
            ten_year: optional_tag_value(entry, "d:BC_10YEAR")?,
            updated_at_utc,
        });
        remaining = &after_start[end + "</entry>".len()..];
    }
    if rows.len() >= TREASURY_PAGE_CAP {
        return Err(IngestError::Parse(
            "Treasury XML response hit the 300-row page cap and may be truncated".into(),
        ));
    }
    Ok(rows)
}

/// Defensive check for Atom `rel="next"` links (allowing optional whitespace around `=`).
/// Note: the live U.S. Treasury XML feed paginates by numeric `page` query parameter and omits
/// `rel="next"`; `TREASURY_PAGE_CAP` (300 rows) is the primary truncation guard.
fn has_next_link(xml: &str) -> bool {
    let mut remaining = xml;
    while let Some(start) = find_opening_tag(remaining, "link") {
        let after = &remaining[start..];
        let Some(end) = after.find('>') else {
            break;
        };
        let attrs = &after[..end];
        let compact: String = attrs.chars().filter(|c| !c.is_ascii_whitespace()).collect();
        if compact.contains("rel=\"next\"") || compact.contains("rel='next'") {
            return true;
        }
        remaining = &after[end + 1..];
    }
    false
}

/// Find `<{tag}` only when followed by XML tag-name boundary (`>`, `/`, or ASCII whitespace),
/// preventing prefix collisions such as `d:BC_2YEAR` matching `d:BC_2YEARDISPLAY`.
fn find_opening_tag(xml: &str, tag: &str) -> Option<usize> {
    let needle = format!("<{tag}");
    let mut offset = 0;
    while let Some(rel) = xml[offset..].find(&needle) {
        let pos = offset + rel;
        let next_byte = xml.as_bytes().get(pos + needle.len()).copied();
        if matches!(next_byte, Some(b'>' | b'/' | b' ' | b'\t' | b'\r' | b'\n')) {
            return Some(pos);
        }
        offset = pos + needle.len();
    }
    None
}

fn is_odata_null_attr(attrs: &str) -> bool {
    attrs.contains("m:null=\"true\"") || attrs.contains("m:null='true'")
}

/// Return `Ok(None)` when an optional property element is completely absent from an entry,
/// and `Ok(Some(value))` whenever the element is present (including `m:null="true"`,
/// self-closing, or empty content). The live U.S. Treasury XML feed omits unavailable optional
/// tenor elements rather than emitting `m:null="true"`
/// (https://home.treasury.gov/developer-notice-xml-changes).
fn optional_tag_value(xml: &str, tag: &str) -> Result<Option<String>, IngestError> {
    if find_opening_tag(xml, tag).is_none() {
        return Ok(None);
    }
    tag_value(xml, tag, true).map(Some)
}

fn tag_value(xml: &str, tag: &str, allow_null: bool) -> Result<String, IngestError> {
    let start = find_opening_tag(xml, tag)
        .ok_or_else(|| IngestError::Parse(format!("Treasury XML missing {tag}")))?;
    let after_opening = &xml[start..];
    let open_end = after_opening
        .find('>')
        .ok_or_else(|| IngestError::Parse("Treasury XML has an invalid opening tag".into()))?;
    let opening_tag = &after_opening[..open_end];
    let attrs = opening_tag.strip_prefix(&format!("<{tag}")).unwrap_or("");
    let self_closing = opening_tag.trim_end().ends_with('/');
    let is_null = is_odata_null_attr(attrs);

    if self_closing {
        if allow_null && (is_null || attrs.trim().trim_end_matches('/').is_empty()) {
            return Ok(String::new());
        }
        return Err(IngestError::Parse(format!(
            "Treasury XML {tag} is unexpectedly self-closing"
        )));
    }

    let content_start = start + open_end + 1;
    let closing = format!("</{tag}>");
    let end = xml[content_start..]
        .find(&closing)
        .map(|offset| content_start + offset)
        .ok_or_else(|| IngestError::Parse(format!("Treasury XML missing closing {tag}")))?;
    let value = xml[content_start..end].trim();
    if value.contains('<') || value.contains('>') {
        return Err(IngestError::Parse(
            "Treasury XML field contains nested markup".into(),
        ));
    }
    if is_null && value.is_empty() {
        return if allow_null {
            Ok(String::new())
        } else {
            Err(IngestError::Parse(format!("Treasury XML {tag} is null")))
        };
    }
    Ok(value.to_string())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    struct Fake {
        body: Vec<u8>,
        requests: RefCell<Vec<String>>,
    }

    impl Transport for Fake {
        fn post_json(&self, _: &str, _: &serde_json::Value) -> Result<Vec<u8>, IngestError> {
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
            assert_eq!(headers, &[("Accept", "application/atom+xml")]);
            self.requests.borrow_mut().push(url.to_string());
            Ok(self.body.clone())
        }
    }

    fn fake(body: &str) -> Fake {
        Fake {
            body: body.as_bytes().to_vec(),
            requests: RefCell::new(Vec::new()),
        }
    }

    const XML: &str = r#"<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
        xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
        <updated>2026-12-18T20:49:18Z</updated>
        <entry>
            <updated>2026-12-18T20:49:18Z</updated>
            <content type="application/xml">
                <m:properties>
                    <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                    <d:BC_10YEAR m:type="Edm.Double">4.98</d:BC_10YEAR>
                    <d:BC_2YEAR m:type="Edm.Double">4.81</d:BC_2YEAR>
                </m:properties>
            </content>
        </entry>
    </feed>"#;

    #[test]
    fn maps_named_treasury_properties_not_xml_position() {
        let two = fake(XML);
        let rows = TreasuryYieldClient::new(&two)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].series_key, "BC_2YEAR");
        assert_eq!(rows[0].value_percent_per_annum, "4.81");
        assert_eq!(rows[0].methodology, "monotone_convex_spline");
        assert_eq!(rows[0].feed_updated_at_utc, "2026-12-18T20:49:18Z");
        assert!(two.requests.borrow()[0].contains("field_tdr_date_value=2026"));

        let ten = fake(XML);
        let rows = TreasuryYieldClient::new(&ten)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert_eq!(rows[0].series_key, "BC_10YEAR");
        assert_eq!(rows[0].value_percent_per_annum, "4.98");
    }

    #[test]
    fn skips_missing_values_without_forward_fill() {
        let xml = XML.replace(">4.81<", "><").replace(">4.98<", ">.<");
        let t = fake(&xml);
        let two = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        let ten = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert!(two.is_empty());
        assert!(ten.is_empty());
    }

    #[test]
    fn rejects_bad_values_dates_and_timestamps() {
        let t = fake(&XML.replace(">4.81<", ">NaN<"));
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .is_err());

        let t = fake(&XML.replace("2026-12-18T00:00:00", "2026-02-31T00:00:00"));
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .is_err());

        let t = fake(XML);
        assert!(TreasuryYieldClient::new(&t)
            .observations(TreasuryTenor::TwoYear, "2026-12-18", "2026-12-18", "bad",)
            .is_err());
    }

    #[test]
    fn rejects_reversed_or_oversized_ranges_without_network() {
        let t = fake(XML);
        let c = TreasuryYieldClient::new(&t);
        assert!(c
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-19",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .is_err());
        assert!(c
            .observations(
                TreasuryTenor::TwoYear,
                "2025-01-01",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .is_err());
        assert!(t.requests.borrow().is_empty());
    }

    #[test]
    fn uses_pre_and_post_december_2021_methodology_labels() {
        let old_xml = XML
            .replace("2026-12-18", "2021-12-03")
            .replace(">4.98<", ">1.98<")
            .replace(">4.81<", ">0.81<");
        let t = fake(&old_xml);
        let rows = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2021-12-03",
                "2021-12-03",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert_eq!(rows[0].methodology, "quasi_cubic_hermite_spline");
    }

    #[test]
    fn matches_exact_tag_name_not_display_prefix_collision() {
        let xml = XML.replace(
            "<d:BC_2YEAR m:type=\"Edm.Double\">4.81</d:BC_2YEAR>",
            "<d:BC_2YEARDISPLAY m:type=\"Edm.Double\">9.99</d:BC_2YEARDISPLAY>\n                    <d:BC_2YEAR m:type=\"Edm.Double\">4.81</d:BC_2YEAR>",
        );
        let t = fake(&xml);
        let rows = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].value_percent_per_annum, "4.81");
        assert_eq!(rows[0].raw_response_sha256, sha256_hex(xml.as_bytes()));
    }

    #[test]
    fn treats_odata_null_tenor_as_missing_without_failing_feed() {
        let xml = r#"<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
            xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
            <entry>
                <updated>2026-12-17T20:43:13Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-17T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR m:null="true" />
                        <d:BC_10YEAR m:type="Edm.Double">4.95</d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
            <entry>
                <updated>2026-12-18T20:49:18Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR m:type="Edm.Double">4.81</d:BC_2YEAR>
                        <d:BC_10YEAR m:null="true"/>
                    </m:properties>
                </content>
            </entry>
        </feed>"#;
        let t = fake(xml);
        let two = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .unwrap();
        assert_eq!(two.len(), 1);
        assert_eq!(two[0].observation_date, "2026-12-18");

        let ten = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .unwrap();
        assert_eq!(ten.len(), 1);
        assert_eq!(ten[0].observation_date, "2026-12-17");
    }

    #[test]
    fn rejects_paginated_feed_and_duplicate_dates() {
        let paged = XML.replace(
            "<updated>2026-12-18T20:49:18Z</updated>\n        <entry>",
            "<link rel=\"next\" href=\"https://home.treasury.gov/next\" />\n        <updated>2026-12-18T20:49:18Z</updated>\n        <entry>",
        );
        let t = fake(&paged);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .is_err());

        let spaced = XML.replace(
            "<updated>2026-12-18T20:49:18Z</updated>\n        <entry>",
            "<link rel = \"next\" href=\"https://home.treasury.gov/next\" />\n        <updated>2026-12-18T20:49:18Z</updated>\n        <entry>",
        );
        let t = fake(&spaced);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .is_err());

        let dup = XML.replace(
            "</feed>",
            r#"<entry>
                <updated>2026-12-18T20:49:18Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                        <d:BC_10YEAR m:type="Edm.Double">4.99</d:BC_10YEAR>
                        <d:BC_2YEAR m:type="Edm.Double">4.82</d:BC_2YEAR>
                    </m:properties>
                </content>
            </entry></feed>"#,
        );
        let t = fake(&dup);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T13:14:06Z",
            )
            .is_err());
    }

    #[test]
    fn treats_omitted_optional_tenors_as_missing_without_failing_feed() {
        let xml = r#"<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
            xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
            <entry>
                <updated>2026-12-16T20:40:00Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-16T00:00:00</d:NEW_DATE>
                    </m:properties>
                </content>
            </entry>
            <entry>
                <updated>2026-12-17T20:43:13Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-17T00:00:00</d:NEW_DATE>
                        <d:BC_10YEAR m:type="Edm.Double">4.95</d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
            <entry>
                <updated>2026-12-18T20:49:18Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR m:type="Edm.Double">4.81</d:BC_2YEAR>
                    </m:properties>
                </content>
            </entry>
        </feed>"#;
        let t = fake(xml);
        let two = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-16",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .unwrap();
        assert_eq!(two.len(), 1);
        assert_eq!(two[0].observation_date, "2026-12-18");
        assert_eq!(two[0].value_percent_per_annum, "4.81");

        let ten = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-16",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .unwrap();
        assert_eq!(ten.len(), 1);
        assert_eq!(ten[0].observation_date, "2026-12-17");
        assert_eq!(ten[0].value_percent_per_annum, "4.95");

        let both_omitted = r#"<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
            xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
            <entry>
                <updated>2026-12-16T20:40:00Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-16T00:00:00</d:NEW_DATE>
                    </m:properties>
                </content>
            </entry>
        </feed>"#;
        let t_both = fake(both_omitted);
        assert!(TreasuryYieldClient::new(&t_both)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-16",
                "2026-12-16",
                "2026-12-20T16:05:00Z",
            )
            .is_err());
        assert!(TreasuryYieldClient::new(&t_both)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-16",
                "2026-12-16",
                "2026-12-20T16:05:00Z",
            )
            .is_err());
    }

    #[test]
    fn fails_closed_when_requested_tenor_absent_from_all_entries() {
        let renamed_two_year = r#"<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
            xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
            <entry>
                <updated>2026-12-17T20:43:13Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-17T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR_RENAMED m:type="Edm.Double">4.79</d:BC_2YEAR_RENAMED>
                        <d:BC_10YEAR m:type="Edm.Double">4.95</d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
            <entry>
                <updated>2026-12-18T20:49:18Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR_RENAMED m:type="Edm.Double">4.81</d:BC_2YEAR_RENAMED>
                        <d:BC_10YEAR m:type="Edm.Double">4.98</d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
        </feed>"#;
        let t = fake(renamed_two_year);
        let err = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T16:05:00Z",
            )
            .unwrap_err();
        assert!(format!("{err}").contains("BC_2YEAR"));

        // The unaffected tenor still parses normally.
        let ten = TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T16:05:00Z",
            )
            .unwrap();
        assert_eq!(ten.len(), 2);

        // A genuinely empty feed (0 entries) stays Ok(vec![]).
        let empty = fake(r#"<feed xmlns="http://www.w3.org/2005/Atom"></feed>"#);
        assert!(TreasuryYieldClient::new(&empty)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T16:05:00Z",
            )
            .unwrap()
            .is_empty());
    }

    #[test]
    fn allows_all_entries_present_but_null_or_empty_without_failing() {
        let all_null_or_empty = r#"<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
            xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
            <entry>
                <updated>2026-12-17T20:43:13Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-17T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR m:null="true" />
                        <d:BC_10YEAR></d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
            <entry>
                <updated>2026-12-18T20:49:18Z</updated>
                <content type="application/xml">
                    <m:properties>
                        <d:NEW_DATE m:type="Edm.DateTime">2026-12-18T00:00:00</d:NEW_DATE>
                        <d:BC_2YEAR/>
                        <d:BC_10YEAR m:type="Edm.Double">.</d:BC_10YEAR>
                    </m:properties>
                </content>
            </entry>
        </feed>"#;
        let t = fake(all_null_or_empty);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T16:05:00Z",
            )
            .unwrap()
            .is_empty());
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TenYear,
                "2026-12-17",
                "2026-12-18",
                "2026-12-20T16:05:00Z",
            )
            .unwrap()
            .is_empty());
    }

    #[test]
    fn rejects_missing_or_malformed_required_entry_fields() {
        let missing_new_date = XML.replace(
            "<d:NEW_DATE m:type=\"Edm.DateTime\">2026-12-18T00:00:00</d:NEW_DATE>",
            "",
        );
        let t = fake(&missing_new_date);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .is_err());

        let missing_updated = XML.replace("<updated>2026-12-18T20:49:18Z</updated>", "");
        let t = fake(&missing_updated);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .is_err());

        let malformed_new_date = XML.replace("2026-12-18T00:00:00", "2026-12-18T12:34:56");
        let t = fake(&malformed_new_date);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .is_err());

        let malformed_updated = XML.replace(
            "<updated>2026-12-18T20:49:18Z</updated>",
            "<updated>not-a-timestamp</updated>",
        );
        let t = fake(&malformed_updated);
        assert!(TreasuryYieldClient::new(&t)
            .observations(
                TreasuryTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T15:55:00Z",
            )
            .is_err());
    }
}
