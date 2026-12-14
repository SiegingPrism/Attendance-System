from conftest import login


def test_syllabus_import_is_admin_only_and_atomic(server):
    admin = login(server, "dean.academics@college.edu", "admin2026", "ADMIN")
    faculty = login(server, "EMP-101", "password123", "FACULTY")
    state = faculty.get("/api/state").json()
    class_subject_id = next(
        cls["subject_id"] for cls in state["classes"]
        if cls["faculty_id"] == state["me"]["faculty_id"]
    )
    subject = next(row for row in state["subjects"] if row["id"] == class_subject_id)
    update = {"subject_code": subject["code"].lower(), "syllabus": "Unit 1\nCourse introduction"}
    url = "/api/subjects/syllabus"

    assert faculty.post(url, json={"rows": [update]}).status_code == 403
    invalid = {"subject_code": "missing-subject", "syllabus": "Invalid"}
    assert admin.post(url, json={"rows": [update, invalid]}).status_code == 400

    def current_syllabus():
        subjects = faculty.get("/api/state").json()["subjects"]
        return next(row["syllabus"] for row in subjects if row["id"] == class_subject_id)

    assert current_syllabus() == subject["syllabus"]
    response = admin.post(url, json={"rows": [update]})
    assert response.status_code == 200, response.text
    assert response.json() == {"updated": 1}
    assert current_syllabus() == update["syllabus"]
