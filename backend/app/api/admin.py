import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import AppError, ok
from app.models import AICallLog, AIConfig, AuditRecord, Chapter, Course, KnowledgePoint, User
from app.schemas import (AIConfigRequest, AuditRequest, ChapterCreateRequest, CourseCreateRequest,
                         KnowledgePointCreateRequest, UserStatusRequest)
from app.services import resource_service

router = APIRouter(prefix="/api/v1/admin", tags=["系统管理"])


def _mask(key: str) -> str:
    if not key:
        return ""
    return key[:3] + "****" + key[-3:] if len(key) > 6 else "****"


@router.post("/audit")
def audit(req: AuditRequest, db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    if req.targetType != "resource":
        raise AppError("当前版本仅支持审核课程资源", 400)
    data = resource_service.audit_resource(db, user, req.targetId, req.result, req.remark)
    return ok(data, "审核完成")


def _config_view(cfg: AIConfig) -> dict:
    return {
        "provider": cfg.provider,
        "model": cfg.model,
        "baseUrl": cfg.base_url,
        "apiKey": _mask(cfg.api_key),
        "hasApiKey": bool(cfg.api_key),
        "enabled": cfg.enabled,
        "timeout": cfg.timeout,
        "webSearchEnabled": bool(cfg.web_search_enabled),
        "tavilyApiKey": _mask(cfg.tavily_api_key),
        "hasTavilyKey": bool(cfg.tavily_api_key),
    }


@router.get("/ai-config")
def get_ai_config(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    cfg = db.query(AIConfig).first()
    if not cfg:
        return ok({"provider": "mock", "model": "deepseek-flash", "baseUrl": "", "apiKey": "",
                   "hasApiKey": False, "enabled": False, "timeout": 90.0,
                   "webSearchEnabled": False, "tavilyApiKey": "", "hasTavilyKey": False})
    return ok(_config_view(cfg))


@router.put("/ai-config")
def update_ai_config(req: AIConfigRequest, db: Session = Depends(get_db),
                     user: User = Depends(require_roles("admin"))):
    if req.provider not in {"mock", "deepseek"}:
        raise AppError("不支持的 Provider", 400)
    cfg = db.query(AIConfig).first() or AIConfig(id=1)
    cfg.provider = req.provider
    cfg.model = req.model
    cfg.base_url = req.baseUrl
    if req.apiKey and "****" not in req.apiKey:
        cfg.api_key = req.apiKey
    cfg.enabled = req.enabled
    cfg.timeout = req.timeout
    cfg.web_search_enabled = req.webSearchEnabled
    if req.tavilyApiKey and "****" not in req.tavilyApiKey:
        cfg.tavily_api_key = req.tavilyApiKey
    db.add(cfg)
    db.commit()
    return ok(_config_view(cfg), "配置已保存")


@router.get("/resources")
def admin_resources(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    return ok(resource_service.list_all_resources(db))


@router.get("/call-logs")
def call_logs(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    rows = db.query(AICallLog).order_by(AICallLog.created_at.desc()).limit(50).all()
    return ok([
        {
            "id": r.id,
            "scene": r.scene,
            "provider": r.provider,
            "model": r.model,
            "latencyMs": r.latency_ms,
            "status": r.status,
            "error": r.error,
            "createdAt": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ])


@router.get("/audit-records")
def audit_records(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    rows = db.query(AuditRecord).order_by(AuditRecord.created_at.desc()).limit(50).all()
    return ok([
        {
            "id": r.id,
            "targetType": r.target_type,
            "targetId": r.target_id,
            "result": r.result,
            "remark": r.remark,
        }
        for r in rows
    ])


@router.get("/users")
def list_users(db: Session = Depends(get_db), user: User = Depends(require_roles("admin"))):
    rows = db.query(User).order_by(User.role, User.id).all()
    return ok([
        {"id": u.id, "username": u.username, "role": u.role, "name": u.name, "status": u.status}
        for u in rows
    ])


@router.put("/users/{user_id}/status")
def update_user_status(user_id: str, req: UserStatusRequest, db: Session = Depends(get_db),
                       user: User = Depends(require_roles("admin"))):
    if req.status not in {"active", "disabled"}:
        raise AppError("状态仅支持 active 或 disabled", 400)
    target = db.get(User, user_id)
    if not target:
        raise AppError("用户不存在", 404)
    if target.id == user.id and req.status == "disabled":
        raise AppError("不能停用当前登录账号", 400)
    target.status = req.status
    db.commit()
    return ok({"id": target.id, "status": target.status}, "状态已更新")


@router.post("/courses")
def create_course(req: CourseCreateRequest, db: Session = Depends(get_db),
                  user: User = Depends(require_roles("admin"))):
    if not req.name.strip():
        raise AppError("课程名称不能为空", 400)
    cid = (req.id or f"C{uuid.uuid4().hex[:6].upper()}").strip()
    if db.get(Course, cid):
        raise AppError("课程编号已存在", 400)
    course = Course(id=cid, name=req.name.strip(), description=req.description.strip(), credit=req.credit)
    db.add(course)
    db.commit()
    return ok({"id": course.id, "name": course.name, "description": course.description, "credit": course.credit}, "课程已创建")


@router.post("/chapters")
def create_chapter(req: ChapterCreateRequest, db: Session = Depends(get_db),
                   user: User = Depends(require_roles("admin"))):
    if not db.get(Course, req.courseId):
        raise AppError("课程不存在", 404)
    if not req.title.strip():
        raise AppError("章节标题不能为空", 400)
    chapter = Chapter(id=f"ch_{uuid.uuid4().hex[:10]}", course_id=req.courseId,
                      title=req.title.strip(), order_no=req.orderNo)
    db.add(chapter)
    db.commit()
    return ok({"id": chapter.id, "courseId": chapter.course_id, "title": chapter.title, "orderNo": chapter.order_no}, "章节已创建")


@router.post("/knowledge-points")
def create_knowledge_point(req: KnowledgePointCreateRequest, db: Session = Depends(get_db),
                           user: User = Depends(require_roles("admin"))):
    if not db.get(Course, req.courseId):
        raise AppError("课程不存在", 404)
    if not req.name.strip():
        raise AppError("知识点名称不能为空", 400)
    if req.prerequisiteId:
        pre = db.get(KnowledgePoint, req.prerequisiteId)
        if not pre or pre.course_id != req.courseId:
            raise AppError("先修知识点不存在或不属于本课程", 400)
    kp = KnowledgePoint(id=f"kp_{uuid.uuid4().hex[:10]}", course_id=req.courseId,
                        name=req.name.strip(), difficulty=req.difficulty,
                        prerequisite_id=req.prerequisiteId, order_no=req.orderNo)
    db.add(kp)
    db.commit()
    return ok({"id": kp.id, "courseId": kp.course_id, "name": kp.name, "difficulty": kp.difficulty}, "知识点已创建")
