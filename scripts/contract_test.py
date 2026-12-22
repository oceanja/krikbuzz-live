"""Contract tests: every endpoint, field name and status code the brief names,
run against a real server (local or the live link).

    python scripts/contract_test.py --base https://your-app.fly.dev \
        --admin-email admin@krikbuzz.live --admin-password '...'

Exit code 0 only if every check passes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid

import httpx
import websockets

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'' if ok else '  -> ' + detail}")
    return ok


def ws_url(base: str) -> str:
    return base.replace("https://", "wss://").replace("http://", "ws://")


async def new_fan(c: httpx.AsyncClient, tag: str) -> str:
    email = f"ct-{tag}-{uuid.uuid4().hex[:8]}@example.com"
    r = await c.post("/api/auth/signup", json={"email": email, "password": "contract-pass-1", "name": f"CT {tag}"})
    return r.json()["token"]


async def run(base: str, admin_email: str, admin_password: str) -> None:
    async with httpx.AsyncClient(base_url=base, timeout=20) as c:
        # ---- health
        r = await c.get("/api/health")
        check("GET /api/health -> {status: ok}", r.status_code == 200 and r.json() == {"status": "ok"}, r.text)

        # ---- auth
        email = f"ct-{uuid.uuid4().hex[:10]}@example.com"
        r = await c.post("/api/auth/signup", json={"email": email, "password": "contract-pass-1", "name": "Contract",
                                                   "role": "admin"})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        check("signup -> 2xx {token, user}", r.status_code in (200, 201) and "token" in body and "user" in body, r.text)
        check("signup ignores role from client", body.get("user", {}).get("role") == "fan", r.text)
        fan = body.get("token", "")
        r = await c.post("/api/auth/signup", json={"email": email.upper(), "password": "contract-pass-1", "name": "X"})
        check("signup duplicate email -> 409", r.status_code == 409, f"{r.status_code} {r.text}")
        r = await c.post("/api/auth/signup", json={"email": "not-an-email", "password": "1", "name": ""})
        check("signup bad input -> 422", r.status_code == 422, f"{r.status_code}")
        r = await c.post("/api/auth/login", json={"email": email, "password": "contract-pass-1"})
        check("login -> 200 {token, user}", r.status_code == 200 and {"token", "user"} <= set(r.json()), r.text)
        r = await c.post("/api/auth/login", json={"email": email, "password": "wrong-password"})
        check("login wrong password -> 401", r.status_code == 401, f"{r.status_code}")
        H = {"authorization": f"Bearer {fan}"}

        # ---- matches + balls
        r = await c.get("/api/matches")
        ids = [m.get("id") for m in r.json()] if r.status_code == 200 and isinstance(r.json(), list) else []
        check("GET /api/matches lists demo", "demo" in ids, r.text[:200])
        r = await c.get("/api/matches/demo")
        snap = r.json()
        last = snap["lastSeq"]
        r = await c.get(f"/api/matches/demo/balls?since={max(0, last - 10)}")
        balls = r.json().get("balls", [])
        seqs = [b["seq"] for b in balls]
        check("GET balls?since -> {balls:[...]} after since, in order",
              r.status_code == 200 and seqs == sorted(seqs) and all(s > last - 10 for s in seqs) and len(seqs) >= 1,
              str(seqs[:5]))
        check("ball has type=ball and integer seq", all(b["type"] == "ball" and isinstance(b["seq"], int) for b in balls))
        r = await c.get("/api/matches/no-such-match/balls?since=0")
        check("balls unknown match -> 404", r.status_code == 404, f"{r.status_code}")

        # overs count legal balls only
        legal_ok = True
        for b in balls:
            o = b["score"]["overs"]
            legal_ok &= int(o.split(".")[1]) < 6
        check("scoreboard overs never show .6 (legal balls only)", legal_ok)

        # ---- websocket: live
        async with websockets.connect(f"{ws_url(base)}/ws?matchId=demo") as ws:
            got = None
            t_end = time.time() + 6
            while time.time() < t_end:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=6))
                if m.get("type") == "ball":
                    got = m
                    break
            check("WS live: a ball arrives within 3 s cadence", got is not None and isinstance(got.get("seq"), int))
        # ---- websocket: replay
        r = await c.get("/api/matches/demo")
        last = r.json()["lastSeq"]
        since = max(0, last - 5)
        async with websockets.connect(f"{ws_url(base)}/ws?matchId=demo&since={since}") as ws:
            received: list[int] = []
            t_end = time.time() + 8
            while time.time() < t_end and len(received) < 8:
                m = json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
                if m.get("type") == "ball":
                    received.append(m["seq"])
            expected = list(range(since + 1, since + 1 + len(received)))
            check("WS replay: missed balls first, in order, no gaps or duplicates",
                  len(received) >= 6 and received == expected, f"{received}")

        # ---- simulate: roles enforced on server
        r = await c.post("/api/matches/demo/simulate")
        check("simulate without token -> 401", r.status_code == 401, f"{r.status_code}")
        r = await c.post("/api/matches/demo/simulate", headers=H)
        check("simulate as fan -> 403", r.status_code == 403, f"{r.status_code}")
        if admin_email:
            r = await c.post("/api/auth/login", json={"email": admin_email, "password": admin_password})
            if check("admin login", r.status_code == 200 and r.json()["user"]["role"] == "admin", r.text):
                A = {"authorization": f"Bearer {r.json()['token']}"}
                r = await c.post("/api/matches/demo/simulate", headers=A, json={"action": "status"})
                check("simulate as admin -> 200", r.status_code == 200, r.text[:200])

        # ---- predictions
        r = await c.post("/api/matches/demo/predictions", json={"innings": 1, "over": 1, "bucket": "0-5"})
        check("prediction without token -> 401", r.status_code == 401, f"{r.status_code}")
        win = (await c.get("/api/matches/demo")).json()["predictionWindow"]
        P = {"innings": win["innings"], "over": win["over"], "bucket": "6-10"}
        fan2 = await new_fan(c, "race")
        H2 = {"authorization": f"Bearer {fan2}"}
        rs = await asyncio.gather(*[c.post("/api/matches/demo/predictions", json=P, headers=H2) for _ in range(20)])
        codes = sorted(x.status_code for x in rs)
        ok = codes.count(201) + codes.count(200)
        if ok == 0 and all(x == 409 for x in codes):
            check("20 identical predictions store exactly 1 (window moved; retry)", False, "window closed mid-test")
        else:
            check("20 identical predictions at once -> exactly one stored, rest 409",
                  ok == 1 and codes.count(409) == 19, str(codes))
        r = await c.post("/api/matches/demo/predictions", json={**P, "bucket": "nine"}, headers=H)
        check("prediction bad bucket -> 422", r.status_code == 422, f"{r.status_code}")
        snap = (await c.get("/api/matches/demo")).json()
        cur = snap.get("currentOver") or {"innings": 1, "over": 1}
        r = await c.post("/api/matches/demo/predictions",
                         json={"innings": cur["innings"], "over": cur["over"], "bucket": "0-5"}, headers=H)
        check("prediction for an over already started -> 409 locked", r.status_code == 409, f"{r.status_code} {r.text}")
        r = await c.get("/api/matches/demo/leaderboard")
        check("GET leaderboard -> 200", r.status_code == 200, f"{r.status_code}")
        r = await c.get("/api/matches/no-such-match/leaderboard")
        check("leaderboard unknown match -> 404", r.status_code == 404, f"{r.status_code}")

        # ---- chat
        fan3 = await new_fan(c, "chat")
        H3 = {"authorization": f"Bearer {fan3}"}
        codes = []
        for i in range(6):
            r = await c.post("/api/matches/demo/chat", json={"text": f"what a match, message {i + 1}"}, headers=H3)
            codes.append(r.status_code)
        check("chat: 5 messages ok, 6th -> 429", all(x in (200, 201) for x in codes[:5]) and codes[5] == 429, str(codes))
        fan4 = await new_fan(c, "abuse")
        H4 = {"authorization": f"Bearer {fan4}"}
        async with websockets.connect(f"{ws_url(base)}/ws?matchId=demo") as ws:
            r1 = await c.post("/api/matches/demo/chat", json={"text": "you are a f.u.c.k.i.n.g idiot"}, headers=H4)
            r2 = await c.post("/api/matches/demo/chat", json={"text": "tu chutiya hai bc"}, headers=H4)
            leaked = False
            t_end = time.time() + 3
            while time.time() < t_end:
                try:
                    m = json.loads(await asyncio.wait_for(ws.recv(), timeout=1))
                except asyncio.TimeoutError:
                    continue
                if m.get("type") == "chat" and m.get("userId") is not None and ("idiot" in m.get("text", "")
                                                                                  or "chutiya" in m.get("text", "")):
                    leaked = True
            check("chat abuse (English) -> 422", r1.status_code == 422, f"{r1.status_code}")
            check("chat abuse (Hinglish) -> 422", r2.status_code == 422, f"{r2.status_code}")
            check("blocked chat never broadcast", not leaked)
        r = await c.post("/api/matches/demo/chat", json={"text": "hi"})
        check("chat without token -> 401", r.status_code == 401, f"{r.status_code}")

        # ---- ask
        fan5 = await new_fan(c, "ask")
        H5 = {"authorization": f"Bearer {fan5}"}
        r = await c.post("/api/matches/demo/ask", json={"question": "Who is the top scorer?"}, headers=H5)
        check("ask -> 200 {answer}", r.status_code == 200 and isinstance(r.json().get("answer"), str), r.text[:200])
        r = await c.post("/api/matches/demo/ask", json={"question": "Who will win the toss tomorrow?"}, headers=H5)
        check("ask out of scope -> refused", r.status_code == 200 and r.json().get("answerable") is False, r.text[:200])
        r = await c.post("/api/matches/demo/ask", json={"question": "   "}, headers=H5)
        check("ask empty -> 422", r.status_code == 422, f"{r.status_code}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8000")
    ap.add_argument("--admin-email", default="")
    ap.add_argument("--admin-password", default="")
    a = ap.parse_args()
    asyncio.run(run(a.base.rstrip("/"), a.admin_email, a.admin_password))
    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
