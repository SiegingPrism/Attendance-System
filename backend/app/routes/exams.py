"""Phase 9.5 / 9.5.1: Exam Eligibility, Detention & Condonation Management."""
from __future__ import annotations

import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_college_mode, require_permission, require_roles
from ..services import all_rows, get_institution_policy, get_institution_threshold, log_audit, status_credit, term_record_filter

router = APIRouter(prefix="/api", tags=["exams"])

ExamType = Literal["MIDTERM", "PRACTICAL", "INTERNAL", "FINAL", "SUPPLEMENTARY"]
DecisionType = Literal["ELIGIBLE", "SHORTAGE", "PENDING_REVIEW", "CONDONED", "DETAINED", "NO_RECORDS"]


class ExamIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    exam_type: ExamType = "FINAL"
    term_id: str | None = None
    exam_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    cutoff_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    min_overall_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


class DecisionIn(BaseModel):
    student_id: str = Field(min_length=1)
    decision: Literal["ELIGIBLE", "PENDING_REVIEW", "CONDONED", "DETAINED"]
    reason: str = Field(min_length=1, max_length=500)


class CondonationIn(BaseModel):
    exam_id: str | None = None
    term_id: str | None = None
    reason: str = Field(min_length=3, max_length=1000)
    document_name: str | None = Field(default=None, max_length=200)


class CondonationReviewIn(BaseModel):
    action: Literal["RECOMMEND", "APPROVE", "REJECT"]
    comment: str = Field(default="", max_length=500)


def _classes_needed(credit: float, conducted: int, threshold: float) -> int:
    if conducted <= 0 or threshold >= 1.0 - 1e-9:
        return 0
    if (credit / conducted) + 1e-9 >= threshold:
        return 0
    return max(1, math.ceil((threshold * conducted - credit) / (1.0 - threshold) - 1e-9))


def _scoped_student_ids(conn, actor: Actor) -> set[str] | None:
    """Return None for institution-wide access, or the allowed student_id set for HOD/Faculty."""
    if actor.role in ("ADMIN", "SUPER_ADMIN") and not actor.department_id:
        return None
    if actor.department_id:
        return {
            r["id"]
            for r in all_rows(
                conn,
                "SELECT id FROM students WHERE institution_id = ? AND department_id = ?",
                (actor.institution_id, actor.department_id),
            )
        }
    if actor.role == "FACULTY" and actor.faculty:
        fid = actor.faculty["id"]
        enrolled = {
            r["student_id"]
            for r in all_rows(
                conn,
                """SELECT DISTINCT e.student_id
                   FROM enrollments e
                   JOIN classes c ON c.id = e.class_id
                   WHERE c.faculty_id = ? AND c.institution_id = ?""",
                (fid, actor.institution_id),
            )
        }
        return enrolled
    return set()


def _canonical_component(comp: str) -> str:
    if comp in ("PRACTICAL", "LAB", "WORKSHOP"):
        return "PRACTICAL"
    if comp == "TUTORIAL":
        return "TUTORIAL"
    return "THEORY"


