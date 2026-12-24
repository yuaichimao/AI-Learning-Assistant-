from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "AI课程学习助手"
    database_url: str = "sqlite:///./app.db"
    auto_seed: bool = True
    auto_ai_review: bool = True
    jwt_secret: str = "dev-secret-change-in-production-2025120382"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 120

    upload_dir: str = "./uploads"
    max_upload_mb: int = 200

    llm_enabled: bool = False
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-flash"
    llm_timeout: float = 90.0

    web_search_enabled: bool = False
    tavily_api_key: str = ""
    tavily_base_url: str = "https://api.tavily.com/search"

    use_chroma: bool = False
    chroma_host: str = "localhost"
    chroma_port: int = 8000
    chroma_collection: str = "course_knowledge"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
