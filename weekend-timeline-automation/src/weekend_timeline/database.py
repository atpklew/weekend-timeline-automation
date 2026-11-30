from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .utils import iso_now, json_dumps, json_loads


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    release_number TEXT NOT NULL,
    release_sys_id TEXT,
    weekend_date TEXT,
    profile_name TEXT NOT NULL,
    output_mode TEXT NOT NULL,
    status TEXT NOT NULL,
    current_step INTEGER NOT NULL DEFAULT 1,
    release_json TEXT NOT NULL DEFAULT '{}',
    summary_json TEXT NOT NULL DEFAULT '{}',
    source_checked_at TEXT,
    draft_revision INTEGER NOT NULL DEFAULT 0,
    final_artifact_id TEXT,
    supersedes_artifact_id TEXT,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS changes (
    run_id TEXT NOT NULL,
    change_number TEXT NOT NULL,
    sys_id TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    readiness_json TEXT NOT NULL,
    readiness_status TEXT NOT NULL,
    included INTEGER NOT NULL DEFAULT 0,
    reviewer_status TEXT NOT NULL DEFAULT 'pending',
    reviewer_comment TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT,
    reviewed_at TEXT,
    source_updated_at TEXT,
    source_mod_count TEXT,
    mapping_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (run_id, change_number),
    FOREIGN KEY(run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS timeline_rows (
    run_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    row_key TEXT NOT NULL,
    row_id INTEGER NOT NULL,
    row_json TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_refs_json TEXT NOT NULL DEFAULT '[]',
    modified_by TEXT,
    modified_at TEXT,
    PRIMARY KEY (run_id, revision, row_key),
    FOREIGN KEY(run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS issues (
    issue_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    recommended_action TEXT NOT NULL,
    row_key TEXT,
    source_ticket TEXT,
    blocking INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open',
    resolution_type TEXT,
    resolution_comment TEXT,
    resolved_by TEXT,
    resolved_at TEXT,
    FOREIGN KEY(run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS draft_edits (
    edit_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    from_revision INTEGER NOT NULL,
    to_revision INTEGER NOT NULL,
    row_key TEXT NOT NULL,
    field_name TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    reason TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    FOREIGN KEY(run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    release_number TEXT NOT NULL,
    weekend_date TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    artifact_status TEXT NOT NULL,
    revision_number INTEGER NOT NULL,
    source_draft_revision INTEGER NOT NULL DEFAULT 0,
    profile_name TEXT NOT NULL,
    file_name TEXT NOT NULL,
    storage_backend TEXT NOT NULL,
    storage_location TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    file_size INTEGER NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    finalized_by TEXT,
    finalized_at TEXT,
    supersedes_artifact_id TEXT,
    integrity_signature TEXT NOT NULL DEFAULT '',
    integrity_algorithm TEXT NOT NULL DEFAULT 'hmac-sha256',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY(run_id) REFERENCES runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id TEXT PRIMARY KEY,
    run_id TEXT,
    artifact_id TEXT,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifact_downloads (
    download_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL,
    downloaded_by TEXT NOT NULL,
    downloaded_at TEXT NOT NULL,
    client_ip TEXT,
    request_id TEXT,
    FOREIGN KEY(artifact_id) REFERENCES artifacts(artifact_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_runs_release ON runs(release_number, weekend_date);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_changes_status ON changes(run_id, readiness_status);
CREATE INDEX IF NOT EXISTS idx_issues_run ON issues(run_id, revision, severity, status);
CREATE INDEX IF NOT EXISTS idx_artifacts_history ON artifacts(weekend_date, artifact_status, release_number);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            connection.executescript(SCHEMA)
            self._migrate_schema(connection)

    @staticmethod
    def _migrate_schema(connection: sqlite3.Connection) -> None:
        artifact_columns = {row[1] for row in connection.execute("PRAGMA table_info(artifacts)").fetchall()}
        migrations = {
            "source_draft_revision": "ALTER TABLE artifacts ADD COLUMN source_draft_revision INTEGER NOT NULL DEFAULT 0",
            "integrity_signature": "ALTER TABLE artifacts ADD COLUMN integrity_signature TEXT NOT NULL DEFAULT ''",
            "integrity_algorithm": "ALTER TABLE artifacts ADD COLUMN integrity_algorithm TEXT NOT NULL DEFAULT 'hmac-sha256'",
        }
        for column, statement in migrations.items():
            if column not in artifact_columns:
                connection.execute(statement)

        # Older desktop builds could theoretically contain more than one final
        # artifact for a run. Keep the newest as final, preserve older files as
        # superseded audit records, then enforce idempotent finalization.
        duplicate_runs = connection.execute(
            "SELECT run_id FROM artifacts WHERE artifact_status='final' "
            "GROUP BY run_id HAVING COUNT(*) > 1"
        ).fetchall()
        for (run_id,) in duplicate_runs:
            rows = connection.execute(
                "SELECT artifact_id FROM artifacts WHERE run_id=? AND artifact_status='final' "
                "ORDER BY COALESCE(finalized_at, created_at) DESC, revision_number DESC",
                (run_id,),
            ).fetchall()
            for (artifact_id,) in rows[1:]:
                connection.execute(
                    "UPDATE artifacts SET artifact_status='superseded' WHERE artifact_id=?",
                    (artifact_id,),
                )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_artifacts_one_final_per_run "
            "ON artifacts(run_id) WHERE artifact_status='final'"
        )

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        with self.connect() as connection:
            row = connection.execute(sql, params).fetchone()
            return dict(row) if row else None

    def all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self.connect() as connection:
            return [dict(row) for row in connection.execute(sql, params).fetchall()]

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self.connect() as connection:
            connection.execute(sql, params)

    def create_run(
        self,
        *,
        run_id: str,
        release_number: str,
        release_sys_id: str,
        weekend_date: str,
        profile_name: str,
        output_mode: str,
        release_json: dict[str, Any],
        created_by: str,
        supersedes_artifact_id: str | None = None,
    ) -> None:
        now = iso_now()
        self.execute(
            """INSERT INTO runs(
                run_id,release_number,release_sys_id,weekend_date,profile_name,output_mode,
                status,current_step,release_json,summary_json,source_checked_at,draft_revision,
                supersedes_artifact_id,created_by,created_at,updated_at
            ) VALUES(?,?,?,?,?,?,'release_confirmed',2,?,'{}',?,0,?,?,?,?)""",
            (
                run_id,
                release_number,
                release_sys_id,
                weekend_date,
                profile_name,
                output_mode,
                json_dumps(release_json),
                now,
                supersedes_artifact_id,
                created_by,
                now,
                now,
            ),
        )

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM runs WHERE run_id=?", (run_id,))
        if not row:
            return None
        row["release"] = json_loads(row.pop("release_json"), {})
        row["summary"] = json_loads(row.pop("summary_json"), {})
        return row

    def update_run(self, run_id: str, **values: Any) -> None:
        if not values:
            return
        allowed = {
            "status", "current_step", "summary_json", "source_checked_at", "draft_revision",
            "final_artifact_id", "weekend_date", "profile_name", "release_json", "updated_at"
        }
        invalid = set(values) - allowed
        if invalid:
            raise ValueError(f"Unsupported run fields: {sorted(invalid)}")
        values.setdefault("updated_at", iso_now())
        columns = ",".join(f"{column}=?" for column in values)
        self.execute(f"UPDATE runs SET {columns} WHERE run_id=?", tuple(values.values()) + (run_id,))

    def replace_changes(self, run_id: str, rows: list[dict[str, Any]]) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM changes WHERE run_id=?", (run_id,))
            for item in rows:
                connection.execute(
                    """INSERT INTO changes(
                        run_id,change_number,sys_id,snapshot_json,readiness_json,readiness_status,
                        included,reviewer_status,reviewer_comment,reviewed_by,reviewed_at,
                        source_updated_at,source_mod_count,mapping_json
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        run_id,
                        item["change"]["number"],
                        item["change"]["sys_id"],
                        json_dumps(item["change"]),
                        json_dumps(item["readiness"]),
                        item["readiness"]["status"],
                        int(item.get("included", True)),
                        item.get("reviewer_status", "pending"),
                        item.get("reviewer_comment", ""),
                        item.get("reviewed_by"),
                        item.get("reviewed_at"),
                        item["change"].get("sys_updated_on", ""),
                        item["change"].get("sys_mod_count", ""),
                        json_dumps(item.get("mapping", {})),
                    ),
                )

    def list_changes(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.all("SELECT * FROM changes WHERE run_id=? ORDER BY change_number", (run_id,))
        for row in rows:
            row["change"] = json_loads(row.pop("snapshot_json"), {})
            row["readiness"] = json_loads(row.pop("readiness_json"), {})
            row["mapping"] = json_loads(row.pop("mapping_json"), {})
            row["included"] = bool(row["included"])
        return rows

    def update_change_review(
        self,
        run_id: str,
        change_number: str,
        *,
        reviewer_status: str,
        reviewer_comment: str,
        reviewed_by: str,
        included: bool | None = None,
        mapping: dict[str, Any] | None = None,
    ) -> None:
        sets = ["reviewer_status=?", "reviewer_comment=?", "reviewed_by=?", "reviewed_at=?"]
        params: list[Any] = [reviewer_status, reviewer_comment, reviewed_by, iso_now()]
        if included is not None:
            sets.append("included=?")
            params.append(int(included))
        if mapping is not None:
            sets.append("mapping_json=?")
            params.append(json_dumps(mapping))
        params.extend([run_id, change_number])
        self.execute(
            f"UPDATE changes SET {','.join(sets)} WHERE run_id=? AND change_number=?",
            tuple(params),
        )

    def save_revision(self, run_id: str, revision: int, rows: list[dict[str, Any]], issues: list[dict[str, Any]]) -> None:
        with self.transaction() as connection:
            connection.execute("DELETE FROM timeline_rows WHERE run_id=? AND revision=?", (run_id, revision))
            connection.execute("DELETE FROM issues WHERE run_id=? AND revision=?", (run_id, revision))
            for row in rows:
                connection.execute(
                    """INSERT INTO timeline_rows(
                        run_id,revision,row_key,row_id,row_json,source_type,source_refs_json,modified_by,modified_at
                    ) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        run_id,
                        revision,
                        row["row_key"],
                        row["row_id"],
                        json_dumps(row),
                        row.get("source_type", "profile"),
                        json_dumps(row.get("source_refs", [])),
                        row.get("modified_by"),
                        row.get("modified_at"),
                    ),
                )
            for issue in issues:
                connection.execute(
                    """INSERT INTO issues(
                        issue_id,run_id,revision,severity,category,code,title,description,
                        recommended_action,row_key,source_ticket,blocking,status,resolution_type,
                        resolution_comment,resolved_by,resolved_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        issue["issue_id"], run_id, revision, issue["severity"], issue["category"],
                        issue["code"], issue["title"], issue["description"], issue["recommended_action"],
                        issue.get("row_key", ""), issue.get("source_ticket", ""), int(issue.get("blocking", False)),
                        issue.get("status", "open"), issue.get("resolution_type"), issue.get("resolution_comment"),
                        issue.get("resolved_by"), issue.get("resolved_at"),
                    ),
                )

    def get_revision_rows(self, run_id: str, revision: int) -> list[dict[str, Any]]:
        rows = self.all(
            "SELECT row_json FROM timeline_rows WHERE run_id=? AND revision=? ORDER BY row_id",
            (run_id, revision),
        )
        return [json_loads(row["row_json"], {}) for row in rows]

    def list_issues(self, run_id: str, revision: int) -> list[dict[str, Any]]:
        rows = self.all(
            "SELECT * FROM issues WHERE run_id=? AND revision=? ORDER BY blocking DESC,severity,issue_id",
            (run_id, revision),
        )
        for row in rows:
            row["blocking"] = bool(row["blocking"])
        return rows

    def acknowledge_issue(self, issue_id: str, *, comment: str, actor: str) -> None:
        self.execute(
            """UPDATE issues SET status='acknowledged',resolution_type='acknowledged',
               resolution_comment=?,resolved_by=?,resolved_at=? WHERE issue_id=? AND blocking=0""",
            (comment, actor, iso_now(), issue_id),
        )

    def add_edit(self, edit: dict[str, Any]) -> None:
        self.execute(
            """INSERT INTO draft_edits(
                edit_id,run_id,from_revision,to_revision,row_key,field_name,old_value,new_value,
                reason,changed_by,changed_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (
                edit["edit_id"], edit["run_id"], edit["from_revision"], edit["to_revision"],
                edit["row_key"], edit["field_name"], str(edit.get("old_value", "")),
                str(edit.get("new_value", "")), edit["reason"], edit["changed_by"], edit["changed_at"],
            ),
        )

    def add_artifact(self, artifact: dict[str, Any]) -> None:
        self.execute(
            """INSERT INTO artifacts(
                artifact_id,run_id,release_number,weekend_date,artifact_type,artifact_status,
                revision_number,source_draft_revision,profile_name,file_name,storage_backend,storage_location,sha256,
                file_size,created_by,created_at,finalized_by,finalized_at,supersedes_artifact_id,
                integrity_signature,integrity_algorithm,metadata_json
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                artifact["artifact_id"], artifact["run_id"], artifact["release_number"],
                artifact["weekend_date"], artifact["artifact_type"], artifact["artifact_status"],
                artifact["revision_number"], int(artifact.get("source_draft_revision") or 0),
                artifact["profile_name"], artifact["file_name"],
                artifact["storage_backend"], artifact["storage_location"], artifact["sha256"],
                artifact["file_size"], artifact["created_by"], artifact["created_at"],
                artifact.get("finalized_by"), artifact.get("finalized_at"),
                artifact.get("supersedes_artifact_id"), artifact.get("integrity_signature", ""),
                artifact.get("integrity_algorithm", "hmac-sha256"), json_dumps(artifact.get("metadata", {})),
            ),
        )

    def get_artifact(self, artifact_id: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,))
        if row:
            row["metadata"] = json_loads(row.pop("metadata_json"), {})
        return row

    def list_artifacts(
        self,
        *,
        search: str = "",
        status: str = "",
        date_from: str = "",
        date_to: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if search:
            clauses.append("(release_number LIKE ? OR weekend_date LIKE ? OR file_name LIKE ? OR profile_name LIKE ? OR EXISTS (SELECT 1 FROM changes c WHERE c.run_id=artifacts.run_id AND (c.change_number LIKE ? OR c.snapshot_json LIKE ?)))")
            token = f"%{search}%"
            params.extend([token, token, token, token, token, token])
        if status:
            clauses.append("artifact_status=?")
            params.append(status)
        if date_from:
            clauses.append("weekend_date>=?")
            params.append(date_from)
        if date_to:
            clauses.append("weekend_date<=?")
            params.append(date_to)
        params.extend([limit, offset])
        rows = self.all(
            f"SELECT * FROM artifacts WHERE {' AND '.join(clauses)} ORDER BY weekend_date DESC,revision_number DESC LIMIT ? OFFSET ?",
            tuple(params),
        )
        for row in rows:
            row["metadata"] = json_loads(row.pop("metadata_json"), {})
        return rows

    def add_audit(self, event: dict[str, Any]) -> None:
        self.execute(
            "INSERT INTO audit_events(event_id,run_id,artifact_id,event_type,actor,details_json,created_at) VALUES(?,?,?,?,?,?,?)",
            (
                event["event_id"], event.get("run_id"), event.get("artifact_id"), event["event_type"],
                event["actor"], json_dumps(event.get("details", {})), event.get("created_at", iso_now()),
            ),
        )
