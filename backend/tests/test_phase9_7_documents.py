"""Phase 9.7 tests: Privacy-first Student & Faculty Document Management."""
from __future__ import annotations

from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db import transaction
from app.main import app
from app.services import flush_queued_alerts


def test_phase9_7_documents_privacy_workflow_and_compliance(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Doc College A", "code": "DOCA", "institution_type": "COLLEGE", "admin_name": "Doc Admin A", "admin_email": "admin@doca.edu", "admin_password": "password-da-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Doc College B", "code": "DOCB", "institution_type": "COLLEGE", "admin_name": "Doc Admin B", "admin_email": "admin@docb.edu", "admin_password": "password-db-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@doca.edu", "password": "password-da-1", "role": "ADMIN", "institution_code": "DOCA"}).status_code == 200
    ad_b = TestClient(app)
    assert ad_b.post("/api/auth/login", json={"identifier": "admin@docb.edu", "password": "password-db-1", "role": "ADMIN", "institution_code": "DOCB"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    s1_res = ad.post("/api/students", json={"name": "Stu One", "email": "s1@doca.edu", "roll_number": "1", "enrollment_number": "DOCEN1", "department_id": dept, "semester": 1, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]
    s2_res = ad.post("/api/students", json={"name": "Stu Two", "email": "s2@doca.edu", "roll_number": "2", "enrollment_number": "DOCEN2", "department_id": dept, "semester": 1, "division": "A"}).json()
    s2, s2_pw = s2_res["student"], s2_res["temp_password"]

    # 1. Create a sensitive IDENTITY requirement (auto-sets is_sensitive & requires_consent)
    rq = ad.post(
        "/api/documents/requirements",
        json={"owner_type": "STUDENT", "code": "ID_CARD", "name": "National ID Copy", "category": "IDENTITY", "is_required": True, "expires": True, "retention_days": 365},
    )
    assert rq.status_code == 200, rq.text
    rq_data = rq.json()
    assert rq_data["is_sensitive"] == 1
    assert rq_data["requires_consent"] == 1

    # Login as student 1 and student 2
    st1 = TestClient(app)
    assert st1.post("/api/auth/login", json={"identifier": "s1@doca.edu", "password": s1_pw, "role": "STUDENT", "institution_code": "DOCA"}).status_code == 200
    st1.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-s1-password"})

    st2 = TestClient(app)
    assert st2.post("/api/auth/login", json={"identifier": "s2@doca.edu", "password": s2_pw, "role": "STUDENT", "institution_code": "DOCA"}).status_code == 200
    st2.post("/api/auth/change-password", json={"current_password": s2_pw, "new_password": "new-s2-password"})

    # 2. Uploading sensitive doc without consent is rejected (400)
    pdf_bytes = b"%PDF-1.4 sample private document content"
    no_consent = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "requirement_id": rq_data["id"], "category": "IDENTITY", "title": "My ID", "consent_given": "false"},
        files={"file": ("id.pdf", pdf_bytes, "application/pdf")},
    )
    assert no_consent.status_code == 400

    # 3. Upload with consent succeeds, never leaks storage_key
    up1 = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "requirement_id": rq_data["id"], "category": "IDENTITY", "title": "My ID", "consent_given": "true", "expires_at": "2027-01-10"},
        files={"file": ("id.pdf", pdf_bytes, "application/pdf")},
    )
    assert up1.status_code == 200, up1.text
    doc1 = up1.json()
    assert "storage_key" not in doc1
    assert doc1["status"] == "PENDING"
    assert doc1["version"] == 1

    # 4. Privacy & cross-institution isolation
    assert st2.get(f"/api/documents/{doc1['id']}/download").status_code == 403
    assert ad_b.get(f"/api/documents/{doc1['id']}/download").status_code == 404
    assert ad_b.get("/api/documents").json()["documents"] == []

    # 5. Authenticated download returns private no-store headers and logs DOWNLOAD audit
    dl = ad.get(f"/api/documents/{doc1['id']}/download")
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert "no-store" in dl.headers.get("cache-control", "")
    assert dl.headers.get("x-content-type-options") == "nosniff"

    # 6. Admin rejects doc -> student resubmits v2 -> admin verifies
    rej = ad.put(f"/api/documents/{doc1['id']}/review", json={"action": "REJECT", "comment": "Blurry scan"})
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"

    up2 = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "requirement_id": rq_data["id"], "category": "IDENTITY", "title": "My ID Clear", "consent_given": "true", "previous_document_id": doc1["id"], "expires_at": "2028-01-10"},
        files={"file": ("id_v2.pdf", pdf_bytes, "application/pdf")},
    )
    assert up2.status_code == 200
    doc2 = up2.json()
    assert doc2["version"] == 2
    assert ad.put(f"/api/documents/{doc2['id']}/review", json={"action": "VERIFY", "comment": "Clear"}).json()["status"] == "VERIFIED"

    # 7. Compliance report flags student 2 as missing required doc; reminders queue and flush
    comp = ad.get("/api/documents/compliance", params={"owner_type": "STUDENT"}).json()
    assert comp["missing_total"] == 1
    rem = ad.post("/api/documents/send-reminders", params={"owner_type": "STUDENT"})
    assert rem.status_code == 200
    assert rem.json()["queued"] == 1
    with patch("app.services.settings.smtp_host", "smtp.test.local"), patch("app.services.deliver_alert", return_value=("SENT", None)):
        flush_queued_alerts()
    with transaction(write=False) as conn:
        st_rows = conn.execute("SELECT status FROM notifications WHERE channel = 'DOCUMENT_REMINDER'").fetchall()
    assert len(st_rows) == 1 and st_rows[0][0] == "SENT"

    # 8. Audit log records UPLOAD, DOWNLOAD, REJECT
    audit = ad.get(f"/api/documents/{doc1['id']}/audit").json()["logs"]
    actions = {a["action"] for a in audit}
    assert {"UPLOAD", "DOWNLOAD", "REJECT"}.issubset(actions)

    # 9. Delete purges file bytes and returns 404 on subsequent download
    assert st1.delete(f"/api/documents/{doc1['id']}").status_code == 200
    assert ad.get(f"/api/documents/{doc1['id']}/download").status_code == 404


