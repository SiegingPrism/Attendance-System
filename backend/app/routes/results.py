"""Phase 9.8: Academic Performance & Examination Results."""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import new_id, now_iso, row, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..services import all_rows, log_audit

router = APIRouter(prefix="/api/results", tags=["results"])

ScaleType = Literal["GPA_10", "GPA_4", "PERCENTAGE"]
ResultStatus = Literal["DRAFT", "APPROVED", "PUBLISHED"]

DEFAULT_GPA_10_BANDS = [
    {"min_pct": 90, "grade": "O", "point": 10.0},
    {"min_pct": 80, "grade": "A+", "point": 9.0},
    {"min_pct": 70, "grade": "A", "point": 8.0},
    {"min_pct": 60, "grade": "B+", "point": 7.0},
    {"min_pct": 50, "grade": "B", "point": 6.0},
    {"min_pct": 40, "grade": "C", "point": 5.0},
    {"min_pct": 0, "grade": "F", "point": 0.0},
]

DEFAULT_GPA_4_BANDS = [
    {"min_pct": 90, "grade": "A", "point": 4.0},
    {"min_pct": 80, "grade": "B", "point": 3.0},
    {"min_pct": 70, "grade": "C", "point": 2.0},
    {"min_pct": 60, "grade": "D", "point": 1.0},
    {"min_pct": 0, "grade": "F", "point": 0.0},
]


class GradeBand(BaseModel):
    min_pct: float = Field(ge=0, le=100)
    grade: str = Field(min_length=1, max_length=10)
    point: float = Field(ge=0, le=10)


class GradingScaleIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    scale_type: ScaleType = "GPA_10"
    bands: list[GradeBand] | None = None
    pass_percentage: float = Field(default=40.0, ge=0, le=100)
    is_default: bool = True


class AssessmentIn(BaseModel):
    exam_id: str
    subject_id: str
    term_id: str | None = None
    internal_max: float = Field(default=0, ge=0)
    external_max: float = Field(default=100, ge=0)
    practical_max: float = Field(default=0, ge=0)
    pass_percentage: float = Field(default=40.0, ge=0, le=100)
    credits: float = Field(default=4.0, gt=0)


class MarkEntryIn(BaseModel):
    assessment_id: str
    student_id: str
    internal_marks: float = Field(default=0, ge=0)
    external_marks: float = Field(default=0, ge=0)
    practical_marks: float = Field(default=0, ge=0)
    is_absent: bool = False
    is_supplementary: bool = False


class BulkMarksIn(BaseModel):
    assessment_id: str
    rows: list[dict]


class ResultStatusIn(BaseModel):
    status: ResultStatus


class RevaluationIn(BaseModel):
    mark_id: str
    request_type: Literal["REVALUATION", "SUPPLEMENTARY"] = "REVALUATION"
    reason: str = Field(min_length=5, max_length=600)


class RevaluationReviewIn(BaseModel):
    status: Literal["APPROVED", "REJECTED", "COMPLETED"]
    revised_total: float | None = Field(default=None, ge=0)
    comment: str = Field(default="", max_length=500)


def _active_scale(conn, institution_id: str) -> tuple[list[dict], float, str]:
    sc = row(
        conn.execute(
            "SELECT * FROM grading_scales WHERE institution_id = ? ORDER BY is_default DESC, created_at DESC LIMIT 1",
            (institution_id,),
        ).fetchone()
    )
    if sc:
        try:
            bands = json.loads(sc["bands_json"])
        except (ValueError, TypeError):
            bands = DEFAULT_GPA_10_BANDS
        return sorted(bands, key=lambda b: float(b["min_pct"]), reverse=True), float(sc["pass_percentage"]), sc["scale_type"]
    return DEFAULT_GPA_10_BANDS, 40.0, "GPA_10"


def _compute_grade(pct: float, bands: list[dict], pass_pct: float, is_absent: bool) -> tuple[str, float, int]:
    if is_absent:
        return "AB", 0.0, 0
    for b in sorted(bands, key=lambda x: float(x["min_pct"]), reverse=True):
        if pct >= float(b["min_pct"]):
            is_pass = 1 if pct >= pass_pct else 0
            if not is_pass:
                return "F", 0.0, 0
            return str(b["grade"]), float(b["point"]), is_pass
    return "F", 0.0, 0


