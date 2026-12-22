def test_teacher_upload_and_admin_approve(client, headers):
    resp = client.post(
        "/api/v1/resources",
        headers=headers["teacher"],
        data={
            "title": "图的深度优先搜索补充讲义",
            "chapterId": "ch_4",
            "knowledgePointIds": "kp_4",
            "content": "",
        },
        files={"file": ("dfs.md", "深度优先搜索利用递归或栈访问图中顶点，访问后标记避免重复访问。".encode("utf-8"), "text/markdown")},
    )
    assert resp.status_code == 200, resp.text
    rid = resp.json()["data"]["id"]
    assert resp.json()["data"]["status"] == "pending"
    assert resp.json()["data"]["category"] == "courseware"
    assert resp.json()["data"]["categoryText"] == "课件"

    # 未审核资源不出现在学生资源列表
    listed = client.get("/api/v1/courses/CS101/resources", headers=headers["student"]).json()["data"]
    assert rid not in [r["id"] for r in listed]

    approve = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": rid, "result": "approved", "remark": "内容合格",
    })
    assert approve.status_code == 200
    data = approve.json()["data"]
    assert data["status"] == "approved"
    assert data["indexStatus"] == "indexed"
    assert data["kbVersion"] == 1
    assert data["sync"]["chunks"] >= 1

    listed = client.get("/api/v1/courses/CS101/resources", headers=headers["student"]).json()["data"]
    assert rid in [r["id"] for r in listed]

    # 新资源可被问答检索到
    ask = client.post("/api/v1/qa/ask", headers=headers["student"],
                      json={"courseId": "CS101", "question": "深度优先搜索怎么实现"}).json()["data"]
    assert any(s["resourceId"] == rid for s in ask["sources"])


def test_teacher_cannot_upload_for_student_and_invalid_input(client, headers):
    forbidden = client.post("/api/v1/resources", headers=headers["student"],
                            data={"title": "x", "chapterId": "ch_1", "content": "abc"})
    assert forbidden.status_code == 403

    bad_ext = client.post("/api/v1/resources", headers=headers["teacher"],
                          data={"title": "x", "chapterId": "ch_1", "content": "abc"},
                          files={"file": ("virus.exe", b"abc", "application/octet-stream")})
    assert bad_ext.status_code == 400

    empty = client.post("/api/v1/resources", headers=headers["teacher"],
                        data={"title": "空资源", "chapterId": "ch_1", "content": ""})
    assert empty.status_code == 400

    no_chapter = client.post("/api/v1/resources", headers=headers["teacher"],
                             data={"title": "x", "chapterId": "no_ch", "content": "abc"})
    assert no_chapter.status_code == 404

    bad_category = client.post("/api/v1/resources", headers=headers["teacher"],
                               data={"title": "x", "chapterId": "ch_1", "content": "abc", "category": "other"})
    assert bad_category.status_code == 400


def test_rejected_resource_not_indexed_and_version_increments(client, headers):
    up = client.post("/api/v1/resources", headers=headers["teacher"],
                     data={"title": "待审核讲义", "chapterId": "ch_1", "content": "线性表的链式存储结构。"}).json()["data"]
    reject = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": up["id"], "result": "rejected", "remark": "格式不符",
    }).json()["data"]
    assert reject["status"] == "rejected"
    assert reject["sync"] is None

    up2 = client.post("/api/v1/resources", headers=headers["teacher"],
                      data={"title": "顺序表补充", "chapterId": "ch_1", "content": "顺序表支持按下标随机访问。"}).json()["data"]
    admin = headers["admin"]
    first = client.post("/api/v1/admin/audit", headers=admin, json={
        "targetType": "resource", "targetId": up2["id"], "result": "approved",
    }).json()["data"]
    assert first["kbVersion"] == 1
    # 模拟资源重新审核同步一次，版本号应递增
    from app.core.database import SessionLocal
    from app.models import CourseResource
    from app.services.qa_service import sync_resource
    db = SessionLocal()
    try:
        r = db.get(CourseResource, up2["id"])
        second = sync_resource(db, r)
        assert second["version"] == 2
    finally:
        db.close()


