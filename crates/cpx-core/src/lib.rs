//! CryptoPredict X computation core.
//!
//! Rules for this crate:
//! - Pure computation only. No network, file, clock or database access.
//! - The caller supplies the current time. This keeps every result deterministic.
//! - The crate must compile for `wasm32-unknown-unknown`. CI checks this.

#![forbid(unsafe_code)]

pub mod candle;
pub mod features;
pub mod forecast;
pub mod jobs;
pub mod model;
pub mod technical_features;

/// Milliseconds since the Unix epoch, UTC.
pub type EpochMs = i64;

/// One 15-minute interval in milliseconds.
pub const INTERVAL_15M_MS: EpochMs = 15 * 60 * 1000;
