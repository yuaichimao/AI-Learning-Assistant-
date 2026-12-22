from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.core.database import Base


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    __tablename__ = "user"
    id = Column(String(32), primary_key=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(200), nullable=False)
    role = Column(String(16), nullable=False)
    name = Column(String(64), default="")
    status = Column(String(16), default="active")
    created_at = Column(DateTime, default=now)


class Student(Base):
    __tablename__ = "student"
    user_id = Column(String(32), ForeignKey("user.id"), primary_key=True)
    student_no = Column(String(32), default="")
    major = Column(String(64), default="")
    grade = Column(String(16), default="")


class Teacher(Base):
    __tablename__ = "teacher"
    user_id = Column(String(32), ForeignKey("user.id"), primary_key=True)
    teacher_no = Column(String(32), default="")
    department = Column(String(64), default="")


class Admin(Base):
    __tablename__ = "admin"
    user_id = Column(String(32), ForeignKey("user.id"), primary_key=True)
    level = Column(Integer, default=1)


class Course(Base):
    __tablename__ = "course"
    id = Column(String(32), primary_key=True)
    name = Column(String(128), nullable=False)
    description = Column(Text, default="")
    credit = Column(Float, default=2.0)
    prerequisite_id = Column(String(32), ForeignKey("course.id"), nullable=True)


class Chapter(Base):
    __tablename__ = "chapter"
    id = Column(String(32), primary_key=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False, index=True)
    title = Column(String(128), nullable=False)
    order_no = Column(Integer, default=1)


class KnowledgePoint(Base):
    __tablename__ = "knowledge_point"
    id = Column(String(32), primary_key=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False, index=True)
    name = Column(String(128), nullable=False)
    difficulty = Column(Integer, default=1)
    prerequisite_id = Column(String(32), ForeignKey("knowledge_point.id"), nullable=True)
    order_no = Column(Integer, default=1)


class CourseResource(Base):
    __tablename__ = "course_resource"
    id = Column(String(32), primary_key=True)
    chapter_id = Column(String(32), ForeignKey("chapter.id"), nullable=True, index=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=True, default="", index=True)
    teacher_id = Column(String(32), ForeignKey("user.id"), nullable=False)
    title = Column(String(128), nullable=False)
    category = Column(String(16), default="courseware", server_default="courseware")
    scope = Column(String(16), default="chapter", server_default="chapter")
    file_type = Column(String(16), default="txt")
    file_size = Column(Integer, default=0)
    file_path = Column(String(300), default="")
    content = Column(Text, default="")
    status = Column(String(16), default="pending")
    index_status = Column(String(16), default="not_indexed")
    kb_version = Column(Integer, default=0)
    created_at = Column(DateTime, default=now)
    chapter = relationship("Chapter")


class ResourceKnowledgePoint(Base):
    __tablename__ = "resource_knowledge_point"
    id = Column(Integer, primary_key=True, autoincrement=True)
    resource_id = Column(String(32), ForeignKey("course_resource.id"), nullable=False, index=True)
    knowledge_point_id = Column(String(32), ForeignKey("knowledge_point.id"), nullable=False)


class FAQ(Base):
    __tablename__ = "faq"
    id = Column(String(32), primary_key=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)


class AIConversation(Base):
    __tablename__ = "ai_conversation"
    id = Column(String(32), primary_key=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False, index=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False)
    title = Column(String(128), default="")
    created_at = Column(DateTime, default=now)


class ChatMessage(Base):
    __tablename__ = "chat_message"
    id = Column(String(32), primary_key=True)
    conversation_id = Column(String(32), ForeignKey("ai_conversation.id"), nullable=False, index=True)
    role = Column(String(16), nullable=False)
    content = Column(Text, nullable=False)
    sources = Column(JSON, default=list)
    created_at = Column(DateTime, default=now)


class LearningPath(Base):
    __tablename__ = "learning_path"
    id = Column(String(32), primary_key=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False, index=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False)
    goal = Column(String(200), default="")
    status = Column(String(16), default="draft")
    chapter_ids = Column(String(500), default="")
    advice = Column(Text, default="")
    agent_mode = Column(String(16), default="rule")
    created_at = Column(DateTime, default=now)


