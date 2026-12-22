"""Match endpoints: list, scoreboard, balls replay, scorecard, predictions,
leaderboard, chat, ask and the admin-only simulator control."""
from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..ai.ask import answer_question
from ..ai.moderation import moderate
from ..balls import BALLS_WITH_COMMENTARY, ball_message
from ..context import AppContext, get_ctx, runner_or_404
from ..cricket.scoring import BUCKETS, build_scorecard
from ..cricket.teams import SQUADS
from ..metrics import metrics
from ..security import User, optional_user, require_admin, require_fan
from ..simulator import LEADERBOARD_SQL, Runner

router = APIRouter(prefix="/api/matches", tags=["matches"])


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail="Send a JSON body")
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="Send a JSON object")
    return body


def _too_fast(wait: float, what: str) -> HTTPException:
    secs = max(1, round(wait + 0.49))
    return HTTPException(status_code=429, detail=f"Too many {what}. Try again in {secs}s",
                         headers={"Retry-After": str(secs)})


# ---------------------------------------------------------------- read

@router.get("")
async def list_matches(ctx: AppContext = Depends(get_ctx)):
    out = []
    for r in ctx.runners.values():
        s = r.snapshot()
        out.append({
            "id": s["id"], "title": s["title"], "status": s["status"], "isDemo": s["id"] == "demo",
            "teams": s["teams"], "runNo": s["runNo"], "lastSeq": s["lastSeq"], "score": s.get("score"),
            "innings": s.get("innings"), "innings1": s.get("innings1"), "result": s["result"],
            "watching": s["watching"], "predictionWindow": s.get("predictionWindow"),
        })
    out.sort(key=lambda m: (not m["isDemo"], m["status"] != "live", m["id"]))
    return out


@router.get("/{match_id}")
async def get_match(match_id: str, ctx: AppContext = Depends(get_ctx)):
    return runner_or_404(ctx, match_id).snapshot()


@router.get("/{match_id}/balls")
async def get_balls(match_id: str, since: int = Query(0), limit: int | None = Query(None, ge=1, le=5000),
                    ctx: AppContext = Depends(get_ctx)):
    """Every stored ball with seq > since, in order. Commentary is attached when ready."""
    runner_or_404(ctx, match_id)
    sql = BALLS_WITH_COMMENTARY + " WHERE b.match_id = $1 AND b.seq > $2 ORDER BY b.seq"
    args: list = [match_id, since]
    if limit:
        sql += " LIMIT $3"
        args.append(limit)
    rows = await ctx.pool.fetch(sql, *args)
    oldest = await ctx.pool.fetchval("SELECT MIN(seq) FROM balls WHERE match_id = $1", match_id)
    last = ctx.runners[match_id].last_seq
    return {"balls": [ball_message(r) for r in rows], "lastSeq": last, "oldestSeq": oldest,
            # True when balls the client asked for were deleted by the retention job.
            "truncated": bool(oldest and since < oldest - 1)}


@router.get("/{match_id}/scorecard")
async def scorecard(match_id: str, run: int | None = None, ctx: AppContext = Depends(get_ctx)):
    """Batting, bowling and extras rebuilt from the stored balls (the single source of truth)."""
    r = runner_or_404(ctx, match_id)
    run_no = run or r.run_no
    info = await ctx.pool.fetchrow("SELECT * FROM match_runs WHERE match_id=$1 AND run_no=$2", match_id, run_no)
    if not info:
        raise HTTPException(status_code=404, detail="No such match run")
    rows = await ctx.pool.fetch("SELECT * FROM balls WHERE match_id=$1 AND run_no=$2 ORDER BY seq", match_id, run_no)
    cards = build_scorecard([dict(x) for x in rows])
    names = {1: (SQUADS[info["bat_first"]].name, SQUADS[info["bat_second"]].name),
             2: (SQUADS[info["bat_second"]].name, SQUADS[info["bat_first"]].name)}
    innings = []
    for i in (1, 2):
        if i in cards:
            cards[i].batting_team, cards[i].bowling_team = names[i]
            innings.append(cards[i].card())
    summaries = await ctx.pool.fetch(
        "SELECT innings, totals, highlights, text, source FROM innings_summaries WHERE match_id=$1 AND run_no=$2 "
        "ORDER BY innings", match_id, run_no)
    runs = await ctx.pool.fetch(
        "SELECT run_no, result FROM match_runs WHERE match_id=$1 AND result IS NOT NULL ORDER BY run_no DESC LIMIT 5",
        match_id)
    return {"matchId": match_id, "runNo": run_no, "result": info["result"],
            "battingFirst": SQUADS[info["bat_first"]].name, "battingSecond": SQUADS[info["bat_second"]].name,
            "innings": innings, "summaries": [dict(s) for s in summaries],
            "recentResults": [dict(x) for x in runs], "ballsAvailable": len(rows) > 0}


