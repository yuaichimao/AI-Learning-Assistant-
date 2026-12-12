import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import CourseResource, Favorite, LearningPath, User
from app.schemas import FavoriteRequest

router = APIRouter(prefix="/api/v1", tags=["收藏"])


@router.get("/favorites")
def list_favorites(targetType: str = Query(default="resource"), db: Session = Depends(get_db),
                   user: User = Depends(require_roles("student"))):
    rows = db.query(Favorite).filter(Favorite.student_id == user.id, Favorite.target_type == targetType).all()
    return ok([{"targetType": r.target_type, "targetId": r.target_id} for r in rows])


@router.post("/favorites")
def toggle_favorite(req: FavoriteRequest, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("student"))):
    if req.targetType not in {"resource", "path"}:
        raise AppError("收藏类型仅支持 resource 或 path", 400)
    if req.targetType == "resource" and not db.get(CourseResource, req.targetId):
        raise AppError("资源不存在", 404)
    if req.targetType == "path" and not db.get(LearningPath, req.targetId):
        raise AppError("学习路径不存在", 404)
    row = db.query(Favorite).filter(
        Favorite.student_id == user.id,
        Favorite.target_type == req.targetType,
        Favorite.target_id == req.targetId,
    ).first()
    if row:
        db.delete(row)
        db.commit()
        return ok({"targetId": req.targetId, "favorited": False})
    db.add(Favorite(id=f"fav_{uuid.uuid4().hex[:10]}", student_id=user.id,
                    target_type=req.targetType, target_id=req.targetId))
    db.commit()
    return ok({"targetId": req.targetId, "favorited": True})
