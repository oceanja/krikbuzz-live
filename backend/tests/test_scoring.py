"""Scoring rules: wides, no-balls, byes, last-ball wickets, all out, over changes, bucket edges."""
import random

import pytest

from app.cricket import engine
from app.cricket.scoring import (InningsTally, bowler_conceded, bucket_for_runs, build_scorecard, overs_str,
                                 prediction_points, run_rate)
from app.cricket.teams import SQUADS


def ball(**kw):
    d = {"innings": 1, "over": 1, "ball": 1, "batter": "R. Malhotra", "non_striker": "A. Sen",
         "bowler": "T. Fernando", "runs": 0, "extras_type": None, "extras_runs": 0, "wicket": None, "is_legal": True}
    d.update(kw)
    return d


def fresh():
    return engine.new_state(SQUADS["bolts"], SQUADS["monsoons"])


# ---------------------------------------------------------------- buckets and points

@pytest.mark.parametrize("runs,bucket", [(0, "0-5"), (5, "0-5"), (6, "6-10"), (10, "6-10"), (11, "11+"), (36, "11+")])
def test_bucket_edges(runs, bucket):
    assert bucket_for_runs(runs) == bucket


@pytest.mark.parametrize("runs,expected", [(4, (10, 3, 0)), (8, (3, 10, 3)), (15, (0, 3, 10))])
def test_points_table_from_prd(runs, expected):
    assert tuple(prediction_points(b, runs) for b in ("0-5", "6-10", "11+")) == expected


@pytest.mark.parametrize("runs", [5, 6, 10, 11])
def test_points_at_every_edge(runs):
    right = bucket_for_runs(runs)
    assert prediction_points(right, runs) == 10


# ---------------------------------------------------------------- overs and extras

def test_overs_string_counts_legal_balls():
    assert overs_str(0) == "0.0"
    assert overs_str(5) == "0.5"
    assert overs_str(6) == "1.0"
    assert overs_str(39) == "6.3"


def test_wide_adds_a_run_but_no_ball():
    s = fresh()
    engine.apply(s, ball(extras_type="wide", extras_runs=1, is_legal=False))
    assert (s.runs, s.legal_balls) == (1, 0)
    t = InningsTally(1)
    t.add({**ball(extras_type="wide", extras_runs=1, is_legal=False), "seq": 1})
    assert t.legal == 0 and t.runs == 1 and t.batters["R. Malhotra"].balls == 0
    assert t.bowlers["T. Fernando"].runs == 1


def test_noball_counts_bat_runs_and_penalty_but_no_legal_ball():
    s = fresh()
    engine.apply(s, ball(extras_type="noball", extras_runs=1, runs=4, is_legal=False))
    assert (s.runs, s.legal_balls) == (5, 0)
    t = InningsTally(1)
    t.add({**ball(extras_type="noball", extras_runs=1, runs=4, is_legal=False), "seq": 1})
    assert t.batters["R. Malhotra"].runs == 4 and t.batters["R. Malhotra"].balls == 1  # a no-ball is faced
    assert t.bowlers["T. Fernando"].runs == 5


def test_byes_count_for_team_not_batter_or_bowler():
    b = ball(extras_type="bye", extras_runs=2)
    assert bowler_conceded(b) == 0
    t = InningsTally(1)
    t.add({**b, "seq": 1})
    assert t.runs == 2 and t.batters["R. Malhotra"].runs == 0 and t.batters["R. Malhotra"].balls == 1
    s = fresh()
    engine.apply(s, b)
    assert s.striker == "R. Malhotra"           # 2 byes: they ran two, strike unchanged


def test_odd_runs_rotate_strike_and_over_end_swaps():
    s = fresh()
    engine.apply(s, ball(runs=1))
    assert s.striker == "A. Sen"
    for i in range(5):
        engine.apply(s, ball(runs=0, batter=s.striker, non_striker=s.non_striker))
    assert s.legal_balls == 6
    assert s.striker == "R. Malhotra"           # end of over swap
    assert s.current_over == 2


