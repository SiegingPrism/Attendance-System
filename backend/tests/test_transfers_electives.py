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
        conn.execute("DELETE FROM enrollment_suspensions WHERE student_id = ? AND class_id = ?", (stu_id, from_cls["id"]))
        conn.execute("DELETE FROM enrollments WHERE student_id = ? AND class_id IN (?, ?)", (stu_id, to_cls["id"], elec_cls["id"]))


def test_historical_manual_correction_and_multiple_temp_transfers(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    student = login(server, "EN202401", "password123", "STUDENT")
    st = admin.get("/api/state").json()
    stu_id = student.get("/api/state").json()["me"]["student_id"]
    enrolled_ids = {e["class_id"] for e in st["enrollments"] if e["student_id"] == stu_id}
    from_cls = next(c for c in st["classes"] if c["id"] in enrolled_ids)
    others = [c for c in st["classes"] if c["id"] not in enrolled_ids]
    to_cls1 = others[0]
    to_cls2 = others[1] if len(others) > 1 else others[0]

    today = date.today()
    past_day = (today - timedelta(days=10)).isoformat()
    t1_start = (today - timedelta(days=5)).isoformat()
    t1_end = (today - timedelta(days=2)).isoformat()
    t2_start = (today + timedelta(days=2)).isoformat()
    t2_end = (today + timedelta(days=6)).isoformat()

    # Create a historical ABSENT session on past_day before any transfer
    hist_sess_id = new_id("sess")
    with transaction() as conn:
        conn.execute(
            "INSERT INTO sessions(id, class_id, faculty_id, start_time, end_time, status, mode) VALUES (?,?,?,?,?,?,?)",
            (hist_sess_id, from_cls["id"], from_cls["faculty_id"], f"{past_day}T09:00:00", f"{past_day}T10:00:00", "CLOSED", "MANUAL"),
        )
        conn.execute(
            "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method) VALUES (?,?,?,?,?,?,?)",
            (new_id("rec"), hist_sess_id, stu_id, from_cls["id"], "ABSENT", f"{past_day}T10:00:00", "MANUAL"),
        )

    # Permanent transfer effective today: student is no longer in from_cls today
    assert admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls1["id"], "effective_date": today.isoformat()},
    ).status_code == 200

    # Student can still request correction for past_day session, and admin/faculty can manually mark it
    corr = student.post("/api/corrections", json={"session_id": hist_sess_id, "reason": "Present before transfer"})
    assert corr.status_code == 200, corr.text
    man = admin.put(
        "/api/records",
        json={"session_id": hist_sess_id, "student_id": stu_id, "status": "PRESENT"},
    )
    assert man.status_code == 200, man.text

    # Restore source enrollment, then schedule TWO separate temporary transfers from from_cls
    with transaction() as conn:
        conn.execute("UPDATE enrollments SET effective_to = NULL WHERE student_id = ? AND class_id = ?", (stu_id, from_cls["id"]))
        conn.execute("DELETE FROM enrollments WHERE student_id = ? AND class_id = ?", (stu_id, to_cls1["id"]))

    assert admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls1["id"], "effective_date": t1_start, "end_date": t1_end},
    ).status_code == 200
    assert admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls2["id"], "effective_date": t2_start, "end_date": t2_end},
    ).status_code == 200

    # Late offline roll call during the FIRST transfer window still sees stu_id suspended from from_cls
    late_rc = admin.post(
        "/api/roll-call",
        json={
            "class_id": from_cls["id"],
            "date": t1_start,
            "topic": "Late sync during first transfer",
            "roster": [{"student_id": stu_id, "status": "PRESENT"}],
            "request_id": f"late-t1-{new_id('r')}",
        },
    )
    assert late_rc.status_code == 200
    assert late_rc.json()["recorded_count"] == 0

    # Cleanup
    with transaction() as conn:
        conn.execute("DELETE FROM correction_requests WHERE id = ?", (corr.json()["id"],))
        conn.execute("DELETE FROM records WHERE session_id IN (?, ?)", (hist_sess_id, late_rc.json()["session_id"]))
        conn.execute("DELETE FROM sessions WHERE id IN (?, ?)", (hist_sess_id, late_rc.json()["session_id"]))
        conn.execute("DELETE FROM enrollment_suspensions WHERE student_id = ? AND class_id = ?", (stu_id, from_cls["id"]))
        conn.execute("DELETE FROM enrollment_periods WHERE student_id = ?", (stu_id,))
        conn.execute("DELETE FROM enrollments WHERE student_id = ? AND class_id IN (?, ?)", (stu_id, to_cls1["id"], to_cls2["id"]))


def test_two_temporary_transfers_to_same_destination_class(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    st = admin.get("/api/state").json()
    stu_id = st["students"][0]["id"]
    enrolled_ids = {e["class_id"] for e in st["enrollments"] if e["student_id"] == stu_id}
    from_cls = next(c for c in st["classes"] if c["id"] in enrolled_ids)
    to_cls = next(c for c in st["classes"] if c["id"] not in enrolled_ids)

    today = date.today()
    t1_start = (today - timedelta(days=20)).isoformat()
    t1_end = (today - timedelta(days=15)).isoformat()
    gap_day = (today - timedelta(days=10)).isoformat()
    t2_start = (today - timedelta(days=5)).isoformat()
    t2_end = (today + timedelta(days=5)).isoformat()

    assert admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls["id"], "effective_date": t1_start, "end_date": t1_end},
    ).status_code == 200
    assert admin.post(
        f"/api/students/{stu_id}/transfer",
        json={"from_class_id": from_cls["id"], "to_class_id": to_cls["id"], "effective_date": t2_start, "end_date": t2_end},
    ).status_code == 200

    # Late roll call from the first visit still includes stu_id
    rc1 = admin.post(
        "/api/roll-call",
        json={"class_id": to_cls["id"], "date": t1_start, "topic": "Visit 1", "roster": [{"student_id": stu_id, "status": "PRESENT"}], "request_id": f"v1-{new_id('r')}"},
    )
    assert rc1.status_code == 200 and rc1.json()["recorded_count"] == 1

    # Gap between visits excludes stu_id from destination class
    rc_gap = admin.post(
        "/api/roll-call",
        json={"class_id": to_cls["id"], "date": gap_day, "topic": "Gap", "roster": [{"student_id": stu_id, "status": "PRESENT"}], "request_id": f"gap-{new_id('r')}"},
    )
    assert rc_gap.status_code == 200 and rc_gap.json()["recorded_count"] == 0

    # Second visit includes stu_id
    rc2 = admin.post(
        "/api/roll-call",
        json={"class_id": to_cls["id"], "date": t2_start, "topic": "Visit 2", "roster": [{"student_id": stu_id, "status": "PRESENT"}], "request_id": f"v2-{new_id('r')}"},
    )
    assert rc2.status_code == 200 and rc2.json()["recorded_count"] == 1

    # Cleanup
    sids = [rc1.json()["session_id"], rc_gap.json()["session_id"], rc2.json()["session_id"]]
    with transaction() as conn:
        for s in sids:
            conn.execute("DELETE FROM records WHERE session_id = ?", (s,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (s,))
        conn.execute("DELETE FROM enrollment_suspensions WHERE student_id = ? AND class_id = ?", (stu_id, from_cls["id"]))
        conn.execute("DELETE FROM enrollment_periods WHERE student_id = ? AND class_id = ?", (stu_id, to_cls["id"]))