def _compute_exam_eligibility(conn, exam: dict, institution_id: str) -> list[dict]:
    """Compute live unrounded eligibility from CLOSED sessions in the exam's term & cutoff date.

    When an exam is FROZEN, returns strictly the stored immutable snapshot rows from
    `eligibility_decisions` so adding, promoting, or removing students never alters history.
    """
    if exam["status"] == "FROZEN":
        snaps = all_rows(
            conn,
            "SELECT * FROM eligibility_decisions WHERE exam_id = ? AND institution_id = ? ORDER BY semester, division, roll_number",
            (exam["id"], institution_id),
        )
        return [
            {
                "student_id": snap["student_id"],
                "name": snap.get("student_name") or "Former Student",
                "roll_number": snap.get("roll_number") or "—",
                "enrollment_number": snap.get("enrollment_number") or "—",
                "semester": snap.get("semester") or 0,
                "division": snap.get("division") or "—",
                "department_name": snap.get("department_name") or "—",
                "conducted": snap["conducted"],
                "attended_credit": snap["attended_credit"],
                "raw_ratio": snap["raw_ratio"],
                "display_pct": snap["display_pct"],
                "classes_needed": snap["classes_needed"],
                "decision": snap["decision"],
                "reason": snap.get("reason"),
                "frozen": True,
            }
            for snap in snaps
        ]

    policy = get_institution_policy(conn, institution_id)
    threshold = float(exam["min_overall_threshold"])
    independent = bool(policy["evaluate_components_independently"])
    comp_thresholds = {
        "THEORY": float(policy["min_theory_threshold"]),
        "PRACTICAL": float(policy["min_practical_threshold"]),
        "TUTORIAL": float(policy["min_tutorial_threshold"]),
    }

    students = all_rows(
        conn,
        """SELECT s.id, s.name, s.roll_number, s.enrollment_number, s.semester, s.division, d.name AS department_name
           FROM students s
           LEFT JOIN departments d ON d.id = s.department_id
           WHERE s.institution_id = ?
           ORDER BY s.semester, s.division, s.roll_number""",
        (institution_id,),
    )

    if exam.get("term_id"):
        t_row = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (exam["term_id"], institution_id)).fetchone())
        if t_row:
            term_clause = "(sess.term_id = ? OR (sess.term_id IS NULL AND substr(COALESCE(sess.start_time, r.marked_at), 1, 10) BETWEEN ? AND ?))"
            term_params: list = [t_row["id"], t_row["start_date"], t_row["end_date"]]
        else:
            term_clause = "1 = 0"
            term_params = []
    else:
        clause, params = term_record_filter(conn, "r", "sess", institution_id=institution_id)
        term_clause = clause
        term_params = list(params)

    cutoff_clause = ""
    if exam.get("cutoff_date"):
        cutoff_clause = " AND substr(sess.start_time, 1, 10) <= ?"
        term_params.append(exam["cutoff_date"])

    rec_rows = all_rows(
        conn,
        f"""SELECT r.student_id, r.status, COALESCE(sess.component_type, 'THEORY') AS comp
            FROM records r
            JOIN sessions sess ON sess.id = r.session_id
            WHERE r.institution_id = ? AND sess.status = 'CLOSED' AND {term_clause}{cutoff_clause}""",
        (institution_id, *term_params),
    )

    stats: dict[str, dict] = {}
    comp_stats: dict[str, dict[str, dict]] = {}
    for rec in rec_rows:
        sid = rec["student_id"]
        cr = status_credit(rec["status"], policy)
        bucket = stats.setdefault(sid, {"conducted": 0, "credit": 0.0})
        bucket["conducted"] += 1
        bucket["credit"] += cr
        ck = _canonical_component(rec["comp"])
        cb = comp_stats.setdefault(sid, {}).setdefault(ck, {"conducted": 0, "credit": 0.0})
        cb["conducted"] += 1
        cb["credit"] += cr

    existing_decisions = {
        d["student_id"]: d
        for d in all_rows(conn, "SELECT * FROM eligibility_decisions WHERE exam_id = ? AND institution_id = ?", (exam["id"], institution_id))
    }

    # Restrict approved condonations strictly to this exam OR same academic term.
    if exam.get("term_id"):
        cond_rows = all_rows(
            conn,
            """SELECT student_id FROM condonation_requests
               WHERE institution_id = ? AND status = 'APPROVED'
                 AND (exam_id = ? OR (exam_id IS NULL AND term_id = ?))""",
            (institution_id, exam["id"], exam["term_id"]),
        )
    else:
        cond_rows = all_rows(
            conn,
            "SELECT student_id FROM condonation_requests WHERE institution_id = ? AND status = 'APPROVED' AND exam_id = ?",
            (institution_id, exam["id"]),
        )
    approved_condonations = {c["student_id"] for c in cond_rows}

    results = []
    for stu in students:
        sid = stu["id"]
        b = stats.get(sid, {"conducted": 0, "credit": 0.0})
        conducted = int(b["conducted"])
        credit = float(b["credit"])
        raw_ratio = (credit / conducted) if conducted > 0 else None
        display_pct = round(raw_ratio * 100, 1) if raw_ratio is not None else None
        needed = _classes_needed(credit, conducted, threshold)

        failed_components: list[str] = []
        component_recovery: dict[str, int] = {}
        if independent and sid in comp_stats:
            for ck, cb in comp_stats[sid].items():
                if cb["conducted"] > 0 and (cb["credit"] / cb["conducted"]) + 1e-9 < comp_thresholds[ck]:
                    comp_need = _classes_needed(cb["credit"], cb["conducted"], comp_thresholds[ck])
                    component_recovery[ck] = comp_need
                    failed_components.append(f"{ck} ({round((cb['credit'] / cb['conducted']) * 100, 1)}% < {round(comp_thresholds[ck] * 100)}%, +{comp_need} needed)")
        if component_recovery:
            needed = max(needed, sum(component_recovery.values()))

        dec_row = existing_decisions.get(sid)
        if dec_row and dec_row["decision"] in ("CONDONED", "DETAINED", "ELIGIBLE", "PENDING_REVIEW"):
            decision = dec_row["decision"]
            reason = dec_row.get("reason")
        elif conducted == 0:
            decision = "NO_RECORDS"
            reason = "No finalized attendance records in this period."
        elif raw_ratio is not None and (raw_ratio + 1e-9 >= threshold) and not failed_components:
            decision = "ELIGIBLE"
            reason = None
        elif sid in approved_condonations:
            decision = "CONDONED"
            reason = "Approved condonation request."
        else:
            decision = "SHORTAGE"
            if failed_components:
                reason = f"Component shortage: {', '.join(failed_components)}."
            else:
                reason = f"Below {round(threshold * 100)}% requirement; requires review."

        results.append({
            "student_id": sid,
            "name": stu["name"],
            "roll_number": stu["roll_number"],
            "enrollment_number": stu["enrollment_number"],
            "semester": stu["semester"],
            "division": stu["division"],
            "department_name": stu.get("department_name") or "—",
            "conducted": conducted,
            "attended_credit": round(credit, 2),
            "raw_ratio": round(raw_ratio, 6) if raw_ratio is not None else None,
            "display_pct": display_pct,
            "classes_needed": needed,
            "component_recovery": component_recovery,
            "decision": decision,
            "reason": reason,
            "frozen": False,
        })
    return results


