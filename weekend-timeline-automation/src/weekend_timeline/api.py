from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

from . import __build__, __version__
from .config import Settings, load_settings
from .service import WorkflowError, WorkflowService
from .servicenow import ServiceNowError
from .security import SecurityMiddleware, configure_logging, security_event
from .utils import safe_filename



class ChangePreflightRequest(BaseModel):
    release_number: str
    change_type: str = "Normal"
    short_description: str = ""
    target_ci: str = ""
    subtype: str = ""
    assignment_group: str = ""
    planned_start: str = ""
    planned_end: str = ""
    implementation_plan: str = ""
    backout_plan: str = ""
    test_plan: str = ""
    dependencies: str = ""
    approval: str = ""
    emergency_justification: str = ""
    director_approval: str = ""
    rm_approval: str = ""
    tier1_confirmation: str = ""
    risk_impact: str = ""


class InspectReleaseRequest(BaseModel):
    release_number: str = Field(min_length=8, max_length=20)


class InspectWeekRequest(BaseModel):
    weekend_date: str = Field(min_length=10, max_length=10)
    include_saturday_late: bool = False


class InspectRecentReleaseRequest(BaseModel):
    release_number: str = Field(min_length=8, max_length=20)





class CreateRunRequest(BaseModel):
    source_mode: Literal["recent_releases", "historical_week", "release"] = "release"
    release_number: str = ""
    weekend_date: str = ""
    include_saturday_late: bool = False
    profile_name: str = "auto"
    output_mode: Literal["final", "review"] = "final"
    supersedes_artifact_id: str | None = None


class ChangeReviewRequest(BaseModel):
    decision: str
    comment: str = ""
    target_anchor: str | None = None
    representation: str | None = None


class BuildRequest(BaseModel):
    acknowledge_exclusions: bool = False


class RowEditRequest(BaseModel):
    expected_revision: int
    changes: dict[str, Any]
    reason: str = Field(min_length=3, max_length=500)


class IssueAcknowledgeRequest(BaseModel):
    comment: str = Field(default="", max_length=1000)


class HistoricalImportMetadata(BaseModel):
    weekend_date: str
    release_number: str = ""



def _validate_uploaded_file(path: Path, suffix: str) -> None:
    if suffix == ".pdf":
        data = path.read_bytes()
        if data[:5] != b"%PDF-":
            raise HTTPException(status_code=400, detail="The uploaded file is not a valid PDF document.")
        active_markers = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/OpenAction", b"/AA")
        if any(marker in data for marker in active_markers):
            raise HTTPException(status_code=400, detail="PDF files containing active or embedded content are not accepted.")
        return
    if suffix == ".xlsx":
        import zipfile
        if not zipfile.is_zipfile(path):
            raise HTTPException(status_code=400, detail="The uploaded file is not a valid Excel workbook.")
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise HTTPException(status_code=400, detail="The uploaded file is not a valid Excel workbook.")
            if len(infos) > 10000:
                raise HTTPException(status_code=400, detail="The Excel workbook contains too many internal files.")
            total_uncompressed = sum(info.file_size for info in infos)
            if total_uncompressed > 200 * 1024 * 1024:
                raise HTTPException(status_code=400, detail="The expanded Excel workbook is larger than the allowed safety limit.")
            for info in infos:
                compressed = max(info.compress_size, 1)
                if info.file_size > 10 * 1024 * 1024 and info.file_size / compressed > 100:
                    raise HTTPException(status_code=400, detail="The Excel workbook has an unsafe compression ratio.")
            forbidden = ("xl/vbaProject.bin", "xl/externalLinks/", "xl/embeddings/", "customUI/")
            if any(name == forbidden[0] or name.startswith(forbidden[1:]) for name in names):
                raise HTTPException(status_code=400, detail="Excel files with macros, external links, or embedded objects are not accepted.")
        return
    raise HTTPException(status_code=400, detail="Only .xlsx and .pdf files are supported.")


async def _save_upload_limited(file: UploadFile, target: Path, max_bytes: int) -> int:
    written = 0
    with target.open("wb") as handle:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                handle.close()
                target.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="The uploaded file exceeds the configured size limit.")
            handle.write(chunk)
    return written

