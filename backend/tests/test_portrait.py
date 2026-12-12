from conftest import login

PORTRAIT = {"descriptor": [0.1] * 128, "consent": True}


def test_register_and_recognize(server):
    admin = login(server, "dean.academics@college.edu", "admin2026")
    data = {"name": "Photo Test", "roll_number": "P101", "portrait": PORTRAIT}
    created = admin.post("/api/students", json=data)
    assert created.status_code == 200, created.text
    student = created.json()["student"]
    assert student["face_registered"]
    try:
        faculty = login(server, "EMP-101", "password123")
        result = faculty.post("/api/classes/cls-dbms-3a/identify", json={"descriptors": [[0.11] * 128]})
        assert result.json()["matches"][0]["student_id"] == student["id"]
        other = {"name": "Second Test", "roll_number": "P102", "portrait": PORTRAIT}
        assert admin.post("/api/students", json=other).status_code == 409
        assert all(s["roll_number"] != "P102" for s in admin.get("/api/state").json()["students"])
    finally:
        admin.delete("/api/students/" + student["id"])


def test_existing_student_portrait(server):
    path = "/api/students/stu-1/portrait"
    for login_id in ("EMP-101", "EN202401"):
        client = login(server, login_id, "password123")
        assert client.post(path, json=PORTRAIT).status_code == 403
    admin = login(server, "dean.academics@college.edu", "admin2026")
    for invalid in ({"consent": False}, {"descriptor": [0] * 128}, {"descriptor": [1]}):
        assert admin.post(path, json={**PORTRAIT, **invalid}).status_code == 422
    assert admin.post(path, json=PORTRAIT).status_code == 200
    try:
        assert admin.post(path, json=PORTRAIT).status_code == 409
    finally:
        admin.delete("/api/students/stu-1/face")
