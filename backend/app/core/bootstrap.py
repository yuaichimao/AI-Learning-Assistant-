import threading
import time

from sqlalchemy import inspect, text

from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.seed import seed_demo
from app.models import AIConfig, Chapter


def _ensure_ai_config_columns() -> None:
    """已有 SQLite/MySQL 数据库补充新增的 AI 配置列。"""
    inspector = inspect(engine)
    if "ai_config" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("ai_config")}
    with engine.begin() as conn:
        if "tavily_api_key" not in cols:
            conn.execute(text("ALTER TABLE ai_config ADD COLUMN tavily_api_key VARCHAR(200) DEFAULT ''"))
        if "web_search_enabled" not in cols:
            conn.execute(text("ALTER TABLE ai_config ADD COLUMN web_search_enabled BOOLEAN DEFAULT 0"))


def _ensure_path_columns() -> None:
    """已有数据库补充学习路径的 Agent 建议和模式列。"""
    inspector = inspect(engine)
    if "learning_path" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("learning_path")}
    with engine.begin() as conn:
        if "advice" not in cols:
            conn.execute(text("ALTER TABLE learning_path ADD COLUMN advice TEXT"))
        if "agent_mode" not in cols:
            conn.execute(text("ALTER TABLE learning_path ADD COLUMN agent_mode VARCHAR(16) DEFAULT 'rule'"))
        if "chapter_ids" not in cols:
            conn.execute(text("ALTER TABLE learning_path ADD COLUMN chapter_ids VARCHAR(500) DEFAULT ''"))


def _ensure_resource_columns() -> None:
    """已有数据库补充资源分类、课程列，并允许资源不按章节存放。"""
    inspector = inspect(engine)
    if "course_resource" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("course_resource")}
    with engine.begin() as conn:
        if "category" not in cols:
            conn.execute(text("ALTER TABLE course_resource ADD COLUMN category VARCHAR(16) DEFAULT 'courseware'"))
        else:
            conn.execute(text(
                "UPDATE course_resource SET category='courseware' WHERE category IS NULL OR category='' "
                "OR (category='textbook' AND (id LIKE 'r_cpp101_%' OR id LIKE 'r_os101_%' "
                "OR id LIKE 'r_co101_%' OR id LIKE 'r_ds101_%' OR id IN ('r_1','r_2','r_3','r_4','r_5','r_6')))"
            ))
        if "course_id" not in cols:
            conn.execute(text("ALTER TABLE course_resource ADD COLUMN course_id VARCHAR(32) DEFAULT ''"))
        if "scope" not in cols:
            conn.execute(text("ALTER TABLE course_resource ADD COLUMN scope VARCHAR(16) DEFAULT 'chapter'"))
        conn.execute(text(
            "UPDATE course_resource SET scope = CASE WHEN chapter_id IS NULL THEN 'course' ELSE 'chapter' END "
            "WHERE scope IS NULL OR scope = ''"
        ))
        conn.execute(text(
            "UPDATE course_resource SET course_id = COALESCE(NULLIF(course_id, ''), "
            "(SELECT course_id FROM chapter WHERE chapter.id = course_resource.chapter_id), '') "
            "WHERE course_id IS NULL OR course_id = ''"
        ))
    # 旧版 SQLite 的 chapter_id 是 NOT NULL；不按章节的资源需要允许 NULL，做一次安全重建
    info = {c["name"]: c for c in inspect(engine).get_columns("course_resource")}
    if engine.dialect.name == "sqlite" and not info.get("chapter_id", {}).get("nullable", True):
        raw = engine.raw_connection()
        try:
            cur = raw.cursor()
            cur.execute("PRAGMA foreign_keys=OFF")
            cur.execute("BEGIN")
            cur.execute("""CREATE TABLE course_resource_new (
                id VARCHAR(32) NOT NULL,
                chapter_id VARCHAR(32),
                course_id VARCHAR(32),
                teacher_id VARCHAR(32) NOT NULL,
                title VARCHAR(128) NOT NULL,
                category VARCHAR(16) DEFAULT 'courseware',
                scope VARCHAR(16) DEFAULT 'chapter',
                file_type VARCHAR(16),
                file_size INTEGER,
                file_path VARCHAR(300),
                content TEXT,
                status VARCHAR(16),
                index_status VARCHAR(16),
                kb_version INTEGER,
                created_at DATETIME,
                PRIMARY KEY (id),
                FOREIGN KEY(chapter_id) REFERENCES chapter (id),
                FOREIGN KEY(course_id) REFERENCES course (id),
                FOREIGN KEY(teacher_id) REFERENCES user (id)
            )""")
            cur.execute("""INSERT INTO course_resource_new
                (id, chapter_id, course_id, teacher_id, title, category, scope, file_type, file_size, file_path,
                 content, status, index_status, kb_version, created_at)
                SELECT id, CASE WHEN chapter_id = '' THEN NULL ELSE chapter_id END, course_id, teacher_id, title,
                       COALESCE(category, 'courseware'), COALESCE(scope, CASE WHEN chapter_id IS NULL THEN 'course' ELSE 'chapter' END),
                       file_type, file_size, file_path, content, status, index_status, kb_version, created_at
                FROM course_resource""")
            cur.execute("DROP TABLE course_resource")
            cur.execute("ALTER TABLE course_resource_new RENAME TO course_resource")
            cur.execute("CREATE INDEX IF NOT EXISTS ix_course_resource_chapter_id ON course_resource (chapter_id)")
            cur.execute("CREATE INDEX IF NOT EXISTS ix_course_resource_course_id ON course_resource (course_id)")
            raw.commit()
            cur.execute("PRAGMA foreign_keys=ON")
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()

