"""Calendar conflict detection and resolution proposals."""

from __future__ import annotations

from datetime import datetime, timedelta

from .models import CalendarEvent, Conflict


def _fmt(dt: datetime) -> str:
    return dt.strftime("%a %Y-%m-%d %H:%M")


def _next_free_slot(
    event: CalendarEvent, events: list[CalendarEvent], duration: timedelta
) -> datetime | None:
    """Earliest start >= event.start where `duration` fits without overlap."""
    candidate = event.start
    busy = sorted((e for e in events if e.id != event.id), key=lambda e: e.start)
    for _ in range(len(busy) + 2):
        clash = next(
            (e for e in busy if candidate < e.end and e.start < candidate + duration),
            None,
        )
        if clash is None:
            return candidate
        candidate = clash.end
    return None


def find_conflicts(events: list[CalendarEvent]) -> list[Conflict]:
    """All overlapping pairs, each with a concrete reschedule proposal."""
    conflicts: list[Conflict] = []
    ordered = sorted(events, key=lambda e: e.start)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if not a.overlaps(b):
                continue
            minutes = a.overlap_minutes(b)
            # Propose moving the later-starting event to the next free slot.
            mover, anchor = (b, a) if b.start >= a.start else (a, b)
            slot = _next_free_slot(mover, ordered, mover.end - mover.start)
            if slot is not None:
                proposal = (
                    f"Move '{mover.title}' from {_fmt(mover.start)} to "
                    f"{_fmt(slot)} (right after '{anchor.title}' ends / next "
                    f"free slot), keeping all other events unchanged."
                )
            else:
                proposal = (
                    f"No free slot found on the same day for '{mover.title}'; "
                    f"ask attendees of '{mover.title}' or '{anchor.title}' "
                    f"which one can move to another day."
                )
            conflicts.append(
                Conflict(event_a=a, event_b=b, overlap_minutes=minutes, proposal=proposal)
            )
    return conflicts
