from __future__ import annotations

import time
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any

import requests

from .config import Settings, load_json_config
from .models import ChangeRecord, RecentReleaseInspection, ReleaseRecord
from .utils import first_nonempty, flatten_servicenow_record, normalize_release_number


class ServiceNowError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, technical: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.technical = technical


@dataclass
class QueryAudit:
    label: str
    table: str
    query: str
    status_code: int
    records: int
    elapsed_ms: int

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


class ServiceNowClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.mapping = load_json_config(settings.release_mapping_file)
        self.session = requests.Session()
        self.session.headers.update({
            "Accept": "application/json",
            "User-Agent": settings.snow_user_agent,
            "Cache-Control": "no-store",
        })
        self.audit: list[QueryAudit] = []

    @property
    def headers(self) -> dict[str, str]:
        return {
            self.settings.snow_auth_header: self.settings.snow_api_key,
            "X-Request-ID": secrets.token_hex(12),
        }

    def _friendly_error(self, response: requests.Response, table: str) -> ServiceNowError:
        status = response.status_code
        environment = self.settings.snow_environment_label
        if status == 401:
            return ServiceNowError(
                f"{environment} ServiceNow rejected the configured API key. Run CONFIGURE_V40_5.bat and select the correct environment.",
                status_code=status,
                technical=response.text[:1000],
            )
        if status == 403:
            return ServiceNowError(
                f"{environment} ServiceNow authenticated, but the API user cannot read {table}.",
                status_code=status,
                technical=response.text[:1000],
            )
        if status == 404:
            return ServiceNowError(
                f"{environment} ServiceNow could not find the configured {table} endpoint.",
                status_code=status,
                technical=response.text[:1000],
            )
        return ServiceNowError(
            f"{environment} ServiceNow returned HTTP {status} while reading {table}.",
            status_code=status,
            technical=response.text[:1000],
        )

    def query_table(
        self,
        table: str,
        query: str,
        *,
        fields: list[str] | None = None,
        label: str = "query",
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        if not self.settings.snow_configured:
            raise ServiceNowError(
                f"{self.settings.snow_environment_label} ServiceNow is not configured. Run CONFIGURE_V40_5.bat first."
            )
        url = f"{self.settings.snow_base_url}/api/now/table/{table}"
        page_size = min(limit or self.settings.snow_page_size, self.settings.snow_page_size)
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(self.settings.snow_max_pages):
            params: dict[str, str] = {
                "sysparm_query": query,
                "sysparm_limit": str(page_size),
                "sysparm_offset": str(page * page_size),
                "sysparm_display_value": self.settings.snow_display_value,
                "sysparm_exclude_reference_link": str(self.settings.snow_exclude_reference_link).lower(),
                "sysparm_no_count": "true",
            }
            if fields:
                params["sysparm_fields"] = ",".join(dict.fromkeys(fields))
            started = time.perf_counter()
            response: requests.Response | None = None
            for attempt in range(3):
                try:
                    response = self.session.get(
                        url,
                        headers=self.headers,
                        params=params,
                        timeout=self.settings.snow_timeout_seconds,
                        verify=self.settings.snow_verify_tls,
                        allow_redirects=False,
                    )
                    if response.status_code >= 500 and attempt < 2:
                        time.sleep(0.6 * (attempt + 1))
                        continue
                    break
                except requests.RequestException as exc:
                    if attempt == 2:
                        raise ServiceNowError(
                            f"{self.settings.snow_environment_label} ServiceNow could not be reached. Check the network connection and try again.",
                            technical=str(exc),
                        ) from exc
                    time.sleep(0.6 * (attempt + 1))
            assert response is not None
            elapsed = int((time.perf_counter() - started) * 1000)
            if 300 <= response.status_code < 400:
                self.audit.append(QueryAudit(label, table, query, response.status_code, 0, elapsed))
                raise ServiceNowError(
                    f"{self.settings.snow_environment_label} ServiceNow unexpectedly redirected the API request. The credential was not forwarded.",
                    status_code=response.status_code,
                    technical="ServiceNow API redirect blocked",
                )
            if response.status_code != 200:
                self.audit.append(QueryAudit(label, table, query, response.status_code, 0, elapsed))
                raise self._friendly_error(response, table)
            try:
                payload = response.json()
            except ValueError as exc:
                raise ServiceNowError(
                    "ServiceNow returned an unreadable response.",
                    status_code=response.status_code,
                    technical=response.text[:1000],
                ) from exc
            page_rows = payload.get("result") or []
            self.audit.append(QueryAudit(label, table, query, response.status_code, len(page_rows), elapsed))
            for raw in page_rows:
                flat = flatten_servicenow_record(raw)
                key = str(flat.get("sys_id") or flat.get("number") or raw)
                if key not in seen:
                    seen.add(key)
                    results.append(flat)
                    if limit and len(results) >= limit:
                        return results
            if len(page_rows) < page_size:
                break
        return results

    def _probe_table(self, table: str) -> dict[str, Any]:
        if not self.settings.snow_configured:
            return {"table": table, "status": "not_configured", "httpStatus": None, "readable": False, "records": 0}
        try:
            rows = self.query_table(
                table,
                "ORDERBYDESCsys_updated_on",
                fields=["sys_id"],
                label=f"access_probe_{table}",
                limit=1,
            )
            return {"table": table, "status": "readable", "httpStatus": 200, "readable": True, "records": len(rows)}
        except ServiceNowError as exc:
            if exc.status_code == 401:
                status = "auth_failed"
            elif exc.status_code == 403:
                status = "access_denied"
            elif exc.status_code == 404:
                status = "endpoint_missing"
            else:
                status = "unreachable"
            return {
                "table": table,
                "status": status,
                "httpStatus": exc.status_code,
                "readable": False,
                "records": 0,
                "message": str(exc),
            }

    def diagnose_access(self) -> dict[str, Any]:
        probes = [
            self._probe_table("rm_release"),
            self._probe_table("change_request"),
            self._probe_table("sc_req_item"),
            self._probe_table("sc_task"),
        ]
        by_table = {item["table"]: item for item in probes}
        recent_release_ready = by_table["rm_release"]["readable"]
        release_ready = recent_release_ready and by_table["change_request"]["readable"]
        weekly_ready = by_table["sc_req_item"]["readable"] and by_table["sc_task"]["readable"]
        # Recent-release mode queries rm_release directly and does not depend on
        # browser favorites, dashboard URLs, or report_view permissions.
        if not self.settings.snow_configured:
            overall = "not_configured"
        elif all(item["status"] == "auth_failed" for item in probes):
            overall = "auth_failed"
        elif any(item["status"] == "unreachable" for item in probes):
            overall = "unreachable"
        elif recent_release_ready or release_ready or weekly_ready:
            overall = "ready"
        else:
            overall = "access_limited"
        return {
            "status": overall,
            "environment": self.settings.snow_environment,
            "environmentLabel": self.settings.snow_environment_label,
            "instance": self.settings.snow_base_url,
            "hostname": self.settings.snow_hostname,
            "keyConfigured": bool(self.settings.snow_api_key),
            "tables": by_table,
            "capabilities": {
                "recentReleaseMode": recent_release_ready,
                "releaseMode": release_ready,
                "historicalWeekMode": weekly_ready,
            },
        }

    def test_authentication(self) -> dict[str, Any]:
        diagnostic = self.diagnose_access()
        if diagnostic["status"] == "auth_failed":
            raise ServiceNowError(
                f"{self.settings.snow_environment_label} ServiceNow rejected the configured API key. Run CONFIGURE_V40_5.bat.",
                status_code=401,
            )
        if diagnostic["status"] == "unreachable":
            raise ServiceNowError(
                f"{self.settings.snow_environment_label} ServiceNow could not be reached."
            )
        return diagnostic

    def inspect_week(self, weekend_date: str, *, include_saturday_late: bool | None = None):
        from .weekly_source import WeeklySourcePuller
        return WeeklySourcePuller(self, self.settings).pull(
            weekend_date,
            include_saturday_late=include_saturday_late,
        )







    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        text = str(value or "").strip()
        if not text:
            return None
        candidates = [
            text,
            text.replace("Z", "+00:00"),
        ]
        for candidate in candidates:
            try:
                return datetime.fromisoformat(candidate)
            except ValueError:
                pass
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%m/%d/%Y %I:%M:%S %p",
            "%m/%d/%Y %I:%M %p",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%Y-%m-%d",
        ):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None

    def _recent_release_boundary(self, *, now: datetime | None = None) -> datetime:
        timezone_name = self.settings.default_timezone or "America/New_York"
        timezone = ZoneInfo(timezone_name)
        current = now or datetime.now(timezone)
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone)
        else:
            current = current.astimezone(timezone)
        start_of_this_week = (current - timedelta(days=current.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        return start_of_this_week - timedelta(days=7)

    @staticmethod
    def _normalize_cycle(value: str) -> str:
        return str(value or "").lower().replace("_", " ").replace("-", " ").strip()

    def _infer_release_cycle(self, raw_release: dict[str, Any], current: str = "") -> str:
        if str(current or "").strip():
            return str(current).strip()
        text = " ".join(
            str(raw_release.get(field) or "")
            for field in ("short_description", "description", "name", "title")
        ).lower()
        if "off-cycle" in text or "off cycle" in text or "offcycle" in text:
            return "Off-cycle"
        if "on-cycle" in text or "on cycle" in text or "oncycle" in text:
            return "On-cycle"
        return ""

    def list_recent_releases(
        self,
        *,
        cycle: str = "all",
        limit: int | None = None,
        now: datetime | None = None,
    ) -> RecentReleaseInspection:
        """Return release records on or after the beginning of last week.

        This intentionally queries ``rm_release`` directly. It does not depend on the
        ServiceNow FSR dashboard, report_view ACLs, a personal browser favorite, or a
        copied list URL.
        """
        release_table = self.mapping.get("release_table", "rm_release")
        number_field = self.mapping.get("release_number_field", "number")
        requested_limit = max(1, min(limit or self.settings.recent_release_limit, 500))
        cycle_filter = self._normalize_cycle(cycle or "all")
        if cycle_filter not in {"all", "on cycle", "off cycle"}:
            raise ServiceNowError("Choose All releases, On-cycle, or Off-cycle.")

        sample_rows = self.query_table(
            release_table,
            f"{number_field}STARTSWITHRLSE^ORDERBYDESCsys_updated_on",
            label="recent_release_field_probe",
            limit=1,
        )
        candidates = list(self.mapping.get("release_start_fields", [])) or [
            "planned_start_date",
            "start_date",
            "planned_start",
            "u_planned_start",
        ]
        start_field = ""
        if sample_rows:
            sample = sample_rows[0]
            for field in candidates:
                if field in sample and str(sample.get(field) or "").strip():
                    start_field = field
                    break
            if not start_field:
                for field in candidates:
                    if field in sample:
                        start_field = field
                        break
        start_field = start_field or candidates[0]

        boundary = self._recent_release_boundary(now=now)
        boundary_text = boundary.strftime("%Y-%m-%d %H:%M:%S")
        query = f"{start_field}RELATIVEGE@week@ago@1^{number_field}STARTSWITHRLSE^ORDERBY{start_field}"
        rows = self.query_table(
            release_table,
            query,
            label="recent_releases_on_or_after_last_week",
            limit=requested_limit,
        )

        on_cycle_values = {
            self._normalize_cycle(value) for value in self.mapping.get("on_cycle_values", [])
        }
        off_cycle_values = {
            self._normalize_cycle(value) for value in self.mapping.get("off_cycle_values", [])
        }
        releases: list[ReleaseRecord] = []
        warnings: list[str] = []
        for row in rows:
            release = self._release_from_row(row)
            parsed = self._parse_datetime(release.planned_start)
            if parsed is None:
                warnings.append(
                    f"{release.number or 'A release record'} was skipped because its planned start could not be read."
                )
                continue
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=boundary.tzinfo)
            else:
                parsed = parsed.astimezone(boundary.tzinfo)
            if parsed < boundary:
                continue
            normalized_cycle = self._normalize_cycle(release.cycle_type)
            if cycle_filter == "on cycle" and normalized_cycle not in on_cycle_values:
                continue
            if cycle_filter == "off cycle" and normalized_cycle not in off_cycle_values:
                continue
            release.raw = dict(release.raw or {})
            release.raw.update({
                "source_mode": "recent_releases",
                "selection_method": "direct_rm_release_date_window",
                "recent_release_start_field": start_field,
                "recent_release_window_start": boundary.isoformat(),
            })
            releases.append(release)

        def release_sort_key(item: ReleaseRecord) -> float:
            parsed = self._parse_datetime(item.planned_start)
            if parsed is None:
                return float("inf")
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=boundary.tzinfo)
            return parsed.timestamp()

        releases.sort(key=release_sort_key)
        if len(rows) >= requested_limit:
            warnings.append(
                f"At least {len(rows)} release records matched. Increase RECENT_RELEASE_LIMIT if the DEV list is intentionally larger."
            )
        return RecentReleaseInspection(
            window_start=boundary.isoformat(),
            window_label="Releases on and after last week",
            start_field=start_field,
            encoded_query=query,
            cycle_filter=cycle_filter.replace(" ", "_"),
            releases=releases,
            warnings=list(dict.fromkeys(warnings)),
        )

    @staticmethod
    def _machine_value(row: dict[str, Any], fields: list[str]) -> Any:
        """Prefer raw ServiceNow values for machine parsing.

        ``sysparm_display_value=all`` returns both display and database values.
        Display values are user-locale dependent and may contain 12-hour time,
        localized dates, or timezone labels. Machine-critical fields such as
        planned dates should use the stable database value whenever available.
        """
        raw_values = row.get("__raw_values") or {}
        if not isinstance(raw_values, dict):
            raw_values = {}
        raw = first_nonempty(raw_values, fields)
        return raw if raw not in (None, "", [], {}) else first_nonempty(row, fields)

    def _machine_datetime(self, row: dict[str, Any], fields: list[str]) -> str:
        """Convert database UTC values once, preserving original API evidence.

        Display fallbacks can carry EDT/EST or a numeric offset. Never strip an
        offset and reinterpret it as local time. Invalid source values remain
        visible so the release inspection can report its actionable error.
        """
        from .freeze import parse_servicenow_datetime

        raw_values = row.get("__raw_values") or {}
        raw = first_nonempty(raw_values, fields) if isinstance(raw_values, dict) else ""
        value = raw if raw not in (None, "", [], {}) else first_nonempty(row, fields)
        text = str(value or "").strip()
        if not text:
            return ""
        try:
            return parse_servicenow_datetime(
                text,
                self.settings.default_timezone or "America/New_York",
                naive_timezone="UTC" if raw not in (None, "", [], {}) else None,
            ).isoformat(timespec="seconds")
        except ValueError:
            return text

    def _release_from_row(self, raw_release: dict[str, Any]) -> ReleaseRecord:
        number_field = self.mapping["release_number_field"]
        cycle = str(first_nonempty(raw_release, self.mapping.get("release_type_fields", []))).strip()
        cycle = self._infer_release_cycle(raw_release, cycle)
        start_fields = list(self.mapping.get("release_start_fields", []))
        end_fields = list(self.mapping.get("release_end_fields", []))
        start = self._machine_datetime(raw_release, start_fields)
        end = self._machine_datetime(raw_release, end_fields)
        state = str(first_nonempty(raw_release, self.mapping.get("release_state_fields", []))).strip()
        expected_raw = first_nonempty(raw_release, self.mapping.get("release_expected_count_fields", []))
        try:
            expected_count = int(str(expected_raw)) if str(expected_raw).strip() else None
        except ValueError:
            expected_count = None
        return ReleaseRecord(
            number=str(raw_release.get(number_field) or raw_release.get("number") or "").strip(),
            sys_id=str(raw_release.get("sys_id") or ""),
            cycle_type=cycle,
            state=state,
            planned_start=start,
            planned_end=end,
            expected_change_count=expected_count,
            sys_updated_on=str(raw_release.get("sys_updated_on") or ""),
            sys_mod_count=str(raw_release.get("sys_mod_count") or ""),
            raw=raw_release,
        )

    def list_releases(self, *, limit: int = 30, on_cycle_only: bool = True) -> list[dict[str, Any]]:
        """List recent releases for the production picker.

        The picker uses the same planned-start window as the recent-release
        diagnostic so a large number of Off-Cycle records cannot crowd valid
        Saturday On-Cycle releases out of the result set.
        """
        cycle = "on_cycle" if on_cycle_only else "all"
        inspection = self.list_recent_releases(
            cycle=cycle,
            limit=max(1, min(limit, 100)),
        )
        return [release.to_dict() for release in inspection.releases]

    def inspect_release(self, release_number: str) -> tuple[ReleaseRecord, list[ChangeRecord]]:
        number = normalize_release_number(release_number)
        release_table = self.mapping["release_table"]
        number_field = self.mapping["release_number_field"]
        releases = self.query_table(
            release_table,
            f"{number_field}={number}",
            fields=None,
            label=f"release_lookup_{number}",
            limit=2,
        )
        if not releases:
            raise ServiceNowError(
                f"Release {number} was not found in the {self.settings.snow_environment_label} instance ({self.settings.snow_hostname}). Choose an available Production release or verify the release number and API permissions.",
                status_code=404,
            )
        try:
            release = self._release_from_row(releases[0])
        except Exception as exc:
            raise ServiceNowError(
                f"Release {number} was found, but its fields could not be normalized. "
                f"Run DIAGNOSE_RLSE_V40_5.bat {number} to inspect the Production values.",
                technical=f"{type(exc).__name__}: {exc}",
            ) from exc
        release.number = number
        if not release.sys_id:
            raise ServiceNowError(f"Release {number} does not have a readable sys_id.")
        try:
            changes = self._load_release_changes(release)
        except ServiceNowError:
            raise
        except Exception as exc:
            raise ServiceNowError(
                f"Release {number} was found, but its related Change Requests could not be normalized. "
                f"Run DIAGNOSE_RLSE_V40_5.bat {number} to inspect the relationship and returned fields.",
                technical=f"{type(exc).__name__}: {exc}",
            ) from exc
        return release, changes

    def _load_release_changes(self, release: ReleaseRecord) -> list[ChangeRecord]:
        table = self.mapping["change_table"]
        relationship_field = self.mapping["change_release_field"]
        candidates = self.mapping["change_field_candidates"]
        rows = self.query_table(
            table,
            f"{relationship_field}={release.sys_id}^ORDERBYnumber",
            fields=None,
            label=f"release_changes_{release.number}",
        )
        return [self._change_from_row(row, source_table=table) for row in rows]

    def _change_from_row(self, row: dict[str, Any], *, source_table: str = "change_request") -> ChangeRecord:
        candidates = self.mapping["change_field_candidates"]

        def value(name: str) -> str:
            fields = list(candidates.get(name, []))
            if name in {"planned_start", "planned_end", "readiness_completed_at", "approval_completed_at"}:
                return self._machine_datetime(row, fields)
            return str(first_nonempty(row, fields)).strip()

        normalized = dict(row)
        normalized["source_table"] = source_table
        return ChangeRecord(
            number=str(normalized.get("number") or normalized.get("task_effective_number") or normalized.get("sys_id") or ""),
            sys_id=str(normalized.get("sys_id") or ""),
            short_description=str(normalized.get("short_description") or normalized.get("description") or ""),
            target_ci=value("target_ci"),
            state=str(normalized.get("state") or ""),
            change_type=str(normalized.get("type") or ""),
            subtype=value("subtype"),
            assignment_group=value("assignment_group"),
            planned_start=value("planned_start"),
            planned_end=value("planned_end"),
            implementation_plan=value("implementation_plan"),
            backout_plan=value("backout_plan"),
            test_plan=value("test_plan"),
            dependencies=value("dependencies"),
            approval=value("approval") or str(normalized.get("approval") or ""),
            emergency_justification=value("emergency_justification"),
            director_approval=value("director_approval"),
            rm_approval=value("rm_approval"),
            tier1_confirmation=value("tier1_confirmation"),
            risk_impact=value("risk_impact"),
            sys_updated_on=str(normalized.get("sys_updated_on") or ""),
            sys_mod_count=str(normalized.get("sys_mod_count") or ""),
            requested_by=value("requested_by"),
            assigned_to=value("assigned_to"),
            platform=value("platform"),
            fsr_required=value("fsr_required"),
            environment=value("environment"),
            deployment_instructions=value("deployment_instructions"),
            justification=value("justification"),
            risk=value("risk"),
            impact=value("impact"),
            conflict_status=value("conflict_status"),
            conflict_last_run=value("conflict_last_run"),
            readiness_completed_at=value("readiness_completed_at"),
            approval_completed_at=value("approval_completed_at"),
            raw=normalized,
        )

    def fetch_change_versions(self, sys_ids: list[str]) -> dict[str, dict[str, str]]:
        return self.fetch_record_versions([{"sys_id": sys_id, "source_table": self.mapping["change_table"]} for sys_id in sys_ids])

    def fetch_record_versions(self, records: list[dict[str, str]]) -> dict[str, dict[str, str]]:
        grouped: dict[str, list[str]] = {}
        for record in records:
            table = str(record.get("source_table") or self.mapping["change_table"])
            sys_id = str(record.get("sys_id") or "")
            if sys_id:
                grouped.setdefault(table, []).append(sys_id)
        versions: dict[str, dict[str, str]] = {}
        for table, sys_ids in grouped.items():
            for offset in range(0, len(sys_ids), 20):
                chunk = sys_ids[offset : offset + 20]
                rows = self.query_table(
                    table,
                    "sys_idIN" + ",".join(chunk),
                    fields=["sys_id", "number", "sys_updated_on", "sys_mod_count"],
                    label=f"version_recheck_{table}",
                )
                for row in rows:
                    versions[str(row.get("sys_id"))] = {
                        "number": str(row.get("number") or ""),
                        "sys_updated_on": str(row.get("sys_updated_on") or ""),
                        "sys_mod_count": str(row.get("sys_mod_count") or ""),
                        "source_table": table,
                    }
        return versions
