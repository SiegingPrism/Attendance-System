"""Tests for temporary student transfers and electives with effective dates."""
from __future__ import annotations

from datetime import date, timedelta

from conftest import login
from app.db import new_id, transaction


def test_temporary_transfer_and_elective_effective_dates(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    st = admin.get("/api/state").json()
    fac = st["faculty"][0]

    # Pick a student and two classes (one they are enrolled in, one they are not)
    stu = st["students"][0]
    stu_id = stu["id"]
    enrolled_ids = {e["class_id"] for e in st["enrollments"] if e["student_id"] == stu_id}
    from_cls = next(c for c in st["classes"] if c["id"] in enrolled_ids)
    to_cls = next(c for c in st["classes"] if c["id"] not in enrolled_ids)

    today = date.today()
    past_day = (today - timedelta(days=5)).isoformat()
    eff_day = today.isoformat()
    end_day = (today + timedelta(days=30)).isoformat()

    # Transfer stu_id from from_cls -> to_cls starting today
    r = admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls["id"], "effective_date": eff_day, "end_date": end_day},
    )
    assert r.status_code == 200, r.text

    # Past roll call on from_cls (before effective_date) still includes stu_id in from_cls roster
    rc_past = admin.post(
        "/api/roll-call",
        json={
            "class_id": from_cls["id"],
            "date": past_day,
            "topic": "Before transfer",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"past-xfer-{new_id('r')}",
        },
    )
    assert rc_past.status_code == 200, rc_past.text
    assert rc_past.json()["recorded_count"] == 1

    # Roll call today on from_cls excludes stu_id (transferred out), while to_cls includes stu_id
    rc_now_from = admin.post(
        "/api/roll-call",
        json={
            "class_id": from_cls["id"],
            "date": eff_day,
            "topic": "After transfer",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"now-from-{new_id('r')}",
        },
    )
    assert rc_now_from.status_code == 200
    assert rc_now_from.json()["recorded_count"] == 0

    rc_now_to = admin.post(
        "/api/roll-call",
        json={
            "class_id": to_cls["id"],
            "date": eff_day,
            "topic": "In new section",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"now-to-{new_id('r')}",
        },
    )
    assert rc_now_to.status_code == 200
    assert rc_now_to.json()["recorded_count"] == 1

    # After end_date, source enrollment automatically resumes and destination enrollment expires
    after_end_day = (today + timedelta(days=31)).isoformat()
    rc_resumed = admin.post(
        "/api/roll-call",
        json={
            "class_id": from_cls["id"],
            "date": after_end_day,
            "topic": "Resumed in source section",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"resumed-{new_id('r')}",
        },
    )
    assert rc_resumed.status_code == 200
    assert rc_resumed.json()["recorded_count"] == 1

    rc_expired_to = admin.post(
        "/api/roll-call",
        json={
            "class_id": to_cls["id"],
            "date": after_end_day,
            "topic": "Expired in destination",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"expired-to-{new_id('r')}",
        },
    )
    assert rc_expired_to.status_code == 200
    assert rc_expired_to.json()["recorded_count"] == 0

    # Enroll in an elective with effective dates
    elec_cls = next((c for c in st["classes"] if c["id"] not in enrolled_ids and c["id"] != to_cls["id"]), to_cls)
    r_el = admin.post(
        f"/api/students/{stu_id}/elective",
        json={"class_id": elec_cls["id"], "effective_from": eff_day, "effective_to": end_day},
    )
    assert r_el.status_code == 200, r_el.text

    # Cleanup test enrollments & sessions
    sess_ids = [
        rc_past.json()["session_id"],
        rc_now_from.json()["session_id"],
        rc_now_to.json()["session_id"],
        rc_resumed.json()["session_id"],
        rc_expired_to.json()["session_id"],
    ]
    with transaction() as conn:
        for sid_s in sess_ids:
            conn.execute("DELETE FROM records WHERE session_id = ?", (sid_s,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (sid_s,))
        conn.execute(
            "UPDATE enrollments SET effective_to = NULL, suspended_from = NULL, suspended_to = NULL WHERE student_id = ? AND class_id = ?",
            (stu_id, from_cls["id"]),
        )
        conn.execute("DELETE FROM enrollments WHERE student_id = ? AND class_id IN (?, ?)", (stu_id, to_cls["id"], elec_cls["id"]))
