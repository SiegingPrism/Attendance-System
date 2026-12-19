"""Phase 9.2 tests: Class Teacher & Academic Coordinator cohort assignments."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_2_cohort_assignments_crud_and_isolation(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    # Create two isolated institutions
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "School One", "code": "SCHONE", "institution_type": "SCHOOL", "admin_name": "Admin One", "admin_email": "admin@schone.edu", "admin_password": "password-one-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "School Two", "code": "SCHTWO", "institution_type": "SCHOOL", "admin_name": "Admin Two", "admin_email": "admin@schtwo.edu", "admin_password": "password-two-1"},
    ).status_code == 200

    a1 = TestClient(app)
    assert a1.post("/api/auth/login", json={"identifier": "admin@schone.edu", "password": "password-one-1", "role": "ADMIN", "institution_code": "SCHONE"}).status_code == 200
    a2 = TestClient(app)
    assert a2.post("/api/auth/login", json={"identifier": "admin@schtwo.edu", "password": "password-two-1", "role": "ADMIN", "institution_code": "SCHTWO"}).status_code == 200

    d1 = a1.get("/api/state").json()["departments"][0]["id"]
    d2 = a2.get("/api/state").json()["departments"][0]["id"]
    f1_res = a1.post("/api/faculty", json={"name": "Alice Teacher", "email": "alice@schone.edu", "employee_id": "T-01", "department_id": d1, "designation": "Teacher"}).json()
    f1 = f1_res["faculty"]
    f1_pw = f1_res["temp_password"]
    f2 = a1.post("/api/faculty", json={"name": "Bob Coord", "email": "bob@schone.edu", "employee_id": "T-02", "department_id": d1, "designation": "Coordinator"}).json()["faculty"]
    f_other = a2.post("/api/faculty", json={"name": "Other Teacher", "email": "other@schtwo.edu", "employee_id": "T-01", "department_id": d2, "designation": "Teacher"}).json()["faculty"]

    # Assign Class Teacher for Grade 8-A
    r1 = a1.put("/api/cohort-assignments", json={"semester": 8, "division": "a", "faculty_id": f1["id"], "assignment_role": "CLASS_TEACHER"})
    assert r1.status_code == 200, r1.text
    assert r1.json()["division"] == "A"
    assert r1.json()["faculty_id"] == f1["id"]
    ca_id = r1.json()["id"]

    # Assign Academic Coordinator for Grade 8-A
    r2 = a1.put("/api/cohort-assignments", json={"semester": 8, "division": "A", "faculty_id": f2["id"], "assignment_role": "ACADEMIC_COORDINATOR"})
    assert r2.status_code == 200, r2.text

    # Replace Class Teacher for Grade 8-A (upsert keeps single row per role)
    r3 = a1.put("/api/cohort-assignments", json={"semester": 8, "division": "A", "faculty_id": f2["id"], "assignment_role": "CLASS_TEACHER"})
    assert r3.status_code == 200, r3.text
    assert r3.json()["id"] == ca_id
    assert r3.json()["faculty_id"] == f2["id"]

    items = a1.get("/api/cohort-assignments").json()["assignments"]
    assert len(items) == 2

    # Cross-institution isolation: School Two cannot assign School One's faculty or see/delete School One's assignments
    assert a2.get("/api/cohort-assignments").json()["assignments"] == []
    assert a1.put("/api/cohort-assignments", json={"semester": 8, "division": "A", "faculty_id": f_other["id"], "assignment_role": "CLASS_TEACHER"}).status_code == 404
    assert a2.delete(f"/api/cohort-assignments/{ca_id}").status_code == 404

    # Non-admin (faculty) cannot modify assignments
    fc = TestClient(app)
    assert fc.post("/api/auth/login", json={"identifier": "alice@schone.edu", "password": f1_pw, "role": "FACULTY", "institution_code": "SCHONE"}).status_code == 200
    fc.post("/api/auth/change-password", json={"current_password": f1_pw, "new_password": "new-fac-password-1"})
    assert fc.put("/api/cohort-assignments", json={"semester": 8, "division": "A", "faculty_id": f1["id"], "assignment_role": "CLASS_TEACHER"}).status_code == 403

    # Delete succeeds for owning institution admin
    assert a1.delete(f"/api/cohort-assignments/{ca_id}").status_code == 200
    assert len(a1.get("/api/cohort-assignments").json()["assignments"]) == 1
