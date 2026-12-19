//! Public market-data adapters for CryptoPredict X (QUI-35).
//!
//! Rules for this crate:
//! - Parse and request-building functions are pure. They take the current
//!   time from the caller. Tests use recorded fixtures, not the network.
//! - Network access goes only through [`transport::Transport`].
//! - No database access. The runner (QUI-43) stores the results.
//! - No API key, except SoSoValue: its key comes from the caller (the
//!   runner reads it from the environment) and is sent only as a header.
//! - Never fill a missing interval. A missing interval is a gap.

#![forbid(unsafe_code)]

pub mod error;
pub mod hyperliquid;
pub mod kraken;
pub mod sosovalue;
pub mod source;
pub mod transport;
pub mod universe;

pub use error::IngestError;
pub use source::{SourceBatch, SourceCandle};
