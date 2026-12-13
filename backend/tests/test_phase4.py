"""Tests for Phase 4 features: substitute faculty, parent portal, and WhatsApp/SMS dispatch."""
from __future__ import annotations

from datetime import datetime

from conftest import login


def test_substitute_faculty_can_manage_substituted_class(server):
    fac1 = login(server, "EMP-101", "password123", "FACULTY")
    fac2 = login(server, "EMP-102", "password123", "FACULTY")

    state1 = fac1.get("/api/state").json()
    fac1_classes = [c for c in state1["classes"] if c["faculty_id"] == state1["me"]["faculty_id"]]
    assert len(fac1_classes) >= 2
    fac1_class, fac1_other_class = fac1_classes[0], fac1_classes[1]
    fac2_id = fac2.get("/api/state").json()["me"]["faculty_id"]
    today = datetime.now().strftime("%Y-%m-%d")

    sub = fac1.post(
        "/api/substitutions",
        json={"class_id": fac1_class["id"], "substitute_faculty_id": fac2_id, "date": today, "reason": "Conference"},
    )
    assert sub.status_code == 200, sub.text
    sub_id = sub.json()["id"]

    # Regular instructor has an active session in another class; substitute starting a session must NOT close it.
    fac1_live = fac1.post("/api/sessions", json={"class_id": fac1_other_class["id"], "mode": "QR"})
    assert fac1_live.status_code == 200, fac1_live.text

    # Substitute faculty can now start and close a session for fac1's class today.
    sess = fac2.post("/api/sessions", json={"class_id": fac1_class["id"], "mode": "QR"})
    assert sess.status_code == 200, sess.text
    assert sess.json()["faculty_id"] == fac2_id

    fac1_after = fac1.get("/api/state").json()["sessions"]
    assert any(s["id"] == fac1_live.json()["id"] and s["status"] == "ACTIVE" for s in fac1_after)
    fac1.post(f"/api/sessions/{fac1_live.json()['id']}/close")

    closed = fac2.post(f"/api/sessions/{sess.json()['id']}/close")
    assert closed.status_code == 200, closed.text

    # Substitute faculty cannot cancel the substitution or assign another substitute.
    assert fac2.delete(f"/api/substitutions/{sub_id}").status_code == 403

    # Substitute faculty cannot submit roll call for a date they are not assigned to.
    other_date_rc = fac2.post(
        "/api/roll-call",
        json={"class_id": fac1_class["id"], "date": "2020-01-01", "roster": []},
    )
    assert other_date_rc.status_code == 403

    deleted = fac1.delete(f"/api/substitutions/{sub_id}")
    assert deleted.status_code == 200


def test_parent_portal_link_and_summary(server):
    student = login(server, "EN202401", "password123", "STUDENT")
    sid = student.get("/api/state").json()["me"]["student_id"]

    link_res = student.post(f"/api/students/{sid}/parent-link", json={"label": "Mother"})
    assert link_res.status_code == 200, link_res.text
    token = link_res.json()["token"]

    summary = server.get(f"/api/parent/summary?token={token}")
    assert summary.status_code == 200, summary.text
    data = summary.json()
    assert data["student"]["id"] == sid
    assert "overall" in data and "subjects" in data

    bad = server.get("/api/parent/summary?token=invalid_token_12345")
    assert bad.status_code == 401


def test_dispatch_whatsapp_and_sms_channels(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    stu_id = admin.get("/api/state").json()["students"][0]["id"]

    for ch in ("WHATSAPP", "SMS"):
        r = admin.post(
            "/api/notices/dispatch",
            json={"student_ids": [stu_id], "subject": "Alert", "message": "Hi {name}", "channel": ch},
        )
        assert r.status_code == 200, r.text
        assert r.json()["queued"] == 1
