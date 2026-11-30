# V40.5 Incident Response Playbook

## 1. Preparation

- Assign application owner, ServiceNow integration owner, security contact, and release-management contact.
- Record the production API-key owner and rotation process.
- Keep tested application/database/artifact backups.
- Forward application and security logs to the approved SIEM before hosted production use.
- Maintain contact and escalation trees.
- Run `CHECK_V40_5.bat`, `SECURITY_CHECK_V40_5.bat`, and a restore exercise before release.

## 2. Detection and analysis

Indicators include:

- repeated 401/403 or rate-limit events;
- unexpected ServiceNow host or redirect attempts;
- artifact hash mismatch;
- unauthorized history access;
- unplanned role or review changes;
- abnormal request volume;
- unusual database or archive modification;
- credentials found in logs, files, or tickets.

Preserve:

- `logs/security_events.jsonl`;
- `logs/application.log`;
- affected run manifest and query audit;
- SQLite database copy;
- artifact and SHA-256 sidecar;
- Windows event records and reverse-proxy logs, if applicable.

## 3. Containment

- Stop V40.5 using `STOP_V40_5.bat`.
- Revoke or rotate the ServiceNow API key if credential exposure is suspected.
- Isolate the host from the network if compromise is suspected.
- Disable the hosted route or reverse-proxy upstream.
- Mark affected timeline artifacts as under investigation; do not delete them.

## 4. Eradication and recovery

- Remove unauthorized files or software.
- Patch the root-cause vulnerability.
- Rebuild the virtual environment from pinned requirements.
- Restore the database/artifacts from a verified backup if necessary.
- Reconfigure the ServiceNow key through `CONFIGURE_V40_5.bat`.
- Run all validation and security checks.
- Verify artifact hashes and ServiceNow read-only access.
- Resume service gradually and monitor.

## 5. Post-incident activity

- Conduct a lessons-learned review.
- Document root cause, impact, timeline, containment, and recovery.
- Update threat model, tests, release rules, runbooks, and monitoring.
- Measure detection and response times.
- Track remediation to closure.
