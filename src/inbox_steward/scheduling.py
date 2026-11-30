"""Meeting-request handling: read the ask, check the calendar, pick a slot.

Deterministic and rule-based (no LLM): the agent must be able to explain
every booking from the audit log alone.

  * ``is_meeting_request`` — an action email that asks to meet, sync,
    reschedule or invites to a meeting.
  * ``parse_request`` — the requested day ("Monday", "tomorrow",
    "reschedule … to Friday"), time ("10:30", "3pm"), part of day
    ("afternoon") and duration ("45 min", "1 hour"), resolved against the
    email's own date.
  * ``plan_slot`` — the requested time if free; otherwise the first free
    slot in the requested window, then on the next working days. If the
    meeting is already on the calendar it is not booked twice.
  * ``parse_due`` — "by Friday" / "by tomorrow" / "by EOD" -> a date for
    the follow-up task.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .models import Email, parse_dt
from .safety import normalize_text

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH_RE = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MEETING_WORDS = (
    "meeting", "invite", "invitation", "sync", "reschedule", "schedule a",
    "catch up", "catch-up", "1:1", "one-on-one", "call with", "meet ",
)
_WINDOWS = {"morning": (9, 12), "afternoon": (13, 17), "evening": (17, 19)}
_STOPWORDS = {"the", "a", "an", "our", "your", "for", "on", "at", "to", "with", "and",
              "re", "fwd", "invitation", "invite", "meeting", "quick", "move"}


@dataclass
class TimeRequest:
    day: date
    start: time | None        # exact time asked for, if any
    window: tuple             # (start_hour, end_hour) to search in
    minutes: int
    phrase: str               # the human-readable ask, for the reply / audit
    problem: str = ""         # set when the ask contradicts itself -> ask, don't book


@dataclass
class SlotPlan:
    start: datetime | None
    end: datetime | None
    exact: bool               # True if this is exactly the time asked for
    already_booked: object | None = None   # existing CalendarEvent, if any
    blocker: object | None = None          # event that blocked the exact time
    note: str = ""


def _base_date(email: Email) -> date:
    try:
        return parse_dt(email.date).date() if email.date else date.today()
    except ValueError:
        return date.today()


def _next_weekday(base: date, name: str) -> date:
    delta = (WEEKDAYS.index(name) - base.weekday()) % 7
    return base + timedelta(days=delta)


def is_meeting_request(email: Email, category: str) -> bool:
    if category != "action":
        return False
    text = normalize_text(f"{email.subject}\n{email.body}").lower()
    return any(w in text for w in _MEETING_WORDS)


def parse_request(email: Email) -> TimeRequest | None:
    text = normalize_text(f"{email.subject}\n{email.body}").lower()
    base = _base_date(email)

    day: date | None = None
    phrase_day = ""
    problem = ""

    # An explicit calendar date ("16 February", "Feb 16, 2027") wins over a
    # bare weekday; if both are given and disagree, that is a problem to
    # ask about, not to guess.
    explicit = _explicit_date(text, base)
    if explicit is not None:
        day, phrase_day = explicit, explicit.strftime("%a %d %b %Y")
        named = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", text)
        if named and WEEKDAYS.index(named.group(1)) != explicit.weekday():
            problem = (f"the email says {named.group(1).title()} but "
                       f"{explicit:%d %B %Y} is a {explicit:%A}")
    m = None if day is not None else re.search(r"\b(?:to|for|on)\s+(" + "|".join(WEEKDAYS) + r")\b", text)
    if day is None and re.search(r"\b(?:reschedule|move)\b", text) and m:
        day, phrase_day = _next_weekday(base, m.group(1)), m.group(1).title()
    if day is None:
        m = re.search(r"\b(" + "|".join(WEEKDAYS) + r")\b", text)
        if m:
            day, phrase_day = _next_weekday(base, m.group(1)), m.group(1).title()
    if day is None and "tomorrow" in text:
        day, phrase_day = base + timedelta(days=1), "tomorrow"
    if day is None:
        return None

    start: time | None = None
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text)
    if m:
        hour = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        start = time(hour, int(m.group(2) or 0))
    else:
        m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
        if m:
            start = time(int(m.group(1)), int(m.group(2)))

    window = (9, 17)
    part = next((p for p in _WINDOWS if p in text), "")
    if part:
        window = _WINDOWS[part]
    if start is not None:
        window = (start.hour, 19)

    minutes = 30
    rng = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\s*(?:to|-|–|until)\s*([01]?\d|2[0-3]):([0-5]\d)\b", text)
    m = re.search(r"\b(\d{1,3})\s*(?:min|mins|minutes)\b", text)
    if rng:
        a = int(rng.group(1)) * 60 + int(rng.group(2))
        b = int(rng.group(3)) * 60 + int(rng.group(4))
        minutes = b - a if b > a else 0
        if b <= a:
            problem = problem or f"the time range {rng.group(0)} ends before it starts"
    elif m:
        minutes = int(m.group(1))
    else:
        m = re.search(r"\b(\d(?:\.\d)?)\s*(?:hour|hr|hours|hrs)\b", text)
        if m:
            minutes = int(float(m.group(1)) * 60)
        elif re.search(r"\b(?:an|one) hour\b", text):
            minutes = 60
    minutes = max(15, minutes)   # no silent upper clamp: policy decides

    phrase = phrase_day
    if start is not None:
        phrase += f" at {start.strftime('%H:%M')}"
    elif part:
        phrase += f" {part}"
    return TimeRequest(day=day, start=start, window=window, minutes=minutes,
                       phrase=phrase, problem=problem)


def _explicit_date(text: str, base: date) -> date | None:
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+" + _MONTH_RE + r"(?:\s+(\d{4}))?", text)
    if m:
        dd, mon, yy = m.group(1), m.group(2), m.group(3)
    else:
        m = re.search(r"\b" + _MONTH_RE + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", text)
        if not m:
            m = re.search(r"\b(20\d\d)-(\d\d)-(\d\d)\b", text)
            if m:
                try:
                    return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                except ValueError:
                    return None
            return None
        mon, dd, yy = m.group(1), m.group(2), m.group(3)
    month = MONTHS.index(mon[:3]) + 1
    year = int(yy) if yy else base.year
    try:
        found = date(year, month, int(dd))
        if not yy and found < base:
            found = date(year + 1, month, int(dd))
        return found
    except ValueError:
        return None


def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower())
            if t not in _STOPWORDS and len(t) > 2 and t not in WEEKDAYS}


def _is_same_meeting(event, email: Email, when: datetime) -> bool:
    shared = _tokens(event.title) & _tokens(email.subject)
    return bool(shared) and event.start == when


def _free(start: datetime, end: datetime, busy: list):
    return next((e for e in busy if start < e.end and e.start < end), None)


def plan_slot(req: TimeRequest, email: Email, busy: list, work_end_hour: int = 19) -> SlotPlan:
    length = timedelta(minutes=req.minutes)
    step = timedelta(minutes=15)

    blocker = None
    if req.start is not None:
        exact = datetime.combine(req.day, req.start)
        for event in busy:
            if _is_same_meeting(event, email, exact):
                return SlotPlan(None, None, exact=True, already_booked=event,
                                note=f"'{event.title}' is already on the calendar at "
                                     f"{exact:%a %d %b %H:%M}")
        blocker = _free(exact, exact + length, busy)
        if blocker is None:
            return SlotPlan(exact, exact + length, exact=True,
                            note=f"requested time {exact:%a %d %b %H:%M} is free")

    day = req.day
    for offset in range(0, 8):
        candidate_day = day + timedelta(days=offset)
        if candidate_day.weekday() >= 5:
            continue
        lo, hi = req.window if offset == 0 else (9, 17)
        cursor = datetime.combine(candidate_day, time(lo, 0))
        if offset == 0 and req.start is not None:
            cursor = datetime.combine(candidate_day, req.start)
        limit = datetime.combine(candidate_day, time(min(hi, work_end_hour), 0))
        while cursor + length <= limit:
            clash = _free(cursor, cursor + length, busy)
            if clash is None:
                why = (f"requested time is taken by '{blocker.title}'" if blocker
                       else f"first free {req.minutes}-min slot for {req.phrase}")
                return SlotPlan(cursor, cursor + length, exact=False, blocker=blocker, note=why)
            cursor = max(cursor + step, clash.end) if clash.end > cursor else cursor + step
    return SlotPlan(None, None, exact=False, blocker=blocker,
                    note="no free slot found in the next working week")


def parse_due(email: Email) -> str:
    """ISO date of an explicit deadline ("by Friday"), or "" if none."""
    text = normalize_text(f"{email.subject}\n{email.body}").lower()
    base = _base_date(email)
    m = re.search(r"\bby\s+(" + "|".join(WEEKDAYS) + r")\b", text)
    if m:
        return _next_weekday(base, m.group(1)).isoformat()
    if re.search(r"\bby\s+tomorrow\b", text):
        return (base + timedelta(days=1)).isoformat()
    if re.search(r"\b(?:by\s+)?(?:eod|end of day|today)\b", text):
        return base.isoformat()
    return ""
