"""Shared objects for one server process."""
from __future__ import annotations

from dataclasses import dataclass, field

from fastapi import HTTPException, Request

from .ai.client import AIClient
from .config import Settings
from .hub import Hub
from .metrics import SlidingWindowLimiter


@dataclass
class AppContext:
    settings: Settings
    pool: object
    hub: Hub
    ai: AIClient
    runners: dict = field(default_factory=dict)
    # Brief: 5 chat messages per 10 seconds per fan. Ask: 6 questions per 30 s.
    chat_limiter: SlidingWindowLimiter = field(default_factory=lambda: SlidingWindowLimiter(5, 10))
    ask_limiter: SlidingWindowLimiter = field(default_factory=lambda: SlidingWindowLimiter(6, 30))
    telemetry_limiter: SlidingWindowLimiter = field(default_factory=lambda: SlidingWindowLimiter(30, 60))


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def runner_or_404(ctx: AppContext, match_id: str):
    r = ctx.runners.get(match_id)
    if r is None:
        raise HTTPException(status_code=404, detail=f"No match with id '{match_id}'")
    return r
