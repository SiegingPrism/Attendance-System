"""Phase 9.9 & 9.9.1 E2E tests: Guardian Verification, Scheduler & Delivery Retries."""
from __future__ import annotations

from datetime import datetime
import re
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db import transaction
from app.main import app
from app.routes.monthly_reports import run_due_monthly_report_schedules
from app.services import flush_queued_alerts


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
    s1_res = ad.post("/api/students", json={"name": "Verified Stu", "email": "s1@mncl.edu", "roll_number": "1", "enrollment_number": "MNEN1", "department_id": dept, "semester": 1, "division": "A"}).json()
    s1, s1_pw = s1_res["student"], s1_res["temp_password"]
    s2 = ad.post("/api/students", json={"name": "Unverified Stu", "email": "s2@mncl.edu", "roll_number": "2", "enrollment_number": "MNEN2", "department_id": dept, "semester": 1, "division": "A"}).json()["student"]

    st1 = TestClient(app)
    assert st1.post("/api/auth/login", json={"identifier": "s1@mncl.edu", "password": s1_pw, "role": "STUDENT", "institution_code": "MNCL"}).status_code == 200
    st1.post("/api/auth/change-password", json={"current_password": s1_pw, "new_password": "new-s1-password"})

    # 1. Cannot use student's own email for guardian verification (400)
    assert ad.post("/api/monthly-reports/guardian-verifications", json={"student_id": s1["id"], "guardian_email": "s1@mncl.edu"}).status_code == 400

    # 2. Request guardian verification: response MUST NOT leak raw verification_token
    req = ad.post("/api/monthly-reports/guardian-verifications", json={"student_id": s1["id"], "guardian_email": "guardian1@example.org"})
    assert req.status_code == 200, req.text
    assert "verification_token" not in req.json()

    # Simulate reading the token from the guardian's inbox notification
    with transaction(write=False) as conn:
        ntf_body = conn.execute(
            "SELECT body FROM notifications WHERE channel = 'GUARDIAN_VERIFY' AND recipient = 'guardian1@example.org' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()[0]
    m = re.search(r"verification code:\s+(\S+)", ntf_body)
    assert m, f"Token missing from email body: {ntf_body}"
    token = m.group(1)

    # Phase 10 regression: GUARDIAN_VERIFY token MUST NOT appear in student's GET /api/state before OR after delivery
    before_notifs = st1.get("/api/state").json()["notifications"]
    assert all(n["channel"] not in ("GUARDIAN_VERIFY", "PARENT_COMMUNICATION", "MONTHLY_REPORT") for n in before_notifs)
    assert all(token not in (n.get("body") or "") for n in before_notifs)
    with patch("app.services.settings.smtp_host", "smtp.test.local"), patch("app.services.deliver_alert", return_value=("SENT", None)):
        flush_queued_alerts()
    after_notifs = st1.get("/api/state").json()["notifications"]
    assert all(n["channel"] not in ("GUARDIAN_VERIFY", "PARENT_COMMUNICATION", "MONTHLY_REPORT") for n in after_notifs)
    assert all(token not in (n.get("body") or "") for n in after_notifs)

    # Atomic single-use confirmation
    conf = TestClient(app).post("/api/monthly-reports/guardian-verifications/confirm", json={"token": token})
    assert conf.status_code == 200, conf.text
    assert conf.json()["status"] == "VERIFIED"
    assert TestClient(app).post("/api/monthly-reports/guardian-verifications/confirm", json={"token": token}).status_code == 409

    # 3. Schedule config + background scheduler creates exactly ONE DRAFT batch
    sc = ad.put("/api/monthly-reports/schedule", json={"day_of_month": 5, "enabled": True, "require_admin_approval": True})
    assert sc.status_code == 200, sc.text
    created_first = run_due_monthly_report_schedules(today=datetime(2027, 2, 10))
    created_second = run_due_monthly_report_schedules(today=datetime(2027, 2, 11))
    assert created_first == 1
    assert created_second == 0

    batches = ad.get("/api/monthly-reports/batches").json()["batches"]
    assert len(batches) == 1
    batch_id = batches[0]["id"]
    assert batches[0]["report_month"] == "2027-02"
    assert batches[0]["status"] == "DRAFT"

    # Duplicate manual generation rejected (409)
    assert ad.post("/api/monthly-reports/generate", json={"report_month": "2027-02"}).status_code == 409

    # 4. Cannot distribute before approval (409)
    assert ad.post(f"/api/monthly-reports/batches/{batch_id}/distribute").status_code == 409
    assert ad.put(f"/api/monthly-reports/batches/{batch_id}/approve").status_code == 200

    # 5. Distribute queues ONLY verified guardian (s1) and skips unverified (s2)
    dist = ad.post(f"/api/monthly-reports/batches/{batch_id}/distribute")
    assert dist.status_code == 200, dist.text
    assert dist.json()["queued"] == 1
    assert dist.json()["skipped_unverified"] == 1

    # 6. Worker failure propagates FAILED to monthly_report_deliveries
    with patch("app.services.settings.smtp_host", "smtp.test.local"), patch("app.services.deliver_alert", return_value=("FAILED", "SMTP timeout")):
        flush_queued_alerts()
    deliveries = ad.get(f"/api/monthly-reports/batches/{batch_id}").json()["deliveries"]
    d_s1 = next(d for d in deliveries if d["student_id"] == s1["id"])
    assert d_s1["status"] == "FAILED"
    assert d_s1["error"] == "SMTP timeout"

    # 7. Retry queues a fresh notification and worker propagates SENT
    retry_res = ad.post(f"/api/monthly-reports/deliveries/{d_s1['id']}/retry")
    assert retry_res.status_code == 200, retry_res.text
    with patch("app.services.settings.smtp_host", "smtp.test.local"), patch("app.services.deliver_alert", return_value=("SENT", None)):
        flush_queued_alerts()
    deliveries_after = ad.get(f"/api/monthly-reports/batches/{batch_id}").json()["deliveries"]
    d_s1_after = next(d for d in deliveries_after if d["student_id"] == s1["id"])
    assert d_s1_after["status"] == "SENT"

    # 8. Student PDF report card returns valid PDF with private no-store headers
    pdf = ad.get(f"/api/monthly-reports/batches/{batch_id}/student/{s1['id']}/pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-1.4")
    assert "no-store" in pdf.headers.get("cache-control", "")

    # 9. Revoking guardian verification blocks retry (409)
    with transaction() as conn:
        conn.execute("UPDATE monthly_report_deliveries SET status = 'FAILED' WHERE id = ?", (d_s1["id"],))
        conn.execute("UPDATE guardian_verifications SET status = 'REVOKED' WHERE student_id = ?", (s1["id"],))
    assert ad.post(f"/api/monthly-reports/deliveries/{d_s1['id']}/retry").status_code == 409
