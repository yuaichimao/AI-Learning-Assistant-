import os
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import ok
from app.core.errors import AppError
from app.models import CourseResource, Feedback, User
from app.schemas import FeedbackRequest
from app.services import approval_process_service, resource_service, upload_classifier_service

router = APIRouter(prefix="/api/v1", tags=["课程资源"])


@router.get("/resources/library")
def resource_library(
    courseId: str | None = Query(default=None),
    q: str = Query(default=""),
    category: str = Query(default=""),
    scope: str = Query(default=""),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("student", "teacher", "admin")),
):
    return ok(resource_service.list_library(db, courseId, q, category, scope))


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
def upload_resource(
    background_tasks: BackgroundTasks,
    title: str = Form(default=""),
    chapterId: str = Form(default=""),
    knowledgePointIds: str = Form(default=""),
    content: str = Form(default=""),
    category: str = Form(default="courseware"),
    file: UploadFile | None = File(default=None),
    files: list[UploadFile] | None = File(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("teacher")),
):
    uploads = []
    if file is not None and file.filename:
        uploads.append(file)
    for f in (files or []):
        if f is not None and f.filename:
            uploads.append(f)

    def schedule_auto_review(created_resources):
        if created_resources and get_settings().auto_ai_review:
            background_tasks.add_task(
                approval_process_service.auto_review_resources,
                [r.id for r in created_resources],
                user.id,
            )

    # 教师端只需选择/拖拽文件：课程、章节、分类和知识点由审批与处理 Agent 自动判断
    if uploads and not chapterId:
        payloads = [{"filename": f.filename, "data": f.file.read()} for f in uploads]
        # 先落“待识别”记录，教师端在分类完成前也能看到提交记录
        placeholders = []
        try:
            for p in payloads:
                placeholders.append(resource_service.create_pending_upload(db, user, p["filename"], p["data"]))
        except Exception:
            for r in placeholders:
                try:
                    resource_service.delete_resource(db, r.id)
                except Exception:
                    pass
            raise
        if get_settings().auto_ai_review:
            # 分类和审批放到后台队列，上传接口先返回，退出教师端也不会丢队列里的文件
            background_tasks.add_task(
                upload_classifier_service.submit_upload_processing,
                [r.id for r in placeholders],
                user.id,
            )
            items = [resource_service.serialize_resource(db, r) for r in placeholders]
            return ok({"items": items, "count": len(items)}, f"已提交 {len(items)} 个文件，正在识别课程并自动审批，请稍后在“我的上传记录”查看状态")
        try:
            created = upload_classifier_service.classify_and_create_uploads(
                db, user, payloads, existing_resources=placeholders,
            )
        except Exception:
            for r in placeholders:
                try:
                    resource_service.delete_resource(db, r.id)
                except Exception:
                    pass
            raise
        items = [resource_service.serialize_resource(db, r) for r in created]
        return ok({"items": items, "count": len(items)}, f"已提交 {len(items)} 个文件，正在自动审批与处理，请稍后在“我的上传记录”查看状态")

    if len(uploads) > 1:
        kp_ids = [x.strip() for x in knowledgePointIds.split(",") if x.strip()]
        created = []
        for f in uploads:
            data = f.file.read()
            stem = f.filename.rsplit(".", 1)[0][:120] if "." in f.filename else f.filename
            created.append(resource_service.create_resource(
                db, user, title.strip() or stem, chapterId, f.filename, data, content, kp_ids, category,
            ))
        items = [resource_service.serialize_resource(db, r) for r in created]
        schedule_auto_review(created)
        return ok({"items": items, "count": len(items)}, "上传成功，正在审批与处理")

    target = uploads[0] if uploads else None
    data = target.file.read() if target else b""
    kp_ids = [x.strip() for x in knowledgePointIds.split(",") if x.strip()]
    resource = resource_service.create_resource(
        db, user, title, chapterId,
        target.filename if target else None, data, content, kp_ids, category,
    )
    schedule_auto_review([resource])
    return ok({
        "id": resource.id,
        "title": resource.title,
        "category": resource.category,
        "categoryText": resource_service.category_text(resource.category),
        "status": resource.status,
        "indexStatus": resource.index_status,
    }, "上传成功，正在审批与处理")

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
