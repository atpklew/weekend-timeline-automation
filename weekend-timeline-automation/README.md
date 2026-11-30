# Weekend Timeline Automation

Build and review a Saturday Weekend Timeline from a confirmed Production On-Cycle ServiceNow release, then generate a final Excel workbook with retained revision history.

This repository contains the V40.5 local pilot. The next step is a restricted shared deployment in AWS. The platform team is being asked to recommend the deployment approach and agree on maintenance ownership.

## For the architecture review

Start with the [engineering review guide](docs/ENGINEERING_REVIEW.md), then the [AWS deployment handoff](docs/AWS_DEPLOYMENT_HANDOFF.md). These describe the implementation, verification results, known gaps, and the EC2 and ECS/Fargate options. Company sign-in and hosted storage integrations are still to be built.

## User workflow

1. Select or look up the confirmed Production On-Cycle release (RLSE).
2. Load its associated Change Requests and use the recommended weekend profile.
3. Review the automatically placed, grouped, reference-only, or provisional changes. Make deliberate adjustments and review source updates.
4. Validate the draft, resolve blocking issues, and review warnings. Warning acknowledgment uses one click; reviewer comments are not required. Informational context needs no acknowledgment.
5. Download the final Excel workbook. Retrieve earlier finals or create a corrected revision while retaining the original.

The browser can refresh an open working draft every five minutes, or a reviewer can check on demand. This is a browser timer, not an independent scheduled background job. Reviewer overrides are retained, with re-review when relevant source meaning changes.

## Current architecture

| Component | Current implementation |
| --- | --- |
| Web application | Python 3.11+, FastAPI and Uvicorn |
| Browser interface | HTML, CSS and JavaScript served by the application |
| ServiceNow integration | Read-only HTTPS requests using `requests` |
| Release scope | Selected `rm_release.sys_id` matched through `change_request.u_confirmed_release` |
| Workflow persistence | SQLite, including draft state, review decisions and artifact metadata |
| Workbook generation | `openpyxl` |
| Files and history | Local run, archive and latest directories; retained final revisions |
| Artifact integrity | SHA-256 digests and HMAC-signed metadata for newly generated artifacts |
| Local identity | Server-configured pilot user and role; enterprise user authentication is not implemented |

The default ServiceNow endpoint is `https://atpco.service-now.com`. The API key is sent as the `x-sn-apikey` header over HTTPS with TLS verification enabled. Credentials remain on the application host and are not supplied to browser JavaScript. Placement uses deterministic rules and operational schedule templates. Confidence values are assigned by those rules; they are not measured probabilities of correctness.

The workflow accounts for the Change Requests retrieved for the confirmed release, including deliberate reviewer exclusions. Query limits and source permissions must be checked when validating scope completeness; see the engineering review guide. Attention flags provide review context. A change may support multiple execution rows; several changes may share one deployment row; reference-only maintenance does not necessarily add an execution row.

Profiles cover IPL/Architect Mode2/Mode1 work, standard outages including RTST/PROD deployments and database work, and no-outage/holiday weekends.

## Local development

The repository includes source and dependency lists. Python and dependencies must already be available or installed from an approved package source.

### Windows pilot

From File Explorer, double-click `START_V40_5.bat`. From PowerShell in this directory:

```powershell
.\START_V40_5.bat
```

The existing helper prepares the local Python environment, requests configuration if necessary, starts the loopback server and opens the browser. Corporate execution controls still apply. The later executable/installer experiments are excluded from this repository.

The Windows configurator protects the ServiceNow key with DPAPI for the current Windows user. Configure credentials locally; do not copy another user's protected credential into the project. See [SETUP_GUIDE.md](docs/SETUP_GUIDE.md).

### Direct Python startup

Create a virtual environment, install `requirements.txt`, and use `.env.example` as the local configuration template. Keep the API key blank in tracked files. Non-Windows development can use `SNOW_SECRET_PROVIDER=environment` with a key supplied securely to the process. Leave `WEB_HOST=127.0.0.1` and `AUTH_MODE=local` for this pilot.

Run the following with the selected environment's Python:

```text
python serve.py
```

The default local URL is `http://127.0.0.1:8000`. `GET /api/health` reports process health and version; it does not establish ServiceNow access or operational readiness.

## Verification

With development dependencies installed:

```text
python -m pip install -r requirements-dev.txt
python -m pytest
python scripts/source_security_scan.py --base .
python scripts/package_hygiene.py --base .
```

The November 27, 2026 review ran 125 tests successfully on Linux/Python 3.12.14. Statement coverage was 81.90%; branch coverage was 67.20% (78.55% combined). See [VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md) for scope and security-scan findings.

Tests use mocked integration calls and offline evidence, without a Production key. Live ServiceNow access, Windows DPAPI, browser interaction and shared-user behavior need separate acceptance testing. Checks currently run locally; this repository does not yet contain a CI workflow or a complete dependency lock. See [VULNERABILITY_MANAGEMENT.md](docs/VULNERABILITY_MANAGEMENT.md) for scan commands.

For an offline workbook example after installing runtime dependencies:

```text
python generate_preview.py
```

This writes `examples/Weekend_Timeline_V40_5_Automation_First_Preview.xlsx` from the supplied evidence fixtures and makes no ServiceNow requests. The workbook is labeled for offline review.

The October 10 regression fixtures contain transcriptions/extractions from supplied operational documents, not raw API responses. See [fixture provenance](tests/fixtures/README.md). Keep this repository private.

## AWS deployment work

Two AWS approaches are under consideration:

- **EC2:** Run a single application service with SQLite and retained files on encrypted persistent storage. This makes fewer changes to current storage; server patching, service operations and coordinated recovery need assigned ownership.
- **ECS with Fargate:** Containerize the service and implement PostgreSQL/RDS persistence plus private S3 artifact storage. Those storage adapters and container deployment are not currently implemented.

Both approaches need company sign-in, verified server-side user permissions, HTTPS, managed credentials and integrity keys, network configuration, monitoring and tested recovery. Setting `AUTH_MODE` does not add SSO, and setting `ARTIFACT_BACKEND` does not add S3 support. Multi-instance reviews and finalization need concurrency work and validation.

Use [AWS_DEPLOYMENT_HANDOFF.md](docs/AWS_DEPLOYMENT_HANDOFF.md) as the current hosted-environment handoff. Existing operational documents describe the local baseline and earlier readiness considerations.

## Validation still requiring business review

The supplied October 10 comparison reported agreement on the 49-row schedule structure, sequence, start/finish times, durations, groups and dependencies. This is not an exact content match or execution approval.

In particular, row 15's database ticket and execution references differ between the generated workbook and the official timeline. The correct references and any related-change consolidation require confirmation against the authoritative records. Live RTST/PROD coverage and operator-facing wording/layout also need review. See [VALIDATION_REPORT.md](docs/VALIDATION_REPORT.md) and the AWS handoff for the acceptance boundary.

## Repository contents and credentials

Source lives in `src/weekend_timeline/`, browser assets in `static/`, rules in `config/`, tests in `tests/`, and local support tools in `scripts/`.

The repository excludes actual `.env` configuration, API/signing keys, runtime databases, generated workbooks, archives, logs, diagnostics, virtual environments, bundled runtimes, installers and chat histories. `.env.example` is a template with an empty API key. `.gitignore` helps prevent accidental additions but does not replace reviewing staged changes.

No open-source license has been added. Repository visibility and permitted use should remain consistent with the project owner's company arrangements.
