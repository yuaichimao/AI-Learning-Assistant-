"""统一的 AI 调用日志：记录调用来源 Agent、用户、场景、模型与耗时。"""
import time
import uuid

from sqlalchemy.orm import Session

from app.models import AICallLog

AGENT_TEXT = {
    "chat": "对话式 Agent",
    "path": "路径推荐 Agent",
    "approval": "审批与处理 Agent",
}

SCENE_TEXT = {
    "qa": "课程问答",
    "path": "学习路径",
    "profile": "学习画像",
    "resources": "资料查询",
    "web_search": "网络搜索",
    "path_plan": "路径规划",
    "teaching_html": "章节教学HTML",
    "chapter_teaching_html": "章节教学HTML",
    "chapter_test_generate": "章节测试出题",
    "chapter_test_evaluate": "章节测试评阅",
    "approval_review": "资源审批与处理",
    "upload_classify": "上传资料分类",
}


def agent_text(agent: str | None) -> str:
    return AGENT_TEXT.get(agent or "", agent or "")


def log_ai_call(db: Session, user_id: str | None, agent: str, scene: str,
                provider, started: float, status: str = "ok", error: str = "") -> None:
    try:
        db.add(AICallLog(
            id=f"l_{uuid.uuid4().hex[:10]}",
            user_id=user_id or None,
            agent=agent,
            scene=scene,
            provider=getattr(provider, "name", "mock") or "mock",
            model=getattr(provider, "model", "mock") or "mock",
            latency_ms=int((time.perf_counter() - started) * 1000),
            status=status,
            error=(error or "")[:1000],
        ))
        db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
