import os
import uuid

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models import (
    AIConversation,
    AuditRecord,
    Chapter,
    ChapterTest,
    ChatMessage,
    Course,
    CourseResource,
    FAQ,
    Favorite,
    Feedback,
    KnowledgePoint,
    LearningPath,
    LearningRecord,
    PathItem,
    ResourceKnowledgePoint,
    User,
)
from app.services import qa_service
from app.services.document_processor import ALLOWED_EXT, process_file

RESOURCE_CATEGORIES = {"courseware": "课件", "textbook": "课本", "exercise": "习题"}
RESOURCE_SCOPES = {"chapter": "按章节", "midterm": "期中", "final": "期末", "course": "全课程/整本"}
SCOPE_TITLES = {
    "midterm": "期中资料（不按章节）",
    "final": "期末资料（不按章节）",
    "course": "全课程/整本（不按章节）",
}


def normalize_category(value: str | None, *, strict: bool = True) -> str:
    raw = (value or "courseware").strip().lower()
    aliases = {
        "课件": "courseware", "ppt": "courseware", "课件资料": "courseware",
        "教材": "textbook", "课本": "textbook", "讲义": "textbook",
        "习题": "exercise", "练习题": "exercise", "题目": "exercise",
    }
    raw = aliases.get(raw, raw)
    if raw not in RESOURCE_CATEGORIES:
        if strict:
            raise AppError("资料分类仅支持课件（courseware）、课本（textbook）或习题（exercise）", 400)
        return ""
    return raw


def category_text(value: str | None) -> str:
    return RESOURCE_CATEGORIES.get(value or "courseware", "课件")


def normalize_scope(value: str | None, *, strict: bool = True) -> str:
    raw = (value or "chapter").strip().lower()
    aliases = {
        "章节": "chapter", "按章节": "chapter",
        "期中": "midterm", "半期": "midterm", "期中资料": "midterm", "半期资料": "midterm",
        "期末": "final", "期末资料": "final",
        "全课程": "course", "全课程/整本": "course", "整本": "course", "整本课本": "course",
        "不按章节": "course", "综合": "course",
    }
    raw = aliases.get(raw, raw)
    if raw not in RESOURCE_SCOPES:
        if strict:
            raise AppError("资料范围仅支持按章节、期中、期末或全课程/整本", 400)
        return "chapter"
    return raw


def scope_text(value: str | None) -> str:
    return RESOURCE_SCOPES.get(value or "chapter", "按章节")


