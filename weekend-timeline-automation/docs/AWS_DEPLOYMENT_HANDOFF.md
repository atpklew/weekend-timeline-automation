# AWS deployment handoff

## Objective and current state

Host Weekend Timeline Automation in AWS as a restricted shared pilot, accessible by Joann and other approved users through a secure browser URL. AWS is the agreed destination. The platform team will recommend the deployment and maintenance design.

The repository contains the V40.5 local application baseline. It is not an AWS deployment, and it does not include enterprise sign-in, PostgreSQL or S3 adapters, infrastructure templates, or a validated container deployment. The Windows installer/recipient packaging experiments are outside this handoff.

The platform review should resolve two items: the AWS deployment approach and the division of maintenance/support responsibilities. Read [ENGINEERING_REVIEW.md](ENGINEERING_REVIEW.md) for implementation findings and [VALIDATION_REPORT.md](VALIDATION_REPORT.md) for current verification evidence.

## Common application workflow

Users select a confirmed Production On-Cycle RLSE and load its associated ServiceNow Change Requests. The application recommends a weekend profile, generates an operational draft, and represents changes as individual placements, shared deployment groups, provisional work, or source references. Reviewers inspect exceptions and source updates, adjust the draft, validate it, and download the final Excel workbook. Previous finals remain available, and corrections retain earlier revisions.

Readiness and freeze information are advisory context. Blocking schedule/integrity errors must be resolved. Warnings can be acknowledged without a required reviewer comment; informational context requires no acknowledgment.

## ServiceNow integration shared by both options

- Production endpoint: `https://atpco.service-now.com`, using read-only HTTPS Table API requests with TLS verification.
- Authoritative release: `rm_release`, identified by its `sys_id` after confirming the selected RLSE.
- Associated changes: `change_request.u_confirmed_release` refers to that release. Release membership defines the working scope.
- Authentication: existing integration uses the `x-sn-apikey` header. The API key stays on the server, supplied through an approved secret process. No key is included in the repository.
- Optional historical/recovery tools can also read `sc_req_item` and `sc_task` and related evidence when enabled. These are separate from the confirmed-release source of truth.
- AWS networking must permit the approved ServiceNow HTTPS connection, including any required egress identity or allowlisting. Required ServiceNow account/table/field permissions must be confirmed with its owner.

No writes to ServiceNow are part of the current integration. No external language-model runtime is required. Automatic refresh currently runs from the open browser; unattended polling would require a separate design.

## Option 1: AWS EC2

### Application workflow

Approved users open the same browser workflow through the shared HTTPS endpoint. Drafts, final workbooks and revision history persist on the server across application restarts.

### Technical architecture

Run the Python FastAPI/Uvicorn application as a supervised service on an EC2 instance. A company-approved ingress and TLS arrangement serves the application and its HTML/CSS/JavaScript interface. Keep the backend reachable only through the approved access path.

For an initial single-instance pilot, SQLite can retain workflow state, review decisions, audit records and artifact metadata on encrypted persistent block storage. Run and archive directories also require persistent encrypted storage. Coordinate the database, retained files and integrity keys when taking backups and restoring the service.

This requires fewer storage changes than the proposed PostgreSQL/S3 design. It is not a validated multi-instance design. Begin with one application process/worker while assessing review and finalization concurrency; a single process alone does not establish safe concurrent editing. Keep SQLite WAL data on storage local to that host rather than a shared network filesystem.

### ServiceNow integration

The EC2 application uses the read-only integration described above. Supply its credential securely to the service process and configure approved outbound connectivity. The current resolver accepts environment-supplied credentials; direct AWS Secrets Manager integration and a production integrity-key provider are not implemented.

### Changes and operational ownership

Implement verified enterprise user authentication and server-side permissions, HTTPS/proxy configuration, and managed credential/integrity-key handling. Configure persistent paths, host/origin controls, service startup, monitoring, and backup/restore procedures.

Assign ownership for OS patching, Python/dependency updates, application deployments, disk capacity, access controls, logging/alerts, recovery and support. Validate SQLite backup consistency and application/file operations while users review, refresh and finalize the same release. Encrypted disks alone do not implement application authentication or concurrency control.

