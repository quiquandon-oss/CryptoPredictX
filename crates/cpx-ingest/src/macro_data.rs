//! Read-only ECB macro adapter. ECB AAA spot yields are Svensson-modelled zero-coupon rates,
//! not US Treasury par yields and not FRED DGS2/DGS10 equivalents.
use crate::{error::IngestError, transport::Transport};
use sha2::{Digest, Sha256};
use std::collections::HashSet;

const BASE: &str = "https://data-api.ecb.europa.eu/service/data/YC";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EcbTenor {
    TwoYear,
    TenYear,
}

impl EcbTenor {
    pub fn label(self) -> &'static str {
        match self {
            Self::TwoYear => "2Y",
            Self::TenYear => "10Y",
        }
    }

    pub fn series_key(self) -> &'static str {
        match self {
            Self::TwoYear => "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y",
            Self::TenYear => "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EcbYieldObservation {
    pub source: &'static str,
    pub dataset: &'static str,
    pub series_key: &'static str,
    pub tenor: &'static str,
    pub observation_date: String,
    pub value_percent_per_annum: String,
    pub obs_status: Option<String>,
    pub obs_conf: Option<String>,
    pub frequency: &'static str,
    pub collection_indicator: &'static str,
    pub methodology: &'static str,
    pub raw_response_sha256: String,
    pub retrieved_at_utc: String,
}

struct RawCsvRow {
    day: String,
    value: String,
    obs_status: Option<String>,
    obs_conf: Option<String>,
}

pub struct EcbYieldClient<'a, T: Transport> {
    transport: &'a T,
}

impl<'a, T: Transport> EcbYieldClient<'a, T> {
    pub fn new(transport: &'a T) -> Self {
        Self { transport }
    }

    /// Fetch one ECB AAA euro-area spot-yield series. No persistence or model activation.
    pub fn observations(
        &self,
        tenor: EcbTenor,
        start: &str,
        end: &str,
        retrieved_at_utc: &str,
    ) -> Result<Vec<EcbYieldObservation>, IngestError> {
        Ok(self
            .observations_with_missing(tenor, start, end, retrieved_at_utc)?
            .0)
    }

    /// Like `observations`, plus the in-range dates the response lists without a value
    /// (ECB `M` rows). A consumer needs them: a later missing value must not leave an older
    /// final value in use.
    pub fn observations_with_missing(
        &self,
        tenor: EcbTenor,
        start: &str,
        end: &str,
        retrieved_at_utc: &str,
    ) -> Result<(Vec<EcbYieldObservation>, Vec<String>), IngestError> {
        let start_day = date_ordinal(start)
            .ok_or_else(|| IngestError::Mapping("invalid ECB start date".into()))?;
        let end_day =
            date_ordinal(end).ok_or_else(|| IngestError::Mapping("invalid ECB end date".into()))?;
        if end_day < start_day || end_day - start_day > 400 {
            return Err(IngestError::Mapping(
                "ECB date range is reversed or exceeds 400 days".into(),
            ));
        }
        if !valid_utc_timestamp(retrieved_at_utc) {
            return Err(IngestError::Mapping(
                "retrieved_at_utc must be an RFC3339 UTC timestamp".into(),
            ));
        }
        let url = format!(
            "{}/{}?startPeriod={}&endPeriod={}",
            BASE,
            tenor.series_key(),
            start,
            end
        );
        let body = self
            .transport
            .get_with_headers(&url, &[("Accept", "text/csv")])?;
        let raw_response_sha256 = sha256_hex(&body);
        let rows = parse_csv(&body)?;
        let mut seen_dates = HashSet::new();
        let mut out = Vec::new();
        let mut missing = Vec::new();
        for row in rows {
            let ordinal = date_ordinal(&row.day).ok_or_else(|| {
                IngestError::Parse("ECB CSV contains invalid observation date".into())
            })?;
            if !seen_dates.insert(row.day.clone()) {
                return Err(IngestError::Parse(
                    "ECB CSV contains duplicate observation date".into(),
                ));
            }
            if ordinal < start_day || ordinal > end_day {
                continue;
            }
            if row.value.is_empty() || row.value == "." {
                missing.push(row.day);
                continue;
            }
            if !valid_decimal(&row.value) {
                return Err(IngestError::Parse(
                    "ECB CSV contains a non-numeric observation".into(),
                ));
            }
            out.push(EcbYieldObservation {
                source: "ECB",
                dataset: "YC",
                series_key: tenor.series_key(),
                tenor: tenor.label(),
                observation_date: row.day,
                value_percent_per_annum: row.value,
                obs_status: row.obs_status,
                obs_conf: row.obs_conf,
                frequency: "daily_businessweek",
                collection_indicator: "end_of_period",
                methodology: "Svensson_model_continuous_compounding",
                raw_response_sha256: raw_response_sha256.clone(),
                retrieved_at_utc: retrieved_at_utc.to_string(),
            });
        }
        out.sort_by(|a, b| a.observation_date.cmp(&b.observation_date));
        missing.sort();
        Ok((out, missing))
    }
}

