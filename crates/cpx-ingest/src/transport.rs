//! HTTP transport. The only place in this crate that uses the network.

use crate::IngestError;
use std::io::Read;
use std::time::Duration;

/// Largest response body accepted, in bytes. A 5,000-candle response is about 0.7 MB.
pub const MAX_BODY_BYTES: u64 = 8 * 1024 * 1024;

/// Minimal transport interface. Tests use a fake implementation.
pub trait Transport {
    fn post_json(&self, url: &str, body: &serde_json::Value) -> Result<Vec<u8>, IngestError>;
    fn get(&self, url: &str) -> Result<Vec<u8>, IngestError>;
    /// GET with request headers, for example an API key header. The header
    /// values must never be logged or put in an error text. The default
    /// refuses the call, so a transport cannot drop a header silently.
    fn get_with_headers(
        &self,
        _url: &str,
        _headers: &[(&str, &str)],
    ) -> Result<Vec<u8>, IngestError> {
        Err(IngestError::Transport(
            "this transport does not send request headers".into(),
        ))
    }
}

/// Default request timeout for [`HttpTransport`].
pub const DEFAULT_TIMEOUT: Duration = Duration::from_secs(20);

/// Blocking HTTPS transport: rustls with the operating-system trust store,
/// and `HTTPS_PROXY` from the environment when it is set.
pub struct HttpTransport {
    agent: ureq::Agent,
    timeout: Duration,
}

impl HttpTransport {
    pub fn new(timeout: Duration) -> Self {
        let agent = ureq::AgentBuilder::new()
            .try_proxy_from_env(true)
            .timeout(timeout)
            .user_agent(concat!("cpx-ingest/", env!("CARGO_PKG_VERSION")))
            .build();
        Self { agent, timeout }
    }

    /// Configured total request timeout.
    pub fn timeout(&self) -> Duration {
        self.timeout
    }

    fn read(resp: Result<ureq::Response, ureq::Error>) -> Result<Vec<u8>, IngestError> {
        match resp {
            Ok(r) => {
                let mut buf = Vec::new();
                r.into_reader()
                    .take(MAX_BODY_BYTES + 1)
                    .read_to_end(&mut buf)
                    .map_err(|e| IngestError::Transport(e.to_string()))?;
                if buf.len() as u64 > MAX_BODY_BYTES {
                    return Err(IngestError::Parse("response body too large".into()));
                }
                Ok(buf)
            }
            Err(ureq::Error::Status(status, _)) => Err(IngestError::Http { status }),
            Err(ureq::Error::Transport(t)) => Err(IngestError::Transport(t.kind().to_string())),
        }
    }
}

impl Default for HttpTransport {
    fn default() -> Self {
        Self::new(DEFAULT_TIMEOUT)
    }
}

impl Transport for HttpTransport {
    fn post_json(&self, url: &str, body: &serde_json::Value) -> Result<Vec<u8>, IngestError> {
        Self::read(self.agent.post(url).send_json(body))
    }

    fn get(&self, url: &str) -> Result<Vec<u8>, IngestError> {
        Self::read(self.agent.get(url).call())
    }

    fn get_with_headers(
        &self,
        url: &str,
        headers: &[(&str, &str)],
    ) -> Result<Vec<u8>, IngestError> {
        let mut req = self.agent.get(url);
        for (k, v) in headers {
            req = req.set(k, v);
        }
        Self::read(req.call())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn default_timeout_is_20_seconds() {
        assert_eq!(DEFAULT_TIMEOUT, Duration::from_secs(20));
        assert_eq!(HttpTransport::default().timeout(), Duration::from_secs(20));
    }

    #[test]
    fn custom_timeout_is_preserved() {
        let t = HttpTransport::new(Duration::from_secs(60));
        assert_eq!(t.timeout(), Duration::from_secs(60));
    }
}
