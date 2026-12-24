"""The match runner: bowls one ball every interval, forever, for each live match.

Per ball, in this order:
  1. if this is the first delivery of an over: lock that over for predictions and
     open the next one (one transaction on the match row), THEN generate the over;
  2. save the ball to Postgres (seq = last_seq + 1, checked in the same UPDATE);
  3. publish it to every fan;
  4. off the hot path: commentary, scoring, summaries, win probability.

Because the over is generated only after its predictions are locked, nobody - not
even the server - knows an over's result while predictions for it are open.
The planned deliveries and their AI lines live only in this object's memory;
they never appear in a response, a log or a socket message before they are bowled.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import random
import time
from datetime import datetime, timezone

from .ai import commentary as comm
from .ai.summary import pick_highlights, write_summary
from .balls import ball_message
from .cricket import engine
from .cricket.scoring import InningsTally, overs_str, prediction_points, run_rate, BUCKETS
from .cricket.teams import SQUADS
from .metrics import metrics

log = logging.getLogger("krikbuzz.sim")

LEADERBOARD_SQL = """
SELECT u.id AS user_id, u.name, SUM(p.points)::int AS points, COUNT(*)::int AS predictions,
       COUNT(*) FILTER (WHERE p.points = 10)::int AS exact,
       RANK() OVER (ORDER BY SUM(p.points) DESC)::int AS rank
