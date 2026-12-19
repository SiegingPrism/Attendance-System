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

    # Allowed: view state (filtered to permitted collections) & export backup
    me = aud_client.get("/api/auth/me").json()
    assert me["custom_role"]["id"] == auditor_role_id
    assert "reports.export" in me["permissions"]
    aud_state = aud_client.get("/api/state").json()
    assert len(aud_state["students"]) > 0
    assert aud_state["faculty"] == []
    assert aud_state["classes"] == []
    assert aud_client.get("/api/admin/backup").status_code == 200

    # Blocked: mutating students, settings, roles, or taking/editing attendance
    assert aud_client.post(
        "/api/students",
        json={"name": "Blocked", "roll_number": "77", "semester": 3, "division": "A"},
    ).status_code == 403
    assert aud_client.put("/api/settings", json={"min_attendance_threshold": 0.80}).status_code == 403
    assert aud_client.post(
        "/api/roles",
        json={"name": "Escalated", "base_role": "ADMIN", "permissions": ["roles.manage"]},
    ).status_code == 403
    assert aud_client.post(
        "/api/sessions",
        json={"class_id": "cls-dbms-3a", "topic": "Audit", "mode": "QR"},
    ).status_code == 403
    assert aud_client.post(
        "/api/roll-call",
        json={"class_id": "cls-dbms-3a", "date": "2026-12-18", "topic": "Audit", "roster": []},
    ).status_code == 403
    assert aud_client.put(
        "/api/records",
        json={"session_id": "sess-1", "student_id": "stu-1", "status": "PRESENT"},
    ).status_code == 403
    assert aud_client.delete("/api/students/stu-1").status_code == 403
    assert aud_client.post("/api/students/stu-1/reset-password").status_code == 403
    assert aud_client.post(
        "/api/faculty",
        json={"name": "Blocked Fac", "email": "blk@college.edu", "department_id": "dept-1"},
    ).status_code == 403
    assert aud_client.delete(f"/api/faculty/{fac_res.json()['faculty']['id']}").status_code == 403
    assert aud_client.post(
        "/api/terms",
        json={"name": "Blocked Term", "start_date": "2026-01-01", "end_date": "2026-05-01"},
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


def test_professor_two_colleges_independent_employee_ids(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    c1 = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Dual College 1",
            "code": "DUAL1",
            "institution_type": "COLLEGE",
            "admin_name": "Admin 1",
            "admin_email": "admin@dual1.edu",
            "admin_password": "dual-password-1",
        },
    ).json()["institution"]["id"]
    c2 = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Dual College 2",
            "code": "DUAL2",
            "institution_type": "COLLEGE",
            "admin_name": "Admin 2",
            "admin_email": "admin@dual2.edu",
            "admin_password": "dual-password-2",
        },
    ).json()["institution"]["id"]

    a1 = TestClient(app)
    assert a1.post("/api/auth/login", json={"identifier": "admin@dual1.edu", "password": "dual-password-1", "role": "ADMIN", "institution_code": "DUAL1"}).status_code == 200
    a2 = TestClient(app)
    assert a2.post("/api/auth/login", json={"identifier": "admin@dual2.edu", "password": "dual-password-2", "role": "ADMIN", "institution_code": "DUAL2"}).status_code == 200

    prof = a1.post(
        "/api/faculty",
        json={"name": "Prof Dual", "email": "prof.dual@shared.edu", "employee_id": "EMP-DUAL-1", "department_id": "dept-1"},
    )
    assert prof.status_code == 200, prof.text
    prof_pw = prof.json()["temp_password"]

    # Add same account to College 2 with an independent employee_id
    mem2 = a2.post(
        "/api/memberships",
        json={"email": "prof.dual@shared.edu", "role": "FACULTY", "employee_id": "EMP-DUAL-2"},
    )
    assert mem2.status_code == 200, mem2.text

    p_client = TestClient(app)
    assert p_client.post("/api/auth/login", json={"identifier": "prof.dual@shared.edu", "password": prof_pw, "role": "FACULTY", "institution_code": "DUAL1"}).status_code == 200
    assert p_client.post("/api/auth/change-password", json={"current_password": prof_pw, "new_password": "DualProfStrong!1"}).status_code == 200

    # In College 1: faculty profile has EMP-DUAL-1
    st1 = p_client.get("/api/state").json()
    f1_id = st1["me"]["faculty_id"]
    f1_row = next(f for f in st1["faculty"] if f["id"] == f1_id)
    assert f1_row["employee_id"] == "EMP-DUAL-1"

    # Switch to College 2: independent faculty profile has EMP-DUAL-2
    sw2 = p_client.post("/api/auth/switch-institution", json={"institution_id": c2})
    assert sw2.status_code == 200, sw2.text
    st2 = p_client.get("/api/state").json()
    assert st2["institution"]["id"] == c2
    f2_id = st2["me"]["faculty_id"]
    assert f2_id != f1_id
    f2_row = next(f for f in st2["faculty"] if f["id"] == f2_id)
    assert f2_row["employee_id"] == "EMP-DUAL-2"

    # Exhausted / invalid invite handling
    inv = a2.post("/api/invites", json={"role": "FACULTY", "expires_days": 1, "max_uses": 1}).json()
    assert p_client.post("/api/auth/accept-invite", json={"code": inv["code"]}).status_code == 200
    assert p_client.post("/api/auth/accept-invite", json={"code": inv["code"]}).status_code == 409
    assert p_client.post("/api/auth/accept-invite", json={"code": "INV-INVALID"}).status_code == 404

    # Deleting the professor from College 1 preserves their global account and College 2 profile
    assert a1.delete(f"/api/faculty/{f1_id}").status_code == 200
    p_col2 = TestClient(app)
    assert p_col2.post(
        "/api/auth/login",
        json={"identifier": "prof.dual@shared.edu", "password": "DualProfStrong!1", "role": "FACULTY", "institution_code": "DUAL2"},
    ).status_code == 200
    st2_after = p_col2.get("/api/state").json()
    assert st2_after["institution"]["id"] == c2
    assert st2_after["me"]["faculty_id"] == f2_id

    # Shared student account: admin in College 1 cannot reset password while user belongs to College 2 too
    stu1 = a1.post(
        "/api/students",
        json={"name": "Shared Stu", "roll_number": "55", "enrollment_number": "SH-55", "email": "stu.shared@dual.edu", "semester": 3, "division": "A"},
    )
    assert stu1.status_code == 200, stu1.text
    stu1_id = stu1.json()["student"]["id"]
    assert a2.post("/api/memberships", json={"email": "stu.shared@dual.edu", "role": "STUDENT"}).status_code == 200
    assert a1.post(f"/api/students/{stu1_id}/reset-password").status_code == 409

    # Removing College 2 student profile leaves only College 1, so College 1 admin can reset again
    stu2_id = next(s["id"] for s in a2.get("/api/state").json()["students"] if s["email"] == "stu.shared@dual.edu")
    assert a2.delete(f"/api/students/{stu2_id}").status_code == 200
    assert a1.post(f"/api/students/{stu1_id}/reset-password").status_code == 200


