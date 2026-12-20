"""Phase 9.6 tests: Faculty Leave Management & Automatic Substitute Suggestions."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_6_faculty_leave_and_substitute_suggestions(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Leave College", "code": "LVCOL", "institution_type": "COLLEGE", "admin_name": "LV Admin", "admin_email": "admin@lvcol.edu", "admin_password": "password-lv-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Other College", "code": "OTCOL", "institution_type": "COLLEGE", "admin_name": "OT Admin", "admin_email": "admin@otcol.edu", "admin_password": "password-ot-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@lvcol.edu", "password": "password-lv-1", "role": "ADMIN", "institution_code": "LVCOL"}).status_code == 200
    ot = TestClient(app)
    assert ot.post("/api/auth/login", json={"identifier": "admin@otcol.edu", "password": "password-ot-1", "role": "ADMIN", "institution_code": "OTCOL"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    sub = ad.post("/api/subjects", json={"name": "OS", "code": "OS301", "credits": 4, "department_id": dept, "semester": 3}).json()

    f1_res = ad.post("/api/faculty", json={"name": "Prof Absent", "email": "f1@lvcol.edu", "employee_id": "F-01", "department_id": dept, "designation": "Professor"}).json()
    f1, f1_pw = f1_res["faculty"], f1_res["temp_password"]
    f2 = ad.post("/api/faculty", json={"name": "Prof Busy", "email": "f2@lvcol.edu", "employee_id": "F-02", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    f3 = ad.post("/api/faculty", json={"name": "Prof Free", "email": "f3@lvcol.edu", "employee_id": "F-03", "department_id": dept, "designation": "Professor"}).json()["faculty"]

    # f1 & f2 both teach Monday 10:00 (conflict); f3 is free!
    c1 = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f1["id"], "semester": 3, "division": "A", "room": "101", "schedule_time": "10:00", "day_of_week": "Monday"}).json()
    ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f2["id"], "semester": 3, "division": "B", "room": "102", "schedule_time": "10:00", "day_of_week": "Monday"})

    # 2026-12-21 is a Monday
    sugs = ad.get("/api/faculty-leave/suggest-substitutes", params={"class_id": c1["id"], "date": "2026-12-21"}).json()["suggestions"]
    sug_ids = [s["faculty_id"] for s in sugs]
    assert f3["id"] in sug_ids
    assert f2["id"] not in sug_ids  # Excluded due to timetable conflict!
    assert f1["id"] not in sug_ids

    # Faculty submits leave for Monday 2026-12-21
    fc1 = TestClient(app)
    assert fc1.post("/api/auth/login", json={"identifier": "f1@lvcol.edu", "password": f1_pw, "role": "FACULTY", "institution_code": "LVCOL"}).status_code == 200
    fc1.post("/api/auth/change-password", json={"current_password": f1_pw, "new_password": "new-fac-password-1"})
    lv = fc1.post("/api/faculty-leave", json={"leave_type": "MEDICAL", "start_date": "2026-12-21", "end_date": "2026-12-21", "reason": "Fever"}).json()

    # Admin approves -> impacted classes returned with f3 suggested
    rev = ad.put(f"/api/faculty-leave/{lv['id']}/review", json={"action": "APPROVE", "comment": "Get well soon"})
    assert rev.status_code == 200, rev.text
    assert len(rev.json()["impacted_classes"]) == 1
    assert rev.json()["impacted_classes"][0]["suggestions"][0]["faculty_id"] == f3["id"]

    # Double-review rejected
    assert ad.put(f"/api/faculty-leave/{lv['id']}/review", json={"action": "REJECT"}).status_code == 409

    # Cross-institution isolation
    assert ot.get("/api/faculty-leave").json()["requests"] == []
    assert ot.put(f"/api/faculty-leave/{lv['id']}/review", json={"action": "REJECT"}).status_code == 404

    # Phase 9.6.1 regression: partially overlapping lectures (10:00-11:00 vs 10:30-11:30) exclude substitute
    f4 = ad.post("/api/faculty", json={"name": "Prof Partial", "email": "f4@lvcol.edu", "employee_id": "F-04", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    c_main = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f3["id"], "semester": 3, "division": "C", "room": "201", "schedule_time": "10:00 AM - 11:00 AM", "day_of_week": "Tuesday"}).json()
    ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f4["id"], "semester": 3, "division": "D", "room": "202", "schedule_time": "10:30 AM - 11:30 AM", "day_of_week": "Tuesday"})
    tue_sugs = [s["faculty_id"] for s in ad.get("/api/faculty-leave/suggest-substitutes", params={"class_id": c_main["id"], "date": "2026-12-22"}).json()["suggestions"]]
    assert f4["id"] not in tue_sugs

    # Phase 9.6.1 regression: faculty on approved leave cannot receive substitute assignment (409)
    assert ad.post("/api/substitutions", json={"class_id": c_main["id"], "substitute_faculty_id": f1["id"], "date": "2026-12-21"}).status_code == 409
    # Partial overlap substitute rejected (409)
    assert ad.post("/api/substitutions", json={"class_id": c_main["id"], "substitute_faculty_id": f4["id"], "date": "2026-12-22"}).status_code == 409

    # Phase 9.6.1 regression: cancelled lecture excluded & rescheduled lecture uses new_date
    fc3_res = ad.post("/api/faculty", json={"name": "Prof Cancel", "email": "f5@lvcol.edu", "employee_id": "F-05", "department_id": dept, "designation": "Professor"}).json()
    f5, f5_pw = fc3_res["faculty"], fc3_res["temp_password"]
    c_can = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f5["id"], "semester": 3, "division": "E", "room": "301", "schedule_time": "09:00 AM - 10:00 AM", "day_of_week": "Wednesday"}).json()
    ad.post("/api/lecture-overrides", json={"class_id": c_can["id"], "original_date": "2026-12-23", "status": "CANCELLED", "reason": "Seminar"})
    fc5 = TestClient(app)
    assert fc5.post("/api/auth/login", json={"identifier": "f5@lvcol.edu", "password": f5_pw, "role": "FACULTY", "institution_code": "LVCOL"}).status_code == 200
    fc5.post("/api/auth/change-password", json={"current_password": f5_pw, "new_password": "new-fac-password-5"})
    lv5 = fc5.post("/api/faculty-leave", json={"leave_type": "CASUAL", "start_date": "2026-12-23", "end_date": "2026-12-23", "reason": "Travel"}).json()
    rev5 = ad.put(f"/api/faculty-leave/{lv5['id']}/review", json={"action": "APPROVE"})
    assert rev5.status_code == 200
    assert rev5.json()["impacted_classes"] == []

    # Phase 9.6.1 regression: flush_queued_alerts processes FACULTY_LEAVE_STATUS notifications
    from unittest.mock import patch
    from app.db import transaction
    from app.services import flush_queued_alerts
    with patch("app.services.settings.smtp_host", "smtp.test.local"), patch("app.services.deliver_alert", return_value=("SENT", None)):
        flush_queued_alerts()
    with transaction(write=False) as conn:
        statuses = [r[0] for r in conn.execute("SELECT status FROM notifications WHERE channel = 'FACULTY_LEAVE_STATUS'").fetchall()]
    assert statuses and all(s == "SENT" for s in statuses)


def test_phase9_6_2_parent_notifications_and_date_aware_conflicts(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Conflict College", "code": "CFCL", "institution_type": "COLLEGE", "admin_name": "CF Admin", "admin_email": "admin@cfcl.edu", "admin_password": "password-cf-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@cfcl.edu", "password": "password-cf-1", "role": "ADMIN", "institution_code": "CFCL"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    sub = ad.post("/api/subjects", json={"name": "DBMS", "code": "DB301", "credits": 4, "department_id": dept, "semester": 3}).json()

    f_owner = ad.post("/api/faculty", json={"name": "Owner Prof", "email": "owner@cfcl.edu", "employee_id": "CF-01", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    f_wed_busy = ad.post("/api/faculty", json={"name": "Wed Busy", "email": "wed@cfcl.edu", "employee_id": "CF-02", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    f_mon_busy = ad.post("/api/faculty", json={"name": "Mon Busy", "email": "mon@cfcl.edu", "employee_id": "CF-03", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    f_extra = ad.post("/api/faculty", json={"name": "Extra Busy", "email": "ext@cfcl.edu", "employee_id": "CF-04", "department_id": dept, "designation": "Professor"}).json()["faculty"]
    f_cancelled = ad.post("/api/faculty", json={"name": "Cancel Free", "email": "can@cfcl.edu", "employee_id": "CF-05", "department_id": dept, "designation": "Professor"}).json()["faculty"]

    # Students: one with verified guardian_email, one without
    s_with_g = ad.post("/api/students", json={"name": "Stu Guardian", "email": "stu1@cfcl.edu", "roll_number": "1", "enrollment_number": "CFEN1", "department_id": dept, "semester": 3, "division": "A"}).json()["student"]
    s_no_g = ad.post("/api/students", json={"name": "Stu NoGuardian", "email": "stu2@cfcl.edu", "roll_number": "2", "enrollment_number": "CFEN2", "department_id": dept, "semester": 3, "division": "A"}).json()["student"]
    import json
    from app.db import transaction
    with transaction() as conn:
        conn.execute(
            "INSERT INTO students_details (person_id, institution_id, details) VALUES (?, ?, ?)",
            (s_with_g["id"], s_with_g["institution_id"], json.dumps({"guardian_email": "parent1@example.org"})),
        )

    # Cohort assignment & parent notification
    ca = ad.put("/api/cohort-assignments", json={"semester": 3, "division": "A", "department_id": dept, "faculty_id": f_owner["id"], "assignment_role": "CLASS_TEACHER"})
    assert ca.status_code == 200, ca.text
    ntf_res = ad.post(f"/api/cohort-assignments/{ca.json()['id']}/notify-parents", json={"subject": "PTM", "message": "Please attend PTM."})
    assert ntf_res.status_code == 200, ntf_res.text
    body = ntf_res.json()
    assert body["queued"] == 1
    assert body["skipped_missing_guardian"] == 1

    with transaction(write=False) as conn:
        rows = conn.execute("SELECT student_id, recipient, status, error FROM notifications WHERE channel = 'PARENT_COMMUNICATION'").fetchall()
    by_stu = {r[0]: (r[1], r[2], r[3]) for r in rows}
    assert by_stu[s_with_g["id"]][:2] == ("parent1@example.org", "QUEUED")
    assert by_stu[s_no_g["id"]][0] == ""
    assert by_stu[s_no_g["id"]][1] == "SKIPPED"
    assert "guardian" in (by_stu[s_no_g["id"]][2] or "").lower()
    assert all(r[1] not in ("stu1@cfcl.edu", "stu2@cfcl.edu") for r in rows)

    # 1. Monday lecture (2026-12-21) moved to Wednesday (2026-12-23) 10:00 AM - 11:00 AM
    c_moved = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f_owner["id"], "semester": 3, "division": "A", "room": "101", "schedule_time": "10:00 AM - 11:00 AM", "day_of_week": "Monday"}).json()
    # f_wed_busy teaches Wednesday 10:00-11:00; f_mon_busy teaches Monday 10:00-11:00 (free Wednesday)
    ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f_wed_busy["id"], "semester": 3, "division": "B", "room": "102", "schedule_time": "10:00 AM - 11:00 AM", "day_of_week": "Wednesday"})
    ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f_mon_busy["id"], "semester": 3, "division": "C", "room": "103", "schedule_time": "10:00 AM - 11:00 AM", "day_of_week": "Monday"})
    # f_cancelled has a Wednesday 10:00-11:00 class that is CANCELLED on 2026-12-23
    c_can = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f_cancelled["id"], "semester": 3, "division": "D", "room": "104", "schedule_time": "10:00 AM - 11:00 AM", "day_of_week": "Wednesday"}).json()
    ad.post("/api/lecture-overrides", json={"class_id": c_can["id"], "original_date": "2026-12-23", "status": "CANCELLED", "reason": "Holiday workshop"})
    # f_extra has an overlapping extra class on Wednesday 2026-12-23
    c_ext_base = ad.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": f_extra["id"], "semester": 3, "division": "E", "room": "105", "schedule_time": "03:00 PM - 04:00 PM", "day_of_week": "Friday"}).json()
    ex_res = ad.post("/api/extra-classes", json={"class_id": c_ext_base["id"], "date": "2026-12-23", "start_time": "10:15 AM", "end_time": "11:15 AM", "room": "105", "topic": "Makeup"})
    assert ex_res.status_code == 200, ex_res.text

    # Reschedule Monday lecture to Wednesday 2026-12-23
    ov_res = ad.post("/api/lecture-overrides", json={"class_id": c_moved["id"], "original_date": "2026-12-21", "status": "RESCHEDULED", "new_date": "2026-12-23", "new_schedule_time": "10:00 AM - 11:00 AM", "reason": "Rescheduled"})
    assert ov_res.status_code == 200, ov_res.text

    sug_ids = [s["faculty_id"] for s in ad.get("/api/faculty-leave/suggest-substitutes", params={"class_id": c_moved["id"], "date": "2026-12-23"}).json()["suggestions"]]
    assert f_mon_busy["id"] in sug_ids       # Free on Wednesday
    assert f_cancelled["id"] in sug_ids      # Cancelled Wednesday lecture -> no false conflict
    assert f_wed_busy["id"] not in sug_ids   # Busy on Wednesday
    assert f_extra["id"] not in sug_ids      # Overlapping extra class on Wednesday

    # POST /api/substitutions enforces the exact same date-aware rules
    assert ad.post("/api/substitutions", json={"class_id": c_moved["id"], "substitute_faculty_id": f_wed_busy["id"], "date": "2026-12-23"}).status_code == 409
    assert ad.post("/api/substitutions", json={"class_id": c_moved["id"], "substitute_faculty_id": f_extra["id"], "date": "2026-12-23"}).status_code == 409
    assert ad.post("/api/substitutions", json={"class_id": c_moved["id"], "substitute_faculty_id": f_mon_busy["id"], "date": "2026-12-23"}).status_code == 200
    assert ad.post("/api/substitutions", json={"class_id": c_moved["id"], "substitute_faculty_id": f_cancelled["id"], "date": "2026-12-23"}).status_code == 200
