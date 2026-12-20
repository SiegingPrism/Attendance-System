from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..config import settings
from ..seed import DEMO_ADMIN_PASSWORD, DEMO_FACULTY_PASSWORD, DEMO_STUDENT_PASSWORD, DEMO_SUPERADMIN_PASSWORD
from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, load_actor
from ..security import (
    clear_login_failures, hash_password, hash_token, login_locked, new_session_token,
    record_login_failure, verify_password,
)
from ..totp import generate_totp_secret, provisioning_uri, verify_totp

router = APIRouter(prefix="/api/auth", tags=["auth"])


DEMO_PASSWORDS = {DEMO_ADMIN_PASSWORD, DEMO_FACULTY_PASSWORD, DEMO_STUDENT_PASSWORD, DEMO_SUPERADMIN_PASSWORD}


class LoginIn(BaseModel):
    identifier: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=200)
    role: str | None = None  # optional: reject a login made from the wrong portal tab
    institution_code: str | None = Field(default=None, max_length=40)
    totp_code: str | None = Field(default=None, max_length=12)


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


def _resolve_user_id(conn, identifier: str, institution_id: str | None = None) -> str | None:
    ident = identifier.strip()
    inst_clause = " AND institution_id = ?" if institution_id else ""
    inst_params = (institution_id,) if institution_id else ()

    def _pick_unique(rows_found: list) -> str | None:
        ids = {r[0] for r in rows_found}
        if len(ids) == 1:
            return next(iter(ids))
        if len(ids) > 1:
            raise HTTPException(
                400,
                "Multiple accounts match this ID across institutions. Please enter your Institution Code to sign in.",
            )
        return None

    res = _pick_unique(conn.execute(f"SELECT id FROM users WHERE email = ? COLLATE NOCASE{inst_clause}", (ident, *inst_params)).fetchall())
    if res:
        return res
    res = _pick_unique(conn.execute(f"SELECT user_id FROM faculty WHERE employee_id = ? COLLATE NOCASE{inst_clause}", (ident, *inst_params)).fetchall())
    if res:
        return res
    res = _pick_unique(conn.execute(f"SELECT user_id FROM students WHERE enrollment_number = ? COLLATE NOCASE{inst_clause}", (ident, *inst_params)).fetchall())
    if res:
        return res
    # Roll numbers repeat across divisions, so only accept one that is unique.
    found = conn.execute(f"SELECT user_id FROM students WHERE roll_number = ?{inst_clause}", (ident, *inst_params)).fetchall()
    if len(found) == 1:
        return found[0][0]
    return None


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        settings.session_cookie, token, httponly=True, samesite="strict", secure=settings.cookie_secure,
        max_age=settings.session_hours * 3600, path="/",
    )


