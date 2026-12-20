"""AttendPulse API server."""
from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import threading

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings, validate_environment
from .db import init_schema, transaction, use_postgres
from .routes import academic, assignments, attendance, auth, batches, college, documents, exams, faculty_leave, management, monthly_reports, onboarding, policies, results, roles, school, state, super_admin, syllabus
from . import profile_details
from .seed import is_empty, seed_database
from .services import flush_queued_alerts


def _alert_recovery_worker(stop_event: threading.Event, interval_seconds: int = 60) -> None:
    while not stop_event.is_set():
        if settings.smtp_host or settings.alert_webhook_url:
            try:
                flush_queued_alerts()
            except Exception:  # noqa: BLE001
                pass
        try:
            documents.purge_expired_retention_documents()
        except Exception:  # noqa: BLE001
            pass
        try:
            monthly_reports.run_due_monthly_report_schedules()
        except Exception:  # noqa: BLE001
            pass
        if stop_event.wait(interval_seconds):
            break


@asynccontextmanager
async def lifespan(_: FastAPI):
    validate_environment()
    if settings.production:
        # Production uses separately provisioned tables and a restricted runtime role.
        with transaction(write=False) as conn:
            conn.execute("SELECT id FROM users LIMIT 1")
    else:
        init_schema()
        with transaction() as conn:
            if is_empty(conn):
                seed_database(conn)
                print("[AttendPulse] New database created with demo data.")
    stop_event = threading.Event()
    # Always start the background worker so document retention cleanup runs
    # even when SMTP/webhooks are not configured.
    threading.Thread(target=_alert_recovery_worker, args=(stop_event,), daemon=True).start()
    try:
        yield
    finally:
        stop_event.set()


logger = logging.getLogger("attendpulse")
if settings.sentry_dsn:
    try:
        import sentry_sdk  # type: ignore[import-not-found]
        sentry_sdk.init(dsn=settings.sentry_dsn, traces_sample_rate=0.1)
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed.")

app = FastAPI(title="AttendPulse API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    # One readable sentence for the UI instead of pydantic's error list.
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    msg = str(first.get("msg", "Invalid input")).removeprefix("Value error, ")
    return JSONResponse(status_code=422, content={"detail": f"{field}: {msg}"})


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    try:
        with transaction(write=False) as conn:
            conn.execute("SELECT id FROM records LIMIT 1")
    except Exception:
        raise HTTPException(503, "Database unavailable") from None
    return {
        "status": "ONLINE",
        "service": "AttendPulse API",
        "version": app.version,
        "database": "postgres" if use_postgres() else "sqlite",
    }


for module in (auth, state, attendance, management, academic, super_admin, roles, onboarding, policies, assignments, syllabus, batches, exams, faculty_leave, documents, results, monthly_reports, profile_details, school, college):
    app.include_router(module.router)


# Serve the built frontend (npm run build) from the same origin when it exists.
_dist = settings.frontend_dist
if (_dist / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        target = (_dist / path).resolve()
        if path and target.is_file() and _dist.resolve() in target.parents:
            return FileResponse(target)
        return FileResponse(_dist / "index.html")
