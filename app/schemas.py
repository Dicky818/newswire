"""Pydantic v2 API contracts for news retrieval and structured analysis.

Database datetimes are stored as naive UTC; response schemas expose them as
UTC-aware datetimes, producing an explicit UTC offset in JSON serialization.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal
from typing_extensions import Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


class Category(str, Enum):
    """Canonical English primary categories, matching database constraints."""

    US_STOCKS = "US Stocks"
    HK_STOCKS = "HK Stocks"
    MACRO_CB = "Central Banks & Macro"
    GEOPOLITICS = "Geopolitics"
    SEMIS_AI = "Semiconductors & AI"
    COMMODITIES = "Commodities"


FINANCIAL_CATEGORIES = (
    Category.US_STOCKS,
    Category.HK_STOCKS,
    Category.MACRO_CB,
    Category.COMMODITIES,
)
EQUITY_CATEGORIES = (
    Category.US_STOCKS,
    Category.HK_STOCKS,
)


class Importance(str, Enum):
    """Allowed editorial priority levels, with P0 the highest priority."""

    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class Sentiment(str, Enum):
    """Market impact labels used only for financial categories."""

    POSITIVE = "利好"
    NEGATIVE = "利空"
    NEUTRAL = "中性"


def _as_utc(value: datetime) -> datetime:
    """Interpret naive database values as UTC and normalize aware values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


UTCDatetime = Annotated[datetime, AfterValidator(_as_utc)]
_TICKER_PATTERN = re.compile(r"[A-Z0-9][A-Z0-9.^-]{0,19}")


class APIModel(BaseModel):
    """Base supporting validation directly from SQLAlchemy model attributes."""

    model_config = ConfigDict(from_attributes=True)


class AnalysisUpdate(APIModel):
    """A complete, validated analysis update for one news item."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    news_id: int
    primary_category: Category
    sub_tags: list[str] = Field(min_length=2, max_length=3)
    entities: list[str] = Field(max_length=30)
    summary_bullets: list[str] = Field(min_length=3, max_length=3)
    importance_level: Importance
    market_sentiment: Sentiment | None = None
    related_tickers: list[str] | None = None

    @field_validator("sub_tags", "entities", "summary_bullets")
    @classmethod
    def validate_unique_text(cls, values: list[str]) -> list[str]:
        """Trim list entries and reject blanks or duplicates after trimming."""
        cleaned = [value.strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("entries must be nonempty strings after trimming")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("entries must be unique after trimming")
        return cleaned

    @field_validator("related_tickers")
    @classmethod
    def validate_tickers(cls, values: list[str] | None) -> list[str] | None:
        """Trim symbols and enforce uppercase exchange-compatible ticker syntax."""
        if values is None:
            return None
        cleaned = [value.strip() for value in values]
        if any(_TICKER_PATTERN.fullmatch(value) is None for value in cleaned):
            raise ValueError(
                "tickers must match ^[A-Z0-9][A-Z0-9.^-]{0,19}$ "
                "(for example NVDA or 0700.HK)"
            )
        return cleaned

    @model_validator(mode="after")
    def validate_category_fields(self) -> Self:
        """Require financial sentiment and stock tickers only where applicable."""
        financial = self.primary_category in FINANCIAL_CATEGORIES
        if financial and self.market_sentiment is None:
            raise ValueError(
                "market_sentiment is required and nonnull for US Stocks, HK Stocks, "
                "Central Banks & Macro, and Commodities"
            )
        if not financial and self.market_sentiment is not None:
            raise ValueError("market_sentiment must be null for nonfinancial categories")
        if self.primary_category in EQUITY_CATEGORIES:
            if self.related_tickers is None:
                raise ValueError(
                    "related_tickers is required for US Stocks and HK Stocks; use [] if unknown"
                )
        elif self.related_tickers is not None:
            raise ValueError("related_tickers must be null outside US Stocks and HK Stocks")
        return self


class SourceOut(APIModel):
    """A source URL included in a news response, including the original source."""

    id: int
    url: str
    media_name: str
    discovered_at: UTCDatetime


class NewsOut(APIModel):
    """News metadata and structured analysis, deliberately excluding raw content."""

    id: int
    title: str
    url: str
    media_name: str
    content_origin: Literal["article", "rss"]
    published_at: UTCDatetime | None
    fetched_at: UTCDatetime
    updated_at: UTCDatetime
    status: Literal["pending", "processed"]
    primary_category: Category | None
    sub_tags: list[str]
    entities: list[str]
    summary_bullets: list[str]
    importance_level: Importance | None
    market_sentiment: Sentiment | None
    related_tickers: list[str] | None
    processed_by: str | None
    related_sources: list[SourceOut]


class NewsDetail(NewsOut):
    """A news detail response that also includes the full raw article content."""

    content: str


class PendingOut(APIModel):
    """Raw pending news suitable for analysis by an external caller."""

    id: int
    title: str
    url: str
    media_name: str
    content: str
    content_origin: Literal["article", "rss"]
    fetched_at: UTCDatetime
    published_at: UTCDatetime | None


class NewsPage(APIModel):
    """A page of content-free news responses and pagination metadata."""

    items: list[NewsOut]
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    limit: int = Field(ge=1)


class FetchRequest(APIModel):
    """Fetch limits and optional feed names; configured names are checked by callers."""

    max_per_feed: int = Field(default=5, ge=1, le=30)
    feed_names: list[str] | None = None


class BatchResult(APIModel):
    """The number and identifiers of successfully updated news items."""

    updated: int = Field(ge=0)
    news_ids: list[int]
