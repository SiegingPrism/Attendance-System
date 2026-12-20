"""Phase 9.3: Structured Syllabus Completion & Lecture Progress Tracking."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_class_access, require_permission, require_roles
from ..services import all_rows, get_session, log_audit

router = APIRouter(prefix="/api/syllabus", tags=["syllabus"])

ProgressStatus = Literal["NOT_STARTED", "IN_PROGRESS", "COMPLETED"]


class TopicIn(BaseModel):
    subject_id: str | None = None
    subject_code: str | None = None
    department_id: str | None = None
    term_id: str | None = None
    unit_number: int = Field(default=1, ge=1, le=50)
    chapter: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=1, max_length=300)
    planned_hours: float = Field(default=1.0, gt=0, le=200)
    sequence_order: int = Field(default=0, ge=0)


class TopicImportIn(BaseModel):
    rows: list[TopicIn] = Field(min_length=1, max_length=2000)
    term_id: str | None = None
    replace_existing: bool = False


class ProgressEntryIn(BaseModel):
    topic_id: str = Field(min_length=1)
    status: ProgressStatus = "COMPLETED"
    duration_hours: float = Field(default=1.0, gt=0, le=24)
    is_revision: bool = False
    notes: str | None = Field(default=None, max_length=2000)
    homework: str | None = Field(default=None, max_length=2000)


class SessionProgressIn(BaseModel):
    entries: list[ProgressEntryIn] = Field(max_length=50)


def _require_syllabus_admin(actor: Actor) -> None:
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")


def _resolve_subject(conn, institution_id: str, subject_id: str | None, subject_code: str | None) -> dict | None:
    if subject_id:
        return row(conn.execute("SELECT * FROM subjects WHERE id = ? AND institution_id = ?", (subject_id, institution_id)).fetchone())
    if subject_code:
        return row(
            conn.execute(
                "SELECT * FROM subjects WHERE UPPER(code) = UPPER(?) AND institution_id = ?",
                (subject_code.strip(), institution_id),
            ).fetchone()
        )
    return None


@router.get("/topics")
def list_topics(
    subject_id: str | None = Query(default=None),
    term_id: str | None = Query(default=None),
    department_id: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    with transaction(write=False) as conn:
        sql = """SELECT st.*, s.name AS subject_name, s.code AS subject_code, d.name AS department_name
                 FROM syllabus_topics st
                 JOIN subjects s ON s.id = st.subject_id
                 LEFT JOIN departments d ON d.id = st.department_id
                 WHERE st.institution_id = ?"""
        params: list = [actor.institution_id]
        if subject_id:
            sql += " AND st.subject_id = ?"
            params.append(subject_id)
        if term_id:
            sql += " AND (st.term_id = ? OR st.term_id IS NULL)"
            params.append(term_id)
        if department_id:
            sql += " AND st.department_id = ?"
            params.append(department_id)
        elif actor.department_id:
            sql += " AND (st.department_id = ? OR s.department_id = ?)"
            params.extend([actor.department_id, actor.department_id])
        sql += " ORDER BY s.code, st.unit_number, st.sequence_order, st.created_at"
        topics = all_rows(conn, sql, tuple(params))

        prog_rows = all_rows(
            conn,
            "SELECT topic_id, status, duration_hours, is_revision, notes, homework, updated_at FROM lecture_progress WHERE institution_id = ? ORDER BY updated_at ASC",
            (actor.institution_id,),
        )
        prog_by_topic: dict[str, dict] = {}
        for p in prog_rows:
            entry = prog_by_topic.setdefault(
                p["topic_id"],
                {"status": "NOT_STARTED", "actual_hours": 0.0, "revision_count": 0, "latest_notes": None, "latest_homework": None, "last_updated": None},
            )
            entry["actual_hours"] = round(entry["actual_hours"] + float(p["duration_hours"] or 0), 2)
            if p["is_revision"]:
                entry["revision_count"] += 1
            if p["status"] == "COMPLETED" or entry["status"] != "COMPLETED":
                entry["status"] = p["status"]
            if p.get("notes"):
                entry["latest_notes"] = p["notes"]
            if p.get("homework"):
                entry["latest_homework"] = p["homework"]
            entry["last_updated"] = p.get("updated_at")

        for t in topics:
            p = prog_by_topic.get(t["id"])
            t["status"] = p["status"] if p else "NOT_STARTED"
            t["actual_hours"] = p["actual_hours"] if p else 0.0
            t["revision_count"] = p["revision_count"] if p else 0
            t["latest_notes"] = p["latest_notes"] if p else None
            t["latest_homework"] = p["latest_homework"] if p else None
            t["last_updated"] = p["last_updated"] if p else None
    return {"topics": topics}


@router.post("/topics")
def create_topic(body: TopicIn, actor: Actor = Depends(current_actor)):
    _require_syllabus_admin(actor)
    with transaction() as conn:
        sub = _resolve_subject(conn, actor.institution_id, body.subject_id, body.subject_code)
        if not sub:
            raise HTTPException(404, "Subject not found in this institution.")
        dept_id = body.department_id or sub.get("department_id")
        if actor.department_id and dept_id != actor.department_id:
            raise HTTPException(403, "You can only manage syllabi within your department.")
        ver_row = conn.execute(
            "SELECT COALESCE(MAX(version), 1) FROM syllabus_topics WHERE institution_id = ? AND subject_id = ?",
            (actor.institution_id, sub["id"]),
        ).fetchone()
        version = int(ver_row[0] or 1)
        tid = new_id("syl")
        ts = now_iso()
        conn.execute(
            """INSERT INTO syllabus_topics
               (id, institution_id, subject_id, department_id, term_id, unit_number, chapter, topic, planned_hours, sequence_order, version, created_by, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                tid, actor.institution_id, sub["id"], dept_id, body.term_id,
                body.unit_number, body.chapter.strip(), body.topic.strip(),
                body.planned_hours, body.sequence_order, version, actor.user["id"], ts,
            ),
        )
        log_audit(conn, actor, "SYLLABUS_TOPIC_CREATED", reason=f"{sub['code']} U{body.unit_number}: {body.topic.strip()}")
        created = row(conn.execute("SELECT * FROM syllabus_topics WHERE id = ?", (tid,)).fetchone())
    return created


