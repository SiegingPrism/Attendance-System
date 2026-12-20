"""Phase 9.4 tests: practical, lab & tutorial batch management."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_4_batches_autosplit_isolation_and_safeguards(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Lab College A", "code": "LABA", "institution_type": "COLLEGE", "admin_name": "Admin A", "admin_email": "admin@laba.edu", "admin_password": "password-a-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Lab College B", "code": "LABB", "institution_type": "COLLEGE", "admin_name": "Admin B", "admin_email": "admin@labb.edu", "admin_password": "password-b-1"},
    ).status_code == 200

    ca = TestClient(app)
    assert ca.post("/api/auth/login", json={"identifier": "admin@laba.edu", "password": "password-a-1", "role": "ADMIN", "institution_code": "LABA"}).status_code == 200
    cb = TestClient(app)
    assert cb.post("/api/auth/login", json={"identifier": "admin@labb.edu", "password": "password-b-1", "role": "ADMIN", "institution_code": "LABB"}).status_code == 200

    dept = ca.get("/api/state").json()["departments"][0]["id"]
    sub = ca.post("/api/subjects", json={"name": "Networks Lab", "code": "CN401", "credits": 2, "department_id": dept, "semester": 4}).json()
    fac = ca.post("/api/faculty", json={"name": "Prof Lab", "email": "lab@laba.edu", "employee_id": "L-01", "department_id": dept, "designation": "Assistant Professor"}).json()["faculty"]
    cls = ca.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": fac["id"], "semester": 4, "division": "A", "room": "Lab 1", "schedule_time": "14:00", "day_of_week": "MON"}).json()

    students = []
    stu_pws = []
    for i in range(1, 5):
        res = ca.post("/api/students", json={"name": f"Student {i}", "roll_number": f"0{i}", "enrollment_number": f"CN-0{i}", "semester": 4, "division": "A"}).json()
        students.append(res["student"])
        stu_pws.append(res["temp_password"])

    # Auto-split 4 students into 2 batches (A1 and A2, 2 each)
    split = ca.post(
        "/api/batches/auto-split",
        json={"class_id": cls["id"], "num_batches": 2, "prefix": "A", "strategy": "ROLL_NUMBER", "batch_type": "PRACTICAL", "capacity": 2},
    )
    assert split.status_code == 200, split.text
    b1, b2 = split.json()["batches"][0]["id"], split.json()["batches"][1]["id"]
    b1_members = [m["student_id"] for m in ca.get(f"/api/batches/{b1}/members").json()["members"]]
    b2_members = [m["student_id"] for m in ca.get(f"/api/batches/{b2}/members").json()["members"]]
    assert len(b1_members) == 2 and len(b2_members) == 2

    # Roll call for batch A1 only — batch A2 students must NOT be marked absent!
    rc = ca.post(
        "/api/roll-call",
        json={
            "class_id": cls["id"],
            "batch_id": b1,
            "component_type": "PRACTICAL",
            "date": "2026-12-20",
            "topic": "Packet Tracer Lab 1",
            "roster": [{"student_id": b1_members[0], "status": "PRESENT"}],
        },
    )
    assert rc.status_code == 200, rc.text
    sess_id = rc.json()["session_id"]

    from app.db import transaction
    with transaction(write=False) as conn:
        recs = dict(conn.execute("SELECT student_id, status FROM records WHERE session_id = ?", (sess_id,)).fetchall())
    assert recs[b1_members[0]] == "PRESENT"
    assert recs[b1_members[1]] == "ABSENT"
    assert all(sid not in recs for sid in b2_members)

    # Record an experiment and verify analytics
    exp = ca.post("/api/batches/experiments", json={"class_id": cls["id"], "batch_id": b1, "session_id": sess_id, "experiment_number": 1, "title": "VLAN Setup", "status": "COMPLETED"})
    assert exp.status_code == 200, exp.text
    analytics = ca.get("/api/batches/analytics").json()["batches"]
    b1_stat = next(a for a in analytics if a["batch_id"] == b1)
    assert b1_stat["conducted_marks"] == 2
    assert b1_stat["percentage"] == 50.0
    assert b1_stat["experiments_completed"] == 1

    # Transfer student from A2 into A1 (exceeds capacity=2 -> conflict flagged!)
    tr = ca.post(f"/api/batches/{b1}/members", json={"student_id": b2_members[0]})
    assert tr.status_code == 200
    conflicts = ca.get("/api/batches/conflicts").json()["conflicts"]
    assert any(c["type"] == "CAPACITY" for c in conflicts)

    # Student batch summary shows component attendance & experiments
    s0 = TestClient(app)
    assert s0.post("/api/auth/login", json={"identifier": students[0]["email"], "password": stu_pws[0], "role": "STUDENT", "institution_code": "LABA"}).status_code == 200
    s0.post("/api/auth/change-password", json={"current_password": stu_pws[0], "new_password": "new-stu-password-1"})
    summary = s0.get("/api/batches/student-summary").json()
    assert len(summary["batches"]) == 1
    assert summary["components"]["PRACTICAL"]["percentage"] == 100.0
    assert len(summary["experiments"]) == 1

    # Cross-institution isolation
    assert cb.get("/api/batches").json()["batches"] == []
    assert cb.delete(f"/api/batches/{b1}").status_code == 404

    # Phase 9.4.5 regression: invalid/mismatched batch_id rejected before session creation
    assert ca.post(
        "/api/sessions",
        json={"class_id": cls["id"], "mode": "QR", "batch_id": "nonexistent-batch"},
    ).status_code == 400
    assert ca.post(
        "/api/roll-call",
        json={"class_id": cls["id"], "date": "2026-12-23", "batch_id": "nonexistent-batch", "roster": []},
    ).status_code == 400

    # Phase 9.4.1 regression: offline retry with request_id retains batch_id & deduplicates
    rc_retry = ca.post(
        "/api/roll-call",
        json={
            "class_id": cls["id"],
            "batch_id": b1,
            "component_type": "PRACTICAL",
            "date": "2026-12-21",
            "topic": "Offline Sync Batch",
            "request_id": "offline-batch-req-1",
            "roster": [{"student_id": b1_members[0], "status": "PRESENT"}],
        },
    )
    assert rc_retry.status_code == 200
    rc_retry_dup = ca.post(
        "/api/roll-call",
        json={
            "class_id": cls["id"],
            "batch_id": b1,
            "component_type": "PRACTICAL",
            "date": "2026-12-21",
            "topic": "Offline Sync Batch",
            "request_id": "offline-batch-req-1",
            "roster": [{"student_id": b1_members[0], "status": "PRESENT"}],
        },
    )
    assert rc_retry_dup.status_code == 200
    assert rc_retry_dup.json()["deduplicated"] is True
    assert rc_retry_dup.json()["session_id"] == rc_retry.json()["session_id"]

    # Phase 9.4.1 regression: Batch A2 student cannot QR check-in to Batch A1 session (403)
    b1_sess = ca.post(
        "/api/sessions",
        json={"class_id": cls["id"], "mode": "QR", "batch_id": b1, "component_type": "PRACTICAL", "topic": "Live Lab"},
    ).json()
    qr_payload = ca.get(f"/api/sessions/{b1_sess['id']}/qr").json()["payload"]
    # b2_members[1] is still strictly in Batch A2
    s_b2_idx = next(i for i, s in enumerate(students) if s["id"] == b2_members[1])
    s_b2 = TestClient(app)
    assert s_b2.post("/api/auth/login", json={"identifier": students[s_b2_idx]["email"], "password": stu_pws[s_b2_idx], "role": "STUDENT", "institution_code": "LABA"}).status_code == 200
    s_b2.post("/api/auth/change-password", json={"current_password": stu_pws[s_b2_idx], "new_password": "new-stu-password-2"})
    assert s_b2.post("/api/attendance/qr", json={"payload": qr_payload}).status_code == 403

    # Phase 9.4.1 regression: independent eligibility (100% THEORY, 0% PRACTICAL => PRACTICAL ineligible & overall ineligible)
    ca.put(
        "/api/policies",
        json={
            "attendance_mode": "LECTURE",
            "allow_half_day": False,
            "half_day_credit": 0.5,
            "late_grace_minutes": 10,
            "late_credit": 1.0,
            "excused_counts_as_present": True,
            "min_theory_threshold": 0.75,
            "min_practical_threshold": 0.80,
            "min_tutorial_threshold": 0.75,
            "evaluate_components_independently": True,
        },
    )
    # Give student[0] 100% THEORY on 3 lectures, but student b1_members[1] has 100% THEORY & 0% PRACTICAL
    ca.post("/api/roll-call", json={"class_id": cls["id"], "component_type": "THEORY", "date": "2026-12-22", "topic": "T1", "roster": [{"student_id": b1_members[1], "status": "PRESENT"}]})
    s_b1_1_idx = next(i for i, s in enumerate(students) if s["id"] == b1_members[1])
    s1 = TestClient(app)
    assert s1.post("/api/auth/login", json={"identifier": students[s_b1_1_idx]["email"], "password": stu_pws[s_b1_1_idx], "role": "STUDENT", "institution_code": "LABA"}).status_code == 200
    s1.post("/api/auth/change-password", json={"current_password": stu_pws[s_b1_1_idx], "new_password": "new-stu-password-3"})
    s1_sum = s1.get("/api/batches/student-summary").json()
    assert s1_sum["components"]["THEORY"]["eligible"] is True
    assert s1_sum["components"]["PRACTICAL"]["eligible"] is False
    assert s1_sum["overall_eligible"] is False
    assert s1_sum["eligibility_status"] == "INELIGIBLE"

    # Phase 9.4.2 regression: zero records in a term => NO_RECORDS / overall_eligible=None
    term_old = ca.post("/api/terms", json={"name": "Old Term", "start_date": "2025-01-01", "end_date": "2025-05-31"}).json()
    term_new = ca.post("/api/terms", json={"name": "New Term", "start_date": "2026-07-01", "end_date": "2026-12-31"}).json()
    ca.post(f"/api/terms/{term_new['id']}/activate")
    with transaction() as conn:
        conn.execute("UPDATE sessions SET term_id = ? WHERE id = ?", (term_old["id"], sess_id))
    old_sum = s1.get("/api/batches/student-summary", params={"term_id": term_old["id"]}).json()
    assert old_sum["components"]["PRACTICAL"]["conducted"] == 1
    term_empty = ca.post("/api/terms", json={"name": "Future Term", "start_date": "2027-01-01", "end_date": "2027-05-31"}).json()
    new_empty = s0.get("/api/batches/student-summary", params={"term_id": term_empty["id"]}).json()
    assert new_empty["overall_eligible"] is None
    assert new_empty["eligibility_status"] == "NO_RECORDS"

    # Phase 9.4.2 regression: combined mode uses institution overall threshold (85%), not theory threshold (75%)
    ca.put("/api/settings", json={"min_attendance_threshold": 0.85})
    ca.put(
        "/api/policies",
        json={
            "attendance_mode": "LECTURE",
            "allow_half_day": False,
            "half_day_credit": 0.5,
            "late_grace_minutes": 10,
            "late_credit": 1.0,
            "excused_counts_as_present": True,
            "min_theory_threshold": 0.75,
            "min_practical_threshold": 0.75,
            "min_tutorial_threshold": 0.75,
            "evaluate_components_independently": False,
        },
    )
    # Give b2_members[1] 4 PRESENT + 1 ABSENT = 80% (>= 75% theory, < 85% overall) in a clean term
    term_comb = ca.post("/api/terms", json={"name": "Combined Term", "start_date": "2028-01-01", "end_date": "2028-05-31"}).json()
    for d, st in (("2028-02-01", "PRESENT"), ("2028-02-02", "PRESENT"), ("2028-02-03", "PRESENT"), ("2028-02-04", "PRESENT"), ("2028-02-05", "ABSENT")):
        ca.post("/api/roll-call", json={"class_id": cls["id"], "component_type": "THEORY", "date": d, "topic": d, "roster": [{"student_id": b2_members[1], "status": st}]})
    comb_sum = s_b2.get("/api/batches/student-summary", params={"term_id": term_comb["id"]}).json()
    assert comb_sum["components"]["THEORY"]["percentage"] == 80.0
    assert comb_sum["components"]["THEORY"]["eligible"] is True
    assert comb_sum["thresholds"]["overall"] == 0.85
    assert comb_sum["overall_eligible"] is False
    assert comb_sum["eligibility_status"] == "INELIGIBLE"
