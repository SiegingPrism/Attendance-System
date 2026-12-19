"""Phase 8 tests: onboarding checklist, branding, departments, sample data, and batch rollback."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase8_onboarding_branding_sample_data_and_rollback(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200

    inst_res = sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Sunrise Academy",
            "code": "SUNRISE",
            "institution_type": "SCHOOL",
            "admin_name": "Sunrise Admin",
            "admin_email": "admin@sunrise.edu",
            "admin_password": "sunrise-password-1",
        },
    )
    assert inst_res.status_code == 200, inst_res.text

    admin = TestClient(app)
    assert admin.post(
        "/api/auth/login",
        json={"identifier": "admin@sunrise.edu", "password": "sunrise-password-1", "role": "ADMIN", "institution_code": "SUNRISE"},
    ).status_code == 200

    # 1. Fresh institution is not yet launch ready
    st0 = admin.get("/api/onboarding/status")
    assert st0.status_code == 200, st0.text
    assert st0.json()["launch_ready"] is False
    assert st0.json()["counts"]["students"] == 0

    # 2. Update branding & configuration
    br = admin.patch(
        "/api/onboarding/branding",
        json={
            "name": "Sunrise International School",
            "institution_type": "SCHOOL",
            "address": "12 Green Park",
            "primary_color": "#0d9488",
            "timezone": "Asia/Kolkata",
            "min_attendance_threshold": 0.80,
        },
    )
    assert br.status_code == 200, br.text
    assert br.json()["name"] == "Sunrise International School"
    assert br.json()["primary_color"] == "#0d9488"
    assert br.json()["min_attendance_threshold"] == 0.80

    # 3. Create department & detect duplicate code within same institution
    d1 = admin.post("/api/onboarding/departments", json={"name": "Primary Wing", "code": "PRI"})
    assert d1.status_code == 200, d1.text
    assert admin.post("/api/onboarding/departments", json={"name": "Primary Dup", "code": "PRI"}).status_code == 409

    # Bulk departments skips existing PRI
    bulk = admin.post(
        "/api/onboarding/departments/bulk",
        json={"departments": [{"name": "Primary Wing", "code": "PRI"}, {"name": "High School", "code": "HS"}]},
    )
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["added"] == 1
    assert bulk.json()["skipped"] == 1

    # 4. Load sample training data and verify readiness score increases
    smp = admin.post("/api/onboarding/sample-data")
    assert smp.status_code == 200, smp.text
    batch_id = smp.json()["batch_id"]

    # Create active academic year/term -> institution becomes launch ready
    assert admin.post("/api/terms", json={"name": "AY 2026-27", "start_date": "2026-06-01", "end_date": "2027-04-30"}).status_code == 200
    st1 = admin.get("/api/onboarding/status").json()
    assert st1["launch_ready"] is True
    assert st1["counts"]["students"] == 3
    assert st1["counts"]["faculty"] == 1

    # 5. Rollback sample data batch cleanly removes only sample records
    rb = admin.post(f"/api/onboarding/batches/{batch_id}/rollback")
    assert rb.status_code == 200, rb.text
    assert admin.post(f"/api/onboarding/batches/{batch_id}/rollback").status_code == 409

    st2 = admin.get("/api/onboarding/status").json()
    assert st2["counts"]["students"] == 0
    assert st2["counts"]["faculty"] == 0
    assert st2["counts"]["departments"] == 3  # Default GEN + PRI + HS preserved
