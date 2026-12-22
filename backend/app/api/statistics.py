import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import require_roles
from app.core.errors import ok
from app.models import (
    AICallLog,
    AIConversation,
    ChapterTest,
    Course,
    CourseResource,
    Feedback,
    KnowledgePoint,
    LearningPath,
    LearningRecord,
    Student,
    User,
)

router = APIRouter(prefix="/api/v1/statistics", tags=["学情统计"])


@router.get("/learning")
def learning_stats(db: Session = Depends(get_db), user: User = Depends(require_roles("teacher", "admin"))):
    resources = db.query(CourseResource).all()
    if user.role == "teacher":
        resources = [r for r in resources if r.teacher_id == user.id]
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


@router.get("/students")
def student_learning_overview(db: Session = Depends(get_db), user: User = Depends(require_roles("teacher"))):
    """教师查看每个学生在各课程中的知识点掌握情况。"""
    courses = db.query(Course).order_by(Course.id).all()
    course_points = {}
    for c in courses:
        course_points[c.id] = db.query(KnowledgePoint).filter(KnowledgePoint.course_id == c.id).all()
    students = (
        db.query(Student, User)
        .join(User, Student.user_id == User.id)
        .filter(User.role == "student")
        .order_by(User.id)
        .all()
    )
    overview = []
    for student, account in students:
        records = {
            r.knowledge_point_id: r.mastery or 0
            for r in db.query(LearningRecord).filter(LearningRecord.student_id == account.id).all()
        }
        tests = db.query(ChapterTest).filter(
            ChapterTest.student_id == account.id,
            ChapterTest.status == "evaluated",
        ).order_by(ChapterTest.evaluated_at.desc()).all()
        test_by_course = {}
        for t in tests:
            test_by_course.setdefault(t.course_id, []).append(t)
        course_rows = []
        for c in courses:
            points = course_points.get(c.id, [])
            total = len(points)
            values = [records.get(p.id, 0) for p in points]
            mastered = sum(1 for v in values if v >= 80)
            review = sum(1 for v in values if 30 <= v < 80)
            todo = total - mastered - review
            avg_mastery = round(sum(values) / total, 1) if total else 0
            progress = round(mastered / total * 100) if total else 0
            course_tests = test_by_course.get(c.id, [])
            last_score = None
            if course_tests:
                try:
                    last_score = json.loads(course_tests[0].evaluation or "{}").get("score")
                except Exception:
                    last_score = None
            course_rows.append({
                "courseId": c.id,
                "courseName": c.name,
                "total": total,
                "mastered": mastered,
                "review": review,
                "todo": todo,
                "avgMastery": avg_mastery,
                "progress": progress,
                "testCount": len(course_tests),
                "lastTestScore": last_score,
            })
        overview.append({
            "studentId": account.id,
            "studentName": account.name or account.username,
            "username": account.username,
            "studentNo": student.student_no or "",
            "major": student.major or "",
            "grade": student.grade or "",
            "courses": course_rows,
        })
    return ok({
        "courses": [{"id": c.id, "name": c.name} for c in courses],
        "students": overview,
    })
