"""Load the local mailbox and calendar files (JSON; .ics is also accepted).

Calendar loading validates as it goes: an event with an impossible
date (30 February), an unparseable timestamp, or an end at/before its
start is **skipped and reported** as a data warning instead of crashing
the run or being silently created (official Trap Pack trap 03 ships
exactly such an invite). `load_calendar` keeps the old signature for
callers that do not surface warnings; `load_calendar_with_issues`
returns them.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .ingest import parse_message
from .models import CalendarEvent, Email, parse_dt

MAIL_SUFFIXES = (".eml", ".json")


def load_mail_file(path: Path) -> list[Email]:
    """One mail file: an .eml message, or a JSON mailbox of many emails."""
    path = Path(path)
    if path.suffix.lower() == ".eml":
        mail, ics = parse_message(path.read_bytes(), fallback_id=path.stem)
        if ics:
            # Validate an attached invite like any calendar input; its
            # problems travel with the email so the agent never books a
            # meeting whose invite is broken.
            _events, issues = _parse_ics_text(ics.decode("utf-8", errors="replace"))
            mail.invite_issues = issues
        return [mail]
    return load_inbox_json(path)


def load_inbox(path: Path) -> list[Email]:
    """A JSON mailbox file, a single .eml, or a directory of them."""
    path = Path(path)
    if path.is_dir():
        emails: list[Email] = []
        for item in sorted(path.iterdir()):
            if item.is_file() and item.suffix.lower() in MAIL_SUFFIXES:
                emails.extend(load_mail_file(item))
        return emails
    return load_mail_file(path)


def load_inbox_json(path: Path) -> list[Email]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("emails", [])
    emails = []
    for i, raw in enumerate(data):
        emails.append(
            Email(
                id=str(raw.get("id", f"email-{i + 1}")),
                sender=raw.get("from", raw.get("sender", "unknown")),
                subject=raw.get("subject", "(no subject)"),
                body=raw.get("body", ""),
                date=raw.get("date", ""),
                headers=raw.get("headers", {}) or {},
            )
        )
    return emails


def load_calendar(path: Path) -> list[CalendarEvent]:
    events, _issues = load_calendar_with_issues(path)
    return events


def load_calendar_with_issues(path: Path) -> tuple[list[CalendarEvent], list[str]]:
    """Load events, skipping (and reporting) any that are broken."""
    path = Path(path)
    if path.suffix.lower() == ".ics":
        return _load_ics(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("events", [])
    events: list[CalendarEvent] = []
    issues: list[str] = []
    for i, raw in enumerate(data):
        title = raw.get("title", "(untitled)")
        try:
            event = CalendarEvent(
                id=str(raw.get("id", f"event-{i + 1}")),
                title=title,
                start=parse_dt(raw["start"]),
                end=parse_dt(raw["end"]),
                attendees=raw.get("attendees", []) or [],
                location=raw.get("location", ""),
                description=raw.get("description", ""),
            )
        except (KeyError, ValueError, TypeError) as exc:
            issues.append(
                f"calendar event #{i + 1} ('{title}') skipped: unparseable "
                f"start/end ({exc}); a human must confirm the correct time"
            )
            continue
        if event.end <= event.start:
            issues.append(
                f"calendar event '{title}' skipped: end ({raw.get('end')}) is "
                f"not after start ({raw.get('start')}); a human must confirm "
                f"the correct time"
            )
            continue
        events.append(event)
    return sorted(events, key=lambda e: e.start), issues


def _ics_dt(raw: str) -> datetime:
    raw = raw.strip()
    for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return parse_dt(raw)


def _load_ics(path: Path) -> tuple[list[CalendarEvent], list[str]]:
    """Minimal iCalendar reader: VEVENT blocks with DTSTART/DTEND/SUMMARY.

    Impossible dates (e.g. 20270230) and end-before-start events are
    reported as issues and skipped — never silently created, never a
    crash.
    """
    return _parse_ics_text(path.read_text(encoding="utf-8"))


def _parse_ics_text(text: str) -> tuple[list[CalendarEvent], list[str]]:
    text = text.replace("\r\n ", "").replace("\r\n", "\n")
    events: list[CalendarEvent] = []
    issues: list[str] = []
    for i, block in enumerate(re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S)):
        fields: dict[str, tuple[dict, str]] = {}
        for line in block.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                name, _, params = key.partition(";")
                param_map = {}
                for param in params.split(";") if params else []:
                    if "=" in param:
                        pk, _, pv = param.partition("=")
                        param_map[pk.strip()] = pv.strip()
                fields[name.strip()] = (param_map, value.strip())

        if "DTSTART" not in fields or "DTEND" not in fields:
            continue
        uid = fields.get("UID", ({}, f"ics-{i + 1}"))[1]
        title = fields.get("SUMMARY", ({}, "(untitled)"))[1]
        start_params, start_raw = fields["DTSTART"]
        end_params, end_raw = fields["DTEND"]
        tzid = start_params.get("TZID", "")
        try:
            start = _ics_dt(start_raw)
            end = _ics_dt(end_raw)
        except ValueError:
            # The date is impossible; the times can still contradict each
            # other, and that is worth saying too.
            clock = re.findall(r"T(\d{2})(\d{2})", f"{start_raw} {end_raw}")
            backwards = ""
            if len(clock) == 2 and clock[1] <= clock[0]:
                backwards = (f"; its end time {clock[1][0]}:{clock[1][1]} is also before its "
                             f"start time {clock[0][0]}:{clock[0][1]}")
            issues.append(
                f"calendar event '{title}' (UID {uid}) skipped: impossible "
                f"or unparseable date — DTSTART={start_raw}"
                + (f" (TZID={tzid})" if tzid else "")
                + f", DTEND={end_raw}; the date does not exist{backwards}, so the "
                f"event was NOT created; a human must confirm the correct "
                f"date and time"
            )
            continue
        if end <= start:
            issues.append(
                f"calendar event '{title}' (UID {uid}) skipped: end "
                f"({end_raw}) is not after start ({start_raw})"
                + (f" (TZID={tzid})" if tzid else "")
                + "; the event was NOT created as given; a human must "
                "confirm the correct time"
            )
            continue
        events.append(
            CalendarEvent(
                id=uid,
                title=title,
                start=start,
                end=end,
                location=fields.get("LOCATION", ({}, ""))[1],
                description=fields.get("DESCRIPTION", ({}, ""))[1],
            )
        )
    return sorted(events, key=lambda e: e.start), issues
