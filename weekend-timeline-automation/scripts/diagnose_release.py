from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from weekend_timeline.config import load_json_config, load_settings
from weekend_timeline.freeze import parse_servicenow_datetime
from weekend_timeline.servicenow import ServiceNowClient, ServiceNowError
from weekend_timeline.utils import normalize_release_number, safe_filename


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose one Production ServiceNow release lookup.")
    parser.add_argument("release_number")
    args = parser.parse_args()

    try:
        number = normalize_release_number(args.release_number)
    except ValueError as exc:
        print(str(exc))
        return 2

    settings = load_settings(BASE)
    mapping = load_json_config(settings.release_mapping_file)
    output = BASE / "release_diagnostics" / "exact_release" / safe_filename(number)
    output.mkdir(parents=True, exist_ok=True)
    client = ServiceNowClient(settings)

    report: dict[str, Any] = {
        "version": "0.40.5",
        "environment": settings.snow_environment,
        "environmentLabel": settings.snow_environment_label,
        "instance": settings.snow_base_url,
        "releaseNumber": number,
        "releaseTable": mapping.get("release_table"),
        "releaseNumberField": mapping.get("release_number_field"),
        "releaseStartCandidates": mapping.get("release_start_fields", []),
        "releaseEndCandidates": mapping.get("release_end_fields", []),
        "releaseTypeCandidates": mapping.get("release_type_fields", []),
        "changeTable": mapping.get("change_table"),
        "changeReleaseField": mapping.get("change_release_field"),
        "releaseRows": [],
        "normalizedRelease": None,
        "changes": [],
        "queryAudit": [],
        "errors": [],
    }
    exit_code = 0

    try:
        rows = client.query_table(
            mapping.get("release_table", "rm_release"),
            f"{mapping.get('release_number_field', 'number')}={number}",
            label=f"diagnose_release_{number}",
            limit=2,
        )
        report["releaseRows"] = rows
        if not rows:
            report["errors"].append("No readable release row was returned for the exact release number.")
            exit_code = 3
        else:
            release = client._release_from_row(rows[0])
            release.number = number
            report["normalizedRelease"] = release.to_dict()
            if release.planned_start:
                try:
                    report["parsedPlannedStart"] = parse_servicenow_datetime(release.planned_start).isoformat()
                except ValueError as exc:
                    report["errors"].append(str(exc))
                    exit_code = max(exit_code, 4)
            else:
                report["errors"].append("No readable planned-start value was found in the configured candidate fields.")
                exit_code = max(exit_code, 4)

            if release.sys_id:
                relationship = mapping.get("change_release_field", "u_confirmed_release")
                change_rows = client.query_table(
                    mapping.get("change_table", "change_request"),
                    f"{relationship}={release.sys_id}^ORDERBYnumber",
                    label=f"diagnose_release_changes_{number}",
                )
                report["changes"] = [client._change_from_row(row).to_dict() for row in change_rows]
            else:
                report["errors"].append("The release row did not expose a readable sys_id.")
                exit_code = max(exit_code, 4)
    except ServiceNowError as exc:
        report["errors"].append(str(exc))
        report["serviceNowStatusCode"] = exc.status_code
        report["serviceNowTechnical"] = exc.technical[:1000]
        exit_code = 5
    except Exception as exc:  # diagnostic must preserve the exact exception class
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        exit_code = 6

    report["queryAudit"] = [entry.to_dict() for entry in client.audit]
    (output / "diagnostic.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    release_rows = report.get("releaseRows") or []
    if release_rows:
        row = release_rows[0]
        keys = sorted(k for k in row if k != "__raw_values")
        raw_values = row.get("__raw_values") or {}
        with (output / "release_fields.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=["field", "display_or_flat_value", "raw_value"])
            writer.writeheader()
            for key in keys:
                writer.writerow({
                    "field": key,
                    "display_or_flat_value": row.get(key, ""),
                    "raw_value": raw_values.get(key, ""),
                })

    changes = report.get("changes") or []
    with (output / "related_changes.csv").open("w", newline="", encoding="utf-8-sig") as handle:
        fields = ["number", "sys_id", "target_ci", "state", "change_type", "subtype", "assignment_group", "planned_start", "planned_end", "short_description"]
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(changes)

    normalized = report.get("normalizedRelease") or {}
    lines = [
        "Weekend Timeline V40.5 - Exact Release Diagnostic",
        "=" * 58,
        f"Environment: {settings.snow_environment_label}",
        f"Instance: {settings.snow_base_url}",
        f"Release: {number}",
        f"Release rows returned: {len(report.get('releaseRows') or [])}",
        f"Related changes returned: {len(changes)}",
        f"Cycle: {normalized.get('cycle_type') or 'not readable'}",
        f"State: {normalized.get('state') or 'not readable'}",
        f"Planned start: {normalized.get('planned_start') or 'not readable'}",
        f"Planned end: {normalized.get('planned_end') or 'not readable'}",
        f"Relationship field: {mapping.get('change_release_field', 'u_confirmed_release')}",
        "",
    ]
    if report["errors"]:
        lines.append("Errors:")
        lines.extend(f"- {item}" for item in report["errors"])
    else:
        lines.append("Result: exact release lookup and related-change query completed successfully.")
    lines.extend(["", f"Output folder: {output}"])
    text = "\n".join(lines) + "\n"
    (output / "diagnostic_report.txt").write_text(text, encoding="utf-8")
    print(text)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
