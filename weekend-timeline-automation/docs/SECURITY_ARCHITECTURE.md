# Security boundaries

The current implementation is a local pilot. These controls describe the code in this repository; they do not establish approval for shared hosting.

## ServiceNow access and credentials

`ServiceNowClient` makes read-only HTTPS requests. Configuration validates the instance host, Production requires TLS verification, authenticated redirects are rejected, and requests have timeouts and bounded pagination. Selected-release membership supplies operational scope. Readiness and freeze checks provide advisory context; the application does not approve ServiceNow changes.

The Windows configurator uses a hidden prompt and stores the API key through DPAPI for the current Windows user. The resolver also accepts an environment-supplied key for managed deployments. Actual configuration and key files are excluded from source. DPAPI is a Windows implementation; it is not an AWS secret-management integration.

Operational data is retained in snapshots, run files, workbooks and logs. Some ServiceNow error bodies are retained as technical diagnostics. Treat these outputs as confidential and review logging/redaction before hosting. Do not assume all raw response content is removed.

## Application access

The default server binds to loopback. Trusted hosts, browser security headers, a restrictive CSP, and the required mutation header reduce browser-origin exposure. Loopback limits network reachability; it does not authenticate a person or prevent another local process from calling the API.

The current actor and role come from server configuration. Selected mutations check that configured role. Read routes do not enforce a per-user permission model. Client identity headers are ignored by default; enabling them is not a trusted-proxy authentication implementation.

`AUTH_MODE=local` rejects a configured non-loopback host. Other strings are accepted without an authentication implementation. Changing this value must not be used to expose the pilot. Shared hosting needs verified company sign-in, access checks covering reads and mutations, a trusted ingress path, and negative authorization tests.

## Inputs and outputs

The code includes Pydantic request models, SQL value parameters, an allowlist for dynamic run-update columns, root-constrained artifact paths, browser output escaping, and Excel formula-prefix protection.

Historical imports check file type, XLSX structure/expanded size, selected unsafe content, and streamed upload size. PDF checks inspect selected byte markers; they are not a full PDF parser, antivirus engine or content-disarm service. General request-size enforcement currently checks `Content-Length`; ingress must enforce actual body limits, including streaming/chunked requests.

The rate limiter is local to one process. `ALLOWED_ORIGINS` is read into settings but does not configure a CORS middleware. Host/origin configuration must be reviewed against the chosen ingress rather than treated as authentication.

## Artifact integrity and history

New artifacts receive a SHA-256 digest and HMAC-SHA256 metadata signature. Download resolution checks the stored digest and metadata signature. The Windows signing key is DPAPI-protected; non-Windows development uses a restricted local key file. Existing finals are retained when a correction is created.

These mechanisms detect certain changes while the metadata and signing key remain trusted. They do not provide externally verifiable authorship, non-repudiation, or storage-enforced immutability. Legacy records with an empty signature are accepted for compatibility; a hosted migration must distinguish approved legacy data from missing signatures on newer records.

Finalization has a process-local lock and a database uniqueness constraint. File writes, artifact registration, run status and audit writes are separate operations. Recovery after partial failure and concurrent processes still need design and tests. A uniqueness constraint alone does not make that entire operation atomic.

## Operations

Application logs rotate and security events carry request context. Logs and the database remain local and mutable by accounts with sufficient filesystem access. No centralized audit or alerting integration is included.

The desktop backup helper uses SQLite's backup API, then copies default artifact directories and the Windows DPAPI signing key. That does not coordinate database and file changes during ongoing finalization, or provide a complete Linux/custom-path hosted recovery process. Define a quiesced backup or coordinated snapshot approach and test restoration of matching database, files and keys.

`config/retention_policy.json` records policy settings, but no retention executor is implemented. `GET /api/health` reports process status/version. Neither establishes a complete hosted operating model.

See [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md) for priorities and [VALIDATION_REPORT.md](VALIDATION_REPORT.md) for the checks performed.
