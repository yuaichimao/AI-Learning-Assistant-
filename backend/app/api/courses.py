import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.schemas import FAQRequest
from app.models import Chapter, Course, CourseResource, FAQ, KnowledgePoint, User

router = APIRouter(prefix="/api/v1/courses", tags=["课程与资源"])


@router.get("")
def list_courses(db: Session = Depends(get_db), user: User = Depends(require_roles("student", "teacher", "admin"))):
    courses = db.query(Course).order_by(Course.id).all()
    return ok([
        {"id": c.id, "name": c.name, "description": c.description, "credit": c.credit}
        for c in courses
    ])


@router.get("/{course_id}/resources")
def list_course_resources(
    course_id: str,
    q: str = Query(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("student", "teacher")),
):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    chapter_ids = [c.id for c in db.query(Chapter).filter(Chapter.course_id == course_id).all()]
    if not chapter_ids:
        return ok([])
    query = db.query(CourseResource).filter(
        CourseResource.chapter_id.in_(chapter_ids),
        CourseResource.status == "approved",
    )
    rows = query.order_by(CourseResource.created_at.desc()).all()
    keyword = (q or "").strip().lower()
    if keyword:
        rows = [r for r in rows if keyword in r.title.lower() or keyword in (r.content or "").lower()]
    return ok([
        {
            "id": r.id,
            "title": r.title,
            "chapterId": r.chapter_id,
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


@router.get("/{course_id}/faqs")
def list_faqs(course_id: str, db: Session = Depends(get_db),
              user: User = Depends(require_roles("student", "teacher", "admin"))):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    rows = db.query(FAQ).filter(FAQ.course_id == course_id).all()
    return ok([{"id": f.id, "question": f.question, "answer": f.answer} for f in rows])


@router.post("/{course_id}/faqs")
def create_faq(course_id: str, req: FAQRequest, db: Session = Depends(get_db),
               user: User = Depends(require_roles("teacher", "admin"))):
    if not db.get(Course, course_id):
        raise AppError("课程不存在", 404)
    if not req.question.strip() or not req.answer.strip():
        raise AppError("问题和答案不能为空", 400)
    faq = FAQ(id=f"faq_{uuid.uuid4().hex[:10]}", course_id=course_id, question=req.question.strip(), answer=req.answer.strip())
    db.add(faq)
    db.commit()
    return ok({"id": faq.id, "question": faq.question, "answer": faq.answer}, "已添加")


@router.delete("/faqs/{faq_id}")
def delete_faq(faq_id: str, db: Session = Depends(get_db),
               user: User = Depends(require_roles("teacher", "admin"))):
    faq = db.get(FAQ, faq_id)
    if not faq:
        raise AppError("常见问题不存在", 404)
    db.delete(faq)
    db.commit()
    return ok({"id": faq_id}, "已删除")
