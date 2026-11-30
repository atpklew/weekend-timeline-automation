from __future__ import annotations

import argparse
import re
from pathlib import Path

FORBIDDEN_NAMES = {
    ".env",
    ".coverage",
    "coverage.json",
    "servicenow_key.dpapi",
    "artifact_signing_key.dpapi",
    "artifact_signing_key.dev",
    "weekend_timeline.sqlite3",
    "server.json",
}
FORBIDDEN_PARTS = {".venv", ".venv-ci", ".runtime", "__pycache__", ".pytest_cache", "htmlcov", "logs", "backups", "release_diagnostics", "filter_diagnostics"}
SECRET_PATTERNS = [
    re.compile(rb"(?m)^SNOW_API_KEY=[A-Za-z0-9_+/=.-]{20,}\s*$"),
    re.compile(rb"(?m)^GRAPH_CLIENT_SECRET=[A-Za-z0-9_+/=.-]{20,}\s*$"),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", required=True)
    args = parser.parse_args()
    base = Path(args.base).resolve()
    failures: list[str] = []
    for path in base.rglob("*"):
        if any(part in FORBIDDEN_PARTS for part in path.parts):
            continue
        if path.name in FORBIDDEN_NAMES:
            failures.append(f"Forbidden runtime file: {path.relative_to(base)}")
        if path.is_file() and path.suffix.lower() in {".py", ".js", ".json", ".md", ".txt", ".example", ".ps1", ".bat"}:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            for pattern in SECRET_PATTERNS:
                match = pattern.search(data)
                if match and match.group(0).split(b"=", 1)[1].strip():
                    failures.append(f"Possible embedded secret: {path.relative_to(base)}")
    if failures:
        print("\n".join(failures))
        return 1
    print("Package hygiene: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
