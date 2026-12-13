# ChatGPT review — C3 r4 historical secret-scan triage

**Scope:** redacted scan evidence only. No secret values were accessed or reproduced. This review does not certify external CI artefacts, deployed secrets, or data outside the scanned Git history.

## Decision

- Finding 1 (CryptoPulseV2): accept the reported false-positive classification. The scanner match is the `UX_FOLD_KEY` UI storage-key name, not a credential value.
- Findings 2–4 (PulseWorkerV2): accept the reported test-fixture classification.
- Finding 5: accept the reported false-positive classification. The match is a secret-name check in workflow logic, not an authentication value.
- Findings 6–7: accept the reported test-fixture classification.
- Finding 8: accept the reported third-party public URL-parameter classification. The recorded evidence says the allow-list values occur as `api_key` query parameters in public GDELT-republished social-image URLs on `bc.gmg.io`, not as a CryptoPulse credential.
- Finding 9: accept the reported checksum false-positive classification.
- Finding 10: accept the reported third-party public URL-parameter classification. The 126 decompressed archive matches are recorded as `auth`, `api_key`, `token` or `signature` query parameters in third-party news-image URLs. They are not project credentials according to the redacted evidence.

## Import and security treatment

1. Keep `research/archive/` excluded from snapshot import. The archive is not required for CryptoPredict X.
2. Do not copy the third-party URL parameters into the new system.
3. Do not rotate project credentials solely because of these reported matches. No confirmed project credential is identified by the r4 triage.
4. Re-run a secret scan at the actual import commit and review any new findings.
5. This is not a clean bill of health for CI artefacts, Actions logs, release assets, deployed Worker secrets, PNG embedded text, or MP4 content. The original scan report lists these limits.

**Evidence basis:** `docs/wp01/reuse-inventory/v2-history-secret-scan.md`, `scan/evidence/manifest.json`, redacted Pass A and Pass D findings. The source archive bytes were not independently opened in this review; third-party URL classification relies on the documented byte-match and host evidence in r4.
