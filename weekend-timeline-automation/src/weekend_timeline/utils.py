from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return utc_now().isoformat(timespec="seconds")


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def json_loads(value: str | None, default: Any) -> Any:
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def opaque_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_urlsafe(12).rstrip('=')}"


def normalize_release_number(value: str) -> str:
    text = (value or "").strip().upper()
    if not re.fullmatch(r"RLSE\d{6,12}", text):
        raise ValueError("Enter a valid release number such as RLSE0012658.")
    return text


def safe_filename(value: str, fallback: str = "file") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("._")
    return cleaned or fallback


def first_nonempty(mapping: dict[str, Any], fields: Iterable[str]) -> Any:
    for field in fields:
        value = mapping.get(field)
        if isinstance(value, dict):
            value = value.get("display_value") or value.get("value")
        if value not in (None, "", [], {}):
            return value
    return ""


def flatten_servicenow_record(record: dict[str, Any]) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    raw_values: dict[str, Any] = {}
    for key, value in record.items():
        if isinstance(value, dict):
            display = value.get("display_value")
            raw = value.get("value")
            flattened[key] = display if display not in (None, "") else raw
            raw_values[key] = raw
            if value.get("link"):
                flattened[f"{key}__link"] = value["link"]
        else:
            flattened[key] = value
            raw_values[key] = value
    flattened["__raw_values"] = raw_values
    return flattened


def excel_safe(value: Any) -> Any:
    if not isinstance(value, str):
        return value
    text = value.replace("\x00", "")
    # Excel evaluates formulas after some leading whitespace/control characters.
    # Inspect the first meaningful character while preserving the original display text.
    probe = text.lstrip()
    if probe.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def ensure_within(root: Path, requested: Path) -> Path:
    root_resolved = root.resolve()
    target = requested.resolve()
    if root_resolved != target and root_resolved not in target.parents:
        raise ValueError("Requested path is outside the configured storage root.")
    return target
