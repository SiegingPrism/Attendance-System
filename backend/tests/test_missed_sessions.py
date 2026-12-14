"""Tests for admin missed-session report, holiday/cancellation exclusions, and instructor follow-up."""
from __future__ import annotations

from datetime import date, timedelta

from conftest import login
from app.db import new_id, transaction


def test_missed_sessions_exclusions_and_followup(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")

    # Non-admin rejected
    assert faculty.get("/api/admin/missed-sessions").status_code == 403

    st = admin.get("/api/state").json()
    cls = next(c for c in st["classes"] if (c.get("day_of_week") or "").strip())
    fac_id = cls["faculty_id"]

    # Pick a date in the last 7 days matching cls["day_of_week"]
    today = date.today()
    weekday_tokens = (("mon", "monday"), ("tue", "tuesday"), ("wed", "wednesday"), ("thu", "thursday"), ("fri", "friday"), ("sat", "saturday"), ("sun", "sunday"))
    dow_raw = cls["day_of_week"].lower()
    target_day = None
    for offset in range(7):
        d = today - timedelta(days=offset)
        short_tok, full_tok = weekday_tokens[d.weekday()]
        if dow_raw in ("daily", "today", "everyday", "all") or short_tok in dow_raw or full_tok in dow_raw:
            target_day = d.isoformat()
            break
    assert target_day is not None

    # Ensure no closed session on target_day for cls["id"]
    with transaction() as conn:
        saved_sessions = conn.execute(
            "SELECT * FROM sessions WHERE class_id = ? AND substr(start_time, 1, 10) = ?",
            (cls["id"], target_day),
        ).fetchall()
        conn.execute(
            "DELETE FROM sessions WHERE class_id = ? AND substr(start_time, 1, 10) = ?",
            (cls["id"], target_day),
        )
        records_before = conn.execute("SELECT COUNT(*) FROM records WHERE class_id = ?", (cls["id"],)).fetchone()[0]

    res = admin.get("/api/admin/missed-sessions?days=7")
    assert res.status_code == 200, res.text
    items = res.json()["items"]
    match = next((it for it in items if it["class_id"] == cls["id"] and it["date"] == target_day), None)
    assert match is not None
    assert match["faculty_id"] == fac_id
    assert match["status"] == "UNRECORDED"

    # Unrecorded lecture must NOT create student absences
    with transaction() as conn:
        records_after = conn.execute("SELECT COUNT(*) FROM records WHERE class_id = ?", (cls["id"],)).fetchone()[0]
        assert records_after == records_before

    # Follow-up logs audit and succeeds
    fu = admin.post(
        "/api/admin/missed-sessions/follow-up",
        json={"class_id": cls["id"], "date": target_day, "faculty_id": fac_id},
    )
    assert fu.status_code == 200, fu.text
    assert fu.json()["ok"] is True

    # Marking cancelled excludes it from missed-sessions
    canc = admin.post(
        "/api/admin/missed-sessions/cancel",
        json={"class_id": cls["id"], "date": target_day, "reason": "Instructor conference"},
    )
    assert canc.status_code == 200
    items_after_cancel = admin.get("/api/admin/missed-sessions?days=7").json()["items"]
    assert not any(it["class_id"] == cls["id"] and it["date"] == target_day for it in items_after_cancel)

    # Holiday on another day also excludes missed sessions on that day
    hol_id = new_id("evt")
    with transaction() as conn:
        conn.execute("DELETE FROM cancelled_lectures WHERE class_id = ? AND date = ?", (cls["id"], target_day))
        conn.execute(
            "INSERT INTO academic_events(id, title, description, start_date, end_date, type, affects_attendance, created_by) VALUES (?,?,?,?,?,?,?,?)",
            (hol_id, "Public Holiday", "", target_day, target_day, "HOLIDAY", 1, "Admin"),
        )
    items_on_holiday = admin.get("/api/admin/missed-sessions?days=7").json()["items"]
    assert not any(it["date"] == target_day for it in items_on_holiday)

    # Cleanup
    with transaction() as conn:
        conn.execute("DELETE FROM academic_events WHERE id = ?", (hol_id,))
        for s in saved_sessions:
            cols = ", ".join(s.keys())
            qs = ", ".join("?" for _ in s.keys())
            conn.execute(f"INSERT OR IGNORE INTO sessions({cols}) VALUES ({qs})", tuple(s))