@router.get("/institution-branding")
def get_institution_branding(code: str = ""):
    """Public unauthenticated branding lookup so the login page can show an institution's logo and theme."""
    cleaned = code.strip()
    if not cleaned:
        raise HTTPException(400, "Institution code is required.")
    with transaction(write=False) as conn:
        inst = row(conn.execute(
            """SELECT id, name, code, institution_type, primary_color, logo_url, status
               FROM institutions WHERE code = ? COLLATE NOCASE""",
            (cleaned,),
        ).fetchone())
    if not inst or inst.get("status") == "SUSPENDED":
        raise HTTPException(404, "Institution not found.")
    return {
        "name": inst["name"],
        "code": inst["code"],
        "institution_type": inst["institution_type"],
        "primary_color": inst.get("primary_color") or "#2563eb",
        "logo_url": inst.get("logo_url") or "",
    }


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response):
    key = f"{body.identifier.strip().lower()}|{request.client.host if request.client else ''}"
    wait = login_locked(key)
    if wait:
        raise HTTPException(429, f"Too many failed attempts. Try again in {wait} seconds.")
    with transaction() as conn:
        inst_id: str | None = None
        if body.institution_code and body.institution_code.strip():
            inst_row = conn.execute(
                "SELECT id, status FROM institutions WHERE code = ? COLLATE NOCASE",
                (body.institution_code.strip(),),
            ).fetchone()
            if not inst_row:
                record_login_failure(key)
                raise HTTPException(401, "Invalid institution code or credentials.")
            inst_id = inst_row["id"]
        elif settings.require_institution_code:
            raise HTTPException(400, "Institution Code is required to sign in.")
        user_id = _resolve_user_id(conn, body.identifier, inst_id)
        stored = conn.execute("SELECT password_hash, role, totp_secret, totp_enabled FROM users WHERE id = ?", (user_id,)).fetchone() if user_id else None
        if (settings.production and body.password in DEMO_PASSWORDS) or not stored or not verify_password(body.password, stored["password_hash"]):
            record_login_failure(key)
            raise HTTPException(401, "Incorrect ID or password.")
        if stored["totp_enabled"] and stored["totp_secret"]:
            if not body.totp_code:
                raise HTTPException(401, "Two-factor authentication code required.")
            if not verify_totp(stored["totp_secret"], body.totp_code):
                record_login_failure(key)
                raise HTTPException(401, "Invalid two-factor authentication code.")
        if body.role and body.role != stored["role"] and not (body.role == "ADMIN" and stored["role"] == "SUPER_ADMIN"):
            role_name = stored["role"].title()
            raise HTTPException(403, f"This is a {role_name} account. Use the {role_name} tab to sign in.")
        actor = load_actor(conn, user_id)
        if not actor.is_super_admin and actor.institution and actor.institution.get("status") == "SUSPENDED":
            raise HTTPException(403, "This institution is currently suspended.")
        raw, token_hash, expires = new_session_token()
        conn.execute("DELETE FROM auth_tokens WHERE expires_at < ?", (datetime.now(timezone.utc).isoformat(),))
        conn.execute(
            "INSERT INTO auth_tokens(token_hash, user_id, created_at, expires_at, active_institution_id) VALUES (?,?,?,?,?)",
            (token_hash, user_id, now_iso(), expires, actor.institution_id),
        )
    clear_login_failures(key)
    _set_cookie(response, raw)
    return {
        "user": actor.user,
        "student_id": actor.student["id"] if actor.student else None,
        "faculty_id": actor.faculty["id"] if actor.faculty else None,
        "institution": actor.institution,
        "custom_role": actor.custom_role,
        "permissions": sorted(actor.permissions),
        "memberships": actor.memberships,
    }


@router.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(settings.session_cookie)
    if token:
        with transaction() as conn:
            conn.execute("DELETE FROM auth_tokens WHERE token_hash = ?", (hash_token(token),))
    response.delete_cookie(settings.session_cookie, path="/")
    return {"ok": True}


@router.get("/me")
def me(actor: Actor = Depends(current_actor)):
    return {
        "user": actor.user,
        "student_id": actor.student["id"] if actor.student else None,
        "faculty_id": actor.faculty["id"] if actor.faculty else None,
        "institution": actor.institution,
        "custom_role": actor.custom_role,
        "permissions": sorted(actor.permissions),
        "memberships": actor.memberships,
    }


class SwitchInstitutionIn(BaseModel):
    institution_id: str = Field(min_length=1, max_length=80)


@router.post("/switch-institution")
def switch_institution(body: SwitchInstitutionIn, request: Request, actor: Actor = Depends(current_actor)):
    token = request.cookies.get(settings.session_cookie)
    if not token:
        auth = request.headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        raise HTTPException(401, "Not signed in.")
    with transaction() as conn:
        mem = row(
            conn.execute(
                """SELECT m.*, i.status AS institution_status
                   FROM institution_memberships m
                   JOIN institutions i ON i.id = m.institution_id
                   WHERE m.user_id = ? AND m.institution_id = ? AND m.status = 'ACTIVE'""",
                (actor.user["id"], body.institution_id),
            ).fetchone()
        )
        if not mem:
            raise HTTPException(403, "You do not have an active membership in that institution.")
        if mem.get("institution_status") == "SUSPENDED" and not actor.is_super_admin:
            raise HTTPException(403, "This institution is currently suspended.")
        conn.execute(
            "UPDATE auth_tokens SET active_institution_id = ? WHERE token_hash = ?",
            (body.institution_id, hash_token(token)),
        )
        updated = load_actor(conn, actor.user["id"], body.institution_id)
        if not updated:
            raise HTTPException(401, "Account no longer exists.")
        if updated.role == "STUDENT" and not updated.student:
            raise HTTPException(403, "Student profile missing for this institution.")
        if updated.role == "FACULTY" and not updated.faculty:
            raise HTTPException(403, "Faculty profile missing for this institution.")
    return {
        "user": updated.user,
        "student_id": updated.student["id"] if updated.student else None,
        "faculty_id": updated.faculty["id"] if updated.faculty else None,
        "institution": updated.institution,
        "custom_role": updated.custom_role,
        "permissions": sorted(updated.permissions),
        "memberships": updated.memberships,
    }


