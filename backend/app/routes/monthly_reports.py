"""Phase 9.9: Guardian Email Ownership Verification & Automated Monthly Reports."""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, get_institution_threshold, log_audit, status_credit

router = APIRouter(prefix="/api/monthly-reports", tags=["monthly-reports"])

MONTH_RE = r"^\d{4}-(0[1-9]|1[0-2])$"


class GuardianVerifyRequestIn(BaseModel):
    student_id: str
    guardian_email: EmailStr


class GuardianVerifyConfirmIn(BaseModel):
    token: str = Field(min_length=16, max_length=200)


class ScheduleIn(BaseModel):
    day_of_month: int = Field(default=1, ge=1, le=28)
    include_attendance: bool = True
    include_marks: bool = True
    include_workload: bool = True
    enabled: bool = True
    require_admin_approval: bool = True


class GenerateBatchIn(BaseModel):
    report_month: str = Field(pattern=MONTH_RE)


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _scope_key(department_id: str | None) -> str:
    return department_id or "__ALL__"


def _build_minimal_pdf(lines: list[str]) -> bytes:
    """Build a valid, lightweight single-page PDF document with plain text lines."""
    def _esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("latin-1", "replace").decode("latin-1")

    content_lines = ["BT", "/F1 11 Tf", "50 760 Td", "15 TL"]
    for i, line in enumerate(lines[:44]):
        if i == 0:
            content_lines.append(f"({_esc(line)}) Tj")
        else:
            content_lines.append(f"T* ({_esc(line)}) Tj")
    content_lines.append("ET")
    stream = "\n".join(content_lines).encode("latin-1")

    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _month_bounds(report_month: str) -> tuple[str, str]:
    y, m = int(report_month[:4]), int(report_month[5:7])
    start = f"{y:04d}-{m:02d}-01"
    if m == 12:
        nxt = datetime(y + 1, 1, 1)
    else:
        nxt = datetime(y, m + 1, 1)
    end = (nxt - timedelta(days=1)).date().isoformat()
    return start, end


# ── Guardian Email Ownership Verification ────────────────────────────────────


