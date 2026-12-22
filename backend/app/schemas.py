from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=6, max_length=64)
    role: str = "student"
    name: str = ""
    studentNo: str = ""
    major: str = ""
    teacherNo: str = ""
    department: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class AskRequest(BaseModel):
    courseId: str
    question: str
    sessionId: str | None = None


class RecommendRequest(BaseModel):
    courseId: str
    chapterIds: list[str] | None = None


class ChapterTestSubmitRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class AuditRequest(BaseModel):
    targetType: str = "resource"
    targetId: str
    result: str
    remark: str = ""


class AIConfigRequest(BaseModel):
    provider: str = "mock"
    model: str = "deepseek-flash"
    baseUrl: str = ""
    apiKey: str = ""
    enabled: bool = False
    timeout: float = 90.0
    webSearchEnabled: bool = False
    tavilyApiKey: str = ""


class FeedbackRequest(BaseModel):
    targetType: str = "qa"
    targetId: str
    score: int = 0
    content: str = ""


class LearningRecordRequest(BaseModel):
    knowledgePointId: str
    mastery: int = 80


class UserStatusRequest(BaseModel):
    status: str


class CourseCreateRequest(BaseModel):
    id: str = ""
    name: str
    description: str = ""
    credit: float = 2.0


class ChapterCreateRequest(BaseModel):
    courseId: str
    title: str
    orderNo: int = 1


class KnowledgePointCreateRequest(BaseModel):
    courseId: str
    name: str
    difficulty: int = 1
    prerequisiteId: str | None = None
    orderNo: int = 1


class FavoriteRequest(BaseModel):
    targetType: str = "resource"
    targetId: str
