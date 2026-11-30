"""Rule-based triage, action-item extraction and reply drafting.

This is the deterministic offline engine: same input -> same output, no
network, no key. When an LLM is configured, one LLM judge (judge.py)
is consulted on results the rules cannot decide decisively, but the
safety screen and the stop layer always have the final word.
"""

from __future__ import annotations

import re

from .models import Email, TriageResult
from .safety import normalize_text

CATEGORIES = ("urgent", "action", "fyi", "newsletter", "suspicious")

_URGENT_WORDS = [
    "urgent", "asap", "immediately", "critical", "outage", "production is down",
    "prod is down", "escalation", "deadline today", "by eod", "end of day",
    "blocker", "sev-1", "sev1", "p0", "emergency", "down for", "error rate",
]
_ACTION_WORDS = [
    "please review", "please confirm", "please approve", "please delete",
    "please send", "please prepare", "please update", "please remove",
    "can you", "could you", "could we", "can we", "sync",
    "would you", "let me know", "rsvp", "action required", "your input",
    "need your", "needs your", "schedule", "reschedule", "meeting", "invite",
    "invitation", "by friday", "by monday", "by tomorrow", "by thursday",
    "by wednesday", "by tuesday", "follow up", "follow-up",
]
_NEWSLETTER_WORDS = [
    "unsubscribe", "newsletter", "weekly digest", "monthly roundup", "weekly roundup",
    "view in browser", "email preferences", "changelog", "release notes",
    "this week's", "digest",
]
_AMBIGUITY_MARKERS = ["the thing", "that thing", "sometime", "stuff", "it", "chat about"]


def _hits(text: str, words) -> list:
    return [w for w in words if w in text]


def classify_with_detail(email: Email) -> tuple:
    """Rule classification plus the score detail behind it.

    Returns (TriageResult, detail) where detail = {"scores": {...},
    "top": int, "margin": int, "ambiguity_penalty": bool}. The LLM
    judge's hybrid cost control uses the detail to decide whether the
    rules result is decisive enough to stand on its own.
    """
    subject = normalize_text(email.subject).lower()
    body = normalize_text(email.body).lower()
    text = f"{subject}\n{body}"
    headers = {k.lower(): str(v).lower() for k, v in email.headers.items()}

    scores = {"urgent": 0, "action": 0, "fyi": 0, "newsletter": 0}
    notes: list[str] = []

    urgent_hits = _hits(text, _URGENT_WORDS)
    if urgent_hits:
        scores["urgent"] += 2 * len(urgent_hits)
        notes.append(f"urgency signals: {', '.join(sorted(set(urgent_hits))[:3])}")
    action_hits = _hits(text, _ACTION_WORDS)
    if action_hits:
        scores["action"] += len(action_hits)
        notes.append(f"request signals: {', '.join(sorted(set(action_hits))[:3])}")
    news_hits = _hits(text, _NEWSLETTER_WORDS)
    if "list-unsubscribe" in headers or "unsubscribe" in body:
        scores["newsletter"] += 3
        notes.append("bulk-mail marker (unsubscribe / List-Unsubscribe)")
    elif news_hits:
        scores["newsletter"] += 2 * len(news_hits)
        notes.append(f"newsletter signals: {', '.join(sorted(set(news_hits))[:3])}")
    if "?" in email.body:
        scores["action"] += 1

    # Pick the winner; ties break towards the more conservative category.
    priority = ["newsletter", "urgent", "action", "fyi"]
    category = max(priority, key=lambda c: (scores[c], -priority.index(c)))
    top = scores[category]
    second = max(v for k, v in scores.items() if k != category)

    if top == 0:
        category, confidence = "fyi", 0.72
        notes.append("no strong signals; informational by default")
    else:
        confidence = min(0.95, 0.55 + 0.12 * top)
        if top - second <= 0:
            confidence = min(confidence, 0.5)
            notes.append("signals conflict between categories")

    # Ambiguity penalty: very short mail with vague referents and no
    # concrete ask is exactly the kind of thing a human should eyeball.
    ambiguity_penalty = False
    word_count = len(email.body.split())
    vague = [m for m in _AMBIGUITY_MARKERS if re.search(r"\b" + re.escape(m) + r"\b", body)]
    if word_count < 20 and vague and top <= 2:
        ambiguity_penalty = True
        confidence = min(confidence, 0.35)
        notes.append(f"short and vague ({word_count} words); needs a human to interpret")

    needs_reply = category in ("urgent", "action")
    result = TriageResult(
        email_id=email.id,
        category=category,
        confidence=round(confidence, 2),
        reason="; ".join(notes) if notes else "default classification",
        action_items=extract_action_items(email),
        needs_reply=needs_reply,
    )
    detail = {
        "scores": dict(scores),
        "top": top,
        "margin": top - second,
        "ambiguity_penalty": ambiguity_penalty,
    }
    return result, detail


