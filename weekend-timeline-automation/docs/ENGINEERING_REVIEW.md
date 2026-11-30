# Engineering review guide

Review date: November 27, 2026. Application baseline: V40.5. This handoff revision changes documentation and review evidence; application behavior is unchanged.

## Decisions requested

1. Which AWS deployment approach fits this restricted pilot: EC2 with persistent local storage, or ECS/Fargate with application changes for PostgreSQL/RDS and S3? What work is required before approved users can access it?
2. How should deployment and ongoing maintenance be divided between the application team and platform team, including updates, identity, credentials, monitoring, backups, recovery and support?

AWS is the hosting destination. Neither option has been implemented. The [AWS handoff](AWS_DEPLOYMENT_HANDOFF.md) describes both and the ServiceNow/network requirements. User count, simultaneous editors, data classification, availability needs, retention, recovery targets and the company's standard ingress/identity pattern still need agreement; the repository does not establish those requirements.

## Implementation map

| Area | Start here | Design |
| --- | --- | --- |
| Browser workflow | `static/app.js`, `static/index.html` | Five steps, draft refresh, review, final download, archive |
| API and local role checks | `src/weekend_timeline/api.py` | FastAPI routes; configured local identity |
| Workflow orchestration | `src/weekend_timeline/service.py` | Scope, revisions, edits, validation, finalization, corrections |
| ServiceNow source | `src/weekend_timeline/servicenow.py`, `config/release_mapping.json` | Read-only Table API; confirmed-release relationship |
| Placement and schedule | `mapping.py`, `profiles.py`, `builder.py`, `validator.py` in the source package | Deterministic rules and schedule templates; rule confidence values are not calibrated probabilities |
| Persistence and retained files | `database.py`, `artifacts.py`, `artifact_signing.py` in the source package | SQLite and local files, digests and HMAC metadata |
| Offline evidence | `tests/fixtures/README.md`, `tests/test_v40_5_oct10.py` | Supplied-document reconstruction; no live API replay |

Source, assets, rules, tests and support scripts were compared against the V40.5 baseline and its distributed project: no differences. Comparing the later V40.8 desktop application's core found only version/build labels and asset cache-version strings. The recipient installer and bundled runtime are intentionally excluded. No API/signing keys, operational database or generated timeline history is included.

## Work to resolve before shared AWS use

| Priority | Finding and evidence | Required outcome |
| --- | --- | --- |
| Before access is shared | `config.load_settings` accepts non-local `AUTH_MODE` values without implementing authentication. API actors default to configured `APP_USER`/`APP_ROLE`; read endpoints lack per-user checks. | Implement verified company identity and authorization over the complete API; prevent direct backend/header bypass; fail closed for unsupported auth configuration. |
| Before relying on source completeness | `ServiceNowClient.query_table` returns after `SNOW_MAX_PAGES` even when the last page is full. A one-page offline stub reproduced an unsignaled partial result. | Detect possible truncation or retrieve a complete verified scope; validate ServiceNow field/row ACL coverage and boundary cases. |
| Before concurrent use | Row-edit checks and the finalization lock do not coordinate all edits/refreshes across workers. File copies, database records, status and audit updates are separate operations. | Define edit/version and finalization transactions, atomic file publication, failure recovery and concurrency tests. A single process is an initial constraint, not proof of safe concurrent review. |
| Before hosted integrity/recovery reliance | Empty HMAC signatures are accepted for legacy records; key storage and backups are desktop-oriented. | Define legacy migration rules, managed signing-key custody/rotation and restoration of matching database, files and keys. |
| Before exposing hosted endpoints | General request-size enforcement uses declared `Content-Length`; identity, rate limits and upload handling need ingress integration. | Enforce actual request limits and a trusted ingress, validate imports and error/log redaction, test denied access and oversized/streaming inputs. |
| Before setting availability expectations | Async routes directly invoke synchronous HTTP, SQLite and workbook operations. The workflow service is about 1,500 lines. | Evaluate worker blocking, response times and health behavior; separate expensive work and clarify service/storage boundaries as needed. |

The unsupported-auth and query-cap findings were reproduced offline without opening a network listener or contacting ServiceNow. They are findings against this baseline, not fixes included in this handoff.

## Operational acceptance

The October 10 comparison supports the schedule structure, but row 15's database ticket/job references differ from the supplied official timeline. Confirm the authoritative references and whether the related changes represent one execution. Also validate live RTST/PROD coverage, other weekend profiles/dates, canceled VSAM-copy wording, and operator-facing workbook layout. A single historical fixture is not evidence that all future releases are correct.

Test the workflow with Joann and other approved users, including source updates during review, conflicting edits, interrupted finalization, corrections, service restart and full restore. Assign owners and recovery targets before calling the application operationally ready.

## Verification and repository follow-up

The [validation report](VALIDATION_REPORT.md) records 125 passing tests, coverage, dependency audit scope, reviewed static findings and the checks not performed. Direct runtime pins match the tested environment. The repository still needs a CI workflow, a reproducible dependency/build lock, hosted integration tests and broader business acceptance. These are implementation tasks for the selected design, not capabilities supplied by configuration flags.
