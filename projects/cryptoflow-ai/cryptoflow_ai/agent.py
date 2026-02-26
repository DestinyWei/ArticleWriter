"""CryptoFlow AI agent orchestration."""

from __future__ import annotations

import json
import math
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Union

from .config import Settings
from .models import RankedPost, SearchReport
from .search import (
    XSearchWithFallback,
    detect_identity_signals,
    extract_engagement,
    extract_handle,
    parse_date,
)


_TICKER_PATTERN = re.compile(r"\$[A-Z]{2,10}")
_TOPIC_TOKEN_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{3,}")
_THEME_TERMS = {
    "restaking",
    "l2",
    "layer2",
    "airdrop",
    "etf",
    "defi",
    "rwa",
    "ai",
    "agent",
    "meme",
    "staking",
    "unlock",
    "tokenomics",
    "governance",
    "yield",
    "adoption",
    "regulation",
}
_STATUS_URL_PATTERN = re.compile(r"/status/\d+")
_CONFLICT_RULES = [
    (("bull", "upside", "breakout", "rally"), ("bear", "downside", "selloff", "dump"), "多空分歧：上涨预期 vs 回撤风险"),
    (("adoption", "growth", "usage", "volume"), ("valuation", "overpriced", "bubble"), "增长叙事 vs 估值泡沫"),
    (("decentralized", "permissionless"), ("centralized", "governance risk", "control"), "去中心化愿景 vs 治理集中化"),
    (("yield", "apr", "reward"), ("risk", "hack", "liquidation", "exploit"), "高收益回报 vs 风险敞口"),
    (("unlock", "emission", "inflation"), ("scarcity", "supply shock", "burn"), "增发抛压 vs 稀缺性逻辑"),
    (("payment", "settlement", "throughput"), ("fee", "latency", "failed tx"), "支付效率提升 vs 费用/延迟成本"),
    (("compliance", "licensed", "approved"), ("regulation", "ban", "lawsuit"), "合规推进 vs 监管不确定性"),
    (("roadmap", "upgrade", "shipping"), ("delay", "postpone", "unfinished"), "路线图兑现 vs 交付延迟"),
    (("institutional", "etf", "fund inflow"), ("retail", "speculation", "leverage"), "机构资金逻辑 vs 散户情绪驱动"),
    (("security", "audit"), ("exploit", "incident", "breach"), "安全审计背书 vs 实际攻击事件"),
]


