"""College-only features: Multi-step On-Duty (OD) approval chain & Credit/SGPA summary."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_college_mode, require_roles
from ..services import all_rows, log_audit

router = APIRouter(prefix="/api/college", tags=["college"])


class ODRequestIn(BaseModel):
    title: str = Field(min_length=3, max_length=160)
    category: Literal["EVENT", "HACKATHON", "INTERNSHIP", "SPORTS", "CONFERENCE", "OTHER"] = "EVENT"
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    reason: str = Field(min_length=5, max_length=1000)


class ODAdvanceIn(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    comment: str = Field(default="", max_length=500)


@router.get("/od-requests")
def list_od_requests(actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "On-Duty (OD) approval workflow")
    with transaction(write=False) as conn:
        sql = """SELECT o.*, s.name AS student_name, s.roll_number, s.enrollment_number, s.semester, s.division
                 FROM college_od_requests o
                 JOIN students s ON s.id = o.student_id
                 WHERE o.institution_id = ?"""
        params: list = [actor.institution_id]
        if actor.role == "STUDENT" and actor.student:
            sql += " AND o.student_id = ?"
            params.append(actor.student["id"])
        sql += " ORDER BY o.created_at DESC LIMIT 100"
        items = all_rows(conn, sql, tuple(params))
    return {"requests": items}


@router.post("/od-requests")
def submit_od_request(body: ODRequestIn, actor: Actor = Depends(current_actor)):
    require_college_mode(actor, "On-Duty (OD) approval workflow")
    if actor.role != "STUDENT" or not actor.student:
        raise HTTPException(403, "Only students can submit On-Duty (OD) requests.")
    if body.end_date < body.start_date:
        raise HTTPException(400, "End date cannot be before start date.")
    oid = new_id("od")
    ts = now_iso()
    with transaction() as conn:
        conn.execute(
            """INSERT INTO college_od_requests
               (id, institution_id, student_id, title, category, start_date, end_date, reason, status, created_at)
               VALUES (?,?,?,?,?,?,?,?, 'SUBMITTED', ?)""",
            (
                oid, actor.institution_id, actor.student["id"], body.title.strip(),
                body.category, body.start_date, body.end_date, body.reason.strip(), ts,
            ),
        )
        log_audit(conn, actor, "OD_SUBMITTED", student_id=actor.student["id"], reason=body.title.strip())
        created = row(conn.execute("SELECT * FROM college_od_requests WHERE id = ?", (oid,)).fetchone())
    return created


@router.post("/od-requests/{req_id}/advance")
def advance_od_request(req_id: str, body: ODAdvanceIn, actor: Actor = Depends(current_actor)):
    """Advance an OD request through Faculty → HOD → Dean/Admin approval."""
    require_college_mode(actor, "On-Duty (OD) approval workflow")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    ts = now_iso()
    with transaction() as conn:
        req = row(conn.execute(
            "SELECT * FROM college_od_requests WHERE id = ? AND institution_id = ?",
            (req_id, actor.institution_id),
        ).fetchone())
        if not req:
            raise HTTPException(404, "OD request not found.")
        cur = req["status"]
        if cur in ("APPROVED", "REJECTED"):
            raise HTTPException(409, f"OD request is already {cur}.")

        if body.action == "REJECT":
            new_status = "REJECTED"
            field_prefix = "faculty" if cur == "SUBMITTED" else "hod" if cur == "FACULTY_APPROVED" else "admin"
        else:
            if cur == "SUBMITTED":
                new_status = "FACULTY_APPROVED"
                field_prefix = "faculty"
            elif cur == "FACULTY_APPROVED":
                require_roles(actor, "ADMIN", "SUPER_ADMIN")
                new_status = "HOD_APPROVED"
                field_prefix = "hod"
            else:
                require_roles(actor, "ADMIN", "SUPER_ADMIN")
                new_status = "APPROVED"
                field_prefix = "admin"

        conn.execute(
            f"""UPDATE college_od_requests
                SET status = ?, {field_prefix}_reviewer_id = ?, {field_prefix}_reviewed_at = ?, last_comment = ?
                WHERE id = ?""",
            (new_status, actor.user["id"], ts, body.comment.strip(), req_id),
        )
        log_audit(conn, actor, f"OD_{new_status}", student_id=req["student_id"], old_status=cur, new_status=new_status, reason=body.comment.strip())
        updated = row(conn.execute("SELECT * FROM college_od_requests WHERE id = ?", (req_id,)).fetchone())
    return updated


@router.get("/credits-summary")
def get_credits_summary(actor: Actor = Depends(current_actor)):
    """Return a College student's enrolled subjects, credits, and estimated SGPA from marks."""
    require_college_mode(actor, "Credits & SGPA summary")
    with transaction(write=False) as conn:
        if actor.role == "STUDENT" and actor.student:
            stu = actor.student
            subs = all_rows(
                conn,
                """SELECT DISTINCT s.id, s.code, s.name, COALESCE(s.credits, 3) AS credits
                   FROM subjects s
                   JOIN classes c ON c.subject_id = s.id
                   JOIN enrollments e ON e.class_id = c.id
                   WHERE e.student_id = ? AND s.institution_id = ?
                   ORDER BY s.code""",
                (stu["id"], actor.institution_id),
            )
            marks = all_rows(
                conn,
                """SELECT ea.subject_id, em.total_marks, em.max_marks, em.percentage
                   FROM exam_marks em
                   JOIN exam_assessments ea ON ea.id = em.assessment_id
                   WHERE em.student_id = ? AND em.institution_id = ? AND em.is_absent = 0""",
                (stu["id"], actor.institution_id),
            )
        else:
            subs = all_rows(
                conn,
                "SELECT id, code, name, COALESCE(credits, 3) AS credits FROM subjects WHERE institution_id = ? ORDER BY code",
                (actor.institution_id,),
            )
            marks = []

    by_sub: dict[str, list[float]] = {}
    for m in marks:
        if m.get("percentage") is not None:
            by_sub.setdefault(m["subject_id"], []).append(float(m["percentage"]))
        else:
            max_m = float(m.get("max_marks") or 0)
            if max_m > 0 and m.get("total_marks") is not None:
                by_sub.setdefault(m["subject_id"], []).append((float(m["total_marks"]) / max_m) * 100.0)

    def _grade_point(pct: float) -> tuple[str, float]:
        if pct >= 90:
            return "O", 10.0
        if pct >= 80:
            return "A+", 9.0
        if pct >= 70:
            return "A", 8.0
        if pct >= 60:
            return "B+", 7.0
        if pct >= 50:
            return "B", 6.0
        if pct >= 40:
            return "C", 5.0
        return "F", 0.0

    total_credits = 0
    graded_credits = 0
    weighted_points = 0.0
    items = []
    for s in subs:
        cr = int(s["credits"] or 3)
        total_credits += cr
        scores = by_sub.get(s["id"], [])
        if scores:
            avg_pct = sum(scores) / len(scores)
            letter, gp = _grade_point(avg_pct)
            graded_credits += cr
            weighted_points += gp * cr
        else:
            avg_pct = None
            letter = "—"
            gp = None
        items.append({
            "subject_id": s["id"],
            "code": s["code"],
            "name": s["name"],
            "credits": cr,
            "avg_pct": round(avg_pct, 1) if avg_pct is not None else None,
            "grade": letter,
            "grade_point": gp,
        })

    sgpa = round(weighted_points / graded_credits, 2) if graded_credits > 0 else None
    return {
        "total_credits": total_credits,
        "graded_credits": graded_credits,
        "sgpa": sgpa,
        "subjects": items,
    }
