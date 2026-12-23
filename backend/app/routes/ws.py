"""WebSocket at /ws?matchId=<id>&since=<seq>. See hub.py for the replay design."""
from __future__ import annotations

import asyncio
import json
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..balls import BALLS_WITH_COMMENTARY, ball_message
from ..hub import Client
from ..metrics import metrics

router = APIRouter()


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    ctx = ws.app.state.ctx
    match_id = ws.query_params.get("matchId") or ws.query_params.get("matchid") or ""
    since_raw = ws.query_params.get("since")
    await ws.accept()
    runner = ctx.runners.get(match_id)
    if runner is None:
        await ws.send_text(json.dumps({"type": "error", "code": 404, "message": f"No match with id '{match_id}'"}))
        await ws.close(code=4404)
        return
    since: int | None = None
    if since_raw not in (None, ""):
        try:
            since = int(since_raw)
        except ValueError:
            await ws.send_text(json.dumps({"type": "error", "code": 422, "message": "since must be an integer"}))
            await ws.close(code=4422)
            return

    client = Client(ws, match_id)
    # Step 2: register first, so live balls queue up (held) while we replay.
    ctx.hub.add(client)
    try:
        last_seq = runner.last_seq
        await ws.send_text(json.dumps({"type": "hello", "matchId": match_id, "lastSeq": last_seq,
                                       "runNo": runner.run_no, "serverTime": int(time.time() * 1000),
                                       "replayFrom": since}))
        if since is None:
            # No since: start from the next live ball. Anything already queued is newer than last_seq.
            client.last_seq = last_seq
        else:
            await _replay(ctx, client, runner, since)
        # Step 4: drain held balls (skipping seqs already sent), then live.
        client.sender = asyncio.create_task(client.run_sender())
        while True:
            raw = await ws.receive_text()
            if raw == "ping" or '"ping"' in raw[:40]:
                await ws.send_text(json.dumps({"type": "pong", "serverTime": int(time.time() * 1000)}))
    except WebSocketDisconnect:
        pass
    except Exception:
        metrics.counters["ws.errors"] += 1
    finally:
        ctx.hub.remove(client)


async def _replay(ctx, client: Client, runner, since: int) -> None:
    pool = ctx.pool
    oldest = await pool.fetchval("SELECT MIN(seq) FROM balls WHERE match_id = $1", client.match_id)
    last = runner.last_seq
    if since > last or (oldest is not None and since < oldest - 1):
        # We no longer have (or never had) the balls this client asks for.
        metrics.counters["ws.resets"] += 1
        await client.ws.send_text(json.dumps({
            "type": "reset", "oldestSeq": oldest, "lastSeq": last, "reason":
            "Those balls are older than we keep" if since <= last else "Unknown seq",
            "scoreboard": runner.snapshot(),
        }, default=str))
        since = (runner.run_balls[0]["seq"] - 1) if runner.run_balls else last
    metrics.counters["ws.replays"] += 1
    # Step 3: every stored ball after since, in order, in pages.
    sent = 0
    cursor = since
    while True:
        rows = await pool.fetch(
            BALLS_WITH_COMMENTARY + " WHERE b.match_id = $1 AND b.seq > $2 ORDER BY b.seq LIMIT 500",
            client.match_id, cursor)
        if not rows:
            break
        for r in rows:
            msg = ball_message(r)
            msg["replay"] = True
            await client.send_ball_now(json.dumps(msg, separators=(",", ":")), r["seq"])
            sent += 1
        cursor = rows[-1]["seq"]
        if len(rows) < 500:
            break
    # Top up with in-memory balls not yet persisted to DB (still in save queue).
    for b in runner.run_balls:
        if b["seq"] > cursor:
            msg = ball_message(b)
            msg["replay"] = True
            await client.send_ball_now(json.dumps(msg, separators=(",", ":")), b["seq"])
            sent += 1
            cursor = b["seq"]

    metrics.counters["ws.replayed_balls"] += sent
    await client.ws.send_text(json.dumps({"type": "replay_done", "count": sent, "fromSeq": since,
                                          "toSeq": client.last_seq or since}))
    if client.last_seq == 0:
        client.last_seq = since
