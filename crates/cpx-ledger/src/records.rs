//! Versioned, immutable record contracts for the append-only Git ledger.
//!
//! Record IDs are deterministic identities. Record hashes are SHA-256 checks
//! over canonical JSON with the `record_hash` field omitted. A repeated ID
//! with the same hash is an idempotent retry; the same ID with a different
//! hash is a conflict and must never overwrite the first record.

use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

use crate::EpochMs;

pub const RECORD_SCHEMA_VERSION: u16 = 1;
pub const CLASSES: [&str; 3] = ["UP", "DOWN", "NEUTRAL"];

fn hex(bytes: &[u8]) -> String {
    let mut out = String::with_capacity(bytes.len() * 2);
    for b in bytes {
        use std::fmt::Write as _;
        let _ = write!(&mut out, "{b:02x}");
    }
    out
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    hex(&Sha256::digest(bytes))
}

/// Hash a stable ordered snapshot. Each row is separated by one LF byte.
pub fn snapshot_hash<'a>(rows: impl IntoIterator<Item = &'a str>) -> String {
    let mut h = Sha256::new();
    for row in rows {
        h.update(row.as_bytes());
        h.update(b"\n");
    }
    hex(&h.finalize())
}

fn hash_record<T: Serialize>(record: &T) -> Result<String, String> {
    let mut value = serde_json::to_value(record).map_err(|e| e.to_string())?;
    let object = value
        .as_object_mut()
        .ok_or("record must serialize to a JSON object")?;
    object.remove("record_hash");
    let bytes = serde_json::to_vec(&value).map_err(|e| e.to_string())?;
    Ok(sha256_hex(&bytes))
}

fn is_sha256(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}

fn is_zero_epoch(value: &EpochMs) -> bool {
    *value == 0
}

fn is_git_sha(value: &str) -> bool {
    (value.len() == 40 || value.len() == 64) && value.bytes().all(|b| b.is_ascii_hexdigit())
}

fn expected_horizon_bars(horizon: &str) -> Option<i64> {
    match horizon {
        "1h" => Some(4),
        "4h" => Some(16),
        "24h" => Some(96),
        _ => None,
    }
}

/// One accepted market-candle observation. The raw decimal strings are kept
/// unchanged; the reference points to the immutable candle-ledger row.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CandlePayloadV1 {
    pub open: String,
    pub high: String,
    pub low: String,
    pub close: String,
    pub volume: String,
    pub trades: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ObservationRecordV1 {
    pub schema_version: u16,
    pub record_type: String,
    pub record_id: String,
    pub record_hash: String,
    pub source_id: String,
    pub venue: String,
    pub instrument_id: String,
    pub asset: String,
    pub interval_ms: EpochMs,
    /// Provider candle open/event time.
    pub event_time_ms: EpochMs,
    /// Provider-supplied timestamp, when available.
    pub source_timestamp_ms: Option<EpochMs>,
    /// Candle close/observation time.
    pub observation_time_ms: EpochMs,
    /// First ingestion time, distinct from provider event time.
    pub fetched_at_utc: String,
    pub fetched_at_ms: EpochMs,
    /// Latest information time permitted for consumers of this observation.
    pub information_cutoff_ms: EpochMs,
    pub raw_payload_ref: String,
    pub raw_payload_sha256: String,
    pub validation_status: String,
    pub revision_of: Option<String>,
    pub payload: CandlePayloadV1,
}

impl ObservationRecordV1 {
    fn expected_record_id(&self) -> Result<String, String> {
        let identity = serde_json::to_vec(&(
            "observation",
            self.schema_version,
            &self.source_id,
            &self.asset,
            &self.instrument_id,
            self.interval_ms,
            self.event_time_ms,
            &self.raw_payload_sha256,
            &self.revision_of,
        ))
        .map_err(|e| e.to_string())?;
        Ok(sha256_hex(&identity))
    }

    pub fn seal(&mut self) -> Result<(), String> {
        self.schema_version = RECORD_SCHEMA_VERSION;
        self.record_type = "observation".into();
        self.record_id = self.expected_record_id()?;
        self.record_hash = hash_record(self)?;
        self.validate()
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.schema_version != RECORD_SCHEMA_VERSION || self.record_type != "observation" {
            return Err("unsupported observation record type or schema_version".into());
        }
        for (name, value) in [
            ("source_id", self.source_id.as_str()),
            ("venue", self.venue.as_str()),
            ("instrument_id", self.instrument_id.as_str()),
            ("asset", self.asset.as_str()),
            ("fetched_at_utc", self.fetched_at_utc.as_str()),
            ("raw_payload_ref", self.raw_payload_ref.as_str()),
        ] {
            if value.trim().is_empty() {
                return Err(format!("observation {name} is required"));
            }
        }
        if self.interval_ms <= 0 || self.event_time_ms.rem_euclid(self.interval_ms) != 0 {
            return Err("observation event_time_ms is not aligned to interval_ms".into());
        }
        let close = self.event_time_ms.saturating_add(self.interval_ms);
        if self.observation_time_ms != close || self.information_cutoff_ms != close {
            return Err("observation close time and information cutoff must match".into());
        }
        if self.fetched_at_ms < close || self.fetched_at_utc != crate::iso_utc(self.fetched_at_ms) {
            return Err(
                "observation ingestion time must be valid and no earlier than candle close".into(),
            );
        }
        if !is_sha256(&self.raw_payload_sha256) {
            return Err("raw_payload_sha256 must be 64 hexadecimal characters".into());
        }
        if self.validation_status != "accepted" && self.validation_status != "revision" {
            return Err("validation_status must be accepted or revision".into());
        }
        if self.validation_status == "revision"
            && self.revision_of.as_deref().unwrap_or("").is_empty()
        {
            return Err("revision record must reference revision_of".into());
        }
        if self.record_id != self.expected_record_id()? {
            return Err("observation record_id does not match its identity fields".into());
        }
        if self.record_hash != hash_record(self)? {
            return Err("observation record_hash mismatch".into());
        }
        Ok(())
    }
}

