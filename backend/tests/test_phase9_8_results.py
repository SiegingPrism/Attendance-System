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