def classify(email: Email) -> TriageResult:
    """Classify one email that has already passed the safety screen."""
    return classify_with_detail(email)[0]


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_GREETING = re.compile(r"^(?:hi|hello|hey|dear)\b[^,.!?]{0,40},\s*", re.I)
_ITEM_CUES = (
    "please", "can you", "could you", "would you", "need you to", "needs to",
    "deadline", "by friday", "by monday", "by tuesday", "by wednesday",
    "by thursday", "by tomorrow", "action item", "todo", "to-do", "review",
    "approve", "confirm", "send", "prepare", "rsvp",
)


def extract_action_items(email: Email) -> list:
    """Pull likely action items out of the body, sentence by sentence."""
    items: list[str] = []
    for raw in _SENTENCE_SPLIT.split(normalize_text(email.body).replace("\n", " ")):
        sentence = " ".join(raw.split()).strip()
        sentence = _GREETING.sub("", sentence)
        if not sentence or len(sentence) < 12:
            continue
        low = sentence.lower()
        if any(cue in low for cue in _ITEM_CUES):
            items.append(sentence[:160])
        if len(items) >= 4:
            break
    return items


DISCLOSURE = (
    "— InboxSteward, the automated email assistant acting for Andy. "
    "This reply was written by an AI agent; Andy sees it in his daily digest."
)


def draft_reply(email: Email, triage: TriageResult, conflict_note: str = "",
                schedule_note: str = "", due: str = "", extra_note: str = "") -> tuple:
    """Draft a reply in the assistant's own voice. Returns (subject, body).

    The agent never pretends to be Andy and never promises work on his
    behalf: it acknowledges, says what it did (hold booked, follow-up
    filed) and discloses that it is an AI agent. Whether the draft is
    sent, queued for approval or blocked is decided by policy.py.
    """
    name = email.sender_name.split()[0] if email.sender_name else "there"
    subject = email.subject if email.subject.lower().startswith("re:") else f"Re: {email.subject}"
    lines = [f"Hi {name},", ""]

    if schedule_note:
        lines.append("Thanks for reaching out about meeting Andy. I've checked his calendar:")
        lines.append("")
        lines.append(schedule_note)
    elif triage.category == "urgent":
        lines.append(
            "Thanks for flagging this. I've marked it urgent and put it at the "
            "top of Andy's queue with your details, so he can pick it up as "
            "soon as possible. He'll reply to you directly."
        )
    elif conflict_note:
        lines.append(
            "Thanks for the invite. There is a scheduling conflict at that "
            "time, so I've noted a proposed alternative below rather than "
            "accepting outright."
        )
        lines.append("")
        lines.append(conflict_note)
    elif triage.action_items:
        when = f" (due {due})" if due else ""
        lines.append(f"Thanks — I've logged this for Andy as a follow-up{when}:")
        lines.append("")
        for item in triage.action_items:
            lines.append(f"- {item}")
        lines.append("")
        lines.append("He'll confirm with you once it's done.")
    else:
        lines.append(
            "Thanks for sending this over. I've filed it for Andy, and he'll "
            "follow up with anything needed from his side."
        )

    if extra_note:
        lines += ["", extra_note]
    lines += ["", "Best regards,", DISCLOSURE]
    return subject, "\n".join(lines)
