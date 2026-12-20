"""School-only features: Daily Homeroom Register with parent alerts & Homework/Digital Diary."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_roles, require_school_mode
from ..services import all_rows, log_audit

router = APIRouter(prefix="/api/school", tags=["school"])


class DiaryEntryIn(BaseModel):
    semester: int = Field(ge=1, le=12)
    division: str = Field(min_length=1, max_length=10)
    subject_id: str | None = None
    title: str = Field(min_length=2, max_length=160)
    content: str = Field(min_length=2, max_length=2000)
    due_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    entry_type: Literal["HOMEWORK", "NOTICE", "REMARK"] = "HOMEWORK"


class HomeroomMarkItem(BaseModel):
    student_id: str = Field(min_length=1)
    status: Literal["PRESENT", "ABSENT", "LATE", "HALF_DAY", "EXCUSED"]


class HomeroomMarkIn(BaseModel):
    semester: int = Field(ge=1, le=12)
    division: str = Field(min_length=1, max_length=10)
    date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    marks: list[HomeroomMarkItem] = Field(min_length=1, max_length=200)
    notify_parents: bool = True


@router.get("/diary")
def list_diary_entries(
    semester: int | None = Query(default=None, ge=1, le=12),
    division: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    require_school_mode(actor, "Homework & digital diary")
    with transaction(write=False) as conn:
        sql = """SELECT d.*, s.name AS subject_name, s.code AS subject_code
                 FROM school_diary_entries d
                 LEFT JOIN subjects s ON s.id = d.subject_id
                 WHERE d.institution_id = ?"""
        params: list = [actor.institution_id]
        if actor.role == "STUDENT" and actor.student:
            sql += " AND d.semester = ? AND d.division = ?"
            params.extend([actor.student["semester"], actor.student["division"]])
        else:
            if semester is not None:
                sql += " AND d.semester = ?"
                params.append(semester)
            if division:
                sql += " AND UPPER(d.division) = UPPER(?)"
                params.append(division.strip())
        sql += " ORDER BY d.created_at DESC LIMIT 100"
        items = all_rows(conn, sql, tuple(params))
    return {"entries": items}


@router.post("/diary")
def create_diary_entry(body: DiaryEntryIn, actor: Actor = Depends(current_actor)):
    require_school_mode(actor, "Homework & digital diary")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    eid = new_id("dry")
    ts = now_iso()
    div = body.division.strip().upper()
    with transaction() as conn:
        if body.subject_id:
            sub = conn.execute(
                "SELECT 1 FROM subjects WHERE id = ? AND institution_id = ?",
                (body.subject_id, actor.institution_id),
            ).fetchone()
            if not sub:
                raise HTTPException(404, "Subject not found.")
        conn.execute(
            """INSERT INTO school_diary_entries
               (id, institution_id, semester, division, subject_id, title, content, due_date, entry_type, created_by, created_by_name, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                eid, actor.institution_id, body.semester, div, body.subject_id,
                body.title.strip(), body.content.strip(), body.due_date, body.entry_type,
                actor.user["id"], actor.user["name"], ts,
            ),
        )
        log_audit(conn, actor, "SCHOOL_DIARY_CREATED", reason=f"Grade {body.semester}-{div}: {body.title.strip()}")
        created = row(conn.execute("SELECT * FROM school_diary_entries WHERE id = ?", (eid,)).fetchone())
    return created


@router.delete("/diary/{entry_id}")
def delete_diary_entry(entry_id: str, actor: Actor = Depends(current_actor)):
    require_school_mode(actor, "Homework & digital diary")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction() as conn:
        existing = row(conn.execute(
            "SELECT * FROM school_diary_entries WHERE id = ? AND institution_id = ?",
            (entry_id, actor.institution_id),
        ).fetchone())
        if not existing:
            raise HTTPException(404, "Diary entry not found.")
        if actor.role == "FACULTY" and existing["created_by"] != actor.user["id"]:
            raise HTTPException(403, "You can only delete diary entries you created.")
        conn.execute("DELETE FROM school_diary_entries WHERE id = ?", (entry_id,))
        log_audit(conn, actor, "SCHOOL_DIARY_DELETED", reason=existing["title"])
    return {"ok": True}