/// Forecast record. Probabilities use the canonical UP, DOWN, NEUTRAL order.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FeatureRecordV1 {
    pub schema_version: u16,
    pub record_type: String,
    pub record_id: String,
    pub record_hash: String,
    pub asset: String,
    pub source_id: String,
    pub instrument_id: String,
    pub interval_ms: EpochMs,
    pub origin_ms: EpochMs,
    pub information_cutoff_ms: EpochMs,
    pub created_at: String,
    pub created_at_ms: EpochMs,
    pub run_id: Option<String>,
    pub workflow_commit_sha: Option<String>,
    pub feature_set_version: String,
    pub input_snapshot_ref: String,
    pub input_snapshot_sha256: String,
    pub input_bar_count: usize,
    pub excluded_unfinished_bars: usize,
    pub excluded_late_bars: usize,
    pub input_first_open_time_ms: Option<EpochMs>,
    pub last_bar_open_time_ms: Option<EpochMs>,
    pub last_bar_close_time_ms: Option<EpochMs>,
    pub max_first_seen_ms: Option<EpochMs>,
    pub features: BTreeMap<String, Option<f64>>,
    pub quality_status: String,
    pub quality_reason: Option<String>,
    pub missing_features: Vec<String>,
    pub regime_version: String,
    pub regime_calibration_status: String,
    pub trend_probabilities: Option<[f64; 3]>,
    pub volatility_probabilities: Option<[f64; 2]>,
    pub transition_score: Option<f64>,
    pub supersedes_record_id: Option<String>,
}

impl FeatureRecordV1 {
    pub fn expected_record_id(&self) -> Result<String, String> {
        let identity = serde_json::to_vec(&(
            "feature",
            self.schema_version,
            (
                &self.asset,
                &self.source_id,
                &self.instrument_id,
                self.interval_ms,
                self.origin_ms,
                self.information_cutoff_ms,
            ),
            (
                &self.feature_set_version,
                &self.regime_version,
                &self.regime_calibration_status,
                &self.workflow_commit_sha,
                &self.input_snapshot_sha256,
                &self.supersedes_record_id,
            ),
        ))
        .map_err(|e| e.to_string())?;
        Ok(sha256_hex(&identity))
    }

