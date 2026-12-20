"""Institution custom roles, granular permissions, memberships, and invite codes."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, rows, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..permissions import ALL_PERMISSION_KEYS, PERMISSION_CATALOG, ROLE_PRESETS
from ..services import log_audit

router = APIRouter(prefix="/api", tags=["roles"])


class CustomRoleIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=200)
    base_role: Literal["ADMIN", "FACULTY", "STUDENT"] = "ADMIN"
    permissions: list[str] = Field(default_factory=list)


class AssignRoleIn(BaseModel):
    user_id: str = Field(min_length=1, max_length=80)
    custom_role_id: str | None = None
    department_id: str | None = None


class CreateInviteIn(BaseModel):
    role: Literal["ADMIN", "FACULTY", "STUDENT"] = "FACULTY"
    custom_role_id: str | None = None
    expires_days: int = Field(default=14, ge=1, le=90)
    max_uses: int = Field(default=25, ge=1, le=500)


class AddMemberIn(BaseModel):
    email: str = Field(min_length=3, max_length=120)
    role: Literal["ADMIN", "FACULTY", "STUDENT"] = "FACULTY"
    custom_role_id: str | None = None
    department_id: str | None = None
    employee_id: str | None = Field(default=None, max_length=30)


@router.get("/roles")
def list_roles(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        roles_list = rows(
            conn.execute(
                "SELECT * FROM custom_roles WHERE institution_id = ? ORDER BY created_at ASC",
                (actor.institution_id,),
            ).fetchall()
        )
        for r in roles_list:
            try:
                r["permissions"] = json.loads(r.get("permissions") or "[]")
            except (TypeError, ValueError):
                r["permissions"] = []
        members = rows(
            conn.execute(
                """SELECT m.id, m.user_id, m.role, m.custom_role_id, m.department_id, m.status,
                          u.name, u.email, cr.name AS custom_role_name
                   FROM institution_memberships m
                   JOIN users u ON u.id = m.user_id
                   LEFT JOIN custom_roles cr ON cr.id = m.custom_role_id
                   WHERE m.institution_id = ?
                   ORDER BY u.name""",
                (actor.institution_id,),
            ).fetchall()
        )
        invites = rows(
            conn.execute(
                """SELECT inv.*, cr.name AS custom_role_name
                   FROM institution_invites inv
                   LEFT JOIN custom_roles cr ON cr.id = inv.custom_role_id
                   WHERE inv.institution_id = ?
                   ORDER BY inv.created_at DESC""",
                (actor.institution_id,),
            ).fetchall()
        )
        audit_logs = rows(
            conn.execute(
                """SELECT id, actor_name, actor_role, action, reason, created_at
                   FROM audit_logs
                   WHERE institution_id = ?
                     AND action IN (
                         'CUSTOM_ROLE_CREATED', 'CUSTOM_ROLE_UPDATED', 'CUSTOM_ROLE_DELETED',
                         'ROLE_ASSIGNED', 'MEMBERSHIP_ADDED', 'MEMBERSHIP_STATUS_CHANGED',
                         'INVITE_CREATED', 'INVITE_REVOKED'
                     )
                   ORDER BY created_at DESC LIMIT 50""",
                (actor.institution_id,),
            ).fetchall()
        )
    return {
        "roles": roles_list,
        "catalog": PERMISSION_CATALOG,
        "presets": ROLE_PRESETS,
        "members": members,
        "invites": invites,
        "audit_logs": audit_logs,
    }


@router.post("/roles")
def create_role(body: CustomRoleIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    invalid = [p for p in body.permissions if p not in ALL_PERMISSION_KEYS]
    if invalid:
        raise HTTPException(400, f"Unknown permission keys: {', '.join(invalid)}")
    rid = new_id("role")
    clean_perms = sorted(set(body.permissions))
    with transaction() as conn:
        if conn.execute(
            "SELECT 1 FROM custom_roles WHERE institution_id = ? AND name = ? COLLATE NOCASE",
            (actor.institution_id, body.name.strip()),
        ).fetchone():
            raise HTTPException(409, f"Role '{body.name.strip()}' already exists.")
        conn.execute(
            """INSERT INTO custom_roles (id, institution_id, name, description, base_role, permissions, is_system, created_at)
               VALUES (?,?,?,?,?,?,0,?)""",
            (rid, actor.institution_id, body.name.strip(), body.description.strip(), body.base_role, json.dumps(clean_perms), now_iso()),
        )
        log_audit(conn, actor, "CUSTOM_ROLE_CREATED", reason=f"{body.name.strip()} ({len(clean_perms)} perms)", institution_id=actor.institution_id)
        created = row(conn.execute("SELECT * FROM custom_roles WHERE id = ?", (rid,)).fetchone())
    created["permissions"] = clean_perms
    return created


@router.put("/roles/{role_id}")
def update_role(role_id: str, body: CustomRoleIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    invalid = [p for p in body.permissions if p not in ALL_PERMISSION_KEYS]
    if invalid:
        raise HTTPException(400, f"Unknown permission keys: {', '.join(invalid)}")
    clean_perms = sorted(set(body.permissions))
    with transaction() as conn:
        existing = row(
            conn.execute("SELECT * FROM custom_roles WHERE id = ? AND institution_id = ?", (role_id, actor.institution_id)).fetchone()
        )
        if not existing:
            raise HTTPException(404, "Custom role not found.")
        conn.execute(
            "UPDATE custom_roles SET name = ?, description = ?, base_role = ?, permissions = ? WHERE id = ?",
            (body.name.strip(), body.description.strip(), body.base_role, json.dumps(clean_perms), role_id),
        )
        log_audit(conn, actor, "CUSTOM_ROLE_UPDATED", reason=body.name.strip(), institution_id=actor.institution_id)
        updated = row(conn.execute("SELECT * FROM custom_roles WHERE id = ?", (role_id,)).fetchone())
    updated["permissions"] = clean_perms
    return updated


@router.delete("/roles/{role_id}")
def delete_role(role_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    with transaction() as conn:
        existing = row(
            conn.execute("SELECT * FROM custom_roles WHERE id = ? AND institution_id = ?", (role_id, actor.institution_id)).fetchone()
        )
        if not existing:
            raise HTTPException(404, "Custom role not found.")
        conn.execute("UPDATE institution_memberships SET custom_role_id = NULL WHERE custom_role_id = ?", (role_id,))
        conn.execute("UPDATE users SET custom_role_id = NULL WHERE custom_role_id = ?", (role_id,))
        conn.execute("DELETE FROM custom_roles WHERE id = ?", (role_id,))
        log_audit(conn, actor, "CUSTOM_ROLE_DELETED", reason=existing["name"], institution_id=actor.institution_id)
    return {"ok": True}


@router.post("/roles/assign")
def assign_role(body: AssignRoleIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    with transaction() as conn:
        mem = row(
            conn.execute(
                "SELECT * FROM institution_memberships WHERE user_id = ? AND institution_id = ?",
                (body.user_id, actor.institution_id),
            ).fetchone()
        )
        if not mem:
            raise HTTPException(404, "User is not a member of this institution.")
        new_base_role = mem["role"]
        if body.custom_role_id:
            cr = row(
                conn.execute(
                    "SELECT * FROM custom_roles WHERE id = ? AND institution_id = ?",
                    (body.custom_role_id, actor.institution_id),
                ).fetchone()
            )
            if not cr:
                raise HTTPException(404, "Custom role not found.")
            new_base_role = cr["base_role"]
        conn.execute(
            "UPDATE institution_memberships SET custom_role_id = ?, role = ?, department_id = ? WHERE id = ?",
            (body.custom_role_id, new_base_role, body.department_id, mem["id"]),
        )
        conn.execute(
            "UPDATE users SET custom_role_id = ?, role = ? WHERE id = ? AND institution_id = ?",
            (body.custom_role_id, new_base_role, body.user_id, actor.institution_id),
        )
        log_audit(conn, actor, "ROLE_ASSIGNED", reason=f"user={body.user_id}, role={body.custom_role_id or new_base_role}", institution_id=actor.institution_id)
    return {"ok": True}


@router.post("/memberships")
def add_member_by_email(body: AddMemberIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    email = body.email.strip()
    with transaction() as conn:
        user = row(conn.execute("SELECT id, name, email FROM users WHERE email = ? COLLATE NOCASE LIMIT 1", (email,)).fetchone())
        if not user:
            raise HTTPException(404, f"No account found with email {email}.")
        role_to_assign = body.role
        if body.custom_role_id:
            cr = row(conn.execute("SELECT base_role FROM custom_roles WHERE id = ? AND institution_id = ?", (body.custom_role_id, actor.institution_id)).fetchone())
            if not cr:
                raise HTTPException(404, "Custom role not found.")
            role_to_assign = cr["base_role"]
        existing = conn.execute(
            "SELECT id FROM institution_memberships WHERE user_id = ? AND institution_id = ?",
            (user["id"], actor.institution_id),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE institution_memberships SET role = ?, custom_role_id = ?, department_id = ?, status = 'ACTIVE' WHERE id = ?",
                (role_to_assign, body.custom_role_id, body.department_id, existing["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO institution_memberships
                   (id, user_id, institution_id, role, custom_role_id, department_id, is_default, status, created_at)
                   VALUES (?,?,?,?,?,?,0,'ACTIVE',?)""",
                (new_id("mem"), user["id"], actor.institution_id, role_to_assign, body.custom_role_id, body.department_id, now_iso()),
            )
        if role_to_assign == "FACULTY" and not conn.execute(
            "SELECT 1 FROM faculty WHERE user_id = ? AND institution_id = ?",
            (user["id"], actor.institution_id),
        ).fetchone():
            emp = (body.employee_id or "").strip()
            if not emp:
                n = conn.execute("SELECT COUNT(*) FROM faculty WHERE institution_id = ?", (actor.institution_id,)).fetchone()[0] + 101
                while conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? AND institution_id = ?", (f"EMP-{n}", actor.institution_id)).fetchone():
                    n += 1
                emp = f"EMP-{n}"
            elif conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? COLLATE NOCASE AND institution_id = ?", (emp, actor.institution_id)).fetchone():
                raise HTTPException(409, f"Employee ID {emp} already exists in this institution.")
            conn.execute(
                """INSERT INTO faculty (id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id)
                   VALUES (?,?,?,?,?,?,?,NULL,?)""",
                (new_id("fac"), user["id"], user["name"], user["email"], body.department_id or "dept-general", emp, "Visiting Faculty", actor.institution_id),
            )
        elif role_to_assign == "STUDENT" and not conn.execute(
            "SELECT 1 FROM students WHERE user_id = ? AND institution_id = ?",
            (user["id"], actor.institution_id),
        ).fetchone():
            n = conn.execute("SELECT COUNT(*) FROM students WHERE institution_id = ?", (actor.institution_id,)).fetchone()[0] + 1
            while conn.execute("SELECT 1 FROM students WHERE enrollment_number = ? AND institution_id = ?", (f"MEM-{n:04d}", actor.institution_id)).fetchone():
                n += 1
            conn.execute(
                """INSERT INTO students (id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar, institution_id)
                   VALUES (?,?,?,?,?,?,?,?,?,NULL,?)""",
                (new_id("stu"), user["id"], user["name"], user["email"], str(n), f"MEM-{n:04d}", body.department_id or "dept-general", 1, "A", actor.institution_id),
            )
        log_audit(conn, actor, "MEMBERSHIP_ADDED", reason=f"{email} as {role_to_assign}", institution_id=actor.institution_id)
    return {"ok": True, "user_id": user["id"], "role": role_to_assign}


