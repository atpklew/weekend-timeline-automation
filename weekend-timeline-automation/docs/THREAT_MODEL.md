# Threat model for the pilot

Protected assets are the ServiceNow API key, release/change planning data, reviewer decisions, generated workbooks, artifact metadata, signing keys, database and logs.

The current boundaries are browser-to-local-application, application-to-ServiceNow, and application-to-local-storage. AWS hosting introduces shared-user identity, ingress, managed secrets, storage permissions and operational access boundaries that are not implemented by the desktop pilot.

| Threat | Current control | Remaining limit |
| --- | --- | --- |
| Credential sent to a different service | Approved instance hosts, HTTPS, Production TLS verification, redirects disabled | Host/secret configuration and AWS egress still need deployment review |
| Unapproved person accesses release data | Default loopback binding and ignored client identity headers | No company sign-in or per-user read authorization; loopback is not person authentication |
| Browser sends unwanted mutations | Required custom header, trusted hosts, restrictive CSP, no permissive CORS middleware | This does not authenticate API clients or replace a hosted access model |
| Malicious input or spreadsheet formula | Pydantic models, SQL value parameters, output escaping, path checks, formula-prefix protection | Coverage varies; import checks are limited and require adversarial testing |
| Incomplete or changed source scope | Release relationship, source-version checks and bounded queries | Page-limit exhaustion can return partial data without an explicit truncation error; source ACL coverage also needs validation |
| Artifact or metadata modification | Hash and HMAC checks for signed records, retained earlier revisions | Legacy empty signatures are accepted; local storage is writable; this is not WORM storage or non-repudiation |
| Conflicting changes or interrupted finalization | Revision checks on row edits, process-local finalization lock, unique final artifact per run | Cross-process coordination and file/database atomicity are incomplete |
| Excess load or oversized input | Timeouts, query caps, process-local rate limits, declared body-size checks, upload-size checks | Blocking work runs in async routes; ingress limits and load testing remain necessary |
| Data or key loss | SQLite backup API and a Windows-oriented backup helper | Matching file/key recovery and Linux/custom-path backups need implementation and restore exercises |
| Sensitive diagnostics retained too broadly | Rotating local logs and excluded runtime paths | Error bodies may contain operational data; hosted redaction, retention and access controls are not configured |

Read [SECURITY_ARCHITECTURE.md](SECURITY_ARCHITECTURE.md) for exact implementation boundaries. This is an application review model, not a completed penetration test or a security approval.
