import time
import uuid

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import AICallLog, AIConversation, ChatMessage, Course, CourseResource
from app.providers import DeepSeekProvider, MockProvider, ProviderError
from app.services.compliance import check_compliance
from app.services.retrieval_service import RetrievalService, split_chunks

FALLBACK_TEXT = "知识库未覆盖，可向教师反馈"


def chunk_count(content: str) -> int:
    return len(split_chunks(content))


def sync_resource(db: Session, resource: CourseResource) -> dict:
    """资源审核通过后的知识库增量同步；失败时回滚版本号并标记待处理。"""
    previous_version = resource.kb_version or 0
    try:
        chunks = split_chunks(resource.content or "")
        if not chunks:
            raise ValueError("资源正文为空，无法建立索引")
        if get_settings().use_chroma:
            from app.services.retrieval_service import RetrievalService, hash_embedding

            collection = RetrievalService(use_chroma=True)._get_collection()
            collection.upsert(
                ids=[f"{resource.id}#{i}" for i in range(len(chunks))],
                documents=chunks,
                embeddings=[hash_embedding(c) for c in chunks],
                metadatas=[
                    {"course_id": resource.chapter.course_id if resource.chapter else (resource.course_id or ""),
                     "resource_id": resource.id, "title": resource.title}
                    for _ in chunks
                ],
            )
        resource.kb_version = previous_version + 1
        resource.index_status = "indexed"
        db.commit()
        return {"resourceId": resource.id, "chunks": len(chunks), "version": resource.kb_version}
    except Exception as exc:
        db.rollback()
        resource = db.get(CourseResource, resource.id)
        resource.kb_version = previous_version
        resource.index_status = "failed"
        db.commit()
        return {"resourceId": resource.id, "chunks": 0, "version": previous_version, "error": str(exc)}


def _history_text(history) -> str:
    if not history:
        return ""
    lines = []
    for m in history[-8:]:
        if m.get("role") == "context":
            role = "更早对话"
        elif m.get("role") == "user":
            role = "学生"
        else:
            role = "助手"
        content = (m.get("content") or "").strip()
        if len(content) > 600:
            content = content[:600] + "…"
        lines.append(f"{role}：{content}")
    return "最近的对话历史：\n" + "\n".join(lines) + "\n\n"


def build_prompt(question: str, chunks, kb_desc: str = "", history=None) -> str:
    """课程资料作为依据；未命中扩大检索；仍无资料则通用知识回答并提示知识库未覆盖。"""
    hist = _history_text(history)
    if chunks:
        context = "\n".join(f"[{i + 1}] {c.title}: {c.text}" for i, c in enumerate(chunks))
        scope = f"（{kb_desc}）" if kb_desc else ""
        return (
            "你是 AI 课程学习助手，以聊天方式回答学生问题。下面是从课程资料库"
            f"{scope}检索到的参考内容，请优先结合这些资料回答，引用资料时注明来源标题；"
            "资料未覆盖的部分可以结合通用知识补充，并说明这不是课程资料中的内容。"
            "如果问题是追问，请结合最近对话历史理解上下文。\n"
            f"课程资料：\n{context}\n\n{hist}学生问题：{question}"
        )
    return (
        "你是 AI 课程学习助手，以聊天方式回答学生问题。当前课程知识库未覆盖这个问题，"
        "请结合通用知识直接回答，并在回答开头说明“知识库未覆盖，以下回答基于通用知识”，"
        "回答要完整、有帮助；如果是追问，请结合最近对话历史理解上下文。\n"
        f"{hist}学生问题：{question}"
    )


def _sources_with_course(db: Session, chunks, resource_map: dict) -> list[dict]:
    course_cache: dict = {}
    sources = []
    seen_resources = set()
    for c in chunks:
        if c.resource_id in seen_resources:
            continue
        seen_resources.add(c.resource_id)
        item = c.as_source()
        resource = resource_map.get(c.resource_id)
        chapter = resource.chapter if resource else None
        course = None
        course_id = chapter.course_id if chapter else (resource.course_id if resource else "")
        if course_id:
            if course_id not in course_cache:
                course_cache[course_id] = db.get(Course, course_id)
            course = course_cache[course_id]
        item["courseId"] = course.id if course else ""
        item["courseName"] = course.name if course else ""
        sources.append(item)
    return sources


def _resolve_provider(db: Session):
    from app.core.bootstrap import current_ai_runtime

    runtime = current_ai_runtime(db)
    if runtime["provider"] == "deepseek" and runtime["enabled"] and runtime["api_key"]:
        settings = get_settings().model_copy(update={
            "llm_enabled": True,
            "llm_api_key": runtime["api_key"],
            "llm_base_url": runtime["base_url"],
            "llm_model": runtime["model"],
            "llm_timeout": runtime["timeout"],
        })
        return DeepSeekProvider(settings)
    return MockProvider()


def ask_question(db: Session, user, course_id: str | None, question: str, session_id: str | None = None) -> dict:
    from app.services.agent_service import AgentService

    return AgentService(db, user).answer(course_id, question, session_id)