class PathItem(Base):
    __tablename__ = "path_item"
    id = Column(Integer, primary_key=True, autoincrement=True)
    path_id = Column(String(32), ForeignKey("learning_path.id"), nullable=False, index=True)
    knowledge_point_id = Column(String(32), ForeignKey("knowledge_point.id"), nullable=False)
    order_no = Column(Integer, default=1)
    reason = Column(String(200), default="")
    status = Column(String(16), default="todo")


class LearningRecord(Base):
    __tablename__ = "learning_record"
    __table_args__ = (UniqueConstraint("student_id", "knowledge_point_id"),)
    id = Column(Integer, primary_key=True, autoincrement=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False, index=True)
    knowledge_point_id = Column(String(32), ForeignKey("knowledge_point.id"), nullable=False)
    mastery = Column(Integer, default=0)
    study_minutes = Column(Integer, default=0)
    updated_at = Column(DateTime, default=now, onupdate=now)


class Feedback(Base):
    __tablename__ = "feedback"
    id = Column(String(32), primary_key=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False)
    target_type = Column(String(16), nullable=False)
    target_id = Column(String(32), nullable=False)
    score = Column(Integer, default=0)
    content = Column(Text, default="")
    created_at = Column(DateTime, default=now)


class ChapterTest(Base):
    __tablename__ = "chapter_test"
    id = Column(String(32), primary_key=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False, index=True)
    course_id = Column(String(32), ForeignKey("course.id"), nullable=False)
    chapter_id = Column(String(32), ForeignKey("chapter.id"), nullable=False)
    title = Column(String(128), default="")
    status = Column(String(16), default="ready")
    mode = Column(String(16), default="template")
    questions = Column(Text, default="[]")
    answers = Column(Text, default="{}")
    evaluation = Column(Text, default="")
    created_at = Column(DateTime, default=now)
    submitted_at = Column(DateTime, nullable=True)
    evaluated_at = Column(DateTime, nullable=True)


class Favorite(Base):
    __tablename__ = "favorite"
    __table_args__ = (UniqueConstraint("student_id", "target_type", "target_id"),)
    id = Column(String(32), primary_key=True)
    student_id = Column(String(32), ForeignKey("user.id"), nullable=False)
    target_type = Column(String(16), nullable=False)
    target_id = Column(String(32), nullable=False)
    created_at = Column(DateTime, default=now)


class AuditRecord(Base):
    __tablename__ = "audit_record"
    id = Column(String(32), primary_key=True)
    admin_id = Column(String(32), ForeignKey("user.id"), nullable=False)
    target_type = Column(String(16), nullable=False)
    target_id = Column(String(32), nullable=False)
    result = Column(String(16), nullable=False)
    remark = Column(Text, default="")
    created_at = Column(DateTime, default=now)


class AIConfig(Base):
    __tablename__ = "ai_config"
    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(32), default="mock")
    model = Column(String(64), default="deepseek-flash")
    base_url = Column(String(200), default="")
    api_key = Column(String(200), default="")
    enabled = Column(Boolean, default=False)
    timeout = Column(Float, default=20.0)
    tavily_api_key = Column(String(200), default="")
    web_search_enabled = Column(Boolean, default=False)
    updated_at = Column(DateTime, default=now, onupdate=now)


class AICallLog(Base):
    __tablename__ = "ai_call_log"
    id = Column(String(32), primary_key=True)
    user_id = Column(String(32), ForeignKey("user.id"), nullable=True)
    agent = Column(String(32), default="chat", server_default="chat")
    scene = Column(String(32), default="qa")
    provider = Column(String(32), default="mock")
    model = Column(String(64), default="")
    latency_ms = Column(Integer, default=0)
    status = Column(String(16), default="ok")
    error = Column(Text, default="")
    created_at = Column(DateTime, default=now)


TABLES = [
    "user", "student", "teacher", "admin", "course", "chapter", "knowledge_point",
    "course_resource", "resource_knowledge_point", "faq", "ai_conversation",
    "chat_message", "learning_path", "path_item", "learning_record", "feedback",
    "favorite", "audit_record", "ai_config", "ai_call_log", "chapter_test",
]
