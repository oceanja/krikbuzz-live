"""Commentary: one line per ball, grounded in that ball's facts only.

Flow per over (the over is generated at the moment predictions for it lock):
  1. If fans are watching and the daily budget allows, one AI call writes lines
     for every delivery of the over.
  2. Each line is checked: every number, player name and event word in it must
     match the ball's facts. A line that fails is replaced from the bank.
  3. A ball is never held back for its commentary: the line is sent as its own
     message, after the ball.
"""
from __future__ import annotations

import random
import re

from .client import AIClient, Blocked

SYSTEM = (
    "You are a lively T20 cricket commentator for a fan app. For each delivery you get its facts. "
    "Write exactly one line per delivery, at most 16 words. Use only the facts given: you may name "
    "the batter, bowler and fielder of that delivery only. Do not mention any number except the "
    "runs given for that delivery. Never mention the score, overs, records, history, weather, "
    "crowd sizes or anything not in the facts. No hashtags, no emojis."
)

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "lines": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"i": {"type": "INTEGER"}, "text": {"type": "STRING"}},
                "required": ["i", "text"],
            },
        }
    },
    "required": ["lines"],
}

# Hand-written bank. Placeholders are filled from the ball's own facts, so even
# a fallback line names the right players.
BANK: dict[str, list[str]] = {
    "dot": [
        "{bowler} hits a good length and {batter} can only defend.",
        "Dot ball. {batter} leaves it alone outside off.",
        "Tight from {bowler}, no run there.",
        "{batter} pushes to the fielder; {bowler} wins that one.",
        "Beaten! {bowler} gets one to move past the edge of {batter}.",
        "Straight to cover, and {batter} stays home.",
    ],
    "single": [
        "{batter} works it into the gap and takes a single.",
        "Dabbed to third man, {batter} jogs through for one.",
        "Quick single as {batter} taps it to the off side.",
        "{batter} turns {bowler} off the hips for one.",
        "Pushed down the ground, an easy single for {batter}.",
    ],
    "two": [
        "{batter} places it into the deep and they come back for two.",
        "Good running! {batter} turns one into two.",
        "Driven into the gap, and they hustle back for a couple.",
    ],
    "three": [
        "{batter} finds the outfield and they run hard for three.",
        "Chased down just inside the rope; three for {batter}.",
    ],
    "four": [
        "FOUR! {batter} drives {bowler} through the covers.",
        "Cracking shot! {batter} finds the boundary.",
        "FOUR! Short from {bowler} and {batter} pulls it away.",
        "{batter} threads the gap, and it races to the rope. Four.",
        "Glanced fine, nobody stopping that. Four to {batter}.",
    ],
    "six": [
        "SIX! {batter} sends {bowler} into the stands.",
        "That is huge! {batter} clears the rope with ease.",
        "SIX! {batter} gets under it and launches it over long-on.",
        "Massive hit from {batter}, that has gone all the way.",
    ],
    "wide": [
        "Wide called. {bowler} strays down the leg side.",
        "Too far outside off, and the umpire signals wide.",
        "{bowler} loses the line there. Wide.",
    ],
    "noball": [
        "No-ball! {bowler} oversteps the line.",
        "The umpire calls no-ball on {bowler}.",
    ],
    "bye": [
        "It beats everyone, and they scamper through for byes.",
        "Past the keeper! Byes added to the total.",
    ],
    "legbye": [
        "Off the pad, and they steal leg byes.",
        "Clips the thigh pad; leg byes taken.",
    ],
    "caught": [
        "OUT! {batter} holes out and {fielder} takes the catch.",
        "Caught! {fielder} makes no mistake, {batter} has to go.",
        "Gone! {batter} miscues it and is caught by {fielder}.",
    ],
    "caught_bowler": [
        "OUT! {bowler} takes a sharp return catch to remove {batter}.",
    ],
    "bowled": [
        "BOWLED! {bowler} knocks back the stumps of {batter}.",
        "Timber! {batter} is bowled, {bowler} hits the top of off.",
    ],
    "lbw": [
        "OUT, lbw! {bowler} traps {batter} in front.",
        "Plumb! {batter} is given out leg before to {bowler}.",
    ],
    "run out": [
        "RUN OUT! Brilliant work from {fielder}, and {out} is short of the crease.",
        "Mix-up in the middle, and {out} is run out by {fielder}.",
    ],
    "stumped": [
        "STUMPED! {batter} charges, misses, and {fielder} whips the bails off.",
    ],
}