@router.get("/exams")
def list_exams(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        items = all_rows(
            conn,
            """SELECT e.*, t.name AS term_name
               FROM exams e
               LEFT JOIN academic_terms t ON t.id = e.term_id
               WHERE e.institution_id = ?
               ORDER BY e.created_at DESC""",
            (actor.institution_id,),
        )
    return {"exams": items}


@router.post("/exams")
def create_exam(body: ExamIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        threshold = body.min_overall_threshold if body.min_overall_threshold is not None else get_institution_threshold(conn, actor.institution_id)
        eid = new_id("exm")
        ts = now_iso()
        conn.execute(
            """INSERT INTO exams
               (id, institution_id, term_id, name, exam_type, exam_date, cutoff_date, min_overall_threshold, status, frozen_at, created_by, created_at)
               VALUES (?,?,?,?,?,?,?,?, 'DRAFT', NULL, ?, ?)""",
            (eid, actor.institution_id, body.term_id, body.name.strip(), body.exam_type, body.exam_date, body.cutoff_date, threshold, actor.user["id"], ts),
        )
        log_audit(conn, actor, "EXAM_CREATED", reason=f"{body.name.strip()} ({body.exam_type})")
        created = row(conn.execute("SELECT * FROM exams WHERE id = ?", (eid,)).fetchone())
    return created


@router.get("/exams/{exam_id}/eligibility")
def get_exam_eligibility(exam_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction(write=False) as conn:
        exam = row(conn.execute("SELECT * FROM exams WHERE id = ? AND institution_id = ?", (exam_id, actor.institution_id)).fetchone())
        if not exam:
            raise HTTPException(404, "Exam not found.")
        rows_out = _compute_exam_eligibility(conn, exam, actor.institution_id)
        allowed = _scoped_student_ids(conn, actor)
        if allowed is not None:
            rows_out = [r for r in rows_out if r["student_id"] in allowed]
    counts: dict[str, int] = {}
    for r in rows_out:
        counts[r["decision"]] = counts.get(r["decision"], 0) + 1
    return {"exam": exam, "counts": counts, "students": rows_out}


@router.post("/exams/{exam_id}/decisions")
def set_eligibility_decision(exam_id: str, body: DecisionIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    if body.decision == "DETAINED":
        require_college_mode(actor, "Exam detention decisions")
    with transaction() as conn:
        exam = row(conn.execute("SELECT * FROM exams WHERE id = ? AND institution_id = ?", (exam_id, actor.institution_id)).fetchone())
        if not exam:
            raise HTTPException(404, "Exam not found.")
        if exam["status"] == "FROZEN":
            raise HTTPException(409, "This exam eligibility list is frozen.")
        allowed = _scoped_student_ids(conn, actor)
        if allowed is not None and body.student_id not in allowed:
            raise HTTPException(403, "Student is outside your scope.")
        live = _compute_exam_eligibility(conn, exam, actor.institution_id)
        target = next((r for r in live if r["student_id"] == body.student_id), None)
        if not target:
            raise HTTPException(404, "Student not found in this institution.")
        ts = now_iso()
        existing = row(conn.execute("SELECT id FROM eligibility_decisions WHERE exam_id = ? AND student_id = ?", (exam_id, body.student_id)).fetchone())
        if existing:
            conn.execute(
                """UPDATE eligibility_decisions
                   SET conducted = ?, attended_credit = ?, raw_ratio = ?, display_pct = ?,
                       classes_needed = ?, decision = ?, reason = ?, decided_by = ?, decided_at = ?,
                       student_name = ?, roll_number = ?, enrollment_number = ?, semester = ?, division = ?, department_name = ?
                   WHERE id = ?""",
                (
                    target["conducted"], target["attended_credit"], target["raw_ratio"], target["display_pct"],
                    target["classes_needed"], body.decision, body.reason.strip(), actor.user["id"], ts,
                    target["name"], target["roll_number"], target["enrollment_number"],
                    target["semester"], target["division"], target["department_name"], existing["id"],
                ),
            )
        else:
            conn.execute(
                """INSERT INTO eligibility_decisions
                   (id, institution_id, exam_id, student_id, conducted, attended_credit, raw_ratio, display_pct, classes_needed, decision, reason, decided_by, decided_at,
                    student_name, roll_number, enrollment_number, semester, division, department_name)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("eld"), actor.institution_id, exam_id, body.student_id,
                    target["conducted"], target["attended_credit"], target["raw_ratio"], target["display_pct"],
                    target["classes_needed"], body.decision, body.reason.strip(), actor.user["id"], ts,
                    target["name"], target["roll_number"], target["enrollment_number"],
                    target["semester"], target["division"], target["department_name"],
                ),
            )
        log_audit(
            conn, actor, f"EXAM_DECISION_{body.decision}",
            student_id=body.student_id,
            old_status=target["decision"], new_status=body.decision,
            reason=f"{exam['name']}: {body.reason.strip()}",
        )
    return {"ok": True, "decision": body.decision}


@router.post("/exams/{exam_id}/freeze")
def freeze_exam_eligibility(exam_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    if actor.department_id:
        raise HTTPException(403, "Only institution-wide administrators can freeze exam eligibility snapshots.")
    with transaction() as conn:
        exam = row(conn.execute("SELECT * FROM exams WHERE id = ? AND institution_id = ?", (exam_id, actor.institution_id)).fetchone())
        if not exam:
            raise HTTPException(404, "Exam not found.")
        if exam["status"] == "FROZEN":
            raise HTTPException(409, "Exam eligibility is already frozen.")
        live = _compute_exam_eligibility(conn, exam, actor.institution_id)
        ts = now_iso()
        for r in live:
            existing = row(conn.execute("SELECT id FROM eligibility_decisions WHERE exam_id = ? AND student_id = ?", (exam_id, r["student_id"])).fetchone())
            if existing:
                conn.execute(
                    """UPDATE eligibility_decisions
                       SET conducted = ?, attended_credit = ?, raw_ratio = ?, display_pct = ?,
                           classes_needed = ?, decision = ?, reason = COALESCE(reason, ?),
                           student_name = ?, roll_number = ?, enrollment_number = ?, semester = ?, division = ?, department_name = ?
                       WHERE id = ?""",
                    (
                        r["conducted"], r["attended_credit"], r["raw_ratio"], r["display_pct"],
                        r["classes_needed"], r["decision"], r["reason"],
                        r["name"], r["roll_number"], r["enrollment_number"],
                        r["semester"], r["division"], r["department_name"], existing["id"],
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO eligibility_decisions
                       (id, institution_id, exam_id, student_id, conducted, attended_credit, raw_ratio, display_pct, classes_needed, decision, reason, decided_by, decided_at,
                        student_name, roll_number, enrollment_number, semester, division, department_name)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        new_id("eld"), actor.institution_id, exam_id, r["student_id"],
                        r["conducted"], r["attended_credit"], r["raw_ratio"], r["display_pct"],
                        r["classes_needed"], r["decision"], r["reason"], actor.user["id"], ts,
                        r["name"], r["roll_number"], r["enrollment_number"],
                        r["semester"], r["division"], r["department_name"],
                    ),
                )
        conn.execute("UPDATE exams SET status = 'FROZEN', frozen_at = ? WHERE id = ?", (ts, exam_id))
        log_audit(conn, actor, "EXAM_ELIGIBILITY_FROZEN", reason=f"Froze snapshot for {exam['name']} ({len(live)} students)")
    return {"ok": True, "frozen_count": len(live), "frozen_at": ts}


@router.get("/condonations")
def list_condonations(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        if actor.role == "STUDENT" and actor.student:
            items = all_rows(
                conn,
                """SELECT c.*, s.name AS student_name, s.roll_number, e.name AS exam_name
                   FROM condonation_requests c
                   JOIN students s ON s.id = c.student_id
                   LEFT JOIN exams e ON e.id = c.exam_id
                   WHERE c.institution_id = ? AND c.student_id = ?
                   ORDER BY c.created_at DESC""",
                (actor.institution_id, actor.student["id"]),
            )
        else:
            items = all_rows(
                conn,
                """SELECT c.*, s.name AS student_name, s.roll_number, e.name AS exam_name
                   FROM condonation_requests c
                   JOIN students s ON s.id = c.student_id
                   LEFT JOIN exams e ON e.id = c.exam_id
                   WHERE c.institution_id = ?
                   ORDER BY c.created_at DESC""",
                (actor.institution_id,),
            )
            allowed = _scoped_student_ids(conn, actor)
            if allowed is not None:
                items = [c for c in items if c["student_id"] in allowed]
    return {"requests": items}


@router.post("/condonations")
def submit_condonation(body: CondonationIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    stu = actor.student
    if not stu:
        raise HTTPException(404, "Student profile not found.")
    with transaction() as conn:
        term_id = body.term_id
        if body.exam_id:
            ex = row(conn.execute("SELECT * FROM exams WHERE id = ? AND institution_id = ?", (body.exam_id, actor.institution_id)).fetchone())
            if not ex:
                raise HTTPException(404, "Exam not found.")
            if ex["status"] == "FROZEN":
                raise HTTPException(409, "Cannot submit condonation requests for a frozen exam.")
            term_id = term_id or ex.get("term_id")
        cid = new_id("cnd")
        ts = now_iso()
        conn.execute(
            """INSERT INTO condonation_requests
               (id, institution_id, student_id, exam_id, term_id, reason, document_name, status, faculty_recommendation, admin_comment, reviewed_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?, 'PENDING', NULL, NULL, NULL, ?, ?)""",
            (cid, actor.institution_id, stu["id"], body.exam_id, term_id, body.reason.strip(), body.document_name, ts, ts),
        )
        created = row(conn.execute("SELECT * FROM condonation_requests WHERE id = ?", (cid,)).fetchone())
    return created


@router.put("/condonations/{req_id}/review")
def review_condonation(req_id: str, body: CondonationReviewIn, actor: Actor = Depends(current_actor)):
    if body.action == "RECOMMEND":
        require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    else:
        require_roles(actor, "ADMIN", "SUPER_ADMIN")
        require_permission(actor, "settings.manage")
    with transaction() as conn:
        req = row(conn.execute("SELECT * FROM condonation_requests WHERE id = ? AND institution_id = ?", (req_id, actor.institution_id)).fetchone())
        if not req:
            raise HTTPException(404, "Condonation request not found.")
        allowed = _scoped_student_ids(conn, actor)
        if allowed is not None and req["student_id"] not in allowed:
            raise HTTPException(403, "You are not authorized to review this student's application.")
        if req.get("exam_id"):
            ex = row(conn.execute("SELECT status FROM exams WHERE id = ?", (req["exam_id"],)).fetchone())
            if ex and ex["status"] == "FROZEN":
                raise HTTPException(409, "Cannot review condonation requests for a frozen exam.")
        if req["status"] in ("APPROVED", "REJECTED"):
            raise HTTPException(409, f"This application has already been {req['status'].lower()} and cannot be modified.")
        if body.action == "RECOMMEND" and req["status"] != "PENDING":
            raise HTTPException(409, "Only pending applications can be recommended.")
        ts = now_iso()
        if body.action == "RECOMMEND":
            new_status = "RECOMMENDED"
            conn.execute(
                "UPDATE condonation_requests SET status = ?, faculty_recommendation = ?, updated_at = ? WHERE id = ?",
                (new_status, body.comment.strip() or "Recommended", ts, req_id),
            )
        else:
            new_status = "APPROVED" if body.action == "APPROVE" else "REJECTED"
            conn.execute(
                "UPDATE condonation_requests SET status = ?, admin_comment = ?, reviewed_by = ?, updated_at = ? WHERE id = ?",
                (new_status, body.comment.strip() or None, actor.user["id"], ts, req_id),
            )
        log_audit(
            conn, actor, f"CONDONATION_{new_status}",
            student_id=req["student_id"],
            old_status=req["status"], new_status=new_status,
            reason=body.comment.strip() or req["reason"],
        )
        updated = row(conn.execute("SELECT * FROM condonation_requests WHERE id = ?", (req_id,)).fetchone())
    return updated


@router.get("/exams/student-overview")
def student_exam_overview(actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    stu = actor.student
    if not stu:
        raise HTTPException(404, "Student profile not found.")
    with transaction(write=False) as conn:
        exams = all_rows(conn, "SELECT * FROM exams WHERE institution_id = ? ORDER BY created_at DESC", (actor.institution_id,))
        overview = []
        for ex in exams:
            rows_out = _compute_exam_eligibility(conn, ex, actor.institution_id)
            me = next((r for r in rows_out if r["student_id"] == stu["id"]), None)
            if me:
                overview.append({"exam": ex, **me})
    return {"exams": overview}
