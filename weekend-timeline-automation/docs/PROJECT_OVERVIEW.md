# Weekend Timeline Automation V40.5 — Project Overview

## Purpose

V40.5 builds and maintains the Saturday Weekend Timeline from a confirmed ServiceNow On-Cycle release. It combines an operational schedule template with the CHGs attached through `change_request.u_confirmed_release`.

## Authoritative scope

```text
rm_release
    ↓
selected confirmed On-Cycle RLSE
    ↓
change_request.u_confirmed_release
    ↓
all associated CHGs enter the working draft
```

ServiceNow and Change & Release Management own approval, release membership, and emergency governance. The Weekend Timeline application owns placement, aggregation, dependency construction, review evidence, Excel generation, and history.

## Automation behavior

- High-confidence CHGs are placed automatically.
- Related CHGs are combined into established aggregate rows.
- Ambiguous CHGs receive stable provisional rows.
- Missing plans, dependencies, approvals, or freeze evidence become attention flags.
- Joann reviews only placement exceptions and the visual timeline result.
- An open draft refreshes from ServiceNow and shows added, updated, and removed CHGs.
- Reviewer overrides are preserved across refreshes.

## Five-step workflow

1. Select and confirm the On-Cycle release.
2. Review the current generated timeline and exceptions.
3. Confirm automation and any manual exclusions.
4. Review timeline validation issues.
5. Finalize, download, and retrieve the artifact from Previous Timelines.

## Application boundaries

The integration is read-only to ServiceNow. It does not create, update, approve, waive, or close ServiceNow records.

The local pilot stores review history and artifacts in SQLite and local directories. AWS is the planned hosting destination. Shared access requires company sign-in, permissions, managed credentials and keys, a validated persistence/recovery design, monitoring and assigned owners. EC2 could initially retain local storage; ECS/Fargate with RDS and S3 requires additional adapters. Start with `ENGINEERING_REVIEW.md` and `AWS_DEPLOYMENT_HANDOFF.md` for the current handoff and known gaps.
