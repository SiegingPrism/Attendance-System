"""Platform-level Super Admin endpoints for managing institutions and admins."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field

from ..db import DEFAULT_INSTITUTION_ID, ensure_user_memberships, new_id, now_iso, row, rows, transaction
from ..deps import Actor, current_actor, require_roles
from ..security import hash_password
from ..services import log_audit

router = APIRouter(prefix="/api/super-admin", tags=["super-admin"])


class CreateInstitutionIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    code: str = Field(min_length=2, max_length=40)
    institution_type: Literal["SCHOOL", "COLLEGE"] = "COLLEGE"
    plan: Literal["STARTER", "PROFESSIONAL", "ENTERPRISE"] = "PROFESSIONAL"
    address: str = Field(default="", max_length=300)
    primary_color: str = Field(default="#2563eb", max_length=20)
    admin_name: str = Field(min_length=2, max_length=120)
    admin_email: EmailStr
    admin_password: str = Field(min_length=8, max_length=200)


class UpdateInstitutionIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    institution_type: Literal["SCHOOL", "COLLEGE"] | None = None
    status: Literal["PENDING", "ACTIVE", "SUSPENDED"] | None = None
    plan: Literal["STARTER", "PROFESSIONAL", "ENTERPRISE"] | None = None
    address: str | None = Field(default=None, max_length=300)
    primary_color: str | None = Field(default=None, max_length=20)
    min_attendance_threshold: float | None = Field(default=None, ge=0.5, le=1.0)


class AssignAdminIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)


@router.get("/overview")
def super_admin_overview(actor: Actor = Depends(current_actor)):
    require_roles(actor, "SUPER_ADMIN")
    with transaction(write=False) as conn:
        insts = rows(conn.execute("SELECT * FROM institutions ORDER BY created_at DESC").fetchall())
        stu_counts = dict(conn.execute("SELECT institution_id, COUNT(*) FROM students GROUP BY institution_id").fetchall())
        fac_counts = dict(conn.execute("SELECT institution_id, COUNT(*) FROM faculty GROUP BY institution_id").fetchall())
        cls_counts = dict(conn.execute("SELECT institution_id, COUNT(*) FROM classes GROUP BY institution_id").fetchall())
        sess_counts = dict(conn.execute("SELECT institution_id, COUNT(*) FROM sessions GROUP BY institution_id").fetchall())
        rec_counts = dict(conn.execute("SELECT institution_id, COUNT(*) FROM records GROUP BY institution_id").fetchall())
        admin_rows = rows(
            conn.execute("SELECT id, name, email, institution_id, created_at FROM users WHERE role = 'ADMIN' ORDER BY name").fetchall()
        )
        admins_by_inst: dict[str, list[dict]] = {}
        for a in admin_rows:
            admins_by_inst.setdefault(a["institution_id"], []).append(a)
        for inst in insts:
            iid = inst["id"]
            inst["students_count"] = int(stu_counts.get(iid, 0))
            inst["faculty_count"] = int(fac_counts.get(iid, 0))
            inst["classes_count"] = int(cls_counts.get(iid, 0))
            inst["sessions_count"] = int(sess_counts.get(iid, 0))
            inst["records_count"] = int(rec_counts.get(iid, 0))
            inst["admins"] = admins_by_inst.get(iid, [])
        audit_logs = rows(conn.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT 100").fetchall())
    return {
        "institutions": insts,
        "totals": {
            "institutions": len(insts),
            "active_institutions": sum(1 for i in insts if i["status"] == "ACTIVE"),
            "students": sum(i["students_count"] for i in insts),
            "faculty": sum(i["faculty_count"] for i in insts),
            "records": sum(i["records_count"] for i in insts),
        },
        "audit_logs": audit_logs,
    }


@router.post("/institutions")
def create_institution(body: CreateInstitutionIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "SUPER_ADMIN")
    code = body.code.strip().upper()
    admin_email = str(body.admin_email).strip()
    ts = now_iso()
    inst_id = new_id("inst")
    admin_id = new_id("usr")
    dept_id = new_id("dept")
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM institutions WHERE code = ? COLLATE NOCASE", (code,)).fetchone():
            raise HTTPException(409, f"Institution code '{code}' is already in use.")
        if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (admin_email,)).fetchone():
            raise HTTPException(409, f"Admin email '{admin_email}' is already registered.")
        conn.execute(
            """INSERT INTO institutions
               (id, name, code, institution_type, status, plan, address, primary_color, timezone, min_attendance_threshold, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (inst_id, body.name.strip(), code, body.institution_type, "ACTIVE", body.plan, body.address.strip(), body.primary_color, "UTC", 0.75, ts),
        )
        conn.execute(
            "INSERT INTO departments(id, name, code, institution_id) VALUES (?,?,?,?)",
            (dept_id, "General Studies" if body.institution_type == "SCHOOL" else "Computer Engineering", "GEN" if body.institution_type == "SCHOOL" else "CE", inst_id),
        )
        conn.execute(
            "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,0,?,?)",
            (admin_id, body.admin_name.strip(), admin_email, "ADMIN", hash_password(body.admin_password), ts, inst_id),
        )
        log_audit(conn, actor, "INSTITUTION_CREATED", reason=f"{body.name.strip()} ({code}, {body.institution_type})", institution_id=inst_id)
        ensure_user_memberships(conn)
        created = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (inst_id,)).fetchone())
    return {"institution": created, "admin_email": admin_email}