def test_last_ball_wicket_new_batter_and_over_change():
    s = fresh()
    for _ in range(5):
        engine.apply(s, ball())
    engine.apply(s, ball(wicket={"kind": "bowled", "playerOut": "R. Malhotra", "fielder": None}))
    assert s.wickets == 1 and s.legal_balls == 6
    # New batter (K. Iyer) came in on strike, then the over ended and strike swapped.
    assert s.striker == "A. Sen" and s.non_striker == "K. Iyer"


def test_run_out_wicket_not_credited_to_bowler():
    t = InningsTally(1)
    t.add({**ball(wicket={"kind": "run out", "playerOut": "A. Sen", "fielder": "B. Joseph"}), "seq": 1})
    assert t.wickets == 1 and t.bowlers["T. Fernando"].wickets == 0
    assert t.batters["A. Sen"].out


def test_all_out_ends_innings():
    s = fresh()
    for i in range(10):
        engine.apply(s, ball(batter=s.striker, non_striker=s.non_striker,
                             wicket={"kind": "bowled", "playerOut": s.striker, "fielder": None}))
    assert s.innings == 2 and s.first_innings_runs == 0
    assert s.striker == "A. Nair"


def test_chase_ends_when_target_passed():
    s = fresh()
    s.first_innings_runs, s.innings = 3, 2
    s.striker, s.non_striker = "A. Nair", "J. Thomas"
    engine.apply(s, ball(innings=2, batter="A. Nair", non_striker="J. Thomas", bowler="M. Ghosh", runs=4))
    assert s.finished and s.winner == "monsoons" and s.result == "Malabar Monsoons won by 10 wickets"


def test_run_rate():
    assert run_rate(58, 39) == 8.92
    assert run_rate(0, 0) == 0.0


# ---------------------------------------------------------------- whole matches

def _play(seed):
    rng = random.Random(seed)
    s = fresh()
    balls = []
    while not s.finished:
        for d in engine.plan_over(s, rng):
            d["seq"] = len(balls) + 1
            inn = s.innings
            engine.apply(s, d)
            balls.append(d)
            assert d["innings"] == inn
    return s, balls


@pytest.mark.parametrize("seed", range(40))
def test_full_match_invariants(seed):
    s, balls = _play(seed)
    cards = build_scorecard(balls)
    # Totals rebuilt from balls match the engine.
    assert cards[1].runs == s.first_innings_runs
    for inn, card in cards.items():
        assert card.legal <= 120 and card.wickets <= 10
        assert card.runs == sum(b["runs"] + b["extras_runs"] for b in balls if b["innings"] == inn)
        assert sum(b.runs for b in card.batters.values()) + sum(card.extras.values()) == card.runs
        for bw in card.bowlers.values():
            assert bw.legal <= 24                      # 4 overs max
        overs = [b["over"] for b in balls if b["innings"] == inn]
        # every over (but the last) has exactly 6 legal balls
        for o in set(overs) - {max(overs)}:
            assert sum(1 for b in balls if b["innings"] == inn and b["over"] == o and b["is_legal"]) == 6
        # nobody bowls consecutive overs
        by_over = {b["over"]: b["bowler"] for b in balls if b["innings"] == inn}
        for o in by_over:
            if o + 1 in by_over:
                assert by_over[o] != by_over[o + 1]
    assert s.result


def test_plan_over_does_not_touch_real_state():
    s = fresh()
    before = (s.runs, s.legal_balls, s.striker)
    plan = engine.plan_over(s, random.Random(1))
    assert len(plan) >= 6 or any(d["wicket"] for d in plan)
    assert (s.runs, s.legal_balls, s.striker) == before


def test_state_rebuilt_from_balls_equals_live_state():
    """Restart safety: applying stored balls to a new state reproduces the live one."""
    live, balls = _play(7)
    rebuilt = fresh()
    for b in balls:
        engine.apply(rebuilt, b)
    assert (rebuilt.result, rebuilt.runs, rebuilt.wickets, rebuilt.first_innings_runs) == \
           (live.result, live.runs, live.wickets, live.first_innings_runs)


def test_win_probability_sums_to_100():
    s = fresh()
    p = engine.win_probability(s, sims=60, seed=3)
    assert abs(sum(p.values()) - 100) < 0.2
