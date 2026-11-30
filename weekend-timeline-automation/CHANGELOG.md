# Changelog

## 0.40.5 - Release naming and clean application title

- Remove the version suffix from the browser tab and the version badge from the app header.
- Update package metadata, launchers, diagnostics, workbook metadata and setup instructions to V40.5.
- Keep versioned asset URLs and exact-build health verification internally.
- Retain one-click warning acknowledgment with no comment box.
- Distribute the complete project as WEEKEND_TIMELINE_V40_5_FULL_RUNNABLE_PROJECT.zip.


## 0.40.4 - October 10 profile and scheduling correction

Package revision 3 (V40.4 R03):

- Remove the warning comment box and all required-comment checks; warnings acknowledge with one click.
- Keep information context free of acknowledgment actions and preserve blocking validation.
- Record the reviewer and acknowledgment timestamp without requiring a typed comment.
- Add the visible R03 build label, versioned asset URLs, no-store headers for HTML/assets and a build-specific launcher health check.
- Open the exact new server URL when the preferred port is occupied.

Package revision 2 continuation:

- Keep Accept, Needs more information and Exclude separate from placement overrides; preserve RTST/PROD mappings.
- Show manual exclusion/restoration and reference-only status accurately in the review interface.
- Require a review for recognized work whose execution phase is absent from the selected profile.
- Preserve the downloadable review draft and all mapping evidence when creating a correction.
- Validate start-to-start predecessor IDs without interpreting lag durations as task IDs.
- Verify clean-package application startup without ServiceNow credentials.


- Target the 49-row October 10 operating sequence, including a 170-minute outage, RTST/PROD Mode1 aggregates, one PROD database operation, canceled data-copy placeholders and F5 validation.
- Normalize raw ServiceNow UTC timestamps into America/New_York before local scheduling.
- Distinguish database work from distributed application deployments; retain many-to-many and reference-only CHG evidence.
- Recommend a profile from release work and preserve explicit reviewer choices.
- Remove informational review-comment popups while retaining audited local corrections and genuine validation findings.
- Retain release-membership scope, advisory readiness/freeze information, read-only ServiceNow access, protected credentials, immutable artifacts and timeline history.
- Rename versioned launchers and helpers consistently; preserve quoted Windows paths and correct launcher exit-code propagation.
- Document clean installation, credential re-entry, history migration boundaries and live user acceptance testing.

Validation results are recorded separately in `docs/VALIDATION_REPORT.md`.

## 0.40.3 — Automation First

- Made confirmed On-Cycle release membership authoritative for the working draft.
- Removed automatic CHG blocking/exclusion based on readiness or freeze fields.
- Converted incomplete or unusual ServiceNow data into advisory attention flags.
- Added deterministic placement confidence and explainable rule IDs.
- Added automatic aggregate-row membership.
- Added stable provisional rows for ambiguous CHGs.
- Built the working timeline immediately after release selection.
- Changed Step 2 to show the current timeline and exceptions only.
- Added on-demand and five-minute automatic ServiceNow refresh.
- Added added/updated/removed change diffs.
- Preserved reviewer overrides across refreshes.
- Flagged an override for re-review only when its source meaning changes.
- Added automation-first workbook summaries and mapping evidence.
- Retained all V40.1 security, artifact-integrity, history, and finalization controls.

## 0.40.3

- Prefer raw ServiceNow date values over locale-dependent display values.
- Accept common ServiceNow 12-hour, fractional-second, and timezone-labelled date formats.
- Return actionable planned-start errors instead of a generic server failure.
- Include request IDs in all workflow and ServiceNow errors shown by the web UI.
- Add `DIAGNOSE_RLSE_V40_3.bat` for exact-release field and relationship diagnostics.
- Expand configurable release start/end field candidates.
