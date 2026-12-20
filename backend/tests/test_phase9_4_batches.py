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
