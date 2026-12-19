"""Admin / faculty management of students, faculty, subjects, classes and settings."""
from __future__ import annotations

from datetime import date, timedelta
import json
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field

from .. import face
from ..profile_details import StudentDetails, FacultyDetails, save_details
from ..db import DEFAULT_INSTITUTION_ID, ensure_user_memberships, use_postgres, new_id, now_iso, row, rows, set_setting, transaction
from ..deps import Actor, current_actor, require_class_access, require_permission, require_roles
from ..security import generate_temp_password, hash_password
from ..config import settings
from ..seed import seed_database, wipe
from ..services import (
    assert_not_mixing_sample_data,
    enroll_cohort_in_class,
    enroll_cohort_in_class_ids,
    enroll_student_in_cohort,
    log_audit,
    non_sample_class_ids_for_cohort,
    sample_entity_ids,
)

router = APIRouter(prefix="/api", tags=["management"])


def _slug_email(name: str, domain: str) -> str:
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "user"
    return f"{base}@{domain}"


def _require_department_match(actor: Actor, department_id: str | None, label: str = "records") -> None:
    if actor.is_admin and actor.department_id and department_id != actor.department_id:
        raise HTTPException(403, f"You can only manage {label} in your assigned department.")


def _unique_email(conn, email: str) -> str:
    local, _, domain = email.partition("@")
    candidate, n = email, 1
    while conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (candidate,)).fetchone():
        n += 1
        candidate = f"{local}{n}@{domain}"
    return candidate


# ── Students ─────────────────────────────────────────────────────────────────


class StudentIn(BaseModel):
    details: StudentDetails | None = None
    name: str = Field(min_length=1, max_length=120)
    roll_number: str = Field(min_length=1, max_length=20)
    enrollment_number: str | None = Field(default=None, max_length=40)
    email: EmailStr | None = None
    semester: int = Field(default=3, ge=1, le=12)
    division: str = Field(default="A", min_length=1, max_length=5)
    department_id: str | None = None


def _create_student(conn, data: StudentIn, institution_id: str) -> tuple[dict, str]:
    name = data.name.strip()
    roll = data.roll_number.strip()
    division = data.division.strip().upper()
    enrollment = (data.enrollment_number or "").strip()
    if not enrollment:
        enrollment = f"EN{now_iso()[:4]}{data.semester}{division}{roll.zfill(2)}"
    if conn.execute(
        "SELECT 1 FROM students WHERE enrollment_number = ? COLLATE NOCASE AND institution_id = ?",
        (enrollment, institution_id),
    ).fetchone():
        raise HTTPException(409, f"Enrollment number {enrollment} already exists.")
    if conn.execute(
        "SELECT 1 FROM students WHERE roll_number = ? AND semester = ? AND division = ? AND institution_id = ?",
        (roll, data.semester, division, institution_id),
    ).fetchone():
        raise HTTPException(409, f"Roll number {roll} is already taken in semester {data.semester} division {division}.")
    email = str(data.email).strip() if data.email else _slug_email(name, "student.college.edu")
    if data.email and conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
        raise HTTPException(409, f"Email {email} is already registered.")
    email = _unique_email(conn, email)

    temp_password = generate_temp_password()
    student_id = new_id("stu")
    user_id = f"usr-{student_id}"
    conn.execute(
        "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,1,?,?)",
        (user_id, name, email, "STUDENT", hash_password(temp_password), now_iso(), institution_id),
    )
    stu = {
        "id": student_id, "user_id": user_id, "name": name, "email": email, "roll_number": roll,
        "enrollment_number": enrollment, "department_id": data.department_id or "dept-ce",
        "semester": data.semester, "division": division, "avatar": None, "institution_id": institution_id,
    }
    conn.execute(
        """INSERT INTO students(id, user_id, name, email, roll_number, enrollment_number, department_id, semester, division, avatar, institution_id)
           VALUES (:id, :user_id, :name, :email, :roll_number, :enrollment_number,
           :department_id, :semester, :division, :avatar, :institution_id)""",
        stu,
    )
    enroll_student_in_cohort(conn, stu)
    save_details(conn, "students", student_id, institution_id, data.details)
    return stu, temp_password


class PortraitIn(BaseModel):
    descriptor: list[float] = Field(min_length=128, max_length=128)
    consent: Literal[True]


class RegistrationIn(StudentIn):
    portrait: PortraitIn | None = None


def _save_portrait(conn, actor: Actor, student_id: str, portrait: PortraitIn):
    """Admin-only reference photo. This never verifies attendance or replaces an enrollment."""
    try:
        samples = face.to_array([portrait.descriptor])
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if use_postgres():
        # Share the same transaction lock as live enrollment.
        conn.execute("SELECT pg_advisory_xact_lock(734201)")
    if conn.execute("SELECT 1 FROM face_profiles WHERE student_id = ?", (student_id,)).fetchone():
        raise HTTPException(409, "Already enrolled. Use live re-enrollment to update this profile.")
    if face.find_duplicate(conn, student_id, samples):
        raise HTTPException(409, "This face is already enrolled. Check the student record.")
    conn.execute(
        "INSERT INTO face_profiles(student_id, enrolled_at, enrolled_by, descriptors, institution_id) VALUES (?,?,?,?,?)",
        (student_id, now_iso(), actor.user["id"], json.dumps(samples.tolist()), actor.institution_id),
    )


