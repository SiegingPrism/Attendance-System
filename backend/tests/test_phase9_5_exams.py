"""Phase 9.5 tests: Exam Eligibility, Detention, Condonation, Frozen Snapshots & Batch Component Derivation."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.db import transaction
from app.main import app


def test_phase9_5_exams_condonation_detention_and_batch_component(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Exam College A", "code": "EXMA", "institution_type": "COLLEGE", "admin_name": "Admin A", "admin_email": "admin@exma.edu", "admin_password": "password-a-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Exam College B", "code": "EXMB", "institution_type": "COLLEGE", "admin_name": "Admin B", "admin_email": "admin@exmb.edu", "admin_password": "password-b-1"},
    ).status_code == 200

    ca = TestClient(app)
    assert ca.post("/api/auth/login", json={"identifier": "admin@exma.edu", "password": "password-a-1", "role": "ADMIN", "institution_code": "EXMA"}).status_code == 200
    cb = TestClient(app)
    assert cb.post("/api/auth/login", json={"identifier": "admin@exmb.edu", "password": "password-b-1", "role": "ADMIN", "institution_code": "EXMB"}).status_code == 200

    dept = ca.get("/api/state").json()["departments"][0]["id"]
    sub = ca.post("/api/subjects", json={"name": "DBMS", "code": "DB301", "credits": 4, "department_id": dept, "semester": 3}).json()
    fac = ca.post("/api/faculty", json={"name": "Dr. DB", "email": "db@exma.edu", "employee_id": "E-01", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    cls = ca.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": fac["id"], "semester": 3, "division": "A", "room": "101", "schedule_time": "09:00", "day_of_week": "MON"}).json()

    s1_res = ca.post("/api/students", json={"name": "Alice", "roll_number": "01", "enrollment_number": "EX-01", "semester": 3, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]
    s2 = ca.post("/api/students", json={"name": "Bob", "roll_number": "02", "enrollment_number": "EX-02", "semester": 3, "division": "A"}).json()["student"]

    # Server-side batch component derivation: passing THEORY for a LAB batch must store PRACTICAL!
    bat = ca.post("/api/batches", json={"class_id": cls["id"], "name": "A1", "batch_type": "LAB"}).json()
    ca.post(f"/api/batches/{bat['id']}/members", json={"student_id": s1["id"]})
    lab_sess = ca.post("/api/sessions", json={"class_id": cls["id"], "mode": "QR", "batch_id": bat["id"], "component_type": "THEORY"}).json()
    assert lab_sess["component_type"] == "PRACTICAL"

    # Give s1 4 PRESENT + 1 ABSENT (80%), s2 2 PRESENT + 3 ABSENT (40%)
    term = ca.post("/api/terms", json={"name": "Term 2026", "start_date": "2026-07-01", "end_date": "2026-12-31"}).json()
    ca.post(f"/api/terms/{term['id']}/activate")
    for idx, day in enumerate(("2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04", "2026-10-05")):
        ca.post(
            "/api/roll-call",
            json={
                "class_id": cls["id"],
                "date": day,
                "topic": f"L{idx}",
                "roster": [
                    {"student_id": s1["id"], "status": "PRESENT" if idx < 4 else "ABSENT"},
                    {"student_id": s2["id"], "status": "PRESENT" if idx < 2 else "ABSENT"},
                ],
            },
        )

    exam = ca.post("/api/exams", json={"name": "Final 2026", "exam_type": "FINAL", "term_id": term["id"], "min_overall_threshold": 0.75}).json()
    elig = ca.get(f"/api/exams/{exam['id']}/eligibility").json()
    by_sid = {r["student_id"]: r for r in elig["students"]}
    assert by_sid[s1["id"]]["decision"] == "ELIGIBLE"
    # s2 must be SHORTAGE (never auto-DETAINED!)
    assert by_sid[s2["id"]]["decision"] == "SHORTAGE"
    assert by_sid[s2["id"]]["classes_needed"] > 0

    # Student applies for condonation -> Admin approves -> preserves original attendance records!
    sc = TestClient(app)
    assert sc.post("/api/auth/login", json={"identifier": s1["email"], "password": s1_pw, "role": "STUDENT", "institution_code": "EXMA"}).status_code == 200
    sc.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-stu-password-1"})
    c_req = sc.post("/api/condonations", json={"exam_id": exam["id"], "reason": "Medical recovery", "document_name": "cert.pdf"}).json()
    assert ca.put(f"/api/condonations/{c_req['id']}/review", json={"action": "APPROVE", "comment": "Valid certificate"}).json()["status"] == "APPROVED"

    # Admin explicitly detains s2 with reason
    det = ca.post(f"/api/exams/{exam['id']}/decisions", json={"student_id": s2["id"], "decision": "DETAINED", "reason": "Below minimum attendance after review"})
    assert det.status_code == 200
    elig2 = {r["student_id"]: r for r in ca.get(f"/api/exams/{exam['id']}/eligibility").json()["students"]}
    assert elig2[s2["id"]]["decision"] == "DETAINED"

    # Original attendance records untouched
    with transaction(write=False) as conn:
        assert conn.execute("SELECT COUNT(*) FROM records WHERE student_id = ? AND status = 'ABSENT'", (s2["id"],)).fetchone()[0] == 3

    # Freeze snapshot
    frz = ca.post(f"/api/exams/{exam['id']}/freeze")
    assert frz.status_code == 200
    assert ca.post(f"/api/exams/{exam['id']}/decisions", json={"student_id": s2["id"], "decision": "ELIGIBLE", "reason": "Late edit"}).status_code == 409

    # Cross-institution isolation
    assert cb.get("/api/exams").json()["exams"] == []
    assert cb.get(f"/api/exams/{exam['id']}/eligibility").status_code == 404

    # Phase 9.5.1 regression: frozen exam rejects new condonation submissions and reviews
    assert sc.post("/api/condonations", json={"exam_id": exam["id"], "reason": "Too late"}).status_code == 409
    assert ca.put(f"/api/condonations/{c_req['id']}/review", json={"action": "REJECT"}).status_code == 409

    # Phase 9.5.1 regression: adding a new student leaves frozen snapshot completely unchanged
    s3_res = ca.post("/api/students", json={"name": "Charlie New", "roll_number": "03", "enrollment_number": "EX-03", "semester": 3, "division": "A"}).json()
    s3, s3_pw = s3_res["student"], s3_res["temp_password"]
    frozen_rows = ca.get(f"/api/exams/{exam['id']}/eligibility").json()["students"]
    assert len(frozen_rows) == 2
    assert all(r["student_id"] != s3["id"] for r in frozen_rows)

    # Phase 9.5.1 regression: approved condonation from Term 1 does NOT affect Term 2
    term2 = ca.post("/api/terms", json={"name": "Term 2027", "start_date": "2027-01-01", "end_date": "2027-05-31"}).json()
    exam2 = ca.post("/api/exams", json={"name": "Final 2027", "exam_type": "FINAL", "term_id": term2["id"], "min_overall_threshold": 0.75}).json()
    ca.post("/api/roll-call", json={"class_id": cls["id"], "date": "2027-02-01", "topic": "T2", "roster": [{"student_id": s1["id"], "status": "ABSENT"}]})
    t2_elig = {r["student_id"]: r for r in ca.get(f"/api/exams/{exam2['id']}/eligibility").json()["students"]}
    assert t2_elig[s1["id"]]["decision"] == "SHORTAGE"

    # Phase 9.5.1 regression: approved/rejected condonation cannot be reopened via RECOMMEND
    c2 = sc.post("/api/condonations", json={"exam_id": exam2["id"], "reason": "Another reason"}).json()
    assert ca.put(f"/api/condonations/{c2['id']}/review", json={"action": "APPROVE"}).json()["status"] == "APPROVED"
    assert ca.put(f"/api/condonations/{c2['id']}/review", json={"action": "RECOMMEND"}).status_code == 409

    # Phase 9.5.1 regression: unrelated faculty cannot review or list another teacher's student condonations
    fac2_res = ca.post("/api/faculty", json={"name": "Unrelated Prof", "email": "other@exma.edu", "employee_id": "E-02", "department_id": dept, "designation": "Assistant Professor"}).json()
    f2_pw = fac2_res["temp_password"]
    fc2 = TestClient(app)
    assert fc2.post("/api/auth/login", json={"identifier": "other@exma.edu", "password": f2_pw, "role": "FACULTY", "institution_code": "EXMA"}).status_code == 200
    fc2.post("/api/auth/change-password", json={"current_password": f2_pw, "new_password": "new-fac-password-2"})
    assert fc2.get("/api/condonations").json()["requests"] == []
    c3 = sc.post("/api/condonations", json={"exam_id": exam2["id"], "reason": "Pending test"}).json()
    assert fc2.put(f"/api/condonations/{c3['id']}/review", json={"action": "RECOMMEND"}).status_code == 403

    # Phase 9.5.1 regression: independent practical shortage fails even when overall >= 75%
    ca.put(
        "/api/policies",
        json={
            "attendance_mode": "LECTURE", "allow_half_day": False, "half_day_credit": 0.5,
            "late_grace_minutes": 10, "late_credit": 1.0, "excused_counts_as_present": True,
            "min_theory_threshold": 0.75, "min_practical_threshold": 0.80, "min_tutorial_threshold": 0.75,
            "evaluate_components_independently": True,
        },
    )
    term3 = ca.post("/api/terms", json={"name": "Term 2028", "start_date": "2028-01-01", "end_date": "2028-05-31"}).json()
    exam3 = ca.post("/api/exams", json={"name": "Final 2028", "exam_type": "FINAL", "term_id": term3["id"], "min_overall_threshold": 0.75}).json()
    # s1 gets 9 THEORY PRESENT (100%) + 1 LAB ABSENT (0%) => 90% overall, 0% practical => SHORTAGE
    for i in range(9):
        ca.post("/api/roll-call", json={"class_id": cls["id"], "date": f"2028-02-0{i+1}", "topic": f"T{i}", "roster": [{"student_id": s1["id"], "status": "PRESENT"}]})
    ca.post("/api/roll-call", json={"class_id": cls["id"], "batch_id": bat["id"], "date": "2028-02-10", "topic": "Lab 1", "roster": [{"student_id": s1["id"], "status": "ABSENT"}]})
    e3 = {r["student_id"]: r for r in ca.get(f"/api/exams/{exam3['id']}/eligibility").json()["students"]}
    assert e3[s1["id"]]["display_pct"] == 90.0
    assert e3[s1["id"]]["decision"] == "SHORTAGE"
    assert "PRACTICAL" in (e3[s1["id"]]["reason"] or "")
    # 0/1 practical -> need 4 more consecutive practicals to reach 80% (4/5 = 0.80)
    assert e3[s1["id"]]["classes_needed"] == 4
    assert e3[s1["id"]]["component_recovery"]["PRACTICAL"] == 4

    # Phase 9.5.2 regression: department-scoped admin cannot freeze institution-wide exam
    hod_res = ca.post("/api/faculty", json={"name": "HOD User", "email": "hod@exma.edu", "employee_id": "H-01", "department_id": dept, "designation": "HOD"}).json()
    with transaction() as conn:
        uid = conn.execute("SELECT id FROM users WHERE LOWER(email) = 'hod@exma.edu'").fetchone()[0]
        conn.execute("UPDATE users SET role = 'ADMIN', must_change_password = 0 WHERE id = ?", (uid,))
        conn.execute("UPDATE institution_memberships SET role = 'ADMIN', department_id = ? WHERE user_id = ?", (dept, uid))
    hc = TestClient(app)
    assert hc.post("/api/auth/login", json={"identifier": "hod@exma.edu", "password": hod_res["temp_password"], "role": "ADMIN", "institution_code": "EXMA"}).status_code == 200
    assert hc.post(f"/api/exams/{exam3['id']}/freeze").status_code == 403

    # Phase 9.5.2 regression: deleting s2 preserves their frozen eligibility snapshot on `exam`
    assert ca.delete(f"/api/students/{s2['id']}").status_code == 200
    post_del_rows = {r["student_id"]: r for r in ca.get(f"/api/exams/{exam['id']}/eligibility").json()["students"]}
    assert s2["id"] in post_del_rows
    assert post_del_rows[s2["id"]]["name"] == "Bob"
    assert post_del_rows[s2["id"]]["decision"] == "DETAINED"
