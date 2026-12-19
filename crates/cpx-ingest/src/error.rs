use std::fmt;

/// Error from a market-data adapter. Messages never contain secrets.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum IngestError {
    /// The request did not complete (DNS, TLS, timeout, connection reset).
    /// The caller can retry.
    Transport(String),
    /// The server answered with a non-success HTTP status.
    Http { status: u16 },
    /// The response does not match the documented contract.
    Parse(String),
    /// The provider metadata does not give exactly one instrument.
    Mapping(String),
}

impl IngestError {
    /// True if a bounded retry can help.
    pub fn is_transient(&self) -> bool {
        match self {
            IngestError::Transport(_) => true,
            IngestError::Http { status } => *status == 429 || *status >= 500,
            IngestError::Parse(_) | IngestError::Mapping(_) => false,
        }
    }
}

impl fmt::Display for IngestError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            IngestError::Transport(m) => write!(f, "transport: {m}"),
            IngestError::Http { status } => write!(f, "http status {status}"),
            IngestError::Parse(m) => write!(f, "parse: {m}"),
            IngestError::Mapping(m) => write!(f, "mapping: {m}"),
        }
    }
}

impl std::error::Error for IngestError {}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn transient_classification() {
        assert!(IngestError::Transport("x".into()).is_transient());
        assert!(IngestError::Http { status: 429 }.is_transient());
        assert!(IngestError::Http { status: 503 }.is_transient());
        assert!(!IngestError::Http { status: 451 }.is_transient());
        assert!(!IngestError::Parse("x".into()).is_transient());
        assert!(!IngestError::Mapping("x".into()).is_transient());
    }
}