def test_invalid_audit_requests(client, headers):
    bad_result = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": "r_1", "result": "unknown",
    })
    assert bad_result.status_code == 400
    missing = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": "r_missing", "result": "approved",
    })
    assert missing.status_code == 404
    bad_type = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "question", "targetId": "q_1", "result": "approved",
    })
    assert bad_type.status_code == 400


def test_feedback_submit(client, headers):
    resp = client.post("/api/v1/feedback", headers=headers["student"], json={
        "targetType": "qa", "targetId": "m_1", "score": 5, "content": "回答清楚",
    })
    assert resp.status_code == 200
    assert resp.json()["data"]["id"].startswith("f_")


def test_resource_library_and_detail(client, headers):
    library = client.get("/api/v1/resources/library", headers=headers["student"]).json()["data"]
    assert len(library) == 6
    assert all(r["status"] == "approved" for r in library)
    py = client.get("/api/v1/resources/library?courseId=CS102", headers=headers["student"]).json()["data"]
    assert [r["id"] for r in py] == ["r_6"]
    found = client.get("/api/v1/resources/library?q=二叉树", headers=headers["student"]).json()["data"]
    assert [r["id"] for r in found] == ["r_3"]

    detail = client.get("/api/v1/resources/r_3", headers=headers["student"]).json()["data"]
    assert "二叉树" in detail["content"]
    assert detail["courseId"] == "CS101"
    assert detail["knowledgePoints"][0]["id"] == "kp_3"
    download = client.get("/api/v1/resources/r_3/download", headers=headers["student"])
    assert download.status_code == 200
    assert "attachment" in download.headers.get("content-disposition", "")
    assert "二叉树" in download.text

    # 教师上传习题并审核通过后，资料库可按课本/习题分类筛选
    exercise = client.post(
        "/api/v1/resources", headers=headers["teacher"],
        data={"title": "链式存储习题", "chapterId": "ch_1", "content": "已知线性表采用链式存储，请分析插入和删除操作的时间复杂度。", "category": "exercise"},
    ).json()["data"]
    assert exercise["category"] == "exercise" and exercise["categoryText"] == "习题"
    approve_exercise = client.post("/api/v1/admin/audit", headers=headers["admin"], json={
        "targetType": "resource", "targetId": exercise["id"], "result": "approved", "remark": "习题审核通过",
    })
    assert approve_exercise.status_code == 200
    only_exercise = client.get("/api/v1/resources/library?category=exercise", headers=headers["student"]).json()["data"]
    assert [r["id"] for r in only_exercise] == [exercise["id"]]
    assert only_exercise[0]["categoryText"] == "习题"
    courseware = client.get("/api/v1/resources/library?category=courseware", headers=headers["student"]).json()["data"]
    assert len(courseware) == 6 and exercise["id"] not in [r["id"] for r in courseware]
    assert all(r["categoryText"] == "课件" for r in courseware)
    textbooks = client.get("/api/v1/resources/library?category=textbook", headers=headers["student"]).json()["data"]
    assert textbooks == []
    course_exercise = client.get("/api/v1/courses/CS101/resources?category=exercise", headers=headers["student"]).json()["data"]
    assert [r["id"] for r in course_exercise] == [exercise["id"]]


def test_teacher_mine_and_pending_detail_visibility(client, headers):
    up = client.post("/api/v1/resources", headers=headers["teacher"],
                     data={"title": "队列补充", "chapterId": "ch_2", "content": "队列是先进先出结构。"}).json()["data"]
    mine = client.get("/api/v1/resources/mine", headers=headers["teacher"]).json()["data"]
    assert any(r["id"] == up["id"] and r["status"] == "pending" for r in mine)
    own_detail = client.get(f"/api/v1/resources/{up['id']}", headers=headers["teacher"])
    assert own_detail.status_code == 200
    student_detail = client.get(f"/api/v1/resources/{up['id']}", headers=headers["student"])
    assert student_detail.status_code == 404