@router.post("/topics/import")
def import_topics(body: TopicImportIn, actor: Actor = Depends(current_actor)):
    _require_syllabus_admin(actor)
    with transaction() as conn:
        ts = now_iso()
        imported = 0
        skipped_duplicates = 0
        affected_subjects: set[str] = set()
        seen_in_batch: set[tuple[str, int, str, str]] = set()
        prepared: list[tuple] = []

        # Track version per subject
        version_cache: dict[str, int] = {}

        for idx, item in enumerate(body.rows, start=1):
            sub = _resolve_subject(conn, actor.institution_id, item.subject_id, item.subject_code)
            if not sub:
                raise HTTPException(400, f"Row {idx}: subject not found.")
            dept_id = item.department_id or sub.get("department_id")
            if actor.department_id and dept_id != actor.department_id:
                raise HTTPException(403, f"Row {idx}: subject is outside your department.")
            key = (sub["id"], item.unit_number, item.chapter.strip().lower(), item.topic.strip().lower())
            if key in seen_in_batch:
                skipped_duplicates += 1
                continue
            seen_in_batch.add(key)
            term_id = item.term_id or body.term_id

            if sub["id"] not in version_cache:
                cur_ver = int(
                    conn.execute(
                        "SELECT COALESCE(MAX(version), 0) FROM syllabus_topics WHERE institution_id = ? AND subject_id = ?",
                        (actor.institution_id, sub["id"]),
                    ).fetchone()[0]
                )
                version_cache[sub["id"]] = (cur_ver + 1) if (body.replace_existing and cur_ver > 0) else max(1, cur_ver)

            if not body.replace_existing:
                exists = conn.execute(
                    """SELECT 1 FROM syllabus_topics
                       WHERE institution_id = ? AND subject_id = ? AND unit_number = ?
                         AND LOWER(chapter) = ? AND LOWER(topic) = ?
                         AND COALESCE(term_id, '') = COALESCE(?, '')""",
                    (actor.institution_id, sub["id"], item.unit_number, item.chapter.strip().lower(), item.topic.strip().lower(), term_id),
                ).fetchone()
                if exists:
                    skipped_duplicates += 1
                    continue

            affected_subjects.add(sub["id"])
            prepared.append((
                new_id("syl"), actor.institution_id, sub["id"], dept_id, term_id,
                item.unit_number, item.chapter.strip(), item.topic.strip(),
                item.planned_hours, item.sequence_order or idx, version_cache[sub["id"]],
                actor.user["id"], ts,
            ))

        if body.replace_existing and affected_subjects:
            for sid in affected_subjects:
                # Only remove unreferenced topics to preserve historical lecture progress
                conn.execute(
                    """DELETE FROM syllabus_topics
                       WHERE institution_id = ? AND subject_id = ?
                         AND id NOT IN (SELECT DISTINCT topic_id FROM lecture_progress WHERE institution_id = ?)""",
                    (actor.institution_id, sid, actor.institution_id),
                )

        if prepared:
            conn.executemany(
                """INSERT INTO syllabus_topics
                   (id, institution_id, subject_id, department_id, term_id, unit_number, chapter, topic, planned_hours, sequence_order, version, created_by, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                prepared,
            )
            imported = len(prepared)
        log_audit(
            conn, actor, "SYLLABUS_IMPORTED",
            reason=f"imported={imported}, skipped_duplicates={skipped_duplicates}, subjects={len(affected_subjects)}",
        )
    return {
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "versions": version_cache,
    }


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: str, actor: Actor = Depends(current_actor)):
    _require_syllabus_admin(actor)
    with transaction() as conn:
        t = row(conn.execute("SELECT * FROM syllabus_topics WHERE id = ? AND institution_id = ?", (topic_id, actor.institution_id)).fetchone())
        if not t:
            raise HTTPException(404, "Syllabus topic not found.")
        if actor.department_id and t.get("department_id") != actor.department_id:
            raise HTTPException(403, "Topic is outside your department.")
        conn.execute("DELETE FROM syllabus_topics WHERE id = ? AND institution_id = ?", (topic_id, actor.institution_id))
        log_audit(conn, actor, "SYLLABUS_TOPIC_DELETED", reason=f"{t['chapter']} / {t['topic']}")
    return {"ok": True}


@router.get("/sessions/{session_id}/progress")
def get_session_progress(session_id: str, actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        sess = get_session(conn, session_id)
        if not sess or sess["institution_id"] != actor.institution_id:
            raise HTTPException(404, "Session not found.")
        if actor.role in ("FACULTY", "ADMIN"):
            require_class_access(conn, actor, sess["class_id"], on_date=sess["start_time"][:10])
        items = all_rows(
            conn,
            """SELECT lp.*, st.unit_number, st.chapter, st.topic, st.planned_hours
               FROM lecture_progress lp
               JOIN syllabus_topics st ON st.id = lp.topic_id
               WHERE lp.session_id = ? AND lp.institution_id = ?
               ORDER BY st.unit_number, st.sequence_order""",
            (session_id, actor.institution_id),
        )
    return {"entries": items}


@router.put("/sessions/{session_id}/progress")
def save_session_progress(session_id: str, body: SessionProgressIn, actor: Actor = Depends(current_actor)):
    """Save/upsert one or more syllabus topic progress entries for a lecture session (independent of attendance closing)."""
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction() as conn:
        sess = get_session(conn, session_id)
        if not sess or sess["institution_id"] != actor.institution_id:
            raise HTTPException(404, "Session not found.")
        cls = require_class_access(conn, actor, sess["class_id"], on_date=sess["start_time"][:10])
        acting_faculty_id = actor.faculty["id"] if (actor.role == "FACULTY" and actor.faculty) else cls["faculty_id"]
        ts = now_iso()

        seen_topics: set[str] = set()
        saved = 0
        for entry in body.entries:
            if entry.topic_id in seen_topics:
                continue
            seen_topics.add(entry.topic_id)
            topic = row(
                conn.execute(
                    "SELECT id, subject_id, topic FROM syllabus_topics WHERE id = ? AND institution_id = ?",
                    (entry.topic_id, actor.institution_id),
                ).fetchone()
            )
            if not topic:
                raise HTTPException(404, f"Syllabus topic {entry.topic_id} not found in this institution.")
            existing = row(
                conn.execute(
                    "SELECT id, status FROM lecture_progress WHERE session_id = ? AND topic_id = ?",
                    (session_id, entry.topic_id),
                ).fetchone()
            )
            if existing:
                conn.execute(
                    """UPDATE lecture_progress
                       SET status = ?, duration_hours = ?, is_revision = ?, notes = ?, homework = ?, updated_at = ?, faculty_id = ?
                       WHERE id = ?""",
                    (
                        entry.status, entry.duration_hours, int(entry.is_revision),
                        (entry.notes or "").strip() or None, (entry.homework or "").strip() or None,
                        ts, acting_faculty_id, existing["id"],
                    ),
                )
                log_audit(
                    conn, actor, "SYLLABUS_PROGRESS_UPDATED",
                    session_id=session_id, class_id=sess["class_id"],
                    old_status=existing["status"], new_status=entry.status,
                    reason=topic["topic"],
                )
            else:
                conn.execute(
                    """INSERT INTO lecture_progress
                       (id, institution_id, session_id, class_id, topic_id, faculty_id, status, duration_hours, is_revision, notes, homework, recorded_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        new_id("lp"), actor.institution_id, session_id, sess["class_id"],
                        entry.topic_id, acting_faculty_id, entry.status, entry.duration_hours,
                        int(entry.is_revision), (entry.notes or "").strip() or None,
                        (entry.homework or "").strip() or None, ts, ts,
                    ),
                )
                log_audit(
                    conn, actor, "SYLLABUS_PROGRESS_LOGGED",
                    session_id=session_id, class_id=sess["class_id"],
                    new_status=entry.status, reason=topic["topic"],
                )
            saved += 1
    return {"ok": True, "saved": saved}


