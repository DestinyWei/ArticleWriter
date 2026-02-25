"""Configuration utilities for CryptoFlow AI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()


@dataclass(slots=True)
class Settings:
    tavily_api_key: str = ""
    serper_api_key: str = ""
    data_dir: Path = Path("data")

    @classmethod
    def from_env(cls) -> "Settings":
        tavily_api_key = os.getenv("TAVILY_API_KEY", "").strip()
        serper_api_key = os.getenv("SERPER_API_KEY", "").strip()
        if not tavily_api_key and not serper_api_key:
            raise ValueError("Missing API key. Please configure TAVILY_API_KEY or SERPER_API_KEY.")
        return cls(tavily_api_key=tavily_api_key, serper_api_key=serper_api_key)
