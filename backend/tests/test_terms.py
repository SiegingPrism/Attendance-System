"""Tests for academic term management and active-term attendance/alert scoping."""
from __future__ import annotations

from datetime import date, timedelta

from conftest import login
from app.db import new_id, now_iso, transaction
from app.services import check_early_warnings


def test_term_crud_and_active_scoping(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")
    student = login(server, "EN202401", "password123", "STUDENT")

    # Non-admin cannot manage terms
    r = faculty.post("/api/terms", json={"name": "Unauthorized", "start_date": "2026-01-01", "end_date": "2026-05-01"})
    assert r.status_code == 403

    # Invalid date range rejected
    r = admin.post("/api/terms", json={"name": "Bad Dates", "start_date": "2026-06-01", "end_date": "2026-05-01"})
    assert r.status_code == 400

    today = date.today()
    t1_start = (today - timedelta(days=120)).isoformat()
    t1_end = (today - timedelta(days=10)).isoformat()
    t2_start = today.isoformat()
    t2_end = (today + timedelta(days=120)).isoformat()

    # Create Fall term as active, then update its name and close it
    r = admin.post("/api/terms", json={"name": "Fall 2026", "start_date": t1_start, "end_date": t1_end, "activate": True})
    assert r.status_code == 200, r.text
    term1 = r.json()
    assert term1["status"] == "ACTIVE"

    r = admin.put(f"/api/terms/{term1['id']}", json={"name": "Fall 2026 (Final)", "start_date": t1_start, "end_date": t1_end})
    assert r.status_code == 200
    assert r.json()["name"] == "Fall 2026 (Final)"

    r = admin.post(f"/api/terms/{term1['id']}/close")
    assert r.status_code == 200
    assert r.json()["status"] == "CLOSED"

    # Create Spring term as active
    r = admin.post("/api/terms", json={"name": "Spring 2027", "start_date": t2_start, "end_date": t2_end, "activate": True})
    assert r.status_code == 200, r.text
    term2 = r.json()
    assert term2["status"] == "ACTIVE"

    # /api/state exposes academic_terms
    st = admin.get("/api/state").json()
    term_ids = {t["id"] for t in st["academic_terms"]}
    assert term1["id"] in term_ids and term2["id"] in term_ids

    fac_id = faculty.get("/api/state").json()["me"]["faculty_id"]
    cls_id = next(c["id"] for c in st["classes"] if c["faculty_id"] == fac_id)
    stu_id = next(e["student_id"] for e in st["enrollments"] if e["class_id"] == cls_id)

    # Starting a session attaches the active term's id
    r = faculty.post("/api/sessions", json={"class_id": cls_id, "topic": "Term 2 Lecture", "mode": "QR"})
    assert r.status_code == 200, r.text
    sess = r.json()
    assert sess["term_id"] == term2["id"]
    assert faculty.post(f"/api/sessions/{sess['id']}/close").status_code == 200

    # Switch active term to a future term so no prior test sessions fall in it, and verify no warning fires from term1
    t3_start = (today + timedelta(days=30)).isoformat()
    t3_end = (today + timedelta(days=150)).isoformat()
    term3 = admin.post("/api/terms", json={"name": "Future Term", "start_date": t3_start, "end_date": t3_end, "activate": True}).json()

    # Insert 6 ABSENT records in closed term1 for stu_id
    with transaction() as conn:
        conn.execute("DELETE FROM notifications WHERE student_id = ?", (stu_id,))
        for i in range(6):
            old_sess_id = new_id("sess")
            conn.execute(
                "INSERT INTO sessions(id, class_id, faculty_id, start_time, end_time, status, mode, term_id) VALUES (?,?,?,?,?,?,?,?)",
                (old_sess_id, cls_id, st["faculty"][0]["id"], f"{t1_start}T09:00:00", f"{t1_start}T10:00:00", "CLOSED", "MANUAL", term1["id"]),
            )
            conn.execute(
                "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method) VALUES (?,?,?,?,?,?,?)",
                (new_id("rec"), old_sess_id, stu_id, cls_id, "ABSENT", f"{t1_start}T10:00:00", "MANUAL"),
            )
        # Active term3 has 0 lectures for stu_id, so early warning must NOT fire for stu_id
        check_early_warnings(conn, cls_id)
        stu_warn = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE student_id = ? AND channel = 'EARLY_WARNING'",
            (stu_id,),
        ).fetchone()[0]
        assert stu_warn == 0

    # Parent summary also scopes to the active term (does not count closed term1 absences)
    stu_state = student.get("/api/state").json()
    my_stu_id = stu_state["me"]["student_id"]
    r = student.post(f"/api/students/{my_stu_id}/parent-link", json={"label": "Parent"})
    assert r.status_code == 200
    token = r.json()["token"]
    summary = server.get(f"/api/parent/summary?token={token}").json()
    assert summary["overall"]["conducted"] == 0

    # Clean up terms so other tests remain unaffected
    with transaction() as conn:
        conn.execute("UPDATE sessions SET term_id = NULL WHERE term_id IN (?, ?, ?)", (term1["id"], term2["id"], term3["id"]))
        conn.execute("DELETE FROM academic_terms WHERE id IN (?, ?, ?)", (term1["id"], term2["id"], term3["id"]))


