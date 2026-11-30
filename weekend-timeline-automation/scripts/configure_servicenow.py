from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import dotenv_values

BASE = Path(__file__).resolve().parents[1]
SRC = BASE / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from weekend_timeline.config import (  # noqa: E402
    DEVELOPMENT_BASE_URL,
    PRODUCTION_BASE_URL,
    infer_snow_environment,
)
from weekend_timeline.secret_store import (  # noqa: E402
    SecretStoreError,
    WindowsDpapiSecretStore,
)

PROBES = (
    ("rm_release", "sys_id,number,type,state,planned_start_date,planned_end_date"),
    ("change_request", "sys_id,number,u_confirmed_release,cmdb_ci,state,type,assignment_group"),
)


def validate_key(value: str) -> str:
    key = value.strip()
    if not key:
        raise ValueError("The API key cannot be empty.")
    if "x-sn-apikey" in key.lower() or "snow_api_key" in key.lower():
        raise ValueError("Paste only the API key value, not the header or environment-variable name.")
    if any(character.isspace() for character in key):
        raise ValueError("The API key cannot contain whitespace.")
    if key.startswith(("(", "[", "{", "'", '"')) or key.endswith((")", "]", "}", "'", '"')):
        raise ValueError("Paste the API key without quotes, brackets, or parentheses.")
    if len(key) < 40 or len(key) > 180:
        raise ValueError(f"The API key length ({len(key)}) is outside the expected range.")
    for factor in (2, 3):
        if len(key) % factor == 0 and key == key[: len(key) // factor] * factor:
            raise ValueError("The API key appears to have been pasted more than once.")
    return key


def environment_from_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if host == "atpco.service-now.com":
        return "production"
    if host == "atpcodev.service-now.com":
        return "development"
    return "custom"


def choose_environment(current_environment: str, current_url: str) -> tuple[str, str]:
    print("\nChoose the ServiceNow environment:")
    print(f"  1) Production  - {PRODUCTION_BASE_URL}  [recommended]")
    print(f"  2) Development - {DEVELOPMENT_BASE_URL}")
    default_label = current_environment or "production"
    while True:
        selection = input(f"Selection [current: {default_label}; press Enter to keep]: ").strip().lower()
        if not selection:
            if current_url:
                return current_environment or environment_from_url(current_url), current_url.rstrip("/")
            return "production", PRODUCTION_BASE_URL
        if selection in {"1", "prod", "production", "p"}:
            return "production", PRODUCTION_BASE_URL
        if selection in {"2", "dev", "development", "d"}:
            return "development", DEVELOPMENT_BASE_URL
        print("Choose 1 or 2.")


def request_table(base_url: str, header_name: str, key: str, table: str, fields: str) -> dict:
    try:
        response = requests.get(
            base_url.rstrip("/") + f"/api/now/table/{table}",
            headers={
                "Accept": "application/json",
                "User-Agent": "ATPCO-Weekend-Timeline-Configurator/0.40.5",
                header_name: key,
            },
            params={
                "sysparm_limit": "1",
                "sysparm_no_count": "true",
                "sysparm_fields": fields,
                "sysparm_display_value": "all",
                "sysparm_exclude_reference_link": "true",
            },
            timeout=30,
            verify=True,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        return {"status": 0, "count": 0, "detail": type(exc).__name__}

    count = 0
    field_names: set[str] = set()
    if response.status_code == 200:
        try:
            rows = response.json().get("result") or []
            count = len(rows)
            if rows:
                field_names = set(rows[0])
        except ValueError:
            return {"status": 200, "count": 0, "detail": "unreadable_json", "fields": []}
    return {
        "status": response.status_code,
        "count": count,
        "detail": "" if response.status_code == 200 else f"http_{response.status_code}",
        "fields": sorted(field_names),
    }


def diagnose(base_url: str, header_name: str, key: str) -> dict:
    tables = {table: request_table(base_url, header_name, key, table, fields) for table, fields in PROBES}
    statuses = [item["status"] for item in tables.values()]
    release_ready = all(tables[name]["status"] == 200 for name in ("rm_release", "change_request"))
    relationship_visible = (
        tables["change_request"]["count"] == 0
        or "u_confirmed_release" in set(tables["change_request"].get("fields") or [])
    )
    if statuses and all(status == 401 for status in statuses):
        overall = "auth_failed"
    elif release_ready and relationship_visible:
        overall = "ready"
    elif any(status == 403 for status in statuses) or (release_ready and not relationship_visible):
        overall = "access_limited"
    elif any(status == 0 for status in statuses):
        overall = "unreachable"
    else:
        overall = "error"
    return {
        "status": overall,
        "tables": tables,
        "capabilities": {
            "releaseMode": release_ready and relationship_visible,
            "relationshipFieldVisible": relationship_visible,
        },
    }


def replace_env_values(env_path: Path, values: dict[str, str]) -> None:
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    remaining = dict(values)
    output: list[str] = []
    for line in lines:
        if "=" in line and not line.lstrip().startswith("#"):
            name = line.split("=", 1)[0].strip()
            if name in remaining:
                output.append(f"{name}={remaining.pop(name)}")
                continue
        output.append(line)
    if remaining:
        if output and output[-1].strip():
            output.append("")
        output.extend(f"{key}={value}" for key, value in remaining.items())
    env_path.write_text("\n".join(output) + "\n", encoding="utf-8")


def load_current_key(base: Path, values: dict[str, str]) -> str:
    plain = str(values.get("SNOW_API_KEY") or "").strip()
    if plain:
        return plain
    provider = str(values.get("SNOW_SECRET_PROVIDER") or "dpapi").lower()
    if provider not in {"dpapi", "windows_dpapi"} or not WindowsDpapiSecretStore.supported():
        return ""
    candidate = Path(str(values.get("SNOW_SECRET_FILE") or "data/servicenow_key.dpapi"))
    path = candidate if candidate.is_absolute() else base / candidate
    try:
        return WindowsDpapiSecretStore(path).load()
    except SecretStoreError:
        return ""


def save_key(base: Path, env_path: Path, key: str) -> None:
    if not WindowsDpapiSecretStore.supported():
        raise SecretStoreError(
            "This production desktop package expects Windows DPAPI. Use the SNOW_API_KEY environment variable only in a managed service deployment."
        )
    key_path = base / "data" / "servicenow_key.dpapi"
    WindowsDpapiSecretStore(key_path).save(key)
    replace_env_values(
        env_path,
        {
            "SNOW_API_KEY": "",
            "SNOW_SECRET_PROVIDER": "dpapi",
            "SNOW_SECRET_FILE": "data/servicenow_key.dpapi",
        },
    )


def print_diagnostic(environment: str, base_url: str, result: dict) -> None:
    print("\nServiceNow connection result")
    print("----------------------------")
    print(f"Environment: {environment.upper()}")
    print(f"Instance:    {base_url}")
    for table, _ in PROBES:
        item = result["tables"][table]
        status = item["status"] if item["status"] else "network error"
        print(f"{table:16} HTTP {status}  readable sample rows: {item['count']}")
    if result["status"] == "ready":
        print("Status: READY for Production On-Cycle release lookup.")
    elif result["status"] == "auth_failed":
        print("Status: AUTH FAILED - this key is not accepted by the selected instance.")
    elif result["status"] == "access_limited":
        print("Status: ACCESS LIMITED - authentication succeeded, but rm_release, change_request, or u_confirmed_release is not readable.")
    elif result["status"] == "unreachable":
        print("Status: UNREACHABLE - check VPN/network access and the instance URL.")
    else:
        print("Status: NOT READY - review the table results above.")


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure ServiceNow for Weekend Timeline V40.5")
    parser.add_argument("--base", default=str(BASE))
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--non-interactive", action="store_true")
    args = parser.parse_args()

    base = Path(args.base).resolve()
    env_path = base / ".env"
    example = base / ".env.example"
    if not env_path.exists():
        env_path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")

    values = {key: str(value or "") for key, value in dotenv_values(env_path).items()}
    current_url = str(values.get("SNOW_BASE_URL") or PRODUCTION_BASE_URL).rstrip("/")
    current_environment = str(values.get("SNOW_ENVIRONMENT") or infer_snow_environment(current_url) or "production")
    header_name = str(values.get("SNOW_AUTH_HEADER") or "x-sn-apikey")
    current_key = load_current_key(base, values)

    if current_url and current_key:
        try:
            current_key = validate_key(current_key)
            current_result = diagnose(current_url, header_name, current_key)
            print_diagnostic(current_environment, current_url, current_result)
            if current_result["status"] == "ready" and not args.force:
                # Migrate a legacy plaintext .env key into DPAPI automatically on Windows.
                if str(values.get("SNOW_API_KEY") or "").strip() and WindowsDpapiSecretStore.supported():
                    save_key(base, env_path, current_key)
                    print("Migrated the plaintext ServiceNow key into Windows DPAPI and cleared SNOW_API_KEY from .env.")
                return 0
            if args.check_only:
                return 0 if current_result["status"] == "ready" else 2
        except Exception as exc:
            print(f"Current configuration could not be validated: {exc}")
    elif args.check_only:
        print("ServiceNow is not configured.")
        return 2

    if args.non_interactive:
        return 2

    environment, base_url = choose_environment(current_environment, current_url)
    print(f"\nSelected {environment.upper()}: {base_url}")
    print("Enter the read-only API key approved for this exact ServiceNow instance.")
    print("The key is encrypted with Windows DPAPI and is not written to .env.")
    raw_key = getpass.getpass("API key: ")
    if not raw_key.strip():
        replace_env_values(
            env_path,
            {
                "SNOW_ENVIRONMENT": environment,
                "SNOW_BASE_URL": base_url,
                "DEFAULT_SOURCE_MODE": "release",
            },
        )
        print("Environment saved without a key. Live ServiceNow pulls remain unavailable.")
        return 2

    try:
        key = validate_key(raw_key)
        result = diagnose(base_url, header_name, key)
        print_diagnostic(environment, base_url, result)
        replace_env_values(
            env_path,
            {
                "SNOW_ENVIRONMENT": environment,
                "SNOW_BASE_URL": base_url,
                "DEFAULT_SOURCE_MODE": "release",
            },
        )
        if result["status"] != "ready":
            print("The key was not stored because the Production release workflow is not fully readable.")
            return 2
        save_key(base, env_path, key)
        print("Configuration saved securely with Windows DPAPI.")
        return 0
    except Exception as exc:
        print(f"Configuration failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
