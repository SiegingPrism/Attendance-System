"""Tests for Phase 5 admin backup export and RBAC."""
from __future__ import annotations

from conftest import login


def test_admin_backup_export_and_rbac(server):
    student = login(server, "EN202401", "password123", "STUDENT")
    assert student.get("/api/admin/backup").status_code == 403

    faculty = login(server, "EMP-101", "password123", "FACULTY")
    assert faculty.get("/api/admin/backup").status_code == 403

    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    res = admin.get("/api/admin/backup")
    assert res.status_code == 200, res.text
    data = res.json()
    assert "exported_at" in data
    tables = data["tables"]
    assert "students" in tables and len(tables["students"]) > 0
    assert "records" in tables and "sessions" in tables
    assert "auth_tokens" not in tables and "users" not in tables
