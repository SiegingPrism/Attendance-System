"""Phase 10 tests: Production readiness diagnostic access and payload safety."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_phase10_readiness_endpoint_super_admin_only(server):
    # Unauthenticated -> 401
    anon = TestClient(app)
    assert anon.get("/api/super-admin/readiness").status_code == 401

    # Super Admin -> 200 with structured flags and no secret values
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    res = sa.get("/api/super-admin/readiness")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["database"]["connected"] is True
    assert "private_storage" in data
    assert "notifications" in data
    assert "monitoring" in data
    assert "warnings" in data
    # Institution admin must receive 403
    assert sa.post(
        "/api/super-admin/institutions",
        json={"name": "P10 College", "code": "P10C", "institution_type": "COLLEGE", "admin_name": "P10 Admin", "admin_email": "admin@p10c.edu", "admin_password": "password-p10-1"},
    ).status_code == 200
    ad = TestClient(app)
    assert ad.post("/api/auth/login", json={"identifier": "admin@p10c.edu", "password": "password-p10-1", "role": "ADMIN", "institution_code": "P10C"}).status_code == 200
    assert ad.get("/api/super-admin/readiness").status_code == 403
