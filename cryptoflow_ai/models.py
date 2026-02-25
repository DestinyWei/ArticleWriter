"""Data models used by CryptoFlow AI."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RankedPost(BaseModel):
    rank: int
    url: str
    title: str
    content: str
    published_date: str | None = None
    author_handle: str | None = None
    likes: int = 0
    reposts: int = 0
    replies: int = 0
    engagement_score: float = 0.0
    source_score: float = 0.0


class SearchReport(BaseModel):
    topic: str
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    start_date: str
    end_date: str
    search_provider: str
    fallback_used: bool = False
    total_candidates: int
    top_posts: list[RankedPost]
    raw_results: list[dict[str, Any]]
