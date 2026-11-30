# V40.5 Operations Runbook

## First launch

1. Extract the package to a new local folder on an approved Windows workstation.
2. Confirm the drive is protected with BitLocker or approved device encryption.
3. Double-click `START_V40_5.bat`.
4. Choose Production when prompted.
5. Paste one copy of the Production-approved API key value.
6. Wait for the connection test to show `rm_release` and `change_request` readable and `u_confirmed_release` visible.
7. The browser opens only after `/api/health` returns version `0.40.5`.

## Routine commands

```text
START_V40_5.bat
STOP_V40_5.bat
OPEN_APP_V40_5.bat
OPEN_LATEST_V40_5.bat
```

## Production diagnostic

Run:

```text
DIAGNOSE_PROD_V40_5.bat
```

Review:

```text
release_diagnostics/production/diagnostic_report.txt
release_diagnostics/production/on_cycle_releases.csv
release_diagnostics/production/production_diagnostic.json
```

Expected capability:

```text
rm_release: readable
change_request: readable
u_confirmed_release: visible
At least one known On-Cycle RLSE is readable
```

## Credential rotation

1. Stop the app.
2. Run `CONFIGURE_V40_5.bat`.
3. Enter the new key once.
4. Verify Production table access.
5. Restart the app.
6. Run `DIAGNOSE_PROD_V40_5.bat`.

The key is stored with Windows DPAPI for the current user and machine.

## Backup

Run:

```text
BACKUP_V40_5.bat
```

The backup uses SQLite's backup API and includes history/artifacts plus the DPAPI-protected artifact-signing key. It excludes the ServiceNow key and plaintext `.env` secrets. Restore to the same Windows user/machine or re-sign/re-register artifacts under an approved migration procedure.

## Restore test

At least quarterly during pilot:

1. Copy a backup into an isolated test folder.
2. Restore the database and archive.
3. Start the app using a non-Production test configuration.
4. Verify history metadata and artifact hash/signature checks.
5. Record the result and recovery time.

## Common failures

- **401**: key not accepted by selected instance.
- **403**: authentication succeeded but table/field ACL is insufficient.
- **No releases**: no readable On-Cycle records or field mapping mismatch.
- **No related CHGs**: verify `u_confirmed_release` and row-level ACLs.
- **Historical evidence unavailable**: the attention flag is advisory. Release-member CHGs remain represented; configure authoritative evidence fields if Change & Release Management needs stronger reporting.
- **Release changed during review**: refresh/review the release; finalization is blocked.
- **Artifact integrity failure**: do not distribute the file; preserve logs and follow the incident-response playbook.
