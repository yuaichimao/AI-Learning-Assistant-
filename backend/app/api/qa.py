import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import AIConversation, ChatMessage, Chapter, Course, CourseResource, KnowledgePoint, User
from app.schemas import AskRequest
from app.services.agent_service import AgentService
from app.services import qa_service

router = APIRouter(prefix="/api/v1/qa", tags=["AI问答"])


@router.get("/status")
def qa_status(db: Session = Depends(get_db), user: User = Depends(require_roles("student", "teacher", "admin"))):
    from app.core.bootstrap import current_ai_runtime

    rows = db.query(CourseResource).filter(CourseResource.status == "approved").all()
    runtime = current_ai_runtime(db)
    from app.core.bootstrap import current_web_search_runtime

    web = current_web_search_runtime(db)
    return ok({
        "resourceTotal": len(rows),
        "indexedTotal": sum(1 for r in rows if r.index_status == "indexed"),
        "provider": runtime["provider"],
        "llmReady": bool(runtime["enabled"] and runtime["api_key"]),
        "webSearchReady": bool(web["enabled"] and web["api_key"]),
    })


@router.get("/suggestions")
def qa_suggestions(courseId: str = Query(...), db: Session = Depends(get_db),
                   user: User = Depends(require_roles("student"))):
    """根据当前课程章节和知识点生成示例问题，随所选课程变化。"""
    course = db.get(Course, courseId)
    if not course:
        raise AppError("课程不存在", 404)
    points = (
        db.query(KnowledgePoint)
        .filter(KnowledgePoint.course_id == courseId)
        .order_by(KnowledgePoint.order_no, KnowledgePoint.id)
        .all()
    )
    if points:
        if len(points) >= 4:
            idxs = [round(i * (len(points) - 1) / 3) for i in range(4)]
            selected = [points[i] for i in idxs]
        else:
            selected = points
        templates = [
            lambda name: f"什么是「{name}」？",
            lambda name: f"请解释「{name}」的核心内容。",
            lambda name: f"「{name}」有哪些关键特点？",
            lambda name: f"请举例说明「{name}」的应用。",
        ]
        suggestions = [
            templates[i](selected[min(i, len(selected) - 1)].name)
            for i in range(4)
        ]
    else:
        chapters = (
            db.query(Chapter)
            .filter(Chapter.course_id == courseId)
            .order_by(Chapter.order_no, Chapter.id)
            .all()
        )
        if chapters:
            suggestions = [f"《{course.name}》的「{ch.title}」主要讲什么？" for ch in chapters[:4]]
        else:
            suggestions = [
                f"《{course.name}》主要学习哪些内容？",
                f"《{course.name}》有哪些重点？",
                f"请介绍《{course.name}》的学习方法。",
                f"《{course.name}》常见易错点有哪些？",
            ]
    return ok({"courseId": courseId, "suggestions": suggestions})


@router.post("/ask")
def ask(req: AskRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    data = AgentService(db, user).answer(req.courseId, req.question, req.sessionId)
    return ok(data)


@router.post("/ask/stream")
def ask_stream(req: AskRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    def event_gen():
        for event in AgentService(db, user).stream_answer(req.courseId, req.question, req.sessionId):
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/history")
def history(
    courseId: str | None = Query(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("student")),
):
    query = db.query(AIConversation).filter(AIConversation.student_id == user.id)
    if courseId:
        query = query.filter(AIConversation.course_id == courseId)
    conversations = query.order_by(AIConversation.created_at.desc()).limit(20).all()
    result = []
    for conv in conversations:
        messages = (
            db.query(ChatMessage)
            .filter(ChatMessage.conversation_id == conv.id)
            .order_by(ChatMessage.created_at)
            .all()
        )
        result.append({
            "conversationId": conv.id,
            "courseId": conv.course_id,
            "title": conv.title,
            "messages": [
                {"role": m.role, "content": m.content, "sources": m.sources or []}
                for m in messages
            ],
        })
    return ok(result)


@router.delete("/history/{conversation_id}")
def delete_history(conversation_id: str, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("student"))):
    conv = db.get(AIConversation, conversation_id)
    if not conv or conv.student_id != user.id:
        raise AppError("会话不存在", 404)
    db.query(ChatMessage).filter(ChatMessage.conversation_id == conversation_id).delete(synchronize_session=False)
    db.delete(conv)
    db.commit()
    return ok({"conversationId": conversation_id}, "会话已删除")