def create_app(base_dir: Path | None = None) -> FastAPI:
    settings = load_settings(base_dir)
    app_logger, security_logger = configure_logging(settings)
    service = WorkflowService(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.service = service
        yield

    app = FastAPI(
        title="Weekend Timeline Automation",
        version=__version__,
        description="Production release-first Weekend Timeline planning, review, validation, and history.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.trusted_hosts))
    app.add_middleware(SecurityMiddleware, settings=settings, security_logger=security_logger)

    @app.exception_handler(WorkflowError)
    async def workflow_error_handler(request: Request, exc: WorkflowError):
        from fastapi.responses import JSONResponse
        app_logger.warning(
            "workflow_error request_id=%s code=%s status=%s path=%s",
            getattr(request.state, "request_id", ""),
            exc.code,
            exc.status_code,
            request.url.path,
        )
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": str(exc), "requestId": getattr(request.state, "request_id", "")}})

    @app.exception_handler(ServiceNowError)
    async def servicenow_error_handler(request: Request, exc: ServiceNowError):
        from fastapi.responses import JSONResponse
        status = 502 if exc.status_code not in {401, 403, 404} else exc.status_code
        app_logger.warning(
            "servicenow_error request_id=%s status=%s path=%s message=%s technical=%s",
            getattr(request.state, "request_id", ""),
            exc.status_code,
            request.url.path,
            str(exc),
            exc.technical[:300],
        )
        if status in {401, 403}:
            security_event(
                security_logger,
                "servicenow_access_denied",
                request_id=getattr(request.state, "request_id", ""),
                http_status=status,
                path=request.url.path,
            )
        return JSONResponse(status_code=status, content={"error": {"code": "SERVICENOW_ERROR", "message": str(exc), "requestId": getattr(request.state, "request_id", "")}})

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception):
        from fastapi.responses import JSONResponse
        request_id = getattr(request.state, "request_id", "")
        app_logger.exception("unhandled_error request_id=%s path=%s", request_id, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "UNEXPECTED_ERROR",
                    "message": "The request could not be completed. Use the request ID when contacting support.",
                    "requestId": request_id,
                }
            },
        )

    def actor(x_weekend_user: str | None, x_weekend_role: str | None) -> tuple[str, str]:
        # Local pilot identity is server-controlled. Browser-provided identity
        # headers are ignored unless an administrator explicitly enables them.
        if settings.allow_client_identity_headers:
            return x_weekend_user or settings.app_user, (x_weekend_role or settings.app_role).lower()
        return settings.app_user, settings.app_role.lower()

    def require_role(role: str, required: set[str]) -> None:
        if role not in required:
            raise HTTPException(status_code=403, detail="Your role does not allow this action.")

    @app.get("/api/health")
    async def health():
        return {"status": "ok", "version": __version__, "build": __build__}

    @app.get("/api/system/status")
    async def system_status(refresh: bool = False):
        return service.system_status(refresh=refresh)

    @app.post("/api/system/test-auth")
    async def test_auth():
        return service.test_authentication()

    @app.get("/api/profiles")
    async def profiles():
        return service.system_status()["profiles"]


    @app.post("/api/change-preflight")
    async def change_preflight(payload: ChangePreflightRequest):
        return service.preflight_change(payload.model_dump())

    @app.get("/api/releases/recent")
    async def recent_releases(
        cycle: str = Query(default="all", pattern="^(all|on_cycle|off_cycle)$"),
        limit: int = Query(default=250, ge=1, le=500),
    ):
        return service.recent_releases(cycle=cycle, limit=limit)

    @app.post("/api/releases/recent/inspect")
    async def inspect_recent_release(payload: InspectRecentReleaseRequest):
        return service.inspect_recent_release(payload.release_number)

    @app.get("/api/releases/available")
    async def available_releases(
        limit: int = Query(default=30, ge=1, le=100),
        on_cycle_only: bool = True,
    ):
        return service.available_releases(limit=limit, on_cycle_only=on_cycle_only)

    @app.post("/api/releases/inspect")
    async def inspect_release(payload: InspectReleaseRequest):
        return service.inspect_release(payload.release_number)

    @app.post("/api/weeks/inspect")
    async def inspect_week(payload: InspectWeekRequest):
        return service.inspect_week(
            payload.weekend_date,
            include_saturday_late=payload.include_saturday_late,
        )


    @app.post("/api/runs")
    async def create_run(
        payload: CreateRunRequest,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.create_run(
            source_mode=payload.source_mode,
            release_number=payload.release_number,
            weekend_date=payload.weekend_date,
            include_saturday_late=payload.include_saturday_late,
            profile_name=payload.profile_name,
            output_mode=payload.output_mode,
            actor=user,
            supersedes_artifact_id=payload.supersedes_artifact_id,
        )

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str):
        return service.get_run(run_id)

    @app.get("/api/runs/{run_id}/changes")
    async def get_changes(run_id: str):
        return service.get_run(run_id)["changes"]

    @app.post("/api/runs/{run_id}/changes/{change_number}/review")
    async def review_change(
        run_id: str,
        change_number: str,
        payload: ChangeReviewRequest,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.review_change(
            run_id,
            change_number,
            decision=payload.decision,
            comment=payload.comment,
            actor=user,
            target_anchor=payload.target_anchor,
            representation=payload.representation,
        )

    @app.post("/api/runs/{run_id}/refresh")
    async def refresh_run(
        run_id: str,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.refresh_run(run_id, actor=user)

    @app.get("/api/runs/{run_id}/summary")
    async def run_summary(run_id: str):
        return service.get_summary(run_id)

    @app.post("/api/runs/{run_id}/build")
    async def build_draft(
        run_id: str,
        payload: BuildRequest,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.build_draft(run_id, acknowledge_exclusions=payload.acknowledge_exclusions, actor=user)

    @app.get("/api/runs/{run_id}/timeline")
    async def timeline(run_id: str):
        run = service.get_run(run_id)
        return {"revision": run["draft_revision"], "rows": run["timelineRows"]}

    @app.get("/api/runs/{run_id}/issues")
    async def issues(run_id: str):
        run = service.get_run(run_id)
        return {"revision": run["draft_revision"], "issues": run["issues"]}

    @app.patch("/api/runs/{run_id}/rows/{row_key}")
    async def edit_row(
        run_id: str,
        row_key: str,
        payload: RowEditRequest,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.edit_row(
            run_id,
            row_key,
            expected_revision=payload.expected_revision,
            changes=payload.changes,
            reason=payload.reason,
            actor=user,
        )

    @app.post("/api/runs/{run_id}/issues/{issue_id}/acknowledge")
    async def acknowledge_issue(
        run_id: str,
        issue_id: str,
        payload: IssueAcknowledgeRequest,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"reviewer", "finalizer", "administrator"})
        return service.acknowledge_issue(run_id, issue_id, comment=payload.comment, actor=user)

    @app.post("/api/runs/{run_id}/validate")
    async def validate_final(run_id: str):
        return service.validate_final(run_id)

    @app.post("/api/runs/{run_id}/finalize")
    async def finalize(
        run_id: str,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"finalizer", "administrator"})
        return service.finalize(run_id, actor=user)

    @app.get("/api/runs/{run_id}/downloads/review")
    async def download_review(run_id: str):
        run = service.get_run(run_id)
        if not run["draft_revision"]:
            raise HTTPException(status_code=404, detail="No review draft exists for this run.")
        folder = settings.runs_root / run_id
        files = sorted(folder.glob("*REVIEW_DRAFT*.xlsx"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            raise HTTPException(status_code=404, detail="The review draft file could not be found.")
        return FileResponse(files[0], filename=files[0].name)

    @app.get("/api/history")
    async def history(
        search: str = "",
        status: str = "final",
        date_from: str = "",
        date_to: str = "",
        page: int = Query(default=1, ge=1),
        page_size: int = Query(default=50, ge=1, le=200),
    ):
        return service.history(
            search=search,
            status=status,
            date_from=date_from,
            date_to=date_to,
            limit=page_size,
            offset=(page - 1) * page_size,
        )

    @app.get("/api/history/{artifact_id}")
    async def history_detail(artifact_id: str):
        artifact, _ = service.get_artifact(artifact_id)
        return artifact

    @app.get("/api/history/{artifact_id}/revisions")
    async def history_revisions(artifact_id: str):
        return service.artifact_revisions(artifact_id)

    @app.get("/api/history/{artifact_id}/review-record")
    async def history_review_record(artifact_id: str):
        return service.review_record(artifact_id)

    @app.get("/api/history/{artifact_id}/compare/{other_artifact_id}")
    async def history_compare(artifact_id: str, other_artifact_id: str):
        return service.compare_artifacts(artifact_id, other_artifact_id)

    @app.get("/api/history/{artifact_id}/download")
    async def history_download(
        artifact_id: str,
        request: Request,
        x_weekend_user: str | None = Header(default=None),
    ):
        user, _ = actor(x_weekend_user, None)
        artifact, path = service.get_artifact(artifact_id)
        service.register_download(
            artifact_id,
            actor=user,
            client_ip=request.client.host if request.client else "",
            request_id=request.headers.get("x-request-id", ""),
        )
        return FileResponse(path, filename=artifact["file_name"])

    @app.post("/api/history/{artifact_id}/create-correction")
    async def create_correction(
        artifact_id: str,
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"finalizer", "administrator"})
        return service.create_correction(artifact_id, actor=user)

    @app.post("/api/history/import")
    async def import_history(
        weekend_date: str,
        release_number: str = "",
        file: UploadFile = File(...),
        x_weekend_user: str | None = Header(default=None),
        x_weekend_role: str | None = Header(default=None),
    ):
        user, role = actor(x_weekend_user, x_weekend_role)
        require_role(role, {"administrator"})
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in {".xlsx", ".pdf"}:
            raise HTTPException(status_code=400, detail="Only .xlsx and .pdf files are supported.")
        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / safe_filename(file.filename or f"historical{suffix}")
            await _save_upload_limited(file, target, settings.max_upload_bytes)
            _validate_uploaded_file(target, suffix)
            security_event(
                security_logger,
                "historical_file_imported",
                actor=user,
                file_type=suffix,
                file_size=target.stat().st_size,
                weekend_date=weekend_date,
            )
            return service.import_historical(
                source_path=target,
                weekend_date=weekend_date,
                release_number=release_number,
                actor=user,
            )

    static_dir = settings.base_dir / "static"
    app.mount("/assets", StaticFiles(directory=static_dir), name="assets")

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(static_dir / "index.html")

    return app