@router.get("/analytics")
def syllabus_analytics(
    term_id: str | None = Query(default=None),
    department_id: str | None = Query(default=None),
    actor: Actor = Depends(current_actor),
):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    today_dt = datetime.now()
    with transaction(write=False) as conn:
        # Compute term elapsed ratio if term_id provided or active term exists
        term = None
        if term_id:
            term = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (term_id, actor.institution_id)).fetchone())
        else:
            term = row(conn.execute("SELECT * FROM academic_terms WHERE status = 'ACTIVE' AND institution_id = ? ORDER BY start_date DESC LIMIT 1", (actor.institution_id,)).fetchone())
        elapsed_pct = 50.0
        if term:
            try:
                s_dt = datetime.fromisoformat(term["start_date"])
                e_dt = datetime.fromisoformat(term["end_date"])
                total_days = max(1, (e_dt - s_dt).days)
                passed_days = max(0, min(total_days, (today_dt - s_dt).days))
                elapsed_pct = round((passed_days / total_days) * 100, 1)
            except ValueError:
                elapsed_pct = 50.0

        sub_sql = """SELECT s.id, s.name, s.code, s.department_id, d.name AS department_name
                     FROM subjects s
                     LEFT JOIN departments d ON d.id = s.department_id
                     WHERE s.institution_id = ?"""
        sub_params: list = [actor.institution_id]
        if department_id:
            sub_sql += " AND s.department_id = ?"
            sub_params.append(department_id)
        elif actor.department_id:
            sub_sql += " AND s.department_id = ?"
            sub_params.append(actor.department_id)
        subjects = all_rows(conn, sub_sql, tuple(sub_params))

        topics = all_rows(conn, "SELECT * FROM syllabus_topics WHERE institution_id = ?", (actor.institution_id,))
        progress = all_rows(conn, "SELECT * FROM lecture_progress WHERE institution_id = ?", (actor.institution_id,))

        topic_status: dict[str, str] = {}
        topic_hours: dict[str, float] = {}
        faculty_hours: dict[str, float] = {}
        for p in progress:
            tid = p["topic_id"]
            if p["status"] == "COMPLETED" or topic_status.get(tid) != "COMPLETED":
                topic_status[tid] = p["status"]
            hrs = float(p["duration_hours"] or 0)
            topic_hours[tid] = topic_hours.get(tid, 0.0) + hrs
            fid = p["faculty_id"]
            faculty_hours[fid] = faculty_hours.get(fid, 0.0) + hrs

        by_subject = []
        dept_agg: dict[str, dict] = {}
        for sub in subjects:
            sub_topics = [t for t in topics if t["subject_id"] == sub["id"] and (not term_id or not t.get("term_id") or t["term_id"] == term_id)]
            total = len(sub_topics)
            completed = sum(1 for t in sub_topics if topic_status.get(t["id"]) == "COMPLETED")
            in_prog = sum(1 for t in sub_topics if topic_status.get(t["id"]) == "IN_PROGRESS")
            pending = total - completed
            planned_hours = round(sum(float(t["planned_hours"] or 0) for t in sub_topics), 2)
            actual_hours = round(sum(topic_hours.get(t["id"], 0.0) for t in sub_topics), 2)
            pct = round((completed / total) * 100, 1) if total > 0 else 0.0
            behind = total > 0 and pct + 10.0 < elapsed_pct
            rem_hours = max(0.0, planned_hours - actual_hours)
            est_date = (today_dt + timedelta(days=int(rem_hours * 2.5))).date().isoformat() if pending > 0 and rem_hours > 0 else None

            by_subject.append({
                "subject_id": sub["id"],
                "subject_code": sub["code"],
                "subject_name": sub["name"],
                "department_id": sub.get("department_id"),
                "department_name": sub.get("department_name") or "—",
                "total_topics": total,
                "completed_topics": completed,
                "in_progress_topics": in_prog,
                "pending_topics": pending,
                "planned_hours": planned_hours,
                "actual_hours": actual_hours,
                "completion_pct": pct,
                "behind_schedule": behind,
                "estimated_completion_date": est_date,
            })

            dkey = sub.get("department_id") or "unassigned"
            d_bucket = dept_agg.setdefault(dkey, {"department_name": sub.get("department_name") or "Unassigned", "total_topics": 0, "completed_topics": 0, "planned_hours": 0.0, "actual_hours": 0.0})
            d_bucket["total_topics"] += total
            d_bucket["completed_topics"] += completed
            d_bucket["planned_hours"] = round(d_bucket["planned_hours"] + planned_hours, 2)
            d_bucket["actual_hours"] = round(d_bucket["actual_hours"] + actual_hours, 2)

        by_department = [
            {
                **v,
                "completion_pct": round((v["completed_topics"] / v["total_topics"]) * 100, 1) if v["total_topics"] > 0 else 0.0,
            }
            for v in dept_agg.values()
        ]

        faculty_rows = all_rows(conn, "SELECT id, name, employee_id FROM faculty WHERE institution_id = ?", (actor.institution_id,))
        by_faculty = [
            {"faculty_id": f["id"], "name": f["name"], "employee_id": f["employee_id"], "hours_logged": round(faculty_hours.get(f["id"], 0.0), 2)}
            for f in faculty_rows
            if faculty_hours.get(f["id"], 0.0) > 0
        ]

    return {
        "term_elapsed_pct": elapsed_pct,
        "subjects": by_subject,
        "departments": by_department,
        "faculty": by_faculty,
    }


