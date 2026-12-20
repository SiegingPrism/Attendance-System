"""Correction requests, leave, announcements, academic calendar, extra classes and warning notices."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import smtplib
from email.message import EmailMessage
import secrets
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..config import settings
from ..db import DEFAULT_INSTITUTION_ID, new_id, now_iso, row, rows, transaction
from ..deps import Actor, current_actor, require_class_access, require_permission, require_roles, require_student_access
from ..security import hash_token
from ..services import active_term, add_announcement, all_rows, apply_leave_to_records, deliver_alert, get_institution_policy, get_institution_threshold, get_session, is_enrolled, log_audit, status_credit, subject_name_for_class, term_record_filter, upsert_record

router = APIRouter(prefix="/api", tags=["academic"])

Review = Literal["APPROVED", "REJECTED"]
DATE = r"^\d{4}-\d{2}-\d{2}$"


class ReviewIn(BaseModel):
    status: Review
    comment: str | None = Field(default=None, max_length=500)


# ── Attendance correction requests ───────────────────────────────────────────


class CorrectionIn(BaseModel):
    session_id: str
    reason: str = Field(min_length=5, max_length=1000)


@router.post("/corrections")
def submit_correction(body: CorrectionIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    stu = actor.student
    with transaction() as conn:
        sess = get_session(conn, body.session_id)
        if not sess or not is_enrolled(conn, stu["id"], sess["class_id"], on_date=sess["start_time"][:10]):
            raise HTTPException(404, "Lecture not found.")
        rec = row(conn.execute(
            "SELECT status FROM records WHERE session_id = ? AND student_id = ?", (sess["id"], stu["id"])
        ).fetchone())
        if rec and rec["status"] in ("PRESENT", "LATE", "EXCUSED"):
            raise HTTPException(400, "You are not marked absent for that lecture.")
        if conn.execute(
            "SELECT 1 FROM correction_requests WHERE student_id = ? AND session_id = ? AND status = 'PENDING'",
            (stu["id"], sess["id"]),
        ).fetchone():
            raise HTTPException(409, "You already have a pending request for that lecture.")
        req = {
            "id": new_id("req"), "student_id": stu["id"], "student_name": stu["name"], "roll_number": stu["roll_number"],
            "session_id": sess["id"], "class_id": sess["class_id"],
            "subject_name": subject_name_for_class(conn, sess["class_id"]), "date": sess["start_time"][:10],
            "reason": body.reason.strip(), "status": "PENDING", "faculty_comment": None, "reviewed_by": None,
            "created_at": now_iso(),
            "original_status": rec["status"] if rec else "ABSENT",
            "audit_log_id": None,
            "institution_id": actor.institution_id,
        }
        conn.execute(
            """INSERT INTO correction_requests
               (id, student_id, student_name, roll_number, session_id, class_id, subject_name, date, reason, status, faculty_comment, reviewed_by, created_at, original_status, audit_log_id, institution_id)
               VALUES (:id, :student_id, :student_name, :roll_number, :session_id,
               :class_id, :subject_name, :date, :reason, :status, :faculty_comment, :reviewed_by, :created_at, :original_status, :audit_log_id, :institution_id)""",
            req,
        )
    return req


@router.post("/corrections/{request_id}/review")
def review_correction(request_id: str, body: ReviewIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    require_permission(actor, "attendance.edit")
    with transaction() as conn:
        req = row(conn.execute("SELECT * FROM correction_requests WHERE id = ?", (request_id,)).fetchone())
        if not req:
            raise HTTPException(404, "Request not found.")
        target_sess = get_session(conn, req["session_id"]) if req["session_id"] else None
        corr_date = target_sess["start_time"][:10] if target_sess else req["date"]
        require_class_access(conn, actor, req["class_id"], on_date=corr_date)
        if req["status"] != "PENDING":
            raise HTTPException(409, "This request was already reviewed.")
        audit_id: str | None = None
        if body.status == "APPROVED":
            sess = get_session(conn, req["session_id"]) if req["session_id"] else None
            if not sess:
                # Older requests name only a date: fix the lecture of that class on that day.
                sess = row(conn.execute(
                    """SELECT s.* FROM sessions s JOIN records r ON r.session_id = s.id
                       WHERE s.class_id = ? AND substr(s.start_time, 1, 10) = ? AND r.student_id = ?
                       ORDER BY s.start_time LIMIT 1""",
                    (req["class_id"], req["date"], req["student_id"]),
                ).fetchone())
            if sess:
                prev = row(conn.execute("SELECT status FROM records WHERE session_id = ? AND student_id = ?", (sess["id"], req["student_id"])).fetchone())
                upsert_record(conn, sess, req["student_id"], "PRESENT", "MANUAL", actor.user["id"])
                audit_id = log_audit(
                    conn, actor, "CORRECTION_APPROVED",
                    student_id=req["student_id"], session_id=sess["id"], class_id=req["class_id"],
                    old_status=prev["status"] if prev else req.get("original_status"), new_status="PRESENT",
                    reason=(body.comment or "").strip() or req["reason"],
                )
        else:
            audit_id = log_audit(
                conn, actor, "CORRECTION_REJECTED",
                student_id=req["student_id"], session_id=req["session_id"], class_id=req["class_id"],
                old_status=req.get("original_status"),
                reason=(body.comment or "").strip() or None,
            )
        conn.execute(
            "UPDATE correction_requests SET status = ?, faculty_comment = ?, reviewed_by = ?, audit_log_id = ? WHERE id = ?",
            (body.status, (body.comment or "").strip() or None, actor.user["id"], audit_id, request_id),
        )
    return {"ok": True, "audit_log_id": audit_id}


# ── Leave applications ───────────────────────────────────────────────────────


class LeaveIn(BaseModel):
    leave_type: Literal["MEDICAL", "ON_DUTY_EVENT", "SPORTS", "PERSONAL"]
    start_date: str = Field(pattern=DATE)
    end_date: str = Field(pattern=DATE)
    reason: str = Field(min_length=5, max_length=1000)
    document_name: str | None = Field(default=None, max_length=200)


@router.post("/leaves")
def apply_leave(body: LeaveIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    if body.end_date < body.start_date:
        raise HTTPException(400, "End date is before start date.")
    stu = actor.student
    leave = {
        "id": new_id("leave"), "student_id": stu["id"], "student_name": stu["name"], "roll_number": stu["roll_number"],
        "leave_type": body.leave_type, "start_date": body.start_date, "end_date": body.end_date,
        "reason": body.reason.strip(), "document_name": body.document_name, "status": "PENDING",
        "faculty_comment": None, "reviewed_by": None, "applied_at": now_iso(),
        "institution_id": actor.institution_id,
    }
    with transaction() as conn:
        conn.execute(
            """INSERT INTO leave_applications
               (id, student_id, student_name, roll_number, leave_type, start_date, end_date, reason, document_name, status, faculty_comment, reviewed_by, applied_at, institution_id)
               VALUES (:id, :student_id, :student_name, :roll_number, :leave_type,
               :start_date, :end_date, :reason, :document_name, :status, :faculty_comment, :reviewed_by, :applied_at, :institution_id)""",
            leave,
        )
    return leave


@router.post("/leaves/{leave_id}/review")
def review_leave(leave_id: str, body: ReviewIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    require_permission(actor, "attendance.edit")
    with transaction() as conn:
        leave = row(conn.execute("SELECT * FROM leave_applications WHERE id = ?", (leave_id,)).fetchone())
        if not leave:
            raise HTTPException(404, "Leave application not found.")
        require_student_access(conn, actor, leave["student_id"])
        if leave["status"] != "PENDING":
            raise HTTPException(409, "This application was already reviewed.")
        conn.execute(
            "UPDATE leave_applications SET status = ?, faculty_comment = ?, reviewed_by = ? WHERE id = ?",
            (body.status, (body.comment or "").strip() or None, actor.user["id"], leave_id),
        )
        excused = apply_leave_to_records(conn, leave) if body.status == "APPROVED" else 0
    return {"ok": True, "excused_records": excused}


# ── Announcements ────────────────────────────────────────────────────────────


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    category: Literal["GENERAL", "ACADEMIC", "ATTENDANCE", "ALERT"] = "GENERAL"


@router.post("/announcements")
def post_announcement(body: AnnouncementIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    if actor.is_admin:
        require_permission(actor, "settings.manage")
    else:
        require_permission(actor, "attendance.take")
    with transaction() as conn:
        return add_announcement(conn, body.title.strip(), body.content.strip(), body.category, actor.user["name"], actor.institution_id)


# ── Academic calendar ────────────────────────────────────────────────────────


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    start_date: str = Field(pattern=DATE)
    end_date: str = Field(pattern=DATE)
    type: Literal["HOLIDAY", "EXAM_WEEK", "FESTIVAL", "VACATION", "ACADEMIC_DEADLINE"]
    affects_attendance: bool = False
    created_by: str | None = None


@router.post("/events")
def add_event(body: EventIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    if body.end_date < body.start_date:
        raise HTTPException(400, "End date is before start date.")
    ev = {**body.model_dump(), "id": new_id("ev"), "created_by": body.created_by or actor.user["name"], "institution_id": actor.institution_id}
    with transaction() as conn:
        conn.execute(
            """INSERT INTO academic_events
               (id, title, description, start_date, end_date, type, affects_attendance, created_by, institution_id)
               VALUES (:id, :title, :description, :start_date, :end_date, :type,
               :affects_attendance, :created_by, :institution_id)""",
            {**ev, "affects_attendance": int(ev["affects_attendance"])},
        )
        span = body.start_date if body.start_date == body.end_date else f"{body.start_date} to {body.end_date}"
        add_announcement(
            conn, f"Academic Calendar: {body.title}",
            f'"{body.title}" ({span}) has been added to the college calendar.'
            + (" Classes are suspended." if body.affects_attendance else ""),
            "ACADEMIC", actor.user["name"], actor.institution_id,
        )
    return ev


@router.delete("/events/{event_id}")
def remove_event(event_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    with transaction() as conn:
        conn.execute("DELETE FROM academic_events WHERE id = ? AND institution_id = ?", (event_id, actor.institution_id))
    return {"ok": True}


# ── Extra / compensatory classes ─────────────────────────────────────────────


class ExtraClassIn(BaseModel):
    class_id: str
    date: str = Field(pattern=DATE)
    start_time: str = Field(min_length=1, max_length=20)
    end_time: str = Field(min_length=1, max_length=20)
    room: str = Field(min_length=1, max_length=60)
    topic: str = Field(min_length=1, max_length=300)
    reason: str = Field(default="", max_length=500)


@router.post("/extra-classes")
def schedule_extra_class(body: ExtraClassIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id, allow_substitute=False)
        extra = {**body.model_dump(), "id": new_id("extra"), "faculty_id": cls["faculty_id"], "is_conducted": 0, "institution_id": actor.institution_id}
        conn.execute(
            """INSERT INTO extra_classes
               (id, class_id, faculty_id, date, start_time, end_time, room, topic, reason, is_conducted, institution_id)
               VALUES (:id, :class_id, :faculty_id, :date, :start_time, :end_time, :room,
               :topic, :reason, :is_conducted, :institution_id)""",
            extra,
        )
        add_announcement(
            conn, f"Extra Class: {subject_name_for_class(conn, cls['id'])}",
            f'An extra lecture is scheduled on {body.date} ({body.start_time}–{body.end_time}) in {body.room}. Topic: "{body.topic}".',
            "ACADEMIC", actor.user["name"], actor.institution_id,
        )
    extra["is_conducted"] = False
    return extra


def _owned_extra(conn, actor: Actor, extra_id: str) -> dict:
    extra = row(conn.execute("SELECT * FROM extra_classes WHERE id = ?", (extra_id,)).fetchone())
    if not extra:
        raise HTTPException(404, "Extra class not found.")
    require_class_access(conn, actor, extra["class_id"])
    return extra


@router.delete("/extra-classes/{extra_id}")
def cancel_extra_class(extra_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    with transaction() as conn:
        _owned_extra(conn, actor, extra_id)
        conn.execute("DELETE FROM extra_classes WHERE id = ?", (extra_id,))
    return {"ok": True}


@router.post("/extra-classes/{extra_id}/conducted")
def mark_extra_conducted(extra_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    with transaction() as conn:
        _owned_extra(conn, actor, extra_id)
        conn.execute("UPDATE extra_classes SET is_conducted = 1 WHERE id = ?", (extra_id,))
    return {"ok": True}


# ── Attendance warning notices ───────────────────────────────────────────────


class NoticeIn(BaseModel):
    student_ids: list[str] = Field(min_length=1, max_length=5000)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=5000)
    channel: Literal["EMAIL", "SMS", "WHATSAPP"] = "EMAIL"


@router.post("/notices/dispatch")
def dispatch_notices(body: NoticeIn, actor: Actor = Depends(current_actor)):
    """Send attendance warnings via SMTP email or WhatsApp/SMS webhook (queued in outbox if unconfigured)."""
    require_roles(actor, "ADMIN")
    require_permission(actor, "settings.manage")
    sent = queued = failed = 0
    with transaction() as conn:
        for sid in dict.fromkeys(body.student_ids):
            stu = row(conn.execute("SELECT id, name, email FROM students WHERE id = ? AND institution_id = ?", (sid, actor.institution_id)).fetchone())
            if not stu:
                continue
            text = body.message.replace("{name}", stu["name"])
            status, error = deliver_alert(stu["email"], body.subject, text, student_id=stu["id"], channel=body.channel)
            conn.execute(
                "INSERT INTO notifications(id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (new_id("ntf"), stu["id"], stu["email"], body.channel, body.subject, text, status, error, now_iso(), actor.institution_id),
            )
            sent += status == "SENT"
            queued += status == "QUEUED"
            failed += status == "FAILED"
    return {
        "sent": sent,
        "queued": queued,
        "failed": failed,
        "email_configured": bool(settings.smtp_host),
    }


@router.get("/audit-logs")
def list_audit_logs(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "FACULTY")
    if actor.is_admin:
        require_permission(actor, "audit.view")
    with transaction(write=False) as conn:
        if actor.is_admin:
            logs = all_rows(conn, "SELECT * FROM audit_logs WHERE institution_id = ? ORDER BY created_at DESC LIMIT 200", (actor.institution_id,))
        else:
            fid = actor.faculty["id"]
            logs = all_rows(
                conn,
                """SELECT a.* FROM audit_logs a
                   WHERE a.institution_id = ? AND (a.class_id IN (SELECT id FROM classes WHERE faculty_id = ? AND institution_id = ?) OR a.actor_id = ?)
                   ORDER BY a.created_at DESC LIMIT 200""",
                (actor.institution_id, fid, actor.institution_id, actor.user["id"]),
            )
    return {"audit_logs": logs}


# ── Substitute faculty management ────────────────────────────────────────────


class SubstitutionIn(BaseModel):
    class_id: str
    substitute_faculty_id: str
    date: str = Field(pattern=DATE)
    reason: str | None = Field(default=None, max_length=300)


@router.post("/substitutions")
def assign_substitute(body: SubstitutionIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "FACULTY")
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id, allow_substitute=False)
        sub_fac = row(conn.execute("SELECT id, name FROM faculty WHERE id = ? AND institution_id = ?", (body.substitute_faculty_id, actor.institution_id)).fetchone())
        if not sub_fac:
            raise HTTPException(404, "Substitute faculty not found.")
        if sub_fac["id"] == cls["faculty_id"]:
            raise HTTPException(400, "Substitute faculty must be different from the assigned faculty.")
        # Re-validate approved leave and overlapping schedule before saving substitution.
        on_leave = conn.execute(
            """SELECT 1 FROM faculty_leave_requests
               WHERE institution_id = ? AND faculty_id = ? AND status = 'APPROVED'
                 AND start_date <= ? AND end_date >= ?""",
            (actor.institution_id, sub_fac["id"], body.date, body.date),
        ).fetchone()
        if on_leave:
            raise HTTPException(409, f"{sub_fac['name']} is on approved leave on {body.date}.")
        from .faculty_leave import times_overlap
        target_day = (cls.get("day_of_week") or "").strip().lower()[:3]
        target_time = cls.get("schedule_time") or ""
        if target_time:
            for other in all_rows(
                conn,
                "SELECT id, day_of_week, schedule_time FROM classes WHERE institution_id = ? AND faculty_id = ? AND id != ?",
                (actor.institution_id, sub_fac["id"], cls["id"]),
            ):
                if (other.get("day_of_week") or "").strip().lower()[:3] == target_day and times_overlap(other.get("schedule_time"), target_time):
                    raise HTTPException(409, f"{sub_fac['name']} has an overlapping class on {body.date} ({other.get('schedule_time')}).")
            for other_sub in all_rows(
                conn,
                """SELECT c.schedule_time FROM substitutions sub
                   JOIN classes c ON c.id = sub.class_id
                   WHERE sub.institution_id = ? AND sub.substitute_faculty_id = ? AND sub.date = ?""",
                (actor.institution_id, sub_fac["id"], body.date),
            ):
                if times_overlap(other_sub.get("schedule_time"), target_time):
                    raise HTTPException(409, f"{sub_fac['name']} is already substituting at an overlapping time on {body.date}.")
        entry = {
            "id": new_id("sub"),
            "class_id": cls["id"],
            "original_faculty_id": cls["faculty_id"],
            "substitute_faculty_id": sub_fac["id"],
            "date": body.date,
            "reason": (body.reason or "").strip() or None,
            "created_at": now_iso(),
            "institution_id": actor.institution_id,
        }
        conn.execute(
            """INSERT INTO substitutions
               (id, class_id, original_faculty_id, substitute_faculty_id, date, reason, created_at, institution_id)
               VALUES (:id, :class_id, :original_faculty_id, :substitute_faculty_id, :date, :reason, :created_at, :institution_id)""",
            entry,
        )
    return entry


@router.delete("/substitutions/{sub_id}")
def cancel_substitution(sub_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "FACULTY")
    with transaction() as conn:
        entry = row(conn.execute("SELECT * FROM substitutions WHERE id = ?", (sub_id,)).fetchone())
        if not entry:
            raise HTTPException(404, "Substitution not found.")
        require_class_access(conn, actor, entry["class_id"], allow_substitute=False)
        conn.execute("DELETE FROM substitutions WHERE id = ?", (sub_id,))
    return {"ok": True}


# ── Parent portal (read-only student summary via token) ──────────────────────


class ParentLinkIn(BaseModel):
    label: str | None = Field(default="Parent / Guardian", max_length=80)


@router.post("/students/{student_id}/parent-link")
def create_parent_link(student_id: str, body: ParentLinkIn = ParentLinkIn(), actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "STUDENT")
    with transaction() as conn:
        stu = require_student_access(conn, actor, student_id)
        token = f"ap_{secrets.token_urlsafe(18)}"
        expires = (datetime.now() + timedelta(days=30)).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO parent_tokens(token_hash, student_id, label, created_at, expires_at, institution_id) VALUES (?,?,?,?,?,?)",
            (hash_token(token), stu["id"], (body.label or "Parent / Guardian").strip(), now_iso(), expires, actor.institution_id),
        )
    return {"token": token, "student_id": stu["id"], "expires_at": expires}


@router.get("/parent/summary")
def parent_summary(token: str):
    if not token or len(token) < 10:
        raise HTTPException(400, "Invalid parent access code.")
    with transaction(write=False) as conn:
        pt = row(conn.execute("SELECT * FROM parent_tokens WHERE token_hash = ?", (hash_token(token.strip()),)).fetchone())
        if not pt or pt["expires_at"] <= now_iso():
            raise HTTPException(401, "This parent access code is invalid or has expired.")
        stu = row(conn.execute(
            "SELECT id, name, roll_number, enrollment_number, semester, division, institution_id FROM students WHERE id = ?",
            (pt["student_id"],),
        ).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        inst_id = stu.get("institution_id") or DEFAULT_INSTITUTION_ID
        inst_row = row(
            conn.execute(
                "SELECT id, name, institution_type, status, primary_color FROM institutions WHERE id = ?",
                (inst_id,),
            ).fetchone()
        )
        if inst_row and inst_row.get("status") == "SUSPENDED":
            raise HTTPException(403, "This institution is currently suspended.")
        threshold = get_institution_threshold(conn, inst_id)
        policy = get_institution_policy(conn, inst_id)
        term_clause, term_params = term_record_filter(conn, "r", "sess", institution_id=inst_id)
        records_rows = all_rows(
            conn,
            f"""SELECT r.id, r.class_id, r.status, r.marked_at, s.name AS subject_name, s.code AS subject_code
               FROM records r
               LEFT JOIN sessions sess ON sess.id = r.session_id
               LEFT JOIN classes c ON c.id = r.class_id
               LEFT JOIN subjects s ON s.id = c.subject_id
               WHERE r.student_id = ? AND {term_clause}
               ORDER BY r.marked_at DESC""",
            (stu["id"], *term_params),
        )
        total = len(records_rows)
        attended = round(sum(status_credit(r["status"], policy) for r in records_rows), 2)
        pct = round((attended / total) * 100, 1) if total > 0 else 100.0

        by_sub: dict[str, dict] = {}
        for r in records_rows:
            key = r.get("subject_code") or r["class_id"]
            b = by_sub.setdefault(key, {"subject_code": key, "subject_name": r.get("subject_name") or "Class", "attended": 0.0, "conducted": 0})
            b["conducted"] += 1
            b["attended"] = round(b["attended"] + status_credit(r["status"], policy), 2)
        for b in by_sub.values():
            b["percentage"] = round((b["attended"] / b["conducted"]) * 100, 1) if b["conducted"] > 0 else 100.0

        alerts = all_rows(
            conn,
            "SELECT id, subject, body, created_at FROM notifications WHERE student_id = ? AND channel = 'EARLY_WARNING' ORDER BY created_at DESC LIMIT 5",
            (stu["id"],),
        )
        announcements = all_rows(
            conn,
            "SELECT id, title, content, date, category FROM announcements WHERE institution_id = ? ORDER BY date DESC, id DESC LIMIT 5",
            (inst_id,),
        )
    return {
        "student": stu,
        "institution": inst_row,
        "overall": {"attended": attended, "conducted": total, "percentage": pct, "threshold_pct": round(threshold * 100)},
        "subjects": list(by_sub.values()),
        "recent_records": records_rows[:15],
        "alerts": alerts,
        "announcements": announcements,
    }


class MultiParentTokensIn(BaseModel):
    tokens: list[str] = Field(min_length=1, max_length=10)


@router.post("/parent/multi-summary")
def parent_multi_summary(body: MultiParentTokensIn):
    """Return attendance summaries for multiple linked children across institutions."""
    children: list[dict] = []
    errors: list[dict] = []
    seen: set[str] = set()
    for raw_token in body.tokens:
        tok = (raw_token or "").strip()
        if not tok or tok in seen:
            continue
        seen.add(tok)
        try:
            summary = parent_summary(tok)
            children.append({"token": tok, **summary})
        except HTTPException as exc:
            errors.append({"token": tok, "status": exc.status_code, "detail": exc.detail})
    return {"children": children, "errors": errors}


_WEEKDAY_TOKENS = (
    ("mon", "monday"),
    ("tue", "tuesday"),
    ("wed", "wednesday"),
    ("thu", "thursday"),
    ("fri", "friday"),
    ("sat", "saturday"),
    ("sun", "sunday"),
)


def _matches_weekday(day_of_week: str | None, d: date) -> bool:
    raw = (day_of_week or "").strip().lower()
    if not raw:
        return False
    if raw in ("daily", "today", "everyday", "all"):
        return True
    short_tok, full_tok = _WEEKDAY_TOKENS[d.weekday()]
    return short_tok in raw or full_tok in raw


class CancelLectureIn(BaseModel):
    class_id: str
    date: str = Field(pattern=DATE)
    reason: str | None = Field(default=None, max_length=300)


class FollowUpIn(BaseModel):
    class_id: str
    date: str = Field(pattern=DATE)
    faculty_id: str
    message: str | None = Field(default=None, max_length=500)


@router.get("/admin/missed-sessions")
def get_missed_sessions(days: int = 7, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "reports.view")
    span = max(1, min(days, 30))
    today = date.today()
    win_end = today.isoformat()
    win_start = (today - timedelta(days=span - 1)).isoformat()

    inst = actor.institution_id
    with transaction(write=False) as conn:
        term = active_term(conn, inst)
        has_terms = conn.execute("SELECT 1 FROM academic_terms WHERE institution_id = ? LIMIT 1", (inst,)).fetchone() is not None
        if has_terms and term is None:
            return {"items": [], "window_start": win_start, "window_end": win_end}
        if term is not None:
            win_start = max(win_start, term["start_date"])
            win_end = min(win_end, term["end_date"])
        if win_start > win_end:
            return {"items": [], "window_start": win_start, "window_end": win_end}

        holidays = all_rows(
            conn,
            "SELECT start_date, end_date FROM academic_events WHERE institution_id = ? AND affects_attendance = 1 AND end_date >= ? AND start_date <= ?",
            (inst, win_start, win_end),
        )
        cancelled = {
            (r["class_id"], r["date"])
            for r in conn.execute(
                "SELECT class_id, date FROM cancelled_lectures WHERE institution_id = ? AND date BETWEEN ? AND ?",
                (inst, win_start, win_end),
            ).fetchall()
        }
        override_rows = all_rows(
            conn,
            "SELECT * FROM lecture_overrides WHERE institution_id = ? AND ((original_date BETWEEN ? AND ?) OR (status = 'RESCHEDULED' AND new_date BETWEEN ? AND ?))",
            (inst, win_start, win_end, win_start, win_end),
        )
        sess_rows = all_rows(
            conn,
            "SELECT class_id, substr(start_time, 1, 10) AS day, status FROM sessions WHERE institution_id = ? AND substr(start_time, 1, 10) BETWEEN ? AND ?",
            (inst, win_start, win_end),
        )
        subs_map = {
            (r["class_id"], r["date"]): r["substitute_faculty_id"]
            for r in conn.execute(
                "SELECT class_id, date, substitute_faculty_id FROM substitutions WHERE institution_id = ? AND date BETWEEN ? AND ?",
                (inst, win_start, win_end),
            ).fetchall()
        }
        classes_rows = all_rows(conn, "SELECT * FROM classes WHERE institution_id = ?", (inst,))
        subjects_by_id = {s["id"]: s for s in all_rows(conn, "SELECT id, name, code, department_id FROM subjects WHERE institution_id = ?", (inst,))}
        if actor.is_admin and actor.department_id:
            subjects_by_id = {sid: s for sid, s in subjects_by_id.items() if s.get("department_id") == actor.department_id}
            classes_rows = [c for c in classes_rows if c["subject_id"] in subjects_by_id]
        faculty_by_id = {f["id"]: f for f in all_rows(conn, "SELECT id, name, email FROM faculty WHERE institution_id = ?", (inst,))}

    closed_keys: set[tuple[str, str]] = set()
    active_keys: set[tuple[str, str]] = set()
    for sr in sess_rows:
        key = (sr["class_id"], sr["day"])
        if sr["status"] == "CLOSED":
            closed_keys.add(key)
        elif sr["status"] == "ACTIVE":
            active_keys.add(key)

    overridden_orig = {(o["class_id"], o["original_date"]) for o in override_rows}
    rescheduled_by_date: dict[str, list[dict]] = {}
    for o in override_rows:
        if o["status"] == "RESCHEDULED" and o.get("new_date"):
            rescheduled_by_date.setdefault(o["new_date"], []).append(o)

    classes_by_id = {c["id"]: c for c in classes_rows}
    items: list[dict] = []
    seen_keys: set[tuple[str, str]] = set()
    start_d = date.fromisoformat(win_start)
    end_d = date.fromisoformat(win_end)
    cur = end_d
    while cur >= start_d:
        d_str = cur.isoformat()
        if any(h["start_date"] <= d_str <= h["end_date"] for h in holidays):
            cur -= timedelta(days=1)
            continue
        # Rescheduled lectures landing on d_str
        for ov in rescheduled_by_date.get(d_str, []):
            cls = classes_by_id.get(ov["class_id"])
            if not cls:
                continue
            key = (cls["id"], d_str)
            if key in cancelled or key in closed_keys or key in seen_keys:
                continue
            seen_keys.add(key)
            sub_fid = subs_map.get(key)
            assigned_fid = sub_fid or cls.get("faculty_id") or ""
            fac = faculty_by_id.get(assigned_fid)
            subj = subjects_by_id.get(cls.get("subject_id") or "")
            items.append({
                "class_id": cls["id"],
                "date": d_str,
                "subject_name": subj["name"] if subj else "Subject",
                "subject_code": subj["code"] if subj else "—",
                "semester": cls["semester"],
                "division": cls["division"],
                "schedule_time": ov.get("new_schedule_time") or cls.get("schedule_time") or "",
                "room": ov.get("new_room") or cls.get("room") or "",
                "faculty_id": assigned_fid,
                "faculty_name": fac["name"] if fac else "Unassigned",
                "faculty_email": fac["email"] if fac else "",
                "is_substitute": sub_fid is not None,
                "status": "UNCLOSED" if key in active_keys else "UNRECORDED",
            })

        for cls in classes_rows:
            if not _matches_weekday(cls.get("day_of_week"), cur):
                continue
            key = (cls["id"], d_str)
            if key in cancelled or key in overridden_orig or key in closed_keys or key in seen_keys:
                continue
            seen_keys.add(key)
            sub_fid = subs_map.get(key)
            assigned_fid = sub_fid or cls.get("faculty_id") or ""
            fac = faculty_by_id.get(assigned_fid)
            subj = subjects_by_id.get(cls.get("subject_id") or "")
            items.append({
                "class_id": cls["id"],
                "date": d_str,
                "subject_name": subj["name"] if subj else "Subject",
                "subject_code": subj["code"] if subj else "—",
                "semester": cls["semester"],
                "division": cls["division"],
                "schedule_time": cls.get("schedule_time") or "",
                "room": cls.get("room") or "",
                "faculty_id": assigned_fid,
                "faculty_name": fac["name"] if fac else "Unassigned",
                "faculty_email": fac["email"] if fac else "",
                "is_substitute": sub_fid is not None,
                "status": "UNCLOSED" if key in active_keys else "UNRECORDED",
            })
        cur -= timedelta(days=1)

    return {"items": items, "window_start": win_start, "window_end": win_end}


@router.post("/admin/missed-sessions/cancel")
def cancel_missed_lecture(body: CancelLectureIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "classes.manage")
    ts = now_iso()
    with transaction() as conn:
        cls = row(conn.execute("SELECT id, schedule_time, room FROM classes WHERE id = ? AND institution_id = ?", (body.class_id, actor.institution_id)).fetchone())
        if not cls:
            raise HTTPException(404, "Class not found.")
        reason = (body.reason or "").strip() or "Cancelled by admin"
        cid = new_id("canc")
        conn.execute(
            """INSERT INTO cancelled_lectures(id, class_id, date, reason, cancelled_by, created_at, institution_id)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(class_id, date) DO UPDATE SET reason = excluded.reason, cancelled_by = excluded.cancelled_by""",
            (cid, body.class_id, body.date, reason, actor.user["id"], ts, actor.institution_id),
        )
        conn.execute(
            """INSERT INTO lecture_overrides
               (id, class_id, original_date, original_schedule_time, original_room, status, new_date, new_schedule_time, new_room, reason, created_by, created_at, institution_id)
               VALUES (?,?,?,?,?,'CANCELLED',NULL,NULL,NULL,?,?,?,?)
               ON CONFLICT(class_id, original_date) DO UPDATE SET
                 status = 'CANCELLED', new_date = NULL, new_schedule_time = NULL, new_room = NULL, reason = excluded.reason""",
            (new_id("ov"), body.class_id, body.date, cls["schedule_time"], cls["room"], reason, actor.user["id"], ts, actor.institution_id),
        )
        log_audit(conn, actor, "LECTURE_CANCELLED", class_id=body.class_id, reason=f"{body.date}: {reason}")
    return {"ok": True}


class LectureOverrideIn(BaseModel):
    class_id: str
    original_date: str = Field(pattern=DATE)
    status: Literal["CANCELLED", "RESCHEDULED"]
    new_date: str | None = Field(default=None, pattern=DATE)
    new_schedule_time: str | None = Field(default=None, max_length=120)
    new_room: str | None = Field(default=None, max_length=120)
    reason: str | None = Field(default=None, max_length=300)


@router.post("/lecture-overrides")
def upsert_lecture_override(body: LectureOverrideIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    ts = now_iso()
    with transaction() as conn:
        cls = require_class_access(conn, actor, body.class_id)
        new_date = (body.new_date or body.original_date) if body.status == "RESCHEDULED" else None
        if body.status == "RESCHEDULED" and new_date and new_date != body.original_date:
            if _matches_weekday(cls.get("day_of_week"), date.fromisoformat(new_date)):
                existing_ov = row(
                    conn.execute(
                        "SELECT status FROM lecture_overrides WHERE class_id = ? AND original_date = ?",
                        (cls["id"], new_date),
                    ).fetchone()
                )
                if not existing_ov:
                    raise HTTPException(
                        400,
                        "That date already has a scheduled lecture for this class. Pick another date or cancel that lecture first.",
                    )
        new_time = ((body.new_schedule_time or "").strip() or cls.get("schedule_time") or "") if body.status == "RESCHEDULED" else None
        new_room = ((body.new_room or "").strip() or cls.get("room") or "") if body.status == "RESCHEDULED" else None
        reason = (body.reason or "").strip() or None
        ov_id = new_id("ov")
        conn.execute(
            """INSERT INTO lecture_overrides
               (id, class_id, original_date, original_schedule_time, original_room, status, new_date, new_schedule_time, new_room, reason, created_by, created_at, institution_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(class_id, original_date) DO UPDATE SET
                 status = excluded.status,
                 new_date = excluded.new_date,
                 new_schedule_time = excluded.new_schedule_time,
                 new_room = excluded.new_room,
                 reason = excluded.reason,
                 created_by = excluded.created_by""",
            (
                ov_id,
                cls["id"],
                body.original_date,
                cls.get("schedule_time") or "",
                cls.get("room") or "",
                body.status,
                new_date,
                new_time,
                new_room,
                reason,
                actor.user["id"],
                ts,
                actor.institution_id,
            ),
        )
        saved = row(
            conn.execute(
                "SELECT * FROM lecture_overrides WHERE class_id = ? AND original_date = ?",
                (cls["id"], body.original_date),
            ).fetchone()
        )
        log_audit(
            conn,
            actor,
            "LECTURE_CANCELLED" if body.status == "CANCELLED" else "LECTURE_RESCHEDULED",
            class_id=cls["id"],
            reason=f"{body.original_date}" + (f" -> {new_date} {new_time}" if body.status == "RESCHEDULED" else "") + (f" ({reason})" if reason else ""),
        )
    return saved


@router.delete("/lecture-overrides/{override_id}")
def delete_lecture_override(override_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    with transaction() as conn:
        ov = row(conn.execute("SELECT * FROM lecture_overrides WHERE id = ?", (override_id,)).fetchone())
        if not ov:
            raise HTTPException(404, "Override not found.")
        require_class_access(conn, actor, ov["class_id"])
        conn.execute("DELETE FROM lecture_overrides WHERE id = ?", (override_id,))
        conn.execute("DELETE FROM cancelled_lectures WHERE class_id = ? AND date = ?", (ov["class_id"], ov["original_date"]))
        log_audit(conn, actor, "LECTURE_OVERRIDE_REMOVED", class_id=ov["class_id"], reason=ov["original_date"])
    return {"ok": True}


@router.post("/admin/missed-sessions/follow-up")
def follow_up_missed_session(body: FollowUpIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    with transaction() as conn:
        fac = row(conn.execute("SELECT id, name, email FROM faculty WHERE id = ? AND institution_id = ?", (body.faculty_id, actor.institution_id)).fetchone())
        if not fac:
            raise HTTPException(404, "Assigned instructor not found.")
        subj_name = subject_name_for_class(conn, body.class_id)
        subj_line = f"Follow-up: Unrecorded Attendance for {subj_name} ({body.date})"
        msg = (body.message or "").strip() or (
            f"Hi {fac['name']}, attendance for {subj_name} on {body.date} has not been finalized yet. "
            "Please submit the roll call or contact the academic office if the lecture was cancelled."
        )
        log_audit(
            conn,
            actor,
            "MISSED_SESSION_FOLLOWUP",
            class_id=body.class_id,
            reason=f"{body.date} -> {fac['name']} ({fac['email']})",
        )
    status, _err = deliver_alert(fac["email"], subj_line, msg, student_id=fac["id"], channel="EMAIL")
    return {"ok": True, "recipient": fac["email"], "faculty_name": fac["name"], "status": status}