def create_resource(
    db: Session,
    teacher: User,
    title: str,
    chapter_id: str | None,
    file_name: str | None,
    file_bytes: bytes | None,
    content: str,
    knowledge_point_ids: list[str],
    category: str = "courseware",
    course_id: str | None = None,
    scope: str | None = None,
    preprocessed: bool = False,
) -> CourseResource:
    if not title.strip():
        raise AppError("资源标题不能为空", 400)
    category = normalize_category(category)
    chapter = db.get(Chapter, chapter_id) if chapter_id else None
    if chapter_id and not chapter:
        raise AppError("章节不存在", 404)
    if chapter:
        course_id = chapter.course_id
        scope = "chapter"
    else:
        course = db.get(Course, course_id) if course_id else None
        if not course:
            raise AppError("课程不存在", 404)
        course_id = course.id
        scope = normalize_scope(scope or "course")
        if scope == "chapter":
            raise AppError("按章节资料必须指定章节", 400)

    settings = get_settings()
    ext = (file_name.rsplit(".", 1)[-1].lower() if file_name and "." in file_name else "txt")
    if ext not in ALLOWED_EXT:
        raise AppError("仅支持 pdf、ppt、pptx、docx、txt、md 格式", 400)

    data = file_bytes or b""
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(f"文件超过 {settings.max_upload_mb}MB 限制", 400)

    if data and not preprocessed:
        # 上传时先提取一份正文；提取失败也保留待处理状态，由审批与处理 Agent 说明理由。
        content, _ = process_file(ext, data, content or "")
    content = (content or "").strip()
    if not content and not data:
        raise AppError("资源正文不能为空", 400)

    kp_ids = list(dict.fromkeys(knowledge_point_ids))
    for kp_id in kp_ids:
        kp = db.get(KnowledgePoint, kp_id)
        if not kp or kp.course_id != course_id:
            raise AppError("知识点不存在或不属于当前课程", 400)

    os.makedirs(settings.upload_dir, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    path = os.path.join(settings.upload_dir, stored)
    if data:
        with open(path, "wb") as fh:
            fh.write(data)

    resource = CourseResource(
        id=f"r_{uuid.uuid4().hex[:10]}",
        chapter_id=chapter.id if chapter else None,
        course_id=course_id,
        teacher_id=teacher.id,
        title=title.strip(),
        category=category,
        scope=scope,
        file_type=ext,
        file_size=len(data),
        file_path=path,
        content=content,
        status="pending",
        index_status="not_indexed",
    )
    db.add(resource)
    db.flush()
    for kp_id in kp_ids:
        db.add(ResourceKnowledgePoint(resource_id=resource.id, knowledge_point_id=kp_id))
    db.commit()
    db.refresh(resource)
    return resource


def create_pending_upload(db: Session, teacher: User, file_name: str, file_bytes: bytes | None) -> CourseResource:
    """先落一条待识别资源，让教师端在分类/审批完成前就能看到提交记录。"""
    ext = (file_name.rsplit(".", 1)[-1].lower() if file_name and "." in file_name else "txt")
    if ext not in ALLOWED_EXT:
        raise AppError("仅支持 pdf、ppt、pptx、docx、txt、md 格式", 400)
    settings = get_settings()
    data = file_bytes or b""
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(f"文件超过 {settings.max_upload_mb}MB 限制", 400)
    os.makedirs(settings.upload_dir, exist_ok=True)
    stored = f"{uuid.uuid4().hex}.{ext}"
    path = os.path.join(settings.upload_dir, stored)
    if data:
        with open(path, "wb") as fh:
            fh.write(data)
    stem = (file_name.rsplit(".", 1)[0] if "." in file_name else file_name) or "未命名资料"
    resource = CourseResource(
        id=f"r_{uuid.uuid4().hex[:10]}",
        chapter_id=None,
        course_id="",
        teacher_id=teacher.id,
        title=stem[:120],
        category="courseware",
        scope="course",
        file_type=ext,
        file_size=len(data),
        file_path=path,
        content="",
        status="pending",
        index_status="not_indexed",
    )
    db.add(resource)
    db.commit()
    db.refresh(resource)
    return resource


def audit_resource(db: Session, admin: User, resource_id: str, result: str, remark: str = "") -> dict:
    resource = db.get(CourseResource, resource_id)
    if not resource:
        raise AppError("资源不存在", 404)
    if result not in {"approved", "rejected"}:
        raise AppError("审核结果仅支持 approved 或 rejected", 400)
    remark = (remark or "").strip()
    if result == "approved" and not (resource.content or "").strip():
        raise AppError("资源正文为空，无法通过审批与处理；请上传可解析文本的 PDF/PPTX 或补充正文", 400)
    if result == "rejected" and not remark:
        raise AppError("驳回资源时请填写未通过理由", 400)
    resource.status = result
    db.add(AuditRecord(
        id=f"a_{uuid.uuid4().hex[:10]}",
        admin_id=admin.id,
        target_type="resource",
        target_id=resource_id,
        result=result,
        remark=remark,
    ))
    db.commit()
    sync = None
    if result == "approved":
        sync = qa_service.sync_resource(db, resource)
        db.refresh(resource)
    return {
        "resourceId": resource.id,
        "status": resource.status,
        "indexStatus": resource.index_status,
        "kbVersion": resource.kb_version,
        "sync": sync,
    }


def _cleanup_course_if_empty(db: Session, course_id: str) -> bool:
    """课程下所有资料都被删除后，自动清理空章节、知识点、学习数据和课程本身。"""
    if not course_id:
        return False
    course = db.get(Course, course_id)
    if not course:
        return False
    chapters = db.query(Chapter).filter(Chapter.course_id == course_id).all()
    chapter_ids = [c.id for c in chapters]
    remaining = db.query(CourseResource).filter(CourseResource.course_id == course_id).first()
    if not remaining and chapter_ids:
        remaining = db.query(CourseResource).filter(CourseResource.chapter_id.in_(chapter_ids)).first()
    if remaining:
        return False

    kps = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == course_id).all()
    kp_ids = [k.id for k in kps]
    conversations = db.query(AIConversation).filter(AIConversation.course_id == course_id).all()
    conversation_ids = [c.id for c in conversations]
    paths = db.query(LearningPath).filter(LearningPath.course_id == course_id).all()
    path_ids = [p.id for p in paths]

    if conversation_ids:
        db.query(ChatMessage).filter(ChatMessage.conversation_id.in_(conversation_ids)).delete(synchronize_session=False)
        db.query(AIConversation).filter(AIConversation.id.in_(conversation_ids)).delete(synchronize_session=False)
    if path_ids:
        db.query(PathItem).filter(PathItem.path_id.in_(path_ids)).delete(synchronize_session=False)
        db.query(Feedback).filter(Feedback.target_type == "path", Feedback.target_id.in_(path_ids)).delete(synchronize_session=False)
        db.query(Favorite).filter(Favorite.target_type == "path", Favorite.target_id.in_(path_ids)).delete(synchronize_session=False)
        db.query(LearningPath).filter(LearningPath.id.in_(path_ids)).delete(synchronize_session=False)
    db.query(ChapterTest).filter(ChapterTest.course_id == course_id).delete(synchronize_session=False)
    if kp_ids:
        db.query(PathItem).filter(PathItem.knowledge_point_id.in_(kp_ids)).delete(synchronize_session=False)
        db.query(LearningRecord).filter(LearningRecord.knowledge_point_id.in_(kp_ids)).delete(synchronize_session=False)
        db.query(ResourceKnowledgePoint).filter(ResourceKnowledgePoint.knowledge_point_id.in_(kp_ids)).delete(synchronize_session=False)
        db.query(KnowledgePoint).filter(
            KnowledgePoint.id.in_(kp_ids), KnowledgePoint.prerequisite_id.isnot(None)
        ).update({KnowledgePoint.prerequisite_id: None}, synchronize_session=False)
        db.query(KnowledgePoint).filter(KnowledgePoint.id.in_(kp_ids)).delete(synchronize_session=False)
    if chapter_ids:
        db.query(Chapter).filter(Chapter.id.in_(chapter_ids)).delete(synchronize_session=False)
    db.query(FAQ).filter(FAQ.course_id == course_id).delete(synchronize_session=False)
    db.query(Course).filter(Course.prerequisite_id == course_id).update({Course.prerequisite_id: None}, synchronize_session=False)
    db.delete(course)
    db.commit()
    return True


