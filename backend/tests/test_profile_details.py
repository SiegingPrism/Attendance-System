from conftest import login


def test_private_profiles(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    teacher = login(server, "EMP-101", "password123", "FACULTY")
    student = dict(name="Example Student", roll_number="D100", enrollment_number="DETAIL100",
                   department_id="dept-ce", semester=3, division="A")
    details = dict(guardian_name="Example Guardian", guardian_phone="+91 9999900000",
                   admission_date="2026-06-01", date_of_birth="2011-11-20")
    response = admin.post("/api/students/import", json={"students": [{**student, "details": details}]})
    assert response.status_code == 200, response.text
    state = admin.get("/api/state")
    assert "Example Guardian" not in state.text
    assert "Example Guardian" not in admin.get("/api/admin/backup").text
    sid = next(s["id"] for s in state.json()["students"] if s["enrollment_number"] == "DETAIL100")
    path = f"/api/students/{sid}/details"
    assert teacher.get(path).status_code == 403
    assert teacher.put(path, json=details).status_code == 403
    assert admin.post("/api/students/import", json={"students": [student]}).status_code == 200
    wrong = {**student, "enrollment_number": "OTHER999", "details": {"guardian_name": "Other"}}
    assert admin.post("/api/students/import", json={"students": [wrong]}).status_code == 409
    assert admin.get(path).json()["guardian_name"] == "Example Guardian"
    assert admin.put(path, json={"guardian_email": "bad"}).status_code == 422
    assert admin.put(path, json={"guardian_phone": None, "guardian_name": "Updated"}).status_code == 200
    assert admin.get(path).json()["guardian_phone"] is None
    assert admin.get(path).json()["guardian_name"] == "Updated"
    fac = dict(name="Example Teacher", email="examplefaculty@example.org", employee_id="DETFAC",
               department_id="dept-ce", details={"joining_date":"2022-01-30","experience_years":0})
    response = admin.post("/api/faculty/bulk", json={"faculty":[fac]})
    assert response.status_code == 200, response.text
    fid = next(f["id"] for f in admin.get("/api/state").json()["faculty"] if f["employee_id"] == "DETFAC")
    path = f"/api/faculty/{fid}/details"
    assert admin.get(path).json()["experience_years"] == 0
    assert admin.put(path, json={"guardian_name": "invalid"}).status_code == 422
    assert admin.put(path, json={"specialization": "Geography"}).status_code == 200
    assert admin.get(path).json()["specialization"] == "Geography"
