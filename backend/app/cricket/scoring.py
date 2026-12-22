"""Pure scoring rules: overs, run rate, prediction buckets and points, and the
scorecard. Everything is computed from balls, which are the single source of truth."""
from __future__ import annotations

from dataclasses import dataclass, field

BUCKETS = ("0-5", "6-10", "11+")


def overs_str(legal_balls: int) -> str:
    """12 legal balls -> '2.0'; 39 -> '6.3'."""
    return f"{legal_balls // 6}.{legal_balls % 6}"


def run_rate(runs: int, legal_balls: int) -> float:
    return round(runs * 6 / legal_balls, 2) if legal_balls else 0.0


def bucket_for_runs(runs: int) -> str:
    if runs <= 5:
        return "0-5"
    if runs <= 10:
        return "6-10"
    return "11+"


def prediction_points(picked: str, over_runs: int) -> int:
    """10 for the right bucket, 3 for a neighbouring bucket, 0 two buckets away."""
    distance = abs(BUCKETS.index(picked) - BUCKETS.index(bucket_for_runs(over_runs)))
    return {0: 10, 1: 3}.get(distance, 0)


def bowler_conceded(ball: dict) -> int:
    """Runs charged to the bowler: off the bat plus wides and no-ball penalties, never byes."""
    extra = ball["extras_runs"] if ball["extras_type"] in ("wide", "noball") else 0
    return ball["runs"] + extra


def bowler_wicket(ball: dict) -> bool:
    return bool(ball.get("wicket")) and ball["wicket"]["kind"] != "run out"


def faced(ball: dict) -> bool:
    """A wide is not a ball faced by the batter; a no-ball is."""
    return ball["extras_type"] != "wide"


@dataclass
class BatterLine:
    name: str
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    out: bool = False
    how_out: str = "not out"

    def as_dict(self) -> dict:
        return {
            "name": self.name, "runs": self.runs, "balls": self.balls,
            "fours": self.fours, "sixes": self.sixes, "out": self.out, "howOut": self.how_out,
            "strikeRate": round(100 * self.runs / self.balls, 1) if self.balls else 0.0,
        }


@dataclass
class BowlerLine:
    name: str
    legal: int = 0
    runs: int = 0
    wickets: int = 0
    dots: int = 0
    wides: int = 0
    noballs: int = 0

    def as_dict(self) -> dict:
        return {
            "name": self.name, "overs": overs_str(self.legal), "runs": self.runs,
            "wickets": self.wickets, "dots": self.dots, "wides": self.wides, "noballs": self.noballs,
            "economy": run_rate(self.runs, self.legal),
        }


def describe_dismissal(w: dict, bowler: str) -> str:
    kind = w["kind"]
    if kind == "caught":
        return f"c & b {bowler}" if w.get("fielder") == bowler else f"c {w['fielder']} b {bowler}"
    if kind == "bowled":
        return f"b {bowler}"
    if kind == "lbw":
        return f"lbw b {bowler}"
    if kind == "stumped":
        return f"st {w['fielder']} b {bowler}"
    return f"run out ({w.get('fielder')})"


@dataclass
class InningsTally:
    """Running totals for one innings. Fed one ball at a time, in seq order."""
    innings: int
    batting_team: str = ""
    bowling_team: str = ""
    runs: int = 0
    wickets: int = 0
    legal: int = 0
    extras: dict = field(default_factory=lambda: {"wide": 0, "noball": 0, "bye": 0, "legbye": 0})
    batters: dict[str, BatterLine] = field(default_factory=dict)
    bowlers: dict[str, BowlerLine] = field(default_factory=dict)
    fall_of_wickets: list[dict] = field(default_factory=list)
    partnership_runs: int = 0
    partnership_balls: int = 0
    last_batter_pair: tuple[str, str] = ("", "")

    def _bat(self, name: str) -> BatterLine:
        if name not in self.batters:
            self.batters[name] = BatterLine(name)
        return self.batters[name]

    def add(self, b: dict) -> None:
        tot = b["runs"] + b["extras_runs"]
        self.runs += tot
        if b["is_legal"]:
            self.legal += 1
        if b["extras_type"]:
            self.extras[b["extras_type"]] += b["extras_runs"]

        striker = self._bat(b["batter"])
        self._bat(b["non_striker"])
        striker.runs += b["runs"]
        if faced(b):
            striker.balls += 1
        if b["runs"] == 4:
            striker.fours += 1
        elif b["runs"] == 6:
            striker.sixes += 1

        bw = self.bowlers.setdefault(b["bowler"], BowlerLine(b["bowler"]))
        bw.runs += bowler_conceded(b)
        if b["is_legal"]:
            bw.legal += 1
            if tot == 0:
                bw.dots += 1
        if b["extras_type"] == "wide":
            bw.wides += 1
        elif b["extras_type"] == "noball":
            bw.noballs += 1

        self.partnership_runs += tot
        if b["is_legal"]:
            self.partnership_balls += 1

        w = b.get("wicket")
        if w:
            self.wickets += 1
            if bowler_wicket(b):
                bw.wickets += 1
            out = self._bat(w["playerOut"])
            out.out = True
            out.how_out = describe_dismissal(w, b["bowler"])
            self.fall_of_wickets.append({
                "wicket": self.wickets, "runs": self.runs, "overs": overs_str(self.legal),
                "player": w["playerOut"], "seq": b.get("seq"),
            })
            self.partnership_runs = 0
            self.partnership_balls = 0

    def summary(self) -> dict:
        return {"runs": self.runs, "wickets": self.wickets, "overs": overs_str(self.legal),
                "runRate": run_rate(self.runs, self.legal)}

    def card(self) -> dict:
        return {
            "innings": self.innings,
            "battingTeam": self.batting_team,
            "bowlingTeam": self.bowling_team,
            **self.summary(),
            "batting": [x.as_dict() for x in self.batters.values()],
            "bowling": [x.as_dict() for x in self.bowlers.values()],
            "extras": {**self.extras, "total": sum(self.extras.values())},
            "fallOfWickets": self.fall_of_wickets,
        }


def build_scorecard(balls: list[dict]) -> dict[int, InningsTally]:
    """Rebuild both innings from stored balls (any order; sorted by seq here)."""
    out: dict[int, InningsTally] = {}
    for b in sorted(balls, key=lambda x: x["seq"]):
        out.setdefault(b["innings"], InningsTally(b["innings"])).add(b)
    return out
