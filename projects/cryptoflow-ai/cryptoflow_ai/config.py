"""Configuration utilities for CryptoFlow AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"Invalid {name}: {value}. Expected integer.") from exc


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name, "").strip()
    if not value:
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"Invalid {name}: {value}. Expected float.") from exc


@dataclass
class Settings:
    tavily_api_key: str = ""
    serper_api_key: str = ""
    tavily_retries: int = 2
    serper_retries: int = 1
    retry_delay_seconds: float = 1.0
    viral_min_heat_score: float = 150.0
    viral_min_final_score: float = 0.3
    viral_min_deep_engagement: int = 8
    viral_max_age_hours: float = 168.0
    data_dir: Path = Path("data")

    @classmethod
    def from_env(cls) -> "Settings":
        tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
        serper_api_key = os.getenv("SERPER_API_KEY", "").strip()
        if not tavily_api_key and not serper_api_key:
            raise ValueError("Missing API key. Please configure TAVILY_API_KEY or SERPER_API_KEY.")
        return cls(
            tavily_api_key=tavily_api_key,
            serper_api_key=serper_api_key,
            tavily_retries=_env_int("TAVILY_RETRIES", 2),
            serper_retries=_env_int("SERPER_RETRIES", 1),
            retry_delay_seconds=_env_float("RETRY_DELAY_SECONDS", 1.0),
            viral_min_heat_score=_env_float("VIRAL_MIN_HEAT_SCORE", 150.0),
            viral_min_final_score=_env_float("VIRAL_MIN_FINAL_SCORE", 0.3),
            viral_min_deep_engagement=_env_int("VIRAL_MIN_DEEP_ENGAGEMENT", 8),
            viral_max_age_hours=_env_float("VIRAL_MAX_AGE_HOURS", 168.0),
        )