pub(crate) fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

fn parse_csv(body: &[u8]) -> Result<Vec<RawCsvRow>, IngestError> {
    let text = std::str::from_utf8(body)
        .map_err(|_| IngestError::Parse("ECB response is not UTF-8 CSV".into()))?;
    // Live ECB SDMX CSV returns HTTP 200 with a zero-byte body when a valid
    // window contains no observations (e.g. weekends/holidays).
    if text.trim().is_empty() {
        return Ok(Vec::new());
    }
    let mut lines = text.lines();
    let first_line = match lines.next() {
        Some(line) => line,
        None => return Ok(Vec::new()),
    };
    let header = csv_line(first_line)?;
    let date_idx = header
        .iter()
        .position(|x| x == "TIME_PERIOD")
        .ok_or_else(|| IngestError::Parse("ECB CSV missing TIME_PERIOD".into()))?;
    let value_idx = header
        .iter()
        .position(|x| x == "OBS_VALUE")
        .ok_or_else(|| IngestError::Parse("ECB CSV missing OBS_VALUE".into()))?;
    let status_idx = header.iter().position(|x| x == "OBS_STATUS");
    let conf_idx = header.iter().position(|x| x == "OBS_CONF");
    let mut rows = Vec::new();
    for line in lines.filter(|x| !x.trim().is_empty()) {
        let row = csv_line(line)?;
        if row.len() != header.len() {
            return Err(IngestError::Parse("ECB CSV row width mismatch".into()));
        }
        let obs_status =
            status_idx.and_then(|idx| (!row[idx].is_empty()).then(|| row[idx].clone()));
        let obs_conf = conf_idx.and_then(|idx| (!row[idx].is_empty()).then(|| row[idx].clone()));
        rows.push(RawCsvRow {
            day: row[date_idx].clone(),
            value: row[value_idx].clone(),
            obs_status,
            obs_conf,
        });
    }
    Ok(rows)
}

fn csv_line(line: &str) -> Result<Vec<String>, IngestError> {
    let mut fields = Vec::new();
    let mut field = String::new();
    let mut chars = line.chars().peekable();
    let mut quoted = false;
    while let Some(c) = chars.next() {
        match c {
            '"' if quoted && chars.peek() == Some(&'"') => {
                field.push('"');
                chars.next();
            }
            '"' => quoted = !quoted,
            ',' if !quoted => fields.push(std::mem::take(&mut field)),
            _ => field.push(c),
        }
    }
    if quoted {
        return Err(IngestError::Parse("ECB CSV unterminated quote".into()));
    }
    fields.push(field);
    Ok(fields.into_iter().map(|x| x.trim().to_string()).collect())
}

pub(crate) fn valid_decimal(s: &str) -> bool {
    if s.is_empty() || s.trim() != s {
        return false;
    }
    let s = s.strip_prefix('-').unwrap_or(s);
    let mut p = s.split('.');
    let whole = p.next().unwrap_or("");
    let frac = p.next();
    !whole.is_empty()
        && whole.bytes().all(|b| b.is_ascii_digit())
        && frac.is_none_or(|x| !x.is_empty() && x.bytes().all(|b| b.is_ascii_digit()))
        && p.next().is_none()
}

