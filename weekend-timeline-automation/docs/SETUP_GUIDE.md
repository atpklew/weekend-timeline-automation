# V40.5 Exact Setup Guide

Warnings acknowledge with one click. No reviewer comment box or mandatory warning comment is used. Informational flags require no acknowledgment.

## 1. Extract into a new folder

First, run `STOP.bat` in the currently running project folder and close its old browser tab.

Right-click `WEEKEND_TIMELINE_V40_5_FULL_RUNNABLE_PROJECT.zip`, choose **Extract All**, and open the extracted folder. The ZIP is flat: `RUN_THIS.bat` is directly inside that folder.

Confirm these files are visible:

```text
START_V40_5.bat
RUN_THIS.bat
CONFIGURE_V40_5.bat
DIAGNOSE_PROD_V40_5.bat
CHECK_V40_5.bat
README.md
```

Do not copy `.env`, `.venv`, `data`, or `.runtime` from an older package.

Keep the old installation and create a backup before migrating any history. There is no automatic restore or history migration. See `MIGRATION_V40_5.md` before handling existing data or signed artifacts.

The first launch requires access to the configured Python package source, or an approved local wheelhouse, to install the pinned dependencies.

## 2. Start the application

From File Explorer, double-click:

```text
START_V40_5.bat
```

From PowerShell:

```powershell
.\START_V40_5.bat
```

Use the batch launcher; it avoids unsigned PowerShell-script prompts.

## 3. Configure the Production key

On first launch:

1. Choose **Production**.
2. Confirm the instance is `https://atpco.service-now.com`.
3. Paste one copy of the Production API-key value.
4. Do not paste `x-sn-apikey:`, `SNOW_API_KEY=`, quotes, brackets, or spaces.

The key is validated against `rm_release` and `change_request`, then encrypted with Windows DPAPI. It is not written in plaintext to `.env`.

## 4. Confirm startup

The terminal must show that the application health check passed and display a URL similar to:

```text
http://127.0.0.1:8000
```

Keep the terminal open. The browser opens automatically. Use that exact URL, including any selected port. The browser tab and app header show **Weekend Timeline** without a version label. To confirm the installed release, use the launcher output or `/api/health`, which reports version `0.40.5`. Close the old tab and reopen the launcher URL, or use Ctrl+Shift+R if an older interface remains visible.

If the Production credential cannot be configured, the application can still open for preview and previous timelines already stored in that installation. Live generation requires readable Production release/change records.

## 5. Run the Production diagnostic

Open a second Command Prompt in the project folder and run:

```text
DIAGNOSE_PROD_V40_5.bat
```

Review:

```text
release_diagnostics\production\diagnostic_report.txt
release_diagnostics\production\on_cycle_releases.csv
```

Confirm:

```text
rm_release: readable
change_request: readable
u_confirmed_release: readable
At least one On-Cycle release returned
```

## 6. Build a working timeline

1. Select a Production On-Cycle RLSE.
2. Confirm the Saturday and related CHG count.
   Check the suggested weekend profile against the release work before proceeding; an explicitly chosen profile remains a reviewer decision.
3. Continue to Step 2.
4. Review the current timeline, not every CHG one by one.
5. The app displays:
   - automatically placed CHGs;
   - automatically grouped CHGs;
   - ServiceNow attention flags;
   - placement exceptions;
   - new or updated records since the prior refresh.
6. Resolve only genuine placement exceptions.
7. Continue to the automation summary.
8. Review and validate the draft.
9. Finalize and download the Excel file.
10. Confirm the artifact appears under Previous Timelines.

For the first V40.5 comparison, use the known October 10 release `RLSE0012710`. Compare the generated draft with Joann's posted timeline: 49 visible rows, a 7:00-9:50 PM outage, and no unrelated IPL/Architect blocks. The fixture/backtest and an actual Production run are separate checks. Resolve any unexplained difference before execution use.

## 7. Refresh behavior

While a working draft is open, V40.5 checks ServiceNow every five minutes. Use **Check for updates** for an immediate refresh.

The app applies:

```text
New CHGs
Updated CHGs
CHGs removed from the release
```

to the same run and creates a new draft revision. Reviewer overrides are preserved. If a source update changes the meaning of a manually placed CHG, that one placement is flagged for re-review.

## 8. Utility commands

```text
CONFIGURE_V40_5.bat       Change or rotate the Production key
CHECK_STARTUP_V40_5.bat   Validate startup without opening the server
DIAGNOSE_PROD_V40_5.bat   Test Production release access
CHECK_V40_5.bat           Run tests, coverage, workbook and security smoke checks
SECURITY_CHECK_V40_5.bat  Run Bandit and pip-audit
BACKUP_V40_5.bat          Back up database, history, runs and artifacts
OPEN_LATEST_V40_5.bat     Open the latest final workbook
OPEN_PREVIEW_V40_5.bat    Open the illustrative workbook
STOP_V40_5.bat            Stop the local server
RESET_V40_5.bat           Rebuild only the Python environment
```

## 9. Common errors

### HTTP 401

The key is not accepted by the selected instance. Run `CONFIGURE_V40_5.bat` and paste the Production key value once.

### HTTP 403

The key is valid but lacks read access to `rm_release`, `change_request`, or `u_confirmed_release`.

### No releases returned

Review the Production diagnostic for row-level ACLs, release-type mapping, or release-state filtering.

### A CHG shows an attention flag

The CHG remains in the working timeline. The flag indicates that a ServiceNow field was missing or unusual; it is not an automatic exclusion.

### A CHG needs placement review

The app created a provisional row because no deterministic rule was confident enough. Accept the suggestion, choose another anchor, or manually exclude it.
