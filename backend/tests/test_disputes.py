"""Tests for attendance dispute tracking: original mark, faculty response, and audit_log_id link."""
from __future__ import annotations

from datetime import date, timedelta

from conftest import login
from app.db import new_id, transaction


def test_dispute_tracking_and_audit_link(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")
    student = login(server, "EN202401", "password123", "STUDENT")

    st_admin = admin.get("/api/state").json()
    fac_id = faculty.get("/api/state").json()["me"]["faculty_id"]
    stu_id = student.get("/api/state").json()["me"]["student_id"]

    # Ensure stu_id is enrolled in a class taught by fac_id
    cls = next(c for c in st_admin["classes"] if c["faculty_id"] == fac_id)
    if not any(e["student_id"] == stu_id and e["class_id"] == cls["id"] for e in st_admin["enrollments"]):
        with transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO enrollments(id, student_id, class_id) VALUES (?,?,?)",
                (new_id("enr"), stu_id, cls["id"]),
            )

    # Create two closed sessions where stu_id is ABSENT
    today_str = date.today().isoformat()
    yest_str = (date.today() - timedelta(days=1)).isoformat()
    s1, s2 = new_id("sess"), new_id("sess")
    with transaction() as conn:
        for sid_sess, day in ((s1, today_str), (s2, yest_str)):
            conn.execute(
                "INSERT INTO sessions(id, class_id, faculty_id, start_time, end_time, status, mode) VALUES (?,?,?,?,?,?,?)",
                (sid_sess, cls["id"], fac_id, f"{day}T09:00:00", f"{day}T10:00:00", "CLOSED", "MANUAL"),
            )
            conn.execute(
                "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method) VALUES (?,?,?,?,?,?,?)",
                (new_id("rec"), sid_sess, stu_id, cls["id"], "ABSENT", f"{day}T10:00:00", "MANUAL"),
            )

    # Student submits two correction requests
    r1 = student.post("/api/corrections", json={"session_id": s1, "reason": "Was present in front row"})
    assert r1.status_code == 200, r1.text
    req1 = r1.json()
    assert req1["original_status"] == "ABSENT"
    assert req1["status"] == "PENDING"
    assert req1["audit_log_id"] is None

    r2 = student.post("/api/corrections", json={"session_id": s2, "reason": "Attended late"})
    assert r2.status_code == 200, r2.text
    req2 = r2.json()

    # Faculty approves req1 with custom response and declines req2 with custom response
    rev1 = faculty.post(f"/api/corrections/{req1['id']}/review", json={"status": "APPROVED", "comment": "Verified with seat chart"})
    assert rev1.status_code == 200, rev1.text
    aud1 = rev1.json()["audit_log_id"]
    assert aud1

    rev2 = faculty.post(f"/api/corrections/{req2['id']}/review", json={"status": "REJECTED", "comment": "Arrived after roll call"})
    assert rev2.status_code == 200, rev2.text
    aud2 = rev2.json()["audit_log_id"]
    assert aud2

    # Student sees status, faculty_comment, original_status, and audit_log_id
    stu_state = student.get("/api/state").json()
    by_id = {c["id"]: c for c in stu_state["correction_requests"]}
    assert by_id[req1["id"]]["status"] == "APPROVED"
    assert by_id[req1["id"]]["faculty_comment"] == "Verified with seat chart"
    assert by_id[req1["id"]]["audit_log_id"] == aud1
    assert by_id[req2["id"]]["status"] == "REJECTED"
    assert by_id[req2["id"]]["faculty_comment"] == "Arrived after roll call"
    assert by_id[req2["id"]]["audit_log_id"] == aud2

    # Approved correction updated the record to PRESENT and links to real audit_logs entry
    rec1 = next(r for r in stu_state["records"] if r["session_id"] == s1 and r["student_id"] == stu_id)
    assert rec1["status"] == "PRESENT"
    aud_logs = admin.get("/api/audit-logs").json()["audit_logs"]
    assert any(a["id"] == aud1 and a["action"] == "CORRECTION_APPROVED" for a in aud_logs)
    assert any(a["id"] == aud2 and a["action"] == "CORRECTION_REJECTED" for a in aud_logs)

    # Cleanup
    with transaction() as conn:
        conn.execute("DELETE FROM correction_requests WHERE id IN (?, ?)", (req1["id"], req2["id"]))
        conn.execute("DELETE FROM records WHERE session_id IN (?, ?)", (s1, s2))
        conn.execute("DELETE FROM sessions WHERE id IN (?, ?)", (s1, s2))
