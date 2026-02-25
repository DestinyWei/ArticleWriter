"""Search utilities for X content with provider fallback."""

from __future__ import annotations

import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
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


def build_last_7_days_payload(topic: str) -> dict[str, str]:
    now = datetime.now(UTC)
    start = (now - timedelta(days=7)).date().isoformat()
    end = now.date().isoformat()
    return {"topic": topic, "start_date": start, "end_date": end}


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
        return {"provider": "tavily", "query": query, "results": result.get("results", [])}

    def search_last_7_days(self, topic: str) -> dict[str, Any]:
        payload = build_last_7_days_payload(topic)
        return self.chain.invoke(payload)


class SerperXSearch:
    """Searches x.com posts via Serper Google Search API."""

    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self.chain = RunnableLambda(self._search)

    def _search(self, payload: dict[str, Any]) -> dict[str, Any]:
        topic = payload["topic"]
        start_date = payload["start_date"]
        end_date = payload["end_date"]
        query = (
            f"site:x.com ({topic}) (viral OR trending OR highest engagement) "
            f"after:{start_date} before:{end_date}"
        )

        response = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
            json={"q": query, "num": 20},
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()

        organic = data.get("organic", [])
        normalized: list[dict[str, Any]] = []
        for row in organic:
            normalized.append(
                {
                    "url": row.get("link", ""),
                    "title": row.get("title", ""),
                    "content": row.get("snippet", ""),
                    "published_date": row.get("date"),
                    "score": 0.0,
                }
            )
        return {"provider": "serper", "query": query, "results": normalized}

    def search_last_7_days(self, topic: str) -> dict[str, Any]:
        payload = build_last_7_days_payload(topic)
        return self.chain.invoke(payload)


class XSearchWithFallback:
    """Primary Tavily search with automatic fallback to Serper."""

    def __init__(
        self,
        tavily_api_key: str = "",
        serper_api_key: str = "",
        tavily_retries: int = 2,
        serper_retries: int = 1,
        retry_delay_seconds: float = 1.0,
    ) -> None:
        self.tavily = TavilyXSearch(tavily_api_key) if tavily_api_key else None
        self.serper = SerperXSearch(serper_api_key) if serper_api_key else None
        self.tavily_retries = max(0, tavily_retries)
        self.serper_retries = max(0, serper_retries)
        self.retry_delay_seconds = max(0.0, retry_delay_seconds)

    def _search_with_retries(self, provider: str, topic: str) -> dict[str, Any]:
        if provider == "tavily":
            client = self.tavily
            retries = self.tavily_retries
        else:
            client = self.serper
            retries = self.serper_retries

        if not client:
            raise RuntimeError(f"{provider} client is not configured")

        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                return client.search_last_7_days(topic)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if attempt < retries:
                    time.sleep(self.retry_delay_seconds)
        raise RuntimeError(f"{provider} failed after {retries + 1} attempts: {last_exc}")

    def search_last_7_days(self, topic: str) -> dict[str, Any]:
        if not self.tavily and not self.serper:
            raise ValueError("No search provider configured. Set TAVILY_API_KEY or SERPER_API_KEY.")

        errors: list[str] = []
        if self.tavily:
            try:
                result = self._search_with_retries("tavily", topic)
                result["fallback_used"] = False
                return result
            except Exception as exc:  # noqa: BLE001
                errors.append(f"tavily failed: {exc}")

        if self.serper:
            try:
                result = self._search_with_retries("serper", topic)
                result["fallback_used"] = bool(self.tavily)
                return result
            except Exception as exc:  # noqa: BLE001
                errors.append(f"serper failed: {exc}")

        raise RuntimeError("; ".join(errors))