class CryptoFlowAgent:
    """Agent for discovering trending X discussions in the last 7 days."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or Settings.from_env()
        self.searcher = XSearchWithFallback(
            tavily_api_key=self.settings.tavily_api_key,
            serper_api_key=self.settings.serper_api_key,
            tavily_retries=self.settings.tavily_retries,
            serper_retries=self.settings.serper_retries,
            retry_delay_seconds=self.settings.retry_delay_seconds,
        )

    @staticmethod
    def _score(likes: int, reposts: int, quotes: int, replies: int) -> float:
        return likes * 1.0 + reposts * 2.0 + quotes * 5.0 + replies * 3.0

    @staticmethod
    def _final_score(heat_score: float, hours_passed: float, identity_boost: bool) -> float:
        decayed = heat_score / pow(hours_passed + 2.0, 1.5)
        return decayed * 1.5 if identity_boost else decayed

    @staticmethod
    def _normalize_100(raw_score: float, max_score: float) -> float:
        if raw_score <= 0 or max_score <= 0:
            return 0.0
        # Log scaling preserves rank while preventing most items from saturating at 100.
        return min(100.0, max(0.0, 100.0 * (math.log1p(raw_score) / math.log1p(max_score))))

    def _is_viral(self, post: RankedPost) -> bool:
        deep_engagement = post.quotes + post.replies
        return (
            post.raw_heat_score >= self.settings.viral_min_heat_score
            and post.raw_final_score >= self.settings.viral_min_final_score
            and post.hours_passed <= self.settings.viral_max_age_hours
            and (deep_engagement >= self.settings.viral_min_deep_engagement or post.identity_boost_applied)
        )

    @staticmethod
    def _post_text(item: dict[str, Any]) -> str:
        parts = [
            str(item.get(key, "") or "")
            for key in ("title", "content", "raw_content", "snippet", "description")
        ]
        metric_aliases = {
            "likes": ("likes", "like_count", "favorite_count"),
            "reposts": ("reposts", "retweets", "retweet_count", "repost_count"),
            "quotes": ("quotes", "quote_count"),
            "replies": ("replies", "comments", "reply_count", "comment_count"),
        }
        for metric, aliases in metric_aliases.items():
            for alias in aliases:
                value = item.get(alias)
                if value not in (None, ""):
                    parts.append(f"{value} {metric}")
                    break
        return "\n".join(parts)

    @staticmethod
    def _parse_metric_value(value: Any) -> int:
        if value is None:
            return 0
        text = str(value).strip()
        match = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*([KMBkmb]?)", text)
        if not match:
            return 0
        number = float(match.group(1).replace(",", ""))
        unit = match.group(2).lower()
        factor = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
        return int(number * factor.get(unit, 1))

    def _extract_metrics_from_item(self, item: dict[str, Any]) -> tuple[int, int, int, int]:
        # Provider-side generic fields are noisy for X web snippets and can introduce huge false positives.
        # Keep this disabled by default; rely on text-grounded extraction only.
        _ = item
        return 0, 0, 0, 0

    @staticmethod
    def _is_status_url(url: str) -> bool:
        return bool(_STATUS_URL_PATTERN.search(url or ""))

    @staticmethod
    def _is_anomalous_reply_only(likes: int, reposts: int, quotes: int, replies: int) -> bool:
        return likes == 0 and reposts == 0 and quotes == 0 and replies >= 1_000

    @staticmethod
    def _is_anomalous_quote(likes: int, reposts: int, quotes: int, replies: int, is_status_url: bool) -> bool:
        if quotes <= 0:
            return False
        if likes == 0 and reposts == 0 and replies == 0 and quotes >= 300:
            return True
        # For non-status pages, quote-like snippets are frequently cross-card noise.
        if not is_status_url and quotes > max(100, (likes + reposts + replies) * 3):
            return True
        return False

    @staticmethod
    def _interaction_confidence(
        likes: int,
        reposts: int,
        quotes: int,
        replies: int,
        is_status_url: bool,
        used_inferred_views: bool,
    ) -> str:
        non_zero_metrics = sum(1 for v in (likes, reposts, quotes, replies) if v > 0)
        if not is_status_url:
            return "低"
        if non_zero_metrics >= 3 and not used_inferred_views:
            return "高"
        if non_zero_metrics >= 2:
            return "中"
        if non_zero_metrics == 1 and max(likes, reposts, quotes, replies) <= 500:
            return "中"
        return "低"

    @staticmethod
    def _url_key(url: str) -> str:
        return url.strip().split("?")[0]

    @staticmethod
    def _extract_tags(text: str, topic: str) -> set[str]:
        tags: set[str] = set()
        tags.update(_TICKER_PATTERN.findall(text))
        lower_text = text.lower()

        for term in _THEME_TERMS:
            if re.search(rf"\b{re.escape(term)}\b", lower_text):
                tags.add(term.upper())

        for token in _TOPIC_TOKEN_PATTERN.findall(topic):
            token_lower = token.lower()
            if token_lower in lower_text:
                tags.add(token.upper())

        if not tags:
            tags.add(topic.strip().upper() or "GENERAL")
        return tags

    @staticmethod
    def _infer_conflict(summary_text: str) -> str:
        text = summary_text.lower()
        hits: list[tuple[int, int, str]] = []
        for positive_terms, negative_terms, message in _CONFLICT_RULES:
            pos_hits = sum(1 for term in positive_terms if term in text)
            neg_hits = sum(1 for term in negative_terms if term in text)
            if pos_hits > 0 and neg_hits > 0:
                hits.append((pos_hits + neg_hits, min(pos_hits, neg_hits), message))

        if hits:
            hits.sort(key=lambda row: (row[0], row[1]), reverse=True)
            top_messages: list[str] = []
            for _, _, message in hits:
                if message in top_messages:
                    continue
                top_messages.append(message)
                if len(top_messages) == 2:
                    break
            return "；".join(top_messages)

        opportunity_terms = ("adoption", "growth", "payment", "upgrade", "institutional", "yield")
        risk_terms = ("risk", "regulation", "fee", "delay", "hack", "selloff")
        opportunity_hit = next((term for term in opportunity_terms if term in text), "")
        risk_hit = next((term for term in risk_terms if term in text), "")
        if opportunity_hit and risk_hit:
            return f"争议焦点：{opportunity_hit} 利好 vs {risk_hit} 风险"
        if opportunity_hit:
            return f"争议焦点：{opportunity_hit} 叙事能否持续兑现"
        if risk_hit:
            return f"争议焦点：{risk_hit} 是否被市场过度定价"
        return "争议焦点：叙事可持续性与真实需求强弱"

    def _assign_trending_narratives(self, posts: list[RankedPost], topic: str) -> None:
        post_tags: list[set[str]] = []
        tag_counts: dict[str, int] = defaultdict(int)
        tag_scores: dict[str, float] = defaultdict(float)

        for post in posts:
            tags = self._extract_tags(f"{post.title}\n{post.content}", topic)
            post_tags.append(tags)
            for tag in tags:
                tag_counts[tag] += 1
                tag_scores[tag] += post.raw_final_score

        for idx, post in enumerate(posts):
            tags = post_tags[idx]
            if not tags:
                post.trending_narrative = f"{topic.upper()} / GENERAL"
                continue

            candidates = [t for t in tags if tag_counts[t] >= 2]
            primary_pool = candidates or list(tags)
            primary = max(primary_pool, key=lambda t: (tag_scores[t], tag_counts[t], t))

            secondary_pool = [t for t in tags if t != primary]
            if secondary_pool:
                # Use a more specific label as secondary tag to reduce identical narratives across posts.
                secondary = max(secondary_pool, key=lambda t: (-tag_counts[t], tag_scores[t], t))
            else:
                secondary = topic.strip().upper() or "GENERAL"
            post.trending_narrative = f"{primary} / {secondary}"

    def _rank(self, raw_results: list[dict[str, Any]], topic: str) -> list[RankedPost]:
        now = datetime.now(timezone.utc)
        window_start = now - timedelta(days=7)

        dedup: dict[str, RankedPost] = {}
        for item in raw_results:
            url = item.get("url", "")
            if "x.com" not in url and "twitter.com" not in url:
                continue
            is_status_url = self._is_status_url(url)
            if not is_status_url:
                continue

            title = item.get("title", "")
            content = item.get("content", "")
            full_text = self._post_text(item)
            published = parse_date(item.get("published_date"))
            if published and published < window_start:
                continue

            strict_likes, strict_reposts, strict_quotes, strict_replies = extract_engagement(
                full_text,
                allow_unlabeled_views=False,
            )
            inferred_likes, inferred_reposts, inferred_quotes, inferred_replies = extract_engagement(
                full_text,
                allow_unlabeled_views=is_status_url,
            )
            field_likes, field_reposts, field_quotes, field_replies = self._extract_metrics_from_item(item)
            likes = max(strict_likes, inferred_likes, field_likes)
            reposts = max(strict_reposts, inferred_reposts, field_reposts)
            quotes = max(strict_quotes, inferred_quotes, field_quotes)
            replies = max(strict_replies, inferred_replies, field_replies)

            if self._is_anomalous_reply_only(likes, reposts, quotes, replies):
                # Fallback to stricter signals when only replies is abnormally large.
                likes = max(strict_likes, field_likes)
                reposts = max(strict_reposts, field_reposts)
                quotes = max(strict_quotes, field_quotes)
                replies = max(strict_replies, field_replies)

            if self._is_anomalous_quote(likes, reposts, quotes, replies, is_status_url):
                # Drop suspicious quote spikes and keep strictly-evidenced signals.
                quotes = max(0, strict_quotes)
            used_inferred_views = (
                inferred_likes > strict_likes
                or inferred_reposts > strict_reposts
                or inferred_replies > strict_replies
            )
            has_big_reposter, blue_check_count = detect_identity_signals(full_text)
            identity_boost = has_big_reposter or blue_check_count > 5
            hours_passed = 72.0
            if published:
                hours_passed = max(0.0, (now - published).total_seconds() / 3600.0)

            raw_heat_score = self._score(likes, reposts, quotes, replies)
            raw_final_score = self._final_score(raw_heat_score, hours_passed, identity_boost)
            source_score = float(item.get("score", 0.0) or 0.0)

            post = RankedPost(
                rank=0,
                url=url,
                title=title,
                content=content,
                published_date=item.get("published_date"),
                author_handle=extract_handle(title, full_text),
                likes=likes,
                reposts=reposts,
                quotes=quotes,
                replies=replies,
                interaction_confidence=self._interaction_confidence(
                    likes,
                    reposts,
                    quotes,
                    replies,
                    is_status_url,
                    used_inferred_views,
                ),
                raw_heat_score=raw_heat_score,
                raw_final_score=raw_final_score,
                heat_score=0.0,
                final_score=0.0,
                hours_passed=hours_passed,
                identity_boost_applied=identity_boost,
                big_reposter_signal=has_big_reposter,
                blue_check_count_estimate=blue_check_count,
                core_conflict_point=self._infer_conflict(full_text),
                engagement_score=raw_final_score,
                source_score=source_score,
            )
            key = self._url_key(url)
            existing = dedup.get(key)
            if existing is None or post.raw_final_score > existing.raw_final_score:
                dedup[key] = post

        all_candidates = list(dedup.values())
        if not all_candidates:
            return []

        max_raw_heat = max(p.raw_heat_score for p in all_candidates)
        max_raw_final = max(p.raw_final_score for p in all_candidates)
        for post in all_candidates:
            post.heat_score = self._normalize_100(post.raw_heat_score, max_raw_heat)
            post.final_score = self._normalize_100(post.raw_final_score, max_raw_final)

        ranked = [post for post in all_candidates if self._is_viral(post)]
        if not ranked:
            return []

        self._assign_trending_narratives(ranked, topic=topic)
        ranked.sort(key=lambda x: x.raw_final_score, reverse=True)

        diversified: list[RankedPost] = []
        narrative_counts: dict[str, int] = defaultdict(int)
        for post in ranked:
            if narrative_counts[post.trending_narrative] >= 3:
                continue
            diversified.append(post)
            narrative_counts[post.trending_narrative] += 1
            if len(diversified) == 10:
                break

        if len(diversified) < 10:
            for post in ranked:
                if post in diversified:
                    continue
                diversified.append(post)
                if len(diversified) == 10:
                    break

        for idx, post in enumerate(diversified, start=1):
            post.rank = idx
        return diversified

    def run(self, topic: str) -> SearchReport:
        raw = self.searcher.search_last_7_days(topic)
        results = raw.get("results", [])
        top_posts = self._rank(results, topic)

        end_date = datetime.now(timezone.utc).date()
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

    def save_report(
        self,
        report: SearchReport,
        output_path: Optional[Union[str, Path]] = None,
    ) -> Path:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        if output_path is None:
            stamp = report.generated_at.strftime("%Y%m%d_%H%M%S")
            output_path = self.settings.data_dir / f"cryptoflow_{report.topic}_{stamp}.json"

        path = Path(output_path)
        save_payload = report.model_dump(mode="json")
        save_payload.pop("raw_results", None)
        path.write_text(json.dumps(save_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path
