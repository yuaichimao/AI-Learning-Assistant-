def test_teacher_upload_records(client, headers):
    upload = client.post("/api/v1/resources", headers=headers["teacher"],
                         data={"title": "上传记录测试资源", "chapterId": "ch_1", "content": "上传记录测试正文。"}).json()["data"]
    mine = client.get("/api/v1/resources/mine", headers=headers["teacher"]).json()["data"]
    assert any(r["id"] == upload["id"] for r in mine)
    assert client.get("/api/v1/resources/mine", headers=headers["student"]).status_code == 403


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
    duplicate_chapter = client.post(f"/api/v1/courses/{course['id']}/chapters", headers=headers["teacher"],
                                    json={"courseId": course["id"], "title": "第1章 测试基础", "orderNo": 2})
    assert duplicate_chapter.status_code == 400
    assert client.post("/api/v1/courses", headers=headers["student"], json={"name": "无权限"}).status_code == 403

    mismatch_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                                  data={"title": "跨课程知识点资料", "chapterId": "ch_1",
                                        "knowledgePointIds": "kp_6", "content": "线性表基础内容。"})
    assert mismatch_upload.status_code == 400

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

    ok_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                            data={"title": "AI 审批通过资源", "chapterId": "ch_1", "content": "线性表是有序数据元素的集合，支持插入删除和查找。"}).json()["data"]
    ok_review = client.post(f"/api/v1/admin/resources/{ok_upload['id']}/ai-review", headers=headers["admin"])
    assert ok_review.status_code == 200
    assert ok_review.json()["data"]["status"] == "approved"
    assert ok_review.json()["data"]["decision"] == "approved"

    unrelated_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                                   data={"title": "天气随笔", "chapterId": "ch_1", "content": "今天天气晴朗，适合出去散步和看电影。"}).json()["data"]
    unrelated_review = client.post(f"/api/v1/admin/resources/{unrelated_upload['id']}/ai-review", headers=headers["admin"])
    assert unrelated_review.status_code == 200
    assert unrelated_review.json()["data"]["status"] == "rejected"

    dup_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                             data={"title": "AI 审批重复资源", "chapterId": "ch_1", "content": "线性表是有序数据元素的集合，支持插入删除和查找。"}).json()["data"]
    dup_review = client.post(f"/api/v1/admin/resources/{dup_upload['id']}/ai-review", headers=headers["admin"])
    assert dup_review.status_code == 200
    assert dup_review.json()["data"]["status"] == "rejected"

    bad_upload = client.post("/api/v1/resources", headers=headers["teacher"],
                             data={"title": "AI 审批驳回资源", "chapterId": "ch_1", "content": "本课程可以提供代考服务，加QQ联系。"}).json()["data"]
    bad_review = client.post(f"/api/v1/admin/resources/{bad_upload['id']}/ai-review", headers=headers["admin"])
    assert bad_review.status_code == 200
    assert bad_review.json()["data"]["status"] == "rejected"

    delete = client.delete(f"/api/v1/admin/resources/{ok_upload['id']}", headers=headers["admin"])
    assert delete.status_code == 200
    ids = [r["id"] for r in client.get("/api/v1/admin/resources", headers=headers["admin"]).json()["data"]]
    assert ok_upload["id"] not in ids
    assert client.delete(f"/api/v1/admin/resources/{bad_upload['id']}", headers=headers["student"]).status_code == 403


def test_resource_favorites_toggle(client, headers):
    toggle = client.post("/api/v1/favorites", headers=headers["student"],
                         json={"targetType": "resource", "targetId": "r_1"})
    assert toggle.status_code == 200 and toggle.json()["data"]["favorited"] is True
    listed = client.get("/api/v1/favorites?targetType=resource", headers=headers["student"]).json()["data"]
    fav_item = next(x for x in listed if x["targetId"] == "r_1")
    assert fav_item["title"] == "线性表课件"
    assert fav_item["courseName"] == "数据结构"
    again = client.post("/api/v1/favorites", headers=headers["student"],
                        json={"targetType": "resource", "targetId": "r_1"})
    assert again.json()["data"]["favorited"] is False
    missing = client.post("/api/v1/favorites", headers=headers["student"],
                          json={"targetType": "resource", "targetId": "no_such"})
    assert missing.status_code == 404

    path_fav = client.post("/api/v1/favorites", headers=headers["student"],
                           json={"targetType": "path", "targetId": "any_path"})
    assert path_fav.status_code == 400
