"""Phase 9.1 tests: flexible attendance modes, policies, HALF_DAY credit, and legacy records migration."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_1_policies_and_half_day_credit(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    # Create School (defaults to DAILY + allow_half_day=True) and College (defaults to LECTURE + allow_half_day=False)
    sc_res = sa.post(
        "/api/super-admin/institutions",
        json={"name": "Policy School", "code": "POLSCH", "institution_type": "SCHOOL", "admin_name": "PS Admin", "admin_email": "admin@polsch.edu", "admin_password": "pol-password-1"},
    )
    assert sc_res.status_code == 200, sc_res.text
    co_res = sa.post(
        "/api/super-admin/institutions",
        json={"name": "Policy College", "code": "POLCOL", "institution_type": "COLLEGE", "admin_name": "PC Admin", "admin_email": "admin@polcol.edu", "admin_password": "pol-password-1"},
    )
    assert co_res.status_code == 200, co_res.text

    ps = TestClient(app)
    assert ps.post("/api/auth/login", json={"identifier": "admin@polsch.edu", "password": "pol-password-1", "role": "ADMIN", "institution_code": "POLSCH"}).status_code == 200
    pc = TestClient(app)
    assert pc.post("/api/auth/login", json={"identifier": "admin@polcol.edu", "password": "pol-password-1", "role": "ADMIN", "institution_code": "POLCOL"}).status_code == 200

    # Verify independent defaults
    assert ps.get("/api/policies").json()["attendance_mode"] == "DAILY"
    assert ps.get("/api/policies").json()["allow_half_day"] is True
    assert pc.get("/api/policies").json()["attendance_mode"] == "LECTURE"
    assert pc.get("/api/policies").json()["allow_half_day"] is False

    # Configure School A policy: HALF_DAY = 0.5, LATE = 0.5
    upd = ps.put(
        "/api/policies",
        json={
            "attendance_mode": "DAILY",
            "allow_half_day": True,
            "half_day_credit": 0.5,
            "late_grace_minutes": 15,
            "late_credit": 0.5,
            "excused_counts_as_present": True,
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["late_credit"] == 0.5

    # Create subject, class, student in School & College
    s_sub = ps.post("/api/subjects", json={"name": "Daily Roll", "code": "DAILY-1", "credits": 0, "department_id": "dept-gen", "semester": 5}).json()
    s_cls = ps.post("/api/classes", json={"subject_id": s_sub["id"], "faculty_id": "", "semester": 5, "division": "A", "room": "101", "schedule_time": "08:30", "day_of_week": "MON"}).json()
    s_stu_res = ps.post("/api/students", json={"name": "School Kid", "roll_number": "01", "enrollment_number": "PS-01", "semester": 5, "division": "A"}).json()
    s_stu = s_stu_res["student"]
    s_stu_pw = s_stu_res["temp_password"]

    c_sub = pc.post("/api/subjects", json={"name": "Physics", "code": "PHY-1", "credits": 4, "department_id": "dept-ce", "semester": 3}).json()
    c_cls = pc.post("/api/classes", json={"subject_id": c_sub["id"], "faculty_id": "", "semester": 3, "division": "A", "room": "201", "schedule_time": "09:00", "day_of_week": "MON"}).json()
    c_stu = pc.post("/api/students", json={"name": "College Kid", "roll_number": "01", "enrollment_number": "PC-01", "semester": 3, "division": "A"}).json()["student"]

    # College rejects HALF_DAY when allow_half_day is False
    rc_bad = pc.post(
        "/api/roll-call",
        json={"class_id": c_cls["id"], "date": "2026-12-19", "topic": "Lecture 1", "roster": [{"student_id": c_stu["id"], "status": "HALF_DAY"}]},
    )
    assert rc_bad.status_code == 400

    # School records PRESENT (1.0), HALF_DAY (0.5), LATE (0.5), ABSENT (0.0) => 2.0 / 4 = 50.0%
    for day, status in (("2026-12-15", "PRESENT"), ("2026-12-16", "HALF_DAY"), ("2026-12-17", "LATE"), ("2026-12-18", "ABSENT")):
        rc = ps.post(
            "/api/roll-call",
            json={"class_id": s_cls["id"], "date": day, "topic": f"Day {day}", "roster": [{"student_id": s_stu["id"], "status": status}]},
        )
        assert rc.status_code == 200, rc.text

    tok = ps.post(f"/api/students/{s_stu['id']}/parent-link", json={"label": "Parent"}).json()["token"]
    summary = TestClient(app).get("/api/parent/summary", params={"token": tok}).json()
    assert summary["overall"]["conducted"] == 4
    assert summary["overall"]["attended"] == 2.0
    assert summary["overall"]["percentage"] == 50.0

    # Verify roll call persisted DAILY session_type and blocks duplicate DAILY on the same class/date.
    from app.db import transaction
    with transaction(write=False) as conn:
        st_row = conn.execute(
            "SELECT session_type FROM sessions WHERE class_id = ? AND substr(start_time, 1, 10) = '2026-12-15'",
            (s_cls["id"],),
        ).fetchone()
        assert st_row[0] == "DAILY"

    dup_rc = ps.post(
        "/api/roll-call",
        json={"class_id": s_cls["id"], "date": "2026-12-15", "topic": "Duplicate", "roster": [{"student_id": s_stu["id"], "status": "PRESENT"}]},
    )
    assert dup_rc.status_code == 409, dup_rc.text

    # Verify explicit session_type override ('PERIOD') persists on QR session creation.
    sess_res = ps.post(
        "/api/sessions",
        json={"class_id": s_cls["id"], "mode": "QR", "session_type": "PERIOD", "topic": "Period 2"},
    )
    assert sess_res.status_code == 200, sess_res.text
    assert sess_res.json()["session_type"] == "PERIOD"
    sess_id = sess_res.json()["id"]
    with transaction(write=False) as conn:
        assert conn.execute("SELECT session_type FROM sessions WHERE id = ?", (sess_id,)).fetchone()[0] == "PERIOD"

    # Verify late grace period marks QR check-in as LATE once elapsed time exceeds late_grace_minutes (15m).
    from datetime import datetime, timedelta
    old_start = (datetime.now() - timedelta(minutes=30)).isoformat(timespec="seconds")
    with transaction() as conn:
        conn.execute("UPDATE sessions SET start_time = ? WHERE id = ?", (old_start, sess_id))
    qr_payload = ps.get(f"/api/sessions/{sess_id}/qr").json()["payload"]
    s_client = TestClient(app)
    assert s_client.post(
        "/api/auth/login",
        json={"identifier": s_stu["email"], "password": s_stu_pw, "role": "STUDENT", "institution_code": "POLSCH"},
    ).status_code == 200
    s_client.post("/api/auth/change-password", json={"current_password": s_stu_pw, "new_password": "student-new-pass-1"})
    checkin = s_client.post("/api/attendance/qr", json={"payload": qr_payload})
    assert checkin.status_code == 200, checkin.text
    assert checkin.json()["status"] == "LATE"
    with transaction(write=False) as conn:
        assert conn.execute("SELECT status FROM records WHERE session_id = ? AND student_id = ?", (sess_id, s_stu["id"])).fetchone()[0] == "LATE"

    # Verify early warnings use weighted credit: 1 PRESENT (1.0) + 1 HALF_DAY (0.5) + 2 LATE (1.0) + 1 ABSENT (0.0) = 2.5 / 5 = 50.0%
    from app.services import check_early_warnings
    with transaction() as conn:
        queued = check_early_warnings(conn, s_cls["id"])
        assert queued == 1
        ntf = conn.execute(
            "SELECT subject, body FROM notifications WHERE student_id = ? AND channel = 'EARLY_WARNING' ORDER BY created_at DESC LIMIT 1",
            (s_stu["id"],),
        ).fetchone()
        assert "50.0%" in ntf[0] and "2.5/5" in ntf[1]

    # Verify late_grace_minutes = 0 means NO grace period (any check-in after start is LATE).
    upd_zero = ps.put(
        "/api/policies",
        json={
            "attendance_mode": "DAILY",
            "allow_half_day": True,
            "half_day_credit": 0.5,
            "late_grace_minutes": 0,
            "late_credit": 0.5,
            "excused_counts_as_present": True,
        },
    )
    assert upd_zero.status_code == 200
    sess_zero = ps.post(
        "/api/sessions",
        json={"class_id": s_cls["id"], "mode": "QR", "session_type": "PERIOD", "topic": "Zero Grace"},
    ).json()
    with transaction() as conn:
        conn.execute(
            "UPDATE sessions SET start_time = ? WHERE id = ?",
            ((datetime.now() - timedelta(seconds=10)).isoformat(timespec="seconds"), sess_zero["id"]),
        )
    qr_zero = ps.get(f"/api/sessions/{sess_zero['id']}/qr").json()["payload"]
    chk_zero = s_client.post("/api/attendance/qr", json={"payload": qr_zero})
    assert chk_zero.status_code == 200, chk_zero.text
    assert chk_zero.json()["status"] == "LATE"


def test_legacy_sqlite_records_migration_adds_half_day(tmp_path):
    from app.config import settings
    from app.db import connect, init_schema

    legacy_db = tmp_path / "legacy_records.db"
    raw = sqlite3.connect(legacy_db)
    raw.executescript("""
        CREATE TABLE records (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            student_id TEXT NOT NULL,
            class_id TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('PRESENT','ABSENT','LATE','EXCUSED')),
            marked_at TEXT NOT NULL,
            method TEXT NOT NULL CHECK (method IN ('QR','MANUAL','FACE')),
            confidence REAL,
            marked_by TEXT,
            face_distance REAL,
            liveness TEXT,
            UNIQUE (session_id, student_id)
        );
        INSERT INTO records VALUES ('r1', 's1', 'stu1', 'c1', 'PRESENT', '2026-01-01', 'MANUAL', NULL, NULL, NULL, NULL);
    """)
    raw.commit()
    raw.close()

    orig = settings.db_path
    try:
        settings.db_path = str(legacy_db)
        init_schema()
        with connect() as conn:
            conn.execute("PRAGMA foreign_keys = OFF")
            assert conn.execute("SELECT status FROM records WHERE id = 'r1'").fetchone()[0] == "PRESENT"
            conn.execute(
                "INSERT INTO records(id, session_id, student_id, class_id, status, marked_at, method, institution_id) VALUES ('r2', 's2', 'stu1', 'c1', 'HALF_DAY', '2026-01-02', 'MANUAL', 'inst-default')"
            )
            assert conn.execute("SELECT status FROM records WHERE id = 'r2'").fetchone()[0] == "HALF_DAY"
    finally:
        settings.db_path = orig
