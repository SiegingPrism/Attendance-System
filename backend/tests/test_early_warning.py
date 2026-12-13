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


def test_flush_queued_alerts_claims_rows_atomically(monkeypatch):
    delivered: list[str] = []

    def fake_deliver(to_email, subject, body, *, student_id=None, channel="EMAIL", idempotency_key=None):
        delivered.append(idempotency_key)
        return "SENT", None

    monkeypatch.setattr(services.settings, "alert_webhook_url", "https://example.invalid/hook")
    monkeypatch.setattr(services, "deliver_alert", fake_deliver)

    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO notifications(id, student_id, recipient, channel, subject, body, status, error, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("ntf-claim-1", "stu-1", "a@b.com", "EARLY_WARNING", "Sub", "Body", "QUEUED", None, db.now_iso()),
        )
        # Fresh SENDING claim (not expired) and stale SENDING claim (expired).
        conn.execute(
            "INSERT INTO notifications(id, student_id, recipient, channel, subject, body, status, error, created_at, claimed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("ntf-fresh-sending", "stu-1", "a@b.com", "EARLY_WARNING", "Sub", "Body", "SENDING", None, db.now_iso(), db.now_iso()),
        )
        conn.execute(
            "INSERT INTO notifications(id, student_id, recipient, channel, subject, body, status, error, created_at, claimed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("ntf-stale-sending", "stu-1", "a@b.com", "EARLY_WARNING", "Sub", "Body", "SENDING", None, db.now_iso(), "2020-01-01T00:00:00"),
        )

    item = [{"id": "ntf-claim-1", "student_id": "stu-1", "email": "a@b.com", "subject": "Sub", "body": "Body"}]
    services.flush_queued_alerts(item)
    # A second flush (e.g. startup recovery) with the same item must not re-deliver,
    # while an expired SENDING claim must be recovered with the same notification ID.
    services.flush_queued_alerts(item)
    services.flush_queued_alerts()

    assert delivered.count("ntf-claim-1") == 1
    assert delivered.count("ntf-stale-sending") == 1
    assert "ntf-fresh-sending" not in delivered
