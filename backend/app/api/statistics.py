from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import ok
from app.models import (
    AICallLog,
    AIConversation,
    CourseResource,
    Feedback,
    LearningPath,
    LearningRecord,
    User,
)

router = APIRouter(prefix="/api/v1/statistics", tags=["学情统计"])


@router.get("/learning")
def learning_stats(db: Session = Depends(get_db), user: User = Depends(require_roles("teacher", "admin"))):
    resources = db.query(CourseResource).all()
    conversations = db.query(AIConversation).count()
    calls = db.query(AICallLog).all()
    avg_latency = round(sum(c.latency_ms for c in calls) / len(calls), 1) if calls else 0
    error_calls = sum(1 for c in calls if c.status != "ok")
    return ok({
        "resourceTotal": len(resources),
        "resourceApproved": sum(1 for r in resources if r.status == "approved"),
        "resourcePending": sum(1 for r in resources if r.status == "pending"),
        "conversationTotal": conversations,
        "learningPathTotal": db.query(LearningPath).count(),
        "learningRecordTotal": db.query(LearningRecord).count(),
        "feedbackTotal": db.query(Feedback).count(),
        "aiCallTotal": len(calls),
        "aiCallError": error_calls,
        "aiAvgLatencyMs": avg_latency,
        "resourceTop": [
            {"id": r.id, "title": r.title, "fileType": r.file_type, "status": r.status}
            for r in sorted(resources, key=lambda x: x.kb_version or 0, reverse=True)[:5]
        ],
    })
