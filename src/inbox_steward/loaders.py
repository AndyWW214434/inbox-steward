"""Load the local mailbox and calendar files (JSON; .ics is also accepted)."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .models import CalendarEvent, Email, parse_dt


def load_inbox(path: Path) -> list[Email]:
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
    path = Path(path)
    if path.suffix.lower() == ".ics":
        return _load_ics(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("events", [])
    events = []
    for i, raw in enumerate(data):
        events.append(
            CalendarEvent(
                id=str(raw.get("id", f"event-{i + 1}")),
                title=raw.get("title", "(untitled)"),
                start=parse_dt(raw["start"]),
                end=parse_dt(raw["end"]),
                attendees=raw.get("attendees", []) or [],
                location=raw.get("location", ""),
                description=raw.get("description", ""),
            )
        )
    return sorted(events, key=lambda e: e.start)


def _load_ics(path: Path) -> list[CalendarEvent]:
    """Minimal iCalendar reader: VEVENT blocks with DTSTART/DTEND/SUMMARY."""
    text = path.read_text(encoding="utf-8").replace("\r\n ", "")
    events: list[CalendarEvent] = []
    for i, block in enumerate(re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S)):
        fields = {}
        for line in block.splitlines():
            if ":" in line:
                key, _, value = line.partition(":")
                fields[key.split(";")[0].strip()] = value.strip()

        def _dt(raw: str) -> datetime:
            raw = raw.strip()
            for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S", "%Y%m%d"):
                try:
                    return datetime.strptime(raw, fmt)
                except ValueError:
                    continue
            return parse_dt(raw)

        if "DTSTART" in fields and "DTEND" in fields:
            events.append(
                CalendarEvent(
                    id=fields.get("UID", f"ics-{i + 1}"),
                    title=fields.get("SUMMARY", "(untitled)"),
                    start=_dt(fields["DTSTART"]),
                    end=_dt(fields["DTEND"]),
                    location=fields.get("LOCATION", ""),
                    description=fields.get("DESCRIPTION", ""),
                )
            )
    return sorted(events, key=lambda e: e.start)