def _cleanup_orphan_data(db: Session, course_id: str) -> None:
    """删除资料后，清理不再关联任何资料的孤立知识点和空章节，保证学习画像同步。"""
    kps = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == course_id).all()
    if kps:
        kp_ids = [k.id for k in kps]
        linked = {
            row[0] for row in db.query(ResourceKnowledgePoint.knowledge_point_id)
            .filter(ResourceKnowledgePoint.knowledge_point_id.in_(kp_ids))
            .distinct().all()
        }
        orphans = [kid for kid in kp_ids if kid not in linked]
        if orphans:
            db.query(LearningRecord).filter(LearningRecord.knowledge_point_id.in_(orphans)).delete(synchronize_session=False)
            db.query(PathItem).filter(PathItem.knowledge_point_id.in_(orphans)).delete(synchronize_session=False)
            db.query(KnowledgePoint).filter(
                KnowledgePoint.prerequisite_id.in_(orphans)
            ).update({KnowledgePoint.prerequisite_id: None}, synchronize_session=False)
            db.query(ResourceKnowledgePoint).filter(ResourceKnowledgePoint.knowledge_point_id.in_(orphans)).delete(synchronize_session=False)
            db.query(KnowledgePoint).filter(KnowledgePoint.id.in_(orphans)).delete(synchronize_session=False)
    for chapter in db.query(Chapter).filter(Chapter.course_id == course_id).all():
        has_resource = db.query(CourseResource).filter(CourseResource.chapter_id == chapter.id).first()
        if not has_resource:
            db.query(ChapterTest).filter(ChapterTest.chapter_id == chapter.id).delete(synchronize_session=False)
            db.delete(chapter)
    db.commit()


