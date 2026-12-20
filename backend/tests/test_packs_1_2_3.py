"""End-to-end tests for multi-tenant login hardening, School pack, and College pack."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _superadmin() -> TestClient:
    c = TestClient(app)
    r = c.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    )
    assert r.status_code == 200, r.text
    return c


def _create_inst(sa: TestClient, name: str, code: str, inst_type: str, admin_email: str, admin_pw: str) -> TestClient:
    r = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": name,
            "code": code,
            "institution_type": inst_type,
            "admin_name": f"{name} Admin",
            "admin_email": admin_email,
            "admin_password": admin_pw,
        },
    )
    assert r.status_code == 200, r.text
    c = TestClient(app)
    lr = c.post(
        "/api/auth/login",
        json={"identifier": admin_email, "password": admin_pw, "role": "ADMIN", "institution_code": code},
    )
    assert lr.status_code == 200, lr.text
    return c


def test_ambiguous_login_blocked_and_data_isolated(server):
    sa = _superadmin()
    sch = _create_inst(sa, "Iso School", "ISOS", "SCHOOL", "admin@isos.edu", "pass-isos-1")
    col = _create_inst(sa, "Iso College", "ISOC", "COLLEGE", "admin@isoc.edu", "pass-isoc-1")

    sch_dept = sch.get("/api/state").json()["departments"][0]["id"]
    col_dept = col.get("/api/state").json()["departments"][0]["id"]

    r1 = sch.post("/api/students", json={
        "name": "School Student", "roll_number": "1", "enrollment_number": "DUP001",
        "department_id": sch_dept, "semester": 8, "division": "A", "email": "s1@isos.edu",
    })
    assert r1.status_code == 200, r1.text
    pw1 = r1.json()["temp_password"]

    r2 = col.post("/api/students", json={
        "name": "College Student", "roll_number": "1", "enrollment_number": "DUP001",
        "department_id": col_dept, "semester": 3, "division": "A", "email": "s1@isoc.edu",
    })
    assert r2.status_code == 200, r2.text
    pw2 = r2.json()["temp_password"]

    # Ambiguous login WITHOUT institution code must be rejected (400), never leak cross-tenant
    anon = TestClient(app)
    amb = anon.post("/api/auth/login", json={"identifier": "DUP001", "password": pw1, "role": "STUDENT"})
    assert amb.status_code == 400, amb.text
    assert "Institution Code" in amb.json()["detail"]

    # With institution code each student enters strictly their own tenant
    l1 = anon.post("/api/auth/login", json={"identifier": "DUP001", "password": pw1, "role": "STUDENT", "institution_code": "ISOS"})
    assert l1.status_code == 200, l1.text
    assert l1.json()["institution"]["code"] == "ISOS"

    anon2 = TestClient(app)
    l2 = anon2.post("/api/auth/login", json={"identifier": "DUP001", "password": pw2, "role": "STUDENT", "institution_code": "ISOC"})
    assert l2.status_code == 200, l2.text
    assert l2.json()["institution"]["code"] == "ISOC"

    # Admin isolation: Iso School cannot see College Student
    sch_names = {s["name"] for s in sch.get("/api/state").json()["students"]}
    assert "School Student" in sch_names
    assert "College Student" not in sch_names


def test_school_pack_homeroom_and_diary(server):
    sa = _superadmin()
    sch = _create_inst(sa, "Diary School", "DSCH", "SCHOOL", "admin@dsch.edu", "pass-dsch-1")
    col = _create_inst(sa, "Diary Block College", "DCOL", "COLLEGE", "admin@dcol.edu", "pass-dcol-1")

    dept = sch.get("/api/state").json()["departments"][0]["id"]
    sr = sch.post("/api/students", json={
        "name": "Aanya", "roll_number": "1", "enrollment_number": "DSCH01",
        "department_id": dept, "semester": 8, "division": "A", "email": "aanya@dsch.edu",
    })
    assert sr.status_code == 200, sr.text
    stu_id = sr.json()["student"]["id"]

    # School homeroom roll-call marks absent and creates parent alert
    mr = sch.post("/api/school/homeroom/mark", json={
        "semester": 8, "division": "A", "notify_parents": True,
        "marks": [{"student_id": stu_id, "status": "ABSENT"}],
    })
    assert mr.status_code == 200, mr.text
    assert mr.json()["marked"] == 1
    assert mr.json()["parent_alerts"] == 1

    # Diary entry create + list
    dr = sch.post("/api/school/diary", json={
        "semester": 8, "division": "A", "entry_type": "HOMEWORK",
        "title": "Math Worksheet 4", "content": "Complete exercises 1-10.",
    })
    assert dr.status_code == 200, dr.text
    dl = sch.get("/api/school/diary")
    assert dl.status_code == 200
    assert any(e["title"] == "Math Worksheet 4" for e in dl.json()["entries"])

    # College mode is blocked from School-only endpoints
    assert col.get("/api/school/diary").status_code == 403
    assert col.post("/api/school/homeroom/mark", json={
        "semester": 8, "division": "A", "marks": [{"student_id": stu_id, "status": "PRESENT"}],
    }).status_code == 403


def test_college_pack_od_chain_and_credits(server):
    sa = _superadmin()
    col = _create_inst(sa, "OD College", "ODCL", "COLLEGE", "admin@odcl.edu", "pass-odcl-1")
    sch = _create_inst(sa, "OD Block School", "ODSC", "SCHOOL", "admin@odsc.edu", "pass-odsc-1")

    dept = col.get("/api/state").json()["departments"][0]["id"]
    sr = col.post("/api/students", json={
        "name": "Rohan", "roll_number": "10", "enrollment_number": "ODCL01",
        "department_id": dept, "semester": 5, "division": "A", "email": "rohan@odcl.edu",
    })
    assert sr.status_code == 200, sr.text
    stu_pw = sr.json()["temp_password"]

    fr = col.post("/api/faculty", json={
        "name": "Dr. Mehta", "employee_id": "ODEMP1", "department_id": dept, "email": "mehta@odcl.edu",
    })
    assert fr.status_code == 200, fr.text
    fac_pw = fr.json()["temp_password"]

    stu = TestClient(app)
    assert stu.post("/api/auth/login", json={"identifier": "ODCL01", "password": stu_pw, "role": "STUDENT", "institution_code": "ODCL"}).status_code == 200
    assert stu.post("/api/auth/change-password", json={"current_password": stu_pw, "new_password": "StudentNewPass1!"}).status_code == 200
    fac = TestClient(app)
    assert fac.post("/api/auth/login", json={"identifier": "ODEMP1", "password": fac_pw, "role": "FACULTY", "institution_code": "ODCL"}).status_code == 200
    assert fac.post("/api/auth/change-password", json={"current_password": fac_pw, "new_password": "FacultyNewPass1!"}).status_code == 200

    # Student submits OD request
    od = stu.post("/api/college/od-requests", json={
        "title": "Smart India Hackathon", "category": "HACKATHON",
        "start_date": "2026-12-21", "end_date": "2026-12-22",
        "reason": "Representing college in national finals.",
    })
    assert od.status_code == 200, od.text
    oid = od.json()["id"]
    assert od.json()["status"] == "SUBMITTED"

    # Step 1: Faculty approves -> FACULTY_APPROVED
    s1 = fac.post(f"/api/college/od-requests/{oid}/advance", json={"action": "APPROVE"})
    assert s1.status_code == 200, s1.text
    assert s1.json()["status"] == "FACULTY_APPROVED"

    # Faculty cannot approve Step 2 (HOD/Admin required)
    s2_bad = fac.post(f"/api/college/od-requests/{oid}/advance", json={"action": "APPROVE"})
    assert s2_bad.status_code == 403

    # Step 2: Admin/HOD approves -> HOD_APPROVED
    s2 = col.post(f"/api/college/od-requests/{oid}/advance", json={"action": "APPROVE"})
    assert s2.status_code == 200, s2.text
    assert s2.json()["status"] == "HOD_APPROVED"

    # Step 3: Dean/Admin approves -> APPROVED
    s3 = col.post(f"/api/college/od-requests/{oid}/advance", json={"action": "APPROVE"})
    assert s3.status_code == 200, s3.text
    assert s3.json()["status"] == "APPROVED"

    # Credits summary works in College mode and is blocked in School mode
    assert stu.get("/api/college/credits-summary").status_code == 200
    assert sch.get("/api/college/credits-summary").status_code == 403
    assert sch.get("/api/college/od-requests").status_code == 403


def test_shared_institution_join_code_for_student_and_faculty(server):
    sa = _superadmin()
    target = _create_inst(sa, "Common Join School", "CJS1", "SCHOOL", "admin@cjs1.edu", "pass-cjs1-1")
    other = _create_inst(sa, "Other School", "OTH1", "SCHOOL", "admin@oth1.edu", "pass-oth1-1")

    dept = other.get("/api/state").json()["departments"][0]["id"]
    sr = other.post("/api/students", json={
        "name": "Join Stu", "roll_number": "1", "enrollment_number": "OTHSTU1",
        "department_id": dept, "semester": 6, "division": "A", "email": "jstu@oth1.edu",
    })
    assert sr.status_code == 200, sr.text
    stu_pw = sr.json()["temp_password"]

    fr = other.post("/api/faculty", json={
        "name": "Join Fac", "employee_id": "OTHFAC1", "department_id": dept, "email": "jfac@oth1.edu",
    })
    assert fr.status_code == 200, fr.text
    fac_pw = fr.json()["temp_password"]

    stu = TestClient(app)
    assert stu.post("/api/auth/login", json={"identifier": "OTHSTU1", "password": stu_pw, "role": "STUDENT", "institution_code": "OTH1"}).status_code == 200
    assert stu.post("/api/auth/change-password", json={"current_password": stu_pw, "new_password": "StudentJoinPass1!"}).status_code == 200

    fac = TestClient(app)
    assert fac.post("/api/auth/login", json={"identifier": "OTHFAC1", "password": fac_pw, "role": "FACULTY", "institution_code": "OTH1"}).status_code == 200
    assert fac.post("/api/auth/change-password", json={"current_password": fac_pw, "new_password": "FacultyJoinPass1!"}).status_code == 200

    # Non-admins cannot generate join code
    assert stu.post("/api/join-code").status_code == 403
    assert fac.post("/api/join-code").status_code == 403

    # Admin generates single shared join code
    gen = target.post("/api/join-code")
    assert gen.status_code == 200, gen.text
    code = gen.json()["join_code"]["code"]
    assert code.startswith("JOIN-")

    # Both student and faculty join the same institution with their original roles preserved
    js = stu.post("/api/auth/accept-invite", json={"code": code})
    assert js.status_code == 200, js.text
    s_mem = next(m for m in js.json()["memberships"] if m["institution_id"] == js.json()["joined_institution_id"])
    assert s_mem["role"] == "STUDENT"

    jf = fac.post("/api/auth/accept-invite", json={"code": code})
    assert jf.status_code == 200, jf.text
    f_mem = next(m for m in jf.json()["memberships"] if m["institution_id"] == jf.json()["joined_institution_id"])
    assert f_mem["role"] == "FACULTY"

    cur = target.get("/api/join-code")
    assert cur.status_code == 200
    assert cur.json()["join_code"]["code"] == code
    assert cur.json()["join_code"]["uses_count"] == 2