def _ensure_ai_call_log_columns() -> None:
    """已有数据库为 AI 调用日志补充来源 Agent 列。"""
    inspector = inspect(engine)
    if "ai_call_log" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("ai_call_log")}
    with engine.begin() as conn:
        if "agent" not in cols:
            conn.execute(text("ALTER TABLE ai_call_log ADD COLUMN agent VARCHAR(32) DEFAULT 'chat'"))
        conn.execute(text("UPDATE ai_call_log SET agent='chat' WHERE agent IS NULL OR agent=''"))


_CN_NUM = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _chapter_number(title: str) -> int | None:
    import re
    m = re.search(r"第\s*([0-9]+|[零一二两三四五六七八九十百]+)\s*章", title or "")
    if not m:
        return None
    s = m.group(1)
    if s.isdigit():
        return int(s)
    if "十" in s:
        left, _, right = s.partition("十")
        return (_CN_NUM.get(left[:1], 1) if left else 1) * 10 + (_CN_NUM.get(right[:1], 0) if right else 0)
    return _CN_NUM.get(s[:1])


def _normalize_chapter_order() -> None:
    """按“第X章”的章号修正章节顺序，修复并发建章节时 order_no 乱序。"""
    db = SessionLocal()
    try:
        rows = db.query(Chapter).all()
        by_course = {}
        for ch in rows:
            by_course.setdefault(ch.course_id, []).append(ch)
        changed = False
        for chapters in by_course.values():
            ordered = sorted(
                chapters,
                key=lambda c: (
                    _chapter_number(c.title or "") is None,
                    _chapter_number(c.title or "") if _chapter_number(c.title or "") is not None else 999,
                    c.order_no or 0,
                    c.id,
                ),
            )
            for idx, ch in enumerate(ordered, start=1):
                if ch.order_no != idx:
                    ch.order_no = idx
                    changed = True
        if changed:
            db.commit()
    except Exception:
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        db.close()


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_ai_config_columns()
    _ensure_path_columns()
    _ensure_resource_columns()
    _ensure_ai_call_log_columns()
    _normalize_chapter_order()
    if not get_settings().auto_seed:
        return
    db = SessionLocal()
    try:
        seed_demo(db)
    finally:
        db.close()


def current_ai_runtime(db) -> dict:
    """管理端配置优先；管理端未启用时使用环境变量配置。"""
    cfg = db.query(AIConfig).first()
    settings = get_settings()
    if cfg and cfg.enabled:
        provider = (cfg.provider or "mock").lower()
        key = cfg.api_key or settings.llm_api_key
        if provider == "deepseek" and key:
            return {
                "enabled": True,
                "provider": "deepseek",
                "model": cfg.model or settings.llm_model,
                "base_url": cfg.base_url or settings.llm_base_url,
                "api_key": key,
                "timeout": cfg.timeout or settings.llm_timeout,
            }
        return {
            "enabled": False,
            "provider": "mock",
            "model": cfg.model or settings.llm_model,
            "base_url": cfg.base_url or settings.llm_base_url,
            "api_key": "",
            "timeout": cfg.timeout or settings.llm_timeout,
        }
    enabled = bool(settings.llm_enabled and settings.llm_api_key)
    return {
        "enabled": enabled,
        "provider": "deepseek" if enabled else "mock",
        "model": settings.llm_model,
        "base_url": settings.llm_base_url,
        "api_key": settings.llm_api_key,
        "timeout": settings.llm_timeout,
    }


_AUTO_REVIEW_WATCHER_STARTED = False
_AUTO_REVIEW_WATCHER_LOCK = threading.Lock()


def start_auto_review_watcher() -> None:
    """后台定时检查遗留的待审资源：服务重启、后台线程中断等情况下自动补跑审批。"""
    global _AUTO_REVIEW_WATCHER_STARTED
    if not get_settings().auto_ai_review:
        return
    with _AUTO_REVIEW_WATCHER_LOCK:
        if _AUTO_REVIEW_WATCHER_STARTED:
            return
        _AUTO_REVIEW_WATCHER_STARTED = True

    def loop():
        from app.core.database import SessionLocal
        from app.models import CourseResource
        from app.services import approval_process_service

        time.sleep(3)
        while True:
            try:
                db = SessionLocal()
                try:
                    rows = db.query(CourseResource.id).filter(
                        CourseResource.status == "pending",
                        CourseResource.course_id.isnot(None),
                        CourseResource.course_id != "",
                    ).all()
                    pending_ids = [row[0] for row in rows]
                finally:
                    db.close()
                if pending_ids:
                    approval_process_service.auto_review_resources(pending_ids)
            except Exception:
                pass
            time.sleep(20)

    threading.Thread(target=loop, name="auto-review-watcher", daemon=True).start()


def current_web_search_runtime(db) -> dict:
    """网络搜索配置：管理端开启优先，否则回退环境变量。"""
    cfg = db.query(AIConfig).first()
    settings = get_settings()
    if cfg and cfg.web_search_enabled:
        key = cfg.tavily_api_key or settings.tavily_api_key
        return {"enabled": bool(key), "api_key": key, "base_url": settings.tavily_base_url}
    if settings.web_search_enabled and settings.tavily_api_key:
        return {"enabled": True, "api_key": settings.tavily_api_key, "base_url": settings.tavily_base_url}
    return {"enabled": False, "api_key": settings.tavily_api_key, "base_url": settings.tavily_base_url}