def event_key(ball: dict) -> str:
    w = ball.get("wicket")
    if w:
        if w["kind"] == "caught" and w.get("fielder") == ball["bowler"]:
            return "caught_bowler"
        return w["kind"]
    t = ball.get("extras_type")
    if t:
        return t
    return {0: "dot", 1: "single", 2: "two", 3: "three", 4: "four", 6: "six"}.get(ball["runs"], "single")


def bank_line(ball: dict, rng: random.Random | None = None, recent: list[str] | None = None) -> str:
    """A fallback line for this ball, avoiding templates used in the last few balls."""
    rng = rng or random
    w = ball.get("wicket") or {}
    options = BANK[event_key(ball)]
    fresh = [t for t in options if t not in (recent or [])] or options
    tpl = rng.choice(fresh)
    if recent is not None:
        recent.append(tpl)
        del recent[:-6]
    return tpl.format(batter=ball["batter"], bowler=ball["bowler"],
                      fielder=w.get("fielder") or "the fielder", out=w.get("playerOut") or ball["batter"])


def facts_for(ball: dict) -> dict:
    """The only information the model sees about a delivery."""
    w = ball.get("wicket")
    f = {"batter": ball["batter"], "bowler": ball["bowler"]}
    if w:
        f["event"] = f"WICKET, {w['kind']}"
        f["playerOut"] = w["playerOut"]
        if w.get("fielder"):
            f["fielder"] = w["fielder"]
    elif ball.get("extras_type"):
        f["event"] = {"wide": "wide", "noball": "no-ball", "bye": "byes", "legbye": "leg byes"}[ball["extras_type"]]
        f["runs"] = ball["runs"] + ball["extras_runs"]
    else:
        f["event"] = {0: "dot ball", 4: "FOUR (boundary)", 6: "SIX"}.get(ball["runs"], "runs taken")
        f["runs"] = ball["runs"]
    return f


_NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "single": 1, "couple": 2, "double": 2, "twice": 2,
}
_WICKET_WORDS = re.compile(r"\b(out|wicket|bowled|caught|lbw|stumped|run out|dismiss\w*|departs?|walks? back)\b", re.I)


def validate_line(text: str, ball: dict, all_players: list[str]) -> bool:
    """True only if the line contains nothing that the ball's facts don't support."""
    if not text or len(text) > 140 or "\n" in text:
        return False
    w = ball.get("wicket") or {}
    total = ball["runs"] + ball["extras_runs"]
    allowed_numbers = {ball["runs"], ball["extras_runs"], total}

    # 1. digits must be one of this ball's run values
    for n in re.findall(r"\d+", text):
        if int(n) not in allowed_numbers:
            return False
    # 2. number words likewise ("six" on a four is a lie; "single" on a dot too)
    for word in re.findall(r"[a-z]+", text.lower()):
        if word in _NUMBER_WORDS and _NUMBER_WORDS[word] not in allowed_numbers:
            return False
        if word in ("sixes", "fours", "boundaries"):
            return False
    # 3. no wicket language without a wicket, and a wicket line must say so
    if bool(_WICKET_WORDS.search(text)) != bool(w):
        return False
    # 4. only this ball's people may be named
    allowed_people = {ball["batter"], ball["bowler"], w.get("fielder"), w.get("playerOut")} - {None}
    allowed_surnames = {p.split()[-1].lower() for p in allowed_people}
    lowered = text.lower()
    for p in all_players:
        sur = p.split()[-1].lower()
        if sur not in allowed_surnames and re.search(rf"\b{re.escape(sur)}\b", lowered):
            return False
    return True


async def write_over(ai: AIClient, balls: list[dict]) -> list[str | None]:
    """One AI call for a whole over. Returns a raw line (unvalidated) or None per ball."""
    facts = [{"i": i, **facts_for(b)} for i, b in enumerate(balls)]
    import json as _json
    try:
        out = await ai.json("commentary", SYSTEM, _json.dumps({"deliveries": facts}), SCHEMA,
                            timeout=4.0, temperature=0.8)
    except Blocked:
        out = None
    lines: list[str | None] = [None] * len(balls)
    if out and isinstance(out.get("lines"), list):
        for item in out["lines"]:
            try:
                i = int(item["i"])
                if 0 <= i < len(balls):
                    lines[i] = str(item["text"]).strip()
            except (KeyError, TypeError, ValueError):
                continue
    return lines