class AcceptInviteIn(BaseModel):
    code: str = Field(min_length=4, max_length=40)


@router.post("/accept-invite")
def accept_invite(body: AcceptInviteIn, actor: Actor = Depends(current_actor)):
    code = body.code.strip().upper()
    with transaction() as conn:
        inv = row(
            conn.execute(
                """SELECT inv.*, i.status AS institution_status, i.name AS institution_name
                   FROM institution_invites inv
                   JOIN institutions i ON i.id = inv.institution_id
                   WHERE inv.code = ? COLLATE NOCASE""",
                (code,),
            ).fetchone()
        )
        if not inv or inv["expires_at"] <= now_iso():
            raise HTTPException(404, "Invitation code is invalid or expired.")
        if inv.get("institution_status") == "SUSPENDED":
            raise HTTPException(403, "This institution is currently suspended.")
        if inv["uses_count"] >= inv["max_uses"]:
            raise HTTPException(409, "This invitation code has reached its maximum uses.")
        # Shared institution join codes (JOIN-...) preserve the user's existing role (never escalate to ADMIN).
        assigned_role = inv["role"]
        if inv["code"].upper().startswith("JOIN-"):
            assigned_role = actor.user["role"] if actor.user["role"] in ("STUDENT", "FACULTY") else "STUDENT"
        existing = conn.execute(
            "SELECT id FROM institution_memberships WHERE user_id = ? AND institution_id = ?",
            (actor.user["id"], inv["institution_id"]),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE institution_memberships SET role = ?, custom_role_id = ?, status = 'ACTIVE' WHERE id = ?",
                (assigned_role, inv.get("custom_role_id"), existing["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO institution_memberships
                   (id, user_id, institution_id, role, custom_role_id, is_default, status, created_at)
                   VALUES (?,?,?,?,?,0,'ACTIVE',?)""",
                (new_id("mem"), actor.user["id"], inv["institution_id"], assigned_role, inv.get("custom_role_id"), now_iso()),
            )
        conn.execute("UPDATE institution_invites SET uses_count = uses_count + 1 WHERE id = ?", (inv["id"],))
        if assigned_role == "FACULTY" and not conn.execute(
            "SELECT 1 FROM faculty WHERE user_id = ? AND institution_id = ?",
            (actor.user["id"], inv["institution_id"]),
        ).fetchone():
            n = conn.execute("SELECT COUNT(*) FROM faculty WHERE institution_id = ?", (inv["institution_id"],)).fetchone()[0] + 101
            while conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? AND institution_id = ?", (f"MEM-EMP-{n}", inv["institution_id"])).fetchone():
                n += 1
            conn.execute(
                """INSERT INTO faculty (id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id)
                   VALUES (?,?,?,?,?,?,?,NULL,?)""",
                (new_id("fac"), actor.user["id"], actor.user["name"], actor.user["email"], "dept-general", f"MEM-EMP-{n}", "Visiting Faculty", inv["institution_id"]),
            )
        elif assigned_role == "STUDENT" and not conn.execute(
            "SELECT 1 FROM students WHERE user_id = ? AND institution_id = ?",
            (actor.user["id"], inv["institution_id"]),
        ).fetchone():
            n = conn.execute("SELECT COUNT(*) FROM students WHERE institution_id = ?", (inv["institution_id"],)).fetchone()[0] + 1
            while conn.execute("SELECT 1 FROM students WHERE enrollment_number = ? AND institution_id = ?", (f"MEM-{n:04d}", inv["institution_id"])).fetchone():
                n += 1
            conn.execute(
                """INSERT INTO students (id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar, institution_id)
                   VALUES (?,?,?,?,?,?,?,?,?,NULL,?)""",
                (new_id("stu"), actor.user["id"], actor.user["name"], actor.user["email"], str(n), f"MEM-{n:04d}", "dept-general", 1, "A", inv["institution_id"]),
            )
        updated = load_actor(conn, actor.user["id"], actor.institution_id)
    return {
        "joined_institution_id": inv["institution_id"],
        "joined_institution_name": inv["institution_name"],
        "memberships": updated.memberships,
    }


@router.post("/default-institution")
def set_default_institution(body: SwitchInstitutionIn, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        mem = row(
            conn.execute(
                """SELECT m.id, m.role, m.custom_role_id, i.status AS institution_status
                   FROM institution_memberships m
                   JOIN institutions i ON i.id = m.institution_id
                   WHERE m.user_id = ? AND m.institution_id = ? AND m.status = 'ACTIVE'""",
                (actor.user["id"], body.institution_id),
            ).fetchone()
        )
        if not mem:
            raise HTTPException(403, "You do not have an active membership in that institution.")
        if mem.get("institution_status") == "SUSPENDED" and not actor.is_super_admin:
            raise HTTPException(403, "This institution is currently suspended.")
        conn.execute("UPDATE institution_memberships SET is_default = 0 WHERE user_id = ?", (actor.user["id"],))
        conn.execute("UPDATE institution_memberships SET is_default = 1 WHERE id = ?", (mem["id"],))
        conn.execute(
            "UPDATE users SET institution_id = ?, role = ?, custom_role_id = ? WHERE id = ?",
            (body.institution_id, mem["role"], mem.get("custom_role_id"), actor.user["id"]),
        )
        updated = load_actor(conn, actor.user["id"], actor.institution_id)
    return {"ok": True, "default_institution_id": body.institution_id, "memberships": updated.memberships}


class TotpVerifyIn(BaseModel):
    code: str = Field(min_length=6, max_length=12)


class TotpDisableIn(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=12)


@router.post("/2fa/setup")
def setup_2fa(actor: Actor = Depends(current_actor)):
    secret = generate_totp_secret()
    with transaction() as conn:
        conn.execute("UPDATE users SET totp_secret = ?, totp_enabled = 0 WHERE id = ?", (secret, actor.user["id"]))
    return {"secret": secret, "otpauth_uri": provisioning_uri(secret, actor.user["email"])}


@router.post("/2fa/verify")
def verify_2fa_setup(body: TotpVerifyIn, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        stored = conn.execute("SELECT totp_secret FROM users WHERE id = ?", (actor.user["id"],)).fetchone()
        if not stored or not stored["totp_secret"]:
            raise HTTPException(400, "Start 2FA setup first.")
        if not verify_totp(stored["totp_secret"], body.code):
            raise HTTPException(400, "Invalid 6-digit verification code.")
        conn.execute("UPDATE users SET totp_enabled = 1 WHERE id = ?", (actor.user["id"],))
    return {"ok": True, "totp_enabled": True}


@router.post("/2fa/disable")
def disable_2fa(body: TotpDisableIn, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        stored = conn.execute("SELECT password_hash, totp_secret, totp_enabled FROM users WHERE id = ?", (actor.user["id"],)).fetchone()
        if not stored or not verify_password(body.password, stored["password_hash"]):
            raise HTTPException(400, "Current password is incorrect.")
        if stored["totp_enabled"] and stored["totp_secret"] and not verify_totp(stored["totp_secret"], body.code or ""):
            raise HTTPException(400, "Valid 2FA code required to disable two-factor authentication.")
        conn.execute("UPDATE users SET totp_secret = NULL, totp_enabled = 0 WHERE id = ?", (actor.user["id"],))
    return {"ok": True, "totp_enabled": False}


@router.post("/change-password")
def change_password(body: ChangePasswordIn, request: Request, actor: Actor = Depends(current_actor)):
    if settings.production and body.new_password in DEMO_PASSWORDS:
        raise HTTPException(400, "Choose a password other than a demo password.")
    with transaction() as conn:
        stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (actor.user["id"],)).fetchone()
        if not verify_password(body.current_password, stored["password_hash"]):
            raise HTTPException(400, "Current password is incorrect.")
        if body.new_password == body.current_password or verify_password(body.new_password, stored["password_hash"]):
            raise HTTPException(400, "New password must be different from your current password.")
        conn.execute(
            "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
            (hash_password(body.new_password), actor.user["id"]),
        )
        # Sign out every other device.
        current = request.cookies.get(settings.session_cookie) or ""
        conn.execute(
            "DELETE FROM auth_tokens WHERE user_id = ? AND token_hash != ?", (actor.user["id"], hash_token(current))
        )
    return {"ok": True}
