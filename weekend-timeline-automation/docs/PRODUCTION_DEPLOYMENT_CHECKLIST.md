# V40.5 Production Deployment Checklist

## Production API validation

- [ ] Production `x-sn-apikey` is accepted by `https://atpco.service-now.com`.
- [ ] `rm_release` is readable.
- [ ] `change_request` is readable.
- [ ] `change_request.u_confirmed_release` is visible.
- [ ] One known On-Cycle RLSE returns the same CHG scope Joann sees in FSR.
- [ ] Release type/state/planned-date field names are confirmed.
- [ ] Change planning, approval, dependency, emergency, and historical-readiness field names are confirmed.
- [ ] Authoritative release count source is confirmed or reviewer acknowledgment is approved.

## Freeze governance

- [ ] A trusted readiness/approval-completed timestamp or `sys_audit` evidence is approved.
- [ ] `config/release_mapping.json` points to the authoritative fields.
- [ ] Wednesday 2:00 PM calculation and advisory readiness/freeze reporting are validated without automatically excluding confirmed release members.
- [ ] Emergency approval field mappings are validated.

## Desktop pilot security

- [ ] Workstation is company-managed and BitLocker/encrypted.
- [ ] Project directory ACL is limited to the approved user, SYSTEM, and administrators.
- [ ] Production credential is stored through DPAPI, not `.env`.
- [ ] `CHECK_V40_5.bat` passes.
- [ ] `SECURITY_CHECK_V40_5.bat` passes and findings are documented.
- [ ] Backup is stored only in approved encrypted storage.
- [ ] Restore test is completed.
- [ ] Incident-response owner and key-rotation owner are documented.

## UAT

- [ ] Joann validates release confirmation.
- [ ] Joann validates automatic placements, aggregate mappings, attention flags, and placement exceptions.
- [ ] Joann validates included-change and aggregate mappings.
- [ ] One real generated timeline is compared line by line with the completed timeline.
- [ ] Final Excel appearance is approved.
- [ ] Previous Timelines, downloads, and corrected revisions are approved.

## Shared AWS deployment

- [ ] Deployment and maintenance owners agree on the AWS design and pilot requirements.
- [ ] Company sign-in, server-side permissions and denied-access tests cover reads, downloads and mutations.
- [ ] Unsupported authentication configurations fail closed; direct backend and identity-header bypass are prevented.
- [ ] Query-cap exhaustion and source ACL coverage cannot silently produce an accepted partial release scope.
- [ ] Credential and integrity-key storage, rotation and legacy-signature migration are implemented for the host.
- [ ] EC2 persistent local storage or implemented PostgreSQL/S3 adapters are validated for the selected design.
- [ ] Concurrent review, refresh, finalization and partial-failure recovery are tested.
- [ ] HTTPS/ingress, actual body-size limits, allowed hosts and outbound ServiceNow connectivity are configured.
- [ ] Monitoring, log redaction/retention, dependency updates and support ownership are assigned.
- [ ] Matching database, files and keys are restored successfully against agreed recovery targets.
- [ ] Required application, dependency, image and infrastructure checks pass with findings reviewed.
