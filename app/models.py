"""SQLAlchemy models for news articles and their attributable source URLs.

All database timestamps are naive UTC for portable SQLite comparisons. API
schemas attach UTC timezone information when these timestamps are serialized.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, JSON, String, Text, event
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship

UTC_DATETIME = DateTime(timezone=False).with_variant(mysql.DATETIME(fsp=6), 'mysql')

def utcnow() -> datetime:
    """Return the current UTC time without timezone information for storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    """Declarative base shared by backend database models."""


class News(Base):
    """A fetched article, its processing state, and optional structured analysis."""

    __tablename__ = "news"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processed')", name="ck_news_status"
        ),
        CheckConstraint(
            "primary_category IS NULL OR primary_category IN "
            "('Politics', 'Finance', 'Stock Market', 'Engineering', 'Current Affairs')",
            name="ck_news_primary_category",
        ),
        CheckConstraint(
            "importance_level IS NULL OR importance_level IN ('P0', 'P1', 'P2', 'P3')",
            name="ck_news_importance_level",
        ),
        CheckConstraint(
            "status != 'processed' OR "
            "(primary_category IS NOT NULL AND importance_level IS NOT NULL)",
            name="ck_news_processed_fields",
        ),
        CheckConstraint(
            "content_origin IN ('article', 'rss')", name="ck_news_content_origin"
        ),
        Index("ix_news_status_fetched_id", "status", "fetched_at", "id"),
        Index("ix_news_status_id", "status", "id"),
        {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"},
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    url: Mapped[str] = mapped_column(String(768), nullable=False, unique=True)
    media_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text().with_variant(mysql.LONGTEXT(), 'mysql'), nullable=False)
    content_origin: Mapped[str] = mapped_column(
        String(16), nullable=False, default="article"
    )
    published_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    fetched_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, default=utcnow, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, default=utcnow, onupdate=utcnow
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    primary_category: Mapped[str | None] = mapped_column(String(32))
    sub_tags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    entities: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    summary_bullets: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    importance_level: Mapped[str | None] = mapped_column(String(2))
    market_sentiment: Mapped[str | None] = mapped_column(String(8))
    related_tickers: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)
    processed_by: Mapped[str | None] = mapped_column(String(64))

    related_sources: Mapped[list[RelatedSource]] = relationship(
        back_populates="news",
        lazy="selectin",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="(RelatedSource.discovered_at, RelatedSource.id)",
    )


class RelatedSource(Base):
    """An original or additional source supporting a news article."""

    __tablename__ = "related_sources"
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_bin"}

    id: Mapped[int] = mapped_column(primary_key=True)
    news_id: Mapped[int] = mapped_column(
        ForeignKey("news.id", ondelete="CASCADE"), nullable=False, index=True
    )
    url: Mapped[str] = mapped_column(String(768), nullable=False, unique=True)
    media_name: Mapped[str] = mapped_column(String(255), nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, nullable=False, default=utcnow
    )

    news: Mapped[News] = relationship(back_populates="related_sources")


@event.listens_for(Session, "before_flush")
def _include_original_source(
    session: Session, flush_context: object, instances: object
) -> None:
    """Preserve each new article's original URL alongside any additional sources.

    Run at flush time so callers may supply the original source themselves
    without creating a duplicate of its globally unique URL. Core/bulk inserts
    bypass ORM hooks and must supply their original source explicitly.
    """
    for article in list(session.new):
        if not isinstance(article, News) or not article.url:
            continue
        if any(source.url == article.url for source in article.related_sources):
            continue
        article.related_sources.append(
            RelatedSource(
                url=article.url,
                media_name=article.media_name,
                discovered_at=article.fetched_at or utcnow(),
            )
        )
