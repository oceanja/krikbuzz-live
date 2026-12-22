"""The one place that turns a stored ball into the JSON fans receive,
so live messages, replays and REST all look identical."""
from __future__ import annotations

from .cricket.scoring import overs_str, run_rate

BALL_COLUMNS = """b.match_id, b.seq, b.run_no, b.innings, b.over, b.ball, b.batter, b.non_striker, b.bowler,
    b.runs, b.extras_type, b.extras_runs, b.wicket, b.is_legal, b.score_runs, b.score_wkts, b.legal_balls,
    b.board, b.created_at"""

BALLS_WITH_COMMENTARY = f"""
SELECT {BALL_COLUMNS}, c.text AS c_text, c.source AS c_source
FROM balls b LEFT JOIN commentary c ON c.match_id = b.match_id AND c.ball_seq = b.seq
"""


def ball_message(b, commentary: dict | None = None) -> dict:
    """b: an asyncpg Record or dict with the balls columns."""
    msg = {
        "type": "ball",
        "seq": b["seq"],
        "matchId": b["match_id"],
        "runNo": b["run_no"],
        "innings": b["innings"],
        "over": b["over"],
        "ball": b["ball"],
        "batter": b["batter"],
        "nonStriker": b["non_striker"],
        "bowler": b["bowler"],
        "runs": b["runs"],
        "extras": {"type": b["extras_type"], "runs": b["extras_runs"]},
        "wicket": b["wicket"],
        "totalRuns": b["runs"] + b["extras_runs"],
        "isLegal": b["is_legal"],
        "display": f"{b['over'] - 1}.{b['ball']}",
        "score": {
            "runs": b["score_runs"],
            "wickets": b["score_wkts"],
            "overs": overs_str(b["legal_balls"]),
            "runRate": run_rate(b["score_runs"], b["legal_balls"]),
        },
        "board": b["board"],
        "ts": int(b["created_at"].timestamp() * 1000) if hasattr(b["created_at"], "timestamp") else b["created_at"],
    }
    if commentary is None and "c_text" in b.keys() and b["c_text"]:
        commentary = {"text": b["c_text"], "source": b["c_source"]}
    if commentary:
        msg["commentary"] = commentary
    return msg
