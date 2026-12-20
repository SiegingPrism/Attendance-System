"""Tests for automatic SCHOOL vs COLLEGE backend feature gating and document templates."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def _setup_school_and_college(server):
    sa = TestClient(app)
    r = sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    )
    assert r.status_code == 200, r.text

    assert sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Gate Test School",
            "code": "GSCH",
            "institution_type": "SCHOOL",
            "admin_name": "School Admin",
            "admin_email": "admin@gsch.edu",
            "admin_password": "password-sch-1",
        },
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Gate Test College",
            "code": "GCOL",
            "institution_type": "COLLEGE",
            "admin_name": "College Admin",
            "admin_email": "admin@gcol.edu",
            "admin_password": "password-col-1",
        },
    ).status_code == 200

    school_admin = TestClient(app)
    assert school_admin.post(
        "/api/auth/login",
        json={"identifier": "admin@gsch.edu", "password": "password-sch-1", "role": "ADMIN", "institution_code": "GSCH"},
    ).status_code == 200

    college_admin = TestClient(app)
    assert college_admin.post(
        "/api/auth/login",
        json={"identifier": "admin@gcol.edu", "password": "password-col-1", "role": "ADMIN", "institution_code": "GCOL"},
    ).status_code == 200

    return school_admin, college_admin


def test_college_vs_school_document_templates(server):
    school_admin, college_admin = _setup_school_and_college(server)

    r_col = college_admin.get("/api/documents/templates")
    assert r_col.status_code == 200, r_col.text
    col_data = r_col.json()
    assert col_data["institution_type"] == "COLLEGE"
    col_codes = {t["code"] for t in col_data["templates"]}
    assert "HALL_TICKET" in col_codes
    assert "CONDONATION_APP" in col_codes
    assert "TRANSFER_CERT" not in col_codes

    r_sch = school_admin.get("/api/documents/templates")
    assert r_sch.status_code == 200, r_sch.text
    sch_data = r_sch.json()
    assert sch_data["institution_type"] == "SCHOOL"
    sch_codes = {t["code"] for t in sch_data["templates"]}
    assert "TRANSFER_CERT" in sch_codes
    assert "PROGRESS_REPORT" in sch_codes
    assert "HALL_TICKET" not in sch_codes


def test_school_mode_blocks_batch_and_detention_mutations(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Gate Block School",
            "code": "GBLK",
            "institution_type": "SCHOOL",
            "admin_name": "Block Admin",
            "admin_email": "admin@gblk.edu",
            "admin_password": "password-blk-1",
        },
    ).status_code == 200

    school_admin = TestClient(app)
    assert school_admin.post(
        "/api/auth/login",
        json={"identifier": "admin@gblk.edu", "password": "password-blk-1", "role": "ADMIN", "institution_code": "GBLK"},
    ).status_code == 200

    # Seed one department, student, subject, faculty, class, and exam
    dept_id = school_admin.get("/api/state").json()["departments"][0]["id"]
    stu = school_admin.post(
        "/api/students",
        json={
            "name": "Test Pupil",
            "roll_number": "1",
            "enrollment_number": "GBLK001",
            "department_id": dept_id,
            "semester": 8,
            "division": "A",
            "email": "pupil@gblk.edu",
        },
    )
    assert stu.status_code == 200, stu.text
    stu_id = stu.json()["student"]["id"]

    # Creating a batch is rejected in SCHOOL mode
    rb = school_admin.post("/api/batches", json={"class_id": "cls-any", "name": "B1", "batch_type": "LAB"})
    assert rb.status_code == 403, rb.text
    assert "College mode" in rb.json()["detail"]

    # Auto-splitting a class is rejected in SCHOOL mode
    ra = school_admin.post("/api/batches/auto-split", json={"class_id": "cls-any", "num_batches": 2, "batch_type": "LAB"})
    assert ra.status_code == 403, ra.text

    # Creating an exam is allowed, but marking DETAINED is rejected in SCHOOL mode
    ex = school_admin.post("/api/exams", json={"name": "Term Assessment", "exam_type": "FINAL"})
    assert ex.status_code == 200, ex.text
    exam_id = ex.json()["id"]

    rd = school_admin.post(
        f"/api/exams/{exam_id}/decisions",
        json={"student_id": stu_id, "decision": "DETAINED", "reason": "Test detention block"},
    )
    assert rd.status_code == 403, rd.text
    assert "College mode" in rd.json()["detail"]

    # Non-detention decisions remain allowed
    rp = school_admin.post(
        f"/api/exams/{exam_id}/decisions",
        json={"student_id": stu_id, "decision": "PENDING_REVIEW", "reason": "Parent review"},
    )
    assert rp.status_code == 200, rp.text


def test_institution_logo_upload_and_public_branding(server):
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    assert sa.post(
        "/api/super-admin/institutions",
        json={
            "name": "Logo Test Academy",
            "code": "LOGO1",
            "institution_type": "SCHOOL",
            "admin_name": "Logo Admin",
            "admin_email": "admin@logo1.edu",
            "admin_password": "password-logo-1",
        },
    ).status_code == 200

    admin = TestClient(app)
    assert admin.post(
        "/api/auth/login",
        json={"identifier": "admin@logo1.edu", "password": "password-logo-1", "role": "ADMIN", "institution_code": "LOGO1"},
    ).status_code == 200

    # Minimal valid 1x1 PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
        b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    up = admin.post("/api/onboarding/logo", files={"file": ("crest.png", png_bytes, "image/png")})
    assert up.status_code == 200, up.text
    assert up.json()["logo_url"].startswith("data:image/png;base64,")

    # Public (unauthenticated) branding lookup returns logo & school mode
    anon = TestClient(app)
    pub = anon.get("/api/auth/institution-branding?code=LOGO1")
    assert pub.status_code == 200, pub.text
    data = pub.json()
    assert data["name"] == "Logo Test Academy"
    assert data["institution_type"] == "SCHOOL"
    assert data["logo_url"].startswith("data:image/png;base64,")

    # Removing logo clears it from public branding
    rm = admin.delete("/api/onboarding/logo")
    assert rm.status_code == 200, rm.text
    pub2 = anon.get("/api/auth/institution-branding?code=LOGO1")
    assert pub2.status_code == 200
    assert pub2.json()["logo_url"] == ""

