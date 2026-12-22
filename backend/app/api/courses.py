import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.schemas import ChapterCreateRequest, CourseCreateRequest
from app.models import Chapter, Course, CourseResource, KnowledgePoint, User

router = APIRouter(prefix="/api/v1/courses", tags=["课程与资源"])


@router.get("")
def list_courses(db: Session = Depends(get_db), user: User = Depends(require_roles("student", "teacher", "admin"))):
    courses = db.query(Course).order_by(Course.id).all()
    return ok([
        {"id": c.id, "name": c.name, "description": c.description, "credit": c.credit}
        for c in courses
    ])


@router.post("")
def create_course(req: CourseCreateRequest, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("teacher"))):
    if not req.name.strip():
        raise AppError("课程名称不能为空", 400)
    cid = (req.id or f"C{uuid.uuid4().hex[:6].upper()}").strip()
    if db.get(Course, cid):
        raise AppError("课程编号已存在", 400)
    course = Course(id=cid, name=req.name.strip(), description=req.description.strip(), credit=req.credit)
    db.add(course)
    db.commit()
    return ok({"id": course.id, "name": course.name, "description": course.description, "credit": course.credit}, "课程已创建")


@router.get("/{course_id}/resources")
def list_course_resources(
    course_id: str,
    q: str = Query(default=""),
    category: str = Query(default=""),
    scope: str = Query(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("student", "teacher")),
):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    chapter_ids = {c.id for c in db.query(Chapter).filter(Chapter.course_id == course_id).all()}
    rows = db.query(CourseResource).filter(
        CourseResource.status == "approved",
    ).order_by(CourseResource.created_at.desc()).all()
    from app.services.resource_service import normalize_category, resource_course_id
    rows = [r for r in rows if resource_course_id(db, r) == course_id]
    if category:
        cat = normalize_category(category)
        rows = [r for r in rows if (r.category or "courseware") == cat]
    if scope:
        from app.services.resource_service import normalize_scope
        sc = normalize_scope(scope)
        rows = [r for r in rows if (r.scope or ("chapter" if r.chapter_id else "course")) == sc]
    keyword = (q or "").strip().lower()
    if keyword:
        rows = [r for r in rows if keyword in r.title.lower() or keyword in (r.content or "").lower()]
    chapter_map = {c.id: c.title for c in db.query(Chapter).filter(Chapter.id.in_(chapter_ids)).all()} if chapter_ids else {}
    return ok([
        {
            "id": r.id,
            "title": r.title,
            "category": r.category or "courseware",
            "categoryText": {"courseware": "课件", "textbook": "课本", "exercise": "习题"}.get(r.category or "courseware", "课件"),
            "chapterId": r.chapter_id or "",
            "chapterTitle": chapter_map.get(r.chapter_id, "全课程/整本（不按章节）") if r.chapter_id else {
                "midterm": "期中资料（不按章节）", "final": "期末资料（不按章节）", "course": "全课程/整本（不按章节）"
            }.get(r.scope or "course", "全课程/整本（不按章节）"),
            "scope": (r.scope or ("chapter" if r.chapter_id else "course")),
            "scopeText": {"chapter": "按章节", "midterm": "期中", "final": "期末", "course": "全课程/整本"}.get(r.scope or ("chapter" if r.chapter_id else "course"), "按章节"),
            "fileType": r.file_type,
            "indexStatus": r.index_status,
            "kbVersion": r.kb_version,
            "summary": (r.content or "")[:80],
        }
        for r in rows
    ])

@router.get("/{course_id}/chapters")
def list_chapters(course_id: str, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("student", "teacher", "admin"))):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    rows = db.query(Chapter).filter(Chapter.course_id == course_id).order_by(Chapter.order_no).all()
    return ok([{"id": c.id, "title": c.title, "orderNo": c.order_no} for c in rows])


@router.post("/{course_id}/chapters")
def create_chapter(course_id: str, req: ChapterCreateRequest, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("teacher"))):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    title = req.title.strip()
    if not title:
        raise AppError("章节标题不能为空", 400)
    existing = db.query(Chapter).filter(Chapter.course_id == course_id).all()
    if any((c.title or "").strip().lower() == title.lower() for c in existing):
        raise AppError("该课程已存在同名章节，不能重复添加", 400)
    count = len(existing)
    order_no = req.orderNo if req.orderNo and req.orderNo > 0 else count + 1
    chapter = Chapter(id=f"ch_{uuid.uuid4().hex[:10]}", course_id=course_id,
                      title=title, order_no=order_no)
    db.add(chapter)
    db.commit()
    return ok({"id": chapter.id, "courseId": chapter.course_id, "title": chapter.title, "orderNo": chapter.order_no}, "章节已创建")


@router.get("/{course_id}/knowledge-points")
def list_knowledge_points(course_id: str, db: Session = Depends(get_db),
                         user: User = Depends(require_roles("student", "teacher", "admin"))):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    rows = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == course_id).order_by(KnowledgePoint.order_no).all()
    return ok([
        {"id": k.id, "name": k.name, "difficulty": k.difficulty,
         "prerequisiteId": k.prerequisite_id, "orderNo": k.order_no}
        for k in rows
    ])
