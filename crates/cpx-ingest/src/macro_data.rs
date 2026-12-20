//! Read-only ECB macro adapter. ECB AAA spot yields are Svensson-modelled zero-coupon rates,
//! not US Treasury par yields and not FRED DGS2/DGS10 equivalents.
use crate::{error::IngestError, transport::Transport};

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
    pub frequency: &'static str,
    pub collection_indicator: &'static str,
    pub methodology: &'static str,
    pub retrieved_at_utc: String,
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
        let rows = parse_csv(&body)?;
        let mut out = Vec::new();
        for (day, value) in rows {
            let ordinal = date_ordinal(&day).ok_or_else(|| {
                IngestError::Parse("ECB CSV contains invalid observation date".into())
            })?;
            if ordinal < start_day || ordinal > end_day || value.is_empty() || value == "." {
                continue;
            }
            if !valid_decimal(&value) {
                return Err(IngestError::Parse(
                    "ECB CSV contains a non-numeric observation".into(),
                ));
            }
            out.push(EcbYieldObservation {
                source: "ECB",
                dataset: "YC",
                series_key: tenor.series_key(),
                tenor: tenor.label(),
                observation_date: day,
                value_percent_per_annum: value,
                frequency: "daily_businessweek",
                collection_indicator: "end_of_period",
                methodology: "Svensson_model_continuous_compounding",
                retrieved_at_utc: retrieved_at_utc.to_string(),
            });
        }
        Ok(out)
    }
}

fn parse_csv(body: &[u8]) -> Result<Vec<(String, String)>, IngestError> {
    let text = std::str::from_utf8(body)
        .map_err(|_| IngestError::Parse("ECB response is not UTF-8 CSV".into()))?;
    let mut lines = text.lines();
    let header = csv_line(
        lines
            .next()
            .ok_or_else(|| IngestError::Parse("ECB CSV is empty".into()))?,
    )?;
    let date_idx = header
        .iter()
        .position(|x| x == "TIME_PERIOD")
        .ok_or_else(|| IngestError::Parse("ECB CSV missing TIME_PERIOD".into()))?;
    let value_idx = header
        .iter()
        .position(|x| x == "OBS_VALUE")
        .ok_or_else(|| IngestError::Parse("ECB CSV missing OBS_VALUE".into()))?;
    let mut rows = Vec::new();
    for line in lines.filter(|x| !x.trim().is_empty()) {
        let row = csv_line(line)?;
        if row.len() != header.len() {
            return Err(IngestError::Parse("ECB CSV row width mismatch".into()));
        }
        rows.push((row[date_idx].clone(), row[value_idx].clone()));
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
}
