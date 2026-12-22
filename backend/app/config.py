"""Settings, read once from the environment (and a local .env file in development)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str
    jwt_secret: str
    jwt_ttl_hours: int
    seed_admin_email: str
    seed_admin_password: str
    seed_fan_email: str
    seed_fan_password: str
    ball_interval_ms: int
    gemini_api_key: str
    gemini_decision_model: str
    gemini_text_model: str
    groq_api_key: str
    groq_model: str
    ai_text_daily_cap: int
    ai_decision_daily_cap: int
    redis_url: str
    keep_runs: int
    start_simulator: bool
    static_dir: Path


def load_settings() -> Settings:
    secret = os.environ.get("JWT_SECRET") or ""
    if not secret:
        # Dev convenience only: tokens die on restart. Production must set JWT_SECRET.
        secret = secrets.token_urlsafe(48)
    interval = _int("BALL_INTERVAL_MS", 2500)
    # The brief requires at least one ball every 3 seconds; never allow slower.
    interval = max(300, min(interval, 3000))
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "postgresql://localhost:5432/krikbuzz"),
        jwt_secret=secret,
        jwt_ttl_hours=_int("JWT_TTL_HOURS", 24 * 7),
        seed_admin_email=os.environ.get("SEED_ADMIN_EMAIL", "").strip().lower(),
        seed_admin_password=os.environ.get("SEED_ADMIN_PASSWORD", ""),
        seed_fan_email=os.environ.get("SEED_FAN_EMAIL", "").strip().lower(),
        seed_fan_password=os.environ.get("SEED_FAN_PASSWORD", ""),
        ball_interval_ms=interval,
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        gemini_decision_model=os.environ.get("GEMINI_DECISION_MODEL", "gemini-2.5-flash-lite"),
        gemini_text_model=os.environ.get("GEMINI_TEXT_MODEL", "gemini-2.5-flash-lite"),
        groq_api_key=os.environ.get("GROQ_API_KEY", ""),
        groq_model=os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b"),
        ai_text_daily_cap=_int("AI_TEXT_DAILY_CAP", 400),
        ai_decision_daily_cap=_int("AI_DECISION_DAILY_CAP", 5000),
        redis_url=os.environ.get("REDIS_URL", ""),
        keep_runs=max(1, _int("KEEP_RUNS", 3)),
        start_simulator=os.environ.get("START_SIMULATOR", "1") != "0",
        static_dir=Path(os.environ.get("STATIC_DIR", ROOT / "frontend" / "dist")),
    )


settings = load_settings()
