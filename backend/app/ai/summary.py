"""Innings summary (G2): code picks three highlights from the balls, one AI call
writes two sentences around them, and a validator rejects any number or name the
facts don't contain."""
from __future__ import annotations

import json
import re

from ..cricket.scoring import InningsTally, overs_str
from .client import AIClient, Blocked

SYSTEM = (
    "You write a two-sentence summary of a T20 innings for a cricket fan app. Use ONLY the facts given. "
    "Every number you write must appear in the facts. Do not invent players, records or context. "
    "Maximum 45 words. No emojis."
)
SCHEMA = {"type": "OBJECT", "properties": {"summary": {"type": "STRING"}}, "required": ["summary"]}


def pick_highlights(tally: InningsTally, balls: list[dict]) -> list[dict]:
    """Three highlights chosen by code, each with the balls that prove it."""
    out: list[dict] = []
    if tally.batters:
        top = max(tally.batters.values(), key=lambda x: (x.runs, -x.balls))
        seqs = [b["seq"] for b in balls if b["batter"] == top.name and b["runs"] > 0]
        out.append({"title": "Top scorer", "text": f"{top.name} {top.runs} ({top.balls})", "seqs": seqs,
                    "facts": {"player": top.name, "runs": top.runs, "balls": top.balls,
                              "fours": top.fours, "sixes": top.sixes}})
    if tally.bowlers:
        best = max(tally.bowlers.values(), key=lambda x: (x.wickets, -x.runs))
        seqs = [b["seq"] for b in balls if b["bowler"] == best.name and b.get("wicket")
                and b["wicket"]["kind"] != "run out"]
        out.append({"title": "Best bowling", "text": f"{best.name} {best.wickets}/{best.runs} ({overs_str(best.legal)})",
                    "seqs": seqs or [b["seq"] for b in balls if b["bowler"] == best.name][-6:],
                    "facts": {"player": best.name, "wickets": best.wickets, "runsConceded": best.runs,
                              "overs": overs_str(best.legal)}})
    per_over: dict[int, list[dict]] = {}
    for b in balls:
        per_over.setdefault(b["over"], []).append(b)
    if per_over:
        over, bs = max(per_over.items(), key=lambda kv: sum(x["runs"] + x["extras_runs"] for x in kv[1]))
        runs = sum(x["runs"] + x["extras_runs"] for x in bs)
        out.append({"title": "Biggest over", "text": f"Over {over}: {runs} runs off {bs[0]['bowler']}",
                    "seqs": [x["seq"] for x in bs],
                    "facts": {"over": over, "runs": runs, "bowler": bs[0]["bowler"]}})
    return out


def _numbers(obj) -> set[str]:
    return set(re.findall(r"\d+(?:\.\d+)?", json.dumps(obj)))


def validate_summary(text: str, facts: dict, all_players: list[str]) -> bool:
    if not text or len(text) > 400:
        return False
    allowed = _numbers(facts)
    for n in re.findall(r"\d+(?:\.\d+)?", text):
        if n not in allowed:
            return False
    fact_text = json.dumps(facts).lower()
    for p in all_players:
        sur = p.split()[-1].lower()
        if re.search(rf"\b{re.escape(sur)}\b", text.lower()) and sur not in fact_text:
            return False
    return True


def template_summary(team: str, tally: InningsTally, hl: list[dict]) -> str:
    s = f"{team} finished on {tally.runs}/{tally.wickets} in {overs_str(tally.legal)} overs."
    if hl:
        s += " " + "; ".join(f"{h['title']}: {h['text']}" for h in hl) + "."
    return s


async def write_summary(ai: AIClient, team: str, tally: InningsTally, hl: list[dict],
                        all_players: list[str], target: int | None, result: str | None) -> tuple[str, str]:
    facts = {
        "battingTeam": team, "runs": tally.runs, "wickets": tally.wickets, "overs": overs_str(tally.legal),
        "highlights": [h["facts"] | {"title": h["title"]} for h in hl],
    }
    if target:
        facts["target"] = target
    if result:
        facts["result"] = result
    try:
        out = await ai.json("summary", SYSTEM, json.dumps(facts), SCHEMA, timeout=5.0, temperature=0.6)
    except Blocked:
        out = None
    text = (out or {}).get("summary", "").strip() if out else ""
    if text and validate_summary(text, facts, all_players):
        return text, "ai"
    return template_summary(team, tally, hl), "fallback"
