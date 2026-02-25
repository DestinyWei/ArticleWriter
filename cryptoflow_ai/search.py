"""Search utilities backed by Tavily."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

from langchain_core.runnables import RunnableLambda
from tavily import TavilyClient


_COUNT_PATTERN = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[KMBkmb]?)\s*(?P<label>likes?|reposts?|retweets?|replies?)",
    re.IGNORECASE,
)
_HANDLE_PATTERN = re.compile(r"@([A-Za-z0-9_]{1,15})")


def _normalize_count(value: str, unit: str) -> int:
    factor = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
    return int(float(value) * factor.get(unit.lower(), 1))


def extract_engagement(text: str) -> tuple[int, int, int]:
    likes = reposts = replies = 0
    for m in _COUNT_PATTERN.finditer(text or ""):
        count = _normalize_count(m.group("value"), m.group("unit"))
        label = m.group("label").lower()
        if "like" in label:
            likes = max(likes, count)
        elif "repost" in label or "retweet" in label:
            reposts = max(reposts, count)
        elif "repl" in label:
            replies = max(replies, count)
    return likes, reposts, replies


def extract_handle(title: str, content: str) -> str | None:
    joined = f"{title} {content}"
    match = _HANDLE_PATTERN.search(joined)
    return f"@{match.group(1)}" if match else None


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return None


class TavilyXSearch:
    """Searches x.com posts using Tavily via a LangChain Runnable."""

    def __init__(self, api_key: str) -> None:
        self.client = TavilyClient(api_key=api_key)
        self.chain = RunnableLambda(self._search)

    def _search(self, payload: dict[str, Any]) -> dict[str, Any]:
        topic = payload["topic"]
        start_date = payload["start_date"]
        end_date = payload["end_date"]

        query = (
            f"site:x.com ({topic}) (viral OR trending OR highest engagement) "
            f"after:{start_date} before:{end_date}"
        )

        result = self.client.search(
            query=query,
            topic="news",
            search_depth="advanced",
            max_results=20,
            include_answer=False,
            include_raw_content=False,
        )
        result["query"] = query
        return result

    def search_last_7_days(self, topic: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        start = (now - timedelta(days=7)).date().isoformat()
        end = now.date().isoformat()
        return self.chain.invoke({"topic": topic, "start_date": start, "end_date": end})
