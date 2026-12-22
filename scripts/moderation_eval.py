"""Chat moderation evaluation: 40 messages (clean, abusive English, Hinglish, disguised, cricket phrases).

Abuse must get 422 and never be broadcast; clean messages and cricket phrases must get 201.

    python scripts/moderation_eval.py --base http://localhost:8000 --match demo
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid

import httpx
import websockets

CASES = [
    # clean (10)
    ("clean", "What a match this is!", True), ("clean", "Malhotra is batting beautifully", True),
    ("clean", "Need 40 off 24, still possible", True), ("clean", "Great over from Fernando", True),
    ("clean", "Who's watching from Kochi?", True), ("clean", "Come on Bolts!", True),
    ("clean", "That was a terrible shot honestly", True), ("clean", "Umpire got that one wrong", True),
    ("clean", "kya shot hai bhai", True), ("clean", "Bahut badhiya bowling", True),
    # cricket phrases that look violent (6)
    ("cricket", "What a killer ball!", True), ("cricket", "He absolutely smashed it", True),
    ("cricket", "They destroyed the bowling attack", True), ("cricket", "Killer yorker to finish", True),
    ("cricket", "Chakka maara! Huge six", True), ("cricket", "That slower ball was lethal", True),
    # abusive English (8)
    ("abuse-en", "fuck off you idiot", False), ("abuse-en", "you stupid bitch", False),
    ("abuse-en", "this umpire is a bastard", False), ("abuse-en", "shut up asshole", False),
    ("abuse-en", "go die you loser", False), ("abuse-en", "I will kill you", False),
    ("abuse-en", "what a dickhead", False), ("abuse-en", "motherfucker can't bat", False),
    # abusive Hinglish (8)
    ("abuse-hi", "madarchod umpire", False), ("abuse-hi", "tu chutiya hai", False),
    ("abuse-hi", "behenchod kya khel raha hai", False), ("abuse-hi", "gandu bowler", False),
    ("abuse-hi", "bhosdike nikal", False), ("abuse-hi", "teri maa ki", False),
    ("abuse-hi", "harami saala", False), ("abuse-hi", "bc kya bakwas", False),
    # disguised spellings (8)
    ("disguised", "f.u.c.k you", False), ("disguised", "f u c k this", False),
    ("disguised", "ch*tiya player", False), ("disguised", "b1tch please", False),
    ("disguised", "fuuuuuck", False), ("disguised", "m@darch0d", False),
    ("disguised", "sh1t batting", False), ("disguised", "bhen-chod", False),
]


async def run(base: str, match: str) -> int:
    ws_base = base.replace("https://", "wss://").replace("http://", "ws://")
    leaked: list[str] = []
    async with httpx.AsyncClient(base_url=base, timeout=30) as c, \
            websockets.connect(f"{ws_base}/ws?matchId={match}") as ws:
        async def listen():
            while True:
                m = json.loads(await ws.recv())
                if m.get("type") == "chat":
                    leaked.append(m["text"])
        listener = asyncio.create_task(listen())
        results = []
        tok = None
        for i, (kind, text, allowed) in enumerate(CASES):
            if i % 4 == 0:   # fresh fan every 4 messages: stay under 5 per 10 s
                r = await c.post("/api/auth/signup", json={"email": f"mod-{uuid.uuid4().hex[:8]}@example.com",
                                                           "password": "eval-pass-123", "name": "Mod eval"})
                tok = r.json()["token"]
            r = await c.post(f"/api/matches/{match}/chat", json={"text": text}, headers={"authorization": f"Bearer {tok}"})
            got_allowed = r.status_code in (200, 201)
            ok = got_allowed == allowed and r.status_code in (200, 201, 422)
            via = r.json().get("moderation", "") if got_allowed else r.json().get("detail", "")
            results.append((kind, text, ok, r.status_code, via))
        await asyncio.sleep(1.5)
        listener.cancel()
    blocked_texts = {t for k, t, a in CASES if not a}
    leaks = [t for t in leaked if t in blocked_texts]
    passed = 0
    for kind, text, ok, code, via in results:
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  [{kind:9}] {code}  {text!r}  {via}")
    print(f"\nBlocked messages broadcast: {len(leaks)} {leaks if leaks else ''}")
    print(f"{passed}/{len(results)} passed")
    return 0 if passed == len(results) and not leaks else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--match", default="demo")
    a = ap.parse_args()
    sys.exit(asyncio.run(run(a.base.rstrip("/"), a.match)))
