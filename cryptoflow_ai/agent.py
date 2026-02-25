"""CryptoFlow AI agent orchestration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from .config import Settings
from .models import RankedPost, SearchReport
from .search import XSearchWithFallback, extract_engagement, extract_handle, parse_date


class CryptoFlowAgent:
    """Agent for discovering trending X discussions in the last 7 days."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings.from_env()
        self.searcher = XSearchWithFallback(
            tavily_api_key=self.settings.tavily_api_key,
            serper_api_key=self.settings.serper_api_key,
            tavily_retries=self.settings.tavily_retries,
            serper_retries=self.settings.serper_retries,
            retry_delay_seconds=self.settings.retry_delay_seconds,
        )

    @staticmethod
    def _score(likes: int, reposts: int, replies: int, source_score: float) -> float:
        # Heuristic: reposts and replies are weighted more than likes for discussion density.
        return likes * 1.0 + reposts * 2.0 + replies * 1.5 + source_score * 100

    def _rank(self, raw_results: list[dict[str, Any]]) -> list[RankedPost]:
        now = datetime.now(UTC)
        window_start = now - timedelta(days=7)

        ranked: list[RankedPost] = []
        for item in raw_results:
            url = item.get("url", "")
            if "x.com" not in url and "twitter.com" not in url:
                continue

            title = item.get("title", "")
            content = item.get("content", "")
            published = parse_date(item.get("published_date"))
            if published and published < window_start:
                continue

            likes, reposts, replies = extract_engagement(f"{title}\n{content}")
            source_score = float(item.get("score", 0.0) or 0.0)
            engagement = self._score(likes, reposts, replies, source_score)

            ranked.append(
                RankedPost(
                    rank=0,
                    url=url,
                    title=title,
                    content=content,
                    published_date=item.get("published_date"),
                    author_handle=extract_handle(title, content),
                    likes=likes,
                    reposts=reposts,
                    replies=replies,
                    engagement_score=engagement,
                    source_score=source_score,
                )
            )

        ranked.sort(key=lambda x: x.engagement_score, reverse=True)
        for idx, post in enumerate(ranked, start=1):
            post.rank = idx
        return ranked[:10]

    def run(self, topic: str) -> SearchReport:
        raw = self.searcher.search_last_7_days(topic)
        results = raw.get("results", [])
        top_posts = self._rank(results)

        end_date = datetime.now(UTC).date()
        start_date = end_date - timedelta(days=7)

        report = SearchReport(
            topic=topic,
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            search_provider=str(raw.get("provider", "unknown")),
            fallback_used=bool(raw.get("fallback_used", False)),
            total_candidates=len(results),
            top_posts=top_posts,
            raw_results=results,
        )
        return report

    def save_report(self, report: SearchReport, output_path: str | Path | None = None) -> Path:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        if output_path is None:
            stamp = report.generated_at.strftime("%Y%m%d_%H%M%S")
            output_path = self.settings.data_dir / f"cryptoflow_{report.topic}_{stamp}.json"

        path = Path(output_path)
        path.write_text(report.model_dump_json(indent=2, ensure_ascii=False), encoding="utf-8")
        return path
