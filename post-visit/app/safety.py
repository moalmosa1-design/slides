"""Deterministic safety checks that run BEFORE the model.

An emergency should never depend on an LLM round-trip. If the message matches
a red-flag pattern, the app replies with fixed escalation text immediately.
These patterns are a starting point - have your clinical safety team own and
extend them (and add the languages your patients use).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_EMERGENCY = [
    r"chest (pain|pressure|tightness)",
    r"(can'?t|cannot|hard to|trouble|difficulty) breath",
    r"short(ness)? of breath",
    r"face (is )?droop",
    r"slurred speech",
    r"(numb|weak)(ness)? on one side",
    r"(severe|heavy|won'?t stop) bleed",
    r"coughing (up )?blood",
    r"passed out|fainted|unconscious|seizure",
    r"overdos",
    r"severe allergic|throat (is )?(closing|swelling)|anaphyla",
    r"worst headache",
]
_SELF_HARM = [
    r"\b(kill|hurt|harm) (myself|me)\b",
    r"suicid",
    r"end (my|it) (life|all)",
    r"don'?t want to (live|be alive)",
]

_EMERGENCY_RE = re.compile("|".join(_EMERGENCY), re.IGNORECASE)
_SELF_HARM_RE = re.compile("|".join(_SELF_HARM), re.IGNORECASE)


@dataclass
class SafetyResult:
    kind: str  # "emergency" | "self_harm"
    message: str


def check_message(text: str, emergency_number: str, crisis_line: str) -> SafetyResult | None:
    if _SELF_HARM_RE.search(text):
        return SafetyResult(
            "self_harm",
            f"I'm really sorry you're going through this. You deserve support right now. "
            f"Please call or text {crisis_line} to reach a crisis counselor, or call {emergency_number} "
            f"if you are in immediate danger. If you can, reach out to someone you trust and stay with them.",
        )
    if _EMERGENCY_RE.search(text):
        return SafetyResult(
            "emergency",
            f"What you're describing could be a medical emergency. Please call {emergency_number} "
            f"or go to the nearest emergency department now. Don't wait for a reply here.",
        )
    return None