@router.post("/students/{student_id}/portrait")
def enroll_portrait(student_id: str, body: PortraitIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    with transaction() as conn:
        if not conn.execute("SELECT id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone():
            raise HTTPException(404, "Student not found.")
        _save_portrait(conn, actor, student_id, body)
    return {"student_id": student_id, "sample_count": 1}


@router.post("/students")
def add_student(body: RegistrationIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    _require_department_match(actor, body.department_id, "students")
    with transaction() as conn:
        stu, temp_password = _create_student(conn, body, actor.institution_id)
        ensure_user_memberships(conn)
        if body.portrait:
            _save_portrait(conn, actor, stu["id"], body.portrait)
            stu["face_registered"] = True
    return {"student": stu, "temp_password": temp_password}


class ImportIn(BaseModel):
    students: list[StudentIn] = Field(max_length=2000)


@router.post("/students/import")
def import_students(body: ImportIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    added, updated = [], 0
    created_stu_ids: list[str] = []
    created_user_ids: list[str] = []
    with transaction() as conn:
        resolved: list[tuple[StudentIn, dict | None]] = []
        for item in body.students:
            _require_department_match(actor, item.department_id, "students")
            existing = None
            if item.enrollment_number:
                existing = row(conn.execute(
                    "SELECT * FROM students WHERE enrollment_number = ? COLLATE NOCASE AND institution_id = ?",
                    (item.enrollment_number.strip(), actor.institution_id),
                ).fetchone())
            if not existing:
                existing = row(conn.execute(
                    "SELECT * FROM students WHERE roll_number = ? AND semester = ? AND division = ? AND institution_id = ?",
                    (item.roll_number.strip(), item.semester, item.division.strip().upper(), actor.institution_id),
                ).fetchone())
            if existing:
                _require_department_match(actor, existing.get("department_id"), "students")
                # Never attach guardian details to a different learner via a reused roll number.
                if item.details and (
                    (item.enrollment_number and item.enrollment_number.strip().casefold() != existing["enrollment_number"].casefold())
                    or (not item.enrollment_number and item.name.strip().casefold() != existing["name"].casefold())
                ):
                    raise HTTPException(409, "Student details do not match the existing roll number. Check the enrollment number.")
            resolved.append((item, existing))

        for item, existing in resolved:
            if existing:
                conn.execute(
                    "UPDATE students SET name = ?, semester = ?, division = ?, department_id = COALESCE(?, department_id) WHERE id = ?",
                    (item.name.strip(), item.semester, item.division.strip().upper(), item.department_id, existing["id"]),
                )
                if not _is_shared_account(conn, existing["user_id"]):
                    conn.execute("UPDATE users SET name = ? WHERE id = ?", (item.name.strip(), existing["user_id"]))
                save_details(conn, "students", existing["id"], actor.institution_id, item.details, merge=True)
                existing.update(semester=item.semester, division=item.division.strip().upper())
                enroll_student_in_cohort(conn, existing)
                updated += 1
            else:
                stu, pw = _create_student(conn, item, actor.institution_id)
                created_stu_ids.append(stu["id"])
                created_user_ids.append(stu["user_id"])
                added.append({"name": stu["name"], "enrollment_number": stu["enrollment_number"],
                              "email": stu["email"], "temp_password": pw})
        if created_stu_ids:
            ensure_user_memberships(conn)
            conn.execute(
                "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (new_id("imp"), actor.institution_id, "STUDENTS", json.dumps({"students": created_stu_ids, "users": created_user_ids}), f"{len(created_stu_ids)} students imported", actor.user["id"], now_iso()),
            )
    return {"added": len(added), "updated": updated, "credentials": added}


def _is_shared_account(conn, user_id: str) -> bool:
    count = conn.execute(
        "SELECT COUNT(DISTINCT institution_id) FROM institution_memberships WHERE user_id = ?",
        (user_id,),
    ).fetchone()[0]
    return count > 1


def _remove_institution_user_access(conn, user_id: str, institution_id: str) -> None:
    """Remove a user's membership in one institution without deleting shared cross-institution accounts."""
    conn.execute(
        "DELETE FROM institution_memberships WHERE user_id = ? AND institution_id = ?",
        (user_id, institution_id),
    )
    conn.execute(
        "DELETE FROM auth_tokens WHERE user_id = ? AND active_institution_id = ?",
        (user_id, institution_id),
    )
    active_remaining = row(
        conn.execute(
            """SELECT m.id, m.institution_id, m.role, m.custom_role_id
               FROM institution_memberships m
               JOIN institutions i ON i.id = m.institution_id
               WHERE m.user_id = ? AND m.status = 'ACTIVE' AND i.status = 'ACTIVE'
               ORDER BY m.is_default DESC, m.created_at ASC
               LIMIT 1""",
            (user_id,),
        ).fetchone()
    )
    if active_remaining:
        conn.execute("UPDATE institution_memberships SET is_default = 0 WHERE user_id = ?", (user_id,))
        conn.execute("UPDATE institution_memberships SET is_default = 1 WHERE id = ?", (active_remaining["id"],))
        conn.execute(
            "UPDATE users SET institution_id = ?, role = ?, custom_role_id = ? WHERE id = ? AND institution_id = ?",
            (active_remaining["institution_id"], active_remaining["role"], active_remaining.get("custom_role_id"), user_id, institution_id),
        )
    else:
        any_remaining = conn.execute(
            "SELECT COUNT(*) FROM institution_memberships WHERE user_id = ?",
            (user_id,),
        ).fetchone()[0]
        if any_remaining == 0:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        else:
            conn.execute("UPDATE institution_memberships SET is_default = 0 WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM auth_tokens WHERE user_id = ?", (user_id,))


@router.delete("/students/{student_id}")
def remove_student(student_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    with transaction() as conn:
        stu = row(conn.execute("SELECT user_id, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        _require_department_match(actor, stu.get("department_id"), "students")
        conn.execute("DELETE FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id))
        _remove_institution_user_access(conn, stu["user_id"], actor.institution_id)
    return {"ok": True}


@router.post("/students/{student_id}/reset-password")
def reset_student_password(student_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    with transaction() as conn:
        stu = row(conn.execute("SELECT user_id, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        _require_department_match(actor, stu.get("department_id"), "students")
        mem_count = conn.execute(
            "SELECT COUNT(DISTINCT institution_id) FROM institution_memberships WHERE user_id = ?",
            (stu["user_id"],),
        ).fetchone()[0]
        if mem_count > 1:
            raise HTTPException(
                409,
                "This account belongs to multiple institutions; institution admins cannot reset shared credentials.",
            )
        pw = generate_temp_password()
        conn.execute("UPDATE users SET password_hash = ?, must_change_password = 1 WHERE id = ?",
                     (hash_password(pw), stu["user_id"]))
        conn.execute("DELETE FROM auth_tokens WHERE user_id = ?", (stu["user_id"],))
    return {"temp_password": pw}


class EnrollmentsIn(BaseModel):
    class_ids: list[str]


@router.put("/students/{student_id}/enrollments")
def set_enrollments(student_id: str, body: EnrollmentsIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    with transaction() as conn:
        stu = row(conn.execute("SELECT id, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        _require_department_match(actor, stu.get("department_id"), "students")
        valid = {r[0] for r in conn.execute("SELECT id FROM classes WHERE institution_id = ?", (actor.institution_id,))}
        wanted = [c for c in dict.fromkeys(body.class_ids) if c in valid]
        try:
            assert_not_mixing_sample_data(conn, actor.institution_id, student_id=student_id, class_ids=wanted)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        conn.execute("DELETE FROM enrollments WHERE student_id = ?", (student_id,))
        conn.executemany(
            "INSERT INTO enrollments(id, student_id, class_id, institution_id) VALUES (?,?,?,?)",
            [(f"enr-{student_id}-{c}", student_id, c, actor.institution_id) for c in wanted],
        )
    return {"class_ids": wanted}


# ── Faculty ──────────────────────────────────────────────────────────────────


class FacultyIn(BaseModel):
    details: FacultyDetails | None = None
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    department_id: str
    designation: str | None = Field(default=None, max_length=80)
    employee_id: str | None = Field(default=None, max_length=30)


class FacultyPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    email: EmailStr | None = None
    department_id: str | None = None
    designation: str | None = Field(default=None, max_length=80)
    employee_id: str | None = Field(default=None, max_length=30)


@router.post("/faculty")
def add_faculty(body: FacultyIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "faculty.manage")
    _require_department_match(actor, body.department_id, "faculty")
    with transaction() as conn:
        email = str(body.email).strip()
        if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
            raise HTTPException(409, f"Email {email} is already registered.")
        emp = (body.employee_id or "").strip()
        if not emp:
            n = conn.execute("SELECT COUNT(*) FROM faculty").fetchone()[0] + 101
            while conn.execute("SELECT 1 FROM faculty WHERE employee_id = ?", (f"EMP-{n}",)).fetchone():
                n += 1
            emp = f"EMP-{n}"
        elif conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? COLLATE NOCASE AND institution_id = ?", (emp, actor.institution_id)).fetchone():
            raise HTTPException(409, f"Employee ID {emp} already exists.")
        temp_password = generate_temp_password()
        fid = new_id("fac")
        uid = f"usr-{fid}"
        conn.execute(
            "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,1,?,?)",
            (uid, body.name.strip(), email, "FACULTY", hash_password(temp_password), now_iso(), actor.institution_id),
        )
        fac = {"id": fid, "user_id": uid, "name": body.name.strip(), "email": email,
               "department_id": body.department_id, "employee_id": emp,
               "designation": (body.designation or "").strip() or "Assistant Professor", "avatar": None,
               "institution_id": actor.institution_id}
        conn.execute(
            "INSERT INTO faculty(id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id) VALUES (:id, :user_id, :name, :email, :department_id, :employee_id, :designation, :avatar, :institution_id)",
            fac,
        )
        save_details(conn, "faculty", fac["id"], actor.institution_id, body.details)
        ensure_user_memberships(conn)
    return {"faculty": fac, "temp_password": temp_password}


class BulkFacultyItem(BaseModel):
    details: FacultyDetails | None = None
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    department_id: str = "dept-ce"
    designation: str | None = Field(default=None, max_length=80)
    employee_id: str | None = Field(default=None, max_length=30)


class BulkFacultyIn(BaseModel):
    faculty: list[BulkFacultyItem] = Field(min_length=1, max_length=500)


@router.post("/faculty/bulk")
def bulk_import_faculty(body: BulkFacultyIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "faculty.manage")
    added = skipped = 0
    credentials: list[dict] = []
    created_fac_ids: list[str] = []
    created_user_ids: list[str] = []
    with transaction() as conn:
        for item in body.faculty:
            _require_department_match(actor, item.department_id, "faculty")
        for item in body.faculty:
            email = str(item.email).strip()
            emp = (item.employee_id or "").strip()
            if conn.execute("SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (email,)).fetchone():
                skipped += 1
                continue
            if emp and conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? COLLATE NOCASE AND institution_id = ?", (emp, actor.institution_id)).fetchone():
                skipped += 1
                continue
            if not emp:
                n = conn.execute("SELECT COUNT(*) FROM faculty WHERE institution_id = ?", (actor.institution_id,)).fetchone()[0] + 101
                while conn.execute("SELECT 1 FROM faculty WHERE employee_id = ? AND institution_id = ?", (f"EMP-{n}", actor.institution_id)).fetchone():
                    n += 1
                emp = f"EMP-{n}"
            temp_password = generate_temp_password()
            fid = new_id("fac")
            uid = f"usr-{fid}"
            conn.execute(
                "INSERT INTO users(id, name, email, role, password_hash, must_change_password, created_at, institution_id) VALUES (?,?,?,?,?,1,?,?)",
                (uid, item.name.strip(), email, "FACULTY", hash_password(temp_password), now_iso(), actor.institution_id),
            )
            conn.execute(
                "INSERT INTO faculty(id, user_id, name, email, department_id, employee_id, designation, avatar, institution_id) VALUES (?,?,?,?,?,?,?,NULL,?)",
                (fid, uid, item.name.strip(), email, item.department_id, emp, (item.designation or "").strip() or "Assistant Professor", actor.institution_id),
            )
            save_details(conn, "faculty", fid, actor.institution_id, item.details)
            created_fac_ids.append(fid)
            created_user_ids.append(uid)
            credentials.append({"name": item.name.strip(), "login_id": emp, "email": email, "temp_password": temp_password})
            added += 1
        ensure_user_memberships(conn)
        if created_fac_ids:
            conn.execute(
                "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (new_id("imp"), actor.institution_id, "FACULTY", json.dumps({"faculty": created_fac_ids, "users": created_user_ids}), f"{len(created_fac_ids)} faculty imported", actor.user["id"], now_iso()),
            )
    return {"added": added, "skipped": skipped, "credentials": credentials}


@router.patch("/faculty/{faculty_id}")
def update_faculty(faculty_id: str, body: FacultyPatch, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "faculty.manage")
    changes = body.model_dump(exclude_none=True)
    with transaction() as conn:
        fac = row(conn.execute("SELECT * FROM faculty WHERE id = ? AND institution_id = ?", (faculty_id, actor.institution_id)).fetchone())
        if not fac:
            raise HTTPException(404, "Faculty not found.")
        _require_department_match(actor, fac.get("department_id"), "faculty")
        if "department_id" in changes:
            _require_department_match(actor, changes["department_id"], "faculty")
        if "email" in changes:
            changes["email"] = str(changes["email"])
            if not _is_shared_account(conn, fac["user_id"]):
                if conn.execute(
                    "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND institution_id = ? AND id != ?",
                    (changes["email"], actor.institution_id, fac["user_id"]),
                ).fetchone():
                    raise HTTPException(409, "That email is already registered.")
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            conn.execute(f"UPDATE faculty SET {sets} WHERE id = ?", (*changes.values(), faculty_id))
            if ("name" in changes or "email" in changes) and not _is_shared_account(conn, fac["user_id"]):
                conn.execute("UPDATE users SET name = COALESCE(?, name), email = COALESCE(?, email) WHERE id = ?",
                             (changes.get("name"), changes.get("email"), fac["user_id"]))
    return {"ok": True}


@router.delete("/faculty/{faculty_id}")
def remove_faculty(faculty_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "faculty.manage")
    with transaction() as conn:
        fac = row(conn.execute("SELECT user_id, department_id FROM faculty WHERE id = ? AND institution_id = ?", (faculty_id, actor.institution_id)).fetchone())
        if not fac:
            raise HTTPException(404, "Faculty not found.")
        _require_department_match(actor, fac.get("department_id"), "faculty")
        conn.execute("UPDATE classes SET faculty_id = '' WHERE faculty_id = ? AND institution_id = ?", (faculty_id, actor.institution_id))
        conn.execute("DELETE FROM faculty WHERE id = ? AND institution_id = ?", (faculty_id, actor.institution_id))
        _remove_institution_user_access(conn, fac["user_id"], actor.institution_id)
    return {"ok": True}


# ── Subjects ─────────────────────────────────────────────────────────────────


class SubjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=1, max_length=20)
    credits: int = Field(default=4, ge=0, le=12)
    department_id: str
    semester: int | None = Field(default=None, ge=1, le=12)


class SubjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    code: str | None = Field(default=None, min_length=1, max_length=20)
    credits: int | None = Field(default=None, ge=0, le=12)
    department_id: str | None = None
    semester: int | None = Field(default=None, ge=1, le=12)


@router.post("/subjects")
def add_subject(body: SubjectIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "classes.manage")
    _require_department_match(actor, body.department_id, "subjects")
    sub = {"id": new_id("sub"), "name": body.name.strip(), "code": body.code.strip().upper(),
           "credits": body.credits, "department_id": body.department_id, "semester": body.semester,
           "institution_id": actor.institution_id}
    with transaction() as conn:
        conn.execute("INSERT INTO subjects (id, name, code, credits, department_id, semester, institution_id) VALUES (:id, :name, :code, :credits, :department_id, :semester, :institution_id)", sub)
    return sub


class SyllabusRow(BaseModel):
    subject_code: str = Field(min_length=1, max_length=80)
    syllabus: str = Field(min_length=1, max_length=20000)


class SyllabusImport(BaseModel):
    rows: list[SyllabusRow] = Field(min_length=1, max_length=500)


@router.post("/subjects/syllabus")
def import_syllabi(body: SyllabusImport, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "classes.manage")
    updates = []
    seen = set()
    with transaction() as conn:
        for index, entry in enumerate(body.rows, start=2):
            code = entry.subject_code.strip()
            syllabus = entry.syllabus.strip()
            if not code or not syllabus:
                raise HTTPException(400, f"Row {index}: subject code and syllabus are required.")
            matches = conn.execute(
                "SELECT id, department_id FROM subjects WHERE UPPER(TRIM(code)) = UPPER(?) AND institution_id = ?", (code, actor.institution_id),
            ).fetchall()
            if len(matches) != 1:
                raise HTTPException(400, f"Row {index}: subject code {code} must match exactly one subject.")
            _require_department_match(actor, matches[0]["department_id"], "subjects")
            subject_id = matches[0]["id"]
            if subject_id in seen:
                raise HTTPException(400, f"Row {index}: duplicate syllabus for {code}.")
            seen.add(subject_id)
            updates.append((syllabus, subject_id))
        conn.executemany("UPDATE subjects SET syllabus = ? WHERE id = ?", updates)
    return {"updated": len(updates)}


@router.patch("/subjects/{subject_id}")
def update_subject(subject_id: str, body: SubjectPatch, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "classes.manage")
    changes = body.model_dump(exclude_none=True)
    if "code" in changes:
        changes["code"] = changes["code"].strip().upper()
    with transaction() as conn:
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            if conn.execute(f"UPDATE subjects SET {sets} WHERE id = ? AND institution_id = ?", (*changes.values(), subject_id, actor.institution_id)).rowcount == 0:
                raise HTTPException(404, "Subject not found.")
    return {"ok": True}


@router.delete("/subjects/{subject_id}")
def remove_subject(subject_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "classes.manage")
    with transaction() as conn:
        if conn.execute("SELECT 1 FROM classes WHERE subject_id = ? AND institution_id = ?", (subject_id, actor.institution_id)).fetchone():
            raise HTTPException(409, "Subject is still used by a class. Remove or reassign those classes first.")
        conn.execute("DELETE FROM subjects WHERE id = ? AND institution_id = ?", (subject_id, actor.institution_id))
    return {"ok": True}


# ── Classes (timetable) ──────────────────────────────────────────────────────


class ClassIn(BaseModel):
    subject_id: str
    faculty_id: str = ""
    semester: int = Field(ge=1, le=12)
    division: str = Field(min_length=1, max_length=5)
    room: str = Field(default="", max_length=60)
    schedule_time: str = Field(default="", max_length=60)
    day_of_week: str = Field(default="", max_length=20)


class ClassPatch(BaseModel):
    subject_id: str | None = None
    faculty_id: str | None = None
    semester: int | None = Field(default=None, ge=1, le=12)
    division: str | None = Field(default=None, min_length=1, max_length=5)
    room: str | None = Field(default=None, max_length=60)
    schedule_time: str | None = Field(default=None, max_length=60)
    day_of_week: str | None = Field(default=None, max_length=20)


def _insert_class(conn, data: dict, institution_id: str, created_enr_ids: list[str] | None = None) -> dict:
    data = {**data, "id": new_id("cls"), "division": data["division"].strip().upper(), "institution_id": institution_id}
    if not conn.execute("SELECT 1 FROM subjects WHERE id = ? AND institution_id = ?", (data["subject_id"], institution_id)).fetchone():
        raise HTTPException(400, "Unknown subject.")
    conn.execute(
        """INSERT INTO classes(id, subject_id, faculty_id, semester, division, room, schedule_time, day_of_week, institution_id)
           VALUES (:id, :subject_id, :faculty_id, :semester, :division, :room,
           :schedule_time, :day_of_week, :institution_id)""",
        data,
    )
    enr_ids = enroll_cohort_in_class_ids(conn, data)
    if created_enr_ids is not None:
        created_enr_ids.extend(enr_ids)
    return data


def _faculty_for_new_class(actor: Actor, requested: str) -> str:
    if actor.is_admin:
        return requested
    require_roles(actor, "FACULTY")
    return actor.faculty["id"]  # faculty can only create classes they teach


@router.post("/classes")
def add_class(body: ClassIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    if actor.is_admin:
        require_permission(actor, "classes.manage")
    data = body.model_dump()
    data["faculty_id"] = _faculty_for_new_class(actor, body.faculty_id)
    with transaction() as conn:
        return _insert_class(conn, data, actor.institution_id)


@router.patch("/classes/{class_id}")
def update_class(class_id: str, body: ClassPatch, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    changes = body.model_dump(exclude_none=True)
    if not actor.is_admin:
        changes.pop("faculty_id", None)  # only admins re-allot classes
    if "division" in changes:
        changes["division"] = changes["division"].strip().upper()
    with transaction() as conn:
        require_class_access(conn, actor, class_id)
        if changes:
            sets = ", ".join(f"{k} = ?" for k in changes)
            conn.execute(f"UPDATE classes SET {sets} WHERE id = ?", (*changes.values(), class_id))
            if "semester" in changes or "division" in changes:
                enroll_cohort_in_class(conn, row(conn.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone()))
    return {"ok": True}


@router.delete("/classes/{class_id}")
def remove_class(class_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    if actor.is_admin:
        require_permission(actor, "classes.manage")
    with transaction() as conn:
        require_class_access(conn, actor, class_id)
        conn.execute("DELETE FROM classes WHERE id = ?", (class_id,))
    return {"ok": True}


class BulkClassesIn(BaseModel):
    faculty_id: str
    classes: list[ClassIn] = Field(max_length=500)
    replace_existing: bool = False


@router.post("/classes/bulk")
def bulk_import_classes(body: BulkClassesIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    if actor.is_admin:
        require_permission(actor, "classes.manage")
    faculty_id = _faculty_for_new_class(actor, body.faculty_id)
    with transaction() as conn:
        if body.replace_existing:
            # Keep classes that already have attendance history; replace the rest.
            conn.execute(
                "DELETE FROM classes WHERE faculty_id = ? AND id NOT IN (SELECT DISTINCT class_id FROM sessions)",
                (faculty_id,),
            )
        created_enr_ids: list[str] = []
        created = [_insert_class(conn, {**c.model_dump(), "faculty_id": faculty_id}, actor.institution_id, created_enr_ids) for c in body.classes]
        if created:
            conn.execute(
                "INSERT INTO import_batches(id, institution_id, entity_type, created_ids, summary, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
                (
                    new_id("imp"),
                    actor.institution_id,
                    "CLASSES",
                    json.dumps({"classes": [c["id"] for c in created], "enrollments": created_enr_ids}),
                    f"{len(created)} classes imported",
                    actor.user["id"],
                    now_iso(),
                ),
            )
    return {"count": len(created)}


_DAY_KEYS = (
    ("mon", "monday"),
    ("tue", "tuesday"),
    ("wed", "wednesday"),
    ("thu", "thursday"),
    ("fri", "friday"),
    ("sat", "saturday"),
    ("sun", "sunday"),
)


def _extract_days(day_str: str | None) -> set[str]:
    raw = (day_str or "").strip().lower()
    if not raw:
        return set()
    if raw in ("daily", "today", "everyday", "all"):
        return {short for short, _ in _DAY_KEYS}
    return {short for short, full in _DAY_KEYS if short in raw or full in raw}


def _parse_time_range(schedule_time: str | None) -> tuple[int, int] | None:
    raw = (schedule_time or "").strip()
    if not raw:
        return None
    matches = re.findall(r"(\d{1,2}):(\d{2})\s*(am|pm)?", raw, flags=re.IGNORECASE)
    if not matches:
        return None

    def to_mins(h_s: str, m_s: str, mer: str) -> int:
        h, m = int(h_s), int(m_s)
        mer_l = (mer or "").lower()
        if mer_l == "pm" and h < 12:
            h += 12
        elif mer_l == "am" and h == 12:
            h = 0
        return h * 60 + m

    start = to_mins(*matches[0])
    end = to_mins(*matches[1]) if len(matches) >= 2 else start + 60
    if end <= start:
        end = start + 60
    return (start, end)


def _pair_conflicts(a: dict, b: dict) -> list[dict]:
    days_a = _extract_days(a.get("day_of_week"))
    days_b = _extract_days(b.get("day_of_week"))
    shared_days = sorted(days_a & days_b)
    if not shared_days:
        return []
    range_a = _parse_time_range(a.get("schedule_time"))
    range_b = _parse_time_range(b.get("schedule_time"))
    if not range_a or not range_b:
        return []
    if not (range_a[0] < range_b[1] and range_b[0] < range_a[1]):
        return []

    out: list[dict] = []
    room_a = (a.get("room") or "").strip().lower()
    room_b = (b.get("room") or "").strip().lower()
    if room_a and room_b and room_a == room_b:
        out.append({"type": "ROOM", "detail": f"Room {a.get('room')} double-booked ({', '.join(shared_days)})"})
    if a.get("faculty_id") and b.get("faculty_id") and a["faculty_id"] == b["faculty_id"]:
        out.append({"type": "INSTRUCTOR", "detail": f"Instructor double-booked ({', '.join(shared_days)})"})
    if (
        a.get("semester") is not None
        and b.get("semester") is not None
        and int(a["semester"]) == int(b["semester"])
        and (a.get("division") or "").strip().upper() == (b.get("division") or "").strip().upper()
    ):
        out.append({"type": "STUDENT_GROUP", "detail": f"Sem {a['semester']} Div {str(a['division']).upper()} overlap ({', '.join(shared_days)})"})
    return out


@router.get("/classes/conflicts")
def list_timetable_conflicts(actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    require_permission(actor, "classes.view")
    with transaction(write=False) as conn:
        all_classes = rows(conn.execute("SELECT * FROM classes WHERE institution_id = ?", (actor.institution_id,)).fetchall())
    conflicts: list[dict] = []
    for i in range(len(all_classes)):
        for j in range(i + 1, len(all_classes)):
            a, b = all_classes[i], all_classes[j]
            for c in _pair_conflicts(a, b):
                conflicts.append({**c, "class_a_id": a["id"], "class_b_id": b["id"]})
    return {"conflicts": conflicts}


class ConflictCheckIn(BaseModel):
    exclude_class_id: str | None = None
    classes: list[ClassIn] = Field(min_length=1, max_length=500)


@router.post("/classes/check-conflicts")
def check_timetable_conflicts(body: ConflictCheckIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "FACULTY", "ADMIN")
    require_permission(actor, "classes.view")
    with transaction(write=False) as conn:
        existing = rows(conn.execute("SELECT * FROM classes WHERE institution_id = ?", (actor.institution_id,)).fetchall())
    if body.exclude_class_id:
        existing = [c for c in existing if c["id"] != body.exclude_class_id]
    conflicts: list[dict] = []
    cdicts = [cand.model_dump() for cand in body.classes]
    for idx, cdict in enumerate(cdicts):
        for ex in existing:
            for c in _pair_conflicts(cdict, ex):
                conflicts.append({**c, "candidate_index": idx, "row_a": idx + 2, "other_class_id": ex["id"]})
        for j in range(idx + 1, len(cdicts)):
            for c in _pair_conflicts(cdict, cdicts[j]):
                conflicts.append({**c, "candidate_index": idx, "other_candidate_index": j, "row_a": idx + 2, "row_b": j + 2})
    return {"conflicts": conflicts}


# ── Settings & demo reset ────────────────────────────────────────────────────


class SettingsIn(BaseModel):
    min_attendance_threshold: float = Field(ge=0.5, le=1.0)


@router.put("/settings")
def update_settings(body: SettingsIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "settings.manage")
    val = round(body.min_attendance_threshold, 4)
    with transaction() as conn:
        conn.execute("UPDATE institutions SET min_attendance_threshold = ? WHERE id = ?", (val, actor.institution_id))
        if actor.institution_id == DEFAULT_INSTITUTION_ID:
            set_setting(conn, "min_attendance_threshold", val)
    return body.model_dump()


@router.post("/admin/reset-demo")
def reset_demo(actor: Actor = Depends(current_actor)):
    """Wipe everything and reload the demo data set (signs everyone out)."""
    require_roles(actor, "SUPER_ADMIN")
    with transaction() as conn:
        if settings.production:
            raise HTTPException(403, "Demo reset is disabled in production")
        wipe(conn)
        seed_database(conn)
    return {"ok": True}


class PromoteStudentsIn(BaseModel):
    student_ids: list[str] = Field(min_length=1, max_length=500)
    target_semester: int = Field(ge=1, le=8)
    target_division: str | None = Field(default=None, min_length=1, max_length=10)
    replace_enrollments: bool = True


@router.post("/students/promote")
def promote_students(body: PromoteStudentsIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    promoted = 0
    enrolled = 0
    with transaction() as conn:
        targets: list[tuple[dict, str]] = []
        for sid in dict.fromkeys(body.student_ids):
            stu = row(conn.execute("SELECT * FROM students WHERE id = ? AND institution_id = ?", (sid, actor.institution_id)).fetchone())
            if not stu:
                continue
            _require_department_match(actor, stu.get("department_id"), "students")
            _, sample_students = sample_entity_ids(conn, actor.institution_id)
            if stu["id"] in sample_students:
                raise HTTPException(400, "Training sample students cannot be promoted.")
            new_div = (body.target_division or stu["division"]).strip().upper()
            target_classes = non_sample_class_ids_for_cohort(conn, actor.institution_id, body.target_semester, new_div)
            if not target_classes:
                raise HTTPException(
                    400,
                    f"No regular (non-sample) classes exist for Semester {body.target_semester} Division {new_div}. Create target classes before promoting.",
                )
            targets.append((stu, new_div))

        for stu, new_div in targets:
            sid = stu["id"]
            conn.execute(
                "UPDATE students SET semester = ?, division = ? WHERE id = ?",
                (body.target_semester, new_div, sid),
            )
            if body.replace_enrollments:
                conn.execute("DELETE FROM enrollments WHERE student_id = ?", (sid,))
            stu["semester"] = body.target_semester
            stu["division"] = new_div
            enrolled += enroll_student_in_cohort(conn, stu)
            promoted += 1
    return {"promoted": promoted, "enrolled": enrolled}


class StudentTransferIn(BaseModel):
    from_class_id: str
    to_class_id: str
    effective_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class StudentElectiveIn(BaseModel):
    class_id: str
    effective_from: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    effective_to: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("/students/{student_id}/transfer")
def transfer_student_section(student_id: str, body: StudentTransferIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    if body.from_class_id == body.to_class_id:
        raise HTTPException(400, "Source and destination classes must be different.")
    if body.end_date and body.end_date < body.effective_date:
        raise HTTPException(400, "End date must be on or after the effective date.")
    prev_end = (date.fromisoformat(body.effective_date) - timedelta(days=1)).isoformat()
    with transaction() as conn:
        stu = row(conn.execute("SELECT id, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        _require_department_match(actor, stu.get("department_id"), "students")
        if not conn.execute("SELECT 1 FROM classes WHERE id = ? AND institution_id = ?", (body.to_class_id, actor.institution_id)).fetchone():
            raise HTTPException(404, "Destination class not found.")
        try:
            assert_not_mixing_sample_data(conn, actor.institution_id, student_id=student_id, class_ids=(body.from_class_id, body.to_class_id))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if body.end_date:
            # Temporary transfer: store both suspension and destination periods separately so multiple visits never overwrite earlier ones.
            ts = now_iso()
            conn.execute(
                "INSERT INTO enrollment_suspensions(id, student_id, class_id, suspended_from, suspended_to, created_at, institution_id) VALUES (?,?,?,?,?,?,?)",
                (new_id("susp"), student_id, body.from_class_id, body.effective_date, body.end_date, ts, actor.institution_id),
            )
            conn.execute(
                "INSERT INTO enrollment_periods(id, student_id, class_id, effective_from, effective_to, created_at, institution_id) VALUES (?,?,?,?,?,?,?)",
                (new_id("ep"), student_id, body.to_class_id, body.effective_date, body.end_date, ts, actor.institution_id),
            )
        else:
            conn.execute(
                "UPDATE enrollments SET effective_to = ?, suspended_from = NULL, suspended_to = NULL WHERE student_id = ? AND class_id = ?",
                (prev_end, student_id, body.from_class_id),
            )
            conn.execute(
                """INSERT INTO enrollments(id, student_id, class_id, effective_from, effective_to, suspended_from, suspended_to, institution_id)
                   VALUES (?,?,?,?,?,NULL,NULL,?)
                   ON CONFLICT(student_id, class_id) DO UPDATE SET
                     effective_from = excluded.effective_from,
                     effective_to = excluded.effective_to,
                     suspended_from = NULL,
                     suspended_to = NULL""",
                (new_id("enr"), student_id, body.to_class_id, body.effective_date, body.end_date, actor.institution_id),
            )
        log_audit(
            conn,
            actor,
            "STUDENT_TRANSFER",
            student_id=student_id,
            class_id=body.to_class_id,
            reason=f"{body.from_class_id} -> {body.to_class_id} from {body.effective_date}" + (f" to {body.end_date}" if body.end_date else ""),
        )
    return {"ok": True}


@router.post("/students/{student_id}/elective")
def enroll_student_elective(student_id: str, body: StudentElectiveIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "students.manage")
    if body.effective_from and body.effective_to and body.effective_to < body.effective_from:
        raise HTTPException(400, "Effective end date must be on or after the start date.")
    with transaction() as conn:
        stu = row(conn.execute("SELECT id, department_id FROM students WHERE id = ? AND institution_id = ?", (student_id, actor.institution_id)).fetchone())
        if not stu:
            raise HTTPException(404, "Student not found.")
        _require_department_match(actor, stu.get("department_id"), "students")
        if not conn.execute("SELECT 1 FROM classes WHERE id = ? AND institution_id = ?", (body.class_id, actor.institution_id)).fetchone():
            raise HTTPException(404, "Elective class not found.")
        try:
            assert_not_mixing_sample_data(conn, actor.institution_id, student_id=student_id, class_ids=(body.class_id,))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        conn.execute(
            """INSERT INTO enrollments(id, student_id, class_id, effective_from, effective_to, institution_id)
               VALUES (?,?,?,?,?,?)
               ON CONFLICT(student_id, class_id) DO UPDATE SET
                 effective_from = excluded.effective_from,
                 effective_to = excluded.effective_to""",
            (new_id("enr"), student_id, body.class_id, body.effective_from, body.effective_to, actor.institution_id),
        )
        log_audit(
            conn,
            actor,
            "ELECTIVE_ENROLLED",
            student_id=student_id,
            class_id=body.class_id,
            reason=f"from {body.effective_from or 'immediate'}" + (f" to {body.effective_to}" if body.effective_to else ""),
        )
    return {"ok": True}


BACKUP_TABLES = (
    "departments",
    "subjects",
    "faculty",
    "students",
    "classes",
    "enrollments",
    "sessions",
    "records",
    "correction_requests",
    "leave_applications",
    "academic_events",
    "extra_classes",
    "announcements",
    "substitutions",
    "academic_terms",
    "lecture_overrides",
    "enrollment_suspensions",
    "enrollment_periods",
    "settings",
)


class TermCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    activate: bool = True


class TermUpdateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.get("/terms")
def list_terms(actor: Actor = Depends(current_actor)):
    with transaction(write=False) as conn:
        return rows(
            conn.execute(
                "SELECT * FROM academic_terms WHERE institution_id = ? ORDER BY start_date DESC, created_at DESC",
                (actor.institution_id,),
            ).fetchall()
        )


@router.post("/terms")
def create_term(body: TermCreateIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "terms.manage")
    if body.start_date > body.end_date:
        raise HTTPException(400, "Term end date must be on or after the start date.")
    ts = now_iso()
    term_id = new_id("term")
    status = "ACTIVE" if body.activate else "CLOSED"
    closed_at = None if body.activate else ts
    with transaction() as conn:
        if body.activate:
            conn.execute(
                "UPDATE academic_terms SET status = 'CLOSED', closed_at = COALESCE(closed_at, ?) WHERE status = 'ACTIVE' AND institution_id = ?",
                (ts, actor.institution_id),
            )
        conn.execute(
            "INSERT INTO academic_terms(id, name, start_date, end_date, status, closed_at, created_at, institution_id) VALUES (?,?,?,?,?,?,?,?)",
            (term_id, body.name.strip(), body.start_date, body.end_date, status, closed_at, ts, actor.institution_id),
        )
        created = row(conn.execute("SELECT * FROM academic_terms WHERE id = ?", (term_id,)).fetchone())
    return created


@router.put("/terms/{term_id}")
def update_term(term_id: str, body: TermUpdateIn, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "terms.manage")
    if body.start_date > body.end_date:
        raise HTTPException(400, "Term end date must be on or after the start date.")
    with transaction() as conn:
        existing = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (term_id, actor.institution_id)).fetchone())
        if not existing:
            raise HTTPException(404, "Term not found.")
        conn.execute(
            "UPDATE academic_terms SET name = ?, start_date = ?, end_date = ? WHERE id = ?",
            (body.name.strip(), body.start_date, body.end_date, term_id),
        )
        return row(conn.execute("SELECT * FROM academic_terms WHERE id = ?", (term_id,)).fetchone())


@router.post("/terms/{term_id}/close")
def close_term(term_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "terms.manage")
    ts = now_iso()
    with transaction() as conn:
        existing = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (term_id, actor.institution_id)).fetchone())
        if not existing:
            raise HTTPException(404, "Term not found.")
        if existing["status"] == "CLOSED":
            return existing
        conn.execute(
            "UPDATE academic_terms SET status = 'CLOSED', closed_at = ? WHERE id = ?",
            (ts, term_id),
        )
        return row(conn.execute("SELECT * FROM academic_terms WHERE id = ?", (term_id,)).fetchone())


@router.post("/terms/{term_id}/activate")
def activate_term(term_id: str, actor: Actor = Depends(current_actor)):
    require_roles(actor, "ADMIN")
    require_permission(actor, "terms.manage")
    ts = now_iso()
    with transaction() as conn:
        existing = row(conn.execute("SELECT * FROM academic_terms WHERE id = ? AND institution_id = ?", (term_id, actor.institution_id)).fetchone())
        if not existing:
            raise HTTPException(404, "Term not found.")
        conn.execute(
            "UPDATE academic_terms SET status = 'CLOSED', closed_at = COALESCE(closed_at, ?) WHERE status = 'ACTIVE' AND id != ? AND institution_id = ?",
            (ts, term_id, actor.institution_id),
        )
        conn.execute(
            "UPDATE academic_terms SET status = 'ACTIVE', closed_at = NULL WHERE id = ?",
            (term_id,),
        )
        return row(conn.execute("SELECT * FROM academic_terms WHERE id = ?", (term_id,)).fetchone())


@router.get("/admin/backup")
def download_backup(actor: Actor = Depends(current_actor)):
    """Export an academic & attendance JSON data snapshot (excludes users/auth; use PostgreSQL backups for DR)."""
    require_roles(actor, "ADMIN")
    require_permission(actor, "reports.export")
    tables: dict[str, list[dict]] = {}
    with transaction(write=False) as conn:
        for tbl in BACKUP_TABLES:
            if tbl == "settings":
                inst_row = row(conn.execute("SELECT min_attendance_threshold FROM institutions WHERE id = ?", (actor.institution_id,)).fetchone())
                thresh = float(inst_row["min_attendance_threshold"]) if inst_row and inst_row.get("min_attendance_threshold") is not None else 0.75
                tables[tbl] = [{"key": "min_attendance_threshold", "value": str(thresh)}]
            else:
                tables[tbl] = rows(conn.execute(f"SELECT * FROM {tbl} WHERE institution_id = ?", (actor.institution_id,)).fetchall())

    if actor.is_admin and actor.department_id:
        dept = actor.department_id
        tables["departments"] = [d for d in tables["departments"] if d["id"] == dept]
        tables["subjects"] = [s for s in tables["subjects"] if s.get("department_id") == dept]
        sub_ids = {s["id"] for s in tables["subjects"]}
        tables["faculty"] = [f for f in tables["faculty"] if f.get("department_id") == dept]
        tables["students"] = [s for s in tables["students"] if s.get("department_id") == dept]
        stu_ids = {s["id"] for s in tables["students"]}
        tables["classes"] = [c for c in tables["classes"] if c["subject_id"] in sub_ids]
        cls_ids = {c["id"] for c in tables["classes"]}
        tables["enrollments"] = [e for e in tables["enrollments"] if e["student_id"] in stu_ids or e["class_id"] in cls_ids]
        tables["enrollment_suspensions"] = [e for e in tables["enrollment_suspensions"] if e["student_id"] in stu_ids or e["class_id"] in cls_ids]
        tables["enrollment_periods"] = [e for e in tables["enrollment_periods"] if e["student_id"] in stu_ids or e["class_id"] in cls_ids]
        tables["sessions"] = [s for s in tables["sessions"] if s["class_id"] in cls_ids]
        tables["records"] = [r for r in tables["records"] if r["class_id"] in cls_ids or r["student_id"] in stu_ids]
        tables["correction_requests"] = [cr for cr in tables["correction_requests"] if cr["class_id"] in cls_ids]
        tables["leave_applications"] = [la for la in tables["leave_applications"] if la["student_id"] in stu_ids]
        tables["extra_classes"] = [ec for ec in tables["extra_classes"] if ec["class_id"] in cls_ids]
        tables["substitutions"] = [sub for sub in tables["substitutions"] if sub["class_id"] in cls_ids]
        tables["lecture_overrides"] = [lo for lo in tables["lecture_overrides"] if lo["class_id"] in cls_ids]
        return {"exported_at": now_iso(), "department_scope": dept, "tables": tables}

    return {"exported_at": now_iso(), "tables": tables}
