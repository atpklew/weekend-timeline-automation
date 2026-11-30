from __future__ import annotations

import json
import logging
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Callable

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware

from .config import Settings
from .utils import iso_now

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,96}$")
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_SENSITIVE_PATH_PREFIXES = (
    "/api/system/test-auth",
    "/api/releases",
    "/api/runs",
    "/api/history/import",
)


def configure_logging(settings: Settings) -> tuple[logging.Logger, logging.Logger]:
    settings.application_log_path.parent.mkdir(parents=True, exist_ok=True)
    settings.security_log_path.parent.mkdir(parents=True, exist_ok=True)

    app_logger = logging.getLogger("weekend_timeline.application")
    security_logger = logging.getLogger("weekend_timeline.security")
    app_logger.setLevel(logging.INFO)
    security_logger.setLevel(logging.INFO)
    app_logger.propagate = False
    security_logger.propagate = False

    if not app_logger.handlers:
        app_handler = RotatingFileHandler(
            settings.application_log_path,
            maxBytes=5 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        app_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        app_logger.addHandler(app_handler)

    if not security_logger.handlers:
        security_handler = RotatingFileHandler(
            settings.security_log_path,
            maxBytes=5 * 1024 * 1024,
            backupCount=10,
            encoding="utf-8",
        )
        security_handler.setFormatter(logging.Formatter("%(message)s"))
        security_logger.addHandler(security_handler)

    return app_logger, security_logger


def security_event(logger: logging.Logger, event: str, **details: Any) -> None:
    payload = {
        "timestamp": iso_now(),
        "event": event,
        **{key: value for key, value in details.items() if value not in (None, "")},
    }
    logger.info(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str))


class InMemoryRateLimiter:
    """Small local-process rate limiter.

    This is appropriate for the loopback desktop pilot. A hosted deployment
    should additionally enforce limits at the reverse proxy or API gateway.
    """

    def __init__(self, normal_per_minute: int, sensitive_per_minute: int):
        self.normal_limit = normal_per_minute
        self.sensitive_limit = sensitive_per_minute
        self._events: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, client: str, path: str) -> bool:
        bucket = "sensitive" if path.startswith(_SENSITIVE_PATH_PREFIXES) else "normal"
        limit = self.sensitive_limit if bucket == "sensitive" else self.normal_limit
        now = time.monotonic()
        cutoff = now - 60.0
        key = (client, bucket)
        with self._lock:
            events = self._events[key]
            while events and events[0] < cutoff:
                events.popleft()
            if len(events) >= limit:
                return False
            events.append(now)
            return True


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, settings: Settings, security_logger: logging.Logger):
        super().__init__(app)
        self.settings = settings
        self.security_logger = security_logger
        self.rate_limiter = InMemoryRateLimiter(
            settings.rate_limit_per_minute,
            settings.rate_limit_sensitive_per_minute,
        )

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        request_id_header = request.headers.get("x-request-id", "")
        request_id = request_id_header if _REQUEST_ID_RE.fullmatch(request_id_header) else secrets.token_hex(12)
        request.state.request_id = request_id
        client_ip = request.client.host if request.client else "unknown"

        if request.url.path.startswith("/api/") and not self.rate_limiter.allow(client_ip, request.url.path):
            security_event(
                self.security_logger,
                "rate_limit_exceeded",
                request_id=request_id,
                client_ip=client_ip,
                method=request.method,
                path=request.url.path,
            )
            response = JSONResponse(
                status_code=429,
                content={"error": {"code": "RATE_LIMITED", "message": "Too many requests. Try again shortly."}},
            )
            response.headers["Retry-After"] = "60"
            return self._secure(response, request_id, api=True, https=request.url.scheme == "https")

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                size = int(content_length)
            except ValueError:
                size = self.settings.max_request_bytes + 1
            limit = self.settings.max_upload_bytes if request.url.path == "/api/history/import" else self.settings.max_request_bytes
            if size > limit:
                security_event(
                    self.security_logger,
                    "request_too_large",
                    request_id=request_id,
                    client_ip=client_ip,
                    method=request.method,
                    path=request.url.path,
                    content_length=size,
                    limit=limit,
                )
                return self._secure(
                    JSONResponse(
                        status_code=413,
                        content={"error": {"code": "REQUEST_TOO_LARGE", "message": "The request is larger than the allowed limit."}},
                    ),
                    request_id,
                    api=True,
                )

        if request.method in _MUTATING_METHODS and request.url.path.startswith("/api/"):
            if request.headers.get("x-weekend-request") != "1":
                security_event(
                    self.security_logger,
                    "cross_site_request_blocked",
                    request_id=request_id,
                    client_ip=client_ip,
                    method=request.method,
                    path=request.url.path,
                )
                return self._secure(
                    JSONResponse(
                        status_code=403,
                        content={"error": {"code": "REQUEST_ORIGIN_REQUIRED", "message": "The request could not be verified as coming from this application."}},
                    ),
                    request_id,
                    api=True,
                )

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            security_event(
                self.security_logger,
                "unhandled_request_error",
                request_id=request_id,
                client_ip=client_ip,
                method=request.method,
                path=request.url.path,
            )
            raise
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if response.status_code in {401, 403, 429}:
            security_event(
                self.security_logger,
                "access_event",
                request_id=request_id,
                client_ip=client_ip,
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                elapsed_ms=elapsed_ms,
            )
        return self._secure(response, request_id, api=request.url.path.startswith("/api/"), https=request.url.scheme == "https")

    @staticmethod
    def _secure(response: Response, request_id: str, *, api: bool, https: bool = False) -> Response:
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers[
            "Content-Security-Policy"
        ] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        # Include the HTML and frontend assets: an old cached script must not
        # bring back an obsolete review flow after a package update.
        response.headers["Cache-Control"] = "no-store"
        if https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response
