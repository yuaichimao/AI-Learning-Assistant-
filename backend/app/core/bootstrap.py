from sqlalchemy import inspect, text

from app.core.config import get_settings
from app.core.database import Base, SessionLocal, engine
from app.core.seed import seed_demo
from app.models import AIConfig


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
    """已有数据库补充资源分类列（教材/习题）。"""
    inspector = inspect(engine)
    if "course_resource" not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns("course_resource")}
    with engine.begin() as conn:
        if "category" not in cols:
            conn.execute(text("ALTER TABLE course_resource ADD COLUMN category VARCHAR(16) DEFAULT 'courseware'"))
        else:
            # 兼容上一版误把历史资料默认成 textbook 的库：只迁移原始课件和演示数据
            conn.execute(text(
                "UPDATE course_resource SET category='courseware' WHERE category IS NULL OR category='' "
                "OR (category='textbook' AND (id LIKE 'r_cpp101_%' OR id LIKE 'r_os101_%' "
                "OR id LIKE 'r_co101_%' OR id LIKE 'r_ds101_%' OR id IN ('r_1','r_2','r_3','r_4','r_5','r_6')))"
            ))


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _ensure_ai_config_columns()
    _ensure_path_columns()
    _ensure_resource_columns()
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
