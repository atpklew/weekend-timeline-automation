from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from weekend_timeline.config import load_settings
from weekend_timeline.servicenow import ServiceNowClient, ServiceNowError


def main() -> int:
    settings = load_settings(BASE)
    output = BASE / "release_diagnostics" / "production"
    output.mkdir(parents=True, exist_ok=True)
    client = ServiceNowClient(settings)
    diagnostic = client.diagnose_access()
    report = {
        "environment": settings.snow_environment,
        "instance": settings.snow_base_url,
        "secretProvider": settings.snow_secret_provider,
        "diagnostic": diagnostic,
        "releases": [],
        "queryAudit": [],
    }
    exit_code = 0
    try:
        releases = client.list_releases(limit=50, on_cycle_only=True)
        report["releases"] = releases
        with (output / "on_cycle_releases.csv").open("w", newline="", encoding="utf-8-sig") as handle:
            fields = ["number", "cycle_type", "state", "planned_start", "planned_end", "expected_change_count", "sys_id"]
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(releases)
    except ServiceNowError as exc:
        report["releaseError"] = {"message": str(exc), "statusCode": exc.status_code}
        exit_code = 2
    report["queryAudit"] = [entry.to_dict() for entry in client.audit]
    (output / "production_diagnostic.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    lines = [
        "Weekend Timeline V40.5 - Production Diagnostic",
        "=" * 48,
        f"Environment: {settings.snow_environment_label}",
        f"Instance: {settings.snow_base_url}",
        f"Secret provider: {settings.snow_secret_provider}",
        f"Overall status: {diagnostic.get('status')}",
        f"Release mode ready: {diagnostic.get('capabilities', {}).get('releaseMode')}",
        f"Readable On-Cycle releases: {len(report['releases'])}",
        "",
    ]
    for table, item in diagnostic.get("tables", {}).items():
        lines.append(f"{table}: {item.get('status')} (HTTP {item.get('httpStatus')})")
    if report.get("releaseError"):
        lines.extend(["", f"Release lookup error: {report['releaseError']['message']}"])
    (output / "diagnostic_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"Results: {output}")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