@router.get("/homeroom/students")
def homeroom_students(
    semester: int = Query(ge=1, le=12),
    division: str = Query(min_length=1, max_length=10),
    date: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    require_school_mode(actor, "Daily homeroom roll-call")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    target_date = date or now_iso()[:10]
    div = division.strip().upper()
    with transaction(write=False) as conn:
        students = all_rows(
            conn,
            """SELECT id, name, roll_number, enrollment_number, semester, division, email
               FROM students
               WHERE institution_id = ? AND semester = ? AND UPPER(division) = ?
               ORDER BY LENGTH(roll_number), roll_number, name""",
            (actor.institution_id, semester, div),
        )
        # Fetch latest daily status recorded for each student on target_date (if any)
        status_map: dict[str, str] = {}
        if students:
            ids = [s["id"] for s in students]
            ph = ", ".join("?" for _ in ids)
            recs = all_rows(
                conn,
                f"""SELECT student_id, status FROM records
                    WHERE institution_id = ? AND student_id IN ({ph})
                      AND SUBSTR(marked_at, 1, 10) = ?
                    ORDER BY marked_at ASC""",
                (actor.institution_id, *ids, target_date),
            )
            for r in recs:
                status_map[r["student_id"]] = r["status"]
        for s in students:
            s["today_status"] = status_map.get(s["id"])
    return {"date": target_date, "semester": semester, "division": div, "students": students}


@router.post("/homeroom/mark")
def mark_homeroom_roll_call(body: HomeroomMarkIn, actor: Actor = Depends(current_actor)):
    """Save a daily homeroom roll-call for a Grade & Section and queue parent alerts for ABSENT/LATE students."""
    require_school_mode(actor, "Daily homeroom roll-call")
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    target_date = body.date or now_iso()[:10]
    ts = now_iso()
    div = body.division.strip().upper()
    session_id = f"homeroom-{actor.institution_id}-{body.semester}-{div}-{target_date}"
    alerts_queued = 0
    saved = 0

    with transaction() as conn:
        # Pick an existing class for this cohort, or create a Homeroom subject/class so the FK is always valid.
        faculty_id = actor.faculty["id"] if actor.faculty else actor.user["id"]
        cls = row(conn.execute(
            "SELECT id FROM classes WHERE institution_id = ? AND semester = ? AND UPPER(division) = ? LIMIT 1",
            (actor.institution_id, body.semester, div),
        ).fetchone())
        if cls:
            class_id = cls["id"]
        else:
            hr_sub_id = f"sub-hr-{actor.institution_id}-{body.semester}"
            if not conn.execute("SELECT 1 FROM subjects WHERE id = ?", (hr_sub_id,)).fetchone():
                dept = conn.execute("SELECT id FROM departments WHERE institution_id = ? LIMIT 1", (actor.institution_id,)).fetchone()
                conn.execute(
                    "INSERT INTO subjects (id, name, code, credits, department_id, semester, institution_id) VALUES (?,?,?,?,?,?,?)",
                    (hr_sub_id, "Homeroom Roll Call", f"HR{body.semester}", 0, dept[0] if dept else None, body.semester, actor.institution_id),
                )
            class_id = f"cls-hr-{actor.institution_id}-{body.semester}-{div}"
            if not conn.execute("SELECT 1 FROM classes WHERE id = ?", (class_id,)).fetchone():
                conn.execute(
                    """INSERT INTO classes (id, subject_id, faculty_id, institution_id, semester, division, schedule_time, room, day_of_week)
                       VALUES (?,?,?,?,?,?, '08:30 AM', 'Homeroom', 'Daily')""",
                    (class_id, hr_sub_id, faculty_id, actor.institution_id, body.semester, div),
                )

        # Ensure a closed daily session exists so records join cleanly in reports
        existing_sess = conn.execute("SELECT 1 FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not existing_sess:
            conn.execute(
                """INSERT INTO sessions
                   (id, class_id, faculty_id, institution_id, start_time, end_time, status, topic, mode, session_type, component_type)
                   VALUES (?,?,?,?,?,?,?,?, 'MANUAL', 'DAILY', 'THEORY')""",
                (
                    session_id, class_id, faculty_id,
                    actor.institution_id, f"{target_date}T08:30:00", f"{target_date}T08:45:00",
                    "CLOSED", f"Daily Homeroom Roll Call · Grade {body.semester} {div}",
                ),
            )

        for item in body.marks:
            stu = row(conn.execute(
                "SELECT id, name, email FROM students WHERE id = ? AND institution_id = ?",
                (item.student_id, actor.institution_id),
            ).fetchone())
            if not stu:
                continue
            rec_id = f"hr-{session_id}-{stu['id']}"
            existing_rec = conn.execute(
                "SELECT id FROM records WHERE session_id = ? AND student_id = ?",
                (session_id, stu["id"]),
            ).fetchone()
            if existing_rec:
                conn.execute(
                    "UPDATE records SET status = ?, marked_at = ?, marked_by = ? WHERE id = ?",
                    (item.status, f"{target_date}T08:30:00", actor.user["name"], existing_rec[0]),
                )
            else:
                conn.execute(
                    """INSERT INTO records
                       (id, session_id, student_id, class_id, institution_id, status, marked_at, marked_by, method)
                       VALUES (?,?,?,?,?,?,?,?, 'MANUAL')""",
                    (
                        rec_id, session_id, stu["id"], class_id, actor.institution_id,
                        item.status, f"{target_date}T08:30:00", actor.user["name"],
                    ),
                )
            saved += 1
            if body.notify_parents and item.status in ("ABSENT", "LATE"):
                conn.execute(
                    """INSERT INTO notifications
                       (id, student_id, recipient, channel, subject, body, status, institution_id, created_at)
                       VALUES (?,?,?,?,?,?, 'QUEUED', ?, ?)""",
                    (
                        new_id("ntf"), stu["id"], stu.get("email") or "parent",
                        "PARENT_ALERT",
                        f"Attendance Alert: {item.status} ({target_date})",
                        f"Daily Roll-Call Alert: {stu['name']} was marked {item.status} on {target_date} (Grade {body.semester} {div}).",
                        actor.institution_id, ts,
                    ),
                )
                alerts_queued += 1

        log_audit(conn, actor, "HOMEROOM_ROLL_CALL_SAVED", reason=f"Grade {body.semester}-{div} {target_date}: {saved} marked, {alerts_queued} parent alerts")
    return {"ok": True, "session_id": session_id, "date": target_date, "marked": saved, "parent_alerts": alerts_queued}
