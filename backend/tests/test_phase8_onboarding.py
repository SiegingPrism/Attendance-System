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

    # 4. Load sample training data: excluded from launch-readiness counts
    smp = admin.post("/api/onboarding/sample-data")
    assert smp.status_code == 200, smp.text
    batch_id = smp.json()["batch_id"]
    sample_cls_ids = set(smp.json()["created"]["classes"])
    sample_stu_ids = set(smp.json()["created"]["students"])

    # Create active academic year/term; training data alone must NOT make launch_ready True
    assert admin.post("/api/terms", json={"name": "AY 2026-27", "start_date": "2026-06-01", "end_date": "2027-04-30"}).status_code == 200
    st1 = admin.get("/api/onboarding/status").json()
    assert st1["launch_ready"] is False
    assert st1["counts"]["students"] == 0
    assert st1["counts"]["faculty"] == 0

    # Sample students are enrolled ONLY in sample classes created by the batch
    state_after_sample = admin.get("/api/state").json()
    for e in state_after_sample["enrollments"]:
        if e["student_id"] in sample_stu_ids:
            assert e["class_id"] in sample_cls_ids

    # 5. Rollback sample data batch cleanly removes only sample records
    rb = admin.post(f"/api/onboarding/batches/{batch_id}/rollback")
    assert rb.status_code == 200, rb.text
    assert admin.post(f"/api/onboarding/batches/{batch_id}/rollback").status_code == 409

    st2 = admin.get("/api/onboarding/status").json()
    assert st2["counts"]["students"] == 0
    assert st2["counts"]["faculty"] == 0
    assert st2["counts"]["departments"] == 3  # Default GEN + PRI + HS preserved


def test_phase8_1_rollback_dependency_protection_and_sample_isolation(server):
    admin = TestClient(app)
    assert admin.post(
        "/api/auth/login",
        json={"identifier": "dean.academics@college.edu", "password": "admin2026", "role": "ADMIN"},
    ).status_code == 200

    # 1. Existing classes in inst-default must NOT receive sample student enrollments
    existing_cls_ids = {c["id"] for c in admin.get("/api/state").json()["classes"]}
    smp = admin.post("/api/onboarding/sample-data")
    assert smp.status_code == 200, smp.text
    sample_stu_ids = set(smp.json()["created"]["students"])
    sample_cls_ids = set(smp.json()["created"]["classes"])
    sample_batch_id = smp.json()["batch_id"]

    enrs = admin.get("/api/state").json()["enrollments"]
    for e in enrs:
        if e["student_id"] in sample_stu_ids:
            assert e["class_id"] not in existing_cls_ids
            assert e["class_id"] in sample_cls_ids

    assert admin.post(f"/api/onboarding/batches/{sample_batch_id}/rollback").status_code == 200

    # 2. Department rollback returns 409 when a subject depends on that department
    bulk_d = admin.post("/api/onboarding/departments/bulk", json={"departments": [{"name": "Robotics", "code": "ROB"}]})
    assert bulk_d.status_code == 200, bulk_d.text
    rob_id = bulk_d.json()["ids"][0]
    batches = admin.get("/api/onboarding/status").json()["batches"]
    dept_batch = next(b for b in batches if b["entity_type"] == "DEPARTMENTS" and not b["rolled_back_at"])

    sub = admin.post("/api/onboarding/subjects/bulk", json={"subjects": [{"name": "Kinematics", "code": "ROB-101", "credits": 4, "semester": 3, "department_id": rob_id}]})
    assert sub.status_code == 200, sub.text

    blocked_rb = admin.post(f"/api/onboarding/batches/{dept_batch['id']}/rollback")
    assert blocked_rb.status_code == 409
    assert "depend" in blocked_rb.json()["detail"].lower()

    # Rollback subject batch first, then department batch rollback succeeds
    sub_batch = next(b for b in admin.get("/api/onboarding/status").json()["batches"] if b["entity_type"] == "SUBJECTS" and not b["rolled_back_at"])
    assert admin.post(f"/api/onboarding/batches/{sub_batch['id']}/rollback").status_code == 200
    assert admin.post(f"/api/onboarding/batches/{dept_batch['id']}/rollback").status_code == 200