def test_phase7_3_shared_identity_suspended_reassignment_and_reset_demo(server):
    from app.db import connect

    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    # Regular institution admin cannot wipe global demo database
    default_admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    assert default_admin.post("/api/admin/reset-demo").status_code == 403

    # Create two active institutions (ID1, ID2) and one suspended institution (ID3)
    def _make_inst(name, code, admin_email):
        res = sa.post(
            "/api/super-admin/institutions",
            json={
                "name": name,
                "code": code,
                "institution_type": "COLLEGE",
                "admin_name": f"Admin {code}",
                "admin_email": admin_email,
                "admin_password": "inst-admin-password-1",
            },
        )
        assert res.status_code == 200, res.text
        c = TestClient(app)
        assert c.post(
            "/api/auth/login",
            json={"identifier": admin_email, "password": "inst-admin-password-1", "role": "ADMIN", "institution_code": code},
        ).status_code == 200
        return res.json()["institution"]["id"], c

    i1, a1 = _make_inst("Identity College 1", "IDC1", "admin@idc1.edu")
    i2, a2 = _make_inst("Identity College 2", "IDC2", "admin@idc2.edu")

    # 1. Shared faculty identity update does not mutate global users row
    fac = a1.post(
        "/api/faculty",
        json={"name": "Dr. Original", "email": "dr.orig@shared.edu", "employee_id": "EMP-ID-1", "department_id": "dept-1"},
    )
    assert fac.status_code == 200, fac.text
    f1_id = fac.json()["faculty"]["id"]
    uid = fac.json()["faculty"]["user_id"]
    assert a2.post("/api/memberships", json={"email": "dr.orig@shared.edu", "role": "FACULTY", "employee_id": "EMP-ID-2"}).status_code == 200

    assert a1.patch(f"/api/faculty/{f1_id}", json={"name": "Dr. Local Alias", "email": "local.alias@idc1.edu"}).status_code == 200
    with connect() as conn:
        u_row = conn.execute("SELECT name, email FROM users WHERE id = ?", (uid,)).fetchone()
        assert u_row["name"] == "Dr. Original"
        assert u_row["email"] == "dr.orig@shared.edu"

    # 2. Shared student CSV import does not mutate global users.name
    stu = a1.post(
        "/api/students",
        json={"name": "Shared Student Orig", "roll_number": "12", "enrollment_number": "SH-ID-12", "email": "stu.id@shared.edu", "semester": 2, "division": "A"},
    )
    assert stu.status_code == 200, stu.text
    s_uid = stu.json()["student"]["user_id"]
    assert a2.post("/api/memberships", json={"email": "stu.id@shared.edu", "role": "STUDENT"}).status_code == 200
    imp = a1.post(
        "/api/students/import",
        json={"students": [{"name": "Local Student Name", "roll_number": "12", "enrollment_number": "SH-ID-12", "semester": 2, "division": "A"}]},
    )
    assert imp.status_code == 200, imp.text
    with connect() as conn:
        su_row = conn.execute("SELECT name FROM users WHERE id = ?", (s_uid,)).fetchone()
        assert su_row["name"] == "Shared Student Orig"

    # 3. Suspended membership is never promoted to is_default on removal of home institution
    with connect() as conn:
        conn.execute(
            "UPDATE institution_memberships SET status = 'SUSPENDED', is_default = 0 WHERE user_id = ? AND institution_id = ?",
            (uid, i2),
        )
    assert a1.delete(f"/api/faculty/{f1_id}").status_code == 200
    with connect() as conn:
        still_exists = conn.execute("SELECT id FROM users WHERE id = ?", (uid,)).fetchone()
        assert still_exists is not None
        mem2 = conn.execute(
            "SELECT status, is_default FROM institution_memberships WHERE user_id = ? AND institution_id = ?",
            (uid, i2),
        ).fetchone()
        assert mem2["status"] == "SUSPENDED"
        assert mem2["is_default"] == 0


