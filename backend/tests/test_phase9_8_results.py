"""Phase 9.8 tests: Academic Performance & Examination Results."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_8_results_grading_publication_and_revaluation(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Results College", "code": "RESC", "institution_type": "COLLEGE", "admin_name": "Res Admin", "admin_email": "admin@resc.edu", "admin_password": "password-r-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@resc.edu", "password": "password-r-1", "role": "ADMIN", "institution_code": "RESC"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    sub1 = ad.post("/api/subjects", json={"name": "Algorithms", "code": "CS401", "credits": 4, "department_id": dept, "semester": 4}).json()
    sub2 = ad.post("/api/subjects", json={"name": "Networks", "code": "CS402", "credits": 3, "department_id": dept, "semester": 4}).json()
    s1_res = ad.post("/api/students", json={"name": "Topper", "email": "s1@resc.edu", "roll_number": "1", "enrollment_number": "RESEN1", "department_id": dept, "semester": 4, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]

    term = ad.post("/api/terms", json={"name": "Spring 2027", "start_date": "2027-01-01", "end_date": "2027-05-31", "is_active": True}).json()
    exam = ad.post("/api/exams", json={"name": "Finals 2027", "exam_type": "FINAL", "term_id": term["id"], "exam_date": "2027-05-15"}).json()

    # Grading scale (default GPA_10)
    gs = ad.post("/api/results/grading-scales", json={"name": "Standard 10-Point", "scale_type": "GPA_10", "pass_percentage": 40.0, "is_default": True})
    assert gs.status_code == 200, gs.text

    # Assessments
    a1 = ad.post("/api/results/assessments", json={"exam_id": exam["id"], "subject_id": sub1["id"], "internal_max": 30, "external_max": 70, "practical_max": 0, "credits": 4}).json()
    a2 = ad.post("/api/results/assessments", json={"exam_id": exam["id"], "subject_id": sub2["id"], "internal_max": 20, "external_max": 60, "practical_max": 20, "credits": 3}).json()

    # Out-of-range marks rejected (400)
    assert ad.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 50, "external_marks": 50}).status_code == 400

    # Bulk import with invalid row rejected atomically (400)
    bad_imp = ad.post("/api/results/marks/import", json={"assessment_id": a1["id"], "rows": [{"enrollment_number": "RESEN1", "internal_marks": 25, "external_marks": 60}, {"enrollment_number": "NOPE", "internal_marks": 10, "external_marks": 10}]})
    assert bad_imp.status_code == 400

    # Valid bulk import
    good_imp = ad.post("/api/results/marks/import", json={"assessment_id": a1["id"], "rows": [{"enrollment_number": "RESEN1", "internal_marks": 28, "external_marks": 64}]})
    assert good_imp.status_code == 200
    assert good_imp.json()["imported"] == 1

    # Single mark entry
    m2 = ad.post("/api/results/marks", json={"assessment_id": a2["id"], "student_id": s1["id"], "internal_marks": 15, "external_marks": 45, "practical_marks": 12})
    assert m2.status_code == 200, m2.text

    # Student cannot see DRAFT results
    st1 = TestClient(app)
    assert st1.post("/api/auth/login", json={"identifier": "s1@resc.edu", "password": s1_pw, "role": "STUDENT", "institution_code": "RESC"}).status_code == 200
    st1.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-s1-password"})
    assert st1.get(f"/api/results/student/{s1['id']}").json()["marks"] == []

    # Cannot publish straight from DRAFT (409)
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "PUBLISHED"}).status_code == 409
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "APPROVED"}).status_code == 200
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "PUBLISHED"}).status_code == 200

    # Direct mark edits blocked after publication (409)
    assert ad.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 30, "external_marks": 70}).status_code == 409

    # Student sees published marks with exact SGPA/CGPA
    rc = st1.get(f"/api/results/student/{s1['id']}").json()
    assert len(rc["marks"]) == 2
    assert rc["overall_percentage"] == 82.0  # (92 + 72) / 200
    assert rc["cgpa"] > 0

    # Revaluation request -> admin revises total -> grade updates
    rv = st1.post("/api/results/revaluations", json={"mark_id": m2.json()["id"], "request_type": "REVALUATION", "reason": "Re-check section B"})
    assert rv.status_code == 200, rv.text
    rev_res = ad.put(f"/api/results/revaluations/{rv.json()['id']}/review", json={"status": "COMPLETED", "revised_total": 82, "comment": "Updated after recount"})
    assert rev_res.status_code == 200
    rc_after = st1.get(f"/api/results/student/{s1['id']}").json()
    assert rc_after["overall_percentage"] == 87.0  # (92 + 82) / 200


def test_phase9_8_1_results_hardening(server):
    from app.db import transaction

    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Hard Res College", "code": "HRES", "institution_type": "COLLEGE", "admin_name": "HR Admin", "admin_email": "admin@hres.edu", "admin_password": "password-hr-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@hres.edu", "password": "password-hr-1", "role": "ADMIN", "institution_code": "HRES"}).status_code == 200

    dept1 = ad.get("/api/state").json()["departments"][0]["id"]
    dept2 = ad.post("/api/onboarding/departments", json={"name": "Physics", "code": "PHY"}).json()["id"]

    sub1 = ad.post("/api/subjects", json={"name": "Compilers", "code": "CS501", "credits": 4, "department_id": dept1, "semester": 5}).json()
    sub2 = ad.post("/api/subjects", json={"name": "Optics", "code": "PH501", "credits": 3, "department_id": dept2, "semester": 5}).json()

    f1_res = ad.post("/api/faculty", json={"name": "Prof One", "email": "f1@hres.edu", "employee_id": "HRF1", "department_id": dept1, "designation": "Prof"}).json()
    f1, f1_pw = f1_res["faculty"], f1_res["temp_password"]
    f2_res = ad.post("/api/faculty", json={"name": "Prof Two", "email": "f2@hres.edu", "employee_id": "HRF2", "department_id": dept2, "designation": "Prof"}).json()
    f2, f2_pw = f2_res["faculty"], f2_res["temp_password"]

    ad.post("/api/classes", json={"subject_id": sub1["id"], "faculty_id": f1["id"], "semester": 5, "division": "A", "room": "101", "schedule_time": "10:00", "day_of_week": "Monday"})
    ad.post("/api/classes", json={"subject_id": sub2["id"], "faculty_id": f2["id"], "semester": 5, "division": "A", "room": "102", "schedule_time": "11:00", "day_of_week": "Monday"})

    s1_res = ad.post("/api/students", json={"name": "Dept1 Stu", "email": "s1@hres.edu", "roll_number": "1", "enrollment_number": "HREN1", "department_id": dept1, "semester": 5, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]
    s2 = ad.post("/api/students", json={"name": "Dept2 Stu", "email": "s2@hres.edu", "roll_number": "2", "enrollment_number": "HREN2", "department_id": dept2, "semester": 5, "division": "A"}).json()["student"]

    term = ad.post("/api/terms", json={"name": "Fall 2027", "start_date": "2027-07-01", "end_date": "2027-12-31", "is_active": True}).json()
    exam = ad.post("/api/exams", json={"name": "Midterm 2027", "exam_type": "MIDTERM", "term_id": term["id"], "exam_date": "2027-09-15"}).json()
    a1 = ad.post("/api/results/assessments", json={"exam_id": exam["id"], "subject_id": sub1["id"], "internal_max": 30, "external_max": 70, "credits": 4}).json()

    fc1 = TestClient(app)
    assert fc1.post("/api/auth/login", json={"identifier": "f1@hres.edu", "password": f1_pw, "role": "FACULTY", "institution_code": "HRES"}).status_code == 200
    fc1.post("/api/auth/change-password", json={"current_password": f1_pw, "new_password": "new-f1-password"})

    fc2 = TestClient(app)
    assert fc2.post("/api/auth/login", json={"identifier": "f2@hres.edu", "password": f2_pw, "role": "FACULTY", "institution_code": "HRES"}).status_code == 200
    fc2.post("/api/auth/change-password", json={"current_password": f2_pw, "new_password": "new-f2-password"})

    st1 = TestClient(app)
    assert st1.post("/api/auth/login", json={"identifier": "s1@hres.edu", "password": s1_pw, "role": "STUDENT", "institution_code": "HRES"}).status_code == 200
    st1.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-s1-password"})

    # 1. Faculty cannot enter marks for another professor's subject (403)
    assert fc2.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 20, "external_marks": 50}).status_code == 403

    # Assigned faculty enters mark for their enrolled student
    m1 = fc1.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 20, "external_marks": 50})
    assert m1.status_code == 200, m1.text
    mark_id = m1.json()["id"]

    # 2. Student cannot submit revaluation while exam is DRAFT (409)
    assert st1.post("/api/results/revaluations", json={"mark_id": mark_id, "request_type": "REVALUATION", "reason": "Too early"}).status_code == 409

    # 3. Approve -> edit mark -> status resets to DRAFT requiring fresh approval
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "APPROVED"}).status_code == 200
    assert fc1.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 22, "external_marks": 52}).status_code == 200
    assert ad.get(f"/api/results/exam/{exam['id']}").json()["status"] == "DRAFT"
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "PUBLISHED"}).status_code == 409

    # Re-approve & publish -> cannot revert to DRAFT/APPROVED (409)
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "APPROVED"}).status_code == 200
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "PUBLISHED"}).status_code == 200
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "DRAFT"}).status_code == 409
    assert ad.put(f"/api/results/exam/{exam['id']}/status", json={"status": "APPROVED"}).status_code == 409

    # 4. Duplicate revaluation request rejected (409)
    rv = st1.post("/api/results/revaluations", json={"mark_id": mark_id, "request_type": "REVALUATION", "reason": "Please re-check"})
    assert rv.status_code == 200, rv.text
    assert st1.post("/api/results/revaluations", json={"mark_id": mark_id, "request_type": "REVALUATION", "reason": "Duplicate req"}).status_code == 409

    # 5. Rejecting revaluation with revised_total returns 400; rejecting without revised_total preserves marks
    assert ad.put(f"/api/results/revaluations/{rv.json()['id']}/review", json={"status": "REJECTED", "revised_total": 99}).status_code == 400
    assert ad.put(f"/api/results/revaluations/{rv.json()['id']}/review", json={"status": "REJECTED", "comment": "No error"}).status_code == 200
    assert st1.get(f"/api/results/student/{s1['id']}").json()["marks"][0]["total_marks"] == 74.0

    # 6. HOD in dept1 cannot access dept2 student's report card (403); Auditor cannot modify results (403)
    hod_role = ad.post("/api/roles", json={"name": "Dept1 HOD", "description": "HOD", "base_role": "ADMIN", "permissions": ["reports.view", "classes.manage"]}).json()
    aud_role = ad.post("/api/roles", json={"name": "Results Auditor", "description": "RO", "base_role": "ADMIN", "permissions": ["reports.view", "audit.view"]}).json()
    with transaction() as conn:
        f1_uid = conn.execute("SELECT user_id FROM faculty WHERE id = ?", (f1["id"],)).fetchone()[0]
        conn.execute("UPDATE institution_memberships SET role = 'ADMIN', custom_role_id = ?, department_id = ? WHERE user_id = ? AND institution_id = ?", (hod_role["id"], dept1, f1_uid, s1["institution_id"]))
        conn.execute("UPDATE users SET role = 'ADMIN' WHERE id = ?", (f1_uid,))
    assert fc1.get(f"/api/results/student/{s2['id']}").status_code == 403
    assert fc1.get(f"/api/results/student/{s1['id']}").status_code == 200

    with transaction() as conn:
        f2_uid = conn.execute("SELECT user_id FROM faculty WHERE id = ?", (f2["id"],)).fetchone()[0]
        conn.execute("UPDATE institution_memberships SET role = 'ADMIN', custom_role_id = ? WHERE user_id = ? AND institution_id = ?", (aud_role["id"], f2_uid, s1["institution_id"]))
        conn.execute("UPDATE users SET role = 'ADMIN' WHERE id = ?", (f2_uid,))
    assert fc2.post("/api/results/marks", json={"assessment_id": a1["id"], "student_id": s1["id"], "internal_marks": 10, "external_marks": 10}).status_code == 403

    # Phase 9.8.2 regression: dept1 HOD cannot review dept2 revaluation or see dept2 analytics/revaluations
    a2 = ad.post("/api/results/assessments", json={"exam_id": exam["id"], "subject_id": sub2["id"], "internal_max": 30, "external_max": 70, "credits": 3}).json()
    with transaction() as conn:
        conn.execute(
            """INSERT INTO exam_marks
               (id, institution_id, assessment_id, student_id, internal_marks, external_marks, practical_marks,
                total_marks, max_marks, percentage, grade, grade_point, is_pass, is_absent, is_supplementary, entered_by, updated_at)
               VALUES ('emk-d2-1', ?, ?, ?, 15, 35, 0, 50, 100, 50, 'B', 6, 1, 0, 0, 'seed', '2027-09-20T10:00:00')""",
            (s1["institution_id"], a2["id"], s2["id"]),
        )
        conn.execute(
            """INSERT INTO revaluation_requests
               (id, institution_id, mark_id, student_id, request_type, reason, status, created_at, updated_at)
               VALUES ('rev-d2-1', ?, 'emk-d2-1', ?, 'REVALUATION', 'Dept2 reval', 'PENDING', '2027-09-21T10:00:00', '2027-09-21T10:00:00')""",
            (s1["institution_id"], s2["id"]),
        )
        # Grant HOD settings.manage to verify department scope still blocks dept2 review
        conn.execute(
            "UPDATE custom_roles SET permissions = ? WHERE id = ?",
            ('["reports.view","classes.manage","settings.manage"]', hod_role["id"]),
        )
    # Dept1 HOD analytics only includes dept1 student
    an_hod = fc1.get(f"/api/results/exam/{exam['id']}").json()
    assert all(m["student_id"] == s1["id"] for m in an_hod["marks"])
    # Dept1 HOD revaluation list excludes dept2 request
    assert all(r["id"] != "rev-d2-1" for r in fc1.get("/api/results/revaluations").json()["requests"])
    # Dept1 HOD cannot review dept2 revaluation (403)
    assert fc1.put("/api/results/revaluations/rev-d2-1/review", json={"status": "COMPLETED", "revised_total": 80}).status_code == 403
