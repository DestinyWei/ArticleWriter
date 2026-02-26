"""Data models used by CryptoFlow AI."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class RankedPost(BaseModel):
    rank: int
    url: str
    title: str
    content: str
    published_date: Optional[str] = None
    author_handle: Optional[str] = None
    likes: int = 0
    reposts: int = 0
    quotes: int = 0
    replies: int = 0
    interaction_confidence: str = "低"
    raw_heat_score: float = 0.0
    raw_final_score: float = 0.0
    heat_score: float = 0.0
    final_score: float = 0.0
    hours_passed: float = 0.0
    identity_boost_applied: bool = False
    big_reposter_signal: bool = False
    blue_check_count_estimate: int = 0
    trending_narrative: str = ""
    core_conflict_point: str = ""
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