@router.post("/guardian-verifications")
def request_guardian_verification(body: GuardianVerifyRequestIn, actor: Actor = Depends(current_actor)):
    if actor.role == "STUDENT":
        if not actor.student or actor.student["id"] != body.student_id:
            raise HTTPException(403, "Students can only request verification for their own guardian.")
    elif actor.role in ("ADMIN", "SUPER_ADMIN"):
        if actor.role == "ADMIN":
            require_permission(actor, "students.manage")
    else:
        raise HTTPException(403, "Not authorized to request guardian verification.")

    email_clean = body.guardian_email.strip().lower()
    with transaction() as conn:
        stu = row(
            conn.execute(
                "SELECT id, name, email, department_id FROM students WHERE id = ? AND institution_id = ?",
                (body.student_id, actor.institution_id),
            ).fetchone()
        )
        if not stu:
            raise HTTPException(404, "Student not found in this institution.")
        if actor.role == "ADMIN" and actor.department_id and stu.get("department_id") != actor.department_id:
            raise HTTPException(403, "Student is outside your department.")
        if email_clean == (stu.get("email") or "").strip().lower():
            raise HTTPException(400, "Guardian email must be different from the student's own email address.")

        raw_token = secrets.token_urlsafe(24)
        vid = new_id("gvf")
        ts = now_iso()
        exp = (datetime.now() + timedelta(days=7)).isoformat(timespec="seconds")
        # Revoke prior pending/verified entries for the same student
        conn.execute(
            "UPDATE guardian_verifications SET status = 'REVOKED' WHERE institution_id = ? AND student_id = ? AND status IN ('PENDING','VERIFIED')",
            (actor.institution_id, stu["id"]),
        )
        conn.execute(
            """INSERT INTO guardian_verifications
               (id, institution_id, student_id, guardian_email, token_hash, status, expires_at, verified_at, created_at)
               VALUES (?,?,?,?,?, 'PENDING', ?, NULL, ?)""",
            (vid, actor.institution_id, stu["id"], email_clean, _hash_token(raw_token), exp, ts),
        )
        conn.execute(
            """INSERT INTO notifications
               (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                new_id("ntf"), stu["id"], email_clean, "GUARDIAN_VERIFY",
                "Verify Guardian Email — AttendPulse",
                f"Please confirm ownership of this guardian email for {stu['name']} using verification code: {raw_token} (expires {exp}).",
                "QUEUED", None, ts, actor.institution_id,
            ),
        )
        log_audit(conn, actor, "GUARDIAN_VERIFICATION_REQUESTED", reason=f"Student {stu['id']} -> {email_clean}")
    # Never return raw verification_token to the caller; it is delivered only to the guardian's inbox.
    return {"id": vid, "student_id": stu["id"], "guardian_email": email_clean, "status": "PENDING", "expires_at": exp}


@router.post("/guardian-verifications/confirm")
def confirm_guardian_verification(body: GuardianVerifyConfirmIn):
    """Atomically confirm guardian email ownership with the single-use verification token."""
    th = _hash_token(body.token.strip())
    ts = now_iso()
    with transaction() as conn:
        gv = row(
            conn.execute(
                "SELECT * FROM guardian_verifications WHERE token_hash = ?",
                (th,),
            ).fetchone()
        )
        if not gv:
            raise HTTPException(404, "Invalid verification token.")
        if gv["expires_at"] < ts:
            raise HTTPException(410, "Verification token has expired.")
        cur = conn.execute(
            """UPDATE guardian_verifications
               SET status = 'VERIFIED', verified_at = ?
               WHERE id = ? AND status = 'PENDING' AND expires_at >= ?""",
            (ts, gv["id"], ts),
        )
        if cur.rowcount != 1:
            raise HTTPException(409, "Verification token has already been used or revoked.")
        # Keep students_details.guardian_email in sync for convenience
        sd = row(conn.execute("SELECT details FROM students_details WHERE person_id = ? AND institution_id = ?", (gv["student_id"], gv["institution_id"])).fetchone())
        if sd:
            try:
                parsed = json.loads(sd["details"]) if isinstance(sd["details"], str) else dict(sd["details"])
            except (ValueError, TypeError):
                parsed = {}
            parsed["guardian_email"] = gv["guardian_email"]
            conn.execute(
                "UPDATE students_details SET details = ? WHERE person_id = ? AND institution_id = ?",
                (json.dumps(parsed), gv["student_id"], gv["institution_id"]),
            )
        else:
            conn.execute(
                "INSERT INTO students_details (person_id, institution_id, details) VALUES (?,?,?)",
                (gv["student_id"], gv["institution_id"], json.dumps({"guardian_email": gv["guardian_email"]})),
            )
    return {"ok": True, "id": gv["id"], "guardian_email": gv["guardian_email"], "status": "VERIFIED"}


@router.get("/guardian-verifications")
def list_guardian_verifications(actor: Actor = Depends(current_actor)):
    if actor.role == "ADMIN":
        require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        sql = """SELECT gv.id, gv.student_id, s.name AS student_name, s.department_id,
                        gv.guardian_email, gv.status, gv.expires_at, gv.verified_at, gv.created_at
                 FROM guardian_verifications gv
                 JOIN students s ON s.id = gv.student_id
                 WHERE gv.institution_id = ?"""
        params: list = [actor.institution_id]
        if actor.role == "STUDENT" and actor.student:
            sql += " AND gv.student_id = ?"
            params.append(actor.student["id"])
        elif actor.role == "ADMIN" and actor.department_id:
            sql += " AND s.department_id = ?"
            params.append(actor.department_id)
        elif actor.role not in ("ADMIN", "SUPER_ADMIN", "STUDENT"):
            raise HTTPException(403, "Not authorized.")
        sql += " ORDER BY gv.created_at DESC"
        items = all_rows(conn, sql, tuple(params))
    return {"verifications": items}


@router.delete("/guardian-verifications/{ver_id}")
def revoke_guardian_verification(ver_id: str, actor: Actor = Depends(current_actor)):
    with transaction() as conn:
        gv = row(
            conn.execute(
                """SELECT gv.*, s.department_id FROM guardian_verifications gv
                   JOIN students s ON s.id = gv.student_id
                   WHERE gv.id = ? AND gv.institution_id = ?""",
                (ver_id, actor.institution_id),
            ).fetchone()
        )
        if not gv:
            raise HTTPException(404, "Verification record not found.")
        if actor.role == "STUDENT":
            if not actor.student or actor.student["id"] != gv["student_id"]:
                raise HTTPException(403, "Not authorized.")
        elif actor.role == "ADMIN":
            require_permission(actor, "students.manage")
            if actor.department_id and gv.get("department_id") != actor.department_id:
                raise HTTPException(403, "Outside your department.")
        elif actor.role != "SUPER_ADMIN":
            raise HTTPException(403, "Not authorized.")
        conn.execute("UPDATE guardian_verifications SET status = 'REVOKED' WHERE id = ?", (ver_id,))
    return {"ok": True}


# ── Delivery Schedule ────────────────────────────────────────────────────────


@router.get("/schedule")
def get_schedule(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "reports.view")
    skey = _scope_key(actor.department_id)
    with transaction(write=False) as conn:
        sc = row(
            conn.execute(
                "SELECT * FROM monthly_report_schedules WHERE institution_id = ? AND scope_key = ?",
                (actor.institution_id, skey),
            ).fetchone()
        )
    if not sc:
        return {
            "day_of_month": 1, "include_attendance": True, "include_marks": True,
            "include_workload": True, "enabled": False, "require_admin_approval": True,
        }
    return sc


@router.put("/schedule")
def save_schedule(body: ScheduleIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    skey = _scope_key(actor.department_id)
    ts = now_iso()
    with transaction() as conn:
        existing = conn.execute(
            "SELECT id FROM monthly_report_schedules WHERE institution_id = ? AND scope_key = ?",
            (actor.institution_id, skey),
        ).fetchone()
        if existing:
            conn.execute(
                """UPDATE monthly_report_schedules
                   SET day_of_month=?, include_attendance=?, include_marks=?, include_workload=?,
                       enabled=?, require_admin_approval=?, updated_by=?, updated_at=?
                   WHERE institution_id=? AND scope_key=?""",
                (
                    body.day_of_month, int(body.include_attendance), int(body.include_marks),
                    int(body.include_workload), int(body.enabled), int(body.require_admin_approval),
                    actor.user["id"], ts, actor.institution_id, skey,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO monthly_report_schedules
                   (id, institution_id, scope_key, department_id, day_of_month, include_attendance,
                    include_marks, include_workload, enabled, require_admin_approval, updated_by, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("mrs"), actor.institution_id, skey, actor.department_id,
                    body.day_of_month, int(body.include_attendance), int(body.include_marks),
                    int(body.include_workload), int(body.enabled), int(body.require_admin_approval),
                    actor.user["id"], ts,
                ),
            )
        log_audit(conn, actor, "MONTHLY_REPORT_SCHEDULE_UPDATED", reason=f"scope={skey}, day={body.day_of_month}")
        saved = row(conn.execute("SELECT * FROM monthly_report_schedules WHERE institution_id = ? AND scope_key = ?", (actor.institution_id, skey)).fetchone())
    return saved


# ── Batch Generation, Approval, Distribution & PDF ───────────────────────────


def _generate_batch_in_conn(
    conn,
    institution_id: str,
    department_id: str | None,
    report_month: str,
) -> tuple[str, dict] | None:
    """Create one DRAFT monthly report batch for (institution, scope, month) if missing.

    Returns (batch_id, summary) when created, or None if a batch already exists.
    """
    skey = _scope_key(department_id)
    dup = conn.execute(
        "SELECT 1 FROM monthly_report_batches WHERE institution_id = ? AND scope_key = ? AND report_month = ?",
        (institution_id, skey, report_month),
    ).fetchone()
    if dup:
        return None
    start_date, end_date = _month_bounds(report_month)
    threshold = float(get_institution_threshold(conn, institution_id))
    stu_sql = "SELECT id, name, roll_number, enrollment_number, department_id, semester, division FROM students WHERE institution_id = ?"
    stu_params: list = [institution_id]
    if department_id:
        stu_sql += " AND department_id = ?"
        stu_params.append(department_id)
    students = all_rows(conn, stu_sql, tuple(stu_params))

    recs = all_rows(
        conn,
        """SELECT r.student_id, r.status, sess.start_time
           FROM records r
           JOIN sessions sess ON sess.id = r.session_id
           WHERE sess.institution_id = ? AND sess.status = 'CLOSED'
             AND substr(sess.start_time, 1, 10) BETWEEN ? AND ?""",
        (institution_id, start_date, end_date),
    )
    rec_by_stu: dict[str, list[str]] = {}
    for r in recs:
        rec_by_stu.setdefault(r["student_id"], []).append(r["status"])

    marks = all_rows(
        conn,
        """SELECT m.student_id, m.total_marks, m.max_marks, m.grade, m.is_pass
           FROM exam_marks m
           JOIN exam_assessments ea ON ea.id = m.assessment_id
           JOIN exam_results_status ers ON ers.exam_id = ea.exam_id
           WHERE m.institution_id = ? AND ers.status = 'PUBLISHED'""",
        (institution_id,),
    )
    marks_by_stu: dict[str, list[dict]] = {}
    for m in marks:
        marks_by_stu.setdefault(m["student_id"], []).append(m)

    fac_sql = "SELECT id, name, employee_id FROM faculty WHERE institution_id = ?"
    fac_params: list = [institution_id]
    if department_id:
        fac_sql += " AND department_id = ?"
        fac_params.append(department_id)
    fac_rows = all_rows(conn, fac_sql, tuple(fac_params))
    sess_counts = {
        r["faculty_id"]: int(r["cnt"])
        for r in all_rows(
            conn,
            """SELECT c.faculty_id, COUNT(sess.id) AS cnt
               FROM sessions sess
               JOIN classes c ON c.id = sess.class_id
               WHERE sess.institution_id = ? AND sess.status = 'CLOSED'
                 AND substr(sess.start_time, 1, 10) BETWEEN ? AND ?
               GROUP BY c.faculty_id""",
            (institution_id, start_date, end_date),
        )
    }

    student_summaries: list[dict] = []
    at_risk = 0
    for s in students:
        statuses = rec_by_stu.get(s["id"], [])
        conducted = len(statuses)
        credit = sum(status_credit(st) for st in statuses)
        att_pct = round((credit / conducted) * 100.0, 2) if conducted > 0 else None
        if att_pct is not None and att_pct < threshold:
            at_risk += 1
        sm = marks_by_stu.get(s["id"], [])
        tot_obt = sum(float(x["total_marks"]) for x in sm)
        tot_max = sum(float(x["max_marks"]) for x in sm)
        acad_pct = round((tot_obt / tot_max) * 100.0, 2) if tot_max > 0 else None
        student_summaries.append({
            "student_id": s["id"],
            "name": s["name"],
            "enrollment_number": s["enrollment_number"],
            "conducted": conducted,
            "attendance_percentage": att_pct,
            "at_risk": bool(att_pct is not None and att_pct < threshold),
            "published_subjects": len(sm),
            "academic_percentage": acad_pct,
        })

    summary = {
        "report_month": report_month,
        "threshold": threshold,
        "total_students": len(students),
        "at_risk_students": at_risk,
        "students": student_summaries,
        "faculty_workload": [
            {"faculty_id": f["id"], "name": f["name"], "sessions_conducted": sess_counts.get(f["id"], 0)}
            for f in fac_rows
        ],
    }
    bid = new_id("mrb")
    ts = now_iso()
    conn.execute(
        """INSERT INTO monthly_report_batches
           (id, institution_id, scope_key, department_id, report_month, status, summary_json, created_at)
           VALUES (?,?,?,?,?, 'DRAFT', ?, ?)""",
        (bid, institution_id, skey, department_id, report_month, json.dumps(summary), ts),
    )
    return bid, summary


def run_due_monthly_report_schedules(today: datetime | None = None) -> int:
    """Generate DRAFT monthly report batches for enabled schedules due on or before today.

    Leaves approval and distribution strictly to the admin approval flow.
    """
    ref = today or datetime.now()
    report_month = ref.strftime("%Y-%m")
    created_count = 0
    with transaction() as conn:
        due = all_rows(
            conn,
            "SELECT * FROM monthly_report_schedules WHERE enabled = 1 AND day_of_month <= ?",
            (ref.day,),
        )
        for sch in due:
            res = _generate_batch_in_conn(conn, sch["institution_id"], sch.get("department_id"), report_month)
            if res is not None:
                created_count += 1
    return created_count


@router.post("/generate")
def generate_monthly_report(body: GenerateBatchIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "reports.view")
    skey = _scope_key(actor.department_id)
    with transaction() as conn:
        res = _generate_batch_in_conn(conn, actor.institution_id, actor.department_id, body.report_month)
        if res is None:
            raise HTTPException(409, f"Monthly report batch for {body.report_month} already exists.")
        bid, summary = res
        log_audit(conn, actor, "MONTHLY_REPORT_GENERATED", reason=f"{body.report_month} (scope={skey})")
    return {"id": bid, "report_month": body.report_month, "status": "DRAFT", "summary": summary}


@router.get("/batches")
def list_batches(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        sql = "SELECT id, institution_id, department_id, report_month, status, approved_at, distributed_at, created_at FROM monthly_report_batches WHERE institution_id = ?"
        params: list = [actor.institution_id]
        if actor.department_id:
            sql += " AND department_id = ?"
            params.append(actor.department_id)
        sql += " ORDER BY report_month DESC, created_at DESC"
        items = all_rows(conn, sql, tuple(params))
    return {"batches": items}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        b = row(conn.execute("SELECT * FROM monthly_report_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Monthly report batch not found.")
        if actor.department_id and b.get("department_id") != actor.department_id:
            raise HTTPException(403, "Batch is outside your department.")
        b["summary"] = json.loads(b["summary_json"])
        b["deliveries"] = all_rows(conn, "SELECT * FROM monthly_report_deliveries WHERE batch_id = ? AND institution_id = ? ORDER BY created_at", (batch_id, actor.institution_id))
    return b


@router.put("/batches/{batch_id}/approve")
def approve_batch(batch_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        b = row(conn.execute("SELECT * FROM monthly_report_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Monthly report batch not found.")
        if actor.department_id and b.get("department_id") != actor.department_id:
            raise HTTPException(403, "Batch is outside your department.")
        if b["status"] == "DISTRIBUTED":
            raise HTTPException(409, "Distributed batches cannot be modified.")
        ts = now_iso()
        conn.execute("UPDATE monthly_report_batches SET status = 'APPROVED', approved_by = ?, approved_at = ? WHERE id = ?", (actor.user["id"], ts, batch_id))
        log_audit(conn, actor, "MONTHLY_REPORT_APPROVED", reason=f"{b['report_month']} ({batch_id})")
    return {"id": batch_id, "status": "APPROVED"}


@router.post("/batches/{batch_id}/distribute")
def distribute_batch(batch_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        b = row(conn.execute("SELECT * FROM monthly_report_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Monthly report batch not found.")
        if actor.department_id and b.get("department_id") != actor.department_id:
            raise HTTPException(403, "Batch is outside your department.")
        if b["status"] != "APPROVED":
            raise HTTPException(409, "Batch must be APPROVED before distributing to verified guardians.")
        summary = json.loads(b["summary_json"])
        verified_map = {
            r["student_id"]: r["guardian_email"]
            for r in all_rows(
                conn,
                "SELECT student_id, guardian_email FROM guardian_verifications WHERE institution_id = ? AND status = 'VERIFIED'",
                (actor.institution_id,),
            )
        }
        ts = now_iso()
        queued = 0
        skipped = 0
        for s in summary.get("students", []):
            sid = s["student_id"]
            existing = conn.execute("SELECT status FROM monthly_report_deliveries WHERE batch_id = ? AND student_id = ?", (batch_id, sid)).fetchone()
            if existing and existing[0] in ("QUEUED", "SENT"):
                continue  # Duplicate prevention
            g_email = verified_map.get(sid)
            if not g_email:
                conn.execute(
                    """INSERT INTO monthly_report_deliveries
                       (id, batch_id, institution_id, student_id, guardian_email, status, error, pdf_sha256, created_at, updated_at)
                       VALUES (?,?,?,?, NULL, 'SKIPPED_UNVERIFIED', 'No verified guardian email on file.', NULL, ?, ?)""",
                    (new_id("mrd"), batch_id, actor.institution_id, sid, ts, ts),
                )
                skipped += 1
                continue
            pdf_bytes = _build_minimal_pdf([
                f"AttendPulse Monthly Report - {b['report_month']}",
                f"Student: {s['name']} ({s['enrollment_number']})",
                f"Attendance: {s['attendance_percentage']}%" if s["attendance_percentage"] is not None else "Attendance: No records",
                f"Published Academic %: {s['academic_percentage']}%" if s["academic_percentage"] is not None else "Published Academic %: N/A",
            ])
            sha = hashlib.sha256(pdf_bytes).hexdigest()
            ntf_id = new_id("ntf")
            conn.execute(
                """INSERT INTO monthly_report_deliveries
                   (id, batch_id, institution_id, student_id, guardian_email, notification_id, status, error, pdf_sha256, created_at, updated_at)
                   VALUES (?,?,?,?,?,?, 'QUEUED', NULL, ?, ?, ?)""",
                (new_id("mrd"), batch_id, actor.institution_id, sid, g_email, ntf_id, sha, ts, ts),
            )
            conn.execute(
                """INSERT INTO notifications
                   (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    ntf_id, sid, g_email, "MONTHLY_REPORT",
                    f"Monthly Progress Report — {b['report_month']}",
                    f"Monthly attendance & academic report for {s['name']} ({b['report_month']}) is ready in the Parent Portal. (Attendance: {s['attendance_percentage']}%, Academic: {s['academic_percentage']}%)",
                    "QUEUED", None, ts, actor.institution_id,
                ),
            )
            queued += 1
        conn.execute("UPDATE monthly_report_batches SET status = 'DISTRIBUTED', distributed_by = ?, distributed_at = ? WHERE id = ?", (actor.user["id"], ts, batch_id))
        log_audit(conn, actor, "MONTHLY_REPORT_DISTRIBUTED", reason=f"{b['report_month']}: queued={queued}, skipped_unverified={skipped}")
    return {"ok": True, "queued": queued, "skipped_unverified": skipped}


