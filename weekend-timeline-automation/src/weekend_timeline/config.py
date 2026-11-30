from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

from .secret_store import SecretStoreError, resolve_secret


PRODUCTION_BASE_URL = "https://atpco.service-now.com"
DEVELOPMENT_BASE_URL = "https://atpcodev.service-now.com"
APPROVED_SERVICENOW_HOSTS = {
    "atpco.service-now.com",
    "atpcodev.service-now.com",
}


def infer_snow_environment(base_url: str, configured: str = "") -> str:
    """Return a stable environment identifier without trusting a UI label."""
    configured_value = configured.strip().lower()
    if configured_value in {"prod", "production"}:
        return "production"
    if configured_value in {"dev", "development"}:
        return "development"
    hostname = (urlparse(base_url).hostname or "").lower()
    if hostname == "atpco.service-now.com":
        return "production"
    if hostname == "atpcodev.service-now.com":
        return "development"
    return configured_value or "custom"


def environment_label(environment: str) -> str:
    return {
        "production": "PROD",
        "development": "DEV",
        "custom": "CUSTOM",
    }.get(environment.lower(), environment.upper() or "CUSTOM")


def _validate_servicenow_url(url: str, *, allow_custom_host: bool) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host or parsed.path not in {"", "/"}:
        raise ValueError("SNOW_BASE_URL must be an HTTPS ServiceNow instance base URL without a path.")
    if not allow_custom_host and host not in APPROVED_SERVICENOW_HOSTS:
        raise ValueError(
            f"ServiceNow host {host!r} is not approved. Use the ATPCO Production or Development instance."
        )
    return url.rstrip("/")


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    snow_environment: str
    snow_base_url: str
    snow_auth_header: str
    snow_api_key: str = field(repr=False)
    snow_secret_provider: str
    snow_secret_location: str
    snow_timeout_seconds: int
    snow_page_size: int
    snow_max_pages: int
    snow_display_value: str
    snow_exclude_reference_link: bool
    snow_verify_tls: bool
    snow_user_agent: str
    allow_custom_servicenow_host: bool
    release_ticket_required: bool
    strict_on_cycle_release: bool
    allow_week_window_fallback: bool
    release_mapping_file: Path
    freeze_policy_file: Path
    retention_policy_file: Path
    default_profile: str
    default_output_mode: str
    default_source_mode: str
    default_weekend_date: str
    default_timezone: str
    recent_release_limit: int
    week_pull_cat_item_sys_id: str
    week_pull_parent_date_fields: tuple[str, ...]
    week_pull_task_date_fields: tuple[str, ...]
    week_pull_change_date_fields: tuple[str, ...]
    week_pull_parent_limit: int
    week_pull_task_limit: int
    week_pull_change_limit: int
    week_pull_child_limit: int
    week_pull_variable_limit: int
    week_pull_attachment_limit: int
    week_pull_fetch_change_requests: bool
    week_pull_fetch_variables: bool
    week_pull_fetch_child_tasks: bool
    week_pull_fetch_attachments: bool
    week_pull_include_saturday_late: bool
    week_pull_task_keywords: tuple[str, ...]
    week_pull_task_query_mode: str
    week_pull_task_text_fields: tuple[str, ...]
    week_pull_keyword_chunk_size: int
    database_path: Path
    artifact_backend: str
    archive_root: Path
    runs_root: Path
    latest_root: Path
    auth_mode: str
    app_user: str
    app_role: str
    allow_client_identity_headers: bool
    trusted_hosts: tuple[str, ...]
    allowed_origins: tuple[str, ...]
    max_request_bytes: int
    max_upload_bytes: int
    rate_limit_per_minute: int
    rate_limit_sensitive_per_minute: int
    security_log_path: Path
    application_log_path: Path
    web_host: str
    web_port: int
    web_auto_open: bool
    auto_refresh_seconds: int

    @property
    def snow_configured(self) -> bool:
        return bool(self.snow_base_url and self.snow_api_key)

    @property
    def snow_environment_label(self) -> str:
        return environment_label(self.snow_environment)

    @property
    def snow_hostname(self) -> str:
        return urlparse(self.snow_base_url).hostname or self.snow_base_url

    @property
    def loopback_only(self) -> bool:
        return self.web_host in {"127.0.0.1", "localhost", "::1"}


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _csv_tuple(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(",") if part.strip())


