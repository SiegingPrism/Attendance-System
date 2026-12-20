"""Request authentication and role / ownership checks."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, Request

from .config import settings
from .db import DEFAULT_INSTITUTION_ID, connect, now_iso, row, rows
from .permissions import resolve_permissions
from .security import hash_token


@dataclass
class Actor:
    user: dict[str, Any]
    student: dict[str, Any] | None = None
    faculty: dict[str, Any] | None = None
    institution: dict[str, Any] | None = None
    active_institution_id: str | None = None
    active_role: str | None = None
    custom_role: dict[str, Any] | None = None
    department_id: str | None = None
    permissions: set[str] = field(default_factory=set)
    memberships: list[dict[str, Any]] = field(default_factory=list)

    @property
    def role(self) -> str:
        return self.active_role or self.user["role"]

    @property
    def institution_id(self) -> str:
        return self.active_institution_id or self.user.get("institution_id") or DEFAULT_INSTITUTION_ID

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


def load_actor(conn: sqlite3.Connection, user_id: str, active_institution_id: str | None = None) -> Actor | None:
    user = row(conn.execute(
        "SELECT id, name, email, role, avatar, created_at, must_change_password, institution_id, custom_role_id, totp_enabled FROM users WHERE id = ?",
        (user_id,),
    ).fetchone())
    if not user:
        return None
    user["must_change_password"] = bool(user["must_change_password"])
    user["totp_enabled"] = bool(user.get("totp_enabled"))

    memberships = rows(conn.execute(
        """SELECT m.id, m.institution_id, m.role, m.custom_role_id, m.department_id, m.is_default, m.status,
                  i.name AS institution_name, i.code AS institution_code, i.institution_type,
                  i.status AS institution_status, i.primary_color,
                  cr.name AS custom_role_name
           FROM institution_memberships m
           JOIN institutions i ON i.id = m.institution_id
           LEFT JOIN custom_roles cr ON cr.id = m.custom_role_id
           WHERE m.user_id = ? AND m.status = 'ACTIVE'
           ORDER BY m.is_default DESC, i.name""",
        (user_id,),
    ).fetchall())

    inst_id = active_institution_id or user.get("institution_id") or DEFAULT_INSTITUTION_ID
    active_mem = next((m for m in memberships if m["institution_id"] == inst_id), None)
    effective_role = (active_mem["role"] if active_mem else user["role"])
    custom_role_id = (active_mem["custom_role_id"] if active_mem else user.get("custom_role_id"))
    department_id = (active_mem.get("department_id") if active_mem else None)

    custom_role = None
    custom_perms: list[str] | None = None
    if custom_role_id:
        custom_role = row(conn.execute(
            "SELECT * FROM custom_roles WHERE id = ? AND institution_id = ?",
            (custom_role_id, inst_id),
        ).fetchone())
        if custom_role:
            try:
                custom_perms = json.loads(custom_role.get("permissions") or "[]")
            except (TypeError, ValueError):
                custom_perms = []

    perms = resolve_permissions(effective_role, custom_perms)
    inst = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (inst_id,)).fetchone())
    user["role"] = effective_role
    user["institution_id"] = inst_id
    user["custom_role_id"] = custom_role_id
    actor = Actor(
        user=user,
        institution=inst,
        active_institution_id=inst_id,
        active_role=effective_role,
        custom_role=custom_role,
        department_id=department_id,
        permissions=perms,
        memberships=memberships,
    )
    if effective_role == "STUDENT":
        actor.student = row(conn.execute(
            "SELECT * FROM students WHERE user_id = ? AND institution_id = ?",
            (user_id, inst_id),
        ).fetchone())
    elif effective_role == "FACULTY":
        actor.faculty = row(conn.execute(
            "SELECT * FROM faculty WHERE user_id = ? AND institution_id = ?",
            (user_id, inst_id),
        ).fetchone())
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
            "SELECT user_id, expires_at, active_institution_id FROM auth_tokens WHERE token_hash = ?", (hash_token(token),)
        ).fetchone()
        if not tok or datetime.fromisoformat(tok["expires_at"]) < datetime.now(timezone.utc):
            raise HTTPException(401, "Your session has expired. Please sign in again.")
        actor = load_actor(conn, tok["user_id"], tok["active_institution_id"])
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


def has_permission(actor: Actor, permission: str) -> bool:
    return actor.is_super_admin or permission in actor.permissions


def require_permission(actor: Actor, permission: str) -> None:
    if not has_permission(actor, permission):
        raise HTTPException(403, f"Missing required permission: {permission}")


def require_college_mode(actor: Actor, feature: str = "This feature") -> None:
    """Reject College-only operations when the active institution is in SCHOOL mode."""
    inst_type = (actor.institution or {}).get("institution_type")
    if inst_type == "SCHOOL":
        raise HTTPException(403, f"{feature} is only available in College mode.")


def require_school_mode(actor: Actor, feature: str = "This feature") -> None:
    """Reject School-only operations when the active institution is in COLLEGE mode."""
    inst_type = (actor.institution or {}).get("institution_type")
    if inst_type != "SCHOOL":
        raise HTTPException(403, f"{feature} is only available in School mode.")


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
        if actor.department_id:
            sub = conn.execute("SELECT department_id FROM subjects WHERE id = ?", (cls["subject_id"],)).fetchone()
            if not sub or sub[0] != actor.department_id:
                raise HTTPException(403, "You can only manage classes in your assigned department.")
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
        if actor.department_id and stu.get("department_id") != actor.department_id:
            raise HTTPException(403, "You can only access students in your assigned department.")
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
