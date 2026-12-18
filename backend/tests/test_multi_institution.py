"""Cross-institution isolation, hardening, and 3-institution E2E tests."""
from __future__ import annotations

import json
import numpy as np
from fastapi.testclient import TestClient

from app.db import connect
from app.face import find_duplicate
from app.main import app
from conftest import login


def _login_with_code(identifier: str, password: str, role: str | None = None, code: str | None = None) -> TestClient:
    c = TestClient(app)
    r = c.post(
        "/api/auth/login",
        json={"identifier": identifier, "password": password, "role": role, "institution_code": code},
    )
    assert r.status_code == 200, r.text
    return c


def test_super_admin_lifecycle_and_cross_institution_isolation(server):
    sa = _login_with_code("superadmin@attendpulse.io", "superadmin2026", "ADMIN")
    ov = sa.get("/api/super-admin/overview")
    assert ov.status_code == 200, ov.text
    data = ov.json()
    assert any(inst["id"] == "inst-default" for inst in data["institutions"])

    default_admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    assert default_admin.get("/api/super-admin/overview").status_code == 403

    created = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Greenwood High School",
            "code": "GREENWOOD",
            "institution_type": "SCHOOL",
            "plan": "PROFESSIONAL",
            "address": "42 Oak Lane",
            "admin_name": "Principal Meera",
            "admin_email": "principal@greenwood.edu",
            "admin_password": "school-password-1",
        },
    )
    assert created.status_code == 200, created.text
    inst2_id = created.json()["institution"]["id"]
    assert created.json()["institution"]["institution_type"] == "SCHOOL"

    gw_admin = _login_with_code("principal@greenwood.edu", "school-password-1", "ADMIN", "GREENWOOD")
    gw_state = gw_admin.get("/api/state")
    assert gw_state.status_code == 200, gw_state.text
    gw_payload = gw_state.json()
    assert gw_payload["institution"]["id"] == inst2_id
    assert gw_payload["institution"]["institution_type"] == "SCHOOL"
    assert gw_payload["students"] == []
    assert gw_payload["classes"] == []
    assert gw_payload["records"] == []

    s_res = gw_admin.post(
        "/api/students",
        json={"name": "Anya Verma", "roll_number": "101", "semester": 8, "division": "A"},
    )
    assert s_res.status_code == 200, s_res.text
    gw_student_id = s_res.json()["student"]["id"]

    def_state = default_admin.get("/api/state").json()
    assert all(s["id"] != gw_student_id for s in def_state["students"])
    assert default_admin.post(f"/api/students/{gw_student_id}/reset-password").status_code in (403, 404)

    def_class_id = def_state["classes"][0]["id"]
    assert gw_admin.post(
        "/api/roll-call",
        json={"class_id": def_class_id, "date": "2026-12-18", "topic": "Test", "roster": []},
    ).status_code in (403, 404)

    assert gw_admin.get("/api/terms").json() == []
    assert gw_admin.get("/api/admin/missed-sessions?from_date=2026-12-01&to_date=2026-12-18").json()["items"] == []

    with connect() as conn:
        row_fp = conn.execute(
            """SELECT f.student_id, f.descriptors FROM face_profiles f
               JOIN students s ON s.id = f.student_id
               WHERE s.institution_id = 'inst-default' LIMIT 1"""
        ).fetchone()
        if row_fp is not None:
            samples = np.asarray(json.loads(row_fp["descriptors"]), dtype=np.float32)
            assert find_duplicate(conn, gw_student_id, samples) is None

    susp = sa.patch(f"/api/super-admin/institutions/{inst2_id}", json={"status": "SUSPENDED"})
    assert susp.status_code == 200, susp.text
    assert gw_admin.get("/api/state").status_code == 401

    r_blocked = TestClient(app).post(
        "/api/auth/login",
        json={"identifier": "principal@greenwood.edu", "password": "school-password-1", "role": "ADMIN"},
    )
    assert r_blocked.status_code == 403

    react = sa.patch(f"/api/super-admin/institutions/{inst2_id}", json={"status": "ACTIVE"})
    assert react.status_code == 200
    gw_admin = _login_with_code("principal@greenwood.edu", "school-password-1", "ADMIN", "GREENWOOD")
    assert gw_admin.get("/api/state").status_code == 200