@router.get("/student-progress")
def student_syllabus_progress(actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    stu = actor.student
    if not stu:
        raise HTTPException(404, "Student profile not found.")
    with transaction(write=False) as conn:
        class_rows = all_rows(
            conn,
            """SELECT DISTINCT c.id AS class_id, c.subject_id, s.name AS subject_name, s.code AS subject_code
               FROM enrollments e
               JOIN classes c ON c.id = e.class_id
               JOIN subjects s ON s.id = c.subject_id
               WHERE e.student_id = ? AND c.institution_id = ?""",
            (stu["id"], actor.institution_id),
        )
        subject_ids = list({c["subject_id"] for c in class_rows})
        if not subject_ids:
            return {"subjects": [], "missed_topics": []}
        ph = ", ".join("?" for _ in subject_ids)
        topics = all_rows(
            conn,
            f"""SELECT * FROM syllabus_topics
                WHERE institution_id = ? AND subject_id IN ({ph})
                ORDER BY unit_number, sequence_order""",
            (actor.institution_id, *subject_ids),
        )
        prog_rows = all_rows(
            conn,
            "SELECT * FROM lecture_progress WHERE institution_id = ? ORDER BY updated_at ASC",
            (actor.institution_id,),
        )
        prog_by_topic: dict[str, dict] = {}
        for p in prog_rows:
            entry = prog_by_topic.setdefault(p["topic_id"], {"status": "NOT_STARTED", "notes": None, "homework": None})
            if p["status"] == "COMPLETED" or entry["status"] != "COMPLETED":
                entry["status"] = p["status"]
            if p.get("notes"):
                entry["notes"] = p["notes"]
            if p.get("homework"):
                entry["homework"] = p["homework"]

        # Topics covered during lectures where this student was ABSENT
        missed_topics = all_rows(
            conn,
            """SELECT DISTINCT st.topic, st.chapter, st.unit_number, s.name AS subject_name,
                      substr(sess.start_time, 1, 10) AS lecture_date, lp.notes, lp.homework
               FROM records r
               JOIN sessions sess ON sess.id = r.session_id
               JOIN lecture_progress lp ON lp.session_id = r.session_id
               JOIN syllabus_topics st ON st.id = lp.topic_id
               JOIN subjects s ON s.id = st.subject_id
               WHERE r.student_id = ? AND r.status = 'ABSENT' AND r.institution_id = ?
               ORDER BY lecture_date DESC""",
            (stu["id"], actor.institution_id),
        )

        subjects_out = []
        seen_sub: set[str] = set()
        for c in class_rows:
            sid = c["subject_id"]
            if sid in seen_sub:
                continue
            seen_sub.add(sid)
            sub_topics = [t for t in topics if t["subject_id"] == sid]
            chapters: dict[str, dict] = {}
            completed_total = 0
            for t in sub_topics:
                p = prog_by_topic.get(t["id"], {"status": "NOT_STARTED", "notes": None, "homework": None})
                if p["status"] == "COMPLETED":
                    completed_total += 1
                ch_key = f"Unit {t['unit_number']}: {t['chapter']}"
                ch = chapters.setdefault(ch_key, {"chapter": ch_key, "total": 0, "completed": 0, "topics": []})
                ch["total"] += 1
                if p["status"] == "COMPLETED":
                    ch["completed"] += 1
                ch["topics"].append({
                    "id": t["id"],
                    "topic": t["topic"],
                    "status": p["status"],
                    "notes": p["notes"],
                    "homework": p["homework"],
                })
            total = len(sub_topics)
            subjects_out.append({
                "subject_id": sid,
                "subject_code": c["subject_code"],
                "subject_name": c["subject_name"],
                "total_topics": total,
                "completed_topics": completed_total,
                "completion_pct": round((completed_total / total) * 100, 1) if total > 0 else 0.0,
                "chapters": list(chapters.values()),
            })
    return {"subjects": subjects_out, "missed_topics": missed_topics}
