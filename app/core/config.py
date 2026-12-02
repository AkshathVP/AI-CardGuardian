import os
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "CardGuardian AI"
    APP_ENV: str = "development"
    API_BASE_URL: str = "http://localhost:8000"

    # Database (PostgreSQL + pgvector)
    DATABASE_URL: str = (
        "postgresql+psycopg2://cardguardian:cardguardian_pass@localhost:5432/cardguardian_db"
    )

    # Redis (Cache & Celery Broker)
    REDIS_URL: str = "redis://localhost:6379/0"

    # AI / LLM Configuration
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    LLM_MODEL: str = "gpt-4o-mini"
    EMBEDDING_MODEL: str = "text-embedding-3-small"

    # Local Storage for Digital Protection Twin Receipts/Invoices
    UPLOAD_DIR: str = "./uploads"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    return settings