@router.post("/deliveries/{delivery_id}/retry")
def retry_delivery(delivery_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        d = row(
            conn.execute(
                """SELECT d.*, s.department_id, s.name AS student_name, b.report_month
                   FROM monthly_report_deliveries d
                   JOIN students s ON s.id = d.student_id
                   JOIN monthly_report_batches b ON b.id = d.batch_id
                   WHERE d.id = ? AND d.institution_id = ?""",
                (delivery_id, actor.institution_id),
            ).fetchone()
        )
        if not d:
            raise HTTPException(404, "Delivery record not found.")
        if actor.department_id and d.get("department_id") != actor.department_id:
            raise HTTPException(403, "Outside your department.")
        if d["status"] != "FAILED":
            raise HTTPException(409, "Only FAILED deliveries can be retried.")
        # Recheck that the guardian email is still verified before queueing a retry
        gv_ok = conn.execute(
            """SELECT 1 FROM guardian_verifications
               WHERE institution_id = ? AND student_id = ? AND LOWER(guardian_email) = LOWER(?) AND status = 'VERIFIED'""",
            (actor.institution_id, d["student_id"], (d.get("guardian_email") or "").strip()),
        ).fetchone()
        if not gv_ok:
            raise HTTPException(409, "Guardian email is no longer verified; cannot retry confidential report delivery.")
        ts = now_iso()
        ntf_id = new_id("ntf")
        conn.execute(
            "UPDATE monthly_report_deliveries SET notification_id = ?, status = 'QUEUED', error = NULL, updated_at = ? WHERE id = ?",
            (ntf_id, ts, delivery_id),
        )
        conn.execute(
            """INSERT INTO notifications
               (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                ntf_id, d["student_id"], d["guardian_email"], "MONTHLY_REPORT",
                f"Monthly Progress Report — {d['report_month']} (Retry)",
                f"Monthly progress report for {d['student_name']} ({d['report_month']}) is available in the Parent Portal.",
                "QUEUED", None, ts, actor.institution_id,
            ),
        )
    return {"ok": True, "id": delivery_id, "status": "QUEUED"}


@router.get("/batches/{batch_id}/student/{student_id}/pdf")
def download_student_report_pdf(batch_id: str, student_id: str, actor: Actor = Depends(current_actor)):
    if actor.role == "STUDENT" and (not actor.student or actor.student["id"] != student_id):
        raise HTTPException(403, "Students can only download their own report card.")
    if actor.role == "ADMIN":
        require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        b = row(conn.execute("SELECT * FROM monthly_report_batches WHERE id = ? AND institution_id = ?", (batch_id, actor.institution_id)).fetchone())
        if not b:
            raise HTTPException(404, "Report batch not found.")
        if actor.role == "ADMIN" and actor.department_id and b.get("department_id") != actor.department_id:
            raise HTTPException(403, "Batch is outside your department.")
        if actor.role == "STUDENT" and b["status"] != "DISTRIBUTED":
            raise HTTPException(403, "Report has not been published yet.")
        summary = json.loads(b["summary_json"])
        stu = next((s for s in summary.get("students", []) if s["student_id"] == student_id), None)
        if not stu:
            raise HTTPException(404, "Student not found in this report batch.")
    pdf_bytes = _build_minimal_pdf([
        f"AttendPulse Monthly Report Card - {b['report_month']}",
        f"Student: {stu['name']}",
        f"Enrollment: {stu['enrollment_number']}",
        f"Lectures Conducted: {stu['conducted']}",
        f"Attendance: {stu['attendance_percentage']}%" if stu["attendance_percentage"] is not None else "Attendance: No records",
        f"At Risk Below {summary.get('threshold')}%: {'YES' if stu['at_risk'] else 'NO'}",
        f"Published Subjects: {stu['published_subjects']}",
        f"Academic Percentage: {stu['academic_percentage']}%" if stu["academic_percentage"] is not None else "Academic Percentage: N/A",
    ])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="report_{b["report_month"]}_{stu["enrollment_number"]}.pdf"',
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
        },
    )
