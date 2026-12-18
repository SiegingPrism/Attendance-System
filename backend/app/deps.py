"""Request authentication and role / ownership checks."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, Request

from .config import settings
from .db import DEFAULT_INSTITUTION_ID, connect, now_iso, row
from .security import hash_token


@dataclass
class Actor:
    user: dict[str, Any]
    student: dict[str, Any] | None = None
    faculty: dict[str, Any] | None = None
    institution: dict[str, Any] | None = None

    @property
    def role(self) -> str:
        return self.user["role"]

    @property
    def institution_id(self) -> str:
        return self.user.get("institution_id") or DEFAULT_INSTITUTION_ID

    @property
    def is_admin(self) -> bool:
        return self.role == "ADMIN"

    @property
    def is_super_admin(self) -> bool:
        return self.role == "SUPER_ADMIN"


def _raw_token(request: Request) -> str | None:
    token = request.cookies.get(settings.session_cookie)
    if token:
        return token
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def load_actor(conn: sqlite3.Connection, user_id: str) -> Actor | None:
    user = row(conn.execute(
        "SELECT id, name, email, role, avatar, created_at, must_change_password, institution_id FROM users WHERE id = ?",
        (user_id,),
    ).fetchone())
    if not user:
        return None
    user["must_change_password"] = bool(user["must_change_password"])
    inst_id = user.get("institution_id") or DEFAULT_INSTITUTION_ID
    inst = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (inst_id,)).fetchone())
    actor = Actor(user=user, institution=inst)
    if user["role"] == "STUDENT":
        actor.student = row(conn.execute("SELECT * FROM students WHERE user_id = ?", (user_id,)).fetchone())
    elif user["role"] == "FACULTY":
        actor.faculty = row(conn.execute("SELECT * FROM faculty WHERE user_id = ?", (user_id,)).fetchone())
    return actor


_PASSWORD_CHANGE_ALLOWED_PATHS = {
    "/api/auth/me",
    "/api/auth/logout",
    "/api/auth/change-password",
}


def current_actor(request: Request) -> Actor:
    token = _raw_token(request)
    if not token:
        raise HTTPException(401, "Not signed in.")
    conn = connect()
    try:
        tok = conn.execute(
            "SELECT user_id, expires_at FROM auth_tokens WHERE token_hash = ?", (hash_token(token),)
        ).fetchone()
        if not tok or datetime.fromisoformat(tok["expires_at"]) < datetime.now(timezone.utc):
            raise HTTPException(401, "Your session has expired. Please sign in again.")
        actor = load_actor(conn, tok["user_id"])
    finally:
        conn.close()
    if not actor:
        raise HTTPException(401, "Account no longer exists.")
    if not actor.is_super_admin and actor.institution and actor.institution.get("status") == "SUSPENDED":
        raise HTTPException(403, "This institution is currently suspended.")
    if actor.user.get("must_change_password") and request.url.path not in _PASSWORD_CHANGE_ALLOWED_PATHS:
        raise HTTPException(403, "Password change required before continuing.")
    if actor.role == "STUDENT" and not actor.student:
        raise HTTPException(403, "Student profile missing for this account.")
    if actor.role == "FACULTY" and not actor.faculty:
        raise HTTPException(403, "Faculty profile missing for this account.")
    return actor


def require_roles(actor: Actor, *roles: str) -> None:
    if actor.role not in roles:
        raise HTTPException(403, "You do not have permission to do that.")


def require_class_access(
    conn: sqlite3.Connection,
    actor: Actor,
    class_id: str,
    *,
    on_date: str | None = None,
    allow_substitute: bool = True,
) -> dict[str, Any]:
    """Admins may act on any class, faculty on classes they teach, or substitutes on their assigned date."""
    cls = row(conn.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone())
    if not cls or (not actor.is_super_admin and cls.get("institution_id", DEFAULT_INSTITUTION_ID) != actor.institution_id):
        raise HTTPException(404, "Class not found.")
    if actor.is_admin:
        return cls
    if actor.role == "FACULTY" and actor.faculty:
        if cls["faculty_id"] == actor.faculty["id"]:
            return cls
        if allow_substitute:
            target_date = on_date or now_iso()[:10]
            sub = conn.execute(
                "SELECT 1 FROM substitutions WHERE class_id = ? AND substitute_faculty_id = ? AND date = ?",
                (class_id, actor.faculty["id"], target_date),
            ).fetchone()
            if sub:
                return cls
    raise HTTPException(403, "You can only manage classes you teach.")


def require_student_access(conn: sqlite3.Connection, actor: Actor, student_id: str) -> dict[str, Any]:
    """Admins: any student. Faculty: students enrolled in one of their classes. Students: themselves."""
    stu = row(conn.execute("SELECT * FROM students WHERE id = ?", (student_id,)).fetchone())
    if not stu or (not actor.is_super_admin and stu.get("institution_id", DEFAULT_INSTITUTION_ID) != actor.institution_id):
        raise HTTPException(404, "Student not found.")
    if actor.is_admin:
        return stu
    if actor.role == "STUDENT" and actor.student and actor.student["id"] == student_id:
        return stu
    if actor.role == "FACULTY" and actor.faculty:
        hit = conn.execute(
            """SELECT 1 FROM enrollments e JOIN classes c ON c.id = e.class_id
               WHERE e.student_id = ? AND c.faculty_id = ? LIMIT 1""",
            (student_id, actor.faculty["id"]),
        ).fetchone()
        if hit:
            return stu
    raise HTTPException(403, "You do not have access to this student.")
