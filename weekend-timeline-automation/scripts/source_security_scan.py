from __future__ import annotations

import argparse
import re
from pathlib import Path

TEXT_SUFFIXES = {".py", ".js", ".html", ".css", ".json", ".md", ".ps1", ".bat", ".txt", ".example"}
EXCLUDED_PARTS = {".git", ".venv", ".venv-ci", ".runtime", ".pytest_cache", "__pycache__", "htmlcov", "archive", "runs", "latest", "logs", "backups"}

RULES: list[tuple[str, re.Pattern[bytes], set[str]]] = [
    ("TLS verification disabled", re.compile(rb"verify\s*=\s*False"), set()),
    ("HTTP redirects enabled for authenticated requests", re.compile(rb"allow_redirects\s*=\s*True"), set()),
    ("Shell execution enabled", re.compile(rb"shell\s*=\s*True"), set()),
    ("Unsafe pickle deserialization", re.compile(rb"pickle\.loads?\s*\("), set()),
    ("Dynamic eval usage", re.compile(rb"(?<![A-Za-z0-9_])eval\s*\("), set()),
    ("Dynamic exec usage", re.compile(rb"(?<![A-Za-z0-9_])exec\s*\("), set()),
    ("Unsafe YAML load", re.compile(rb"yaml\.load\s*\("), set()),
    ("Plain HTTP ServiceNow endpoint", re.compile(rb"http://[^\s\"']*service-now\.com", re.I), set()),
]

SECRET_PATTERNS = [
    ("Possible ServiceNow API key", re.compile(rb"(?m)^SNOW_API_KEY=[A-Za-z0-9_+/=.-]{20,}\s*$")),
    ("Possible client secret", re.compile(rb"(?m)^(?:GRAPH_CLIENT_SECRET|CLIENT_SECRET)=[A-Za-z0-9_+/=.-]{20,}\s*$")),
]


def iter_text_files(base: Path):
    for path in base.rglob("*"):
        if not path.is_file() or any(part in EXCLUDED_PARTS for part in path.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in {"Dockerfile", "Makefile"}:
            yield path


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline source security scan for Weekend Timeline V40.5")
    parser.add_argument("--base", default=str(Path(__file__).resolve().parents[1]))
    args = parser.parse_args()
    base = Path(args.base).resolve()
    findings: list[str] = []

    for path in iter_text_files(base):
        data = path.read_bytes()
        relative = path.relative_to(base)
        for label, pattern, allowed in RULES:
            if str(relative).replace("\\", "/") in allowed:
                continue
            for match in pattern.finditer(data):
                line = data.count(b"\n", 0, match.start()) + 1
                findings.append(f"{label}: {relative}:{line}")
        for label, pattern in SECRET_PATTERNS:
            for match in pattern.finditer(data):
                value = match.group(0).split(b"=", 1)[1].strip()
                if value:
                    line = data.count(b"\n", 0, match.start()) + 1
                    findings.append(f"{label}: {relative}:{line}")

    requirements = base / "requirements.txt"
    if requirements.exists():
        for index, line in enumerate(requirements.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "==" not in stripped:
                findings.append(f"Unpinned runtime dependency: requirements.txt:{index}: {stripped}")

    if (base / ".env").exists():
        findings.append("Runtime .env file is present in the source/package tree")
    if (base / "data" / "servicenow_key.dpapi").exists():
        findings.append("DPAPI-protected runtime credential is present in the source/package tree")
    if (base / "data" / "artifact_signing_key.dpapi").exists() or (base / "data" / "artifact_signing_key.dev").exists():
        findings.append("Runtime artifact-signing key is present in the source/package tree")

    if findings:
        print("Offline source security scan found issues:")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print("Offline source security scan: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