def _exam_pub_status(conn, exam_id: str, institution_id: str) -> str:
    st = row(
        conn.execute(
            "SELECT status FROM exam_results_status WHERE exam_id = ? AND institution_id = ?",
            (exam_id, institution_id),
        ).fetchone()
    )
    return st["status"] if st else "DRAFT"


def _reset_approval_to_draft(conn, actor: Actor, exam_id: str) -> None:
    cur = _exam_pub_status(conn, exam_id, actor.institution_id)
    if cur == "APPROVED":
        conn.execute(
            """UPDATE exam_results_status
               SET status = 'DRAFT', approved_by = NULL, approved_at = NULL, updated_at = ?
               WHERE exam_id = ? AND institution_id = ?""",
            (now_iso(), exam_id, actor.institution_id),
        )
        log_audit(conn, actor, "EXAM_APPROVAL_RESET", reason=f"Marks edited after approval for exam {exam_id}; fresh approval required.")


def _faculty_teaches_subject(conn, actor: Actor, subject_id: str) -> bool:
    if not actor.faculty:
        return False
    found = conn.execute(
        "SELECT 1 FROM classes WHERE institution_id = ? AND faculty_id = ? AND subject_id = ?",
        (actor.institution_id, actor.faculty["id"], subject_id),
    ).fetchone()
    return bool(found)


def _faculty_has_student_in_subject(conn, actor: Actor, subject_id: str, student_id: str) -> bool:
    if not actor.faculty:
        return False
    found = conn.execute(
        """SELECT 1 FROM classes c
           JOIN enrollments e ON e.class_id = c.id
           WHERE c.institution_id = ? AND c.faculty_id = ? AND c.subject_id = ? AND e.student_id = ?""",
        (actor.institution_id, actor.faculty["id"], subject_id, student_id),
    ).fetchone()
    return bool(found)


def _require_results_writer(actor: Actor) -> None:
    require_roles(actor, "ADMIN", "FACULTY", "SUPER_ADMIN")
    if actor.role == "ADMIN":
        if "classes.manage" not in actor.permissions and "settings.manage" not in actor.permissions:
            raise HTTPException(403, "You do not have permission to modify examination results.")


# ── Grading Scales ───────────────────────────────────────────────────────────