## Option 2: Amazon ECS with AWS Fargate

### Application workflow

Users access the same browser workflow through the shared HTTPS endpoint. Archived timelines and revision history remain available independently of a running container's lifecycle.

### Technical architecture

Build a container containing the application, browser assets and pinned runtime dependencies. Deploy it as an ECS service using Fargate, behind the company-approved ingress and authentication arrangement.

The proposed persistence design uses Amazon RDS for PostgreSQL for workflow state, review decisions, audit records and artifact metadata, and a private S3 bucket for generated workbooks and retained files. Container-local storage must not hold the authoritative database, archive or signing keys.

These integrations require application work: database access is currently SQLite-specific, and `LocalArtifactStore` is the only implemented artifact store. PostgreSQL schema/migration support and S3 artifact reads, writes and integrity checks must be developed and tested. Replacing containers should preserve retained state once those integrations exist.

### ServiceNow integration

Containers use the same read-only Production HTTPS requests. Configure task networking and any required ServiceNow allowlisting. Supply credentials through the approved managed-secret mechanism and limit the task role to the required resources. Plan key rotation and restart/reload behavior. TLS verification remains enabled.

### Changes and operational ownership

Create the container build and deployment configuration; implement PostgreSQL and S3 storage; and add enterprise authentication, verified per-user authorization and managed integrity keys. Implement safe transactions, version checks or locking for concurrent refresh/edit/finalization before adding workers or replicas. Current process-local locks do not coordinate separate processes or tasks.

AWS manages the underlying Fargate compute hosts. The application owner still maintains the code, dependencies, container image, task/service configuration, deployments, access controls, observability and recovery. Assign responsibility for the RDS and S3 backup/versioning/retention design, credential rotation, capacity and cost monitoring, and restore tests.

## Shared-hosting implementation boundaries

- `APP_USER` and `APP_ROLE` currently identify a server-configured local pilot user. They are not per-user SSO. Merely changing `AUTH_MODE` does not implement enterprise authentication.
- Client-supplied identity headers are disabled by default. Any future proxy identity mechanism must verify identity and prevent clients from forging or bypassing trusted headers.
- `ARTIFACT_BACKEND` is configuration metadata; changing its value does not create an S3 adapter.
- Current signing keys use Windows DPAPI or a restricted local development file on non-Windows systems. A durable managed AWS key design and coordinated recovery are required for hosted use. HMAC verification is not an external digital signature or WORM retention system.
- The configuration loader reads a local `.env` with override enabled. Do not deploy a copied desktop `.env` that overrides approved host/task configuration. Keep actual secrets out of source and build layers.
- `GET /api/health` is process health, not full database/storage/ServiceNow readiness. Define readiness checks and alerts for the selected architecture.
- The final revision history is enforced by application behavior and integrity checks. Infrastructure permissions, backup access and retention controls remain part of the hosted design.
- Query-cap exhaustion, legacy empty signatures, blocking work inside async routes, request-body enforcement and coordinated backup/recovery are open baseline findings. Resolve the applicable items before shared use; see the engineering review guide.

## Pilot acceptance

Complete an end-to-end pilot with approved users: sign in, confirm a release, account for every associated change, review and adjust the draft, handle refresh/source changes, validate, finalize, download, retrieve history and create a correction. Test access denial, concurrent edits/finalization, service replacement/restart, and recovery of matching database/files/keys.

The supplied October 10 comparison reported the same 49 timeline rows, sequencing, times, durations, groups and dependencies as the official schedule. Material content still needs reconciliation: row 15 in the generated workbook refers to CS005219934 and execution commands, while the supplied official timeline refers to SCTASK0296194 / Ensono-CS005256208 and named contacts. Confirm the authoritative references and whether related changes describe a single execution. Do not infer the missing official references from incomplete source evidence.

Validate live RTST/PROD source coverage and review row 24's VSAM-copy wording and operator-facing layout. Offline regression tests establish code behavior against the supplied evidence, not a Production acceptance decision. Platform and business owners should record the pilot results and the deployment/maintenance ownership before expanding use.

## Platform references

- [Amazon ECS architecture and capacity options](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/ecs-configuration.html)
- [SQLite WAL constraints](https://www.sqlite.org/wal.html)