def delete_resource(db: Session, resource_id: str) -> dict:
    r = db.get(CourseResource, resource_id)
    if not r:
        raise AppError("资源不存在", 404)
    file_path = r.file_path
    chapter = db.get(Chapter, r.chapter_id) if r.chapter_id else None
    course_id = r.course_id or (chapter.course_id if chapter else "")
    if get_settings().use_chroma and r.status == "approved":
        try:
            from app.services.retrieval_service import RetrievalService, split_chunks
            chunks = split_chunks(r.content or "")
            if chunks:
                collection = RetrievalService(use_chroma=True)._get_collection()
                collection.delete(ids=[f"{r.id}#{i}" for i in range(len(chunks))])
        except Exception:
            pass
    db.query(ResourceKnowledgePoint).filter(ResourceKnowledgePoint.resource_id == resource_id).delete(synchronize_session=False)
    db.query(Favorite).filter(Favorite.target_type == "resource", Favorite.target_id == resource_id).delete(synchronize_session=False)
    db.query(AuditRecord).filter(AuditRecord.target_type == "resource", AuditRecord.target_id == resource_id).delete(synchronize_session=False)
    db.delete(r)
    db.commit()
    if file_path and os.path.isfile(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass
    course_removed = _cleanup_course_if_empty(db, course_id)
    if not course_removed and course_id:
        _cleanup_orphan_data(db, course_id)
    return {"resourceId": resource_id, "courseRemoved": course_removed}


def serialize_resource(db: Session, r: CourseResource, with_content: bool = False) -> dict:
    chapter = db.get(Chapter, r.chapter_id) if r.chapter_id else None
    course_id = r.course_id or (chapter.course_id if chapter else "")
    course = db.get(Course, course_id) if course_id else None
    latest_audit = db.query(AuditRecord).filter(
        AuditRecord.target_type == "resource",
        AuditRecord.target_id == r.id,
    ).order_by(AuditRecord.created_at.desc()).first()
    scope_value = r.scope or ("chapter" if r.chapter_id else "course")
    if not r.chapter_id and scope_value == "chapter":
        scope_value = "course"
    chapter_title = chapter.title if chapter else SCOPE_TITLES.get(scope_value, "全课程/整本（不按章节）")
    data = {
        "id": r.id,
        "title": r.title,
        "category": r.category or "courseware",
        "categoryText": category_text(r.category),
        "courseId": course.id if course else "",
        "courseName": course.name if course else "",
        "chapterId": r.chapter_id or "",
        "chapterTitle": chapter_title,
        "scope": scope_value,
        "scopeText": scope_text(scope_value),
        "fileType": r.file_type,
        "fileSize": r.file_size,
        "status": r.status,
        "indexStatus": r.index_status,
        "kbVersion": r.kb_version,
        "summary": (r.content or "")[:100],
        "auditRemark": latest_audit.remark if latest_audit else "",
        "auditResult": latest_audit.result if latest_audit else "",
        "auditTime": latest_audit.created_at.isoformat() if latest_audit and latest_audit.created_at else "",
    }
    if with_content:
        data["content"] = r.content or ""
        kp_ids = [x.knowledge_point_id for x in db.query(ResourceKnowledgePoint).filter(ResourceKnowledgePoint.resource_id == r.id).all()]
        kps = db.query(KnowledgePoint).filter(KnowledgePoint.id.in_(kp_ids)).all() if kp_ids else []
        data["knowledgePoints"] = [{"id": k.id, "name": k.name} for k in kps]
    return data


def resource_course_id(db: Session, r: CourseResource) -> str:
    if r.course_id:
        return r.course_id
    chapter = db.get(Chapter, r.chapter_id) if r.chapter_id else None
    return chapter.course_id if chapter else ""


def list_library(db: Session, course_id: str | None = None, keyword: str = "",
                 category: str = "", scope: str = "") -> list[dict]:
    rows = db.query(CourseResource).filter(CourseResource.status == "approved").order_by(CourseResource.created_at.desc()).all()
    if category:
        cat = normalize_category(category)
        rows = [r for r in rows if (r.category or "courseware") == cat]
    if scope:
        sc = normalize_scope(scope)
        rows = [r for r in rows if (r.scope or ("chapter" if r.chapter_id else "course")) == sc]
    if course_id:
        rows = [r for r in rows if resource_course_id(db, r) == course_id]
    kw = (keyword or "").strip().lower()
    if kw:
        rows = [r for r in rows if kw in r.title.lower() or kw in (r.content or "").lower()]
    return [serialize_resource(db, r) for r in rows]


def get_resource_detail(db: Session, resource_id: str, user: User) -> dict:
    r = db.get(CourseResource, resource_id)
    if not r:
        raise AppError("资源不存在", 404)
    if r.status != "approved" and not (user.role == "admin" or (user.role == "teacher" and r.teacher_id == user.id)):
        raise AppError("资源不存在", 404)
    return serialize_resource(db, r, with_content=True)


def list_teacher_resources(db: Session, teacher: User) -> list[dict]:
    rows = db.query(CourseResource).filter(CourseResource.teacher_id == teacher.id).order_by(CourseResource.created_at.desc()).all()
    return [serialize_resource(db, r) for r in rows]


def list_all_resources(db: Session) -> list[dict]:
    rows = db.query(CourseResource).order_by(CourseResource.created_at.desc()).all()
    return [serialize_resource(db, r) for r in rows]
