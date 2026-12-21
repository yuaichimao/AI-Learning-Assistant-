def test_faq_management(client, headers):
    create = client.post("/api/v1/courses/CS101/faqs", headers=headers["teacher"],
                         json={"question": "栈和队列有什么区别？", "answer": "栈后进先出，队列先进先出。"})
    assert create.status_code == 200
    fid = create.json()["data"]["id"]
    listed = client.get("/api/v1/courses/CS101/faqs", headers=headers["student"]).json()["data"]
    assert any(f["id"] == fid for f in listed)
    forbidden = client.post("/api/v1/courses/CS101/faqs", headers=headers["student"],
                            json={"question": "q", "answer": "a"})
    assert forbidden.status_code == 403
    delete = client.delete(f"/api/v1/courses/faqs/{fid}", headers=headers["teacher"])
    assert delete.status_code == 200
    assert all(f["id"] != fid for f in client.get("/api/v1/courses/CS101/faqs", headers=headers["student"]).json()["data"])


def test_user_status_management(client, headers):
    users = client.get("/api/v1/admin/users", headers=headers["admin"]).json()["data"]
    assert {u["username"] for u in users} >= {"student", "teacher", "admin"}
    disable = client.put("/api/v1/admin/users/u_student/status", headers=headers["admin"],
                         json={"status": "disabled"})
    assert disable.status_code == 200
    login = client.post("/api/v1/auth/login", json={"username": "student", "password": "student123"})
    assert login.status_code == 403
    enable = client.put("/api/v1/admin/users/u_student/status", headers=headers["admin"],
                        json={"status": "active"})
    assert enable.status_code == 200
    self_disable = client.put("/api/v1/admin/users/u_admin/status", headers=headers["admin"],
                              json={"status": "disabled"})
    assert self_disable.status_code == 400


def test_admin_course_chapter_knowledge_point(client, headers):
    course = client.post("/api/v1/admin/courses", headers=headers["admin"],
                         json={"id": "CS999", "name": "测试课程", "description": "测试", "credit": 2}).json()["data"]
    assert course["id"] == "CS999"
    chapter = client.post("/api/v1/admin/chapters", headers=headers["admin"],
                          json={"courseId": "CS999", "title": "第1章 测试", "orderNo": 1}).json()["data"]
    kp = client.post("/api/v1/admin/knowledge-points", headers=headers["admin"],
                     json={"courseId": "CS999", "name": "测试知识点", "difficulty": 2, "orderNo": 1}).json()["data"]
    assert kp["courseId"] == "CS999"
    chapters = client.get("/api/v1/courses/CS999/chapters", headers=headers["admin"]).json()["data"]
    assert chapters[0]["id"] == chapter["id"]
    bad_pre = client.post("/api/v1/admin/knowledge-points", headers=headers["admin"],
                          json={"courseId": "CS999", "name": "错误先修", "prerequisiteId": "kp_1"})
    assert bad_pre.status_code == 400


def test_resource_favorites_toggle(client, headers):
    toggle = client.post("/api/v1/favorites", headers=headers["student"],
                         json={"targetType": "resource", "targetId": "r_1"})
    assert toggle.status_code == 200 and toggle.json()["data"]["favorited"] is True
    listed = client.get("/api/v1/favorites?targetType=resource", headers=headers["student"]).json()["data"]
    assert any(x["targetId"] == "r_1" for x in listed)
    again = client.post("/api/v1/favorites", headers=headers["student"],
                        json={"targetType": "resource", "targetId": "r_1"})
    assert again.json()["data"]["favorited"] is False
    missing = client.post("/api/v1/favorites", headers=headers["student"],
                          json={"targetType": "resource", "targetId": "no_such"})
    assert missing.status_code == 404
