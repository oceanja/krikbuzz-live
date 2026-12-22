"""One small client for every AI call: Gemini first, Groq as backup.

Rules that keep the app safe when AI misbehaves:
  * every call asks for JSON and has a short timeout;
  * a daily cap per job (stored in Postgres, so restarts don't reset it);
  * a circuit breaker skips a provider for 60 s after 3 failures in a row;
  * callers always have a non-AI fallback, so None is a normal answer.
Only the message or question text is sent: never names, emails or user ids.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from datetime import datetime, timezone

import httpx

from ..config import settings

log = logging.getLogger("krikbuzz.ai")

# Which daily budget each job draws from.
BUDGET = {"commentary": "text", "summary": "text", "router": "decision", "moderation": "decision"}


class Blocked(Exception):
    """The provider refused the prompt itself on safety grounds."""


class _Breaker:
    def __init__(self) -> None:
        self.fails = 0
        self.open_until = 0.0

    def ok(self) -> bool:
        return time.monotonic() >= self.open_until

    def success(self) -> None:
        self.fails = 0

    def failure(self) -> None:
        self.fails += 1
        if self.fails >= 3:
            self.open_until = time.monotonic() + 60
            self.fails = 0


class AIClient:
    def __init__(self, pool=None) -> None:
        self.pool = pool
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(6.0, connect=3.0))
        self.breakers = {"gemini": _Breaker(), "groq": _Breaker()}
        self.stats: Counter = Counter()
        self._usage: dict[tuple[str, str], int] = {}
        self._day = ""

    @property
    def configured(self) -> bool:
        return bool(settings.gemini_api_key or settings.groq_api_key)

    def _today(self) -> str:
        d = datetime.now(timezone.utc).date().isoformat()
        if d != self._day:
            self._day, self._usage = d, {}
        return d

    def used_today(self, budget: str) -> int:
        self._today()
        return self._usage.get((self._day, budget), 0)

    def cap(self, budget: str) -> int:
        return settings.ai_text_daily_cap if budget == "text" else settings.ai_decision_daily_cap

    def has_budget(self, purpose: str) -> bool:
        b = BUDGET[purpose]
        return self.configured and self.used_today(b) < self.cap(b)

    async def load_usage(self) -> None:
        if not self.pool:
            return
        day = self._today()
        rows = await self.pool.fetch(
            "SELECT purpose, calls FROM ai_usage WHERE day = $1::date", datetime.fromisoformat(day).date()
        )
        for r in rows:
            self._usage[(day, r["purpose"])] = r["calls"]

    async def _count(self, budget: str) -> None:
        day = self._today()
        self._usage[(day, budget)] = self._usage.get((day, budget), 0) + 1
        if self.pool:
            try:
                await self.pool.execute(
                    """INSERT INTO ai_usage (day, purpose, calls) VALUES ($1, $2, 1)
                       ON CONFLICT (day, purpose) DO UPDATE SET calls = ai_usage.calls + 1""",
                    datetime.fromisoformat(day).date(), budget,
                )
            except Exception:  # counting must never break the feature
                log.warning("could not persist ai usage")

    async def json(self, purpose: str, system: str, user: str, schema: dict,
                   timeout: float = 4.0, temperature: float = 0.2) -> dict | None:
        """Return parsed JSON from the first provider that answers, or None.

        Raises Blocked if the provider refused the prompt on safety grounds
        (moderation treats that as a block)."""
        if not self.has_budget(purpose):
            self.stats[f"{purpose}.skipped"] += 1
            return None
        await self._count(BUDGET[purpose])
        providers = []
        if settings.gemini_api_key and self.breakers["gemini"].ok():
            providers.append(("gemini", self._gemini))
        if settings.groq_api_key and self.breakers["groq"].ok():
            providers.append(("groq", self._groq))
        for name, fn in providers:
            t0 = time.perf_counter()
            try:
                out = await asyncio.wait_for(fn(purpose, system, user, schema, temperature), timeout)
                self.breakers[name].success()
                self.stats[f"{purpose}.{name}.ok"] += 1
                self.stats[f"{name}.ms"] = int((time.perf_counter() - t0) * 1000)
                return out
            except Blocked:
                self.stats[f"{purpose}.{name}.blocked"] += 1
                raise
            except Exception as e:  # timeout, HTTP error, bad JSON
                self.breakers[name].failure()
                self.stats[f"{purpose}.{name}.fail"] += 1
                log.info("ai %s via %s failed: %s", purpose, name, type(e).__name__)
        self.stats[f"{purpose}.none"] += 1
        return None

    async def _gemini(self, purpose, system, user, schema, temperature) -> dict:
        model = settings.gemini_text_model if BUDGET[purpose] == "text" else settings.gemini_decision_model
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": temperature,
                "maxOutputTokens": 1024,
            },
            # Moderation must see abuse to judge it, so provider filters are relaxed;
            # our own word list and validators still apply.
            "safetySettings": [
                {"category": c, "threshold": "BLOCK_NONE"}
                for c in ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH",
                          "HARM_CATEGORY_SEXUALLY_EXPLICIT", "HARM_CATEGORY_DANGEROUS_CONTENT")
            ],
        }
        r = await self.http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": settings.gemini_api_key},
            json=body,
        )
        r.raise_for_status()
        data = r.json()
        if data.get("promptFeedback", {}).get("blockReason"):
            raise Blocked()
        cand = (data.get("candidates") or [{}])[0]
        if cand.get("finishReason") in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST"):
            raise Blocked()
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
        return json.loads(text)

    async def _groq(self, purpose, system, user, schema, temperature) -> dict:
        r = await self.http.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            json={
                "model": settings.groq_model,
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system + "\nReply with one JSON object matching: "
                     + json.dumps(_plain_schema(schema))},
                    {"role": "user", "content": user},
                ],
            },
        )
        r.raise_for_status()
        return json.loads(r.json()["choices"][0]["message"]["content"])

    def snapshot(self) -> dict:
        return {
            "configured": self.configured,
            "providers": {
                "gemini": bool(settings.gemini_api_key),
                "groq": bool(settings.groq_api_key),
            },
            "today": {
                "text": {"used": self.used_today("text"), "cap": self.cap("text")},
                "decision": {"used": self.used_today("decision"), "cap": self.cap("decision")},
            },
            "stats": dict(self.stats),
        }

    async def close(self) -> None:
        await self.http.aclose()


def _plain_schema(s: dict) -> dict:
    """Gemini schemas use upper-case type names; show Groq the ordinary JSON Schema form."""
    out = {}
    for k, v in s.items():
        if k == "type":
            out[k] = v.lower()
        elif isinstance(v, dict):
            out[k] = _plain_schema(v)
        else:
            out[k] = v
    if "properties" in s:
        out["properties"] = {k: _plain_schema(v) for k, v in s["properties"].items()}
    if "items" in s:
        out["items"] = _plain_schema(s["items"])
    return out
