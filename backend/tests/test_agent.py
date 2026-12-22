import httpx

from app.core.database import SessionLocal
from app.models import LearningRecord
from app.services import agent_service


def _enable_web(client, headers, monkeypatch, results=None, fail=False):
    cfg = client.put("/api/v1/admin/ai-config", headers=headers["admin"], json={
        "provider": "mock", "model": "deepseek-flash", "baseUrl": "", "apiKey": "",
        "enabled": False, "timeout": 20.0,
        "webSearchEnabled": True, "tavilyApiKey": "tvly-test-key-123456",
    })
    assert cfg.status_code == 200
    calls = []

    class FakeResp:
        def raise_for_status(self):
            return None

        def json(self):
            return {"results": results or []}

    def fake_post(url, json=None, timeout=None, **kwargs):
        calls.append({"url": url, "json": json, "timeout": timeout})
        if fail:
            raise httpx.ConnectError("network down")
        return FakeResp()

    monkeypatch.setattr(agent_service.httpx, "post", fake_post)
    return calls


def test_agent_path_intent(client, headers):
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "帮我制定数据结构学习路径"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["intent"] == "path"
    assert data["knowledgeStatus"] == "path"
    assert "学习路径" in data["notice"]
    assert "Mock 模式" in data["answer"]
    latest = client.get("/api/v1/recommend/path/latest?courseId=CS101", headers=headers["student"]).json()["data"]
    assert latest and len(latest["items"]) == 5


def test_agent_profile_intent(client, headers):
    db = SessionLocal()
    try:
        db.add(LearningRecord(student_id="u_student", knowledge_point_id="kp_1", mastery=90))
        db.commit()
    finally:
        db.close()
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "查看我的学习画像"})
    data = resp.json()["data"]
    assert data["intent"] == "profile"
    assert data["knowledgeStatus"] == "profile"
    assert "学习画像" in data["notice"]
    assert "线性表" in data["answer"]


def test_agent_resources_intent(client, headers):
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "资料库里有哪些课件"})
    data = resp.json()["data"]
    assert data["intent"] == "resources"
    assert data["knowledgeStatus"] == "resources"
    assert "资料库" in data["notice"]
    assert data["sources"]
    assert all(s["courseName"] == "数据结构" for s in data["sources"])


def test_agent_web_search_when_knowledge_uncovered(client, headers, monkeypatch):
    calls = _enable_web(client, headers, monkeypatch, results=[{
        "title": "量子力学入门",
        "url": "https://example.com/quantum",
        "content": "薛定谔方程描述量子态随时间的演化。",
    }])
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "量子力学薛定谔方程"})
    data = resp.json()["data"]
    assert data["knowledgeStatus"] == "web"
    assert "网络搜索" in data["notice"]
    assert data["sources"][0]["type"] == "web"
    assert data["sources"][0]["url"] == "https://example.com/quantum"
    assert "Mock 模式" in data["answer"]
    assert calls and calls[0]["json"]["api_key"] == "tvly-test-key-123456"
    assert calls[0]["url"] == "https://api.tavily.com/search"
    status = client.get("/api/v1/qa/status", headers=headers["student"]).json()["data"]
    assert status["webSearchReady"] is True


def test_agent_web_search_failure_falls_back(client, headers, monkeypatch):
    _enable_web(client, headers, monkeypatch, fail=True)
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "量子力学薛定谔方程"})
    data = resp.json()["data"]
    assert data["knowledgeStatus"] == "uncovered"
    assert "知识库未覆盖" in data["notice"]
    assert "网络搜索暂不可用" in data["notice"]
    assert "知识库未覆盖" in data["answer"]
    assert data["sources"] == []


def test_agent_explicit_web_search_intent(client, headers, monkeypatch):
    _enable_web(client, headers, monkeypatch, results=[{
        "title": "栈与队列",
        "url": "https://example.com/stack",
        "content": "栈是后进先出结构。",
    }])
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "帮我搜索一下栈和队列的区别"})
    data = resp.json()["data"]
    assert data["intent"] == "web_search"
    assert data["knowledgeStatus"] == "web"
    assert data["sources"][0]["url"] == "https://example.com/stack"