@router.get("/join-code")
def get_institution_join_code(actor: Actor = Depends(current_actor)):
    """Return the active shared join code (JOIN-...) for this institution, if one exists."""
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        inv = row(conn.execute(
            """SELECT id, code, expires_at, max_uses, uses_count, created_at
               FROM institution_invites
               WHERE institution_id = ? AND code LIKE 'JOIN-%' AND expires_at > ?
               ORDER BY created_at DESC LIMIT 1""",
            (actor.institution_id, now_iso()),
        ).fetchone())
    return {"join_code": inv}


@router.post("/join-code")
def generate_institution_join_code(actor: Actor = Depends(current_actor)):
    """Generate (or rotate) a single shared join code usable by all students and faculty of this institution."""
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    code = f"JOIN-{secrets.token_hex(3).upper()}"
    expires_at = (datetime.now() + timedelta(days=365)).isoformat(timespec="seconds")
    inv_id = new_id("inv")
    with transaction() as conn:
        conn.execute(
            "DELETE FROM institution_invites WHERE institution_id = ? AND code LIKE 'JOIN-%'",
            (actor.institution_id,),
        )
        conn.execute(
            """INSERT INTO institution_invites
               (id, institution_id, code, role, custom_role_id, expires_at, max_uses, uses_count, created_by, created_at)
               VALUES (?,?,?, 'STUDENT', NULL, ?, 100000, 0, ?, ?)""",
            (inv_id, actor.institution_id, code, expires_at, actor.user["id"], now_iso()),
        )
        log_audit(conn, actor, "JOIN_CODE_GENERATED", reason=code, institution_id=actor.institution_id)
        created = row(conn.execute("SELECT id, code, expires_at, max_uses, uses_count, created_at FROM institution_invites WHERE id = ?", (inv_id,)).fetchone())
    return {"join_code": created}


