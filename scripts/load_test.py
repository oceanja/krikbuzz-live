"""Realtime load test: N WebSocket fans on one match, measured from ONE machine.

    python scripts/load_test.py --base https://your-app.fly.dev --clients 50 --duration 600
    python scripts/load_test.py --base ... --clients 50 --reconnect 20 --duration 300

What it checks (the judges' realtime test, plus the PRD's reconnect test):
  * every client sees every ball: 0 gaps, 0 duplicates, seqs strictly increasing;
  * delivery time: spread between the first and the last client to receive each ball,
    and server-stamp -> last client (corrected by a clock offset measured at connect);
  * with --reconnect K: K clients drop at random and come back with ?since=<last seq>;
    each must end with exactly the same ball list as a client that never dropped.
Clocks on different machines disagree, so all comparisons use this machine's clock,
except "server -> client", which uses the offset learned from the hello message.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from pathlib import Path

import websockets


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    return round(s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))], 1)


class Fan:
    def __init__(self, idx: int, url: str, match: str, flaky: bool):
        self.idx, self.url, self.match, self.flaky = idx, url, match, flaky
        self.seqs: list[int] = []
        self.recv: dict[int, float] = {}       # seq -> local receive time (ms)
        self.server_ts: dict[int, float] = {}
        self.offset = 0.0                       # server clock - local clock (ms)
        self.dupes = 0
        self.gaps = 0
        self.drops = 0
        self.replayed = 0
        self.last = None

    async def session(self, stop_at: float, since: int | None):
        q = f"{self.url}/ws?matchId={self.match}" + (f"&since={since}" if since is not None else "")
        async with websockets.connect(q, max_size=None, open_timeout=20) as ws:
            drop_at = time.time() + random.uniform(10, 40) if self.flaky else None
            while time.time() < stop_at:
                if drop_at and time.time() > drop_at:
                    self.drops += 1
                    return "dropped"
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                now = time.time() * 1000
                m = json.loads(raw)
                if m.get("type") == "hello":
                    self.offset = m["serverTime"] - now
                elif m.get("type") == "ball":
                    s = m["seq"]
                    if self.last is not None and s <= self.last:
                        self.dupes += 1
                        continue
                    if self.last is not None and s != self.last + 1:
                        self.gaps += 1
                    self.last = s
                    self.seqs.append(s)
                    if m.get("replay"):
                        self.replayed += 1
                    else:
                        self.recv[s] = now
                        self.server_ts[s] = m["ts"]
        return "done"

    async def run(self, stop_at: float, start_since: int | None):
        since = start_since
        while time.time() < stop_at:
            try:
                r = await self.session(stop_at, since)
            except Exception:
                r = "error"
                self.drops += 1
            if r == "done":
                return
            await asyncio.sleep(random.uniform(1, 10))     # offline for a while
            since = self.last


async def main(a):
    base = a.base.rstrip("/").replace("https://", "wss://").replace("http://", "ws://")
    stop_at = time.time() + a.duration
    fans = [Fan(i, base, a.match, flaky=i < a.reconnect) for i in range(a.clients)]
    # All clients start from the same seq so their ball lists are comparable.
    import urllib.request
    http = a.base.rstrip("/")
    last = json.load(urllib.request.urlopen(f"{http}/api/matches/{a.match}"))["lastSeq"]
    print(f"{a.clients} clients ({a.reconnect} flaky) on '{a.match}' for {a.duration}s, starting after seq {last}")
    await asyncio.gather(*[f.run(stop_at, last) for f in fans])

    steady = [f for f in fans if not f.flaky]
    ref = steady[0].seqs if steady else fans[0].seqs
    common_end = min(f.last or 0 for f in fans)
    ref_cut = [s for s in ref if s <= common_end]
    spreads, server_lat = [], []
    for s in ref_cut:
        times = [f.recv[s] for f in steady if s in f.recv]
        if times and len(times) == len(steady):
            spreads.append(max(times) - min(times))
        lat = [f.recv[s] + f.offset - f.server_ts[s] for f in steady if s in f.recv]
        if lat:
            server_lat.append(max(lat))
    mismatched = [f.idx for f in fans if [s for s in f.seqs if s <= common_end] != ref_cut]
    report = {
        "clients": a.clients, "flaky": a.reconnect, "durationSec": a.duration,
        "ballsSeen": len(ref_cut), "firstSeq": ref_cut[0] if ref_cut else None, "lastSeq": common_end,
        "gaps": sum(f.gaps for f in fans), "duplicates": sum(f.dupes for f in fans),
        "reconnects": sum(f.drops for f in fans), "ballsReplayed": sum(f.replayed for f in fans),
        "clientsWithDifferentBallList": mismatched,
        "spreadFirstToLastClientMs": {"p50": pct(spreads, 50), "p95": pct(spreads, 95), "max": pct(spreads, 100)},
        "serverToLastClientMs": {"p50": pct(server_lat, 50), "p95": pct(server_lat, 95), "max": pct(server_lat, 100),
                                 "note": "clock offset from hello; includes ~half an RTT of error"},
        "contiguous": all(b - a_ == 1 for a_, b in zip(ref_cut, ref_cut[1:])),
    }
    ok = (report["gaps"] == 0 and report["duplicates"] == 0 and not mismatched and report["contiguous"]
          and (report["serverToLastClientMs"]["max"] or 0) < 1000 and len(ref_cut) > 0)
    report["PASS"] = ok
    print(json.dumps(report, indent=2))
    out = Path(__file__).with_name("out")
    out.mkdir(exist_ok=True)
    (out / f"load-{int(time.time())}.json").write_text(json.dumps(report, indent=2))
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--match", default="demo")
    ap.add_argument("--clients", type=int, default=50)
    ap.add_argument("--reconnect", type=int, default=0, help="how many clients drop and come back")
    ap.add_argument("--duration", type=int, default=600)
    asyncio.run(main(ap.parse_args()))
