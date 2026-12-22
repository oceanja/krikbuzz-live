"""WebSocket hub: fans out every message to every fan of a match, and replays
missed balls to a reconnecting fan before any live ball.

Reconnect, step by step (the walkthrough question):
  1. The client connects with ?since=<last seq it showed>.
  2. We register the client FIRST, so live balls start landing in its own queue,
     but its sender is not started yet: those balls are held.
  3. We read every stored ball with seq > since from Postgres and send them in order.
  4. We start the sender: it drains the held queue, skipping any seq already sent,
     then carries on live.
Because each ball is saved before it is published, any ball a fan could have
seen is in the database, so step 3 can never miss one; and step 2 means a ball
bowled during the replay is not lost either.

Each client has its own queue and sender task, so one slow phone never delays
the others. A client whose queue overflows is disconnected; it reconnects and
replays from its last seq.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time

from fastapi import WebSocket

from .metrics import metrics

log = logging.getLogger("krikbuzz.hub")
QUEUE_LIMIT = 2000


class Client:
    __slots__ = ("ws", "match_id", "queue", "last_seq", "sender", "closed")

    def __init__(self, ws: WebSocket, match_id: str) -> None:
        self.ws = ws
        self.match_id = match_id
        self.queue: asyncio.Queue = asyncio.Queue()
        self.last_seq = 0
        self.sender: asyncio.Task | None = None
        self.closed = False

    def offer(self, item: tuple) -> None:
        if self.closed:
            return
        if self.queue.qsize() >= QUEUE_LIMIT:
            self.closed = True
            asyncio.create_task(self._drop())
            return
        self.queue.put_nowait(item)

    async def _drop(self) -> None:
        metrics.counters["ws.dropped_slow"] += 1
        try:
            await self.ws.close(code=1013, reason="too slow; reconnect with since")
        except Exception:
            pass

    async def send_ball_now(self, text: str, seq: int) -> None:
        await self.ws.send_text(text)
        self.last_seq = max(self.last_seq, seq)

    async def run_sender(self) -> None:
        try:
            while True:
                seq, text, created = await self.queue.get()
                if seq is not None:
                    if seq <= self.last_seq:
                        metrics.counters["ws.dedup_skipped"] += 1
                        continue           # already sent during replay
                    await self.ws.send_text(text)
                    self.last_seq = seq
                    metrics.delivery_ms.append((time.time() - created) * 1000)
                else:
                    await self.ws.send_text(text)
        except Exception:
            self.closed = True


class Hub:
    def __init__(self) -> None:
        self.clients: dict[str, set[Client]] = {}
        self.broker = None   # set by main: LocalBroker or RedisBroker

    def count(self, match_id: str | None = None) -> int:
        if match_id is None:
            return sum(len(v) for v in self.clients.values())
        return len(self.clients.get(match_id, ()))

    def add(self, c: Client) -> None:
        self.clients.setdefault(c.match_id, set()).add(c)

    def remove(self, c: Client) -> None:
        c.closed = True
        self.clients.get(c.match_id, set()).discard(c)
        if c.sender:
            c.sender.cancel()

    async def publish(self, match_id: str, msg: dict, created: float | None = None) -> None:
        """Send a message to every fan of the match, on every instance."""
        envelope = {"m": match_id, "seq": msg.get("seq") if msg.get("type") == "ball" else None,
                    "t": created or time.time(), "text": json.dumps(msg, separators=(",", ":"))}
        await self.broker.publish(envelope)

    def deliver_local(self, envelope: dict) -> None:
        """Called by the broker on each instance: queue the message for local fans."""
        item = (envelope["seq"], envelope["text"], envelope["t"])
        for c in list(self.clients.get(envelope["m"], ())):
            c.offer(item)


class LocalBroker:
    """Single instance: publishing is just local delivery."""

    def __init__(self, hub: Hub) -> None:
        self.hub = hub

    async def publish(self, envelope: dict) -> None:
        self.hub.deliver_local(envelope)

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass


class RedisBroker:
    """G1: several instances. Every published message goes through Redis pub/sub and
    each instance delivers it to its own fans. Replay is unchanged: it reads Postgres."""

    CHANNEL = "krikbuzz:fanout"

    def __init__(self, hub: Hub, url: str) -> None:
        import redis.asyncio as redis
        self.hub = hub
        self.redis = redis.from_url(url)
        self.task: asyncio.Task | None = None

    async def publish(self, envelope: dict) -> None:
        await self.redis.publish(self.CHANNEL, json.dumps(envelope))

    async def start(self) -> None:
        self.task = asyncio.create_task(self._listen())

    async def _listen(self) -> None:
        while True:
            try:
                pubsub = self.redis.pubsub()
                await pubsub.subscribe(self.CHANNEL)
                async for m in pubsub.listen():
                    if m.get("type") == "message":
                        self.hub.deliver_local(json.loads(m["data"]))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("redis listener failed; retrying in 1s")
                await asyncio.sleep(1)

    async def stop(self) -> None:
        if self.task:
            self.task.cancel()
        await self.redis.aclose()
