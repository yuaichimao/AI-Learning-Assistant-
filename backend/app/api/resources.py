import os
import uuid
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import ok
from app.core.errors import AppError
from app.models import CourseResource, Feedback, User
from app.schemas import FeedbackRequest
from app.services import resource_service

router = APIRouter(prefix="/api/v1", tags=["课程资源"])


@router.get("/resources/library")
def resource_library(
    courseId: str | None = Query(default=None),
    q: str = Query(default=""),
    category: str = Query(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("student", "teacher", "admin")),
):
    return ok(resource_service.list_library(db, courseId, q, category))


@router.get("/resources/mine")
def my_resources(db: Session = Depends(get_db), user: User = Depends(require_roles("teacher"))):
    return ok(resource_service.list_teacher_resources(db, user))


@router.get("/resources/{resource_id}")
def resource_detail(resource_id: str, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("student", "teacher", "admin"))):
    return ok(resource_service.get_resource_detail(db, resource_id, user))


@router.get("/resources/{resource_id}/download")
def download_resource(resource_id: str, db: Session = Depends(get_db),
                      user: User = Depends(require_roles("student", "teacher", "admin"))):
    r = db.get(CourseResource, resource_id)
    if not r:
        raise AppError("资源不存在", 404)
    if r.status != "approved" and not (user.role == "admin" or (user.role == "teacher" and r.teacher_id == user.id)):
        raise AppError("资源不存在", 404)
    filename = f"{r.title}.{r.file_type or 'txt'}"
    if r.file_path and os.path.isfile(r.file_path):
        return FileResponse(r.file_path, filename=filename, media_type="application/octet-stream")
    # 原始文件不在本机（如其他机器部署）时，至少提供已提取的正文文本下载
    fallback_name = f"{r.title}.txt"
    return Response(
        content=(r.content or "").encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fallback_name)}"},
    )


@router.post("/resources")
async def upload_resource(
    title: str = Form(...),
    chapterId: str = Form(...),
    knowledgePointIds: str = Form(default=""),
    content: str = Form(default=""),
    category: str = Form(default="courseware"),
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("teacher")),
):
    data = await file.read() if file else b""
    kp_ids = [x.strip() for x in knowledgePointIds.split(",") if x.strip()]
    resource = resource_service.create_resource(
        db, user, title, chapterId,
        file.filename if file else None, data, content, kp_ids, category,
    )
    return ok({
        "id": resource.id,
        "title": resource.title,
        "category": resource.category,
        "categoryText": resource_service.category_text(resource.category),
        "status": resource.status,
        "indexStatus": resource.index_status,
    }, "上传成功，进入审批与处理")


@router.post("/feedback")
def submit_feedback(req: FeedbackRequest, db: Session = Depends(get_db),
                    user: User = Depends(require_roles("student"))):
    fb = Feedback(
        id=f"f_{uuid.uuid4().hex[:10]}",
        student_id=user.id,
        target_type=req.targetType,
        target_id=req.targetId,
        score=req.score,
        content=req.content,
    )
    db.add(fb)
    db.commit()
    return ok({"id": fb.id}, "反馈已提交")
