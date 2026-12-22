"""Krikbuzz Live: one FastAPI process runs the API, the WebSocket hub and the simulator.

Run locally:  uvicorn app.main:app --reload   (from backend/)
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db
from .ai.client import AIClient
from .ai.moderation import moderate
from .config import settings
from .context import AppContext
from .cricket.teams import DEMO_TEAMS
from .hub import Hub, LocalBroker, RedisBroker
from .routes import auth, matches, status, ws
from .security import hash_password

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("krikbuzz")


async def seed(ctx: AppContext) -> None:
    """Demo match and test accounts. The admin can only ever come from here, never from signup."""
    pool = ctx.pool
    for email, pw, name, role in (
        (settings.seed_admin_email, settings.seed_admin_password, "Match Admin", "admin"),
        (settings.seed_fan_email, settings.seed_fan_password, "Test Fan", "fan"),
    ):
        if email and pw:
            exists = await pool.fetchval("SELECT 1 FROM users WHERE email=$1", email)
            if not exists:
                await pool.execute(
                    "INSERT INTO users (email, password_hash, name, role) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
                    email, await asyncio.to_thread(hash_password, pw), name, role)
            else:
                await pool.execute("UPDATE users SET role=$2 WHERE email=$1", email, role)
    exists = await pool.fetchval("SELECT 1 FROM matches WHERE id='demo'")
    if not exists:
        await matches.create_match(ctx, "demo", *DEMO_TEAMS, loop=True, interval_ms=settings.ball_interval_ms,
                                   title="Demo: Bengal Bolts vs Malabar Monsoons")
    else:
        # The demo match is always live and always at the configured pace.
        await pool.execute("UPDATE matches SET status='live', loop_forever=true, interval_ms=$1 WHERE id='demo'",
                           settings.ball_interval_ms)
    from .simulator import Runner
    for row in await pool.fetch("SELECT id FROM matches ORDER BY created_at"):
        if row["id"] not in ctx.runners:
            r = Runner(ctx, row["id"])
            await r.bootstrap()
            ctx.runners[row["id"]] = r


async def maintenance(ctx: AppContext) -> None:
    """Every 2 minutes: drop old balls (keep the current run + KEEP_RUNS earlier ones),
    trim old chat, and recheck chat that passed while the AI was down."""
    while True:
        await asyncio.sleep(120)
        try:
            for mid, r in ctx.runners.items():
                keep_from = r.run_no - settings.keep_runs
                if keep_from > 0:
                    await ctx.pool.execute("""DELETE FROM commentary c USING balls b WHERE c.match_id=$1
                        AND b.match_id=c.match_id AND b.seq=c.ball_seq AND b.run_no < $2""", mid, keep_from)
                    await ctx.pool.execute("DELETE FROM balls WHERE match_id=$1 AND run_no < $2", mid, keep_from)
            await ctx.pool.execute("DELETE FROM chat_messages WHERE created_at < now() - interval '2 days'")
            if ctx.ai.has_budget("moderation"):
                rows = await ctx.pool.fetch(
                    "SELECT id, match_id, text FROM chat_messages WHERE needs_recheck AND status='visible' LIMIT 20")
                for row in rows:
                    v = await moderate(ctx.ai, row["text"])
                    if v.source == "ai-unavailable":
                        break
                    await ctx.pool.execute(
                        "UPDATE chat_messages SET needs_recheck=false, status=$2, reason=$3 WHERE id=$1",
                        row["id"], "visible" if v.allowed else "removed", v.reason)
                    if not v.allowed:
                        await ctx.hub.publish(row["match_id"], {"type": "chat_removed", "id": row["id"]})
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("maintenance failed")


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    pool = await db.create_pool(settings.database_url)
    await db.apply_schema(pool)
    hub = Hub()
    hub.broker = RedisBroker(hub, settings.redis_url) if settings.redis_url else LocalBroker(hub)
    await hub.broker.start()
    ai = AIClient(pool)
    await ai.load_usage()
    ctx = AppContext(settings=settings, pool=pool, hub=hub, ai=ai)
    app.state.ctx = ctx
    app.state.pool = pool
    await seed(ctx)
    if settings.start_simulator:
        for mid, r in ctx.runners.items():
            if r.status == "live":
                r.start()
    jobs = [asyncio.create_task(maintenance(ctx))]
    log.info("Krikbuzz Live ready: %d match(es), ball every %d ms, AI %s", len(ctx.runners),
             settings.ball_interval_ms, "on" if ai.configured else "off (rules + line bank)")
    try:
        yield
    finally:
        for j in jobs:
            j.cancel()
        for r in ctx.runners.values():
            await r.stop()
        await hub.broker.stop()
        await ai.close()
        await pool.close()


app = FastAPI(title="Krikbuzz Live", version="1.0.0", lifespan=lifespan)


@app.exception_handler(RequestValidationError)
async def _validation(request: Request, exc: RequestValidationError):
    # 422 with a readable first message, plus the full list for tools.
    errs = exc.errors()
    first = errs[0] if errs else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:]) or "request"
    msg = first.get("msg", "Invalid input").removeprefix("Value error, ")
    return JSONResponse(status_code=422, content={"detail": f"{field}: {msg}", "errors": jsonable(errs)})


def jsonable(errs):
    out = []
    for e in errs:
        out.append({k: (list(v) if isinstance(v, tuple) else v if isinstance(v, (str, int, float, list, type(None)))
                        else str(v)) for k, v in e.items() if k not in ("ctx", "input", "url")})
    return out


app.include_router(status.router)
app.include_router(auth.router)
app.include_router(matches.router)
app.include_router(ws.router)

# The built React app is served by this same process.
STATIC: Path = settings.static_dir
if (STATIC / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    f = STATIC / path
    if path and f.is_file() and STATIC in f.resolve().parents:
        return FileResponse(f)
    index = STATIC / "index.html"
    if index.is_file():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"name": "Krikbuzz Live API", "docs": "/docs", "health": "/api/health"})
