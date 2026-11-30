# V40.5 Administrator Runbook

## Configure or rotate the ServiceNow credential

Run `CONFIGURE_V40_5.bat`. The configurator validates the selected instance, checks `rm_release`, `change_request`, and the readable `u_confirmed_release` relationship, then encrypts the key with Windows DPAPI. It never prints the key.

## Production diagnostics

Run `DIAGNOSE_PROD_V40_5.bat` and review `release_diagnostics/production/`. Confirm that the host is `atpco.service-now.com`, required tables are readable, and at least one known On-Cycle RLSE can be inspected.

## Application startup

Run `START_V40_5.bat`. The launcher installs pinned requirements only when required, validates Production access, performs an application/security import check, finds a free loopback port, starts Uvicorn, waits for `/api/health`, and opens the browser.

## Logs

- `logs/application.log` — application errors and workflow events
- `logs/security_events.jsonl` — security-relevant events with request IDs
- `.runtime/server.out.log` and `.runtime/server.err.log` — current server process

Do not paste credentials into logs, tickets, email, or chat.

## Backup and recovery

Run `BACKUP_V40_5.bat`. Backups exclude `.env` and the ServiceNow credential but include the DPAPI-protected artifact-signing key so existing signed artifacts can remain verifiable for the same Windows user and machine. See `MIGRATION_V40_5.md` before restoring or moving data; there is no automated cross-machine restore. Configure a new ServiceNow credential for a clean installation.

## Validation

- `CHECK_V40_5.bat` — offline regression and package checks
- `SECURITY_CHECK_V40_5.bat` — Bandit and pip-audit in a network-enabled build environment

Review all findings before deployment. Do not treat an unavailable scanner as a passing result.
