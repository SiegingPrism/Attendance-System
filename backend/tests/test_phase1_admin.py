"""Tests for faculty bulk import and attendance audit logs."""
from __future__ import annotations

from conftest import login


def test_bulk_import_faculty(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    res = admin.post(
        "/api/faculty/bulk",
        json={
            "faculty": [
                {"name": "Dr. Bulk One", "email": "bulk.one@college.edu", "department_id": "dept-ce"},
                {"name": "Dr. Duplicate", "email": "bulk.one@college.edu", "department_id": "dept-ce"},
            ]
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["added"] == 1
    assert data["skipped"] == 1
    assert len(data["credentials"]) == 1


def test_audit_logs_recorded_on_manual_mark(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")

    state = faculty.get("/api/state").json()
    class_id = state["classes"][0]["id"]
    student_id = next(e["student_id"] for e in state["enrollments"] if e["class_id"] == class_id)

    sess = faculty.post("/api/sessions", json={"class_id": class_id, "mode": "QR"}).json()
    mark = faculty.put("/api/records", json={"session_id": sess["id"], "student_id": student_id, "status": "LATE"})
    assert mark.status_code == 200, mark.text

    faculty.post(f"/api/sessions/{sess['id']}/close")

    logs = admin.get("/api/audit-logs").json()["audit_logs"]
    actions = [l["action"] for l in logs]
    assert "MANUAL_MARK" in actions
    assert "SESSION_CLOSED" in actions


def test_roll_call_logs_per_student_audit_entries(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")

    state = faculty.get("/api/state").json()
    class_id = state["classes"][0]["id"]
    enrolled = [e["student_id"] for e in state["enrollments"] if e["class_id"] == class_id]
    assert len(enrolled) >= 3

    # Submit a partial roster (first 2 students only); remaining enrolled students should be logged as ABSENT/EXCUSED.
    res = faculty.post(
        "/api/roll-call",
        json={
            "class_id": class_id,
            "date": "2026-12-13",
            "roster": [
                {"student_id": enrolled[0], "status": "PRESENT"},
                {"student_id": enrolled[1], "status": "ABSENT"},
            ],
        },
    )
    assert res.status_code == 200, res.text
    sid = res.json()["session_id"]

    logs = [l for l in admin.get("/api/audit-logs").json()["audit_logs"] if l["session_id"] == sid]
    per_student = {l["student_id"]: l["new_status"] for l in logs if l["action"] == "ROLL_CALL_MARK"}
    assert per_student[enrolled[0]] == "PRESENT"
    assert per_student[enrolled[1]] == "ABSENT"
    for omitted_id in enrolled[2:]:
        assert per_student[omitted_id] in ("ABSENT", "EXCUSED")
    assert any(l["action"] == "ROLL_CALL" for l in logs)


def test_roll_call_idempotent_with_request_id(server):
    faculty = login(server, "EMP-101", "password123", "FACULTY")
    state = faculty.get("/api/state").json()
    class_id = state["classes"][0]["id"]
    student_id = next(e["student_id"] for e in state["enrollments"] if e["class_id"] == class_id)

    payload = {
        "class_id": class_id,
        "date": "2026-12-13",
        "roster": [{"student_id": student_id, "status": "PRESENT"}],
        "request_id": "req-offline-retry-123",
    }
    r1 = faculty.post("/api/roll-call", json=payload)
    assert r1.status_code == 200, r1.text
    r2 = faculty.post("/api/roll-call", json=payload)
    assert r2.status_code == 200, r2.text
    assert r2.json()["session_id"] == r1.json()["session_id"]
    assert r2.json().get("deduplicated") is True