@router.get("/grading-scales")
def list_grading_scales(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        items = all_rows(conn, "SELECT * FROM grading_scales WHERE institution_id = ? ORDER BY is_default DESC, name", (actor.institution_id,))
        for it in items:
            try:
                it["bands"] = json.loads(it["bands_json"])
            except (ValueError, TypeError):
                it["bands"] = DEFAULT_GPA_10_BANDS
    return {"scales": items}


@router.post("/grading-scales")
def create_grading_scale(body: GradingScaleIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    bands = [b.model_dump() for b in body.bands] if body.bands else (
        DEFAULT_GPA_4_BANDS if body.scale_type == "GPA_4" else DEFAULT_GPA_10_BANDS
    )
    with transaction() as conn:
        if body.is_default:
            conn.execute("UPDATE grading_scales SET is_default = 0 WHERE institution_id = ?", (actor.institution_id,))
        sid = new_id("gsc")
        conn.execute(
            """INSERT INTO grading_scales
               (id, institution_id, name, scale_type, bands_json, pass_percentage, is_default, created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (sid, actor.institution_id, body.name.strip(), body.scale_type, json.dumps(bands), body.pass_percentage, 1 if body.is_default else 0, now_iso()),
        )
        log_audit(conn, actor, "GRADING_SCALE_CREATED", reason=f"{body.name} ({body.scale_type})")
        created = row(conn.execute("SELECT * FROM grading_scales WHERE id = ?", (sid,)).fetchone())
        created["bands"] = bands
    return created


# ── Assessments & Marks ──────────────────────────────────────────────────────


@router.get("/assessments")
def list_assessments(exam_id: str | None = Query(default=None), actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        sql = """SELECT ea.*, s.code AS subject_code, s.name AS subject_name, e.name AS exam_name
                 FROM exam_assessments ea
                 JOIN subjects s ON s.id = ea.subject_id
                 JOIN exams e ON e.id = ea.exam_id
                 WHERE ea.institution_id = ?"""
        params: list = [actor.institution_id]
        if exam_id:
            sql += " AND ea.exam_id = ?"
            params.append(exam_id)
        sql += " ORDER BY e.name, s.code"
        items = all_rows(conn, sql, tuple(params))
    return {"assessments": items}


@router.post("/assessments")
def create_assessment(body: AssessmentIn, actor: Actor = Depends(current_actor)):
    _require_results_writer(actor)
    if body.internal_max + body.external_max + body.practical_max <= 0:
        raise HTTPException(400, "Total maximum marks must be greater than zero.")
    with transaction() as conn:
        ex = row(conn.execute("SELECT id, term_id FROM exams WHERE id = ? AND institution_id = ?", (body.exam_id, actor.institution_id)).fetchone())
        if not ex:
            raise HTTPException(404, "Exam not found in this institution.")
        sub = row(conn.execute("SELECT id, department_id FROM subjects WHERE id = ? AND institution_id = ?", (body.subject_id, actor.institution_id)).fetchone())
        if not sub:
            raise HTTPException(404, "Subject not found in this institution.")
        if actor.role == "FACULTY" and not _faculty_teaches_subject(conn, actor, body.subject_id):
            raise HTTPException(403, "Faculty can only create assessments for their assigned subjects.")
        if actor.role == "ADMIN" and actor.department_id and sub.get("department_id") != actor.department_id:
            raise HTTPException(403, "Subject is outside your department.")
        dup = conn.execute(
            "SELECT 1 FROM exam_assessments WHERE institution_id = ? AND exam_id = ? AND subject_id = ?",
            (actor.institution_id, body.exam_id, body.subject_id),
        ).fetchone()
        if dup:
            raise HTTPException(409, "Assessment already exists for this exam and subject.")
        aid = new_id("eas")
        conn.execute(
            """INSERT INTO exam_assessments
               (id, institution_id, exam_id, subject_id, term_id, internal_max, external_max, practical_max, pass_percentage, credits, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                aid, actor.institution_id, body.exam_id, body.subject_id, body.term_id or ex.get("term_id"),
                body.internal_max, body.external_max, body.practical_max, body.pass_percentage, body.credits, now_iso(),
            ),
        )
        created = row(conn.execute("SELECT * FROM exam_assessments WHERE id = ?", (aid,)).fetchone())
    return created


def _upsert_mark(conn, actor: Actor, assess: dict, student_id: str, internal: float, external: float, practical: float, is_absent: bool, is_supp: bool, bands: list[dict]) -> dict:
    if internal < 0 or internal > float(assess["internal_max"]):
        raise HTTPException(400, f"internal_marks must be between 0 and {assess['internal_max']}.")
    if external < 0 or external > float(assess["external_max"]):
        raise HTTPException(400, f"external_marks must be between 0 and {assess['external_max']}.")
    if practical < 0 or practical > float(assess["practical_max"]):
        raise HTTPException(400, f"practical_marks must be between 0 and {assess['practical_max']}.")
    max_marks = float(assess["internal_max"]) + float(assess["external_max"]) + float(assess["practical_max"])
    total = 0.0 if is_absent else round(internal + external + practical, 2)
    pct = 0.0 if (is_absent or max_marks <= 0) else round((total / max_marks) * 100.0, 2)
    grade, gp, is_pass = _compute_grade(pct, bands, float(assess["pass_percentage"]), is_absent)
    ts = now_iso()
    existing = row(
        conn.execute(
            "SELECT id FROM exam_marks WHERE institution_id = ? AND assessment_id = ? AND student_id = ?",
            (actor.institution_id, assess["id"], student_id),
        ).fetchone()
    )
    if existing:
        conn.execute(
            """UPDATE exam_marks
               SET internal_marks=?, external_marks=?, practical_marks=?, total_marks=?, max_marks=?,
                   percentage=?, grade=?, grade_point=?, is_pass=?, is_absent=?, is_supplementary=?,
                   entered_by=?, updated_at=?
               WHERE id=?""",
            (
                internal, external, practical, total, max_marks, pct, grade, gp, is_pass,
                1 if is_absent else 0, 1 if is_supp else 0, actor.user["id"], ts, existing["id"],
            ),
        )
        mid = existing["id"]
    else:
        mid = new_id("emk")
        conn.execute(
            """INSERT INTO exam_marks
               (id, institution_id, assessment_id, student_id, internal_marks, external_marks, practical_marks,
                total_marks, max_marks, percentage, grade, grade_point, is_pass, is_absent, is_supplementary,
                entered_by, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                mid, actor.institution_id, assess["id"], student_id, internal, external, practical,
                total, max_marks, pct, grade, gp, is_pass,
                1 if is_absent else 0, 1 if is_supp else 0, actor.user["id"], ts,
            ),
        )
    return row(conn.execute("SELECT * FROM exam_marks WHERE id = ?", (mid,)).fetchone())


@router.post("/marks")
def enter_mark(body: MarkEntryIn, actor: Actor = Depends(current_actor)):
    _require_results_writer(actor)
    with transaction() as conn:
        assess = row(conn.execute("SELECT * FROM exam_assessments WHERE id = ? AND institution_id = ?", (body.assessment_id, actor.institution_id)).fetchone())
        if not assess:
            raise HTTPException(404, "Assessment not found.")
        if _exam_pub_status(conn, assess["exam_id"], actor.institution_id) == "PUBLISHED":
            raise HTTPException(409, "Cannot modify marks directly after results are published. Use revaluation.")
        stu = row(conn.execute("SELECT id, department_id FROM students WHERE id = ? AND institution_id = ?", (body.student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found in this institution.")
        if actor.role == "ADMIN" and actor.department_id and stu.get("department_id") != actor.department_id:
            raise HTTPException(403, "Student is outside your department.")
        if actor.role == "FACULTY":
            if not _faculty_teaches_subject(conn, actor, assess["subject_id"]):
                raise HTTPException(403, "Faculty cannot enter marks for another professor's subject.")
            if not _faculty_has_student_in_subject(conn, actor, assess["subject_id"], body.student_id):
                raise HTTPException(403, "Student is not enrolled in your class for this subject.")
        bands, _, _ = _active_scale(conn, actor.institution_id)
        saved = _upsert_mark(
            conn, actor, assess, body.student_id,
            body.internal_marks, body.external_marks, body.practical_marks,
            body.is_absent, body.is_supplementary, bands,
        )
        _reset_approval_to_draft(conn, actor, assess["exam_id"])
        return saved


@router.post("/marks/import")
def import_marks_bulk(body: BulkMarksIn, actor: Actor = Depends(current_actor)):
    _require_results_writer(actor)
    if not body.rows:
        raise HTTPException(400, "No rows supplied for import.")
    with transaction() as conn:
        assess = row(conn.execute("SELECT * FROM exam_assessments WHERE id = ? AND institution_id = ?", (body.assessment_id, actor.institution_id)).fetchone())
        if not assess:
            raise HTTPException(404, "Assessment not found.")
        if _exam_pub_status(conn, assess["exam_id"], actor.institution_id) == "PUBLISHED":
            raise HTTPException(409, "Cannot import marks after results are published.")
        if actor.role == "FACULTY" and not _faculty_teaches_subject(conn, actor, assess["subject_id"]):
            raise HTTPException(403, "Faculty cannot import marks for another professor's subject.")
        stu_rows = all_rows(conn, "SELECT id, enrollment_number, department_id FROM students WHERE institution_id = ?", (actor.institution_id,))
        stu_by_enr = {r["enrollment_number"].upper(): r["id"] for r in stu_rows}
        stu_dept = {r["id"]: r.get("department_id") for r in stu_rows}
        errors: list[str] = []
        prepared: list[tuple[str, float, float, float, bool, bool]] = []
        for idx, r in enumerate(body.rows, start=1):
            sid = r.get("student_id")
            if not sid and r.get("enrollment_number"):
                sid = stu_by_enr.get(str(r["enrollment_number"]).strip().upper())
            if not sid or sid not in stu_dept:
                errors.append(f"Row {idx}: unknown student '{r.get('enrollment_number') or r.get('student_id')}'.")
                continue
            if actor.role == "ADMIN" and actor.department_id and stu_dept.get(sid) != actor.department_id:
                errors.append(f"Row {idx}: student is outside your department.")
                continue
            if actor.role == "FACULTY" and not _faculty_has_student_in_subject(conn, actor, assess["subject_id"], sid):
                errors.append(f"Row {idx}: student is not enrolled in your class for this subject.")
                continue
            try:
                internal = float(r.get("internal_marks", 0) or 0)
                external = float(r.get("external_marks", 0) or 0)
                practical = float(r.get("practical_marks", 0) or 0)
            except (ValueError, TypeError):
                errors.append(f"Row {idx}: non-numeric mark value.")
                continue
            if internal < 0 or internal > float(assess["internal_max"]):
                errors.append(f"Row {idx}: internal_marks out of range (0..{assess['internal_max']}).")
                continue
            if external < 0 or external > float(assess["external_max"]):
                errors.append(f"Row {idx}: external_marks out of range (0..{assess['external_max']}).")
                continue
            if practical < 0 or practical > float(assess["practical_max"]):
                errors.append(f"Row {idx}: practical_marks out of range (0..{assess['practical_max']}).")
                continue
            prepared.append((sid, internal, external, practical, bool(r.get("is_absent")), bool(r.get("is_supplementary"))))
        if errors:
            raise HTTPException(400, f"Import rejected with {len(errors)} error(s): " + "; ".join(errors[:5]))
        bands, _, _ = _active_scale(conn, actor.institution_id)
        for sid, internal, external, practical, is_abs, is_supp in prepared:
            _upsert_mark(conn, actor, assess, sid, internal, external, practical, is_abs, is_supp, bands)
        _reset_approval_to_draft(conn, actor, assess["exam_id"])
        log_audit(conn, actor, "EXAM_MARKS_IMPORTED", reason=f"Imported {len(prepared)} marks for assessment {assess['id']}")
    return {"ok": True, "imported": len(prepared)}


# ── Publication, Analytics & Report Cards ────────────────────────────────────


@router.put("/exam/{exam_id}/status")
def update_exam_result_status(exam_id: str, body: ResultStatusIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        ex = row(conn.execute("SELECT id, name FROM exams WHERE id = ? AND institution_id = ?", (exam_id, actor.institution_id)).fetchone())
        if not ex:
            raise HTTPException(404, "Exam not found.")
        cur_status = _exam_pub_status(conn, exam_id, actor.institution_id)
        if cur_status == "PUBLISHED" and body.status != "PUBLISHED":
            raise HTTPException(409, "Published results cannot revert to DRAFT or APPROVED.")
        if body.status == "PUBLISHED" and cur_status == "DRAFT":
            raise HTTPException(409, "Results must be APPROVED before publishing.")
        ts = now_iso()
        exists = conn.execute("SELECT 1 FROM exam_results_status WHERE exam_id = ?", (exam_id,)).fetchone()
        if exists:
            conn.execute(
                """UPDATE exam_results_status
                   SET status=?,
                       approved_by=CASE WHEN ?='APPROVED' THEN ? ELSE approved_by END,
                       approved_at=CASE WHEN ?='APPROVED' THEN ? ELSE approved_at END,
                       published_by=CASE WHEN ?='PUBLISHED' THEN ? ELSE published_by END,
                       published_at=CASE WHEN ?='PUBLISHED' THEN ? ELSE published_at END,
                       updated_at=?
                   WHERE exam_id=?""",
                (body.status, body.status, actor.user["id"], body.status, ts, body.status, actor.user["id"], body.status, ts, ts, exam_id),
            )
        else:
            conn.execute(
                """INSERT INTO exam_results_status
                   (exam_id, institution_id, status, approved_by, approved_at, published_by, published_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    exam_id, actor.institution_id, body.status,
                    actor.user["id"] if body.status == "APPROVED" else None,
                    ts if body.status == "APPROVED" else None,
                    actor.user["id"] if body.status == "PUBLISHED" else None,
                    ts if body.status == "PUBLISHED" else None,
                    ts,
                ),
            )
        log_audit(conn, actor, f"EXAM_RESULTS_{body.status}", reason=f"{ex['name']} ({exam_id})")
    return {"exam_id": exam_id, "status": body.status}


@router.get("/exam/{exam_id}")
def get_exam_results_analytics(exam_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "FACULTY", "SUPER_ADMIN")
    if actor.role == "ADMIN":
        require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        ex = row(conn.execute("SELECT * FROM exams WHERE id = ? AND institution_id = ?", (exam_id, actor.institution_id)).fetchone())
        if not ex:
            raise HTTPException(404, "Exam not found.")
        status = _exam_pub_status(conn, exam_id, actor.institution_id)
        sql = """SELECT m.*, s.name AS student_name, s.roll_number, s.enrollment_number,
                        s.department_id AS student_department_id,
                        ea.subject_id, sub.code AS subject_code, sub.name AS subject_name, ea.credits
                 FROM exam_marks m
                 JOIN exam_assessments ea ON ea.id = m.assessment_id
                 JOIN subjects sub ON sub.id = ea.subject_id
                 JOIN students s ON s.id = m.student_id
                 WHERE m.institution_id = ? AND ea.exam_id = ?"""
        params: list = [actor.institution_id, exam_id]
        if actor.role == "ADMIN" and actor.department_id:
            sql += " AND s.department_id = ?"
            params.append(actor.department_id)
        sql += " ORDER BY sub.code, s.roll_number"
        marks = all_rows(conn, sql, tuple(params))
        if actor.role == "FACULTY":
            marks = [
                m for m in marks
                if _faculty_has_student_in_subject(conn, actor, m["subject_id"], m["student_id"])
            ]
        grade_dist: dict[str, int] = {}
        pcts = [float(m["percentage"]) for m in marks if not m["is_absent"]]
        passed = sum(1 for m in marks if m["is_pass"] == 1)
        for m in marks:
            g = m["grade"]
            grade_dist[g] = grade_dist.get(g, 0) + 1
        avg_pct = round(sum(pcts) / len(pcts), 2) if pcts else 0.0
        pass_rate = round((passed / len(marks)) * 100.0, 2) if marks else 0.0
    return {
        "exam": ex,
        "status": status,
        "marks": marks,
        "analytics": {
            "total_entries": len(marks),
            "average_percentage": avg_pct,
            "pass_rate": pass_rate,
            "highest_percentage": max(pcts) if pcts else 0.0,
            "lowest_percentage": min(pcts) if pcts else 0.0,
            "grade_distribution": grade_dist,
        },
    }


@router.get("/student/{student_id}")
def get_student_report_card(student_id: str, actor: Actor = Depends(current_actor)):
    if actor.role == "STUDENT" and (not actor.student or actor.student["id"] != student_id):
        raise HTTPException(403, "Students can only view their own results.")
    if actor.role == "ADMIN":
        require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        stu = row(conn.execute("SELECT id, name, roll_number, enrollment_number, semester, division, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        if actor.role == "ADMIN" and actor.department_id and stu.get("department_id") != actor.department_id:
            raise HTTPException(403, "Student report card is outside your department.")
        if actor.role == "FACULTY":
            from .documents import _faculty_has_student_scope
            if not _faculty_has_student_scope(conn, actor, student_id):
                raise HTTPException(403, "Student is outside your assigned classes and cohorts.")
        sql = """SELECT m.*, sub.code AS subject_code, sub.name AS subject_name,
                        ea.credits, ea.exam_id, ea.term_id, e.name AS exam_name,
                        COALESCE(ers.status, 'DRAFT') AS result_status
                 FROM exam_marks m
                 JOIN exam_assessments ea ON ea.id = m.assessment_id
                 JOIN subjects sub ON sub.id = ea.subject_id
                 JOIN exams e ON e.id = ea.exam_id
                 LEFT JOIN exam_results_status ers ON ers.exam_id = ea.exam_id
                 WHERE m.institution_id = ? AND m.student_id = ?"""
        params: list = [actor.institution_id, student_id]
        if actor.role == "STUDENT":
            sql += " AND COALESCE(ers.status, 'DRAFT') = 'PUBLISHED'"
        sql += " ORDER BY e.name, sub.code"
        marks = all_rows(conn, sql, tuple(params))

        total_credits = sum(float(m["credits"]) for m in marks if not m["is_absent"])
        weighted_gp = sum(float(m["grade_point"]) * float(m["credits"]) for m in marks if not m["is_absent"])
        cgpa = round(weighted_gp / total_credits, 2) if total_credits > 0 else 0.0
        total_obt = sum(float(m["total_marks"]) for m in marks)
        total_max = sum(float(m["max_marks"]) for m in marks)
        overall_pct = round((total_obt / total_max) * 100.0, 2) if total_max > 0 else 0.0

        # SGPA grouped by exam
        by_exam: dict[str, list[dict]] = {}
        for m in marks:
            by_exam.setdefault(m["exam_id"], []).append(m)
        exam_summaries = []
        for eid, rows_e in by_exam.items():
            ec = sum(float(x["credits"]) for x in rows_e if not x["is_absent"])
            ew = sum(float(x["grade_point"]) * float(x["credits"]) for x in rows_e if not x["is_absent"])
            eo = sum(float(x["total_marks"]) for x in rows_e)
            em = sum(float(x["max_marks"]) for x in rows_e)
            exam_summaries.append({
                "exam_id": eid,
                "exam_name": rows_e[0]["exam_name"],
                "result_status": rows_e[0]["result_status"],
                "sgpa": round(ew / ec, 2) if ec > 0 else 0.0,
                "percentage": round((eo / em) * 100.0, 2) if em > 0 else 0.0,
                "total_obtained": eo,
                "total_max": em,
                "subjects": rows_e,
            })
    return {
        "student": stu,
        "cgpa": cgpa,
        "overall_percentage": overall_pct,
        "exams": exam_summaries,
        "marks": marks,
    }


# ── Revaluation & Supplementary Requests ─────────────────────────────────────


@router.get("/revaluations")
def list_revaluations(actor: Actor = Depends(current_actor)):
    if actor.role == "ADMIN":
        require_permission(actor, "reports.view")
    with transaction(write=False) as conn:
        sql = """SELECT rv.*, s.name AS student_name, s.enrollment_number, s.department_id AS student_department_id,
                        ea.subject_id, sub.code AS subject_code, sub.name AS subject_name,
                        m.total_marks AS current_total, m.max_marks
                 FROM revaluation_requests rv
                 JOIN exam_marks m ON m.id = rv.mark_id
                 JOIN exam_assessments ea ON ea.id = m.assessment_id
                 JOIN subjects sub ON sub.id = ea.subject_id
                 JOIN students s ON s.id = rv.student_id
                 WHERE rv.institution_id = ?"""
        params: list = [actor.institution_id]
        if actor.role == "STUDENT" and actor.student:
            sql += " AND rv.student_id = ?"
            params.append(actor.student["id"])
        elif actor.role == "ADMIN" and actor.department_id:
            sql += " AND s.department_id = ?"
            params.append(actor.department_id)
        sql += " ORDER BY rv.created_at DESC"
        items = all_rows(conn, sql, tuple(params))
        if actor.role == "FACULTY":
            items = [
                it for it in items
                if _faculty_has_student_in_subject(conn, actor, it["subject_id"], it["student_id"])
            ]
    return {"requests": items}


@router.post("/revaluations")
def submit_revaluation(body: RevaluationIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "STUDENT")
    if not actor.student:
        raise HTTPException(404, "Student profile not found.")
    with transaction() as conn:
        mark = row(
            conn.execute(
                """SELECT m.*, ea.exam_id
                   FROM exam_marks m
                   JOIN exam_assessments ea ON ea.id = m.assessment_id
                   WHERE m.id = ? AND m.student_id = ? AND m.institution_id = ?""",
                (body.mark_id, actor.student["id"], actor.institution_id),
            ).fetchone()
        )
        if not mark:
            raise HTTPException(404, "Mark record not found for this student.")
        if _exam_pub_status(conn, mark["exam_id"], actor.institution_id) != "PUBLISHED":
            raise HTTPException(409, "Revaluation requests can only be submitted for published results.")
        dup = conn.execute(
            """SELECT 1 FROM revaluation_requests
               WHERE institution_id = ? AND mark_id = ? AND request_type = ? AND status IN ('PENDING', 'APPROVED')""",
            (actor.institution_id, mark["id"], body.request_type),
        ).fetchone()
        if dup:
            raise HTTPException(409, f"An active {body.request_type.lower()} request already exists for this mark.")
        rid = new_id("rev")
        ts = now_iso()
        conn.execute(
            """INSERT INTO revaluation_requests
               (id, institution_id, mark_id, student_id, request_type, reason, status, revised_total, admin_comment, reviewed_by, created_at, updated_at)
               VALUES (?,?,?,?,?,?, 'PENDING', NULL, NULL, NULL, ?, ?)""",
            (rid, actor.institution_id, mark["id"], actor.student["id"], body.request_type, body.reason.strip(), ts, ts),
        )
        created = row(conn.execute("SELECT * FROM revaluation_requests WHERE id = ?", (rid,)).fetchone())
    return created


@router.put("/revaluations/{req_id}/review")
def review_revaluation(req_id: str, body: RevaluationReviewIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        rv = row(
            conn.execute(
                """SELECT rv.*, s.department_id AS student_department_id
                   FROM revaluation_requests rv
                   JOIN students s ON s.id = rv.student_id
                   WHERE rv.id = ? AND rv.institution_id = ?""",
                (req_id, actor.institution_id),
            ).fetchone()
        )
        if not rv:
            raise HTTPException(404, "Revaluation request not found.")
        if actor.role == "ADMIN" and actor.department_id and rv.get("student_department_id") != actor.department_id:
            raise HTTPException(403, "Revaluation request is outside your department.")
        if rv["status"] in ("REJECTED", "COMPLETED"):
            raise HTTPException(409, f"Revaluation request is already finalized ({rv['status']}).")
        if body.status == "REJECTED" and body.revised_total is not None:
            raise HTTPException(400, "revised_total cannot be supplied when rejecting a revaluation request.")
        ts = now_iso()
        if body.status == "COMPLETED" and body.revised_total is not None:
            mark = row(conn.execute("SELECT * FROM exam_marks WHERE id = ?", (rv["mark_id"],)).fetchone())
            assess = row(conn.execute("SELECT * FROM exam_assessments WHERE id = ?", (mark["assessment_id"],)).fetchone())
            max_marks = float(mark["max_marks"])
            if body.revised_total > max_marks:
                raise HTTPException(400, f"revised_total cannot exceed {max_marks}.")
            pct = round((body.revised_total / max_marks) * 100.0, 2) if max_marks > 0 else 0.0
            bands, _, _ = _active_scale(conn, actor.institution_id)
            grade, gp, is_pass = _compute_grade(pct, bands, float(assess["pass_percentage"]), False)
            conn.execute(
                """UPDATE exam_marks
                   SET total_marks=?, percentage=?, grade=?, grade_point=?, is_pass=?, is_absent=0, updated_at=?
                   WHERE id=?""",
                (body.revised_total, pct, grade, gp, is_pass, ts, mark["id"]),
            )
            log_audit(conn, actor, "EXAM_MARK_REVISED", reason=f"Revaluation {req_id}: {mark['total_marks']} -> {body.revised_total}")
        conn.execute(
            """UPDATE revaluation_requests
               SET status=?, revised_total=?, admin_comment=?, reviewed_by=?, updated_at=?
               WHERE id=?""",
            (body.status, body.revised_total, body.comment.strip() or None, actor.user["id"], ts, req_id),
        )
        updated = row(conn.execute("SELECT * FROM revaluation_requests WHERE id = ?", (req_id,)).fetchone())
    return updated
