"""Search utilities for X content with provider fallback."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import requests
from langchain_core.runnables import RunnableLambda
from tavily import TavilyClient


_COUNT_PATTERN = re.compile(
    r"(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[KMBkmb]?)\s*"
    r"(?P<label>"
    r"likes?|赞|点赞|reposts?|retweets?|转推|转发|"
    r"quote tweets?|quoted tweets?|引用|"
    r"replies?|comments?|评论|回复"
    r")",
    re.IGNORECASE,
)
_EMOJI_COUNT_PATTERN = re.compile(
    r"(?:(?P<label1>❤️|❤|♥|🔁|🔄|🗨️|💬)\s*(?P<value1>\d[\d,]*(?:\.\d+)?)(?P<unit1>[KMBkmb]?)|"
    r"(?P<value2>\d[\d,]*(?:\.\d+)?)(?P<unit2>[KMBkmb]?)\s*(?P<label2>❤️|❤|♥|🔁|🔄|🗨️|💬))"
)
_HANDLE_PATTERN = re.compile(r"@([A-Za-z0-9_]{1,15})")
_FOLLOWER_PATTERN = re.compile(
    r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>[KMBkmb]?)\s*\+?\s*followers?",
    re.IGNORECASE,
)
_REPOST_CONTEXT_PATTERN = re.compile(r"(repost|retweet|retweeted|shared by|boosted by)", re.IGNORECASE)
_BLUECHECK_PATTERN = re.compile(r"(blue check|blue badge|verified)", re.IGNORECASE)
_RELATIVE_DATE_PATTERN = re.compile(
    r"(?P<value>\d+)\s*(?P<unit>min|mins|minute|minutes|hour|hours|hr|hrs|day|days|week|weeks)\s+ago",
    re.IGNORECASE,
)
_VIEWS_PATTERN = re.compile(r"(?P<views>\d[\d,]*(?:\.\d+)?[KMBkmb]?)\s+Views", re.IGNORECASE)
_STANDALONE_COUNT_PATTERN = re.compile(r"^\s*(\d[\d,]*(?:\.\d+)?[KMBkmb]?)\s*$", re.MULTILINE)


def _normalize_count(value: str, unit: str) -> int:
    factor = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
    return int(float(value.replace(",", "")) * factor.get(unit.lower(), 1))


def _parse_compact_count(token: str) -> int:
    match = re.match(r"^\s*(\d[\d,]*(?:\.\d+)?)([KMBkmb]?)\s*$", token or "")
    if not match:
        return 0
    return _normalize_count(match.group(1), match.group(2))


def extract_engagement(text: str, allow_unlabeled_views: bool = True) -> tuple[int, int, int, int]:
    likes = reposts = quotes = replies = 0
    source = text or ""
    for m in _COUNT_PATTERN.finditer(source):
        count = _normalize_count(m.group("value"), m.group("unit"))
        unit = (m.group("unit") or "").lower()
        label = m.group("label").lower()
        if "like" in label or "赞" in label:
            likes = max(likes, count)
        elif "repost" in label or "retweet" in label or "转推" in label or "转发" in label:
            reposts = max(reposts, count)
        elif "quote" in label or "引用" in label:
            # Prevent year-like tokens (e.g. 2026) near "Quote" headings from polluting quote count.
            if unit == "" and 1900 <= count <= 2100:
                continue
            quotes = max(quotes, count)
        elif "repl" in label or "回复" in label:
            replies = max(replies, count)
        elif "comment" in label or "评论" in label:
            replies = max(replies, count)

    for m in _EMOJI_COUNT_PATTERN.finditer(source):
        label = (m.group("label1") or m.group("label2") or "").strip()
        value = m.group("value1") or m.group("value2") or "0"
        unit = m.group("unit1") or m.group("unit2") or ""
        count = _normalize_count(value, unit)
        if label in {"❤️", "❤", "♥"}:
            likes = max(likes, count)
        elif label in {"🔁", "🔄"}:
            reposts = max(reposts, count)
        elif label in {"🗨️", "💬"}:
            replies = max(replies, count)

    # X raw pages often expose unlabeled metric lines right after "Views".
    # Typical order: replies, reposts, likes, bookmarks.
    # Restrict this heuristic to single-post context to avoid cross-card pollution.
    is_single_post_context = (
        "Conversation" in source
        and "Read " in source
        and "replies" in source.lower()
        and source.count("Views") <= 2
    )
    if allow_unlabeled_views and is_single_post_context:
        for vm in _VIEWS_PATTERN.finditer(source):
            window = source[vm.end() : vm.end() + 240]
            counts = [_parse_compact_count(token) for token in _STANDALONE_COUNT_PATTERN.findall(window)]
            counts = [num for num in counts if num > 0]
            if len(counts) >= 3:
                replies = max(replies, counts[0])
                reposts = max(reposts, counts[1])
                likes = max(likes, counts[2])
    return likes, reposts, quotes, replies


def extract_handle(title: str, content: str) -> Optional[str]:
    joined = f"{title} {content}"
    match = _HANDLE_PATTERN.search(joined)
    return f"@{match.group(1)}" if match else None


def detect_identity_signals(text: str) -> tuple[bool, int]:
    max_followers = 0
    for m in _FOLLOWER_PATTERN.finditer(text or ""):
        max_followers = max(max_followers, _normalize_count(m.group("value"), m.group("unit")))
    has_big_reposter = bool(_REPOST_CONTEXT_PATTERN.search(text or "")) and max_followers >= 50_000
    blue_check_count = len(_BLUECHECK_PATTERN.findall(text or ""))
    return has_big_reposter, blue_check_count


def parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    relative_match = _RELATIVE_DATE_PATTERN.search(text)
    if not relative_match:
        return None
    value_num = int(relative_match.group("value"))
    unit = relative_match.group("unit").lower()
    now = datetime.now(timezone.utc)
    if unit.startswith("min"):
        return now - timedelta(minutes=value_num)
    if unit.startswith(("hour", "hr")):
        return now - timedelta(hours=value_num)
    if unit.startswith("day"):
        return now - timedelta(days=value_num)
    if unit.startswith("week"):
        return now - timedelta(weeks=value_num)
    return None


def build_last_7_days_payload(topic: str) -> dict[str, str]:
    now = datetime.now(timezone.utc)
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
            include_raw_content=True,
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

        last_exc: Optional[Exception] = None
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
