import pytest
from app.config import settings, validate_environment
from conftest import login


def test_no_production_fallback(monkeypatch):
    monkeypatch.setattr(settings, "production", True)
    monkeypatch.setattr(settings, "database_url", None)
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        validate_environment()


def test_no_production_reset(server, monkeypatch):
    admin = login(server, "dean.academics@college.edu", "admin2026")
    monkeypatch.setattr(settings, "production", True)
    assert server.post("/api/auth/login", json={
        "identifier": "dean.academics@college.edu", "password": "admin2026"
    }).status_code == 401
    assert admin.post("/api/admin/reset-demo").status_code == 403


def test_health_headers(server):
    r = server.get("/api/health")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
