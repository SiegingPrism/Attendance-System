"""Phase 9.2 / 9.2.1: Class Teacher & Academic Coordinator assignments per cohort."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, get_institution_policy, get_institution_threshold, log_audit, status_credit

router = APIRouter(prefix="/api/cohort-assignments", tags=["cohort-assignments"])

AssignmentRole = Literal["CLASS_TEACHER", "ACADEMIC_COORDINATOR"]


class AssignmentIn(BaseModel):
    semester: int = Field(ge=1, le=12)
    division: str = Field(min_length=1, max_length=10)
    faculty_id: str = Field(min_length=1)
    assignment_role: AssignmentRole
    department_id: str | None = None
    term_id: str | None = None
    effective_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    effective_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ParentNoticeIn(BaseModel):
    subject: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=2000)


def _require_assignment_manager(actor: Actor) -> None:
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "faculty.manage")


def _select_assignment_row(conn, assignment_id: str, institution_id: str) -> dict | None:
    return row(
        conn.execute(
            """SELECT ca.id, ca.institution_id, ca.department_id, ca.term_id,
                      ca.semester, ca.division, ca.faculty_id, ca.assignment_role,
                      ca.effective_from, ca.effective_to, ca.ended_at, ca.replaced_by_id,
                      ca.created_at,
                      f.name AS faculty_name, f.employee_id AS faculty_employee_id,
                      f.email AS faculty_email, d.name AS department_name,
                      t.name AS term_name
               FROM cohort_assignments ca
               JOIN faculty f ON f.id = ca.faculty_id
               LEFT JOIN departments d ON d.id = ca.department_id
               LEFT JOIN academic_terms t ON t.id = ca.term_id
               WHERE ca.id = ? AND ca.institution_id = ?""",
            (assignment_id, institution_id),
        ).fetchone()
    )


def _is_active_on(item: dict, on_date: str) -> bool:
    if item.get("ended_at"):
        return False
    ef = item.get("effective_from")
    et = item.get("effective_to")
    if ef and ef > on_date:
        return False
    if et and et < on_date:
        return False
    return True


@router.get("")
def list_cohort_assignments(
    include_history: bool = Query(default=False),
    on_date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    actor: Actor = Depends(current_actor),
):
    check_date = on_date or now_iso()[:10]
    with transaction(write=False) as conn:
        base_sql = """SELECT ca.id, ca.institution_id, ca.department_id, ca.term_id,
                             ca.semester, ca.division, ca.faculty_id, ca.assignment_role,
                             ca.effective_from, ca.effective_to, ca.ended_at, ca.replaced_by_id,
                             ca.created_at,
                             f.name AS faculty_name, f.employee_id AS faculty_employee_id,
                             f.email AS faculty_email, d.name AS department_name,
                             t.name AS term_name
                      FROM cohort_assignments ca
                      JOIN faculty f ON f.id = ca.faculty_id
                      LEFT JOIN departments d ON d.id = ca.department_id
                      LEFT JOIN academic_terms t ON t.id = ca.term_id
                      WHERE ca.institution_id = ?"""
        params: list = [actor.institution_id]
        if actor.department_id:
            base_sql += " AND (ca.department_id = ? OR f.department_id = ?)"
            params.extend([actor.department_id, actor.department_id])
        base_sql += " ORDER BY CASE WHEN ca.ended_at IS NULL THEN 0 ELSE 1 END, ca.semester, ca.division, ca.assignment_role, ca.created_at DESC"
        items = all_rows(conn, base_sql, tuple(params))
    for it in items:
        it["is_active"] = _is_active_on(it, check_date)
    if not include_history:
        items = [it for it in items if it["is_active"]]
    return {"assignments": items}


@router.get("/my-summary")
def my_cohort_summary(actor: Actor = Depends(current_actor)):
    """Class Teacher & Academic Coordinator oversight dashboard summary for the signed-in faculty."""
    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    today = now_iso()[:10]
    with transaction(write=False) as conn:
        policy = get_institution_policy(conn, actor.institution_id)
        threshold = get_institution_threshold(conn, actor.institution_id)
        sql = """SELECT ca.id, ca.department_id, ca.term_id, ca.semester, ca.division,
                        ca.faculty_id, ca.assignment_role, ca.effective_from, ca.effective_to,
                        ca.ended_at, d.name AS department_name, t.name AS term_name
                 FROM cohort_assignments ca
                 LEFT JOIN departments d ON d.id = ca.department_id
                 LEFT JOIN academic_terms t ON t.id = ca.term_id
                 WHERE ca.institution_id = ? AND ca.ended_at IS NULL"""
        params: list = [actor.institution_id]
        if actor.role == "FACULTY" and actor.faculty:
            sql += " AND ca.faculty_id = ?"
            params.append(actor.faculty["id"])
        raw_assignments = [a for a in all_rows(conn, sql, tuple(params)) if _is_active_on(a, today)]

        class_teacher_cohorts = []
        coordinator_cohorts = []

        for a in raw_assignments:
            stu_sql = """SELECT id, name, roll_number, enrollment_number
                         FROM students
                         WHERE institution_id = ? AND semester = ? AND UPPER(division) = UPPER(?)"""
            stu_params: list = [actor.institution_id, a["semester"], a["division"]]
            if a.get("department_id"):
                stu_sql += " AND department_id = ?"
                stu_params.append(a["department_id"])
            cohort_students = all_rows(conn, stu_sql, tuple(stu_params))
            sids = [s["id"] for s in cohort_students]
            stu_by_id = {s["id"]: s for s in cohort_students}

            if a["assignment_role"] == "CLASS_TEACHER":
                absentees_today = []
                pending_corrections = 0
                pending_leaves = 0
                if sids:
                    ph = ", ".join("?" for _ in sids)
                    abs_rows = all_rows(
                        conn,
                        f"""SELECT DISTINCT r.student_id
                            FROM records r
                            JOIN sessions s ON s.id = r.session_id
                            WHERE r.student_id IN ({ph}) AND r.status = 'ABSENT'
                              AND substr(s.start_time, 1, 10) = ?""",
                        (*sids, today),
                    )
                    absentees_today = [stu_by_id[r["student_id"]] for r in abs_rows if r["student_id"] in stu_by_id]
                    pending_corrections = conn.execute(
                        f"SELECT COUNT(*) FROM correction_requests WHERE student_id IN ({ph}) AND status = 'PENDING'",
                        tuple(sids),
                    ).fetchone()[0]
                    pending_leaves = conn.execute(
                        f"SELECT COUNT(*) FROM leave_applications WHERE student_id IN ({ph}) AND status = 'PENDING'",
                        tuple(sids),
                    ).fetchone()[0]
                class_teacher_cohorts.append({
                    **a,
                    "student_count": len(cohort_students),
                    "absentees_today": absentees_today,
                    "pending_corrections": pending_corrections,
                    "pending_leaves": pending_leaves,
                })
            else:
                conducted = 0
                credit = 0.0
                if sids:
                    ph = ", ".join("?" for _ in sids)
                    rec_sql = f"SELECT r.status FROM records r LEFT JOIN sessions s ON s.id = r.session_id WHERE r.student_id IN ({ph})"
                    rec_params: list = list(sids)
                    if a.get("term_id"):
                        rec_sql += " AND s.term_id = ?"
                        rec_params.append(a["term_id"])
                    recs = conn.execute(rec_sql, tuple(rec_params)).fetchall()
                    conducted = len(recs)
                    credit = sum(status_credit(r[0], policy) for r in recs)
                pct = round((credit / conducted) * 100, 1) if conducted > 0 else None
                coordinator_cohorts.append({
                    **a,
                    "student_count": len(cohort_students),
                    "conducted": conducted,
                    "attended_credit": round(credit, 2),
                    "percentage": pct,
                    "below_threshold": pct is not None and (credit / conducted) < threshold,
                })

    return {
        "class_teacher_cohorts": class_teacher_cohorts,
        "coordinator_cohorts": coordinator_cohorts,
    }


@router.put("")
def upsert_cohort_assignment(body: AssignmentIn, actor: Actor = Depends(current_actor)):
    _require_assignment_manager(actor)
    division = body.division.strip().upper()
    if not division:
        raise HTTPException(400, "Division is required.")
    if body.effective_from and body.effective_to and body.effective_to < body.effective_from:
        raise HTTPException(400, "effective_to cannot be before effective_from.")
    with transaction() as conn:
        fac = row(
            conn.execute(
                "SELECT id, name, department_id FROM faculty WHERE id = ? AND institution_id = ?",
                (body.faculty_id, actor.institution_id),
            ).fetchone()
        )
        if not fac:
            raise HTTPException(404, "Faculty member not found in this institution.")
        dept_id = body.department_id or fac.get("department_id")
        if actor.department_id and dept_id != actor.department_id:
            raise HTTPException(403, "You can only manage cohort assignments within your department.")
        if dept_id:
            dept = conn.execute(
                "SELECT id FROM departments WHERE id = ? AND institution_id = ?",
                (dept_id, actor.institution_id),
            ).fetchone()
            if not dept:
                raise HTTPException(404, "Department not found in this institution.")
        if body.term_id:
            term = conn.execute(
                "SELECT id FROM academic_terms WHERE id = ? AND institution_id = ?",
                (body.term_id, actor.institution_id),
            ).fetchone()
            if not term:
                raise HTTPException(404, "Academic term not found in this institution.")

        existing = row(
            conn.execute(
                """SELECT id, faculty_id FROM cohort_assignments
                   WHERE institution_id = ?
                     AND COALESCE(department_id, '') = COALESCE(?, '')
                     AND COALESCE(term_id, '') = COALESCE(?, '')
                     AND semester = ? AND UPPER(division) = ?
                     AND assignment_role = ? AND ended_at IS NULL""",
                (actor.institution_id, dept_id, body.term_id, body.semester, division, body.assignment_role),
            ).fetchone()
        )
        ts = now_iso()
        new_assign_id = new_id("ca")
        conn.execute(
            """INSERT INTO cohort_assignments
               (id, institution_id, department_id, term_id, semester, division, faculty_id,
                assignment_role, effective_from, effective_to, ended_at, replaced_by_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)""",
            (
                new_assign_id, actor.institution_id, dept_id, body.term_id,
                body.semester, division, fac["id"], body.assignment_role,
                body.effective_from, body.effective_to, ts,
            ),
        )
        if existing:
            conn.execute(
                "UPDATE cohort_assignments SET ended_at = ?, replaced_by_id = ? WHERE id = ?",
                (ts, new_assign_id, existing["id"]),
            )
        log_audit(
            conn,
            actor,
            "COHORT_ASSIGNMENT_REPLACED" if existing else "COHORT_ASSIGNMENT_SET",
            reason=f"{body.assignment_role} Sem/Grade {body.semester}-{division} -> {fac['name']}",
        )
        result = _select_assignment_row(conn, new_assign_id, actor.institution_id)
        if result:
            result["is_active"] = _is_active_on(result, ts[:10])
    return result


@router.post("/{assignment_id}/notify-parents")
def notify_cohort_parents(assignment_id: str, body: ParentNoticeIn, actor: Actor = Depends(current_actor)):
    """Queue a parent/guardian notice for students with a verified guardian email.

    Never falls back to the student's own email address for private guardian communications.
    """
    import json

    require_roles(actor, "FACULTY", "ADMIN", "SUPER_ADMIN")
    with transaction() as conn:
        assignment = _select_assignment_row(conn, assignment_id, actor.institution_id)
        if not assignment or assignment.get("ended_at"):
            raise HTTPException(404, "Active assignment not found.")
        if actor.role == "FACULTY":
            if not actor.faculty or actor.faculty["id"] != assignment["faculty_id"]:
                raise HTTPException(403, "Only the assigned teacher or an admin can send notices for this cohort.")
        stu_sql = (
            """SELECT s.id, s.email, sd.details
               FROM students s
               LEFT JOIN students_details sd ON sd.person_id = s.id AND sd.institution_id = s.institution_id
               WHERE s.institution_id = ? AND s.semester = ? AND UPPER(s.division) = UPPER(?)"""
        )
        stu_params: list = [actor.institution_id, assignment["semester"], assignment["division"]]
        if assignment.get("department_id"):
            stu_sql += " AND s.department_id = ?"
            stu_params.append(assignment["department_id"])
        targets = all_rows(conn, stu_sql, tuple(stu_params))
        ts = now_iso()
        queued = 0
        skipped = 0
        deliveries: list[dict] = []
        for stu in targets:
            guardian_email = ""
            raw_details = stu.get("details")
            if raw_details:
                try:
                    parsed = json.loads(raw_details) if isinstance(raw_details, str) else raw_details
                    if isinstance(parsed, dict):
                        guardian_email = (parsed.get("guardian_email") or "").strip()
                except (ValueError, TypeError):
                    guardian_email = ""
            student_email = (stu.get("email") or "").strip().lower()
            if not guardian_email or guardian_email.lower() == student_email:
                err_msg = (
                    "Missing guardian email address; private notice was not sent to student email."
                    if not guardian_email
                    else "Guardian email matches student email; skipped to protect private guardian communication."
                )
                conn.execute(
                    """INSERT INTO notifications
                       (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        new_id("ntf"), stu["id"], "", "PARENT_COMMUNICATION",
                        body.subject.strip(), body.message.strip(), "SKIPPED", err_msg, ts, actor.institution_id,
                    ),
                )
                skipped += 1
                deliveries.append({"student_id": stu["id"], "status": "SKIPPED", "reason": err_msg})
                continue
            conn.execute(
                """INSERT INTO notifications
                   (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    new_id("ntf"), stu["id"], guardian_email, "PARENT_COMMUNICATION",
                    body.subject.strip(), body.message.strip(), "QUEUED", None, ts, actor.institution_id,
                ),
            )
            queued += 1
            deliveries.append({"student_id": stu["id"], "status": "QUEUED", "recipient": guardian_email})
        log_audit(
            conn,
            actor,
            "COHORT_PARENT_NOTICE",
            reason=f"Queued {queued} guardian notices (skipped {skipped} missing guardian contact) for Sem/Grade {assignment['semester']}-{assignment['division']}",
        )
    return {"ok": True, "queued": queued, "skipped_missing_guardian": skipped, "deliveries": deliveries}


@router.delete("/{assignment_id}")
def delete_cohort_assignment(assignment_id: str, actor: Actor = Depends(current_actor)):
    _require_assignment_manager(actor)
    with transaction() as conn:
        existing = _select_assignment_row(conn, assignment_id, actor.institution_id)
        if not existing:
            raise HTTPException(404, "Assignment not found.")
        if actor.department_id and existing.get("department_id") != actor.department_id:
            raise HTTPException(403, "You can only manage cohort assignments within your department.")
        if not existing.get("ended_at"):
            conn.execute(
                "UPDATE cohort_assignments SET ended_at = ? WHERE id = ? AND institution_id = ?",
                (now_iso(), assignment_id, actor.institution_id),
            )
        log_audit(
            conn,
            actor,
            "COHORT_ASSIGNMENT_REMOVED",
            reason=f"{existing['assignment_role']} Sem/Grade {existing['semester']}-{existing['division']} ({existing['faculty_name']})",
        )
    return {"ok": True}
