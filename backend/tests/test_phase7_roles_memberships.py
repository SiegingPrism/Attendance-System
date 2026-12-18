"""Phase 7 tests: custom roles, granular permissions, invite codes, and workspace switching."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from conftest import login


def test_custom_roles_granular_permissions(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")

    # 1. Create a read-only Auditor role in inst-default
    r_res = admin.post(
        "/api/roles",
        json={
            "name": "Internal Auditor",
            "description": "Read-only reporting and backups",
            "base_role": "ADMIN",
            "permissions": ["students.view", "reports.view", "reports.export", "audit.view"],
        },
    )
    assert r_res.status_code == 200, r_res.text
    auditor_role_id = r_res.json()["id"]

    # 2. Create a faculty member and promote them to the custom Auditor role
    fac_res = admin.post(
        "/api/faculty",
        json={
            "name": "Audit Officer",
            "email": "auditor@college.edu",
            "employee_id": "EMP-AUD-1",
            "department_id": "dept-1",
            "designation": "Auditor",
        },
    )
    assert fac_res.status_code == 200, fac_res.text
    auditor_uid = fac_res.json()["faculty"]["user_id"]
    temp_pw = fac_res.json()["temp_password"]

    asg = admin.post("/api/roles/assign", json={"user_id": auditor_uid, "custom_role_id": auditor_role_id})
    assert asg.status_code == 200, asg.text

    # 3. Login as the Auditor, complete mandatory password change, and verify granular permissions
    aud_client = TestClient(app)
    assert aud_client.post(
        "/api/auth/login",
        json={"identifier": "auditor@college.edu", "password": temp_pw, "role": "ADMIN"},
    ).status_code == 200
    assert aud_client.post(
        "/api/auth/change-password",
        json={"current_password": temp_pw, "new_password": "AuditorStrongPassword!1"},
    ).status_code == 200

    # Allowed: view state & export backup
    me = aud_client.get("/api/auth/me").json()
    assert me["custom_role"]["id"] == auditor_role_id
    assert "reports.export" in me["permissions"]
    assert aud_client.get("/api/state").status_code == 200
    assert aud_client.get("/api/admin/backup").status_code == 200

    # Blocked: mutating students, settings, or roles
    assert aud_client.post(
        "/api/students",
        json={"name": "Blocked", "roll_number": "77", "semester": 3, "division": "A"},
    ).status_code == 403
    assert aud_client.put("/api/settings", json={"min_attendance_threshold": 0.80}).status_code == 403
    assert aud_client.post(
        "/api/roles",
        json={"name": "Escalated", "base_role": "ADMIN", "permissions": ["roles.manage"]},
    ).status_code == 403


def test_multi_institution_invite_and_workspace_switch(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    # Create Partner College B
    b_res = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Partner College B",
            "code": "PARTNERB",
            "institution_type": "COLLEGE",
            "plan": "PROFESSIONAL",
            "admin_name": "Partner Admin",
            "admin_email": "admin@partnerb.edu",
            "admin_password": "partner-password-1",
        },
    )
    assert b_res.status_code == 200, b_res.text
    b_id = b_res.json()["institution"]["id"]

    b_admin = TestClient(app)
    assert b_admin.post(
        "/api/auth/login",
        json={"identifier": "admin@partnerb.edu", "password": "partner-password-1", "role": "ADMIN", "institution_code": "PARTNERB"},
    ).status_code == 200

    # Partner College B generates an invitation code for a visiting Admin/Coordinator
    inv_res = b_admin.post("/api/invites", json={"role": "ADMIN", "expires_days": 7, "max_uses": 5})
    assert inv_res.status_code == 200, inv_res.text
    invite_code = inv_res.json()["code"]

    # Existing faculty EMP-101 in inst-default accepts the invite
    fac = login(server, "EMP-101", "password123", "FACULTY")
    acc = fac.post("/api/auth/accept-invite", json={"code": invite_code})
    assert acc.status_code == 200, acc.text
    assert acc.json()["joined_institution_id"] == b_id
    assert len(acc.json()["memberships"]) >= 2

    # Switch active workspace to Partner College B
    sw = fac.post("/api/auth/switch-institution", json={"institution_id": b_id})
    assert sw.status_code == 200, sw.text
    assert sw.json()["institution"]["id"] == b_id
    assert sw.json()["user"]["role"] == "ADMIN"

    # /api/state now reflects Partner College B (isolated from inst-default)
    st_b = fac.get("/api/state").json()
    assert st_b["institution"]["id"] == b_id
    assert st_b["students"] == []

    # Switching back to inst-default restores FACULTY workspace
    sw_back = fac.post("/api/auth/switch-institution", json={"institution_id": "inst-default"})
    assert sw_back.status_code == 200
    assert sw_back.json()["institution"]["id"] == "inst-default"
    assert sw_back.json()["user"]["role"] == "FACULTY"

    # Suspending Partner College B blocks switching to it
    assert sa.patch(f"/api/super-admin/institutions/{b_id}", json={"status": "SUSPENDED"}).status_code == 200
    assert fac.post("/api/auth/switch-institution", json={"institution_id": b_id}).status_code == 403