def test_phase9_7_1_privacy_hardening(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Hardening College", "code": "HRD1", "institution_type": "COLLEGE", "admin_name": "HRD Admin", "admin_email": "admin@hrd1.edu", "admin_password": "password-h-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@hrd1.edu", "password": "password-h-1", "role": "ADMIN", "institution_code": "HRD1"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    s1_res = ad.post("/api/students", json={"name": "Hrd Student", "email": "hs1@hrd1.edu", "roll_number": "1", "enrollment_number": "HRDEN1", "department_id": dept, "semester": 1, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]
    f1_res = ad.post("/api/faculty", json={"name": "Unrelated Prof", "email": "hf1@hrd1.edu", "employee_id": "HF-01", "department_id": dept, "designation": "Professor"}).json()
    f1_pw = f1_res["temp_password"]

    st1 = TestClient(app)
    assert st1.post("/api/auth/login", json={"identifier": "hs1@hrd1.edu", "password": s1_pw, "role": "STUDENT", "institution_code": "HRD1"}).status_code == 200
    st1.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-hs1-password"})

    fc1 = TestClient(app)
    assert fc1.post("/api/auth/login", json={"identifier": "hf1@hrd1.edu", "password": f1_pw, "role": "FACULTY", "institution_code": "HRD1"}).status_code == 200
    fc1.post("/api/auth/change-password", json={"current_password": f1_pw, "new_password": "new-hf1-password"})

    # 1. Magic byte spoofing rejected (400)
    spoof = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "category": "MEDICAL", "title": "Spoof PDF", "consent_given": "true"},
        files={"file": ("evil.pdf", b"NOT A REAL PDF FILE", "application/pdf")},
    )
    assert spoof.status_code == 400

    # 2. Invalid linked_entity_id rejected (404)
    bad_link = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "category": "MEDICAL", "title": "Leave Note", "consent_given": "true", "linked_entity_type": "LEAVE", "linked_entity_id": "lv-does-not-exist"},
        files={"file": ("note.pdf", b"%PDF-1.4 medical", "application/pdf")},
    )
    assert bad_link.status_code == 404

    # 3. Create valid leave application, upload medical cert linked to it
    lv = st1.post("/api/leaves", json={"leave_type": "MEDICAL", "start_date": "2026-12-20", "end_date": "2026-12-21", "reason": "Medical rest"})
    assert lv.status_code == 200, lv.text
    med = st1.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s1["id"], "category": "MEDICAL", "title": "Medical Cert", "consent_given": "true", "linked_entity_type": "LEAVE", "linked_entity_id": lv.json()["id"]},
        files={"file": ("med.pdf", b"%PDF-1.4 medical cert", "application/pdf")},
    )
    assert med.status_code == 200, med.text
    doc_id = med.json()["id"]

    # 4. Unrelated faculty CANNOT view or download student's medical cert (403)
    assert fc1.get(f"/api/documents/{doc_id}/download").status_code == 403
    assert fc1.get("/api/documents").json()["documents"] == []

    # 5. Consent withdrawal blocks admin download (403)
    assert st1.put(f"/api/documents/{doc_id}/consent", json={"consent_given": False}).status_code == 200
    assert ad.get(f"/api/documents/{doc_id}/download").status_code == 403
    # Restore consent -> admin download works again
    assert st1.put(f"/api/documents/{doc_id}/consent", json={"consent_given": True}).status_code == 200
    assert ad.get(f"/api/documents/{doc_id}/download").status_code == 200

    # 6. Failed storage deletion returns 502 and leaves DB record active
    with patch("app.routes.documents.delete_private_bytes", side_effect=RuntimeError("Storage outage")):
        fail_del = st1.delete(f"/api/documents/{doc_id}")
        assert fail_del.status_code == 502
    assert ad.get(f"/api/documents/{doc_id}/download").status_code == 200

    # 7. Expired retention blocks download (410) and purge removes it
    with transaction() as conn:
        conn.execute("UPDATE documents SET retention_until = '2020-01-01' WHERE id = ?", (doc_id,))
    assert ad.get(f"/api/documents/{doc_id}/download").status_code == 410
    purge_res = ad.post("/api/documents/purge-expired")
    assert purge_res.status_code == 200
    assert purge_res.json()["purged"] == 1
    assert ad.get(f"/api/documents/{doc_id}/download").status_code == 404

    # 8. PARENT_COMMUNICATION never leaks into student's /api/state notifications
    with transaction() as conn:
        conn.execute(
            """INSERT INTO notifications
               (id, student_id, recipient, channel, subject, body, status, error, created_at, institution_id)
               VALUES ('ntf-priv-1', ?, '', 'PARENT_COMMUNICATION', 'Private PTM', 'For guardian only', 'SKIPPED', 'Missing guardian email', '2026-12-20T10:00:00', ?)""",
            (s1["id"], s1["institution_id"]),
        )
    st_notifs = st1.get("/api/state").json()["notifications"]
    assert all(n["channel"] != "PARENT_COMMUNICATION" for n in st_notifs)

    # 9. Auditor role (ADMIN base role without documents.view/manage) cannot access documents or compliance
    auditor_role = ad.post(
        "/api/roles",
        json={"name": "Auditor", "description": "Read-only auditor", "base_role": "ADMIN", "permissions": ["reports.view", "audit.view"]},
    ).json()
    with transaction() as conn:
        fc_uid = conn.execute("SELECT user_id FROM faculty WHERE email = 'hf1@hrd1.edu'").fetchone()[0]
        conn.execute(
            "UPDATE institution_memberships SET role = 'ADMIN', custom_role_id = ? WHERE user_id = ? AND institution_id = ?",
            (auditor_role["id"], fc_uid, s1["institution_id"]),
        )
        conn.execute("UPDATE users SET role = 'ADMIN' WHERE id = ?", (fc_uid,))
    assert fc1.get("/api/documents/compliance").status_code == 403
    assert fc1.post("/api/documents/purge-expired").status_code == 403


