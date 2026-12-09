"""Settings from environment variables, so the same image runs locally, in CI and in production."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    ch_api_key: str
    demo_mode: bool          # serve built-in fictional companies; no API keys needed
    llm_provider: str        # "anthropic", "openai" or "" for the template writer
    llm_model: str
    daily_llm_cap: int       # protects a public demo from running up an LLM bill
    price_in_per_mtok: float   # USD per million input tokens, for the cost log; set to your model's price
    price_out_per_mtok: float  # USD per million output tokens
    cache_ttl_s: int
    db_path: str


def get_settings() -> Settings:
    key = os.getenv("CH_API_KEY", "")
    return Settings(
        ch_api_key=key,
        demo_mode=os.getenv("DEMO_MODE", "").lower() in {"1", "true", "yes"} or not key,
        llm_provider=os.getenv("LLM_PROVIDER", "").lower(),
        llm_model=os.getenv("LLM_MODEL", ""),
        daily_llm_cap=int(os.getenv("DAILY_LLM_CAP", "50")),
        price_in_per_mtok=float(os.getenv("PRICE_IN_PER_MTOK", "3.0")),
        price_out_per_mtok=float(os.getenv("PRICE_OUT_PER_MTOK", "15.0")),
        cache_ttl_s=int(os.getenv("CACHE_TTL_S", "3600")),
        db_path=os.getenv("USAGE_DB", "usage.sqlite"),
    )