@router.get("/{match_id}/verify")
async def verify(match_id: str, ctx: AppContext = Depends(get_ctx)):
    """Proof the scoreboard is right: recompute totals in SQL from stored balls and compare,
    and check the stored seqs have no holes."""
    r = runner_or_404(ctx, match_id)
    snap = r.snapshot()
    sql_totals = await ctx.pool.fetch(
        """SELECT innings, SUM(runs + extras_runs)::int AS runs, COUNT(*) FILTER (WHERE wicket IS NOT NULL)::int AS wkts,
                  COUNT(*) FILTER (WHERE is_legal)::int AS legal
           FROM balls WHERE match_id=$1 AND run_no=$2 GROUP BY innings ORDER BY innings""", match_id, r.run_no)
    seqs = await ctx.pool.fetchrow(
        "SELECT MIN(seq) AS lo, MAX(seq) AS hi, COUNT(*) AS n FROM balls WHERE match_id=$1", match_id)
    checks = []
    for t in sql_totals:
        live = r.tallies[t["innings"]]
        checks.append({"innings": t["innings"],
                       "sql": {"runs": t["runs"], "wickets": t["wkts"], "legalBalls": t["legal"]},
                       "scoreboard": {"runs": live.runs, "wickets": live.wickets, "legalBalls": live.legal},
                       "match": (t["runs"], t["wkts"], t["legal"]) == (live.runs, live.wickets, live.legal)})
    contiguous = seqs["n"] == 0 or (seqs["hi"] - seqs["lo"] + 1 == seqs["n"])
    result = {"matchId": match_id, "runNo": r.run_no, "consistent": all(c["match"] for c in checks) and contiguous,
              "innings": checks, "storedSeqs": {"from": seqs["lo"], "to": seqs["hi"], "count": seqs["n"],
                                                 "contiguous": contiguous},
              "lastSeq": snap["lastSeq"]}
    metrics.consistency = {k: result[k] for k in ("matchId", "consistent", "lastSeq")}
    return result


@router.get("/{match_id}/summaries")
async def summaries(match_id: str, ctx: AppContext = Depends(get_ctx)):
    runner_or_404(ctx, match_id)
    rows = await ctx.pool.fetch(
        "SELECT run_no, innings, totals, highlights, text, source FROM innings_summaries WHERE match_id=$1 "
        "ORDER BY run_no DESC, innings DESC LIMIT 10", match_id)
    return {"summaries": [dict(x) for x in rows]}


# ---------------------------------------------------------------- predictions

def _norm_bucket(v) -> str | None:
    if isinstance(v, int):
        v = str(v)
    if not isinstance(v, str):
        return None
    t = re.sub(r"\s+", "", v).replace("–", "-").replace("—", "-").lower()
    t = {"0to5": "0-5", "6to10": "6-10", "11plus": "11+", "11ormore": "11+"}.get(t, t)
    return t if t in BUCKETS else None