def test_phase9_7_2_retention_isolation_and_expired_assignments(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Iso College A", "code": "ISOA", "institution_type": "COLLEGE", "admin_name": "Iso Admin A", "admin_email": "admin@isoa.edu", "admin_password": "password-ia-1"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Iso College B", "code": "ISOB", "institution_type": "COLLEGE", "admin_name": "Iso Admin B", "admin_email": "admin@isob.edu", "admin_password": "password-ib-1"},
    ).status_code == 200

    ad_a = TestClient(app)
    assert ad_a.post("/api/auth/login", json={"identifier": "admin@isoa.edu", "password": "password-ia-1", "role": "ADMIN", "institution_code": "ISOA"}).status_code == 200
    ad_b = TestClient(app)
    assert ad_b.post("/api/auth/login", json={"identifier": "admin@isob.edu", "password": "password-ib-1", "role": "ADMIN", "institution_code": "ISOB"}).status_code == 200

    dept_a = ad_a.get("/api/state").json()["departments"][0]["id"]
    dept_b = ad_b.get("/api/state").json()["departments"][0]["id"]
    s_a_res = ad_a.post("/api/students", json={"name": "Stu A", "email": "sa@isoa.edu", "roll_number": "1", "enrollment_number": "ISOEA1", "department_id": dept_a, "semester": 1, "division": "A"}).json()
    s_a, s_a_pw = s_a_res["student"], s_a_res["temp_password"]
    s_b = ad_b.post("/api/students", json={"name": "Stu B", "email": "sb@isob.edu", "roll_number": "1", "enrollment_number": "ISOEB1", "department_id": dept_b, "semester": 1, "division": "A"}).json()["student"]
    f_a_res = ad_a.post("/api/faculty", json={"name": "Fac A", "email": "fa@isoa.edu", "employee_id": "IF-01", "department_id": dept_a, "designation": "Professor"}).json()
    f_a, f_a_pw = f_a_res["faculty"], f_a_res["temp_password"]

    # Expired document in institution B
    doc_b = ad_b.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s_b["id"], "category": "ADMISSION", "title": "Old Doc B", "consent_given": "true"},
        files={"file": ("b.pdf", b"%PDF-1.4 inst B", "application/pdf")},
    ).json()
    with transaction() as conn:
        conn.execute("UPDATE documents SET retention_until = '2020-01-01' WHERE id = ?", (doc_b["id"],))

    # Manual purge by admin A must NOT touch institution B's expired document
    res_purge = ad_a.post("/api/documents/purge-expired")
    assert res_purge.status_code == 200
    assert res_purge.json()["purged"] == 0
    assert ad_b.get(f"/api/documents/{doc_b['id']}/download").status_code == 410

    # Expired cohort assignment must NOT grant faculty access to student's medical doc
    st_a = TestClient(app)
    assert st_a.post("/api/auth/login", json={"identifier": "sa@isoa.edu", "password": s_a_pw, "role": "STUDENT", "institution_code": "ISOA"}).status_code == 200
    st_a.post("/api/auth/change-password", json={"current_password": s_a_pw, "new_password": "new-sa-password"})
    fc_a = TestClient(app)
    assert fc_a.post("/api/auth/login", json={"identifier": "fa@isoa.edu", "password": f_a_pw, "role": "FACULTY", "institution_code": "ISOA"}).status_code == 200
    fc_a.post("/api/auth/change-password", json={"current_password": f_a_pw, "new_password": "new-fa-password"})

    lv = st_a.post("/api/leaves", json={"leave_type": "MEDICAL", "start_date": "2026-12-20", "end_date": "2026-12-21", "reason": "Medical rest"}).json()
    med = st_a.post(
        "/api/documents",
        data={"owner_type": "STUDENT", "owner_id": s_a["id"], "category": "MEDICAL", "title": "Cert", "consent_given": "true", "linked_entity_type": "LEAVE", "linked_entity_id": lv["id"]},
        files={"file": ("c.pdf", b"%PDF-1.4 cert", "application/pdf")},
    ).json()

    ca_exp = ad_a.put("/api/cohort-assignments", json={"semester": 1, "division": "A", "department_id": dept_a, "faculty_id": f_a["id"], "assignment_role": "CLASS_TEACHER", "effective_from": "2025-01-01", "effective_to": "2025-05-31"})
    assert ca_exp.status_code == 200, ca_exp.text
    assert fc_a.get(f"/api/documents/{med['id']}/download").status_code == 403