def test_phase7_3_hod_2fa_multichild_and_audit(server):
    from app.totp import totp_code

    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    # 1. Super Admin 2FA setup, enforcement on login, and disable
    setup = sa.post("/api/auth/2fa/setup")
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    assert sa.post("/api/auth/2fa/verify", json={"code": "000000"}).status_code == 400
    assert sa.post("/api/auth/2fa/verify", json={"code": totp_code(secret)}).status_code == 200

    sa_no_2fa = TestClient(app)
    r_missing = sa_no_2fa.post("/api/auth/login", json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"})
    assert r_missing.status_code == 401
    assert "Two-factor" in r_missing.json()["detail"]

    r_ok = sa_no_2fa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN", "totp_code": totp_code(secret)},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert sa_no_2fa.post("/api/auth/2fa/disable", json={"password": "superadmin2026", "code": totp_code(secret)}).status_code == 200

    # 2. Department-scoped HOD access
    default_admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    hod_role = default_admin.post(
        "/api/roles",
        json={
            "name": "CS HOD",
            "base_role": "ADMIN",
            "permissions": ["students.view", "students.manage", "faculty.view", "faculty.manage", "classes.view", "reports.view", "reports.export", "audit.view"],
        },
    ).json()
    other_stu = default_admin.post(
        "/api/students",
        json={"name": "Other Dept Student", "roll_number": "91", "enrollment_number": "EN-OTH-91", "department_id": "dept-me", "semester": 3, "division": "A"},
    )
    assert other_stu.status_code == 200, other_stu.text
    other_stu_id = other_stu.json()["student"]["id"]

    hod_fac = default_admin.post(
        "/api/faculty",
        json={"name": "HOD CE", "email": "hod.ce@college.edu", "employee_id": "EMP-HOD-1", "department_id": "dept-ce"},
    ).json()
    assert default_admin.post(
        "/api/roles/assign",
        json={"user_id": hod_fac["faculty"]["user_id"], "custom_role_id": hod_role["id"], "department_id": "dept-ce"},
    ).status_code == 200

    hod = TestClient(app)
    assert hod.post("/api/auth/login", json={"identifier": "hod.ce@college.edu", "password": hod_fac["temp_password"], "role": "ADMIN"}).status_code == 200
    assert hod.post("/api/auth/change-password", json={"current_password": hod_fac["temp_password"], "new_password": "HodStrongPassword!1"}).status_code == 200
    hod_state = hod.get("/api/state").json()
    assert hod_state["me"]["department_id"] == "dept-ce"
    assert all(s["department_id"] == "dept-ce" for s in hod_state["students"])
    assert all(s["id"] != other_stu_id for s in hod_state["students"])
    # HOD cannot promote, delete, or reset password for students in another department
    assert hod.post("/api/students/promote", json={"student_ids": [other_stu_id], "target_semester": 4}).status_code == 403
    assert hod.delete(f"/api/students/{other_stu_id}").status_code == 403
    assert hod.post(f"/api/students/{other_stu_id}/reset-password").status_code == 403
    assert hod.post("/api/students", json={"name": "Cross Dept", "roll_number": "92", "department_id": "dept-me", "semester": 3, "division": "A"}).status_code == 403
    assert hod.post("/api/faculty", json={"name": "Cross Fac", "email": "cf@college.edu", "department_id": "dept-me"}).status_code == 403
    # Bulk imports reject batches containing out-of-department rows with zero partial updates
    mixed_stu = hod.post(
        "/api/students/import",
        json={
            "students": [
                {"name": "Valid CE", "roll_number": "93", "enrollment_number": "EN-CE-93", "department_id": "dept-ce", "semester": 3, "division": "A"},
                {"name": "Bad ME", "roll_number": "94", "enrollment_number": "EN-ME-94", "department_id": "dept-me", "semester": 3, "division": "A"},
            ]
        },
    )
    assert mixed_stu.status_code == 403
    assert all(s["enrollment_number"] != "EN-CE-93" for s in default_admin.get("/api/state").json()["students"])

    mixed_fac = hod.post(
        "/api/faculty/bulk",
        json={
            "faculty": [
                {"name": "Valid Fac CE", "email": "vce@college.edu", "department_id": "dept-ce"},
                {"name": "Bad Fac ME", "email": "bme@college.edu", "department_id": "dept-me"},
            ]
        },
    )
    assert mixed_fac.status_code == 403
    assert all(f["email"] != "vce@college.edu" for f in default_admin.get("/api/state").json()["faculty"])

    # Department-scoped backup export excludes other departments
    hod_bkp = hod.get("/api/admin/backup")
    assert hod_bkp.status_code == 200, hod_bkp.text
    assert hod_bkp.json()["department_scope"] == "dept-ce"
    assert all(s["department_id"] == "dept-ce" for s in hod_bkp.json()["tables"]["students"])
    assert all(s["id"] != other_stu_id for s in hod_bkp.json()["tables"]["students"])

    # 3. Membership suspension & role audit history
    roles_overview = default_admin.get("/api/roles").json()
    hod_mem = next(m for m in roles_overview["members"] if m["user_id"] == hod_fac["faculty"]["user_id"])
    assert default_admin.patch(f"/api/memberships/{hod_mem['id']}", json={"status": "SUSPENDED"}).status_code == 200
    audit_actions = [a["action"] for a in default_admin.get("/api/roles").json()["audit_logs"]]
    assert "CUSTOM_ROLE_CREATED" in audit_actions
    assert "ROLE_ASSIGNED" in audit_actions
    assert "MEMBERSHIP_STATUS_CHANGED" in audit_actions

    # 4. Multi-child parent summary across two institutions
    tok1 = default_admin.post(f"/api/students/{other_stu_id}/parent-link", json={"label": "Parent"}).json()["token"]
    other_admin_res = sa.post(
        "/api/super-admin/institutions",
        json={"name": "Kids School", "code": "KIDSSCH", "institution_type": "SCHOOL", "admin_name": "KS Admin", "admin_email": "admin@kidssch.edu", "admin_password": "kids-password-1"},
    )
    assert other_admin_res.status_code == 200
    ks = TestClient(app)
    assert ks.post("/api/auth/login", json={"identifier": "admin@kidssch.edu", "password": "kids-password-1", "role": "ADMIN", "institution_code": "KIDSSCH"}).status_code == 200
    ks_stu = ks.post("/api/students", json={"name": "Kid Two", "roll_number": "02", "enrollment_number": "KS-02", "semester": 5, "division": "A"}).json()
    tok2 = ks.post(f"/api/students/{ks_stu['student']['id']}/parent-link", json={"label": "Parent"}).json()["token"]

    multi = TestClient(app).post("/api/parent/multi-summary", json={"tokens": [tok1, tok2, "ap_invalid_token_xyz"]})
    assert multi.status_code == 200, multi.text
    payload = multi.json()
    assert len(payload["children"]) == 2
    assert len(payload["errors"]) == 1
