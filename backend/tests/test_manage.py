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


def test_teacher_courses_and_audit_records(client, headers):
    course = client.post("/api/v1/courses", headers=headers["teacher"],
                         json={"name": "软件测试", "description": "测试课程"}).json()["data"]
    assert course["name"] == "软件测试"
    chapter = client.post(f"/api/v1/courses/{course['id']}/chapters", headers=headers["teacher"],
                          json={"courseId": course["id"], "title": "第1章 测试基础", "orderNo": 1})
    assert chapter.status_code == 200
    chapters = client.get(f"/api/v1/courses/{course['id']}/chapters", headers=headers["student"]).json()["data"]
    assert chapters[0]["title"] == "第1章 测试基础"
    assert client.post("/api/v1/courses", headers=headers["student"], json={"name": "无权限"}).status_code == 403

    upload = client.post("/api/v1/resources", headers=headers["teacher"],
                         data={"title": "审核记录测试资源", "chapterId": "ch_1", "content": "审核记录测试正文。"})
    assert upload.status_code == 200
    rid = upload.json()["data"]["id"]
    audit = client.post("/api/v1/admin/audit", headers=headers["admin"],
                        json={"targetType": "resource", "targetId": rid, "result": "approved", "remark": "审核通过"})
    assert audit.status_code == 200
    records = client.get("/api/v1/admin/audit-records", headers=headers["admin"]).json()["data"]
    assert any(r["targetId"] == rid and r["result"] == "approved" for r in records)
    assert client.post("/api/v1/admin/courses", headers=headers["admin"],
                       json={"name": "不应存在的课程"}).status_code in {404, 405}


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
