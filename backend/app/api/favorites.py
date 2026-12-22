import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import CourseResource, Favorite, User
from app.schemas import FavoriteRequest
from app.services import resource_service

router = APIRouter(prefix="/api/v1", tags=["收藏"])


@router.get("/favorites")
def list_favorites(targetType: str = Query(default="resource"), db: Session = Depends(get_db),
                   user: User = Depends(require_roles("student"))):
    if targetType != "resource":
        return ok([])
    rows = db.query(Favorite).filter(
        Favorite.student_id == user.id,
        Favorite.target_type == "resource",
    ).order_by(Favorite.created_at.desc()).all()
    result = []
    for r in rows:
        res = db.get(CourseResource, r.target_id)
        if not res or res.status != "approved":
            continue
        item = {"targetType": "resource", "targetId": r.target_id}
        item.update(resource_service.serialize_resource(db, res))
        result.append(item)
    return ok(result)


@router.post("/favorites")
def toggle_favorite(req: FavoriteRequest, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("student"))):
    if req.targetType != "resource":
        raise AppError("当前仅支持收藏课程资源", 400)
    if not db.get(CourseResource, req.targetId):
        raise AppError("资源不存在", 404)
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
