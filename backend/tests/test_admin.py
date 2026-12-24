from app.core.database import SessionLocal
from app.models import CourseResource, LearningRecord

def test_ai_config_masks_api_key(client, headers):
    initial = client.get("/api/v1/admin/ai-config", headers=headers["admin"]).json()["data"]
    assert initial["provider"] == "mock"
    assert initial["apiKey"] == ""

    updated = client.put("/api/v1/admin/ai-config", headers=headers["admin"], json={
        "provider": "deepseek", "model": "deepseek-flash",
        "baseUrl": "https://api.deepseek.com/v1", "apiKey": "sk-abcdef123456",
        "enabled": True, "timeout": 15,
        "webSearchEnabled": True, "tavilyApiKey": "tvly-abcdef123456",
    }).json()["data"]
    assert updated["provider"] == "deepseek"
    assert updated["model"] == "deepseek-flash"
    assert updated["baseUrl"] == "https://api.deepseek.com/v1"
    assert updated["enabled"] is True
    assert updated["timeout"] == 15
    assert updated["apiKey"] == "sk-****456"
    assert updated["hasApiKey"] is True
    assert updated["webSearchEnabled"] is True
    assert updated["hasTavilyKey"] is True
    assert updated["tavilyApiKey"] == "tvl****456"
    assert "abcdef" not in str(updated)

    # 再次提交掩码占位，不覆盖真实密钥
    again = client.put("/api/v1/admin/ai-config", headers=headers["admin"], json={
        "provider": "mock", "model": "mock-model", "baseUrl": "",
        "apiKey": "sk-****456", "enabled": False, "timeout": 30,
        "webSearchEnabled": False, "tavilyApiKey": "",
    })
    assert again.status_code == 200
    body = again.json()["data"]
    assert body["provider"] == "mock"
    assert body["model"] == "mock-model"
    assert body["timeout"] == 30
    assert body["enabled"] is False
    reloaded = client.get("/api/v1/admin/ai-config", headers=headers["admin"]).json()["data"]
    assert reloaded["provider"] == "mock" and reloaded["model"] == "mock-model"
    assert reloaded["timeout"] == 30
    from app.models import AIConfig
    db = SessionLocal()
    try:
        assert db.query(AIConfig).first().api_key == "sk-abcdef123456"
    finally:
        db.close()


def test_ai_config_rejects_unknown_provider(client, headers):
    resp = client.put("/api/v1/admin/ai-config", headers=headers["admin"], json={
        "provider": "openai", "model": "x", "apiKey": "k", "enabled": True,
    })
    assert resp.status_code == 400


def test_call_logs_and_statistics(client, headers):
    client.post("/api/v1/qa/ask", headers=headers["student"],
                json={"courseId": "CS101", "question": "什么是线性表"})
    logs = client.get("/api/v1/admin/call-logs", headers=headers["admin"]).json()["data"]
    assert len(logs) == 1
    assert logs[0]["provider"] == "mock"
    assert logs[0]["status"] == "ok"
    assert logs[0]["agent"] == "chat" and logs[0]["agentText"] == "对话式 Agent"
    assert logs[0]["username"] == "student" and logs[0]["userRoleText"] == "学生"

    db = SessionLocal()
    try:
        db.add(CourseResource(
            id="r_other_teacher", chapter_id="ch_1", course_id="CS101", teacher_id="u_admin",
            title="其他教师资源", file_type="md", file_size=10, content="其他教师内容",
            status="approved", index_status="indexed", kb_version=1,
        ))
        db.commit()
    finally:
        db.close()
    stats = client.get("/api/v1/statistics/learning", headers=headers["teacher"]).json()["data"]
    assert stats["resourceTotal"] == 6
    assert stats["resourceApproved"] == 6
    admin_stats = client.get("/api/v1/statistics/learning", headers=headers["admin"]).json()["data"]
    assert admin_stats["resourceTotal"] == 7 and admin_stats["resourceApproved"] == 7
    assert stats["conversationTotal"] == 1
    assert stats["aiCallTotal"] == 1
    assert stats["aiCallError"] == 0

    import time
    from types import SimpleNamespace
    from app.services.ai_log_service import log_ai_call
    db = SessionLocal()
    try:
        fake = SimpleNamespace(name="deepseek", model="deepseek-test")
        log_ai_call(db, "u_teacher", "path", "path_plan", fake, time.perf_counter() - 0.05)
        log_ai_call(db, "u_admin", "approval", "approval_review", fake, time.perf_counter() - 0.03)
    finally:
        db.close()
    logs = client.get("/api/v1/admin/call-logs", headers=headers["admin"]).json()["data"]
    path_log = next(x for x in logs if x["agent"] == "path")
    assert path_log["agentText"] == "路径推荐 Agent" and path_log["username"] == "teacher"
    assert path_log["sceneText"] == "路径规划" and path_log["userRoleText"] == "教师"
    approval_log = next(x for x in logs if x["agent"] == "approval")
    assert approval_log["agentText"] == "审批与处理 Agent" and approval_log["username"] == "admin"
    assert approval_log["sceneText"] == "资源审批与处理"

    db = SessionLocal()
    try:
        db.add(LearningRecord(student_id="u_student", knowledge_point_id="kp_1", mastery=90))
        db.commit()
    finally:
        db.close()
    overview = client.get("/api/v1/statistics/students", headers=headers["teacher"])
    assert overview.status_code == 200, overview.text
    data = overview.json()["data"]
    assert {c["id"] for c in data["courses"]} == {"CS101", "CS102"}
    student = next(x for x in data["students"] if x["username"] == "student")
    assert student["studentNo"] == "2025120382"
    cs101 = next(x for x in student["courses"] if x["courseId"] == "CS101")
    assert cs101["total"] == 5 and cs101["mastered"] == 1 and cs101["todo"] == 4
    assert cs101["progress"] == 20
    assert client.get("/api/v1/statistics/students", headers=headers["student"]).status_code == 403

    cleared = client.delete("/api/v1/admin/call-logs", headers=headers["admin"])
    assert cleared.status_code == 200
    assert cleared.json()["data"]["deleted"] >= 1
    assert client.get("/api/v1/admin/call-logs", headers=headers["admin"]).json()["data"] == []


def test_admin_endpoints_forbidden_for_student(client, headers):
    assert client.get("/api/v1/admin/call-logs", headers=headers["student"]).status_code == 403
    assert client.delete("/api/v1/admin/call-logs", headers=headers["student"]).status_code == 403
    assert client.get("/api/v1/statistics/learning", headers=headers["student"]).status_code == 403


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_admin_resource_list(client, headers):
    up = client.post("/api/v1/resources", headers=headers["teacher"],
                     data={"title": "待审核资源", "chapterId": "ch_1", "content": "线性表基础内容。"}).json()["data"]
    rows = client.get("/api/v1/admin/resources", headers=headers["admin"]).json()["data"]
    assert any(r["id"] == up["id"] and r["status"] == "pending" for r in rows)
    assert client.get("/api/v1/admin/resources", headers=headers["student"]).status_code == 403
