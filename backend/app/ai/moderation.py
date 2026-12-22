"""Chat moderation: a fast word list first, then an AI check for what lists miss.

Order inside POST /chat is: login -> length -> rate limit -> word list -> AI.
If the AI is unavailable, a message that passed the word list is shown and
flagged for a later recheck (the feed of chat never stalls on the AI).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .client import AIClient, Blocked

# Stems: a token that *starts with* one of these is abusive ("fucking", "chutiyapa").
STEMS = (
    "fuck", "fuk", "fck", "motherfuck", "shit", "bitch", "bastard", "asshole", "cunt", "slut",
    "whore", "retard", "nigg", "faggot", "dickhead", "wanker", "twat", "prick",
    # Hinglish
    "madarchod", "maderchod", "madharchod", "behenchod", "behnchod", "bhenchod", "bhanchod",
    "chutiya", "chutiye", "chutiyap", "bhosdi", "bhosda", "bhosad", "gandu", "gaandu",
    "randi", "harami", "haramkhor", "lauda", "lavda", "lawda", "lavde", "lawde", "laude", "lodu", "lund", "jhaat", "kamina",
    "kamine", "kutti", "tatte",
)
# Whole words only (short or ambiguous as prefixes).
WORDS = {
    "ass", "dick", "cock", "pussy", "fag", "mc", "bc", "bkl", "mkc", "bsdk", "bsdke", "gaand",
    "kutte", "kutta", "kuttiya", "tmkc", "chut", "suar", "mf", "stfu", "dumbass", "jackass",
}
# Threat phrases (checked on the normalised sentence).
PHRASES = (
    "kill you", "kill u", "kill yourself", "kys", "i will find you", "rape", "jaan se maar",
    "maar dunga", "maar denge", "teri maa", "teri ma ki", "teri behen", "tere baap",
    "go die", "hope you die", "die in a fire",
)
# Cricket language that looks violent but is normal commentary-speak.
CRICKET_OK = (
    "killer ball", "killer yorker", "killer delivery", "killed the chase", "kill the game",
    "murdered the bowling", "destroyed the bowling", "smashed", "butchered", "massacre",
    "assassin",
)

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s",
                       "!": "i", "|": "i", "+": "t"})


def normalise(text: str) -> str:
    t = text.lower().translate(_LEET)
    # Join letters split by punctuation: "f.u.c.k" / "f-u-c-k" -> "fuck"
    t = re.sub(r"\b(?:[a-z][._\-]+){2,}[a-z]\b", lambda m: re.sub(r"[._\-]+", "", m.group(0)), t)
    # Collapse long repeats: "fuuuuck" -> "fuck", but keep doubles ("kill")
    t = re.sub(r"([a-z])\1{2,}", r"\1", t)
    return t


def _squash_repeats(word: str) -> str:
    return re.sub(r"([a-z])\1+", r"\1", word)


_STEMS_SQ = tuple(_squash_repeats(s) for s in STEMS)


def word_list_check(text: str) -> str | None:
    """Return a reason if the text is abusive by our lists, else None."""
    t = normalise(text)
    for ok in CRICKET_OK:
        t = t.replace(ok, " ")
    for phrase in PHRASES:
        if re.search(rf"\b{re.escape(phrase)}\b", t):
            return "threat or abuse"
    # Masked letters: "ch*tiya", "f##k" -> treat each mask as any one letter.
    for masked in re.findall(r"[a-z]*[*#][a-z*#]*", t):
        if not re.search(r"[a-z]", masked):
            continue
        pat = re.compile(re.sub(r"[*#]", "[a-z]", masked))
        if any(pat.match(stem) for stem in STEMS) or any(pat.fullmatch(wd) for wd in WORDS):
            return "abusive language"
    # Letters split by spaces ("f u c k"): join each run and look for a stem inside it.
    for run in re.findall(r"\b(?:[a-z] ){2,}[a-z]\b", t):
        joined = run.replace(" ", "")
        if any(stem in joined for stem in STEMS if len(stem) >= 4):
            return "abusive language"
    # Words split by punctuation: "bhen-chod", "mother_fucker"
    for joined in re.findall(r"[a-z]+(?:[-._][a-z]+)+", t):
        j = re.sub(r"[-._]", "", joined)
        if j.startswith(STEMS) or _squash_repeats(j).startswith(_STEMS_SQ):
            return "abusive language"
    for tok in re.findall(r"[a-z]+", t):
        if tok in WORDS:
            return "abusive language"
        sq = _squash_repeats(tok)
        if tok.startswith(STEMS) or sq.startswith(_STEMS_SQ):
            return "abusive language"
    return None


SYSTEM = (
    "You moderate a live cricket fan chat used by Indian fans, often writing in English, Hindi or "
    "Hinglish (Hindi in Latin letters). Block: insults or slurs aimed at a person or group, sexual "
    "content, threats, harassment, hate speech, spam links, and disguised spellings of these. Allow: "
    "normal cricket talk, criticism of play ('worst shot ever', 'bowling is rubbish'), excitement, "
    "mild banter, and cricket phrases like 'killer ball', 'smashed it', 'destroyed the bowling'. "
    "Judge only the message text."
)
SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "verdict": {"type": "STRING", "enum": ["allow", "block"]},
        "category": {"type": "STRING", "enum": [
            "ok", "insult", "slur", "sexual", "threat", "harassment", "hate", "spam"]},
    },
    "required": ["verdict", "category"],
}


@dataclass
class Verdict:
    allowed: bool
    reason: str | None
    source: str              # "wordlist" | "ai" | "ai-unavailable"
    needs_recheck: bool = False


async def moderate(ai: AIClient, text: str) -> Verdict:
    reason = word_list_check(text)
    if reason:
        return Verdict(False, reason, "wordlist")
    try:
        out = await ai.json("moderation", SYSTEM, text, SCHEMA, timeout=3.0, temperature=0)
    except Blocked:
        return Verdict(False, "blocked by safety filter", "ai")
    if not out or out.get("verdict") not in ("allow", "block"):
        return Verdict(True, None, "ai-unavailable", needs_recheck=True)
    if out["verdict"] == "block":
        return Verdict(False, out.get("category") or "abuse", "ai")
    return Verdict(True, None, "ai")