pub(crate) fn date_ordinal(s: &str) -> Option<i64> {
    let b = s.as_bytes();
    if b.len() != 10
        || b[4] != b'-'
        || b[7] != b'-'
        || !b
            .iter()
            .enumerate()
            .all(|(i, c)| i == 4 || i == 7 || c.is_ascii_digit())
    {
        return None;
    }
    let y = s[0..4].parse::<i64>().ok()?;
    let m = s[5..7].parse::<i64>().ok()?;
    let d = s[8..10].parse::<i64>().ok()?;
    if y == 0 || !(1..=12).contains(&m) {
        return None;
    }
    let leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
    let max = match m {
        2 if leap => 29,
        2 => 28,
        4 | 6 | 9 | 11 => 30,
        _ => 31,
    };
    if !(1..=max).contains(&d) {
        return None;
    }
    let y = y - i64::from(m <= 2);
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let mp = m + if m > 2 { -3 } else { 9 };
    let doy = (153 * mp + 2) / 5 + d - 1;
    Some(era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy)
}

pub(crate) fn valid_utc_timestamp(s: &str) -> bool {
    if !s.is_ascii() || !s.ends_with('Z') {
        return false;
    }
    let b = s.as_bytes();
    if b.len() < 20
        || b[10] != b'T'
        || b[13] != b':'
        || b[16] != b':'
        || !b[11..13].iter().all(u8::is_ascii_digit)
        || !b[14..16].iter().all(u8::is_ascii_digit)
        || !b[17..19].iter().all(u8::is_ascii_digit)
        || date_ordinal(&s[..10]).is_none()
    {
        return false;
    }

    let hour = s[11..13].parse::<u8>().unwrap_or(u8::MAX);
    let minute = s[14..16].parse::<u8>().unwrap_or(u8::MAX);
    let second = s[17..19].parse::<u8>().unwrap_or(u8::MAX);
    if hour > 23 || minute > 59 || second > 59 {
        return false;
    }

    // RFC3339 permits an optional fractional second: "." followed by one or more digits.
    let fraction = &s[19..s.len() - 1];
    fraction.is_empty()
        || (fraction.starts_with('.')
            && fraction.len() > 1
            && fraction[1..].bytes().all(|b| b.is_ascii_digit()))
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
            assert_eq!(headers, &[("Accept", "text/csv")]);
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

    #[test]
    fn parses_2y_spot_yield_and_skips_missing_marker() {
        let t = fake(
            "KEY,TIME_PERIOD,OBS_VALUE\nB.U2.EUR,2026-12-18,2.345678\nB.U2.EUR,2026-12-19,.\n",
        );
        let rows = EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-18",
                "2026-12-19",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].value_percent_per_annum, "2.345678");
        assert_eq!(rows[0].methodology, "Svensson_model_continuous_compounding");
        assert!(t.requests.borrow()[0].contains(EcbTenor::TwoYear.series_key()));
    }

    #[test]
    fn supports_10y_series() {
        let t = fake("TIME_PERIOD,OBS_VALUE\n2026-12-18,4.125\n");
        let rows = EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TenYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z",
            )
            .unwrap();
        assert_eq!(rows[0].series_key, "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y");
    }

    #[test]
    fn validates_strict_utc_timestamp_grammar_and_ranges() {
        assert!(valid_utc_timestamp("2026-12-20T08:00:00Z"));
        assert!(valid_utc_timestamp("2026-12-20T08:00:00.123456Z"));
        assert!(!valid_utc_timestamp("2026-12-20T24:00:00Z"));
        assert!(!valid_utc_timestamp("2026-12-20T08:60:00Z"));
        assert!(!valid_utc_timestamp("2026-12-20T08:00:60Z"));
        assert!(!valid_utc_timestamp("2026-12-20T99:99:99junkZ"));
        assert!(!valid_utc_timestamp("2026-12-20T08:00:00.junkZ"));
        assert!(!valid_utc_timestamp("2026-12-20T08:00:00.123junkZ"));
        assert!(!valid_utc_timestamp("2026-12-20T08:00:00éZ"));
        assert!(!valid_utc_timestamp("2026-02-31T08:00:00Z"));
    }

    #[test]
    fn rejects_invalid_dates_ranges_and_timestamps_without_network() {
        let t = fake("TIME_PERIOD,OBS_VALUE\n");
        let c = EcbYieldClient::new(&t);
        assert!(c
            .observations(
                EcbTenor::TwoYear,
                "2026-02-31",
                "2026-03-01",
                "2026-12-20T08:00:00Z"
            )
            .is_err());
        assert!(c
            .observations(
                EcbTenor::TwoYear,
                "2026-12-20",
                "2026-12-19",
                "2026-12-20T08:00:00Z"
            )
            .is_err());
        assert!(c
            .observations(EcbTenor::TwoYear, "2026-12-18", "2026-12-19", "bad")
            .is_err());
        assert!(t.requests.borrow().is_empty());
    }

    #[test]
    fn rejects_bad_csv_values() {
        let t = fake("TIME_PERIOD\n2026-12-18\n");
        assert!(EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z"
            )
            .is_err());
        let t = fake("TIME_PERIOD,OBS_VALUE\n2026-12-18,NaN\n");
        assert!(EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T08:00:00Z"
            )
            .is_err());
    }

    #[test]
    fn allows_empty_whitespace_and_header_only_200_responses() {
        for body in ["", "   \n\t\r\n", "TIME_PERIOD,OBS_VALUE\n"] {
            let t = fake(body);
            let rows = EcbYieldClient::new(&t)
                .observations(
                    EcbTenor::TwoYear,
                    "2026-12-19",
                    "2026-12-20",
                    "2026-12-20T13:14:31Z",
                )
                .unwrap();
            assert!(rows.is_empty());
        }
    }

    #[test]
    fn rejects_malformed_non_empty_csv() {
        let t = fake("NOT_SDMX_CSV\nfoo\n");
        assert!(EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-18",
                "2026-12-18",
                "2026-12-20T13:14:31Z",
            )
            .is_err());
    }

    #[test]
    fn rejects_duplicate_dates_and_sorts_out_of_order_rows() {
        let dup = fake("TIME_PERIOD,OBS_VALUE\n2026-12-17,2.96\n2026-12-17,2.97\n");
        assert!(EcbYieldClient::new(&dup)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-16",
                "2026-12-18",
                "2026-12-20T13:14:31Z",
            )
            .is_err());

        let unordered = fake("TIME_PERIOD,OBS_VALUE\n2026-12-17,2.96\n2026-12-16,2.86\n");
        let rows = EcbYieldClient::new(&unordered)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-16",
                "2026-12-18",
                "2026-12-20T13:14:31Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].observation_date, "2026-12-16");
        assert_eq!(rows[1].observation_date, "2026-12-17");
    }

    #[test]
    fn reports_dates_listed_without_a_value() {
        let body = "KEY,TIME_PERIOD,OBS_VALUE,OBS_STATUS\n\
                    K,2026-12-16,2.10,A\n\
                    K,2026-12-18,,M\n\
                    K,2026-12-17,.,M\n";
        let t = fake(body);
        let (rows, missing) = EcbYieldClient::new(&t)
            .observations_with_missing(
                EcbTenor::TwoYear,
                "2026-12-16",
                "2026-12-18",
                "2026-12-20T13:14:12Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(missing, ["2026-12-17", "2026-12-18"]);
    }

    #[test]
    fn preserves_obs_status_obs_conf_and_raw_sha256() {
        let body = "KEY,TIME_PERIOD,OBS_VALUE,OBS_STATUS,OBS_CONF\n\
                    YC.B.U2.EUR.4F.G_N_A.SV_C_YM.SR_2Y,2026-12-17,2.9694385018,A,F\n";
        let t = fake(body);
        let rows = EcbYieldClient::new(&t)
            .observations(
                EcbTenor::TwoYear,
                "2026-12-17",
                "2026-12-17",
                "2026-12-20T13:14:12Z",
            )
            .unwrap();
        assert_eq!(rows.len(), 1);
        assert_eq!(rows[0].obs_status.as_deref(), Some("A"));
        assert_eq!(rows[0].obs_conf.as_deref(), Some("F"));
        assert_eq!(rows[0].raw_response_sha256.len(), 64);
        assert_eq!(rows[0].raw_response_sha256, sha256_hex(body.as_bytes()));
    }
}