@router.post("/{match_id}/predictions", status_code=201)
async def predict(match_id: str, request: Request, user: User = Depends(require_fan),
                  ctx: AppContext = Depends(get_ctx)):
    runner_or_404(ctx, match_id)
    body = await _json_body(request)
    try:
        innings, over = int(body.get("innings")), int(body.get("over"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="innings and over must be whole numbers")
    bucket = _norm_bucket(body.get("bucket"))
    if innings not in (1, 2) or not 1 <= over <= 20:
        raise HTTPException(status_code=422, detail="innings must be 1 or 2 and over 1 to 20")
    if bucket is None:
        raise HTTPException(status_code=422, detail="bucket must be one of 0-5, 6-10, 11+")

    async with ctx.pool.acquire() as c, c.transaction():
        # FOR SHARE: many predictions can be saved at once, but the simulator's FOR UPDATE
        # (starting an over) waits for them, and they wait for it. One always finishes first.
        m = await c.fetchrow(
            "SELECT run_no, status, open_run, open_innings, open_over FROM matches WHERE id=$1 FOR SHARE", match_id)
        if m["status"] != "live" or m["open_run"] is None:
            raise HTTPException(status_code=409, detail="Predictions are closed for this match")
        if (innings, over) != (m["open_innings"], m["open_over"]):
            if m["open_run"] > m["run_no"] or (innings, over) < (m["open_innings"], m["open_over"]):
                raise HTTPException(status_code=409, detail=(
                    f"Over {over} of innings {innings} has started, so predictions for it are locked. "
                    f"Open now: innings {m['open_innings']}, over {m['open_over']}."))
            raise HTTPException(status_code=422, detail=(
                f"Over {over} of innings {innings} isn't open yet. "
                f"Open now: innings {m['open_innings']}, over {m['open_over']}."))
        row = await c.fetchrow(
            """INSERT INTO predictions (user_id, match_id, run_no, innings, over, bucket)
               VALUES ($1, $2, $3, $4, $5, $6)
               ON CONFLICT (user_id, match_id, run_no, innings, over) DO NOTHING
               RETURNING id, run_no, innings, over, bucket, status, created_at""",
            user.id, match_id, m["open_run"], innings, over, bucket)
    if row is None:
        raise HTTPException(status_code=409, detail="You've already predicted this over")
    metrics.counters["predictions.saved"] += 1
    return {"id": row["id"], "matchId": match_id, "runNo": row["run_no"], "innings": row["innings"],
            "over": row["over"], "bucket": row["bucket"], "status": row["status"],
            "createdAt": row["created_at"].isoformat()}


@router.get("/{match_id}/predictions")
async def my_predictions(match_id: str, user: User = Depends(require_fan), ctx: AppContext = Depends(get_ctx)):
    r = runner_or_404(ctx, match_id)
    rows = await ctx.pool.fetch(
        """SELECT id, run_no, innings, over, bucket, status, over_runs, points, created_at FROM predictions
           WHERE user_id=$1 AND match_id=$2 ORDER BY id DESC LIMIT 60""", user.id, match_id)
    total = await ctx.pool.fetchval(
        "SELECT COALESCE(SUM(points), 0) FROM predictions WHERE user_id=$1 AND match_id=$2 AND status='scored'",
        user.id, match_id)
    return {"runNo": r.run_no, "totalPoints": total, "predictions": [
        {"id": x["id"], "runNo": x["run_no"], "innings": x["innings"], "over": x["over"], "bucket": x["bucket"],
         "status": x["status"], "overRuns": x["over_runs"], "points": x["points"],
         "createdAt": x["created_at"].isoformat()} for x in rows]}


@router.get("/{match_id}/leaderboard")
async def leaderboard(match_id: str, limit: int = Query(20, ge=1, le=100), user: User | None = Depends(optional_user),
                      ctx: AppContext = Depends(get_ctx)):
    runner_or_404(ctx, match_id)
    rows = [dict(x) for x in await ctx.pool.fetch(LEADERBOARD_SQL, match_id)]
    me = None
    if user:
        me = next((x for x in rows if x["user_id"] == user.id), None)
        if me is None:
            me = {"user_id": user.id, "name": user.name, "points": 0, "predictions": 0, "exact": 0, "rank": None}
    def shape(x):
        return {"rank": x["rank"], "userId": x["user_id"], "name": x["name"], "points": x["points"],
                "predictions": x["predictions"], "exact": x["exact"]}
    return {"leaderboard": [shape(x) for x in rows[:limit]], "me": shape(me) if me else None,
            "totalFans": len(rows)}


# ---------------------------------------------------------------- chat

@router.get("/{match_id}/chat")
async def chat_history(match_id: str, limit: int = Query(50, ge=1, le=200), ctx: AppContext = Depends(get_ctx)):
    runner_or_404(ctx, match_id)
    rows = await ctx.pool.fetch(
        """SELECT c.id, c.user_id, u.name, c.text, c.created_at FROM chat_messages c JOIN users u ON u.id = c.user_id
           WHERE c.match_id=$1 AND c.status='visible' ORDER BY c.id DESC LIMIT $2""", match_id, limit)
    return {"messages": [_chat_out(x) for x in reversed(rows)]}


def _chat_out(x) -> dict:
    return {"id": x["id"], "userId": x["user_id"], "name": x["name"], "text": x["text"],
            "time": x["created_at"].isoformat()}


@router.post("/{match_id}/chat", status_code=201)
async def post_chat(match_id: str, request: Request, user: User = Depends(require_fan),
                    ctx: AppContext = Depends(get_ctx)):
    # Order: login (dependency) -> match -> length -> rate limit -> word list -> AI.
    runner_or_404(ctx, match_id)
    body = await _json_body(request)
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise HTTPException(status_code=422, detail="Write a message first")
    text = " ".join(text.split())
    if len(text) > 280:
        raise HTTPException(status_code=422, detail="Messages can be at most 280 characters")
    wait = ctx.chat_limiter.hit((match_id, user.id))
    if wait:
        metrics.counters["chat.rate_limited"] += 1
        raise _too_fast(wait, "messages: the limit is 5 every 10 seconds")
    verdict = await moderate(ctx.ai, text)
    if not verdict.allowed:
        metrics.counters[f"chat.blocked.{verdict.source}"] += 1
        await ctx.pool.execute(
            "INSERT INTO chat_messages (match_id, user_id, text, status, reason) VALUES ($1,$2,$3,'blocked',$4)",
            match_id, user.id, text, verdict.reason)
        # Blocked messages are stored for audit but never broadcast.
        raise HTTPException(status_code=422, detail=f"Message blocked: {verdict.reason}. Keep it about the cricket.")
    row = await ctx.pool.fetchrow(
        """INSERT INTO chat_messages (match_id, user_id, text, status, needs_recheck) VALUES ($1,$2,$3,'visible',$4)
           RETURNING id, user_id, text, created_at""", match_id, user.id, text, verdict.needs_recheck)
    out = _chat_out({**dict(row), "name": user.name})
    metrics.counters[f"chat.allowed.{verdict.source}"] += 1
    await ctx.hub.publish(match_id, {"type": "chat", **out})
    return {**out, "moderation": verdict.source}


# ---------------------------------------------------------------- ask

@router.post("/{match_id}/ask")
async def ask(match_id: str, request: Request, user: User = Depends(require_fan), ctx: AppContext = Depends(get_ctx)):
    runner_or_404(ctx, match_id)
    body = await _json_body(request)
    q = body.get("question")
    if not isinstance(q, str) or not q.strip():
        raise HTTPException(status_code=422, detail="Ask a question first")
    q = " ".join(q.split())
    if len(q) > 300:
        raise HTTPException(status_code=422, detail="Questions can be at most 300 characters")
    wait = ctx.ask_limiter.hit((match_id, user.id))
    if wait:
        raise _too_fast(wait, "questions")
    out = await answer_question(ctx.pool, ctx.ai, match_id, q)
    metrics.counters[f"ask.{out['router']}"] += 1
    metrics.counters["ask.refused" if not out["answerable"] else "ask.answered"] += 1
    return {"question": q, **out}


# ---------------------------------------------------------------- admin

@router.post("/{match_id}/simulate")
async def simulate(match_id: str, request: Request, admin: User = Depends(require_admin),
                   ctx: AppContext = Depends(get_ctx)):
    """Admin only. Body (all optional): {"action": "status"|"start"|"stop"|"speed",
    "intervalMs": 1000-3000, "teams": ["tigers", "kites"], "loop": false}."""
    try:
        body = await request.json()
    except Exception:
        body = {}
    body = body if isinstance(body, dict) else {}
    action = str(body.get("action") or "status").lower()
    interval = body.get("intervalMs")
    if interval is not None:
        try:
            interval = int(interval)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="intervalMs must be a number")
        if not 300 <= interval <= 3000:
            raise HTTPException(status_code=422, detail="intervalMs must be between 300 and 3000")

    r = ctx.runners.get(match_id)
    if r is None:
        if action != "start":
            raise HTTPException(status_code=404, detail=f"No match with id '{match_id}'. Use action 'start' to create it")
        if not re.fullmatch(r"[a-z0-9-]{2,32}", match_id):
            raise HTTPException(status_code=422, detail="Match ids use 2-32 lowercase letters, digits or dashes")
        teams = body.get("teams") or ["tigers", "kites"]
        if (not isinstance(teams, list) or len(teams) != 2 or teams[0] == teams[1]
                or any(t not in SQUADS for t in teams)):
            raise HTTPException(status_code=422, detail=f"teams must be two of {sorted(SQUADS)}")
        await create_match(ctx, match_id, teams[0], teams[1], loop=bool(body.get("loop", False)),
                           interval_ms=interval or ctx.settings.ball_interval_ms)
        r = ctx.runners[match_id]
        r.start()
        await asyncio.sleep(0)
        return {"ok": True, "action": "created", **r.admin_state()}

    if interval is not None:
        await ctx.pool.execute("UPDATE matches SET interval_ms=$2 WHERE id=$1", match_id, interval)
        r.interval = interval / 1000
    if action == "start":
        # Also restarts a stopped match, or plays a finished one-off match again as a new run.
        await ctx.pool.execute("UPDATE matches SET status='live' WHERE id=$1", match_id)
        r.status = "live"
        if r.state is not None and r.state.finished and (r.task is None or r.task.done()):
            await r.new_run()
        r.start()
    elif action == "stop":
        if match_id == "demo":
            raise HTTPException(status_code=409, detail="The demo match is always live and can't be stopped")
        await r.stop()
        await ctx.pool.execute("UPDATE matches SET status='stopped' WHERE id=$1", match_id)
        r.status = "stopped"
        await ctx.hub.publish(match_id, {"type": "simulator", "state": "stopped"})
    elif action not in ("status", "speed"):
        raise HTTPException(status_code=422, detail="action must be status, start, stop or speed")
    return {"ok": True, "action": action, **r.admin_state()}


async def create_match(ctx: AppContext, match_id: str, team_a: str, team_b: str, loop: bool, interval_ms: int,
                       title: str | None = None) -> None:
    title = title or f"{SQUADS[team_a].name} vs {SQUADS[team_b].name}"
    async with ctx.pool.acquire() as c, c.transaction():
        await c.execute(
            """INSERT INTO matches (id, title, team_a, team_b, status, loop_forever, interval_ms)
               VALUES ($1,$2,$3,$4,'live',$5,$6) ON CONFLICT (id) DO NOTHING""",
            match_id, title, team_a, team_b, loop, interval_ms)
        for key in (team_a, team_b):
            for pos, name in enumerate(SQUADS[key].players, 1):
                await c.execute(
                    "INSERT INTO players (match_id, team, name, position) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
                    match_id, key, name, pos)
    r = Runner(ctx, match_id)
    await r.bootstrap()
    ctx.runners[match_id] = r


@router.get("/{match_id}/players")
async def players(match_id: str, ctx: AppContext = Depends(get_ctx)):
    r = runner_or_404(ctx, match_id)
    return {"teams": [{"key": k, "name": SQUADS[k].name, "players": list(SQUADS[k].players)} for k in r.squads]}
