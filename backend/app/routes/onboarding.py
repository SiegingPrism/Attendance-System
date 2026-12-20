"""Phase 8: Institution onboarding wizard, branding, checklist, sample data, and import rollback."""
from __future__ import annotations

import base64
import json
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..db import ensure_user_memberships, new_id, now_iso, row, rows, transaction
from ..deps import Actor, current_actor, require_permission, require_roles
from ..security import generate_temp_password, hash_password
from ..services import enroll_student_in_cohort, log_audit

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


class BrandingIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    institution_type: Literal["SCHOOL", "COLLEGE"] | None = None
    address: str | None = Field(default=None, max_length=300)
    primary_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    timezone: str | None = Field(default=None, max_length=64)
    min_attendance_threshold: float | None = Field(default=None, ge=0.5, le=1.0)


class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    code: str = Field(min_length=2, max_length=20)


class BulkDepartmentsIn(BaseModel):
    departments: list[DepartmentIn] = Field(min_length=1, max_length=50)


@router.get("/status")
def onboarding_status(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    inst_id = actor.institution_id
    with transaction(write=False) as conn:
        inst = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (inst_id,)).fetchone())
        if not inst:
            raise HTTPException(404, "Institution not found.")
        counts = {
            "departments": conn.execute("SELECT COUNT(*) FROM departments WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "subjects": conn.execute("SELECT COUNT(*) FROM subjects WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "faculty": conn.execute("SELECT COUNT(*) FROM faculty WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "students": conn.execute("SELECT COUNT(*) FROM students WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "classes": conn.execute("SELECT COUNT(*) FROM classes WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "terms": conn.execute("SELECT COUNT(*) FROM academic_terms WHERE institution_id = ? AND status = 'ACTIVE'", (inst_id,)).fetchone()[0],
            "events": conn.execute("SELECT COUNT(*) FROM academic_events WHERE institution_id = ?", (inst_id,)).fetchone()[0],
            "syllabi": conn.execute("SELECT COUNT(*) FROM subjects WHERE institution_id = ? AND syllabus IS NOT NULL AND TRIM(syllabus) != ''", (inst_id,)).fetchone()[0],
        }
        batches = rows(
            conn.execute(
                "SELECT id, entity_type, created_ids, summary, created_at, rolled_back_at FROM import_batches WHERE institution_id = ? ORDER BY created_at DESC LIMIT 20",
                (inst_id,),
            ).fetchall()
        )
        # Exclude active SAMPLE_DATA batches from launch readiness counts so training data
        # never falsely marks an empty institution as ready to launch.
        sample_ids: dict[str, set[str]] = {"departments": set(), "subjects": set(), "faculty": set(), "students": set(), "classes": set()}
        for b in batches:
            if b["entity_type"] == "SAMPLE_DATA" and not b.get("rolled_back_at"):
                try:
                    data = json.loads(b.get("created_ids") or "{}")
                    for k in sample_ids:
                        sample_ids[k].update(data.get(k, []))
                except (TypeError, ValueError):
                    pass
            b.pop("created_ids", None)

        counts = {
            "departments": max(0, counts["departments"] - len(sample_ids["departments"])),
            "subjects": max(0, counts["subjects"] - len(sample_ids["subjects"])),
            "faculty": max(0, counts["faculty"] - len(sample_ids["faculty"])),
            "students": max(0, counts["students"] - len(sample_ids["students"])),
            "classes": max(0, counts["classes"] - len(sample_ids["classes"])),
            "terms": counts["terms"],
            "events": counts["events"],
            "syllabi": max(0, counts["syllabi"] - len(sample_ids["subjects"])),
        }

    is_school = inst.get("institution_type") == "SCHOOL"
    checks = [
        {"id": "profile", "label": "Institution profile & branding", "done": bool(inst.get("name") and inst.get("primary_color")), "required": True, "detail": f"{inst.get('name')} ({inst.get('institution_type')})"},
        {"id": "departments", "label": "Grade groups / Departments created" if is_school else "Departments created", "done": counts["departments"] > 0, "required": True, "detail": f"{counts['departments']} configured"},
        {"id": "subjects", "label": "Subjects configured", "done": counts["subjects"] > 0, "required": True, "detail": f"{counts['subjects']} subjects"},
        {"id": "faculty", "label": "Teachers added" if is_school else "Faculty added", "done": counts["faculty"] > 0, "required": True, "detail": f"{counts['faculty']} staff"},
        {"id": "students", "label": "Students enrolled", "done": counts["students"] > 0, "required": True, "detail": f"{counts['students']} students"},
        {"id": "classes", "label": "Timetable / classes scheduled", "done": counts["classes"] > 0, "required": True, "detail": f"{counts['classes']} classes"},
        {"id": "term", "label": "Active academic year / term", "done": counts["terms"] > 0, "required": True, "detail": "Active term set" if counts["terms"] > 0 else "No active term"},
        {"id": "calendar", "label": "Academic calendar / holidays", "done": counts["events"] > 0, "required": False, "detail": f"{counts['events']} events"},
        {"id": "syllabus", "label": "Syllabi uploaded", "done": counts["syllabi"] > 0, "required": False, "detail": f"{counts['syllabi']} subjects with syllabus"},
    ]
    done_count = sum(1 for c in checks if c["done"])
    score = round((done_count / len(checks)) * 100)
    blockers = [c["label"] for c in checks if c["required"] and not c["done"]]
    return {
        "institution": inst,
        "counts": counts,
        "checks": checks,
        "readiness_score": score,
        "launch_ready": len(blockers) == 0,
        "blockers": blockers,
        "batches": batches,
    }


@router.patch("/branding")
def update_branding(body: BrandingIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    changes = body.model_dump(exclude_none=True)
    if not changes:
        raise HTTPException(400, "No branding changes supplied.")
    with transaction() as conn:
        sets = ", ".join(f"{k} = ?" for k in changes)
        conn.execute(f"UPDATE institutions SET {sets} WHERE id = ?", (*changes.values(), actor.institution_id))
        log_audit(conn, actor, "INSTITUTION_BRANDING_UPDATED", reason=f"fields={','.join(changes.keys())}", institution_id=actor.institution_id)
        updated = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (actor.institution_id,)).fetchone())
    return updated


def _validate_logo_bytes(content_type: str, data: bytes) -> str:
    """Validate uploaded logo MIME type and magic bytes; return canonical MIME."""
    if content_type == "image/png" or data.startswith(b"\x89PNG\r\n\x1a\n"):
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(400, "Invalid PNG file.")
        return "image/png"
    if content_type in ("image/jpeg", "image/jpg") or data.startswith(b"\xff\xd8\xff"):
        if not data.startswith(b"\xff\xd8\xff"):
            raise HTTPException(400, "Invalid JPEG file.")
        return "image/jpeg"
    if content_type == "image/webp" or (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        if not (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            raise HTTPException(400, "Invalid WebP file.")
        return "image/webp"
    raise HTTPException(400, "Logo must be a PNG, JPEG, or WebP image.")


@router.post("/logo")
async def upload_institution_logo(file: UploadFile = File(...), actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    data = await file.read()
    if not data:
        raise HTTPException(400, "Logo file is empty.")
    if len(data) > 2 * 1024 * 1024:
        raise HTTPException(400, "Logo must be 2 MB or smaller.")
    mime = _validate_logo_bytes((file.content_type or "").lower(), data)
    data_url = f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"
    with transaction() as conn:
        conn.execute("UPDATE institutions SET logo_url = ? WHERE id = ?", (data_url, actor.institution_id))
        log_audit(conn, actor, "INSTITUTION_LOGO_UPDATED", reason=f"mime={mime}, bytes={len(data)}", institution_id=actor.institution_id)
        updated = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (actor.institution_id,)).fetchone())
    return {"logo_url": data_url, "institution": updated}


@router.delete("/logo")
def delete_institution_logo(actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    with transaction() as conn:
        conn.execute("UPDATE institutions SET logo_url = '' WHERE id = ?", (actor.institution_id,))
        log_audit(conn, actor, "INSTITUTION_LOGO_REMOVED", institution_id=actor.institution_id)
        updated = row(conn.execute("SELECT * FROM institutions WHERE id = ?", (actor.institution_id,)).fetchone())
    return {"logo_url": "", "institution": updated}


@router.post("/departments")
def create_department(body: DepartmentIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    code = body.code.strip().upper()
    name = body.name.strip()
    dept_id = new_id("dept")
    with transaction() as conn:
        if conn.execute(
            "SELECT 1 FROM departments WHERE institution_id = ? AND UPPER(code) = ?",
            (actor.institution_id, code),
        ).fetchone():
            raise HTTPException(409, f"Department code '{code}' already exists.")
        conn.execute(
            "INSERT INTO departments(id, name, code, institution_id) VALUES (?,?,?,?)",
            (dept_id, name, code, actor.institution_id),
        )
        log_audit(conn, actor, "DEPARTMENT_CREATED", reason=f"{name} ({code})", institution_id=actor.institution_id)
    return {"id": dept_id, "name": name, "code": code, "institution_id": actor.institution_id}


@router.post("/departments/bulk")
def create_departments_bulk(body: BulkDepartmentsIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    created_ids: list[str] = []
    skipped = 0
    with transaction() as conn:
        for item in body.departments:
            code = item.code.strip().upper()
            name = item.name.strip()
            if conn.execute(
                "SELECT 1 FROM departments WHERE institution_id = ? AND UPPER(code) = ?",
                (actor.institution_id, code),
            ).fetchone():
                skipped += 1
                continue
            dept_id = new_id("dept")
            conn.execute(
                "INSERT INTO departments(id, name, code, institution_id) VALUES (?,?,?,?)",
                (dept_id, name, code, actor.institution_id),
            )
            created_ids.append(dept_id)
        if created_ids:
            conn.execute(
                "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (new_id("imp"), actor.institution_id, "DEPARTMENTS", json.dumps({"departments": created_ids}), f"{len(created_ids)} departments added", actor.user["id"], now_iso()),
            )
    return {"added": len(created_ids), "skipped": skipped, "ids": created_ids}


@router.post("/sample-data")
def load_sample_data(actor: Actor = Depends(current_actor)):
    """Load an isolated, reversible training dataset inside the current institution."""
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "settings.manage")
    inst_id = actor.institution_id
    batch_id = new_id("imp")
    ts = now_iso()

    dept_id = new_id("dept")
    sub1_id = new_id("sub")
    sub2_id = new_id("sub")
    fac_id = new_id("fac")
    fac_uid = f"usr-{fac_id}"
    cls1_id = new_id("cls")
    cls2_id = new_id("cls")
    stu_ids: list[str] = []
    user_ids: list[str] = [fac_uid]

    with transaction() as conn:
        inst = row(conn.execute("SELECT code, institution_type FROM institutions WHERE id = ?", (inst_id,)).fetchone())
        code = (inst["code"] if inst else "INST").lower()
        is_school = bool(inst and inst.get("institution_type") == "SCHOOL")

        conn.execute(
            "INSERT INTO departments(id, name, code, institution_id) VALUES (?,?,?,?)",
            (dept_id, "Sample Science" if is_school else "Sample Computer Science", f"SMP-{dept_id[-4:].upper()}", inst_id),
        )
        conn.execute(
            "INSERT INTO subjects(id, name, code, credits, department_id, semester, syllabus, institution_id) VALUES (?,?,?,?,?,?,?,?)",
            (sub1_id, "Sample Mathematics", f"SMATH-{sub1_id[-3:].upper()}", 4, dept_id, 8 if is_school else 3, "Unit 1: Foundations\nUnit 2: Problem Solving", inst_id),
        )
        conn.execute(
            "INSERT INTO subjects(id, name, code, credits, department_id, semester, syllabus, institution_id) VALUES (?,?,?,?,?,?,?,?)",
            (sub2_id, "Sample Science" if is_school else "Sample Algorithms", f"SSCI-{sub2_id[-3:].upper()}", 3, dept_id, 8 if is_school else 3, "Unit 1: Core Concepts\nUnit 2: Applications", inst_id),
        )

        fac_emp = f"SMP-F-{fac_id[-4:].upper()}"
        fac_email = f"sample.teacher.{fac_id[-4:]}@{code}.example"
        conn.execute(
            "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,1,?,?)",
            (fac_uid, "Sample Teacher" if is_school else "Sample Professor", fac_email, "FACULTY", hash_password(generate_temp_password()), ts, inst_id),
        )
        conn.execute(
            "INSERT INTO faculty(id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id) VALUES (?,?,?,?,?,?,?,NULL,?)",
            (fac_id, fac_uid, "Sample Teacher" if is_school else "Sample Professor", fac_email, dept_id, fac_emp, "Training Staff", inst_id),
        )

        sem = 8 if is_school else 3
        conn.execute(
            "INSERT INTO classes(id, subject_id, faculty_id, semester, division, room, schedule_time, day_of_week, institution_id) VALUES (?,?,?,?,?,?,?,?,?)",
            (cls1_id, sub1_id, fac_id, sem, "A", "Room S1", "09:00 AM - 10:00 AM", "MON", inst_id),
        )
        conn.execute(
            "INSERT INTO classes(id, subject_id, faculty_id, semester, division, room, schedule_time, day_of_week, institution_id) VALUES (?,?,?,?,?,?,?,?,?)",
            (cls2_id, sub2_id, fac_id, sem, "A", "Room S2", "10:15 AM - 11:15 AM", "TUE", inst_id),
        )

        for idx, sname in enumerate(("Sample Student 1", "Sample Student 2", "Sample Student 3"), start=1):
            sid = new_id("stu")
            suid = f"usr-{sid}"
            enroll = f"SMP-{sid[-5:].upper()}"
            semail = f"sample.stu.{sid[-5:]}@{code}.example"
            conn.execute(
                "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,1,?,?)",
                (suid, sname, semail, "STUDENT", hash_password(generate_temp_password()), ts, inst_id),
            )
            stu_row = {
                "id": sid, "user_id": suid, "name": sname, "email": semail,
                "roll_number": f"S{idx:02d}", "enrollment_number": enroll,
                "department_id": dept_id, "semester": sem, "division": "A",
                "avatar": None, "institution_id": inst_id,
            }
            conn.execute(
                "INSERT INTO students(id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar, institution_id) VALUES (:id, :user_id, :name, :email, :roll_number, :enrollment_number, :department_id, :semester, :division, :avatar, :institution_id)",
                stu_row,
            )
            # Enroll sample students EXCLUSIVELY in the sample classes created by this batch.
            for sample_cls_id in (cls1_id, cls2_id):
                conn.execute(
                    "INSERT INTO enrollments(id, student_id, class_id, institution_id) VALUES (?,?,?,?)",
                    (new_id("enr"), sid, sample_cls_id, inst_id),
                )
            stu_ids.append(sid)
            user_ids.append(suid)

        ensure_user_memberships(conn)
        created_ids = {
            "departments": [dept_id],
            "subjects": [sub1_id, sub2_id],
            "faculty": [fac_id],
            "students": stu_ids,
            "classes": [cls1_id, cls2_id],
            "users": user_ids,
        }
        conn.execute(
            "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
            (batch_id, inst_id, "SAMPLE_DATA", json.dumps(created_ids), "Sample training dataset (1 dept, 2 subjects, 1 staff, 3 students, 2 classes)", actor.user["id"], ts),
        )
        log_audit(conn, actor, "SAMPLE_DATA_LOADED", reason=batch_id, institution_id=inst_id)
    return {"batch_id": batch_id, "created": created_ids}


class BulkSubjectItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=20)
    credits: int = Field(default=3, ge=0, le=12)
    semester: int = Field(default=1, ge=1, le=12)
    department_id: str = Field(min_length=1, max_length=80)


class BulkSubjectsIn(BaseModel):
    subjects: list[BulkSubjectItem] = Field(min_length=1, max_length=500)


@router.post("/subjects/bulk")
def create_subjects_bulk(body: BulkSubjectsIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    created_ids: list[str] = []
    skipped = 0
    with transaction() as conn:
        for item in body.subjects:
            code = item.code.strip().upper()
            if conn.execute(
                "SELECT 1 FROM subjects WHERE institution_id = ? AND UPPER(code) = ?",
                (actor.institution_id, code),
            ).fetchone():
                skipped += 1
                continue
            sub_id = new_id("sub")
            conn.execute(
                "INSERT INTO subjects(id, name, code, credits, department_id, semester, institution_id) VALUES (?,?,?,?,?,?,?)",
                (sub_id, item.name.strip(), code, item.credits, item.department_id.strip(), item.semester, actor.institution_id),
            )
            created_ids.append(sub_id)
        if created_ids:
            conn.execute(
                "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (new_id("imp"), actor.institution_id, "SUBJECTS", json.dumps({"subjects": created_ids}), f"{len(created_ids)} subjects imported", actor.user["id"], now_iso()),
            )
    return {"added": len(created_ids), "skipped": skipped, "ids": created_ids}


@router.post("/batches/{batch_id}/rollback")
def rollback_batch(batch_id: str, actor: Actor = Depends(current_actor)):
    """Rollback a previous onboarding/sample/import batch strictly inside the current institution."""
    require_roles(actor, "ADMIN", "SUPER_ADMIN")
    require_permission(actor, "classes.manage")
    inst_id = actor.institution_id
    with transaction() as conn:
        batch = row(
            conn.execute(
                "SELECT * FROM import_batches WHERE id = ? AND institution_id = ?",
                (batch_id, inst_id),
            ).fetchone()
        )
        if not batch:
            raise HTTPException(404, "Import batch not found.")
        if batch.get("rolled_back_at"):
            raise HTTPException(409, "This batch has already been rolled back.")
        payload = json.loads(batch.get("created_ids") or "{}")
        dept_set = set(payload.get("departments", []))
        sub_set = set(payload.get("subjects", []))
        fac_set = set(payload.get("faculty", []))
        stu_set = set(payload.get("students", []))
        cls_set = set(payload.get("classes", []))
        enr_set = set(payload.get("enrollments", []))

        # Check for dependent records outside this batch before deleting anything.
        deps: list[str] = []
        for dept_id in dept_set:
            ext_subs = [r[0] for r in conn.execute("SELECT id FROM subjects WHERE department_id = ? AND institution_id = ?", (dept_id, inst_id)).fetchall() if r[0] not in sub_set]
            ext_stus = [r[0] for r in conn.execute("SELECT id FROM students WHERE department_id = ? AND institution_id = ?", (dept_id, inst_id)).fetchall() if r[0] not in stu_set]
            ext_facs = [r[0] for r in conn.execute("SELECT id FROM faculty WHERE department_id = ? AND institution_id = ?", (dept_id, inst_id)).fetchall() if r[0] not in fac_set]
            if ext_subs or ext_stus or ext_facs:
                deps.append(f"Department {dept_id} has dependent records ({len(ext_subs)} subjects, {len(ext_stus)} students, {len(ext_facs)} faculty)")
        for sub_id in sub_set:
            ext_cls = [r[0] for r in conn.execute("SELECT id FROM classes WHERE subject_id = ? AND institution_id = ?", (sub_id, inst_id)).fetchall() if r[0] not in cls_set]
            if ext_cls:
                deps.append(f"Subject {sub_id} is used by {len(ext_cls)} class(es)")
        for fac_id in fac_set:
            ext_cls = [r[0] for r in conn.execute("SELECT id FROM classes WHERE faculty_id = ? AND institution_id = ?", (fac_id, inst_id)).fetchall() if r[0] not in cls_set]
            if ext_cls:
                deps.append(f"Faculty {fac_id} is assigned to {len(ext_cls)} class(es)")
        for stu_id in stu_set:
            rec_cnt = conn.execute("SELECT COUNT(*) FROM records WHERE student_id = ? AND institution_id = ?", (stu_id, inst_id)).fetchone()[0]
            corr_cnt = conn.execute("SELECT COUNT(*) FROM correction_requests WHERE student_id = ? AND institution_id = ?", (stu_id, inst_id)).fetchone()[0]
            leave_cnt = conn.execute("SELECT COUNT(*) FROM leave_applications WHERE student_id = ? AND institution_id = ?", (stu_id, inst_id)).fetchone()[0]
            ext_per_s = [r[0] for r in conn.execute("SELECT class_id FROM enrollment_periods WHERE student_id = ? AND institution_id = ?", (stu_id, inst_id)).fetchall() if r[0] not in cls_set]
            ext_sus_s = [r[0] for r in conn.execute("SELECT class_id FROM enrollment_suspensions WHERE student_id = ? AND institution_id = ?", (stu_id, inst_id)).fetchall() if r[0] not in cls_set]
            if rec_cnt or corr_cnt or leave_cnt or ext_per_s or ext_sus_s:
                deps.append(f"Student {stu_id} has {rec_cnt} attendance record(s), {corr_cnt} correction(s), {leave_cnt} leave(s), {len(ext_per_s)} transfer period(s), {len(ext_sus_s)} suspension(s)")
        for cls_id in cls_set:
            sess_cnt = conn.execute("SELECT COUNT(*) FROM sessions WHERE class_id = ? AND institution_id = ?", (cls_id, inst_id)).fetchone()[0]
            ext_enr = [
                r[0]
                for r in conn.execute("SELECT id, student_id FROM enrollments WHERE class_id = ? AND institution_id = ?", (cls_id, inst_id)).fetchall()
                if r[0] not in enr_set and r[1] not in stu_set
            ]
            ext_per = [
                r[0]
                for r in conn.execute("SELECT id, student_id FROM enrollment_periods WHERE class_id = ? AND institution_id = ?", (cls_id, inst_id)).fetchall()
                if r[1] not in stu_set
            ]
            ext_sus = [
                r[0]
                for r in conn.execute("SELECT id, student_id FROM enrollment_suspensions WHERE class_id = ? AND institution_id = ?", (cls_id, inst_id)).fetchall()
                if r[1] not in stu_set
            ]
            if sess_cnt or ext_enr or ext_per or ext_sus:
                deps.append(f"Class {cls_id} has {sess_cnt} session(s), {len(ext_enr)} external enrollment(s), {len(ext_per)} transfer period(s), and {len(ext_sus)} suspension(s)")
        if deps:
            raise HTTPException(
                409,
                f"Cannot roll back this batch because other records depend on it: {'; '.join(deps)}.",
            )

        for eid in enr_set:
            conn.execute("DELETE FROM enrollments WHERE id = ? AND institution_id = ?", (eid, inst_id))
        for cls_id in cls_set:
            conn.execute("DELETE FROM classes WHERE id = ? AND institution_id = ?", (cls_id, inst_id))
        for stu_id in stu_set:
            conn.execute("DELETE FROM students WHERE id = ? AND institution_id = ?", (stu_id, inst_id))
        for fac_id in fac_set:
            conn.execute("DELETE FROM faculty WHERE id = ? AND institution_id = ?", (fac_id, inst_id))
        for sub_id in sub_set:
            conn.execute("DELETE FROM subjects WHERE id = ? AND institution_id = ?", (sub_id, inst_id))
        for dept_id in dept_set:
            conn.execute("DELETE FROM departments WHERE id = ? AND institution_id = ?", (dept_id, inst_id))
        for uid in payload.get("users", []):
            conn.execute("DELETE FROM institution_memberships WHERE user_id = ? AND institution_id = ?", (uid, inst_id))
            if not conn.execute("SELECT 1 FROM institution_memberships WHERE user_id = ? LIMIT 1", (uid,)).fetchone():
                conn.execute("DELETE FROM users WHERE id = ?", (uid,))
        conn.execute("UPDATE import_batches SET rolled_back_at = ? WHERE id = ?", (now_iso(), batch_id))
        log_audit(conn, actor, "IMPORT_BATCH_ROLLED_BACK", reason=f"{batch['entity_type']} ({batch_id})", institution_id=inst_id)
    return {"ok": True, "batch_id": batch_id}
