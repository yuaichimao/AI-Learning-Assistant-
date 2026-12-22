from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import KnowledgePoint, LearningRecord, User
from app.schemas import LearningRecordRequest, RecommendRequest
from app.services import recommend_service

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


@router.post("/path/{path_id}/favorite")
def favorite(path_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    return ok(recommend_service.transition_path(db, user, path_id, "favorite"))


@router.post("/path/{path_id}/adopt")
def adopt(path_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    return ok(recommend_service.transition_path(db, user, path_id, "adopt"))


@router.post("/path/{path_id}/abandon")
def abandon(path_id: str, db: Session = Depends(get_db), user: User = Depends(require_roles("student"))):
    return ok(recommend_service.transition_path(db, user, path_id, "abandon"))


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
