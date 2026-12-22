import json

from app.core.database import SessionLocal
from app.models import ChapterTest, LearningRecord


def _create_path(client, headers, course_id="CS101", chapter_ids=None):
    payload = {"courseId": course_id}
    if chapter_ids is not None:
        payload["chapterIds"] = chapter_ids
    resp = client.post("/api/v1/recommend/path", headers=headers["student"], json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def test_initial_path_respects_prerequisites(client, headers):
    data = _create_path(client, headers)
    assert data["status"] == "generated"
    assert data["coldStart"] is True
    assert data["agentMode"] == "rule"
    assert data["advice"]
    ids = [item["knowledgePointId"] for item in data["items"]]
    assert set(ids) == {"kp_1", "kp_2", "kp_3", "kp_4", "kp_5"}
    assert ids.index("kp_1") < ids.index("kp_2")
    assert ids.index("kp_1") < ids.index("kp_3")
    assert ids.index("kp_3") < ids.index("kp_4")
    assert ids.index("kp_1") < ids.index("kp_5")
    assert all("冷启动" not in item["reason"] for item in data["items"])
    assert all(item["chapterName"] for item in data["items"])


def test_mastered_points_filtered_and_reason_mentions_prerequisite(client, headers):
    db = SessionLocal()
    try:
        db.add(LearningRecord(student_id="u_student", knowledge_point_id="kp_1", mastery=85))
        db.commit()
    finally:
        db.close()
    data = _create_path(client, headers)
    assert data["coldStart"] is False
    ids = [item["knowledgePointId"] for item in data["items"]]
    assert "kp_1" not in ids
    stack_item = next(item for item in data["items"] if item["knowledgePointId"] == "kp_2")
    assert "先修：线性表" in stack_item["reason"]


def test_course_without_knowledge_points(client, headers):
    # 新课程没有知识点，应返回 404 而不是空路径
    from app.models import Course
    from app.core.database import SessionLocal

    db = SessionLocal()
    try:
        db.add(Course(id="CS999", name="空课程", description="", credit=1.0))
        db.commit()
    finally:
        db.close()
    resp = client.post("/api/v1/recommend/path", headers=headers["student"],
                       json={"courseId": "CS999"})
    assert resp.status_code == 404


def test_path_stages_and_estimated_days(client, headers):
    data = _create_path(client, headers)
    assert data["stages"]
    assert data["summary"]["stageCount"] == len(data["stages"])
    assert sum(stage["totalSteps"] for stage in data["stages"]) == data["summary"]["totalSteps"]
    assert data["summary"]["estimatedDays"] >= 1
    for item in data["items"]:
        assert item["estimatedMinutes"] == 10 + (item["difficulty"] or 1) * 5
        assert item["stageNo"] >= 1
    for stage in data["stages"]:
        assert "resources" in stage
    teaching = client.post("/api/v1/recommend/knowledge-points/kp_1/teaching-html", headers=headers["student"])
    assert teaching.status_code == 200
    html = teaching.json()["data"]["html"]
    assert "<html" in html.lower() and "线性表" in html
    assert teaching.json()["data"]["filename"].endswith(".html")

    # 章节级教学 HTML：一次覆盖本章全部知识点
    from app.models import KnowledgePoint
    db = SessionLocal()
    try:
        db.add(KnowledgePoint(id="kp_extra", course_id="CS101", name="链表操作", difficulty=2, order_no=1))
        db.commit()
    finally:
        db.close()
    chapter_teaching = client.post("/api/v1/recommend/chapters/ch_1/teaching-html", headers=headers["student"])
    assert chapter_teaching.status_code == 200, chapter_teaching.text
    chapter_data = chapter_teaching.json()["data"]
    assert chapter_data["chapterId"] == "ch_1"
    assert set(chapter_data["knowledgePointIds"]) == {"kp_1", "kp_extra"}
    chapter_html = chapter_data["html"]
    assert "章节教学讲解" in chapter_html and "线性表" in chapter_html and "链表操作" in chapter_html
    assert chapter_data["filename"].endswith(".html")

    # 章节测试：生成题目 -> 学生提交 -> 学习与路径推荐 Agent 评阅 -> 下载批改 HTML
    started = client.post("/api/v1/recommend/chapters/ch_1/tests", headers=headers["student"])
    assert started.status_code == 200, started.text
    test_data = started.json()["data"]
    assert test_data["testId"] and test_data["questions"]
    assert {"choice", "fill", "short"} <= {q["type"] for q in test_data["questions"]}
    assert all("answer" not in q and "referenceAnswer" not in q for q in test_data["questions"])

    db = SessionLocal()
    try:
        row = db.get(ChapterTest, test_data["testId"])
        full_questions = json.loads(row.questions)
    finally:
        db.close()
    answers = {
        q["id"]: (q["answer"] if q["type"] == "choice" else q["referenceAnswer"])
        for q in full_questions
    }
    submitted = client.post(f"/api/v1/recommend/tests/{test_data['testId']}/submit",
                            headers=headers["student"], json={"answers": answers})
    assert submitted.status_code == 200, submitted.text
    report = submitted.json()["data"]
    assert report["score"] == 100
    assert "测试批改报告" in report["html"] and "参考答案" in report["html"]
    assert "订正与解析" in report["html"]
    assert "知识点掌握状态更新" in report["html"]
    updated_kps = {u["knowledgePointId"] for u in report["masteryUpdates"]}
    assert updated_kps == {"kp_1", "kp_extra"}
    assert all(u["mastery"] == 90 and u["masteryText"] == "熟练" for u in report["masteryUpdates"])
    prof = client.get("/api/v1/recommend/profile?courseId=CS101", headers=headers["student"]).json()["data"]
    ch1 = next(c for c in prof["chapters"] if c["chapterId"] == "ch_1")
    assert all(k["mastery"] == 90 for k in ch1["knowledgePoints"])
    fetched = client.get(f"/api/v1/recommend/tests/{test_data['testId']}/report-html", headers=headers["student"])
    assert fetched.status_code == 200 and fetched.json()["data"]["score"] == 100
    path_id = data["pathId"]
    removed = client.post(f"/api/v1/recommend/path/{path_id}/favorite", headers=headers["student"])
    assert removed.status_code in {404, 405}


def test_latest_path_and_isolation(client, headers):
    created = _create_path(client, headers)
    latest = client.get("/api/v1/recommend/path/latest?courseId=CS101", headers=headers["student"])
    assert latest.json()["data"]["pathId"] == created["pathId"]

    client.post("/api/v1/auth/register", json={
        "username": "other_student", "password": "pass1234", "role": "student",
    })
    login = client.post("/api/v1/auth/login", json={
        "username": "other_student", "password": "pass1234",
    }).json()["data"]
    other = {"Authorization": "Bearer " + login["token"]}
    other_latest = client.get("/api/v1/recommend/path/latest?courseId=CS101", headers=other)
    assert other_latest.status_code == 200
    assert other_latest.json()["data"] is None


def test_learning_profile_records(client, headers):
    save = client.post("/api/v1/recommend/records", headers=headers["student"],
                       json={"knowledgePointId": "kp_1", "mastery": 90})
    assert save.status_code == 200
    records = client.get("/api/v1/recommend/records?courseId=CS101", headers=headers["student"]).json()["data"]
    assert records == [{"knowledgePointId": "kp_1", "mastery": 90, "studyMinutes": 0}]
    path = _create_path(client, headers)
    assert "kp_1" not in [i["knowledgePointId"] for i in path["items"]]
    bad = client.post("/api/v1/recommend/records", headers=headers["student"],
                      json={"knowledgePointId": "kp_missing", "mastery": 80})
    assert bad.status_code == 404
    profile = client.get("/api/v1/recommend/profile?courseId=CS101", headers=headers["student"]).json()["data"]
    assert len(profile["chapters"]) == 5
    first_kp = profile["chapters"][0]["knowledgePoints"][0]
    assert first_kp["name"] == "线性表"
    assert first_kp["masteryStatus"] == "mastered"
    assert first_kp["statusText"] == "熟练"
    assert profile["summary"]["mastered"] == 1


def test_selected_chapter_path_keeps_prerequisite_chain(client, headers):
    data = _create_path(client, headers, chapter_ids=["ch_3"])
    assert data["selectedChapterIds"] == ["ch_3"]
    assert data["summary"]["selectedChapters"] == 1
    ids = [item["knowledgePointId"] for item in data["items"]]
    assert set(ids) == {"kp_1", "kp_3"}
    assert ids.index("kp_1") < ids.index("kp_3")
    target = next(i for i in data["items"] if i["knowledgePointId"] == "kp_3")
    assert "所选章节" in target["reason"]
    assert target["estimatedMinutes"] > 0
    assert target["resources"]
    assert data["advice"]


def test_partial_mastery_marked_for_review(client, headers):
    client.post("/api/v1/recommend/records", headers=headers["student"],
                json={"knowledgePointId": "kp_2", "mastery": 50})
    data = _create_path(client, headers)
    item = next(i for i in data["items"] if i["knowledgePointId"] == "kp_2")
    assert item["mastery"] == 50
    assert item["masteryStatus"] == "review"
    assert item["statusText"] == "不熟练"
    assert "不熟练" in item["reason"]
