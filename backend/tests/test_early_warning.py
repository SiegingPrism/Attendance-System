"""Regression tests for automated early-warning notifications."""
from __future__ import annotations

from conftest import login

from app import db, services


def test_early_warning_100_percent_threshold_no_zero_division(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")

    # Set threshold to 100% (1.0) — previously caused ZeroDivisionError in check_early_warnings.
    r = admin.put("/api/settings", json={"min_attendance_threshold": 1.0})
    assert r.status_code == 200

    try:
        # Pick EMP-101's first class from /api/state; enrolled students below 100% should get queued without error.
        class_id = faculty.get("/api/state").json()["classes"][0]["id"]
        s = faculty.post("/api/sessions", json={"class_id": class_id, "mode": "QR"})
        assert s.status_code == 200, s.text
        sid = s.json()["id"]

        closed = faculty.post(f"/api/sessions/{sid}/close")
        assert closed.status_code == 200, closed.text

        with db.transaction(write=False) as conn:
            count_first = conn.execute(
                "SELECT COUNT(*) FROM notifications WHERE channel = 'EARLY_WARNING'"
            ).fetchone()[0]
        assert count_first > 0

        # Closing another session within 7 days must not duplicate warnings for the same students.
        with db.transaction() as conn:
            queued_again = services.check_early_warnings(conn, class_id)
        assert queued_again == 0
    finally:
        admin.put("/api/settings", json={"min_attendance_threshold": 0.75})