def test_agent_expands_query_and_reranks_with_chat_model():
    from app.services.agent_service import AgentService
    from app.services.retrieval_service import Chunk

    prompts = []

    class FakeProvider:
        name = "deepseek"
        model = "fake-model"

        def generate(self, prompt):
            prompts.append(prompt)
            if "检索词扩展工具" in prompt:
                return "进程 线程 区别 并发"
            if "检索结果排序工具" in prompt:
                return "2,1"
            return "真实回答"

    agent = AgentService(None, None)
    keywords = agent._expand_query(FakeProvider(), "进程和线程有什么区别")
    assert keywords == ["进程", "线程", "区别", "并发"]

    chunks = [Chunk("r", "t", f"c{i}", 0.1 * (10 - i)) for i in range(6)]
    picked = agent._rerank_chunks(FakeProvider(), "进程和线程", chunks, top_k=5)
    assert len(picked) == 5
    assert picked[0].text == "c1" and picked[1].text == "c0"
    assert any("检索结果排序工具" in p for p in prompts)


def test_agent_mock_mode_skips_expansion_and_rerank(client, headers, monkeypatch):
    from app.providers import MockProvider

    prompts = []
    original = MockProvider.generate

    def spy(self, prompt):
        prompts.append(prompt)
        return original(self, prompt)

    monkeypatch.setattr(MockProvider, "generate", spy)
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS101", "question": "栈和队列有什么区别"})
    assert resp.status_code == 200
    assert len(prompts) == 1
    assert "检索词扩展工具" not in prompts[0]
    assert "检索结果排序工具" not in prompts[0]


def test_question_mentions_other_course_searches_that_kb(client, headers):
    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS102", "question": "数据结构里的栈和队列有什么区别"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["knowledgeStatus"] == "expanded"
    assert "数据结构" in data["notice"]
    assert data["sources"]
    assert any(s["resourceId"] == "r_2" and s["courseName"] == "数据结构" for s in data["sources"])


def test_followup_uses_previous_question_for_retrieval(client, headers):
    first = client.post("/api/v1/qa/ask", headers=headers["student"],
                        json={"courseId": "CS101", "question": "栈和队列有什么区别"}).json()["data"]
    second = client.post("/api/v1/qa/ask", headers=headers["student"],
                         json={"courseId": "CS101", "question": "那它有什么特点",
                               "sessionId": first["conversationId"]}).json()["data"]
    assert second["knowledgeStatus"] == "selected"
    assert any(s["resourceId"] == "r_2" for s in second["sources"])


def test_weak_selected_course_switches_to_better_course(client, headers):
    from app.core.database import SessionLocal
    from app.models import CourseResource

    db = SessionLocal()
    try:
        db.add(CourseResource(
            id="r_py_queue", chapter_id="ch_6", teacher_id="u_teacher",
            title="Python课程说明", file_type="md", content="程序中的指令队列采用先进先出 FIFO 方式。",
            status="approved", index_status="indexed", kb_version=1,
        ))
        db.commit()
    finally:
        db.close()

    resp = client.post("/api/v1/qa/ask", headers=headers["student"],
                       json={"courseId": "CS102", "question": "栈与队列有什么区别"})
    data = resp.json()["data"]
    assert data["knowledgeStatus"] == "expanded"
    assert "匹配度较低" in data["notice"] and "数据结构" in data["notice"]
    assert data["sources"]
    assert all(s["courseName"] == "数据结构" for s in data["sources"])
    assert any(s["resourceId"] == "r_2" for s in data["sources"])


def test_stream_answer_sends_thinking_and_tokens(client, headers):
    import json

    events = []
    with client.stream(
        "POST",
        "/api/v1/qa/ask/stream",
        headers=headers["student"],
        json={"courseId": "CS101", "question": "栈和队列有什么区别"},
    ) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        for line in resp.iter_lines():
            if line.startswith("data:"):
                events.append(json.loads(line[5:].strip()))

    types = [e["type"] for e in events]
    assert types[0] == "status"
    assert "meta" in types and "thinking" in types and "content" in types
    assert types[-1] == "done"
    meta = next(e for e in events if e["type"] == "meta")
    assert meta["sources"] and meta["conversationId"]
    thinking = "".join(e["delta"] for e in events if e["type"] == "thinking")
    assert "识别意图" in thinking and "正在生成回答" in thinking
    content = "".join(e["delta"] for e in events if e["type"] == "content")
    assert "Mock 模式" in content
    assert len([e for e in events if e["type"] == "content"]) > 1
    history = client.get("/api/v1/qa/history?courseId=CS101", headers=headers["student"]).json()["data"]
    assert len(history) == 1 and len(history[0]["messages"]) == 2
