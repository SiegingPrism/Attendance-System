"""Tests for room, instructor, and student-group timetable conflict detection."""
from __future__ import annotations

from conftest import login


def test_timetable_conflict_detection(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    st = admin.get("/api/state").json()
    existing = next(c for c in st["classes"] if (c.get("day_of_week") or "").strip() and (c.get("schedule_time") or "").strip())

    # Candidate sharing day, overlapping time, same room, same instructor, and same semester+division
    r = admin.post(
        "/api/classes/check-conflicts",
        json={
            "classes": [
                {
                    "subject_id": existing["subject_id"],
                    "faculty_id": existing["faculty_id"],
                    "semester": existing["semester"],
                    "division": existing["division"],
                    "room": existing["room"] or "Room 402",
                    "schedule_time": existing["schedule_time"],
                    "day_of_week": existing["day_of_week"],
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    types = {c["type"] for c in r.json()["conflicts"]}
    assert "INSTRUCTOR" in types
    assert "STUDENT_GROUP" in types
    if (existing.get("room") or "").strip():
        assert "ROOM" in types

    # Excluding the class itself should not report self-conflict against existing["id"]
    r_self = admin.post(
        "/api/classes/check-conflicts",
        json={
            "exclude_class_id": existing["id"],
            "classes": [
                {
                    "subject_id": existing["subject_id"],
                    "faculty_id": existing["faculty_id"],
                    "semester": existing["semester"],
                    "division": existing["division"],
                    "room": existing["room"] or "",
                    "schedule_time": existing["schedule_time"],
                    "day_of_week": existing["day_of_week"],
                }
            ],
        },
    )
    assert r_self.status_code == 200
    assert not any(c["other_class_id"] == existing["id"] for c in r_self.json()["conflicts"])

    # Non-overlapping late-night slot reports 0 conflicts
    r_ok = admin.post(
        "/api/classes/check-conflicts",
        json={
            "classes": [
                {
                    "subject_id": existing["subject_id"],
                    "faculty_id": existing["faculty_id"],
                    "semester": existing["semester"],
                    "division": existing["division"],
                    "room": "Room Z999",
                    "schedule_time": "10:00 PM - 11:00 PM",
                    "day_of_week": existing["day_of_week"],
                }
            ]
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["conflicts"] == []

    # GET /api/classes/conflicts returns valid structure
    r_list = admin.get("/api/classes/conflicts")
    assert r_list.status_code == 200
    assert "conflicts" in r_list.json()

    # Candidate-to-candidate conflicts within the same bulk upload report spreadsheet row numbers
    r_bulk = admin.post(
        "/api/classes/check-conflicts",
        json={
            "classes": [
                {
                    "subject_id": existing["subject_id"],
                    "faculty_id": existing["faculty_id"],
                    "semester": 8,
                    "division": "Z",
                    "room": "Room 888",
                    "schedule_time": "08:00 AM - 09:00 AM",
                    "day_of_week": "Sunday",
                },
                {
                    "subject_id": existing["subject_id"],
                    "faculty_id": existing["faculty_id"],
                    "semester": 8,
                    "division": "Z",
                    "room": "Room 888",
                    "schedule_time": "08:30 AM - 09:30 AM",
                    "day_of_week": "Sunday",
                },
            ]
        },
    )
    assert r_bulk.status_code == 200, r_bulk.text
    bulk_cfs = r_bulk.json()["conflicts"]
    assert any(c.get("row_a") == 2 and c.get("row_b") == 3 and c["type"] == "ROOM" for c in bulk_cfs)
    assert any(c.get("row_a") == 2 and c.get("row_b") == 3 and c["type"] == "INSTRUCTOR" for c in bulk_cfs)
    assert any(c.get("row_a") == 2 and c.get("row_b") == 3 and c["type"] == "STUDENT_GROUP" for c in bulk_cfs)
