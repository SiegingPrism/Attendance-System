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