    pub fn seal(&mut self) -> Result<(), String> {
        self.schema_version = RECORD_SCHEMA_VERSION;
        self.record_type = "feature".into();
        self.record_id = self.expected_record_id()?;
        self.record_hash.clear();
        self.record_hash = hash_record(self)?;
        self.validate()
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.schema_version != RECORD_SCHEMA_VERSION || self.record_type != "feature" {
            return Err("unsupported feature record type or schema_version".into());
        }
        if self.asset.is_empty()
            || self.source_id.is_empty()
            || self.instrument_id.is_empty()
            || self.feature_set_version.is_empty()
            || self.input_snapshot_ref.is_empty()
            || self.regime_version.is_empty()
            || self.regime_calibration_status.is_empty()
            || self.run_id.as_deref() == Some("")
            || self
                .workflow_commit_sha
                .as_deref()
                .is_some_and(|sha| !is_git_sha(sha))
        {
            return Err("feature record required strings cannot be empty".into());
        }
        if self.interval_ms <= 0
            || self.information_cutoff_ms < self.origin_ms
            || self.created_at_ms < self.information_cutoff_ms
            || self.created_at != crate::iso_utc(self.created_at_ms)
        {
            return Err("feature record timing is invalid".into());
        }
        if !is_sha256(&self.input_snapshot_sha256) {
            return Err("feature input_snapshot_sha256 must be a SHA-256 value".into());
        }
        if self.supersedes_record_id.as_deref() == Some("") {
            return Err("feature supersedes_record_id cannot be empty".into());
        }
        let allowed: std::collections::HashSet<&str> =
            cpx_core::technical_features::TECHNICAL_FEATURE_NAMES
                .iter()
                .copied()
                .collect();
        if self.features.len() != allowed.len()
            || self
                .features
                .keys()
                .any(|name| !allowed.contains(name.as_str()))
            || self.features.values().flatten().any(|v| !v.is_finite())
        {
            return Err("feature values do not match the technical feature schema".into());
        }
        let expected_missing: Vec<String> = self
            .features
            .iter()
            .filter_map(|(name, value)| value.is_none().then_some(name.clone()))
            .collect();
        if expected_missing != self.missing_features {
            return Err("feature missing_features does not match null feature values".into());
        }
        if !matches!(self.quality_status.as_str(), "ACCEPTED" | "NO_PREDICTION") {
            return Err("unsupported feature quality_status".into());
        }
        if self.quality_status == "ACCEPTED" {
            if self.quality_reason.is_some()
                || self.last_bar_close_time_ms != Some(self.origin_ms)
                || self.last_bar_open_time_ms != self.origin_ms.checked_sub(self.interval_ms)
                || self
                    .max_first_seen_ms
                    .is_none_or(|t| t < self.origin_ms || t > self.information_cutoff_ms)
                || self.trend_probabilities.is_none()
                || cpx_core::technical_features::CORE_FEATURES
                    .iter()
                    .any(|name| self.features.get(*name).is_none_or(Option::is_none))
            {
                return Err(
                    "accepted feature record is missing critical point-in-time inputs".into(),
                );
            }
        } else if self.quality_reason.as_deref().unwrap_or("").is_empty() {
            return Err("NO_PREDICTION feature record requires a reason".into());
        }
        if let Some(probabilities) = self.trend_probabilities {
            if probabilities
                .iter()
                .any(|p| !p.is_finite() || !(0.0..=1.0).contains(p))
                || (probabilities.iter().sum::<f64>() - 1.0).abs() > 1e-9
            {
                return Err("invalid trend regime probabilities".into());
            }
        }
        if let Some(probabilities) = self.volatility_probabilities {
            if probabilities
                .iter()
                .any(|p| !p.is_finite() || !(0.0..=1.0).contains(p))
                || (probabilities.iter().sum::<f64>() - 1.0).abs() > 1e-9
            {
                return Err("invalid volatility regime probabilities".into());
            }
        }
        if self
            .transition_score
            .is_some_and(|p| !p.is_finite() || !(0.0..=1.0).contains(&p))
        {
            return Err("transition_score must be between zero and one".into());
        }
        if !is_sha256(&self.record_id) || !is_sha256(&self.record_hash) {
            return Err("feature record_id and record_hash must be SHA-256 values".into());
        }
        if self.record_id != self.expected_record_id()? {
            return Err("feature record_id mismatch".into());
        }
        if hash_record(self)? != self.record_hash {
            return Err("feature record_hash mismatch".into());
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ForecastRecordV1 {
    pub schema_version: u16,
    pub record_type: String,
    pub record_id: String,
    pub record_hash: String,
    pub asset: String,
    pub source: String,
    pub instrument_id: String,
    pub interval_ms: EpochMs,
    pub horizon: String,
    pub n_bars: i64,
    pub origin_ms: EpochMs,
    #[serde(default, skip_serializing_if = "is_zero_epoch")]
    pub information_cutoff_ms: EpochMs,
    pub target_utc: String,
    pub created_at: String,
    pub created_at_ms: EpochMs,
    pub model: String,
    pub model_version: String,
    pub model_revision: Option<String>,
    pub model_artifact_sha256: Option<String>,
    pub model_runtime_version: Option<String>,
    pub model_config_sha256: Option<String>,
    pub supersedes_record_id: Option<String>,
    pub feature_set_version: String,
    pub protocol: String,
    pub input_snapshot_ref: String,
    pub input_snapshot_sha256: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub feature_snapshot_ref: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub feature_snapshot_record_id: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub feature_snapshot_sha256: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub regime_version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub regime_calibration_status: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub feature_quality_status: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub feature_quality_reason: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub trend_regime_probabilities: Option<[f64; 3]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub volatility_regime_probabilities: Option<[f64; 2]>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub transition_score: Option<f64>,
    pub run_id: Option<String>,
    pub workflow_commit_sha: Option<String>,
    pub classes: Vec<String>,
    pub probs: [f64; 3],
    pub k: f64,
    pub sigma: f64,
    pub band: f64,
    pub n_train: usize,
}

impl ForecastRecordV1 {
    fn expected_record_id(&self) -> Result<String, String> {
        // Schema-v1 identity is immutable and must match the merged WP02 contract.
        // WP03 feature metadata is additive record content, not a new identity.
        let identity = serde_json::to_vec(&(
            "forecast",
            self.schema_version,
            (
                &self.asset,
                &self.source,
                &self.instrument_id,
                &self.horizon,
                self.origin_ms,
            ),
            (
                &self.model,
                &self.model_version,
                &self.model_revision,
                &self.model_artifact_sha256,
                &self.model_runtime_version,
                &self.model_config_sha256,
                &self.supersedes_record_id,
            ),
            (
                &self.feature_set_version,
                &self.protocol,
                &self.input_snapshot_sha256,
            ),
        ))
        .map_err(|e| e.to_string())?;
        Ok(sha256_hex(&identity))
    }

    pub fn seal(&mut self) -> Result<(), String> {
        self.schema_version = RECORD_SCHEMA_VERSION;
        self.record_type = "forecast".into();
        self.record_id = self.expected_record_id()?;
        self.record_hash = hash_record(self)?;
        self.validate()
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.schema_version != RECORD_SCHEMA_VERSION || self.record_type != "forecast" {
            return Err("unsupported forecast record type or schema_version".into());
        }
        for (name, value) in [
            ("asset", self.asset.as_str()),
            ("source", self.source.as_str()),
            ("instrument_id", self.instrument_id.as_str()),
            ("model", self.model.as_str()),
            ("model_version", self.model_version.as_str()),
            ("feature_set_version", self.feature_set_version.as_str()),
            ("protocol", self.protocol.as_str()),
            ("input_snapshot_ref", self.input_snapshot_ref.as_str()),
        ] {
            if value.trim().is_empty() {
                return Err(format!("forecast {name} is required"));
            }
        }
        if self.interval_ms <= 0 || self.n_bars <= 0 {
            return Err("forecast interval_ms and n_bars must be positive".into());
        }
        if expected_horizon_bars(&self.horizon) != Some(self.n_bars) {
            return Err("forecast horizon and n_bars do not match".into());
        }
        // Legacy WP02 schema-v1 rows omit information_cutoff_ms. Treat 0 as origin_ms.
        let effective_cutoff_ms = if self.information_cutoff_ms == 0 {
            self.origin_ms
        } else {
            self.information_cutoff_ms
        };
        if effective_cutoff_ms < self.origin_ms {
            return Err("forecast information cutoff cannot precede its origin".into());
        }
        if self.created_at_ms < effective_cutoff_ms {
            return Err("forecast cannot be created before its information cutoff".into());
        }
        let target = self
            .origin_ms
            .saturating_add(self.n_bars * self.interval_ms);
        if self.target_utc != crate::iso_utc(target)
            || self.created_at != crate::iso_utc(self.created_at_ms)
        {
            return Err("forecast UTC timestamps do not match their millisecond values".into());
        }
        if self.classes != CLASSES.map(str::to_string) {
            return Err("forecast classes must be UP, DOWN, NEUTRAL".into());
        }
        if self
            .probs
            .iter()
            .any(|p| !p.is_finite() || !(0.0..=1.0).contains(p))
            || (self.probs.iter().sum::<f64>() - 1.0).abs() > 1e-8
        {
            return Err("forecast probabilities must be finite, in [0,1], and sum to 1".into());
        }
        if !self.k.is_finite()
            || self.k <= 0.0
            || !self.sigma.is_finite()
            || self.sigma <= 0.0
            || !self.band.is_finite()
            || self.band <= 0.0
        {
            return Err("forecast uncertainty values must be finite and positive".into());
        }
        if self.supersedes_record_id.as_deref() == Some("")
            || self.model_revision.as_deref() == Some("")
            || self.model_runtime_version.as_deref() == Some("")
        {
            return Err("forecast provenance identifiers cannot be empty".into());
        }
        if self
            .model_artifact_sha256
            .as_deref()
            .is_some_and(|v| !is_sha256(v))
            || self
                .model_config_sha256
                .as_deref()
                .is_some_and(|v| !is_sha256(v))
        {
            return Err("model artifact/config hashes must be SHA-256 values".into());
        }
        if !is_sha256(&self.input_snapshot_sha256) {
            return Err("input_snapshot_sha256 must be 64 hexadecimal characters".into());
        }
        let feature_refs = [
            self.feature_snapshot_ref.is_some(),
            self.feature_snapshot_record_id.is_some(),
            self.feature_snapshot_sha256.is_some(),
        ];
        if feature_refs.iter().any(|present| *present)
            && !feature_refs.iter().all(|present| *present)
        {
            return Err(
                "feature snapshot reference, record ID and hash must be supplied together".into(),
            );
        }
        if feature_refs.iter().all(|present| *present)
            && (self.regime_version.is_none() || self.regime_calibration_status.is_none())
        {
            return Err(
                "feature-linked forecasts require regime version and calibration status".into(),
            );
        }
        if feature_refs.iter().all(|present| *present) {
            match self.feature_quality_status.as_deref() {
                Some("ACCEPTED") if self.feature_quality_reason.is_none() => {}
                Some("NO_PREDICTION")
                    if self
                        .feature_quality_reason
                        .as_deref()
                        .is_some_and(|reason| !reason.is_empty())
                        && self.trend_regime_probabilities.is_none()
                        && self.volatility_regime_probabilities.is_none()
                        && self.transition_score.is_none() => {}
                _ => {
                    return Err(
                        "feature-linked forecasts require a valid feature quality state".into(),
                    );
                }
            }
        } else if self.feature_quality_status.is_some() || self.feature_quality_reason.is_some() {
            return Err("feature quality state requires a feature snapshot reference".into());
        }
        if feature_refs.iter().all(|present| !*present)
            && (self.regime_version.is_some()
                || self.regime_calibration_status.is_some()
                || self.feature_quality_status.is_some()
                || self.feature_quality_reason.is_some()
                || self.trend_regime_probabilities.is_some()
                || self.volatility_regime_probabilities.is_some()
                || self.transition_score.is_some())
        {
            return Err("regime metadata requires a feature snapshot reference".into());
        }
        if self.feature_snapshot_ref.as_deref() == Some("")
            || self.regime_version.as_deref() == Some("")
            || self.regime_calibration_status.as_deref() == Some("")
        {
            return Err("forecast feature/regime provenance cannot be empty".into());
        }
        if self
            .feature_snapshot_record_id
            .as_deref()
            .is_some_and(|v| !is_sha256(v))
            || self
                .feature_snapshot_sha256
                .as_deref()
                .is_some_and(|v| !is_sha256(v))
        {
            return Err("feature snapshot record ID and hash must be SHA-256 values".into());
        }
        if let Some(probabilities) = self.trend_regime_probabilities {
            if probabilities
                .iter()
                .any(|p| !p.is_finite() || !(0.0..=1.0).contains(p))
                || (probabilities.iter().sum::<f64>() - 1.0).abs() > 1e-9
            {
                return Err("invalid forecast trend regime probabilities".into());
            }
        }
        if let Some(probabilities) = self.volatility_regime_probabilities {
            if probabilities
                .iter()
                .any(|p| !p.is_finite() || !(0.0..=1.0).contains(p))
                || (probabilities.iter().sum::<f64>() - 1.0).abs() > 1e-9
            {
                return Err("invalid forecast volatility regime probabilities".into());
            }
        }
        if self
            .transition_score
            .is_some_and(|p| !p.is_finite() || !(0.0..=1.0).contains(&p))
        {
            return Err("forecast transition_score must be between zero and one".into());
        }
        if self.record_id != self.expected_record_id()? {
            return Err("forecast record_id does not match its identity fields".into());
        }
        if self.record_hash != hash_record(self)? {
            return Err("forecast record_hash mismatch".into());
        }
        Ok(())
    }
}

/// Outcome is a separate immutable record linked to the exact forecast record.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct OutcomeRecordV1 {
    pub schema_version: u16,
    pub record_type: String,
    pub record_id: String,
    pub record_hash: String,
    pub forecast_record_id: String,
    pub supersedes_record_id: Option<String>,
    pub origin_ms: EpochMs,
    pub horizon: String,
    pub model: String,
    pub target_utc: String,
    /// Outcome event time (target close or unresolved deadline).
    pub resolved_at: String,
    pub resolved_at_ms: EpochMs,
    /// Actual time this immutable outcome record was created.
    pub created_at: String,
    pub created_at_ms: EpochMs,
    pub protocol: String,
    pub status: String,
    pub outcome_source_id: String,
    pub outcome_snapshot_ref: String,
    pub outcome_snapshot_sha256: String,
    pub log_return: Option<f64>,
    pub label: Option<String>,
    pub log_loss: Option<f64>,
    pub brier: Option<f64>,
    pub reason: Option<String>,
}

impl OutcomeRecordV1 {
    fn expected_record_id(&self) -> Result<String, String> {
        let identity = serde_json::to_vec(&(
            "outcome",
            self.schema_version,
            &self.forecast_record_id,
            &self.supersedes_record_id,
            &self.outcome_source_id,
            &self.outcome_snapshot_sha256,
            &self.status,
            &self.target_utc,
        ))
        .map_err(|e| e.to_string())?;
        Ok(sha256_hex(&identity))
    }

    pub fn seal(&mut self) -> Result<(), String> {
        self.schema_version = RECORD_SCHEMA_VERSION;
        self.record_type = "outcome".into();
        self.record_id = self.expected_record_id()?;
        self.record_hash = hash_record(self)?;
        self.validate()
    }

    pub fn validate(&self) -> Result<(), String> {
        if self.schema_version != RECORD_SCHEMA_VERSION || self.record_type != "outcome" {
            return Err("unsupported outcome record type or schema_version".into());
        }
        for (name, value) in [
            ("forecast_record_id", self.forecast_record_id.as_str()),
            ("horizon", self.horizon.as_str()),
            ("model", self.model.as_str()),
            ("protocol", self.protocol.as_str()),
            ("outcome_source_id", self.outcome_source_id.as_str()),
            ("outcome_snapshot_ref", self.outcome_snapshot_ref.as_str()),
        ] {
            if value.trim().is_empty() {
                return Err(format!("outcome {name} is required"));
            }
        }
        if self.supersedes_record_id.as_deref() == Some("") {
            return Err("supersedes_record_id cannot be empty".into());
        }
        let bars = expected_horizon_bars(&self.horizon).ok_or("unsupported outcome horizon")?;
        let target = self.origin_ms.saturating_add(bars * 15 * 60 * 1000);
        if self.target_utc != crate::iso_utc(target)
            || self.resolved_at != crate::iso_utc(self.resolved_at_ms)
            || self.created_at != crate::iso_utc(self.created_at_ms)
            || self.resolved_at_ms < target
            || self.created_at_ms < self.resolved_at_ms
        {
            return Err("outcome target/resolution timestamps are invalid".into());
        }
        if !is_sha256(&self.outcome_snapshot_sha256) {
            return Err("outcome_snapshot_sha256 must be 64 hexadecimal characters".into());
        }
        match self.status.as_str() {
            "RESOLVED" => {
                if self.log_return.is_none()
                    || self.label.is_none()
                    || self.log_loss.is_none()
                    || self.brier.is_none()
                {
                    return Err(
                        "resolved outcome requires return, label, log_loss and brier".into(),
                    );
                }
                if !matches!(self.label.as_deref(), Some("UP" | "DOWN" | "NEUTRAL"))
                    || self.log_return.is_some_and(|v| !v.is_finite())
                    || self.log_loss.is_some_and(|v| !v.is_finite() || v < 0.0)
                    || self.brier.is_some_and(|v| !v.is_finite() || v < 0.0)
                {
                    return Err("resolved outcome metrics or label are invalid".into());
                }
                if self.reason.is_some() {
                    return Err("resolved outcome must not have a reason".into());
                }
            }
            "UNRESOLVED" => {
                if self.reason.as_deref().unwrap_or("").is_empty() {
                    return Err("unresolved outcome requires a reason".into());
                }
                if self.log_return.is_some()
                    || self.label.is_some()
                    || self.log_loss.is_some()
                    || self.brier.is_some()
                {
                    return Err("unresolved outcome must not contain outcome metrics".into());
                }
            }
            _ => return Err("outcome status must be RESOLVED or UNRESOLVED".into()),
        }
        if self.record_id != self.expected_record_id()? {
            return Err("outcome record_id does not match its identity fields".into());
        }
        if self.record_hash != hash_record(self)? {
            return Err("outcome record_hash mismatch".into());
        }
        Ok(())
    }
}

/// Seal an event Value so it can be written through the idempotent ledger API.
pub fn seal_event_value(mut value: Value) -> Result<Value, String> {
    if !value.is_object() {
        return Err("event must be a JSON object".into());
    }
    if value.get("schema_version").is_none() {
        value["schema_version"] = Value::from(RECORD_SCHEMA_VERSION);
    }
    if value.get("record_type").is_none() {
        value["record_type"] = Value::String("event".into());
    }
    if value.get("record_id").is_none() {
        let mut identity = value.clone();
        let identity_object = identity
            .as_object_mut()
            .ok_or("event must be a JSON object")?;
        identity_object.remove("record_id");
        identity_object.remove("record_hash");
        let bytes = serde_json::to_vec(&identity).map_err(|e| e.to_string())?;
        value["record_id"] = Value::String(sha256_hex(&bytes));
    }
    if !value
        .as_object()
        .is_some_and(|o| o.contains_key("record_hash"))
    {
        let mut hashable = value.clone();
        hashable
            .as_object_mut()
            .ok_or("event must be a JSON object")?
            .remove("record_hash");
        let bytes = serde_json::to_vec(&hashable).map_err(|e| e.to_string())?;
        value["record_hash"] = Value::String(sha256_hex(&bytes));
    }
    validate_sealed_value(&value)?;
    Ok(value)
}

/// Validate the content hash on any sealed JSONL record. Legacy records without
/// either field remain readable; a partially sealed record is rejected.
pub fn validate_sealed_value(value: &Value) -> Result<Option<(String, String)>, String> {
    let object = value
        .as_object()
        .ok_or("ledger record must be a JSON object")?;
    let id = object.get("record_id");
    let hash = object.get("record_hash");
    match (id, hash) {
        (None, None) => Ok(None),
        (Some(Value::String(id)), Some(Value::String(hash))) => {
            if !is_sha256(id) || !is_sha256(hash) {
                return Err("record_id and record_hash must be 64-character SHA-256 values".into());
            }
            if object.get("schema_version").and_then(Value::as_u64)
                != Some(RECORD_SCHEMA_VERSION as u64)
            {
                return Err("sealed record has unsupported schema_version".into());
            }
            match object.get("record_type").and_then(Value::as_str) {
                Some("feature") => serde_json::from_value::<FeatureRecordV1>(value.clone())
                    .map_err(|e| e.to_string())?
                    .validate()?,
                Some("forecast") => serde_json::from_value::<ForecastRecordV1>(value.clone())
                    .map_err(|e| e.to_string())?
                    .validate()?,
                Some("outcome") => serde_json::from_value::<OutcomeRecordV1>(value.clone())
                    .map_err(|e| e.to_string())?
                    .validate()?,
                Some("observation") => serde_json::from_value::<ObservationRecordV1>(value.clone())
                    .map_err(|e| e.to_string())?
                    .validate()?,
                Some("event") => {}
                _ => return Err("sealed record has unknown or missing record_type".into()),
            }
            let mut hashable = value.clone();
            hashable
                .as_object_mut()
                .ok_or("ledger record must be an object")?
                .remove("record_hash");
            let bytes = serde_json::to_vec(&hashable).map_err(|e| e.to_string())?;
            if sha256_hex(&bytes) != *hash {
                return Err(format!("record_hash mismatch for record_id {id}"));
            }
            Ok(Some((id.clone(), hash.clone())))
        }
        _ => Err("record_id and record_hash must either both be present or both be absent".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn forecast() -> ForecastRecordV1 {
        let origin_ms: EpochMs = 1_800_003_600_000;
        let created_at_ms = origin_ms + 60_000;
        let mut r = ForecastRecordV1 {
            schema_version: 0,
            record_type: String::new(),
            record_id: String::new(),
            record_hash: String::new(),
            asset: "BTC".into(),
            source: "hyperliquid-perp".into(),
            instrument_id: "BTC".into(),
            interval_ms: 900_000,
            horizon: "1h".into(),
            n_bars: 4,
            origin_ms,
            information_cutoff_ms: origin_ms + 60_000,
            target_utc: crate::iso_utc(origin_ms + 4 * 900_000),
            created_at: crate::iso_utc(created_at_ms),
            created_at_ms,
            model: "B0-always-neutral".into(),
            model_version: "baseline-v1".into(),
            model_revision: None,
            model_artifact_sha256: None,
            model_runtime_version: None,
            model_config_sha256: None,
            supersedes_record_id: None,
            feature_set_version: "none".into(),
            protocol: "c4-slice-a-1".into(),
            input_snapshot_ref: "candles/hyperliquid-perp/BTC/15m#close<=origin".into(),
            input_snapshot_sha256: sha256_hex(b"snapshot"),
            feature_snapshot_ref: None,
            feature_snapshot_record_id: None,
            feature_snapshot_sha256: None,
            regime_version: None,
            regime_calibration_status: None,
            feature_quality_status: None,
            feature_quality_reason: None,
            trend_regime_probabilities: None,
            volatility_regime_probabilities: None,
            transition_score: None,
            run_id: Some("12345".into()),
            workflow_commit_sha: Some("a".repeat(40)),
            classes: CLASSES.map(str::to_string).to_vec(),
            probs: [0.01, 0.01, 0.98],
            k: 0.3,
            sigma: 0.01,
            band: 0.006,
            n_train: 600,
        };
        r.seal().unwrap();
        r
    }

    #[test]
    fn sealed_hash_survives_exact_f64_json_round_trip() {
        #[derive(Serialize, Deserialize)]
        struct FloatProbe {
            brier: f64,
        }

        let original = FloatProbe {
            brier: 0.0006000000000000007,
        };
        let bytes = serde_json::to_vec(&original).unwrap();
        let parsed: FloatProbe = serde_json::from_slice(&bytes).unwrap();
        assert_eq!(
            original.brier.to_bits(),
            parsed.brier.to_bits(),
            "JSON parsing must preserve the exact f64 value used by the sealed hash"
        );
        assert_eq!(
            hash_record(&original).unwrap(),
            hash_record(&parsed).unwrap()
        );
    }

    #[test]
    fn legacy_wp02_schema_v1_forecast_shape_remains_hash_compatible() {
        let mut legacy = forecast();
        legacy.information_cutoff_ms = 0;
        legacy.record_id = legacy.expected_record_id().unwrap();
        legacy.record_hash = hash_record(&legacy).unwrap();
        let mut legacy_json = serde_json::to_value(&legacy).unwrap();
        let object = legacy_json.as_object_mut().unwrap();
        for field in [
            "information_cutoff_ms",
            "feature_snapshot_ref",
            "feature_snapshot_record_id",
            "feature_snapshot_sha256",
            "regime_version",
            "regime_calibration_status",
            "feature_quality_status",
            "feature_quality_reason",
            "trend_regime_probabilities",
            "volatility_regime_probabilities",
            "transition_score",
        ] {
            object.remove(field);
        }
        let decoded: ForecastRecordV1 = serde_json::from_value(legacy_json).unwrap();
        decoded.validate().unwrap();
        assert_eq!(decoded.record_id, legacy.record_id);
        assert_eq!(decoded.record_hash, legacy.record_hash);
        assert_eq!(decoded.information_cutoff_ms, 0);
    }

    #[test]
    fn forecast_record_is_stable_and_sealed() {
        let r = forecast();
        r.validate().unwrap();
        let j = serde_json::to_value(&r).unwrap();
        assert_eq!(validate_sealed_value(&j).unwrap().unwrap().0, r.record_id);
        let mut changed = r.clone();
        changed.probs = [0.98, 0.01, 0.01];
        assert!(changed.validate().is_err());
    }

    #[test]
    fn forecast_record_links_feature_snapshot_and_regime_probabilities() {
        let mut record = forecast();
        record.feature_snapshot_ref = Some("features/BTC/2026-12.jsonl#record_id=feature".into());
        record.feature_snapshot_record_id = Some("b".repeat(64));
        record.feature_snapshot_sha256 = Some("c".repeat(64));
        record.regime_version = Some("technical-regime-v1".into());
        record.regime_calibration_status = Some("RULE_BASED_UNCALIBRATED".into());
        record.feature_quality_status = Some("ACCEPTED".into());
        record.feature_quality_reason = None;
        record.trend_regime_probabilities = Some([0.2, 0.3, 0.5]);
        record.volatility_regime_probabilities = Some([0.4, 0.6]);
        record.transition_score = Some(0.7);
        record.seal().unwrap();
        record.validate().unwrap();
        let mut invalid = record.clone();
        invalid.trend_regime_probabilities = Some([0.2, 0.3, 0.6]);
        assert!(invalid.validate().is_err());

        let mut unaccepted = record.clone();
        unaccepted.feature_quality_status = Some("NO_PREDICTION".into());
        unaccepted.feature_quality_reason = Some("missing critical feature".into());
        assert!(unaccepted.seal().is_err());
    }

    #[test]
    fn forecast_identity_changes_with_model_version_and_snapshot() {
        let a = forecast();
        let mut b = a.clone();
        b.model_version = "baseline-v2".into();
        b.seal().unwrap();
        assert_ne!(a.record_id, b.record_id);
        let mut c = a.clone();
        c.input_snapshot_sha256 = sha256_hex(b"changed snapshot");
        c.seal().unwrap();
        assert_ne!(a.record_id, c.record_id);
    }

    #[test]
    fn forecast_rejects_bad_probability_or_cutoff() {
        let mut a = forecast();
        a.probs = [0.2, 0.2, 0.2];
        assert!(a.seal().is_err());
        let mut b = forecast();
        b.information_cutoff_ms = b.origin_ms - 1;
        assert!(b.seal().is_err());

        let mut c = forecast();
        c.created_at_ms = c.information_cutoff_ms - 1;
        c.created_at = crate::iso_utc(c.created_at_ms);
        assert!(c.seal().is_err());
    }

    fn feature_record() -> FeatureRecordV1 {
        let origin_ms = 1_800_000_000_000;
        let created_at_ms = origin_ms + 900_000;
        let features = cpx_core::technical_features::TECHNICAL_FEATURE_NAMES
            .iter()
            .map(|name| ((*name).to_string(), Some(0.01)))
            .collect();
        let mut record = FeatureRecordV1 {
            schema_version: 0,
            record_type: String::new(),
            record_id: String::new(),
            record_hash: String::new(),
            asset: "BTC".into(),
            source_id: "hyperliquid-perp".into(),
            instrument_id: "BTC".into(),
            interval_ms: 900_000,
            origin_ms,
            information_cutoff_ms: origin_ms + 60_000,
            created_at: crate::iso_utc(created_at_ms),
            created_at_ms,
            run_id: Some("12345".into()),
            workflow_commit_sha: Some("a".repeat(40)),
            feature_set_version: cpx_core::technical_features::TECHNICAL_FEATURE_SET_VERSION.into(),
            input_snapshot_ref: "candles/hyperliquid-perp/BTC/15m#cutoff".into(),
            input_snapshot_sha256: sha256_hex(b"feature input"),
            input_bar_count: 300,
            excluded_unfinished_bars: 1,
            excluded_late_bars: 0,
            input_first_open_time_ms: Some(origin_ms - 300 * 900_000),
            last_bar_open_time_ms: Some(origin_ms - 900_000),
            last_bar_close_time_ms: Some(origin_ms),
            max_first_seen_ms: Some(origin_ms),
            features,
            quality_status: "ACCEPTED".into(),
            quality_reason: None,
            missing_features: Vec::new(),
            regime_version: cpx_core::technical_features::TECHNICAL_REGIME_VERSION.into(),
            regime_calibration_status: cpx_core::technical_features::REGIME_CALIBRATION_STATUS
                .into(),
            trend_probabilities: Some([0.3, 0.3, 0.4]),
            volatility_probabilities: Some([0.4, 0.6]),
            transition_score: Some(0.7),
            supersedes_record_id: None,
        };
        record.seal().unwrap();
        record
    }

    #[test]
    fn feature_record_is_versioned_and_sealed() {
        let record = feature_record();
        record.validate().unwrap();
        let value = serde_json::to_value(&record).unwrap();
        assert_eq!(
            validate_sealed_value(&value).unwrap().unwrap().0,
            record.record_id
        );
        let mut bad = record.clone();
        bad.features.insert("ret_1h".into(), Some(f64::NAN));
        assert!(bad.validate().is_err());

        let mut first_seen_before_close = record.clone();
        first_seen_before_close.max_first_seen_ms = Some(record.origin_ms - 1);
        assert!(first_seen_before_close.seal().is_err());

        let mut misaligned_last_bar = record.clone();
        misaligned_last_bar.last_bar_open_time_ms = Some(record.origin_ms - record.interval_ms - 1);
        assert!(misaligned_last_bar.seal().is_err());
    }

    #[test]
    fn feature_record_identity_changes_with_input_snapshot_and_revision() {
        let a = feature_record();
        let mut b = a.clone();
        b.input_snapshot_sha256 = sha256_hex(b"new feature input");
        b.seal().unwrap();
        assert_ne!(a.record_id, b.record_id);
        let mut c = a.clone();
        c.supersedes_record_id = Some(a.record_id.clone());
        c.seal().unwrap();
        assert_ne!(a.record_id, c.record_id);
    }

    #[test]
    fn snapshot_hash_is_ordered_and_content_sensitive() {
        assert_eq!(snapshot_hash(["a", "b"]), snapshot_hash(["a", "b"]));
        assert_ne!(snapshot_hash(["a", "b"]), snapshot_hash(["b", "a"]));
        assert_ne!(snapshot_hash(["a"]), snapshot_hash(["a", "b"]));
    }

    #[test]
    fn observation_requires_distinct_event_and_ingestion_times() {
        let mut r = ObservationRecordV1 {
            schema_version: 0,
            record_type: String::new(),
            record_id: String::new(),
            record_hash: String::new(),
            source_id: "hyperliquid-perp".into(),
            venue: "Hyperliquid".into(),
            instrument_id: "BTC".into(),
            asset: "BTC".into(),
            interval_ms: 900_000,
            event_time_ms: 1_800_000_000_000,
            source_timestamp_ms: None,
            observation_time_ms: 1_800_000_900_000,
            fetched_at_utc: crate::iso_utc(1_800_000_901_000),
            fetched_at_ms: 1_800_000_901_000,
            information_cutoff_ms: 1_800_000_900_000,
            raw_payload_ref:
                "candles/hyperliquid-perp/BTC/15m/2026-12.csv#open_time_ms=1800000000000".into(),
            raw_payload_sha256: sha256_hex(b"raw candle"),
            validation_status: "accepted".into(),
            revision_of: None,
            payload: CandlePayloadV1 {
                open: "100".into(),
                high: "101".into(),
                low: "99".into(),
                close: "100.5".into(),
                volume: "10".into(),
                trades: Some(5),
            },
        };
        r.seal().unwrap();
        let mut bad = r.clone();
        bad.fetched_at_utc.clear();
        assert!(bad.validate().is_err());
    }

    #[test]
    fn outcome_requires_exact_target_and_forecast_reference() {
        let f = forecast();
        let target = f.origin_ms + f.n_bars * f.interval_ms;
        let resolved_at_ms = target + 1000;
        let mut o = OutcomeRecordV1 {
            schema_version: 0,
            record_type: String::new(),
            record_id: String::new(),
            record_hash: String::new(),
            forecast_record_id: f.record_id,
            supersedes_record_id: None,
            origin_ms: f.origin_ms,
            horizon: f.horizon,
            model: f.model,
            target_utc: crate::iso_utc(target),
            resolved_at: crate::iso_utc(resolved_at_ms),
            resolved_at_ms,
            created_at: crate::iso_utc(resolved_at_ms),
            created_at_ms: resolved_at_ms,
            protocol: f.protocol,
            status: "RESOLVED".into(),
            outcome_source_id: "hyperliquid-perp".into(),
            outcome_snapshot_ref: "candles/hyperliquid-perp/BTC/15m#target".into(),
            outcome_snapshot_sha256: sha256_hex(b"outcome"),
            log_return: Some(0.01),
            label: Some("UP".into()),
            log_loss: Some(0.2),
            brier: Some(0.1),
            reason: None,
        };
        o.seal().unwrap();
        o.validate().unwrap();
        let mut bad = o.clone();
        bad.forecast_record_id.clear();
        assert!(bad.validate().is_err());
    }

    #[test]
    fn sealed_event_detects_tampering() {
        let event = seal_event_value(serde_json::json!({"type":"gap","at":"2026-12-19T12:00:00Z"}))
            .unwrap();
        validate_sealed_value(&event).unwrap();
        let mut bad = event;
        bad["type"] = Value::String("revision".into());
        assert!(validate_sealed_value(&bad).is_err());
    }
}