def test_three_institutions_e2e_hardening(server):
    sa = _login_with_code("superadmin@attendpulse.io", "superadmin2026", "ADMIN")

    # Create School A (Grade-based), College B (Semester-based), College C (to be suspended)
    a_res = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "School A",
            "code": "SCHOOLA",
            "institution_type": "SCHOOL",
            "plan": "PROFESSIONAL",
            "primary_color": "#16a34a",
            "admin_name": "Admin A",
            "admin_email": "admin@schoola.edu",
            "admin_password": "password-a1",
        },
    )
    assert a_res.status_code == 200, a_res.text
    a_id = a_res.json()["institution"]["id"]

    b_res = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "College B",
            "code": "COLLEGEB",
            "institution_type": "COLLEGE",
            "plan": "ENTERPRISE",
            "primary_color": "#9333ea",
            "admin_name": "Admin B",
            "admin_email": "admin@collegeb.edu",
            "admin_password": "password-b1",
        },
    )
    assert b_res.status_code == 200, b_res.text
    b_id = b_res.json()["institution"]["id"]

    c_res = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "College C",
            "code": "COLLEGEC",
            "institution_type": "COLLEGE",
            "plan": "STARTER",
            "admin_name": "Admin C",
            "admin_email": "admin@collegec.edu",
            "admin_password": "password-c1",
        },
    )
    assert c_res.status_code == 200, c_res.text
    c_id = c_res.json()["institution"]["id"]

    admin_a = _login_with_code("admin@schoola.edu", "password-a1", "ADMIN", "SCHOOLA")
    admin_b = _login_with_code("admin@collegeb.edu", "password-b1", "ADMIN", "COLLEGEB")
    admin_c = _login_with_code("admin@collegec.edu", "password-c1", "ADMIN", "COLLEGEC")

    # Institution-specific attendance thresholds (School A = 85%, College B = 70%)
    assert admin_a.put("/api/settings", json={"min_attendance_threshold": 0.85}).status_code == 200
    assert admin_b.put("/api/settings", json={"min_attendance_threshold": 0.70}).status_code == 200
    assert admin_a.get("/api/state").json()["settings"]["min_attendance_threshold"] == 0.85
    assert admin_b.get("/api/state").json()["settings"]["min_attendance_threshold"] == 0.70

    # Identical subject codes, employee IDs, roll numbers, and enrollment numbers across School A & College B
    sub_a_res = admin_a.post("/api/subjects", json={"name": "Mathematics", "code": "MATH-101", "credits": 4, "department_id": "dept-a", "semester": 8})
    assert sub_a_res.status_code == 200, sub_a_res.text
    sub_a = sub_a_res.json()
    sub_b_res = admin_b.post("/api/subjects", json={"name": "Engineering Math", "code": "MATH-101", "credits": 4, "department_id": "dept-b", "semester": 3})
    assert sub_b_res.status_code == 200, sub_b_res.text
    sub_b = sub_b_res.json()

    fac_a = admin_a.post(
        "/api/faculty",
        json={"name": "Teacher A", "email": "teacher.a@schoola.edu", "employee_id": "EMP-900", "department_id": "dept-a", "designation": "Teacher"},
    )
    assert fac_a.status_code == 200, fac_a.text
    fac_b = admin_b.post(
        "/api/faculty",
        json={"name": "Prof B", "email": "prof.b@collegeb.edu", "employee_id": "EMP-900", "department_id": "dept-b", "designation": "Professor"},
    )
    assert fac_b.status_code == 200, fac_b.text

    cls_a = admin_a.post(
        "/api/classes",
        json={
            "subject_id": sub_a["id"],
            "faculty_id": fac_a.json()["faculty"]["id"],
            "semester": 8,
            "division": "A",
            "room": "101",
            "schedule_time": "09:00",
            "day_of_week": "MON",
        },
    ).json()
    cls_a2 = admin_a.post(
        "/api/classes",
        json={
            "subject_id": sub_a["id"],
            "faculty_id": fac_a.json()["faculty"]["id"],
            "semester": 8,
            "division": "B",
            "room": "102",
            "schedule_time": "10:00",
            "day_of_week": "MON",
        },
    ).json()
    cls_b = admin_b.post(
        "/api/classes",
        json={
            "subject_id": sub_b["id"],
            "faculty_id": fac_b.json()["faculty"]["id"],
            "semester": 3,
            "division": "A",
            "room": "201",
            "schedule_time": "09:00",
            "day_of_week": "MON",
        },
    ).json()

    stu_a = admin_a.post(
        "/api/students",
        json={"name": "Student A", "roll_number": "01", "enrollment_number": "REG-001", "semester": 8, "division": "A"},
    )
    assert stu_a.status_code == 200, stu_a.text
    stu_b = admin_b.post(
        "/api/students",
        json={"name": "Student B", "roll_number": "01", "enrollment_number": "REG-001", "semester": 3, "division": "A"},
    )
    assert stu_b.status_code == 200, stu_b.text
    stu_c = admin_c.post(
        "/api/students",
        json={"name": "Student C", "roll_number": "01", "enrollment_number": "REG-001", "semester": 1, "division": "A"},
    )
    assert stu_c.status_code == 200, stu_c.text

    # Syllabus upload isolated per institution
    syl_a = admin_a.post("/api/subjects/syllabus", json={"rows": [{"subject_code": "MATH-101", "syllabus": "Grade 8 Algebra"}]})
    assert syl_a.status_code == 200, syl_a.text
    b_subjects = admin_b.get("/api/state").json()["subjects"]
    assert b_subjects[0].get("syllabus") is None

    # Temporary transfer in School A
    tr_a = admin_a.post(
        f"/api/students/{stu_a.json()['student']['id']}/transfer",
        json={"from_class_id": cls_a["id"], "to_class_id": cls_a2["id"], "effective_date": "2026-12-18"},
    )
    assert tr_a.status_code == 200, tr_a.text

    # Simultaneous attendance sessions across School A and College B
    fa_client = _login_with_code("EMP-900", fac_a.json()["temp_password"], "FACULTY", "SCHOOLA")
    fb_client = _login_with_code("EMP-900", fac_b.json()["temp_password"], "FACULTY", "COLLEGEB")

    s_a = fa_client.post("/api/sessions", json={"class_id": cls_a2["id"], "topic": "Linear Equations", "mode": "QR"})
    s_b = fb_client.post("/api/sessions", json={"class_id": cls_b["id"], "topic": "Laplace", "mode": "QR"})
    assert s_a.status_code == 200, s_a.text
    assert s_b.status_code == 200, s_b.text
    assert s_a.json()["status"] == "ACTIVE"
    assert s_b.json()["status"] == "ACTIVE"

    # Close both sessions
    assert fa_client.post(f"/api/sessions/{s_a.json()['id']}/close").status_code == 200
    assert fb_client.post(f"/api/sessions/{s_b.json()['id']}/close").status_code == 200

    # Backup export is isolated & includes institution-specific threshold
    bkp_a = admin_a.get("/api/admin/backup").json()
    assert bkp_a["tables"]["settings"][0]["value"] == "0.85"
    assert all(s["institution_id"] == a_id for s in bkp_a["tables"]["students"])
    bkp_b = admin_b.get("/api/admin/backup").json()
    assert bkp_b["tables"]["settings"][0]["value"] == "0.7"
    assert all(s["institution_id"] == b_id for s in bkp_b["tables"]["students"])

    # Parent link works for School A and is blocked when College C is suspended
    sa_student = _login_with_code("REG-001", stu_a.json()["temp_password"], "STUDENT", "SCHOOLA")
    p_a_res = sa_student.post(f"/api/students/{stu_a.json()['student']['id']}/parent-link", json={"label": "Parent A"})
    assert p_a_res.status_code == 200, p_a_res.text
    p_a = p_a_res.json()
    p_sum_a = TestClient(app).get("/api/parent/summary", params={"token": p_a["token"]})
    assert p_sum_a.status_code == 200
    assert p_sum_a.json()["institution"]["institution_type"] == "SCHOOL"
    assert p_sum_a.json()["overall"]["threshold_pct"] == 85

    sc_student = _login_with_code("REG-001", stu_c.json()["temp_password"], "STUDENT", "COLLEGEC")
    p_c_res = sc_student.post(f"/api/students/{stu_c.json()['student']['id']}/parent-link", json={"label": "Parent C"})
    assert p_c_res.status_code == 200, p_c_res.text
    p_c = p_c_res.json()
    assert sa.patch(f"/api/super-admin/institutions/{c_id}", json={"status": "SUSPENDED"}).status_code == 200
    assert admin_c.get("/api/state").status_code == 401
    assert sc_student.get("/api/state").status_code == 401
    assert TestClient(app).get("/api/parent/summary", params={"token": p_c["token"]}).status_code == 403
