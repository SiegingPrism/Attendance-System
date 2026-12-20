"""Phase 9.9 tests: Guardian Email Ownership Verification & Automated Monthly Reports."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase9_9_guardian_verification_and_monthly_reports(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "Monthly College", "code": "MNCL", "institution_type": "COLLEGE", "admin_name": "MN Admin", "admin_email": "admin@mncl.edu", "admin_password": "password-m-1"},
    ).status_code == 200

    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@mncl.edu", "password": "password-m-1", "role": "ADMIN", "institution_code": "MNCL"}).status_code == 200

    dept = ad.get("/api/state").json()["departments"][0]["id"]
    s1 = ad.post("/api/students", json={"name": "Verified Stu", "email": "s1@mncl.edu", "roll_number": "1", "enrollment_number": "MNEN1", "department_id": dept, "semester": 1, "division": "A"}).json()["student"]
    s2 = ad.post("/api/students", json={"name": "Unverified Stu", "email": "s2@mncl.edu", "roll_number": "2", "enrollment_number": "MNEN2", "department_id": dept, "semester": 1, "division": "A"}).json()["student"]

    # 1. Cannot use student's own email for guardian verification (400)
    assert ad.post("/api/monthly-reports/guardian-verifications", json={"student_id": s1["id"], "guardian_email": "s1@mncl.edu"}).status_code == 400

    # 2. Request & confirm guardian email ownership for s1 only
    req = ad.post("/api/monthly-reports/guardian-verifications", json={"student_id": s1["id"], "guardian_email": "guardian1@example.org"})
    assert req.status_code == 200, req.text
    token = req.json()["verification_token"]
    conf = TestClient(app).post("/api/monthly-reports/guardian-verifications/confirm", json={"token": token})
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "VERIFIED"
    # Token is single-use
    assert TestClient(app).post("/api/monthly-reports/guardian-verifications/confirm", json={"token": token}).status_code == 404

    # 3. Schedule config
    sc = ad.put("/api/monthly-reports/schedule", json={"day_of_month": 5, "enabled": True, "require_admin_approval": True})
    assert sc.status_code == 200, sc.text

    # 4. Generate monthly report batch; duplicate rejected (409)
    gen = ad.post("/api/monthly-reports/generate", json={"report_month": "2027-02"})
    assert gen.status_code == 200, gen.text
    batch_id = gen.json()["id"]
    assert ad.post("/api/monthly-reports/generate", json={"report_month": "2027-02"}).status_code == 409

    # 5. Cannot distribute before approval (409)
    assert ad.post(f"/api/monthly-reports/batches/{batch_id}/distribute").status_code == 409
    assert ad.put(f"/api/monthly-reports/batches/{batch_id}/approve").status_code == 200

    # 6. Distribute sends ONLY to verified guardian (s1) and skips unverified (s2)
    dist = ad.post(f"/api/monthly-reports/batches/{batch_id}/distribute")
    assert dist.status_code == 200, dist.text
    assert dist.json()["queued"] == 1
    assert dist.json()["skipped_unverified"] == 1

    # 7. Student PDF report card returns valid PDF with private no-store headers
    pdf = ad.get(f"/api/monthly-reports/batches/{batch_id}/student/{s1['id']}/pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-1.4")
    assert "no-store" in pdf.headers.get("cache-control", "")