@router.post("/invites")
def create_invite(body: CreateInviteIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    code = f"INV-{secrets.token_hex(4).upper()}"
    expires_at = (datetime.now() + timedelta(days=body.expires_days)).isoformat(timespec="seconds")
    inv_id = new_id("inv")
    with transaction() as conn:
        role_to_assign = body.role
        if body.custom_role_id:
            cr = row(conn.execute("SELECT base_role FROM custom_roles WHERE id = ? AND institution_id = ?", (body.custom_role_id, actor.institution_id)).fetchone())
            if not cr:
                raise HTTPException(404, "Custom role not found.")
            role_to_assign = cr["base_role"]
        conn.execute(
            """INSERT INTO institution_invites
               (id, institution_id, code, role, custom_role_id, expires_at, max_uses, uses_count, created_by, created_at)
               VALUES (?,?,?,?,?,?,?,0,?,?)""",
            (inv_id, actor.institution_id, code, role_to_assign, body.custom_role_id, expires_at, body.max_uses, actor.user["id"], now_iso()),
        )
        log_audit(conn, actor, "INVITE_CREATED", reason=f"{code} ({role_to_assign})", institution_id=actor.institution_id)
        created = row(conn.execute("SELECT * FROM institution_invites WHERE id = ?", (inv_id,)).fetchone())
    return created


class MembershipStatusIn(BaseModel):
    status: Literal["ACTIVE", "SUSPENDED"]


@router.patch("/memberships/{membership_id}")
def update_membership_status(membership_id: str, body: MembershipStatusIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    with transaction() as conn:
        mem = row(
            conn.execute(
                "SELECT * FROM institution_memberships WHERE id = ? AND institution_id = ?",
                (membership_id, actor.institution_id),
            ).fetchone()
        )
        if not mem:
            raise HTTPException(404, "Membership not found.")
        if mem["user_id"] == actor.user["id"] and body.status == "SUSPENDED":
            raise HTTPException(400, "You cannot suspend your own membership.")
        conn.execute("UPDATE institution_memberships SET status = ? WHERE id = ?", (body.status, membership_id))
        if body.status == "SUSPENDED":
            conn.execute(
                "DELETE FROM auth_tokens WHERE user_id = ? AND active_institution_id = ?",
                (mem["user_id"], actor.institution_id),
            )
        log_audit(conn, actor, "MEMBERSHIP_STATUS_CHANGED", reason=f"user={mem['user_id']} -> {body.status}", institution_id=actor.institution_id)
    return {"ok": True, "status": body.status}


@router.delete("/invites/{invite_id}")
def revoke_invite(invite_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "roles.manage")
    with transaction() as conn:
        existing = row(
            conn.execute("SELECT code FROM institution_invites WHERE id = ? AND institution_id = ?", (invite_id, actor.institution_id)).fetchone()
        )
        if not existing:
            raise HTTPException(404, "Invitation not found.")
        conn.execute("DELETE FROM institution_invites WHERE id = ?", (invite_id,))
        log_audit(conn, actor, "INVITE_REVOKED", reason=existing["code"], institution_id=actor.institution_id)
    return {"ok": True}