@router.patch("/institutions/{institution_id}")
def update_institution(institution_id: str, body: UpdateInstitutionIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "SUPER_ADMIN")
    changes = body.model_dump(exclude_none=True)
    if institution_id == DEFAULT_INSTITUTION_ID and changes.get("status") == "SUSPENDED":
        raise HTTPException(400, "Cannot suspend the default platform demo institution.")
    with transaction() as conn:
        existing = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (institution_id,)).fetchone())
        if not existing:
            raise HTTPException(404, "Institution not found.")
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            conn.execute(f"UPDATE institutions SET {sets} WHERE id = ?", (*changes.values(), institution_id))
            if changes.get("status") == "SUSPENDED":
                conn.execute(
                    "DELETE FROM auth_tokens WHERE user_id IN (SELECT id FROM users WHERE institution_id = ?)",
                    (institution_id,),
                )
            log_audit(conn, actor, "INSTITUTION_UPDATED", reason=f"{existing['code']}: {changes}", institution_id=institution_id)
        return row(conn.execute("SELECT * FROM institutions WHERE id = ?", (institution_id,)).fetchone())


@router.post("/institutions/{institution_id}/admins")
def assign_institution_admin(institution_id: str, body: AssignAdminIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "SUPER_ADMIN")
    email = str(body.email).strip()
    uid = new_id("usr")
    with transaction() as conn:
        if not conn.execute("SELECT 1 FROM institutions WHERE id = ?", (institution_id,)).fetchone():
            raise HTTPException(404, "Institution not found.")
        if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
            raise HTTPException(409, f"Email '{email}' is already registered.")
        conn.execute(
            "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,0,?,?)",
            (uid, body.name.strip(), email, "ADMIN", hash_password(body.password), now_iso(), institution_id),
        )
        log_audit(conn, actor, "INSTITUTION_ADMIN_ASSIGNED", reason=f"{body.name.strip()} ({email})", institution_id=institution_id)
        ensure_user_memberships(conn)
    return {"id": uid, "name": body.name.strip(), "email": email, "institution_id": institution_id}


@router.get("/readiness")
def production_readiness(actor: Actor = Depends(current_actor)):
    """Phase 10 diagnostic endpoint reporting deployment readiness without exposing secrets."""
    import os
    from ..config import settings
    from ..db import use_postgres

    require_roles(actor, "SUPER_ADMIN")
    db_ok = True
    try:
        with transaction(write=False) as conn:
            conn.execute("SELECT 1").fetchone()
    except Exception:  # noqa: BLE001
        db_ok = False

    has_supabase_storage = bool(
        (os.getenv("SUPABASE_URL") or "").strip()
        and (os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
    )
    smtp_ok = bool(settings.smtp_host)
    webhook_ok = bool(settings.alert_webhook_url)
    sentry_ok = bool(settings.sentry_dsn)
    is_pg = use_postgres()

    warnings: list[str] = []
    if not is_pg:
        warnings.append("Using SQLite instead of PostgreSQL.")
    if not has_supabase_storage:
        warnings.append("SUPABASE_SERVICE_ROLE_KEY not configured; using PRIVATE_LOCAL storage.")
    if not (smtp_ok or webhook_ok):
        warnings.append("Neither SMTP_HOST nor ALERT_WEBHOOK_URL is configured.")
    if not sentry_ok:
        warnings.append("SENTRY_DSN is not configured.")

    return {
        "production_mode": bool(settings.production),
        "database": {"engine": "postgres" if is_pg else "sqlite", "connected": db_ok},
        "private_storage": {
            "backend": "SUPABASE_PRIVATE" if has_supabase_storage else "PRIVATE_LOCAL",
            "production_ready": has_supabase_storage,
        },
        "notifications": {"smtp_configured": smtp_ok, "webhook_configured": webhook_ok},
        "monitoring": {"sentry_configured": sentry_ok},
        "warnings": warnings,
        "ready": db_ok and is_pg and has_supabase_storage and (smtp_ok or webhook_ok),
    }