def test_phase8_2_sample_reverse_isolation_attendance_protect_and_class_rollback(server):
    admin = TestClient(app)
    assert admin.post(
        "/api/auth/login",
        json={"identifier": "dean.academics@college.edu", "password": "admin2026", "role": "ADMIN"},
    ).status_code == 200

    # 1. Load sample data, then import a real student in Sem 3 Div A
    smp = admin.post("/api/onboarding/sample-data")
    assert smp.status_code == 200, smp.text
    sample_batch_id = smp.json()["batch_id"]
    sample_cls_ids = set(smp.json()["created"]["classes"])

    imp_s = admin.post(
        "/api/students/import",
        json={"students": [{"name": "Real Student 82", "roll_number": "82", "enrollment_number": "EN-REAL-82", "semester": 3, "division": "A"}]},
    )
    assert imp_s.status_code == 200, imp_s.text
    st = admin.get("/api/state").json()
    real_stu = next(s for s in st["students"] if s["enrollment_number"] == "EN-REAL-82")
    real_enr_classes = {e["class_id"] for e in st["enrollments"] if e["student_id"] == real_stu["id"]}
    assert not (real_enr_classes & sample_cls_ids)
    # Sample data rollback still succeeds with 200 because real student was never enrolled in sample classes
    assert admin.post(f"/api/onboarding/batches/{sample_batch_id}/rollback").status_code == 200

    # 2. Recording attendance blocks student import rollback with 409 (preserves history)
    stu_batch = next(b for b in admin.get("/api/onboarding/status").json()["batches"] if b["entity_type"] == "STUDENTS" and not b["rolled_back_at"])
    target_cls_id = next(iter(real_enr_classes))
    rc = admin.post(
        "/api/roll-call",
        json={"class_id": target_cls_id, "date": "2026-12-19", "topic": "Safety Check", "roster": [{"student_id": real_stu["id"], "status": "PRESENT"}]},
    )
    assert rc.status_code == 200, rc.text
    assert admin.post(f"/api/onboarding/batches/{stu_batch['id']}/rollback").status_code == 409
    assert any(r["student_id"] == real_stu["id"] for r in admin.get("/api/state").json()["records"])

    # 3. Timetable import into an existing cohort can be immediately rolled back (auto-enrollments tracked)
    st_now = admin.get("/api/state").json()
    sub_id = st_now["subjects"][0]["id"]
    fac_id = st_now["faculty"][0]["id"]
    imp_c = admin.post(
        "/api/classes/bulk",
        json={
            "faculty_id": fac_id,
            "classes": [{"subject_id": sub_id, "faculty_id": fac_id, "semester": 3, "division": "A", "room": "R999", "schedule_time": "05:00 PM - 06:00 PM", "day_of_week": "FRI"}],
        },
    )
    assert imp_c.status_code == 200, imp_c.text
    cls_batch = next(b for b in admin.get("/api/onboarding/status").json()["batches"] if b["entity_type"] == "CLASSES" and not b["rolled_back_at"])
    rb_c = admin.post(f"/api/onboarding/batches/{cls_batch['id']}/rollback")
    assert rb_c.status_code == 200, rb_c.text


