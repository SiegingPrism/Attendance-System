"""Private document storage backend (Phase 9.7).

Enforces privacy-first storage:
- Never generates or returns public URLs.
- Supports Supabase Storage private bucket via REST API when configured
  (SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY).
- Falls back to a local private directory outside any static mount for SQLite/dev/tests.
- All downloads are streamed through authenticated, audited FastAPI endpoints.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import urllib.error
import urllib.request

PRIVATE_STORAGE_DIR = Path(__file__).resolve().parent.parent / "data" / "private_docs"

_SAFE_KEY_PART = re.compile(r"[^a-zA-Z0-9._-]+")


def sanitize_key_part(value: str) -> str:
    cleaned = _SAFE_KEY_PART.sub("_", (value or "").strip())
    cleaned = cleaned.strip("._") or "item"
    return cleaned[:100]


def build_storage_key(institution_id: str, owner_type: str, owner_id: str, doc_id: str) -> str:
    return "/".join(
        [
            sanitize_key_part(institution_id),
            sanitize_key_part(owner_type.lower()),
            sanitize_key_part(owner_id),
            sanitize_key_part(doc_id),
        ]
    )


def _supabase_config() -> tuple[str, str, str] | None:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    bucket = (os.getenv("SUPABASE_STORAGE_BUCKET") or "attendpulse-private-docs").strip()
    if url and key:
        return url, key, bucket
    return None


def active_backend_name() -> str:
    return "SUPABASE_PRIVATE" if _supabase_config() else "PRIVATE_LOCAL"


def _local_path(storage_key: str) -> Path:
    base = PRIVATE_STORAGE_DIR.resolve()
    target = (base / storage_key).resolve()
    if not str(target).startswith(str(base) + os.sep):
        raise ValueError("Invalid storage key path.")
    return target


def put_private_bytes(storage_key: str, data: bytes, mime_type: str) -> str:
    cfg = _supabase_config()
    if cfg:
        url, key, bucket = cfg
        endpoint = f"{url}/storage/v1/object/{bucket}/{storage_key}"
        req = urllib.request.Request(
            endpoint,
            data=data,
            method="POST",
            headers={
                "Authorization": f"Bearer {key}",
                "apikey": key,
                "Content-Type": mime_type,
                "x-upsert": "true",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20):
                return "SUPABASE_PRIVATE"
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Private storage upload failed: HTTP {exc.code}") from exc
    path = _local_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(PRIVATE_STORAGE_DIR, 0o700)
    except OSError:
        pass
    path.write_bytes(data)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return "PRIVATE_LOCAL"


def get_private_bytes(storage_backend: str, storage_key: str) -> bytes:
    if storage_backend == "SUPABASE_PRIVATE":
        cfg = _supabase_config()
        if not cfg:
            raise RuntimeError("Supabase private storage credentials are not configured.")
        url, key, bucket = cfg
        endpoint = f"{url}/storage/v1/object/{bucket}/{storage_key}"
        req = urllib.request.Request(
            endpoint,
            method="GET",
            headers={"Authorization": f"Bearer {key}", "apikey": key},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            raise FileNotFoundError(f"Stored document unavailable: HTTP {exc.code}") from exc
    path = _local_path(storage_key)
    if not path.is_file():
        raise FileNotFoundError("Stored document not found.")
    return path.read_bytes()


def delete_private_bytes(storage_backend: str, storage_key: str) -> None:
    if storage_backend == "SUPABASE_PRIVATE":
        cfg = _supabase_config()
        if not cfg:
            return
        url, key, bucket = cfg
        endpoint = f"{url}/storage/v1/object/{bucket}/{storage_key}"
        req = urllib.request.Request(
            endpoint,
            method="DELETE",
            headers={"Authorization": f"Bearer {key}", "apikey": key},
        )
        try:
            with urllib.request.urlopen(req, timeout=15):
                return
        except urllib.error.HTTPError:
            return
    path = _local_path(storage_key)
    try:
        if path.is_file():
            path.unlink()
    except OSError:
        pass
