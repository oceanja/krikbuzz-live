"""Ball-by-ball T20 engine. Pure Python: no database, no network, no clock.

Two operations matter:
  * bowl(state, rng)  -> the next delivery (a plain dict), without changing state
  * apply(state, d)   -> state after that delivery

The live simulator, the restart path and the win-probability simulation all use
the same two functions, so a state rebuilt from stored balls is identical to
the live one.
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field

from .teams import Squad

OVERS = 20
BALLS_PER_OVER = 6
MAX_WICKETS = 10

# Over n (1-based) is bowled by bowlers[BOWLING_ROTATION[n - 1]].
# Each of the five bowlers gets exactly 4 overs and nobody bowls two in a row.
BOWLING_ROTATION = (0, 1, 0, 1, 2, 3, 2, 3, 4, 0, 4, 1, 2, 3, 4, 0, 1, 2, 3, 4)

WICKET_KINDS = ("caught", "bowled", "lbw", "run out", "stumped")
WICKET_WEIGHTS = (55, 18, 13, 8, 6)


@dataclass
class EngineState:
    batting_first: Squad
    batting_second: Squad
    innings: int = 1
    runs: int = 0
    wickets: int = 0
    legal_balls: int = 0          # legal balls in the current innings
    striker: str = ""
    non_striker: str = ""
    next_batter: int = 2          # index into the batting order
    first_innings_runs: int | None = None
    finished: bool = False
    result: str | None = None
    winner: str | None = None     # squad key, or None for a tie
    out_batters: set[str] = field(default_factory=set)

    @property
    def batting(self) -> Squad:
        return self.batting_first if self.innings == 1 else self.batting_second

    @property
    def bowling(self) -> Squad:
        return self.batting_second if self.innings == 1 else self.batting_first

    @property
    def current_over(self) -> int:
        """1-based number of the over the next delivery belongs to."""
        return self.legal_balls // BALLS_PER_OVER + 1

    @property
    def target(self) -> int | None:
        return None if self.first_innings_runs is None else self.first_innings_runs + 1

    def bowler_for(self, over: int) -> str:
        return self.bowling.bowlers[BOWLING_ROTATION[over - 1]]


def new_state(batting_first: Squad, batting_second: Squad) -> EngineState:
    s = EngineState(batting_first, batting_second)
    s.striker, s.non_striker = batting_first.players[0], batting_first.players[1]
    return s


# --- generating a delivery -------------------------------------------------

def _bat_weights(over: int, skill: float, chasing_hard: bool) -> list[float]:
    """Relative weights for 0,1,2,3,4,6 off the bat."""
    if over <= 6:            # powerplay: field up, more boundaries
        w = [36, 31, 8, 1, 17, 7]
    elif over >= 17:         # death overs: swing hard
        w = [27, 33, 10, 1, 17, 12]
    else:
        w = [33, 40, 10, 1, 11, 5]
    if chasing_hard:
        w[4] *= 1.25
        w[5] *= 1.35
    w[4] *= skill
    w[5] *= skill
    return w


def bowl(state: EngineState, rng: random.Random) -> dict:
    """Return the next delivery as a dict. Does not modify state."""
    over = state.current_over
    legal_in_over = state.legal_balls % BALLS_PER_OVER
    batter = state.striker
    pos = state.batting.players.index(batter)
    skill = max(0.55, 1.2 - 0.07 * pos)      # openers hit harder than the tail
    death = over >= 17

    chasing_hard = False
    if state.innings == 2 and state.target is not None:
        balls_left = OVERS * BALLS_PER_OVER - state.legal_balls
        need = state.target - state.runs
        chasing_hard = balls_left > 0 and need * 6 / balls_left > 9.5

    d = {
        "innings": state.innings,
        "over": over,
        "ball": legal_in_over + 1,   # shown as (over-1).ball; a wide shares the next ball's number
        "batter": batter,
        "non_striker": state.non_striker,
        "bowler": state.bowler_for(over),
        "runs": 0,
        "extras_type": None,
        "extras_runs": 0,
        "wicket": None,
        "is_legal": True,
    }

    r = rng.random()
    if r < 0.032:
        d.update(extras_type="wide", extras_runs=1, is_legal=False)
        return d
    if r < 0.040:
        d.update(extras_type="noball", extras_runs=1, is_legal=False)
        d["runs"] = rng.choices((0, 1, 2, 4, 6), (40, 35, 8, 12, 5))[0]
        return d

    wicket_p = 0.047 / skill * (1.3 if death else 1.0) * (1.2 if chasing_hard else 1.0)
    if rng.random() < wicket_p:
        kind = rng.choices(WICKET_KINDS, WICKET_WEIGHTS)[0]
        out = batter
        fielder = None
        if kind == "caught":
            fielder = rng.choice([p for p in state.bowling.players if p != d["bowler"]])
            if rng.random() < 0.12:
                fielder = d["bowler"]          # caught and bowled
        elif kind == "stumped":
            fielder = state.bowling.keeper
        elif kind == "run out":
            fielder = rng.choice(state.bowling.players)
            if rng.random() < 0.35:
                out = state.non_striker
        d["wicket"] = {"kind": kind, "playerOut": out, "fielder": fielder}
        return d

    if rng.random() < 0.028:
        d["extras_type"] = rng.choice(("bye", "legbye"))
        d["extras_runs"] = rng.choices((1, 2, 4), (70, 15, 15))[0]
        return d

    d["runs"] = rng.choices((0, 1, 2, 3, 4, 6), _bat_weights(over, skill, chasing_hard))[0]
    return d


# --- applying a delivery ---------------------------------------------------

def total_runs(d: dict) -> int:
    return d["runs"] + d["extras_runs"]


def _runs_run(d: dict) -> int:
    """Runs physically run between the wickets (decides strike rotation)."""
    t = d["extras_type"]
    if t == "wide":
        return d["extras_runs"] - 1
    if t in ("bye", "legbye"):
        return 0 if d["extras_runs"] == 4 else d["extras_runs"]
    return 0 if d["runs"] in (4, 6) else d["runs"]


def apply(state: EngineState, d: dict) -> bool:
    """Apply a delivery. Returns True if it ended the innings."""
    state.runs += total_runs(d)
    if d["is_legal"]:
        state.legal_balls += 1

    if d["wicket"]:
        state.wickets += 1
        out = d["wicket"]["playerOut"]
        state.out_batters.add(out)
        if state.wickets < MAX_WICKETS:
            new = state.batting.players[state.next_batter]
            state.next_batter += 1
            if out == state.striker:
                state.striker = new          # new batter takes strike
            else:
                state.non_striker = new
    elif _runs_run(d) % 2 == 1:
        state.striker, state.non_striker = state.non_striker, state.striker

    end_of_over = d["is_legal"] and state.legal_balls % BALLS_PER_OVER == 0
    innings_over = (
        state.wickets >= MAX_WICKETS
        or state.legal_balls >= OVERS * BALLS_PER_OVER
        or (state.innings == 2 and state.runs >= state.target)
    )
    if innings_over:
        _end_innings(state)
        return True
    if end_of_over:
        state.striker, state.non_striker = state.non_striker, state.striker
    return False


def _end_innings(state: EngineState) -> None:
    if state.innings == 1:
        state.first_innings_runs = state.runs
        state.innings = 2
        state.runs = state.wickets = state.legal_balls = 0
        state.next_batter = 2
        state.out_batters = set()
        state.striker = state.batting_second.players[0]
        state.non_striker = state.batting_second.players[1]
        return
    state.finished = True
    target = state.target
    if state.runs >= target:
        state.winner = state.batting_second.key
        left = MAX_WICKETS - state.wickets
        state.result = f"{state.batting_second.name} won by {left} wicket{'s' if left != 1 else ''}"
    elif state.runs == target - 1:
        state.winner = None
        state.result = "Match tied"
    else:
        state.winner = state.batting_first.key
        margin = target - 1 - state.runs
        state.result = f"{state.batting_first.name} won by {margin} run{'s' if margin != 1 else ''}"


# --- planning and simulation ----------------------------------------------

def plan_over(state: EngineState, rng: random.Random) -> list[dict]:
    """Deliveries for the rest of the current over (or until the innings ends).

    Works on a copy: the real state only changes when each ball is bowled.
    """
    s = copy.deepcopy(state)
    innings = s.innings
    out: list[dict] = []
    while True:
        d = bowl(s, rng)
        out.append(d)
        ended = apply(s, d)
        if ended or s.innings != innings or s.finished:
            break
        if d["is_legal"] and s.legal_balls % BALLS_PER_OVER == 0:
            break
    return out


def simulate_to_end(state: EngineState, rng: random.Random) -> str | None:
    """Play the match out from a copy of state. Returns the winner's key (None = tie)."""
    s = copy.deepcopy(state)
    while not s.finished:
        apply(s, bowl(s, rng))
    return s.winner


def win_probability(state: EngineState, sims: int = 300, seed: int | None = None) -> dict:
    """Share of simulated finishes each side wins. Ties are split evenly."""
    rng = random.Random(seed)
    a, b = state.batting_first.key, state.batting_second.key
    wins = {a: 0.0, b: 0.0}
    for _ in range(sims):
        w = simulate_to_end(state, rng)
        if w is None:
            wins[a] += 0.5
            wins[b] += 0.5
        else:
            wins[w] += 1
    return {k: round(100 * v / sims, 1) for k, v in wins.items()}
