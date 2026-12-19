"""Phase 9.2: Class Teacher & Academic Coordinator assignments per cohort."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, log_audit

router = APIRouter(prefix="/api/cohort-assignments", tags=["cohort-assignments"])

AssignmentRole = Literal["CLASS_TEACHER", "ACADEMIC_COORDINATOR"]


class AssignmentIn(BaseModel):
    semester: int = Field(ge=1, le=12)
    division: str = Field(min_length=1, max_length=10)
    faculty_id: str = Field(min_length=1)
    assignment_role: AssignmentRole
    department_id: str | None = None


def _require_assignment_manager(actor: Actor) -> None:
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "faculty.manage")


def _select_assignment_row(conn, assignment_id: str, institution_id: str) -> dict | None:
    return row(
        conn.execute(
            """SELECT ca.id, ca.institution_id, ca.department_id, ca.semester, ca.division,
                      ca.faculty_id, ca.assignment_role, ca.created_at,
                      f.name AS faculty_name, f.employee_id AS faculty_employee_id,
                      f.email AS faculty_email, d.name AS department_name
               FROM cohort_assignments ca
               JOIN faculty f ON f.id = ca.faculty_id
               LEFT JOIN departments d ON d.id = ca.department_id
               WHERE ca.id = ? AND ca.institution_id = ?""",
            (assignment_id, institution_id),
        ).fetchone()
    )


@router.get("")
def list_cohort_assignments(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        if actor.department_id:
            items = all_rows(
                conn,
                """SELECT ca.id, ca.institution_id, ca.department_id, ca.semester, ca.division,
                          ca.faculty_id, ca.assignment_role, ca.created_at,
                          f.name AS faculty_name, f.employee_id AS faculty_employee_id,
                          f.email AS faculty_email, d.name AS department_name
                   FROM cohort_assignments ca
                   JOIN faculty f ON f.id = ca.faculty_id
                   LEFT JOIN departments d ON d.id = ca.department_id
                   WHERE ca.institution_id = ? AND (ca.department_id = ? OR f.department_id = ?)
                   ORDER BY ca.semester, ca.division, ca.assignment_role""",
                (actor.institution_id, actor.department_id, actor.department_id),
            )
        else:
            items = all_rows(
                conn,
                """SELECT ca.id, ca.institution_id, ca.department_id, ca.semester, ca.division,
                          ca.faculty_id, ca.assignment_role, ca.created_at,
                          f.name AS faculty_name, f.employee_id AS faculty_employee_id,
                          f.email AS faculty_email, d.name AS department_name
                   FROM cohort_assignments ca
                   JOIN faculty f ON f.id = ca.faculty_id
                   LEFT JOIN departments d ON d.id = ca.department_id
                   WHERE ca.institution_id = ?
                   ORDER BY ca.semester, ca.division, ca.assignment_role""",
                (actor.institution_id,),
            )
    return {"assignments": items}


@router.put("")
def upsert_cohort_assignment(body: AssignmentIn, actor: Actor = Depends(current_actor)):
    _require_assignment_manager(actor)
    division = body.division.strip().upper()
    if not division:
        raise HTTPException(400, "Division is required.")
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
        existing = row(
            conn.execute(
                """SELECT id, faculty_id FROM cohort_assignments
                   WHERE institution_id = ? AND semester = ? AND UPPER(division) = ? AND assignment_role = ?""",
                (actor.institution_id, body.semester, division, body.assignment_role),
            ).fetchone()
        )
        ts = now_iso()
        if existing:
            conn.execute(
                """UPDATE cohort_assignments
                   SET faculty_id = ?, department_id = ?, division = ?, created_at = ?
                   WHERE id = ?""",
                (fac["id"], dept_id, division, ts, existing["id"]),
            )
            assignment_id = existing["id"]
        else:
            assignment_id = new_id("ca")
            conn.execute(
                """INSERT INTO cohort_assignments
                   (id, institution_id, department_id, semester, division, faculty_id, assignment_role, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (assignment_id, actor.institution_id, dept_id, body.semester, division, fac["id"], body.assignment_role, ts),
            )
        log_audit(
            conn,
            actor,
            "COHORT_ASSIGNMENT_SET",
            reason=f"{body.assignment_role} Sem/Grade {body.semester}-{division} -> {fac['name']}",
        )
        result = _select_assignment_row(conn, assignment_id, actor.institution_id)
    return result


@router.delete("/{assignment_id}")
def delete_cohort_assignment(assignment_id: str, actor: Actor = Depends(current_actor)):
    _require_assignment_manager(actor)
    with transaction() as conn:
        existing = _select_assignment_row(conn, assignment_id, actor.institution_id)
        if not existing:
            raise HTTPException(404, "Assignment not found.")
        if actor.department_id and existing.get("department_id") != actor.department_id:
            raise HTTPException(403, "You can only manage cohort assignments within your department.")
        conn.execute(
            "DELETE FROM cohort_assignments WHERE id = ? AND institution_id = ?",
            (assignment_id, actor.institution_id),
        )
        log_audit(
            conn,
            actor,
            "COHORT_ASSIGNMENT_REMOVED",
            reason=f"{existing['assignment_role']} Sem/Grade {existing['semester']}-{existing['division']} ({existing['faculty_name']})",
        )
    return {"ok": True}
