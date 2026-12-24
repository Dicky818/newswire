"""Typed application configuration; paths resolve relative to project root."""
from pathlib import Path
from functools import lru_cache
import json
from typing import Literal
from pydantic import AliasChoices, BaseModel, Field, HttpUrl, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent


def normalize_database_url(value: str) -> str:
    """Use the direct PyMySQL driver without exposing credentials in errors."""
    try:
        parsed = make_url(value)
        backend = parsed.get_backend_name()
        if backend == 'mysql':
            parsed = parsed.set(drivername='mysql+pymysql')
        elif backend == 'sqlite':
            return value  # SQLite paths are not URL-decoded by its dialect.
        else:
            raise ValueError
        return parsed.render_as_string(hide_password=False)
    except Exception:
        raise ValueError('Database URL must be a valid SQLite or MySQL DSN') from None


class FeedConfig(BaseModel):
    name: str
    media_name: str
    url: HttpUrl
    category_hint: str
    lang: str = 'en'
    region: str = 'GLOBAL'
    tier: Literal['fast', 'std', 'slow'] = 'std'
    paywalled: bool = False
    enabled: bool = True


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(ROOT / '.env'), extra='ignore', populate_by_name=True,
        hide_input_in_errors=True,
    )
    database_url: str = Field(
        default='sqlite:///./data/news.db', repr=False,
        validation_alias=AliasChoices('NEWS_DATABASE_URL', 'DATABASE_URL'),
    )
    environment: str = 'development'
    public_site_url: str = ''
    pipeline_token: str = Field(default='', repr=False)
    feeds_file: str = str(ROOT / 'feeds.json')
    scheduler_enabled: bool = False
    fetch_interval_minutes: int = 5
    fetch_max_per_feed: int = 5
    http_timeout_seconds: float = 15
    http_concurrency: int = 4
    max_response_bytes: int = 3_000_000
    max_content_chars: int = 50_000
    public_full_text: bool = False
    cors_origins: str = ''
    dedup_threshold: float = 0.80
    local_auto_process: bool = False
    local_process_limit: int = Field(default=200, ge=1, le=500)
    translation_enabled: bool = False
    translation_limit: int = Field(default=40, ge=1, le=500)
    translation_budget_seconds: float = Field(default=35, ge=1, le=120)

    @field_validator('database_url')
    @classmethod
    def database_dsn(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator('environment')
    @classmethod
    def normalized_environment(cls, value: str) -> str:
        return value.strip().lower()

    @property
    def production(self) -> bool:
        return self.environment == 'production'

    @model_validator(mode='after')
    def require_durable_production_database(self):
        if self.production and make_url(self.database_url).get_backend_name() != 'mysql':
            raise RuntimeError('Production requires the project-managed MySQL database; SQLite is development/demo only')
        return self

    def feeds(self) -> list[FeedConfig]:
        path = Path(self.feeds_file)
        if not path.is_absolute():
            path = ROOT / path
        return [FeedConfig.model_validate(item) for item in json.loads(path.read_text())]


@lru_cache
def get_settings() -> Settings:
    return Settings()
