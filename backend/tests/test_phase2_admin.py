"""Tests for Phase 2 admin endpoints (bulk student promotion)."""
from __future__ import annotations

from conftest import login


def test_promote_students_updates_semester_and_enrollments(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    state = admin.get("/api/state").json()
    sem3_students = [s for s in state["students"] if s["semester"] == 3][:2]
    assert len(sem3_students) == 2

    res = admin.post(
        "/api/students/promote",
        json={
            "student_ids": [s["id"] for s in sem3_students],
            "target_semester": 5,
            "target_division": "A",
            "replace_enrollments": True,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["promoted"] == 2
    assert data["enrolled"] > 0

    after = admin.get("/api/state").json()
    updated = {s["id"]: s for s in after["students"]}
    for s in sem3_students:
        assert updated[s["id"]]["semester"] == 5
        assert updated[s["id"]]["division"] == "A"