def test_semester_rollover_and_offline_sync_after_rollover(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")
    student = login(server, "EN202401", "password123", "STUDENT")

    today = date.today()
    t1_start = (today - timedelta(days=90)).isoformat()
    t1_end = (today - timedelta(days=2)).isoformat()
    t2_start = (today + timedelta(days=30)).isoformat()
    t2_end = (today + timedelta(days=150)).isoformat()

    term1 = admin.post("/api/terms", json={"name": "Old Term 2026", "start_date": t1_start, "end_date": t1_end, "activate": True}).json()
    st = admin.get("/api/state").json()
    fac_id = faculty.get("/api/state").json()["me"]["faculty_id"]
    cls = next(
        c for c in st["classes"]
        if c["faculty_id"] == fac_id and any(e["class_id"] == c["id"] for e in st["enrollments"])
    )
    stu_id = next(e["student_id"] for e in st["enrollments"] if e["class_id"] == cls["id"])
    stu_orig = next(s for s in st["students"] if s["id"] == stu_id)
    orig_sem, orig_div = stu_orig["semester"], stu_orig["division"]
    orig_enrollments = [e["class_id"] for e in st["enrollments"] if e["student_id"] == stu_id]

    # Record low attendance (6 absences) in old term
    old_session_ids: list[str] = []
    with transaction() as conn:
        conn.execute("DELETE FROM notifications WHERE student_id = ?", (stu_id,))
        for i in range(6):
            sid_sess = new_id("sess")
            old_session_ids.append(sid_sess)
            day = (today - timedelta(days=10 + i)).isoformat()
            conn.execute(
                "INSERT INTO sessions(id, class_id, faculty_id, start_time, end_time, status, mode, term_id) VALUES (?,?,?,?,?,?,?,?)",
                (sid_sess, cls["id"], fac_id, f"{day}T09:00:00", f"{day}T10:00:00", "CLOSED", "MANUAL", term1["id"]),
            )
            conn.execute(
                "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method) VALUES (?,?,?,?,?,?,?)",
                (new_id("rec"), sid_sess, stu_id, cls["id"], "ABSENT", f"{day}T10:00:00", "MANUAL"),
            )

    # Close old term and start new active term
    assert admin.post(f"/api/terms/{term1['id']}/close").status_code == 200
    term2 = admin.post("/api/terms", json={"name": "January-May 2027", "start_date": t2_start, "end_date": t2_end, "activate": True}).json()
    assert term2["status"] == "ACTIVE"

    # Offline roll call synced after rollover for a lecture date in term1 still belongs to term1
    offline_day = (today - timedelta(days=5)).isoformat()
    rc = faculty.post(
        "/api/roll-call",
        json={
            "class_id": cls["id"],
            "date": offline_day,
            "topic": "Offline Lecture",
            "roster": [{"student_id": stu_id, "status": "ABSENT"}],
            "request_id": f"offline-rollover-{new_id('req')}",
        },
    )
    assert rc.status_code == 200, rc.text
    synced_sess_id = rc.json()["session_id"]
    old_session_ids.append(synced_sess_id)
    after_sync_state = admin.get("/api/state").json()
    synced_sess = next(s for s in after_sync_state["sessions"] if s["id"] == synced_sess_id)
    assert synced_sess["term_id"] == term1["id"]

    # Promote student to a semester that has classes
    target_sem = next((c["semester"] for c in st["classes"] if c["semester"] != orig_sem and c["division"].upper() == orig_div.upper()), None)
    if target_sem is not None:
        prom = admin.post("/api/students/promote", json={"student_ids": [stu_id], "target_semester": target_sem, "target_division": orig_div, "replace_enrollments": True})
        assert prom.status_code == 200, prom.text

    # Old term records remain available in state for historical reports
    post_rollover = admin.get("/api/state").json()
    term1_records = [r for r in post_rollover["records"] if r["student_id"] == stu_id and r["session_id"] in set(old_session_ids)]
    assert len(term1_records) >= 7

    # New term starts empty and sends no warning based on old term marks
    with transaction() as conn:
        check_early_warnings(conn, cls["id"])
        stu_warnings = conn.execute(
            "SELECT COUNT(*) FROM notifications WHERE student_id = ? AND channel = 'EARLY_WARNING'",
            (stu_id,),
        ).fetchone()[0]
        assert stu_warnings == 0

    pt_res = admin.post(f"/api/students/{stu_id}/parent-link", json={"label": "Rollover Parent"})
    assert pt_res.status_code == 200
    parent_summary = server.get(f"/api/parent/summary?token={pt_res.json()['token']}").json()
    assert parent_summary["overall"]["conducted"] == 0

    # Restore student & clean up test data
    admin.post("/api/students/promote", json={"student_ids": [stu_id], "target_semester": orig_sem, "target_division": orig_div, "replace_enrollments": True})
    admin.put(f"/api/students/{stu_id}/enrollments", json={"class_ids": orig_enrollments})
    with transaction() as conn:
        for sid_sess in old_session_ids:
            conn.execute("DELETE FROM records WHERE session_id = ?", (sid_sess,))
            conn.execute("DELETE FROM sessions WHERE id = ?", (sid_sess,))
        conn.execute("DELETE FROM academic_terms WHERE id IN (?, ?)", (term1["id"], term2["id"]))
