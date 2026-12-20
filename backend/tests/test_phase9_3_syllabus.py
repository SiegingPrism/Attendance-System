"""Phase 9.3 tests: structured syllabus management, lecture progress, analytics, student view, and isolation."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_3_syllabus_full_lifecycle(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Syl College A", "code": "SYLA", "institution_type": "COLLEGE", "admin_name": "Admin A", "admin_email": "admin@syla.edu", "admin_password": "password-a-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Syl College B", "code": "SYLB", "institution_type": "COLLEGE", "admin_name": "Admin B", "admin_email": "admin@sylb.edu", "admin_password": "password-b-1"},
    ).status_code == 200

    ca = TestClient(app)
    assert ca.post("/api/auth/login", json={"identifier": "admin@syla.edu", "password": "password-a-1", "role": "ADMIN", "institution_code": "SYLA"}).status_code == 200
    cb = TestClient(app)
    assert cb.post("/api/auth/login", json={"identifier": "admin@sylb.edu", "password": "password-b-1", "role": "ADMIN", "institution_code": "SYLB"}).status_code == 200

    dept_a = ca.get("/api/state").json()["departments"][0]["id"]
    sub = ca.post("/api/subjects", json={"name": "Algorithms", "code": "CS401", "credits": 4, "department_id": dept_a, "semester": 4}).json()
    fac = ca.post("/api/faculty", json={"name": "Dr. Algo", "email": "algo@syla.edu", "employee_id": "F-01", "department_id": dept_a, "designation": "Professor"}).json()["faculty"]
    cls = ca.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": fac["id"], "semester": 4, "division": "A", "room": "301", "schedule_time": "10:00", "day_of_week": "MON"}).json()
    stu_res = ca.post("/api/students", json={"name": "Student One", "roll_number": "01", "enrollment_number": "SYL-01", "semester": 4, "division": "A"}).json()
    stu = stu_res["student"]
    stu_pw = stu_res["temp_password"]

    # Bulk import with duplicate inside batch
    imp = ca.post(
        "/api/syllabus/topics/import",
        json={
            "rows": [
                {"subject_code": "CS401", "unit_number": 1, "chapter": "Foundations", "topic": "Asymptotic Notation", "planned_hours": 2},
                {"subject_code": "CS401", "unit_number": 1, "chapter": "Foundations", "topic": "Asymptotic Notation", "planned_hours": 2},
                {"subject_code": "CS401", "unit_number": 2, "chapter": "Divide & Conquer", "topic": "Merge Sort", "planned_hours": 3},
            ],
        },
    )
    assert imp.status_code == 200, imp.text
    assert imp.json()["imported"] == 2
    assert imp.json()["skipped_duplicates"] == 1

    topics = ca.get("/api/syllabus/topics", params={"subject_id": sub["id"]}).json()["topics"]
    assert len(topics) == 2
    t1, t2 = topics[0]["id"], topics[1]["id"]

    # Record a roll call where student is ABSENT, then log progress independently
    rc = ca.post(
        "/api/roll-call",
        json={"class_id": cls["id"], "date": "2026-12-20", "topic": "Lecture 1", "roster": [{"student_id": stu["id"], "status": "ABSENT"}]},
    )
    assert rc.status_code == 200, rc.text
    sess_id = rc.json()["session_id"]

    # Log multiple topics (1 completed, 1 revision in progress) — upsert prevents duplicates
    prog = ca.put(
        f"/api/syllabus/sessions/{sess_id}/progress",
        json={
            "entries": [
                {"topic_id": t1, "status": "COMPLETED", "duration_hours": 1.5, "notes": "Covered Big-O", "homework": "Solve 5 problems"},
                {"topic_id": t2, "status": "IN_PROGRESS", "duration_hours": 1.0, "is_revision": True},
                {"topic_id": t1, "status": "COMPLETED", "duration_hours": 2.0, "notes": "Updated Big-O", "homework": "Solve 5 problems"},
            ],
        },
    )
    assert prog.status_code == 200, prog.text
    assert prog.json()["saved"] == 2

    # Edit existing entry and verify analytics
    prog_rows = ca.get(f"/api/syllabus/sessions/{sess_id}/progress").json()["entries"]
    assert len(prog_rows) == 2
    analytics = ca.get("/api/syllabus/analytics").json()
    cs_stat = next(s for s in analytics["subjects"] if s["subject_id"] == sub["id"])
    assert cs_stat["total_topics"] == 2
    assert cs_stat["completed_topics"] == 1
    assert cs_stat["completion_pct"] == 50.0
    assert cs_stat["planned_hours"] == 5.0
    assert cs_stat["actual_hours"] == 2.5

    # Student dashboard shows missed topic + homework
    sc = TestClient(app)
    assert sc.post("/api/auth/login", json={"identifier": stu["email"], "password": stu_pw, "role": "STUDENT", "institution_code": "SYLA"}).status_code == 200
    sc.post("/api/auth/change-password", json={"current_password": stu_pw, "new_password": "new-stu-password-1"})
    sp = sc.get("/api/syllabus/student-progress").json()
    assert len(sp["subjects"]) == 1
    assert sp["subjects"][0]["completion_pct"] == 50.0
    assert len(sp["missed_topics"]) == 2
    assert any(m["homework"] == "Solve 5 problems" for m in sp["missed_topics"])

    # Cross-institution isolation
    assert cb.get("/api/syllabus/topics").json()["topics"] == []
    assert cb.delete(f"/api/syllabus/topics/{t1}").status_code == 404
    assert cb.get(f"/api/syllabus/sessions/{sess_id}/progress").status_code == 404
