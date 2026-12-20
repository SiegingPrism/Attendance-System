"""Runtime configuration, read from environment variables.

Every value has a sensible default for local development, so the server
starts with no setup. For a real deployment set at least APP_SECRET,
COOKIE_SECURE=1 and CORS_ORIGINS.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - optional when python-dotenv is not installed
    load_dotenv = None

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent
if load_dotenv is not None:
    load_dotenv(BACKEND_DIR / ".env")
    load_dotenv(PROJECT_DIR / ".env.local")
DATA_DIR = Path(os.environ.get("DATA_DIR", BACKEND_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_secret() -> str:
    """Use APP_SECRET if set, otherwise a random key persisted in DATA_DIR."""
    env = os.environ.get("APP_SECRET")
    if env:
        return env
    key_file = DATA_DIR / "secret.key"
    if key_file.exists():
        return key_file.read_text().strip()
    key = secrets.token_hex(32)
    key_file.write_text(key)
    try:
        key_file.chmod(0o600)
    except OSError:
        pass
    return key


class Settings:
    production = os.getenv("APP_ENV", "development").lower() == "production"
    db_path: str = os.environ.get("DATABASE_PATH", str(DATA_DIR / "attendpulse.db"))
    database_url: str | None = os.environ.get("DATABASE_URL") or None
    require_postgres: bool = os.environ.get("REQUIRE_POSTGRES", "0") == "1"
    supabase_url: str | None = os.environ.get("SUPABASE_URL") or None
    supabase_key: str | None = os.environ.get("SUPABASE_KEY") or None
    secret: str = _load_secret()
    superadmin_email: str = os.environ.get("SUPERADMIN_EMAIL", "superadmin@attendpulse.io")
    superadmin_initial_password: str | None = os.environ.get("SUPERADMIN_INITIAL_PASSWORD") or None

    # Auth
    session_cookie: str = "ap_session"
    session_hours: int = int(os.environ.get("SESSION_HOURS", "12"))
    cookie_secure: bool = os.environ.get("COOKIE_SECURE", "0") == "1"
    require_institution_code: bool = os.environ.get("REQUIRE_INSTITUTION_CODE", "0") == "1"
    max_login_failures: int = 5
    lockout_seconds: int = 300

    # QR codes rotate every QR_INTERVAL seconds; the previous code stays valid
    # for one more interval to absorb scanning / network delay.
    qr_interval_sec: int = int(os.environ.get("QR_INTERVAL", "30"))
    default_geofence_m: int = int(os.environ.get("GEOFENCE_METERS", "150"))

    # Comma-separated list of browser origins allowed to call the API directly.
    # Not needed when the frontend is served by this server or via the Vite proxy.
    cors_origins: list[str] = [
        o.strip()
        for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
        if o.strip()
    ]

    # Optional SMTP for attendance warning emails. Without it, notices are
    # stored in the outbox table only.
    smtp_host: str | None = os.environ.get("SMTP_HOST") or None
    smtp_port: int = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user: str | None = os.environ.get("SMTP_USER") or None
    smtp_password: str | None = os.environ.get("SMTP_PASSWORD") or None
    smtp_from: str = os.environ.get("SMTP_FROM", "attendance@college.edu")
    alert_webhook_url: str | None = os.environ.get("ALERT_WEBHOOK_URL") or None
    sentry_dsn: str | None = os.environ.get("SENTRY_DSN") or None

    # Built frontend (npm run build) served at / when present.
    frontend_dist: Path = PROJECT_DIR / "dist"


settings = Settings()


def validate_environment():
    if not settings.production:
        return
    if not (settings.database_url or "").startswith(("postgres://", "postgresql://")):
        raise RuntimeError("Production requires a PostgreSQL DATABASE_URL")
    if not settings.cookie_secure or len(os.getenv("APP_SECRET", "").strip()) < 32:
        raise RuntimeError("Set COOKIE_SECURE=1 and a random APP_SECRET of at least 32 characters")
    if any(not origin.startswith("https://") for origin in settings.cors_origins):
        raise RuntimeError("Set CORS_ORIGINS to HTTPS origins or empty for same-origin production")
