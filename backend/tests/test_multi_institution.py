"""Cross-institution isolation and Super Admin control plane tests."""
from __future__ import annotations

import numpy as np
from fastapi.testclient import TestClient

from app.db import connect
from app.face import find_duplicate
from app.main import app
from conftest import login


def _login_with_code(identifier: str, password: str, role: str | None = None, code: str | None = None) -> TestClient:
    c = TestClient(app)
    r = c.post(
        "/api/auth/login",
        json={"identifier": identifier, "password": password, "role": role, "institution_code": code},
    )
    assert r.status_code == 200, r.text
    return c


def test_super_admin_lifecycle_and_cross_institution_isolation(server):
    # 1. Super admin logs in via ADMIN tab (or directly) and sees default institution
    sa = _login_with_code("superadmin@attendpulse.io", "superadmin2026", "ADMIN")
    ov = sa.get("/api/super-admin/overview")
    assert ov.status_code == 200, ov.text
    data = ov.json()
    assert any(inst["id"] == "inst-default" for inst in data["institutions"])

    # 2. Non-super-admin cannot access super-admin endpoints
    default_admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    assert default_admin.get("/api/super-admin/overview").status_code == 403

    # 3. Create a second institution in SCHOOL mode
    created = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Greenwood High School",
            "code": "GREENWOOD",
            "institution_type": "SCHOOL",
            "plan": "PROFESSIONAL",
            "address": "42 Oak Lane",
            "admin_name": "Principal Meera",
            "admin_email": "principal@greenwood.edu",
            "admin_password": "school-password-1",
        },
    )
    assert created.status_code == 200, created.text
    inst2_id = created.json()["institution"]["id"]
    assert created.json()["institution"]["institution_type"] == "SCHOOL"

    # 4. Login as Greenwood admin and verify completely isolated /api/state
    gw_admin = _login_with_code("principal@greenwood.edu", "school-password-1", "ADMIN", "GREENWOOD")
    gw_state = gw_admin.get("/api/state")
    assert gw_state.status_code == 200, gw_state.text
    gw_payload = gw_state.json()
    assert gw_payload["institution"]["id"] == inst2_id
    assert gw_payload["institution"]["institution_type"] == "SCHOOL"
    assert gw_payload["students"] == []
    assert gw_payload["classes"] == []
    assert gw_payload["records"] == []

    # 5. Create a student, subject, faculty, and class inside Greenwood
    s_res = gw_admin.post(
        "/api/students",
        json={"name": "Anya Verma", "roll_number": "101", "semester": 8, "division": "A"},
    )
    assert s_res.status_code == 200, s_res.text
    gw_student_id = s_res.json()["student"]["id"]

    # Default admin must NOT see Greenwood's student in /api/state or access them
    def_state = default_admin.get("/api/state").json()
    assert all(s["id"] != gw_student_id for s in def_state["students"])

    # Cross-institution student access blocked (404/403)
    assert default_admin.post(f"/api/students/{gw_student_id}/reset-password").status_code in (403, 404)

    # Cross-institution class access blocked
    def_class_id = def_state["classes"][0]["id"]
    assert gw_admin.post(
        "/api/roll-call",
        json={"class_id": def_class_id, "date": "2026-12-18", "topic": "Test", "roster": []},
    ).status_code in (403, 404)

    # Terms and missed-sessions are scoped per institution
    gw_terms = gw_admin.get("/api/terms")
    assert gw_terms.status_code == 200
    assert gw_terms.json() == []

    gw_missed = gw_admin.get("/api/admin/missed-sessions?from_date=2026-12-01&to_date=2026-12-18")
    assert gw_missed.status_code == 200
    assert gw_missed.json()["items"] == []

    # 6. Face duplicate check is isolated by institution_id
    with connect() as conn:
        row_fp = conn.execute(
            """SELECT f.student_id, f.descriptors FROM face_profiles f
               JOIN students s ON s.id = f.student_id
               WHERE s.institution_id = 'inst-default' LIMIT 1"""
        ).fetchone()
        if row_fp is not None:
            import json
            samples = np.asarray(json.loads(row_fp["descriptors"]), dtype=np.float32)
            assert find_duplicate(conn, gw_student_id, samples) is None

    # 7. Suspending Greenwood blocks its users immediately
    susp = sa.patch(f"/api/super-admin/institutions/{inst2_id}", json={"status": "SUSPENDED"})
    assert susp.status_code == 200, susp.text
    assert gw_admin.get("/api/state").status_code == 403

    r_blocked = TestClient(app).post(
        "/api/auth/login",
        json={"identifier": "principal@greenwood.edu", "password": "school-password-1", "role": "ADMIN"},
    )
    assert r_blocked.status_code == 403

    # Reactivating restores access
    react = sa.patch(f"/api/super-admin/institutions/{inst2_id}", json={"status": "ACTIVE"})
    assert react.status_code == 200
    assert gw_admin.get("/api/state").status_code == 200
