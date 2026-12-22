"""GET /api/health, GET /api/status (public, live numbers) and POST /api/telemetry."""
from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request

from ..context import AppContext, get_ctx
from ..metrics import metrics

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/status")
async def status(ctx: AppContext = Depends(get_ctx)):
    c = metrics.counters
    ai_lines, fb_lines = c["commentary.ai"], c["commentary.fallback"]
    total_lines = ai_lines + fb_lines
    db_ok = True
    t0 = time.perf_counter()
    try:
        await ctx.pool.fetchval("SELECT 1")
    except Exception:
        db_ok = False
    db_ms = round((time.perf_counter() - t0) * 1000, 1)
    matches = []
    for mid, r in ctx.runners.items():
        matches.append({
            "id": mid, "running": r.running, "lastSeq": r.last_seq, "runNo": r.run_no,
            "fans": ctx.hub.count(mid), "intervalMs": int(r.interval * 1000),
            "secondsSinceLastBall": round(time.time() - r.last_ball_at, 1) if r.last_ball_at else None,
            **metrics.ball_gaps(mid),
        })
    return {
        "status": "ok" if db_ok else "degraded",
        "uptimeSec": round(time.time() - metrics.started),
        "instance": ctx.settings.redis_url and "redis-fanout" or "single",
        "fans": ctx.hub.count(),
        "matches": matches,
        "delivery": metrics.delivery(),
        "replay": {
            "reconnects": c["ws.replays"], "ballsReplayed": c["ws.replayed_balls"], "resets": c["ws.resets"],
            "dedupSkipped": c["ws.dedup_skipped"], "slowClientsDropped": c["ws.dropped_slow"],
        },
        "sequence": {
            "clientReports": metrics.client_reports, "gapsDetected": metrics.client_gaps,
            "gapsUnrepaired": metrics.client_unrepaired, "duplicatesIgnored": metrics.client_dupes,
        },
        "ai": {
            "commentary": {"ai": ai_lines, "fallback": fb_lines, "rejectedByValidator": c["commentary.rejected"],
                           "fallbackRatePct": round(100 * fb_lines / total_lines, 1) if total_lines else None},
            "ask": {"answered": c["ask.answered"], "refused": c["ask.refused"], "routedByAI": c["ask.ai"],
                    "routedByRules": c["ask.rules"]},
            "moderation": {k.split("chat.", 1)[1]: v for k, v in c.items() if k.startswith("chat.")},
            **ctx.ai.snapshot(),
        },
        "db": {"ok": db_ok, "pingMs": db_ms, "saveP95Ms": metrics.delivery()["dbSaveP95Ms"]},
        "consistency": metrics.consistency,
        "errors": {"simulatorSteps": c["sim.step_errors"], "background": c["sim.bg_errors"]},
    }


@router.post("/telemetry", status_code=204)
async def telemetry(request: Request, ctx: AppContext = Depends(get_ctx)):
    """Clients report sequence problems they saw and repaired. Only gaps are detectable on the client."""
    ip = request.client.host if request.client else "?"
    if ctx.telemetry_limiter.hit(ip):
        raise HTTPException(status_code=429, detail="Slow down")
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail="Send JSON")

    def n(key: str) -> int:
        try:
            return max(0, min(10_000, int(body.get(key, 0))))
        except (TypeError, ValueError):
            return 0

    metrics.client_reports += 1
    metrics.client_gaps += n("gaps")
    metrics.client_dupes += n("dupes")
    metrics.client_unrepaired += n("unrepaired")
    return None