FROM predictions p JOIN users u ON u.id = p.user_id
WHERE p.match_id = $1 AND p.status = 'scored'
GROUP BY u.id, u.name
ORDER BY points DESC, exact DESC, u.name
"""


def successor(run: int, innings: int, over: int) -> tuple[int, int, int]:
    """The over whose predictions open when (innings, over) starts."""
    if over < engine.OVERS:
        return run, innings, over + 1
    if innings == 1:
        return run, 2, 1
    return run + 1, 1, 1


class Runner:
    def __init__(self, ctx, match_id: str) -> None:
        self.ctx = ctx                    # AppContext: pool, hub, ai, settings
        self.match_id = match_id
        self.task: asyncio.Task | None = None
        self.running = False
        self.leader_conn = None
        self.rng = random.Random()
        self.title = ""
        self.interval = ctx.settings.ball_interval_ms / 1000
        self.loop_forever = False
        self.status = "live"
        self.last_seq = 0
        self.run_no = 0
        self.state: engine.EngineState | None = None
        self.tallies: dict[int, InningsTally] = {}
        self.run_balls: list[dict] = []
        self.plan: list[dict] = []
        self.plan_index = 0
        self.plan_lines: asyncio.Task | None = None
        self.last_key: tuple[int, int] | None = None
        self.open_window: tuple[int, int, int] | None = None
        self.win_prob: dict | None = None
        self.win_history: list[dict] = []
        self.result: str | None = None
        self.players: list[str] = []
        self.squads: tuple[str, str] = ("bolts", "monsoons")
        self.bg: set[asyncio.Task] = set()
        self.last_ball_at = 0.0
        self.recent_templates: list[str] = []
        self._save_q: asyncio.Queue = asyncio.Queue()
        self._saver: asyncio.Task | None = None

    # ------------------------------------------------------------ lifecycle

    @property
    def pool(self):
        return self.ctx.pool

    @property
    def hub(self):
        return self.ctx.hub

    def _spawn(self, coro) -> None:
        t = asyncio.create_task(coro)
        self.bg.add(t)
        t.add_done_callback(self._done)

    def _done(self, t: asyncio.Task) -> None:
        self.bg.discard(t)
        if not t.cancelled() and t.exception():
            log.error("background task failed", exc_info=t.exception())
            metrics.counters["sim.bg_errors"] += 1

    def start(self) -> None:
        if self.task and not self.task.done():
            return
        self.running = True
        self.task = asyncio.create_task(self._loop())
        self._saver = asyncio.create_task(self._save_worker())

    async def stop(self) -> None:
        self.running = False
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        if self._saver and not self._saver.done():
            self._saver.cancel()
            try:
                await self._saver
            except (asyncio.CancelledError, Exception):
                pass
        await self._release_leader()

    async def _acquire_leader(self) -> None:
        """Only one simulator per match across all instances (G1): a Postgres advisory lock."""
        while self.running:
            conn = await self.pool.acquire()
            got = await conn.fetchval("SELECT pg_try_advisory_lock(hashtext('sim:' || $1))", self.match_id)
            if got:
                self.leader_conn = conn
                return
            await self.pool.release(conn)
            await asyncio.sleep(5)

    async def _release_leader(self) -> None:
        if self.leader_conn is not None:
            try:
                await self.leader_conn.execute("SELECT pg_advisory_unlock(hashtext('sim:' || $1))", self.match_id)
                await self.pool.release(self.leader_conn)
            except Exception:
                pass
            self.leader_conn = None

    async def _loop(self) -> None:
        await self._acquire_leader()
        await self.bootstrap()
        loop = asyncio.get_running_loop()
        next_t = loop.time()
        while self.running:
            try:
                await self.step()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("simulator step failed for %s; reloading state", self.match_id)
                metrics.counters["sim.step_errors"] += 1
                await asyncio.sleep(0.5)
                try:
                    await self.bootstrap()
                except Exception:
                    log.exception("bootstrap failed")
            if not self.running:
                break
            next_t += self.interval
            delay = next_t - loop.time()
            if delay < -self.interval:       # fell far behind (e.g. DB outage): don't burst
                next_t = loop.time()
                delay = 0
            await asyncio.sleep(max(0.0, delay))

    # ------------------------------------------------------------ state

    async def bootstrap(self) -> None:
        """Rebuild everything from Postgres, so a restart carries on from the last stored ball."""
        m = await self.pool.fetchrow("SELECT * FROM matches WHERE id = $1", self.match_id)
        self.title = m["title"]
        self.interval = m["interval_ms"] / 1000
        self.loop_forever = m["loop_forever"]
        self.status = m["status"]
        self.last_seq = m["last_seq"]
        self.squads = (m["team_a"], m["team_b"])
        self.players = [p for k in self.squads for p in SQUADS[k].players]
        self.open_window = (m["open_run"], m["open_innings"], m["open_over"]) if m["open_run"] else None
        self.plan, self.plan_index, self.plan_lines = [], 0, None
        if m["run_no"] == 0:
            self.run_no = 0
            self.state = None
            return
        self.run_no = m["run_no"]
        run = await self.pool.fetchrow(
            "SELECT * FROM match_runs WHERE match_id = $1 AND run_no = $2", self.match_id, self.run_no)
        self._reset_run(run["bat_first"], run["bat_second"])
        self.result = run["result"]
        rows = await self.pool.fetch(
            "SELECT * FROM balls WHERE match_id = $1 AND run_no = $2 ORDER BY seq", self.match_id, self.run_no)
        for r in rows:
            d = dict(r)
            engine.apply(self.state, d)
            self.tallies[d["innings"]].add(d)
            self.run_balls.append(d)
        if rows:
            self.last_key = (rows[-1]["innings"], rows[-1]["over"])

    def _reset_run(self, bat_first: str, bat_second: str) -> None:
        a, b = SQUADS[bat_first], SQUADS[bat_second]
        self.state = engine.new_state(a, b)
        self.tallies = {1: InningsTally(1, a.name, b.name), 2: InningsTally(2, b.name, a.name)}
        self.run_balls = []
        self.last_key = None
        self.plan, self.plan_index, self.plan_lines = [], 0, None
        self.win_prob = None
        self.win_history = []
        self.result = None

    async def new_run(self) -> None:
        """Start the next loop of this match immediately: there is no break between matches."""
        first, second = self.squads if self.rng.random() < 0.5 else self.squads[::-1]
        run_no = self.run_no + 1
        async with self.pool.acquire() as c, c.transaction():
            await c.execute("UPDATE matches SET run_no = $2, status = 'live', updated_at = now() WHERE id = $1",
                            self.match_id, run_no)
            await c.execute(
                """INSERT INTO match_runs (match_id, run_no, bat_first, bat_second) VALUES ($1, $2, $3, $4)
                   ON CONFLICT DO NOTHING""", self.match_id, run_no, first, second)
            if self.open_window is None or self.open_window[0] != run_no:
                await c.execute("UPDATE matches SET open_run=$2, open_innings=1, open_over=1 WHERE id=$1",
                                self.match_id, run_no)
                self.open_window = (run_no, 1, 1)
        self.run_no = run_no
        self.status = "live"
        self._reset_run(first, second)
        await self.hub.publish(self.match_id, {
            "type": "match_start", "runNo": run_no, "title": self.title,
            "battingFirst": self._team(first), "battingSecond": self._team(second),
        })
        await self.hub.publish(self.match_id, {"type": "prediction_window", "runNo": run_no,
                                               "innings": 1, "over": 1, "state": "open"})
        self._spawn(self.update_win_prob(label="Start"))

    @staticmethod
    def _team(key: str) -> dict:
        s = SQUADS[key]
        return {"key": s.key, "name": s.name, "short": s.short}

    # ------------------------------------------------------------ bowling

    async def step(self) -> None:
        if self.state is None or self.state.finished:
            if self.state is not None and not self.loop_forever:
                await self._finish_match()
                return
            await self.new_run()
        s = self.state
        key = (s.innings, s.current_over)
        if not self.plan:
            if key != self.last_key:
                await self.lock_over(*key)
            # Generated only now, after the lock: the result cannot leak into open predictions.
            self.plan = engine.plan_over(s, self.rng)
            self.plan_index = 0
            self.plan_lines = None
            if self.hub.count(self.match_id) > 0 and self.ctx.ai.has_budget("commentary"):
                self.plan_lines = asyncio.create_task(comm.write_over(self.ctx.ai, list(self.plan)))
        d = self.plan.pop(0)
        idx = self.plan_index
        self.plan_index += 1
        await self.bowl(d, idx, self.plan_lines)

    async def lock_over(self, innings: int, over: int) -> None:
        nxt = successor(self.run_no, innings, over)
        async with self.pool.acquire() as c, c.transaction():
            # The same row a prediction request locks (FOR SHARE): one always finishes before the other.
            await c.execute("SELECT 1 FROM matches WHERE id = $1 FOR UPDATE", self.match_id)
            await c.execute("UPDATE matches SET open_run=$2, open_innings=$3, open_over=$4 WHERE id=$1",
                            self.match_id, *nxt)
        self.open_window = nxt
        await self.hub.publish(self.match_id, {"type": "prediction_window", "runNo": self.run_no,
                                               "innings": innings, "over": over, "state": "locked"})
        await self.hub.publish(self.match_id, {"type": "prediction_window", "runNo": nxt[0],
                                               "innings": nxt[1], "over": nxt[2], "state": "open"})

    def _board(self, d: dict, tally: InningsTally) -> dict:
        s = self.state
        same = not s.finished and s.innings == d["innings"]
        bw = tally.bowlers[d["bowler"]]
        board = {
            "battingTeam": tally.batting_team,
            "bowlingTeam": tally.bowling_team,
            "bowler": {"name": bw.name, "overs": overs_str(bw.legal), "runs": bw.runs, "wickets": bw.wickets},
            "partnership": {"runs": tally.partnership_runs, "balls": tally.partnership_balls},
            "inningsOver": not same,
            "striker": None,
            "nonStriker": None,
        }
        if same:
            for k, name in (("striker", s.striker), ("nonStriker", s.non_striker)):
                b = tally.batters.get(name)
                board[k] = {"name": name, "runs": b.runs if b else 0, "balls": b.balls if b else 0,
                            "fours": b.fours if b else 0, "sixes": b.sixes if b else 0}
        if d["innings"] == 2:
            target = self.tallies[1].runs + 1
            need = max(0, target - tally.runs)
            left = engine.OVERS * 6 - tally.legal
            board.update(target=target, need=need, ballsLeft=left,
                         requiredRate=round(need * 6 / left, 2) if left else None)
        return board

    async def _save_worker(self) -> None:
        """Single background worker that persists balls to DB in order, keeping the hot path fast."""
        while True:
            try:
                item = await asyncio.wait_for(self._save_q.get(), timeout=2.0)
            except asyncio.TimeoutError:
                if not self.running:
                    return
                continue
            except asyncio.CancelledError:
                return
            try:
                await self._do_save(item)
            except Exception:
                log.exception("ball save failed seq=%s", item.get("seq"))
                metrics.counters["sim.save_errors"] += 1
            finally:
                self._save_q.task_done()

    async def _do_save(self, item: dict) -> None:
        seq = item["seq"]
        ball = item["ball"]
        d = item["d"]
        innings = item["innings"]
        over = item["over"]
        created = item["created"]
        run_no = item["run_no"]
        is_first = item["is_first"]
        t_db = time.perf_counter()
        async with self.pool.acquire() as c, c.transaction():
            # GREATEST guards against stale bootstrap reads at startup (Neon replication lag).
            # Advisory lock already guarantees single-writer; the WHERE check is redundant.
            await c.execute(
                "UPDATE matches SET last_seq = GREATEST(last_seq, $2), updated_at = now() WHERE id = $1",
                self.match_id, seq)
            await c.execute(
                """INSERT INTO balls (match_id, seq, run_no, innings, over, ball, batter, non_striker, bowler,
                       runs, extras_type, extras_runs, wicket, is_legal, score_runs, score_wkts, legal_balls,
                       board, created_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19)
                   ON CONFLICT (match_id, seq) DO NOTHING""",
                self.match_id, seq, run_no, innings, over, d["ball"], d["batter"], d["non_striker"],
                d["bowler"], d["runs"], d["extras_type"], d["extras_runs"], d["wicket"], d["is_legal"],
                ball["score_runs"], ball["score_wkts"], ball["legal_balls"], ball["board"], created)
            if is_first:
                await c.execute("UPDATE match_runs SET first_seq = $3 WHERE match_id=$1 AND run_no=$2",
                                self.match_id, run_no, seq)
        metrics.save_ms.append((time.perf_counter() - t_db) * 1000)

    async def bowl(self, d: dict, idx: int, lines_task) -> None:
        created = datetime.now(timezone.utc)
        t0 = time.time()
        seq = self.last_seq + 1
        innings, over = d["innings"], d["over"]
        ball = {**d, "match_id": self.match_id, "seq": seq, "run_no": self.run_no, "created_at": created}

        tally = self.tallies[innings]
        tally.add(ball)
        ended = engine.apply(self.state, d)
        ball.update(score_runs=tally.runs, score_wkts=tally.wickets, legal_balls=tally.legal,
                    board=self._board(d, tally))

        is_first = not self.run_balls

        # Update in-memory state immediately.
        self.last_seq = seq
        self.last_key = (innings, over)
        self.run_balls.append(ball)
        self.last_ball_at = time.time()
        metrics.ball_bowled(self.match_id)

        # 1. Send immediately — DB save is handled off the hot path by _save_worker.
        await self.hub.publish(self.match_id, ball_message(ball), created=t0)

        # 2. Enqueue DB save (worker persists balls sequentially, preserving seq ordering).
        self._save_q.put_nowait({"seq": seq, "ball": ball, "d": d, "innings": innings, "over": over,
                                  "created": created, "run_no": self.run_no, "is_first": is_first})

        # 3. Everything else stays off the ball's path.
        self._spawn(self.emit_commentary(ball, idx, lines_task))
        over_done = (d["is_legal"] and tally.legal % 6 == 0) or ended
        if over_done:
            self._spawn(self.score_over(self.run_no, innings, over))
        if ended:
            await self.close_innings_window(innings)
            self._spawn(self.end_innings(innings, copy.deepcopy(tally),
                                         [b for b in self.run_balls if b["innings"] == innings],
                                         self.state.finished, self.state.result, self.state.winner, self.run_no))
            if innings == 1:
                self._spawn(self.update_win_prob(label="Innings break"))
        elif over_done:
            self._spawn(self.update_win_prob(label=f"{innings}:{over}"))

    async def close_innings_window(self, innings: int) -> None:
        """An innings that ends early leaves an open window for an over that will never be bowled:
        void those predictions and open the first over of what comes next."""
        nxt = (self.run_no, 2, 1) if innings == 1 else (self.run_no + 1, 1, 1)
        if self.open_window == nxt:
            return
        old = self.open_window
        async with self.pool.acquire() as c, c.transaction():
            await c.execute("SELECT 1 FROM matches WHERE id = $1 FOR UPDATE", self.match_id)
            if old:
                await c.execute(
                    """UPDATE predictions SET status='void', points=0, scored_at=now()
                       WHERE match_id=$1 AND run_no=$2 AND innings=$3 AND over=$4 AND status='pending'""",
                    self.match_id, *old)
            await c.execute("UPDATE matches SET open_run=$2, open_innings=$3, open_over=$4 WHERE id=$1",
                            self.match_id, *nxt)
        self.open_window = nxt
        if old:
            await self.hub.publish(self.match_id, {"type": "prediction_window", "runNo": old[0], "innings": old[1],
                                                   "over": old[2], "state": "void"})
        await self.hub.publish(self.match_id, {"type": "prediction_window", "runNo": nxt[0], "innings": nxt[1],
                                               "over": nxt[2], "state": "open"})

    # ------------------------------------------------------------ off the hot path

    async def emit_commentary(self, ball: dict, idx: int, lines_task) -> None:
        line, source = None, "fallback"
        if lines_task is not None:
            try:
                lines = await asyncio.wait_for(asyncio.shield(lines_task), timeout=2.0)
            except Exception:
                lines = None
            raw = lines[idx] if lines and idx < len(lines) else None
            if raw and comm.validate_line(raw, ball, self.players):
                line, source = raw, "ai"
            elif raw:
                metrics.counters["commentary.rejected"] += 1
        if not line:
            line = comm.bank_line(ball, self.rng, self.recent_templates)
        metrics.counters[f"commentary.{source}"] += 1
        await self.pool.execute(
            "INSERT INTO commentary (match_id, ball_seq, text, source) VALUES ($1,$2,$3,$4) ON CONFLICT DO NOTHING",
            self.match_id, ball["seq"], line, source)
        await self.hub.publish(self.match_id, {"type": "commentary", "ballSeq": ball["seq"], "text": line,
                                               "source": source})

    async def score_over(self, run_no: int, innings: int, over: int) -> None:
        # Use in-memory run_balls: the save queue may not have written the last ball yet.
        runs = sum(
            b["runs"] + (b.get("extras_runs") or 0)
            for b in self.run_balls
            if b["run_no"] == run_no and b["innings"] == innings and b["over"] == over
        )
        pts = [prediction_points(b, runs) for b in BUCKETS]
        # status='pending' makes this idempotent: a retry can never add points twice.
        scored = await self.pool.fetch(
            """UPDATE predictions SET status='scored', over_runs=$5::int, scored_at=now(),
                   points = CASE bucket WHEN '0-5' THEN $6::int WHEN '6-10' THEN $7::int ELSE $8::int END
               WHERE match_id=$1 AND run_no=$2 AND innings=$3 AND over=$4 AND status='pending'
               RETURNING user_id, points""", self.match_id, run_no, innings, over, runs, *pts)
        from .cricket.scoring import bucket_for_runs
        await self.hub.publish(self.match_id, {
            "type": "over_result", "runNo": run_no, "innings": innings, "over": over, "runs": runs,
            "bucket": bucket_for_runs(runs), "predictionsScored": len(scored),
        })
        if scored:
            rows = await self.pool.fetch(LEADERBOARD_SQL + " LIMIT 10", self.match_id)
            await self.hub.publish(self.match_id, {"type": "leaderboard", "innings": innings, "over": over,
                                                   "top": [dict(r) for r in rows]})

    async def end_innings(self, innings, tally, balls, finished, result, winner, run_no) -> None:
        hl = pick_highlights(tally, balls)
        target = tally.runs + 1 if innings == 1 else None
        text, source = await write_summary(self.ctx.ai, tally.batting_team, tally, hl, self.players,
                                           None if innings == 1 else self.tallies_target(balls), result)
        totals = {"team": tally.batting_team, "runs": tally.runs, "wickets": tally.wickets,
                  "overs": overs_str(tally.legal), "runRate": run_rate(tally.runs, tally.legal)}
        highlights = [{k: h[k] for k in ("title", "text", "seqs")} for h in hl]
        await self.pool.execute(
            """INSERT INTO innings_summaries (match_id, run_no, innings, totals, highlights, text, source)
               VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT DO NOTHING""",
            self.match_id, run_no, innings, totals, highlights, text, source)
        await self.pool.execute(
            f"UPDATE match_runs SET innings{innings} = $3 WHERE match_id=$1 AND run_no=$2",
            self.match_id, run_no, totals)
        await self.hub.publish(self.match_id, {
            "type": "innings_summary", "runNo": run_no, "innings": innings, "totals": totals,
            "highlights": highlights, "text": text, "source": source, "target": target,
        })
        if finished:
            await self.pool.execute(
                "UPDATE match_runs SET result=$3, winner=$4, ended_at=now() WHERE match_id=$1 AND run_no=$2",
                self.match_id, run_no, result, winner)
            self.result = result
            await self.hub.publish(self.match_id, {"type": "match_end", "runNo": run_no, "result": result,
                                                   "winner": winner})

    @staticmethod
    def tallies_target(balls: list[dict]) -> int | None:
        b = balls[-1]["board"] if balls else {}
        return b.get("target")

    async def update_win_prob(self, label: str) -> None:
        if self.state is None or self.state.finished:
            return
        snap = copy.deepcopy(self.state)
        run_no = self.run_no
        t0 = time.perf_counter()
        probs = await asyncio.to_thread(engine.win_probability, snap, 300)
        if run_no != self.run_no:
            return
        self.win_prob = {"runNo": run_no, "teams": probs, "sims": 300, "after": overs_str(snap.legal_balls),
                         "innings": snap.innings, "label": label,
                         "ms": round((time.perf_counter() - t0) * 1000)}
        self.win_history.append({"innings": snap.innings, "overs": overs_str(snap.legal_balls), **probs})
        await self.hub.publish(self.match_id, {"type": "win_probability", **self.win_prob})

    async def _finish_match(self) -> None:
        self.running = False
        self.status = "finished"
        await self.pool.execute("UPDATE matches SET status='finished', updated_at=now() WHERE id=$1", self.match_id)
        await self.hub.publish(self.match_id, {"type": "simulator", "state": "finished"})

    # ------------------------------------------------------------ read models

    def current_over_balls(self) -> list[dict]:
        if not self.run_balls:
            return []
        last = self.run_balls[-1]
        return [ball_message(b) for b in self.run_balls
                if b["innings"] == last["innings"] and b["over"] == last["over"]]

    def snapshot(self) -> dict:
        s = self.state
        last = self.run_balls[-1] if self.run_balls else None
        out = {
            "id": self.match_id,
            "title": self.title,
            "status": self.status if self.running or self.status != "live" else "stopped",
            "loop": self.loop_forever,
            "intervalMs": int(self.interval * 1000),
            "runNo": self.run_no,
            "lastSeq": self.last_seq,
            "runStartSeq": self.run_balls[0]["seq"] if self.run_balls else self.last_seq + 1,
            "watching": self.hub.count(self.match_id),
            "teams": [self._team(k) for k in self.squads],
            "result": self.result,
            "winProbability": self.win_prob,
            "winHistory": self.win_history[-45:],
        }
        if s is None:
            return out | {"innings": None, "score": None}
        out.update({
            "battingFirst": self._team(s.batting_first.key),
            "battingSecond": self._team(s.batting_second.key),
            "innings": s.innings if not s.finished else 2,
            "innings1": self.tallies[1].summary() | {"team": self.tallies[1].batting_team},
            "innings2": self.tallies[2].summary() | {"team": self.tallies[2].batting_team} if self.tallies[2].legal or
                        self.tallies[2].runs or s.innings == 2 else None,
            "board": last["board"] if last else None,
            "thisOver": self.current_over_balls(),
            "lastBall": ball_message(last) if last else None,
            # The over being bowled = the over of the latest ball (it has started, so it is locked).
            "currentOver": {"innings": self.last_key[0], "over": self.last_key[1]} if self.last_key else None,
            "nextBall": {"innings": s.innings, "over": s.current_over} if not s.finished else None,
            "ballsLeftInOver": (6 - s.legal_balls % 6) if not s.finished else 0,
        })
        cur = self.tallies[out["innings"]]
        out["score"] = cur.summary() | {"team": cur.batting_team}
        if self.open_window and not (s.finished and not self.loop_forever):
            r, i, o = self.open_window
            out["predictionWindow"] = {"runNo": r, "innings": i, "over": o, "state": "open",
                                       "locksWhen": f"when over {o} of innings {i} starts"}
        return out

    def admin_state(self) -> dict:
        snap = self.snapshot()
        return {"matchId": self.match_id, "running": self.running, "status": snap["status"],
                "intervalMs": snap["intervalMs"], "loop": self.loop_forever, "runNo": self.run_no,
                "lastSeq": self.last_seq, "innings": snap.get("innings"), "score": snap.get("score"),
                "currentOver": snap.get("currentOver"), "predictionWindow": snap.get("predictionWindow"),
                "result": self.result}
