"""One call that returns everything the signed-in user is allowed to see."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import APIRouter, Depends

from ..db import now_iso, rows, transaction, use_postgres
from ..deps import Actor, current_actor, has_permission
from ..services import all_rows, bools, get_institution_policy, get_institution_threshold, session_out, student_out

router = APIRouter(prefix="/api", tags=["state"])

USER_COLS = "id, name, email, role, avatar, created_at"


def _faces(conn, student_ids: list[str] | None) -> dict[str, dict]:
    # Only the count is needed. Keep biometric vectors out of state queries.
    expr = "json_array_length(CAST(descriptors AS json))" if use_postgres() else "json_array_length(descriptors)"
    query = f"SELECT student_id, enrolled_at, photo_url, {expr} AS sample_count FROM face_profiles"
    if student_ids is None:
        data = rows(conn.execute(query).fetchall())
        return {f["student_id"]: f for f in data}
    if not student_ids:
        return {}
    placeholders = ", ".join("?" for _ in student_ids)
    sql = query + f" WHERE student_id IN ({placeholders})"
    data = rows(conn.execute(sql, tuple(student_ids)).fetchall())
    return {f["student_id"]: f for f in data}


def _run_queries(tasks: dict[str, Any]) -> dict[str, Any]:
    """Run read-only query callables concurrently over pooled Postgres connections, or sequentially on SQLite."""
    if not use_postgres():
        with transaction(write=False) as conn:
            return {k: fn(conn) for k, fn in tasks.items()}

    def _exec(fn):
        with transaction(write=False) as conn:
            return fn(conn)

    with ThreadPoolExecutor(max_workers=min(6, len(tasks))) as pool:
        futures = {k: pool.submit(_exec, fn) for k, fn in tasks.items()}
        return {k: f.result() for k, f in futures.items()}


@router.get("/state")
def get_state(actor: Actor = Depends(current_actor)):
    inst = actor.institution_id
    tasks: dict[str, Any] = {
        "departments": lambda c: all_rows(c, "SELECT * FROM departments WHERE institution_id = ? ORDER BY name", (inst,)),
        "subjects": lambda c: all_rows(c, "SELECT * FROM subjects WHERE institution_id = ? ORDER BY code", (inst,)),
        "faculty": lambda c: all_rows(c, "SELECT * FROM faculty WHERE institution_id = ? ORDER BY name", (inst,)),
        "classes": lambda c: all_rows(c, "SELECT * FROM classes WHERE institution_id = ?", (inst,)),
        "academic_events": lambda c: bools(all_rows(c, "SELECT * FROM academic_events WHERE institution_id = ? ORDER BY start_date", (inst,)), "affects_attendance"),
        "academic_terms": lambda c: all_rows(c, "SELECT * FROM academic_terms WHERE institution_id = ? ORDER BY start_date DESC, created_at DESC", (inst,)),
        "extra_classes": lambda c: bools(all_rows(c, "SELECT * FROM extra_classes WHERE institution_id = ? ORDER BY date", (inst,)), "is_conducted"),
        "substitutions": lambda c: all_rows(c, "SELECT * FROM substitutions WHERE institution_id = ? ORDER BY date DESC, created_at DESC", (inst,)),
        "announcements": lambda c: all_rows(c, "SELECT * FROM announcements WHERE institution_id = ? ORDER BY date DESC, id DESC", (inst,)),
        "min_threshold": lambda c: get_institution_threshold(c, inst),
        "attendance_policy": lambda c: get_institution_policy(c, inst),
    }

    if actor.is_admin or actor.is_super_admin:
        can_stu = has_permission(actor, "students.view")
        can_fac = has_permission(actor, "faculty.view")
        can_cls = has_permission(actor, "classes.view")
        can_rep = has_permission(actor, "reports.view")
        can_users = has_permission(actor, "roles.manage") or can_stu or can_fac
        if not can_fac:
            tasks["faculty"] = lambda c: []
        if not can_cls:
            tasks["departments"] = lambda c: []
            tasks["subjects"] = lambda c: []
            tasks["classes"] = lambda c: []
            tasks["extra_classes"] = lambda c: []
            tasks["substitutions"] = lambda c: []
        tasks.update({
            "users": (lambda c: all_rows(c, f"SELECT {USER_COLS} FROM users WHERE institution_id = ? ORDER BY role, name", (inst,))) if can_users else (lambda c: []),
            "students_raw": (lambda c: all_rows(c, "SELECT * FROM students WHERE institution_id = ? ORDER BY semester, division, roll_number", (inst,))) if can_stu else (lambda c: []),
            "faces": (lambda c: _faces(c, None)) if can_stu else (lambda c: {}),
            "enrollments": (lambda c: all_rows(c, "SELECT * FROM enrollments WHERE institution_id = ?", (inst,))) if can_stu else (lambda c: []),
            "enrollment_suspensions": (lambda c: all_rows(c, "SELECT * FROM enrollment_suspensions WHERE institution_id = ?", (inst,))) if can_stu else (lambda c: []),
            "enrollment_periods": (lambda c: all_rows(c, "SELECT * FROM enrollment_periods WHERE institution_id = ?", (inst,))) if can_stu else (lambda c: []),
            "sessions": (lambda c: [session_out(s) for s in all_rows(c, "SELECT * FROM sessions WHERE institution_id = ? ORDER BY start_time DESC", (inst,))]) if can_rep else (lambda c: []),
            "records": (lambda c: all_rows(c, "SELECT * FROM records WHERE institution_id = ?", (inst,))) if can_rep else (lambda c: []),
            "correction_requests": (lambda c: all_rows(c, "SELECT * FROM correction_requests WHERE institution_id = ? ORDER BY created_at DESC", (inst,))) if can_rep else (lambda c: []),
            "leave_applications": (lambda c: all_rows(c, "SELECT * FROM leave_applications WHERE institution_id = ? ORDER BY applied_at DESC", (inst,))) if can_rep else (lambda c: []),
            "lecture_overrides": (lambda c: all_rows(c, "SELECT * FROM lecture_overrides WHERE institution_id = ? ORDER BY original_date DESC, created_at DESC", (inst,))) if can_cls else (lambda c: []),
        })
        res = _run_queries(tasks)
        if actor.is_admin and actor.department_id:
            dept = actor.department_id
            res["departments"] = [d for d in res["departments"] if d["id"] == dept]
            res["subjects"] = [s for s in res["subjects"] if s.get("department_id") == dept]
            dept_sub_ids = {s["id"] for s in res["subjects"]}
            res["faculty"] = [f for f in res["faculty"] if f.get("department_id") == dept]
            res["classes"] = [c for c in res["classes"] if c["subject_id"] in dept_sub_ids]
            dept_cls_ids = {c["id"] for c in res["classes"]}
            res["students_raw"] = [s for s in res["students_raw"] if s.get("department_id") == dept]
            dept_stu_ids = {s["id"] for s in res["students_raw"]}
            res["enrollments"] = [e for e in res["enrollments"] if e["student_id"] in dept_stu_ids or e["class_id"] in dept_cls_ids]
            res["sessions"] = [s for s in res["sessions"] if s["class_id"] in dept_cls_ids]
            res["records"] = [r for r in res["records"] if r["class_id"] in dept_cls_ids or r["student_id"] in dept_stu_ids]
            res["correction_requests"] = [cr for cr in res["correction_requests"] if cr["class_id"] in dept_cls_ids]
            res["leave_applications"] = [la for la in res["leave_applications"] if la["student_id"] in dept_stu_ids]
        students = [student_out(s, res["faces"].get(s["id"]), include_face_detail=True) for s in res["students_raw"]]
    elif actor.role == "FACULTY":
        fid = actor.faculty["id"]
        today = now_iso()[:10]
        own_classes = "SELECT id FROM classes WHERE faculty_id = ?"
        sub_classes = "SELECT class_id FROM substitutions WHERE substitute_faculty_id = ? AND date = ?"
        my_classes = f"{own_classes} UNION {sub_classes}"
        my_students = (
            f"SELECT student_id FROM enrollments WHERE class_id IN ({my_classes}) "
            f"UNION SELECT student_id FROM enrollment_periods WHERE class_id IN ({my_classes})"
        )
        fparams = (fid, fid, today)
        sp_params = (fid, fid, today, fid, fid, today)
        tasks.update({
            "students_raw": lambda c: all_rows(
                c, f"SELECT * FROM students WHERE id IN ({my_students}) ORDER BY semester, division, roll_number", sp_params
            ),
            "enrollments": lambda c: all_rows(c, f"SELECT * FROM enrollments WHERE class_id IN ({my_classes})", fparams),
            "enrollment_suspensions": lambda c: all_rows(c, f"SELECT * FROM enrollment_suspensions WHERE class_id IN ({my_classes})", fparams),
            "enrollment_periods": lambda c: all_rows(c, f"SELECT * FROM enrollment_periods WHERE class_id IN ({my_classes})", fparams),
            "sessions": lambda c: [session_out(s) for s in all_rows(
                c,
                f"""SELECT * FROM sessions
                    WHERE class_id IN ({own_classes})
                       OR (class_id IN ({sub_classes}) AND substr(start_time, 1, 10) = ?)
                    ORDER BY start_time DESC""",
                (fid, fid, today, today),
            )],
            "records": lambda c: all_rows(
                c,
                f"""SELECT * FROM records
                    WHERE class_id IN ({own_classes})
                       OR session_id IN (
                           SELECT id FROM sessions WHERE class_id IN ({sub_classes}) AND substr(start_time, 1, 10) = ?
                       )""",
                (fid, fid, today, today),
            ),
            "correction_requests": lambda c: all_rows(
                c, f"SELECT * FROM correction_requests WHERE class_id IN ({own_classes}) ORDER BY created_at DESC", (fid,)),
            "leave_applications": lambda c: all_rows(
                c, f"SELECT * FROM leave_applications WHERE student_id IN ({my_students}) ORDER BY applied_at DESC", sp_params),
            "lecture_overrides": lambda c: all_rows(
                c, f"SELECT * FROM lecture_overrides WHERE class_id IN ({my_classes}) ORDER BY original_date DESC, created_at DESC", fparams),
        })
        res = _run_queries(tasks)
        with transaction(write=False) as conn:
            faces = _faces(conn, [s["id"] for s in res["students_raw"]])
        res["users"] = [actor.user]
        students = [student_out(s, faces.get(s["id"]), include_face_detail=True) for s in res["students_raw"]]
    else:  # STUDENT: only their own data
        sid = actor.student["id"]
        my_classes = (
            "SELECT class_id FROM enrollments WHERE student_id = ? "
            "UNION SELECT class_id FROM enrollment_periods WHERE student_id = ?"
        )
        tasks.update({
            "faces": lambda c: _faces(c, [sid]),
            "enrollments": lambda c: all_rows(c, "SELECT * FROM enrollments WHERE student_id = ?", (sid,)),
            "enrollment_suspensions": lambda c: all_rows(c, "SELECT * FROM enrollment_suspensions WHERE student_id = ?", (sid,)),
            "enrollment_periods": lambda c: all_rows(c, "SELECT * FROM enrollment_periods WHERE student_id = ?", (sid,)),
            "sessions": lambda c: [session_out(s) for s in all_rows(
                c, f"SELECT * FROM sessions WHERE class_id IN ({my_classes}) ORDER BY start_time DESC", (sid, sid))],
            "records": lambda c: all_rows(c, "SELECT * FROM records WHERE student_id = ?", (sid,)),
            "correction_requests": lambda c: all_rows(
                c, "SELECT * FROM correction_requests WHERE student_id = ? ORDER BY created_at DESC", (sid,)),
            "leave_applications": lambda c: all_rows(
                c, "SELECT * FROM leave_applications WHERE student_id = ? ORDER BY applied_at DESC", (sid,)),
            "notifications": lambda c: all_rows(
                c,
                """SELECT id, subject, body, channel, created_at
                   FROM notifications
                   WHERE student_id = ?
                     AND channel IN ('EARLY_WARNING', 'DOCUMENT_REMINDER', 'EMAIL', 'SMS', 'WHATSAPP', 'IN_APP')
                   ORDER BY created_at DESC LIMIT 10""",
                (sid,),
            ),
            "lecture_overrides": lambda c: all_rows(
                c, f"SELECT * FROM lecture_overrides WHERE class_id IN ({my_classes}) ORDER BY original_date DESC, created_at DESC", (sid, sid)),
        })
        res = _run_queries(tasks)
        res["users"] = [actor.user]
        students = [student_out(actor.student, res["faces"].get(sid), include_face_detail=True)]

    # lecture_at = when the lecture took place (marked_at is when the mark was made).
    started = {sess["id"]: sess["start_time"] for sess in res["sessions"]}
    for r in res["records"]:
        r.pop("marked_by", None)
        r["lecture_at"] = started.get(r["session_id"], r["marked_at"])
    res["records"].sort(key=lambda r: r["lecture_at"], reverse=True)
    return {
        "me": {
            "user": actor.user,
            "student_id": actor.student["id"] if actor.student else None,
            "faculty_id": actor.faculty["id"] if actor.faculty else None,
            "institution": actor.institution,
            "custom_role": actor.custom_role,
            "department_id": actor.department_id,
            "permissions": sorted(actor.permissions),
            "memberships": actor.memberships,
        },
        "institution": actor.institution,
        "departments": res["departments"],
        "subjects": res["subjects"],
        "faculty": res["faculty"],
        "classes": res["classes"],
        "academic_events": res["academic_events"],
        "academic_terms": res["academic_terms"],
        "lecture_overrides": res.get("lecture_overrides", []),
        "extra_classes": res["extra_classes"],
        "substitutions": res["substitutions"],
        "announcements": res["announcements"],
        "settings": {"min_attendance_threshold": res["min_threshold"]},
        "attendance_policy": res["attendance_policy"],
        "users": res["users"],
        "students": students,
        "enrollments": res["enrollments"],
        "enrollment_suspensions": res.get("enrollment_suspensions", []),
        "enrollment_periods": res.get("enrollment_periods", []),
        "sessions": res["sessions"],
        "records": res["records"],
        "correction_requests": res["correction_requests"],
        "leave_applications": res["leave_applications"],
        "notifications": res.get("notifications", []),
    }
