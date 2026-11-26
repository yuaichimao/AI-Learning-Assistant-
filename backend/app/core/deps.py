from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import decode_token
from app.models import User

ROLE_NAMES = {
    "student": "学生",
    "teacher": "教师",
    "admin": "管理员",
}


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise AppError("未认证或令牌缺失", 401)
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token)
    except Exception:
        raise AppError("令牌无效或已过期", 401)
    user = db.get(User, payload.get("sub"))
    if not user or user.status != "active":
        raise AppError("用户不存在或已停用", 401)
    return user


def require_roles(*roles: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise AppError("无权限访问该资源", 403)
        return user

    return checker