def test_phase8_3_promotion_transfer_and_elective_block_sample_mixing(server):
    admin = TestClient(app)
    assert admin.post(
        "/api/auth/login",
        json={"identifier": "dean.academics@college.edu", "password": "admin2026", "role": "ADMIN"},
    ).status_code == 200

    # Load sample data (creates sample classes in Semester 3 Division A in college mode)
    # Create a dedicated institution so Grade 8 Div A has ONLY sample classes
    sa = TestClient(app)
    assert sa.post(
        "/api/auth/login",
        json={"identifier": "superadmin@attendpulse.io", "password": "superadmin2026", "role": "ADMIN"},
    ).status_code == 200
    inst_res = sa.post(
        "/api/super-admin/institutions",
        json={"name": "Sample Guard School", "code": "SMPGRD", "institution_type": "SCHOOL", "admin_name": "SG Admin", "admin_email": "admin@smpgrd.edu", "admin_password": "sg-password-1"},
    )
    assert inst_res.status_code == 200, inst_res.text
    sg = TestClient(app)
    assert sg.post(
        "/api/auth/login",
        json={"identifier": "admin@smpgrd.edu", "password": "sg-password-1", "role": "ADMIN", "institution_code": "SMPGRD"},
    ).status_code == 200

    # Add a regular subject & class in Grade 7 Div A, and a regular student in Grade 7 Div A
    sub = sg.post("/api/subjects", json={"name": "Real Math", "code": "RM-701", "credits": 4, "department_id": "dept-gen", "semester": 7}).json()
    cls7 = sg.post("/api/classes", json={"subject_id": sub["id"], "faculty_id": "", "semester": 7, "division": "A", "room": "101", "schedule_time": "09:00", "day_of_week": "MON"}).json()
    stu = sg.post("/api/students", json={"name": "Real Kid", "roll_number": "01", "enrollment_number": "SG-01", "semester": 7, "division": "A"}).json()["student"]

    # Load sample data -> creates ONLY sample classes in Grade 8 Div A
    smp = sg.post("/api/onboarding/sample-data").json()
    sample_cls_id = smp["created"]["classes"][0]
    sample_stu_id = smp["created"]["students"][0]

    # Manual enrollment mixing is blocked in both directions and leaves existing enrollments unchanged
    assert sg.put(f"/api/students/{stu['id']}/enrollments", json={"class_ids": [sample_cls_id]}).status_code == 400
    assert sg.put(f"/api/students/{sample_stu_id}/enrollments", json={"class_ids": [cls7["id"]]}).status_code == 400
    enr_check = sg.get("/api/state").json()["enrollments"]
    assert any(e["student_id"] == stu["id"] and e["class_id"] == cls7["id"] for e in enr_check)
    assert not any(e["student_id"] == stu["id"] and e["class_id"] == sample_cls_id for e in enr_check)
    assert not any(e["student_id"] == sample_stu_id and e["class_id"] == cls7["id"] for e in enr_check)

    # 1. Promotion into Grade 8 Div A (sample-only) MUST fail with 400 and preserve Grade 7 enrollments
    promo = sg.post("/api/students/promote", json={"student_ids": [stu["id"]], "target_semester": 8, "target_division": "A"})
    assert promo.status_code == 400
    st_after_promo = sg.get("/api/state").json()
    stu_now = next(s for s in st_after_promo["students"] if s["id"] == stu["id"])
    assert stu_now["semester"] == 7
    assert any(e["student_id"] == stu["id"] and e["class_id"] == cls7["id"] for e in st_after_promo["enrollments"])

    # 2. Temporary transfer & elective into sample class MUST fail with 400
    tr = sg.post(
        f"/api/students/{stu['id']}/transfer",
        json={"from_class_id": cls7["id"], "to_class_id": sample_cls_id, "effective_date": "2026-12-19", "end_date": "2026-12-25"},
    )
    assert tr.status_code == 400
    el = sg.post(
        f"/api/students/{stu['id']}/elective",
        json={"class_id": sample_cls_id, "effective_from": "2026-12-19"},
    )
    assert el.status_code == 400
    assert sg.get("/api/state").json()["enrollment_suspensions"] == []
    assert sg.get("/api/state").json()["enrollment_periods"] == []

    # Sample data rollback succeeds cleanly
    assert sg.post(f"/api/onboarding/batches/{smp['batch_id']}/rollback").status_code == 200
