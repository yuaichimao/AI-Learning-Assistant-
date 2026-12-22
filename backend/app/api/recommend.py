from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import KnowledgePoint, LearningRecord, User
from app.schemas import ChapterTestSubmitRequest, LearningRecordRequest, RecommendRequest
from app.services import chapter_test_service, recommend_service

router = APIRouter(prefix="/api/v1/recommend", tags=["学习路径"])


@router.get("/profile")
def profile(courseId: str = Query(...), db: Session = Depends(get_db),
            user: User = Depends(require_roles("student"))):
    return ok(recommend_service.get_profile(db, user, courseId))


@router.post("/path")
def create_path(req: RecommendRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    return ok(recommend_service.generate_path(db, user, req.courseId, req.chapterIds))


@router.get("/path/latest")
def latest(courseId: str | None = Query(default=None), db: Session = Depends(get_db),
           user: User = Depends(require_roles("student"))):
    return ok(recommend_service.latest_path(db, user, courseId))


@router.post("/knowledge-points/{kp_id}/teaching-html")
def generate_teaching_html(kp_id: str, db: Session = Depends(get_db),
                           user: User = Depends(require_roles("student"))):
    return ok(recommend_service.generate_teaching_html(db, user, kp_id), "教学页面已生成")


@router.post("/chapters/{chapter_id}/teaching-html")
def generate_chapter_teaching_html(chapter_id: str, db: Session = Depends(get_db),
                                   user: User = Depends(require_roles("student"))):
    return ok(recommend_service.generate_chapter_teaching_html(db, user, chapter_id), "章节教学页面已生成")


@router.post("/chapters/{chapter_id}/tests")
def generate_chapter_test(chapter_id: str, db: Session = Depends(get_db),
                          user: User = Depends(require_roles("student"))):
    return ok(chapter_test_service.generate_chapter_test(db, user, chapter_id), "本章测试已生成")


@router.post("/tests/{test_id}/submit")
def submit_chapter_test(test_id: str, req: ChapterTestSubmitRequest, db: Session = Depends(get_db),
                        user: User = Depends(require_roles("student"))):
    return ok(chapter_test_service.submit_chapter_test(db, user, test_id, req.answers), "测试已提交并完成评阅")


@router.get("/tests/{test_id}/report-html")
def get_test_report(test_id: str, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("student"))):
    return ok(chapter_test_service.get_test_report(db, user, test_id), "测试批改报告")


@router.get("/records")
def learning_records(courseId: str | None = Query(default=None), db: Session = Depends(get_db),
                     user: User = Depends(require_roles("student"))):
    rows = db.query(LearningRecord).filter(LearningRecord.student_id == user.id).all()
    if courseId:
        kp_ids = {k.id for k in db.query(KnowledgePoint).filter(KnowledgePoint.course_id == courseId).all()}
        rows = [r for r in rows if r.knowledge_point_id in kp_ids]
    return ok([
        {"knowledgePointId": r.knowledge_point_id, "mastery": r.mastery, "studyMinutes": r.study_minutes}
        for r in rows
    ])


@router.post("/records")
def save_learning_record(req: LearningRecordRequest, db: Session = Depends(get_db),
                         user: User = Depends(require_roles("student"))):
    if not db.get(KnowledgePoint, req.knowledgePointId):
        raise AppError("知识点不存在", 404)
    mastery = max(0, min(100, req.mastery))
    row = db.query(LearningRecord).filter(
        LearningRecord.student_id == user.id,
        LearningRecord.knowledge_point_id == req.knowledgePointId,
    ).first()
    if row:
        row.mastery = mastery
    else:
        row = LearningRecord(student_id=user.id, knowledge_point_id=req.knowledgePointId, mastery=mastery)
        db.add(row)
    db.commit()
    return ok({"knowledgePointId": req.knowledgePointId, "mastery": mastery})
