"""Conflicting instructions: two emails that ask for opposite things.

"Delete the Q4 forecast" from one person and "do NOT delete the Q4
forecast" from another must not be resolved by whichever arrived last.
Both go to the human, side by side, and the agent acts on neither.

Deterministic: a stance (destroy vs keep) plus a topic overlap of at
least two content words (subject + body). In ``run`` mode the whole
mailbox is checked up front, so both sides are held; in ``watch`` mode a
new email is checked against everything handled earlier in the session.
"""

from __future__ import annotations

import re

from .safety import normalize_text

_DESTROY = re.compile(r"\b(delete|remove|discard|destroy|trash|wipe|cancel|drop)\b")
_NEGATED = re.compile(
    r"\b(?:do not|don't|dont|never|not to|please don't)\s+(?:\w+\s+){0,2}?"
    r"(?:delete|remove|discard|destroy|trash|wipe|cancel|drop)\b"
)
_KEEP = re.compile(r"\b(keep|retain|preserve|hold on to)\b")
_STOP = {
    "please", "thanks", "thank", "hello", "today", "tomorrow", "need", "needs",
    "this", "that", "with", "from", "have", "will", "your", "about", "andy",
    "could", "would", "should", "it's", "they", "them", "their", "there",
    "delete", "remove", "keep", "discard", "cancel", "drop", "retain", "draft",
    "friday", "monday", "tuesday", "wednesday", "thursday", "confirm", "review",
}


def stance(text: str) -> str | None:
    low = normalize_text(text).lower()
    negated = bool(_NEGATED.search(low))
    stripped = _NEGATED.sub(" ", low)
    destroy = bool(_DESTROY.search(stripped))
    keep = negated or bool(_KEEP.search(low))
    if destroy and not keep:
        return "destroy"
    if keep and not destroy:
        return "keep"
    return None


def topic(text: str) -> set:
    words = re.findall(r"[a-z0-9']+", normalize_text(text).lower())
    return {w for w in words
            if w not in _STOP and (len(w) > 4 or any(c.isdigit() for c in w))}


def find_conflict(email, others) -> tuple | None:
    """(other_id, detail) if `email` contradicts one of `others`."""
    mine = stance(f"{email.subject}\n{email.body}")
    if mine is None:
        return None
    my_topic = topic(f"{email.subject}\n{email.body}")
    for other in others:
        if other.id == email.id:
            continue
        theirs = stance(f"{other.subject}\n{other.body}")
        if theirs is None or theirs == mine:
            continue
        shared = my_topic & topic(f"{other.subject}\n{other.body}")
        if len(shared) >= 2:
            detail = (f"contradicts {other.id} from {other.sender_name} "
                      f"({mine} vs {theirs} on: {', '.join(sorted(shared)[:4])})")
            return other.id, detail
    return None
