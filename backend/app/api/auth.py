import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.errors import AppError, ok
from app.core.security import create_token, hash_password, verify_password
from app.models import Student, Teacher, User
from app.schemas import LoginRequest, RegisterRequest

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])


def user_view(user: User) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role, "name": user.name}


@router.post("/register")
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    if req.role not in {"student", "teacher"}:
        raise AppError("仅支持注册学生或教师账号", 400)
    if db.query(User).filter(User.username == req.username).first():
        raise AppError("用户名已存在", 400)
    user = User(
        id=f"u_{uuid.uuid4().hex[:10]}",
        username=req.username,
        password_hash=hash_password(req.password),
        role=req.role,
        name=req.name or req.username,
    )
    db.add(user)
    db.flush()
    if req.role == "student":
        db.add(Student(user_id=user.id, student_no=req.studentNo, major=req.major))
    else:
        db.add(Teacher(user_id=user.id, teacher_no=req.teacherNo, department=req.department))
    db.commit()
    return ok(user_view(user), "注册成功")


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise AppError("用户名或密码错误", 401)
    if user.status != "active":
        raise AppError("账号已停用", 403)
    token = create_token(user.id, user.role)
    return ok({"token": token, "user": user_view(user)}, "登录成功")


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return ok(user_view(user))
