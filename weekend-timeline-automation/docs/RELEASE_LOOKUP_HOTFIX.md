# Exact RLSE Lookup Troubleshooting — V40.5

If the Production release picker loads but **Check release** fails, run:

```bat
DIAGNOSE_RLSE_V40_5.bat RLSE0012710
```

The diagnostic writes:

```text
release_diagnostics\exact_release\RLSE0012710\diagnostic_report.txt
release_diagnostics\exact_release\RLSE0012710\diagnostic.json
release_diagnostics\exact_release\RLSE0012710\release_fields.csv
release_diagnostics\exact_release\RLSE0012710\related_changes.csv
```

Interpretation:

- **Release rows returned: 0** — exact RLSE is not readable in the authenticated instance.
- **Planned start: not readable** — the integration user cannot read the configured release date field or the internal field name differs.
- **Related changes returned: 0** — check `change_request.u_confirmed_release`, field ACLs, or actual release membership.
- **Cycle: not readable** — confirm the internal On-Cycle field or the release short description contains On-Cycle language.
- **ServiceNow 401/403** — authentication or ACL issue.

The web UI now displays the request ID for every failed release confirmation. The same request ID appears in the application log under `logs`.
