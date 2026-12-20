"""Phase 9.6: Faculty Leave Management & Automatic Substitute Suggestions."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, log_audit

router = APIRouter(prefix="/api/faculty-leave", tags=["faculty-leave"])

LeaveType = Literal["CASUAL", "MEDICAL", "ACADEMIC", "EMERGENCY", "OTHER"]

WEEKDAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class FacultyLeaveIn(BaseModel):
    leave_type: LeaveType = "CASUAL"
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    reason: str = Field(min_length=3, max_length=1000)


class FacultyLeaveReviewIn(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    comment: str = Field(default="", max_length=500)


def _day_matches(day_str: str, dt: datetime) -> bool:
    d = (day_str or "").strip().lower()
    wk = WEEKDAY_NAMES[dt.weekday()]
    return d == wk or d == wk[:3]


def _suggest_for_class_date(conn, institution_id: str, cls: dict, lecture_date: str) -> list[dict]:
    """Rank available substitutes: conflict-free, not on leave, same dept, lowest workload."""
    subject = row(conn.execute("SELECT department_id FROM subjects WHERE id = ?", (cls["subject_id"],)).fetchone())
    target_dept = subject.get("department_id") if subject else None
    all_fac = all_rows(conn, "SELECT * FROM faculty WHERE institution_id = ?", (institution_id,))
    all_classes = all_rows(conn, "SELECT id, faculty_id, day_of_week, schedule_time FROM classes WHERE institution_id = ?", (institution_id,))
    on_leave_ids = {
        r["faculty_id"]
        for r in all_rows(
            conn,
            "SELECT faculty_id FROM faculty_leave_requests WHERE institution_id = ? AND status = 'APPROVED' AND start_date <= ? AND end_date >= ?",
            (institution_id, lecture_date, lecture_date),
        )
    }
    sub_busy_ids = {
        r["substitute_faculty_id"]
        for r in all_rows(
            conn,
            """SELECT sub.substitute_faculty_id
               FROM substitutions sub
               JOIN classes c ON c.id = sub.class_id
               WHERE sub.institution_id = ? AND sub.date = ?
                 AND LOWER(c.day_of_week) = LOWER(?) AND c.schedule_time = ?""",
            (institution_id, lecture_date, cls.get("day_of_week") or "", cls.get("schedule_time") or ""),
        )
    }
    class_count: dict[str, int] = {}
    conflict_ids: set[str] = set()
    for c in all_classes:
        fid = c.get("faculty_id")
        if not fid:
            continue
        class_count[fid] = class_count.get(fid, 0) + 1
        if (
            c["id"] != cls["id"]
            and (c.get("day_of_week") or "").lower() == (cls.get("day_of_week") or "").lower()
            and (c.get("schedule_time") or "") == (cls.get("schedule_time") or "")
            and c.get("schedule_time")
        ):
            conflict_ids.add(fid)

    suggestions = []
    for f in all_fac:
        fid = f["id"]
        if fid == cls.get("faculty_id"):
            continue
        on_leave = fid in on_leave_ids
        has_conflict = fid in conflict_ids or fid in sub_busy_ids
        if on_leave or has_conflict:
            continue
        same_dept = bool(target_dept and f.get("department_id") == target_dept)
        suggestions.append({
            "faculty_id": fid,
            "name": f["name"],
            "employee_id": f["employee_id"],
            "email": f["email"],
            "same_department": same_dept,
            "assigned_classes": class_count.get(fid, 0),
        })
    suggestions.sort(key=lambda x: (0 if x["same_department"] else 1, x["assigned_classes"], x["name"].lower()))
    return suggestions


@router.get("")
def list_faculty_leaves(actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        if actor.role == "FACULTY" and actor.faculty:
            items = all_rows(
                conn,
                """SELECT fl.*, f.name AS faculty_name, f.employee_id, f.department_id
                   FROM faculty_leave_requests fl
                   JOIN faculty f ON f.id = fl.faculty_id
                   WHERE fl.institution_id = ? AND fl.faculty_id = ?
                   ORDER BY fl.created_at DESC""",
                (actor.institution_id, actor.faculty["id"]),
            )
        else:
            sql = """SELECT fl.*, f.name AS faculty_name, f.employee_id, f.department_id
                     FROM faculty_leave_requests fl
                     JOIN faculty f ON f.id = fl.faculty_id
                     WHERE fl.institution_id = ?"""
            params: list = [actor.institution_id]
            if actor.department_id:
                sql += " AND f.department_id = ?"
                params.append(actor.department_id)
            sql += " ORDER BY fl.created_at DESC"
            items = all_rows(conn, sql, tuple(params))
    return {"requests": items}


@router.post("")
def submit_faculty_leave(body: FacultyLeaveIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY")
    if not actor.faculty:
        raise HTTPException(404, "Faculty profile not found.")
    if body.end_date < body.start_date:
        raise HTTPException(400, "end_date cannot be before start_date.")
    with transaction() as conn:
        lid = new_id("flv")
        ts = now_iso()
        conn.execute(
            """INSERT INTO faculty_leave_requests
               (id, institution_id, faculty_id, leave_type, start_date, end_date, reason, status, admin_comment, reviewed_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?, 'PENDING', NULL, NULL, ?, ?)""",
            (lid, actor.institution_id, actor.faculty["id"], body.leave_type, body.start_date, body.end_date, body.reason.strip(), ts, ts),
        )
        log_audit(conn, actor, "FACULTY_LEAVE_SUBMITTED", reason=f"{body.leave_type}: {body.start_date} to {body.end_date}")
        created = row(conn.execute("SELECT * FROM faculty_leave_requests WHERE id = ?", (lid,)).fetchone())
    return created


@router.get("/suggest-substitutes")
def suggest_substitutes(
    class_id: str = Query(min_length=1),
    date: str = Query(pattern=r"^\d{4}-\d{2}-\d{2}$"),
    actor: Actor = Depends(current_actor),
):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        cls = row(conn.execute("SELECT * FROM classes WHERE id = ? AND institution_id = ?", (class_id, actor.institution_id)).fetchone())
        if not cls:
            raise HTTPException(404, "Class not found.")
        suggestions = _suggest_for_class_date(conn, actor.institution_id, cls, date)
    return {"class_id": class_id, "date": date, "suggestions": suggestions}


@router.put("/{leave_id}/review")
def review_faculty_leave(leave_id: str, body: FacultyLeaveReviewIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "faculty.manage")
    with transaction() as conn:
        lv = row(
            conn.execute(
                """SELECT fl.*, f.name AS faculty_name, f.email AS faculty_email, f.department_id
                   FROM faculty_leave_requests fl
                   JOIN faculty f ON f.id = fl.faculty_id
                   WHERE fl.id = ? AND fl.institution_id = ?""",
                (leave_id, actor.institution_id),
            ).fetchone()
        )
        if not lv:
            raise HTTPException(404, "Faculty leave request not found.")
        if actor.department_id and lv.get("department_id") != actor.department_id:
            raise HTTPException(403, "Leave request is outside your department.")
        if lv["status"] != "PENDING":
            raise HTTPException(409, f"Leave request is already {lv['status'].lower()}.")
        new_status = "APPROVED" if body.action == "APPROVE" else "REJECTED"
        ts = now_iso()
        conn.execute(
            "UPDATE faculty_leave_requests SET status = ?, admin_comment = ?, reviewed_by = ?, updated_at = ? WHERE id = ?",
            (new_status, body.comment.strip() or None, actor.user["id"], ts, leave_id),
        )
        conn.execute(
            """INSERT INTO notifications
               (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                new_id("ntf"), lv["faculty_id"], lv["faculty_email"], "FACULTY_LEAVE_STATUS",
                f"Faculty Leave {new_status}: {lv['start_date']} to {lv['end_date']}",
                f"Hi {lv['faculty_name']}, your {lv['leave_type']} leave request was {new_status.lower()}. {body.comment.strip()}".strip(),
                "QUEUED", None, ts, actor.institution_id,
            ),
        )
        log_audit(conn, actor, f"FACULTY_LEAVE_{new_status}", reason=f"{lv['faculty_name']} ({lv['start_date']}..{lv['end_date']})")

        impacted: list[dict] = []
        if new_status == "APPROVED":
            fac_classes = all_rows(
                conn,
                "SELECT c.*, s.name AS subject_name, s.code AS subject_code FROM classes c JOIN subjects s ON s.id = c.subject_id WHERE c.faculty_id = ? AND c.institution_id = ?",
                (lv["faculty_id"], actor.institution_id),
            )
            cur = datetime.fromisoformat(lv["start_date"])
            end = datetime.fromisoformat(lv["end_date"])
            while cur <= end:
                day_iso = cur.date().isoformat()
                for c in fac_classes:
                    if _day_matches(c.get("day_of_week") or "", cur):
                        suggestions = _suggest_for_class_date(conn, actor.institution_id, c, day_iso)
                        impacted.append({
                            "class_id": c["id"],
                            "subject_code": c["subject_code"],
                            "subject_name": c["subject_name"],
                            "date": day_iso,
                            "schedule_time": c.get("schedule_time") or "",
                            "suggestions": suggestions[:5],
                        })
                cur += timedelta(days=1)

        updated = row(conn.execute("SELECT * FROM faculty_leave_requests WHERE id = ?", (leave_id,)).fetchone())
    return {"request": updated, "impacted_classes": impacted}
