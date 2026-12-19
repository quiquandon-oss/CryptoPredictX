//! The fixed CryptoPredict X universe. Owner decision: no dynamic ranking.

/// The five assets, in display order.
pub const ASSETS: [&str; 5] = ["BTC", "LINK", "ETH", "SOL", "HYPE"];

/// Human-readable names, in the same order as [`ASSETS`].
pub const ASSET_NAMES: [&str; 5] = ["Bitcoin", "Chainlink", "Ether", "Solana", "Hyperliquid"];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn universe_is_fixed_and_unique() {
        let mut s = ASSETS.to_vec();
        s.sort_unstable();
        s.dedup();
        assert_eq!(s.len(), 5);
        assert_eq!(ASSET_NAMES.len(), ASSETS.len());
    }
}