def load_settings(base_dir: Path | None = None) -> Settings:
    base = (base_dir or Path(__file__).resolve().parents[2]).resolve()
    load_dotenv(base / ".env", override=True)

    def env(name: str, default: str = "") -> str:
        return os.getenv(name, default).strip()

    def path_env(name: str, default: str) -> Path:
        candidate = Path(env(name, default))
        return candidate if candidate.is_absolute() else base / candidate

    configured_environment = env("SNOW_ENVIRONMENT", "production")
    requested_base_url = env("SNOW_BASE_URL")
    if not requested_base_url:
        requested_base_url = (
            PRODUCTION_BASE_URL
            if configured_environment.lower() in {"prod", "production"}
            else DEVELOPMENT_BASE_URL
        )
    allow_custom_host = _as_bool(env("ALLOW_CUSTOM_SERVICENOW_HOST", "false"))
    requested_base_url = _validate_servicenow_url(
        requested_base_url,
        allow_custom_host=allow_custom_host,
    )
    resolved_environment = infer_snow_environment(requested_base_url, configured_environment)

    secret_provider = env("SNOW_SECRET_PROVIDER", "dpapi")
    secret_file = env("SNOW_SECRET_FILE", "data/servicenow_key.dpapi")
    try:
        snow_api_key, secret_location = resolve_secret(
            base_dir=base,
            provider=secret_provider,
            file_path=secret_file,
            environment_value=env("SNOW_API_KEY"),
        )
    except SecretStoreError as exc:
        raise ValueError(f"ServiceNow secret configuration is invalid: {exc}") from exc

    default_keywords = (
        "DB2P,DBAPC,APL.PROD.OVERLIB,APL.RTST,APL.UTST,APL.GTST,WEB_IND,PRIQTY,SECQTY,"
        "CAT_003_SEASNLT,QRY_MKT_CTRIA,PARGRP,GFSGRP,Architect User Help,Architect Tool,"
        "Mode2,Mode1,DDS AFT,Distribution Processing-GFS,Control-M,Control M,MFT,Messaging,"
        "Grid Rebooter,EKS,IPL MV,Shutdown MVS,Shared ZFS,COBOL,TRANLIB,All Adds,Saturday outage"
    )

    web_host = env("WEB_HOST", "127.0.0.1")
    auth_mode = env("AUTH_MODE", "local").lower()
    if auth_mode == "local" and web_host not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError(
            "AUTH_MODE=local may bind only to a loopback address. Configure company SSO before network hosting."
        )
    snow_verify_tls = _as_bool(env("SNOW_VERIFY_TLS", "true"), True)
    if resolved_environment == "production" and not snow_verify_tls:
        raise ValueError("TLS certificate verification cannot be disabled for Production ServiceNow.")

    return Settings(
        base_dir=base,
        snow_environment=resolved_environment,
        snow_base_url=requested_base_url,
        snow_auth_header=env("SNOW_AUTH_HEADER", "x-sn-apikey"),
        snow_api_key=snow_api_key,
        snow_secret_provider=secret_location.provider,
        snow_secret_location=str(secret_location.path or ""),
        snow_timeout_seconds=max(5, int(env("SNOW_TIMEOUT_SECONDS", "45"))),
        snow_page_size=max(1, min(500, int(env("SNOW_PAGE_SIZE", "100")))),
        snow_max_pages=max(1, min(50, int(env("SNOW_MAX_PAGES", "10")))),
        snow_display_value=env("SNOW_DISPLAY_VALUE", "all"),
        snow_exclude_reference_link=_as_bool(env("SNOW_EXCLUDE_REFERENCE_LINK", "false")),
        snow_verify_tls=snow_verify_tls,
        snow_user_agent=env("SNOW_USER_AGENT", "ATPCO-Weekend-Timeline/0.40.5"),
        allow_custom_servicenow_host=allow_custom_host,
        release_ticket_required=_as_bool(env("RELEASE_TICKET_REQUIRED", "true"), True),
        strict_on_cycle_release=_as_bool(env("STRICT_ON_CYCLE_RELEASE", "true"), True),
        allow_week_window_fallback=_as_bool(env("ALLOW_WEEK_WINDOW_FALLBACK", "false")),
        release_mapping_file=path_env("RELEASE_MAPPING_FILE", "config/release_mapping.json"),
        freeze_policy_file=path_env("FREEZE_POLICY_FILE", "config/freeze_policy.json"),
        retention_policy_file=path_env("RETENTION_POLICY_FILE", "config/retention_policy.json"),
        default_profile=env("DEFAULT_WEEKEND_PROFILE", "auto"),
        default_output_mode=env("DEFAULT_OUTPUT_MODE", "final"),
        default_source_mode=env("DEFAULT_SOURCE_MODE", "release"),
        default_weekend_date=env("DEFAULT_WEEKEND_DATE", "2025-09-06"),
        default_timezone=env("DEFAULT_TIMEZONE", "America/New_York"),
        recent_release_limit=max(1, min(500, int(env("RECENT_RELEASE_LIMIT", "100")))),
        week_pull_cat_item_sys_id=env("WEEK_PULL_CAT_ITEM_SYS_ID", "a3238ba21bff7700c3ae206ebd4bcbef"),
        week_pull_parent_date_fields=_csv_tuple(env("WEEK_PULL_PARENT_DATE_FIELDS", "opened_at,sys_created_on")),
        week_pull_task_date_fields=_csv_tuple(env("WEEK_PULL_TASK_DATE_FIELDS", "opened_at,sys_created_on")),
        week_pull_change_date_fields=_csv_tuple(env("WEEK_PULL_CHANGE_DATE_FIELDS", "opened_at,sys_created_on")),
        week_pull_parent_limit=max(1, int(env("WEEK_PULL_PARENT_LIMIT", "250"))),
        week_pull_task_limit=max(1, int(env("WEEK_PULL_TASK_LIMIT", "750"))),
        week_pull_change_limit=max(1, int(env("WEEK_PULL_CHANGE_LIMIT", "250"))),
        week_pull_child_limit=max(1, int(env("WEEK_PULL_CHILD_LIMIT", "50"))),
        week_pull_variable_limit=max(1, int(env("WEEK_PULL_VARIABLE_LIMIT", "150"))),
        week_pull_attachment_limit=max(1, int(env("WEEK_PULL_ATTACHMENT_LIMIT", "50"))),
        week_pull_fetch_change_requests=_as_bool(env("WEEK_PULL_FETCH_CHANGE_REQUESTS", "true"), True),
        week_pull_fetch_variables=_as_bool(env("WEEK_PULL_FETCH_VARIABLES", "true"), True),
        week_pull_fetch_child_tasks=_as_bool(env("WEEK_PULL_FETCH_CHILD_TASKS", "true"), True),
        week_pull_fetch_attachments=_as_bool(env("WEEK_PULL_FETCH_ATTACHMENTS", "true"), True),
        week_pull_include_saturday_late=_as_bool(env("WEEK_PULL_INCLUDE_SATURDAY_LATE", "false")),
        week_pull_task_keywords=_csv_tuple(env("WEEK_PULL_TASK_KEYWORDS", default_keywords)),
        week_pull_task_query_mode=env("WEEK_PULL_TASK_QUERY_MODE", "relevance_keywords").lower(),
        week_pull_task_text_fields=_csv_tuple(env("WEEK_PULL_TASK_TEXT_FIELDS", "short_description,description")),
        week_pull_keyword_chunk_size=max(1, int(env("WEEK_PULL_KEYWORD_CHUNK_SIZE", "8"))),
        database_path=path_env("DATABASE_PATH", "data/weekend_timeline.sqlite3"),
        artifact_backend=env("ARTIFACT_BACKEND", "local"),
        archive_root=path_env("ARCHIVE_ROOT", "archive"),
        runs_root=path_env("RUNS_ROOT", "runs"),
        latest_root=path_env("LATEST_ROOT", "latest"),
        auth_mode=auth_mode,
        app_user=env("APP_USER", "Timeline Reviewer"),
        app_role=env("APP_ROLE", "finalizer").lower(),
        allow_client_identity_headers=_as_bool(env("ALLOW_CLIENT_IDENTITY_HEADERS", "false")),
        trusted_hosts=_csv_tuple(env("TRUSTED_HOSTS", "127.0.0.1,localhost")),
        allowed_origins=_csv_tuple(env("ALLOWED_ORIGINS", "http://127.0.0.1,http://localhost")),
        max_request_bytes=max(1024, int(env("MAX_REQUEST_BYTES", "1048576"))),
        max_upload_bytes=max(1024, int(env("MAX_UPLOAD_BYTES", "26214400"))),
        rate_limit_per_minute=max(30, int(env("RATE_LIMIT_PER_MINUTE", "240"))),
        rate_limit_sensitive_per_minute=max(5, int(env("RATE_LIMIT_SENSITIVE_PER_MINUTE", "30"))),
        security_log_path=path_env("SECURITY_LOG_PATH", "logs/security_events.jsonl"),
        application_log_path=path_env("APPLICATION_LOG_PATH", "logs/application.log"),
        web_host=web_host,
        web_port=int(env("WEB_PORT", "8000")),
        web_auto_open=_as_bool(env("WEB_AUTO_OPEN", "true"), True),
        auto_refresh_seconds=max(60, int(env("AUTO_REFRESH_SECONDS", "300"))),
    )


def load_json_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)
