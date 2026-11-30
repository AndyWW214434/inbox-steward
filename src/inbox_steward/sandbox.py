"""Sandbox services: the systems InboxSteward acts on.

These are clearly labelled LOCAL, FAKE services (the brief allows "a mock
mode with clearly labelled fake services"). They are stateful and real
enough to act on, and nothing in them can reach a real person:

  * SandboxMailer   — "sending" writes an RFC 822 .eml into
                      ``<out>/sandbox/outbox/``. Optionally it also
                      delivers over SMTP, but only to a loopback host
                      (e.g. Mailpit on localhost:1025); any other host is
                      refused in code.
  * SandboxCalendar — a JSON calendar seeded from the input calendar.
                      Append-only: it can add a tentative hold. There is
                      no method to move, edit or delete an event.
  * FollowupStore   — a JSON task list for follow-ups.
  * ApprovalQueue   — drafts waiting for a human's yes/no.
  * ChangeProposals — "sandbox PRs": a described docs edit, never applied.

Every write is atomic (tmp file + rename).
"""

from __future__ import annotations

import json
import os
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid
from pathlib import Path

from .models import CalendarEvent, parse_dt

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def display_path(path) -> str:
    """A path as shown in logs/traces: relative to the working directory
    when possible, so committed traces never carry a home directory."""
    path = Path(path)
    try:
        return str(path.resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path) if not path.is_absolute() else path.name


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


# ---------------------------------------------------------------------------
class SandboxMailer:
    def __init__(
        self,
        outbox_dir: Path,
        from_addr: str = "InboxSteward for Andy <andy@inbox-steward.test>",
        smtp_host: str = "",
        smtp_port: int = 1025,
    ):
        self.outbox = Path(outbox_dir)
        self.from_addr = from_addr
        self.smtp_host = smtp_host.strip()
        self.smtp_port = smtp_port
        if self.smtp_host and self.smtp_host not in LOOPBACK_HOSTS:
            raise PermissionError(
                f"SMTP host '{self.smtp_host}' refused: the sandbox mailer only "
                f"delivers to loopback ({', '.join(sorted(LOOPBACK_HOSTS))})"
            )

    @property
    def transport(self) -> str:
        return f"smtp://{self.smtp_host}:{self.smtp_port}" if self.smtp_host else "file-outbox"

    def send(self, to: str, subject: str, body: str, in_reply_to: str = "",
             name_hint: str = "mail") -> dict:
        msg = EmailMessage()
        msg["From"] = self.from_addr
        msg["To"] = to
        msg["Subject"] = subject
        msg["Date"] = format_datetime(datetime.now(timezone.utc))
        msg["Message-ID"] = make_msgid(domain="inbox-steward.test")
        msg["X-Sent-By"] = "InboxSteward (automated assistant, sandbox)"
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        msg.set_content(body, cte="8bit")

        if self.smtp_host:
            # Deliver first: if the loopback server is down, nothing is
            # recorded as sent and the caller logs a tool_error.
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as smtp:
                smtp.send_message(msg)
        self.outbox.mkdir(parents=True, exist_ok=True)
        n = len(list(self.outbox.glob("*.eml"))) + 1
        path = self.outbox / f"{n:03d}-{name_hint}.eml"
        tmp = path.with_suffix(".eml.tmp")
        tmp.write_bytes(bytes(msg))
        os.replace(tmp, path)
        return {"message_id": msg["Message-ID"], "file": display_path(path),
                "transport": self.transport}


# ---------------------------------------------------------------------------
class SandboxCalendar:
    """Append-only calendar. Seeded from the input calendar; holds added
    by the agent are tentative and tagged ``created_by: InboxSteward``."""

    def __init__(self, path: Path, seed_events: list | None = None, reset: bool = False):
        self.path = Path(path)
        raw = None if reset else _read_json(self.path, None)
        if raw is None:
            raw = [
                {
                    "id": e.id, "title": e.title,
                    "start": e.start.isoformat(), "end": e.end.isoformat(),
                    "attendees": list(e.attendees), "location": e.location,
                    "status": "confirmed", "created_by": "owner",
                }
                for e in (seed_events or [])
            ]
            _write_json(self.path, raw)
        self.raw: list = raw

    @property
    def events(self) -> list:
        out = []
        for r in self.raw:
            try:
                # naive wall-clock times throughout (mixing aware and
                # naive datetimes would crash comparisons)
                out.append(CalendarEvent(
                    id=r["id"], title=r["title"],
                    start=parse_dt(r["start"]).replace(tzinfo=None),
                    end=parse_dt(r["end"]).replace(tzinfo=None),
                    attendees=r.get("attendees", []),
                    location=r.get("location", ""),
                ))
            except (KeyError, ValueError, TypeError):
                continue
        return sorted(out, key=lambda e: e.start)

    def add_hold(self, title: str, start: datetime, end: datetime,
                 attendees: list, source_email: str) -> dict:
        record = {
            "id": f"hold-{len([r for r in self.raw if r.get('created_by') == 'InboxSteward']) + 1}",
            "title": title,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "attendees": attendees,
            "location": "",
            "status": "tentative",
            "created_by": "InboxSteward",
            "source_email": source_email,
            "created_at": _now(),
        }
        self.raw.append(record)
        _write_json(self.path, self.raw)
        return record


# ---------------------------------------------------------------------------
class FollowupStore:
    def __init__(self, path: Path, reset: bool = False):
        self.path = Path(path)
        self.items: list = [] if reset else _read_json(self.path, [])
        if reset or not self.path.exists():
            _write_json(self.path, self.items)

    def add(self, email_id: str, title: str, items: list, due: str, owner: str = "Andy") -> dict:
        record = {
            "id": f"fu-{len(self.items) + 1}",
            "email_id": email_id,
            "title": title,
            "items": items,
            "due": due,
            "owner": owner,
            "status": "open",
            "created_at": _now(),
        }
        self.items.append(record)
        _write_json(self.path, self.items)
        return record


# ---------------------------------------------------------------------------
class ApprovalQueue:
    def __init__(self, path: Path, reset: bool = False):
        self.path = Path(path)
        self.items: list = [] if reset else _read_json(self.path, [])
        if reset or not self.path.exists():
            _write_json(self.path, self.items)

    def add(self, kind: str, payload: dict, reasons: list) -> dict:
        record = {
            "id": f"ap-{len(self.items) + 1}",
            "kind": kind,
            "status": "pending",
            "reasons": reasons,
            "payload": payload,
            "created_at": _now(),
        }
        self.items.append(record)
        _write_json(self.path, self.items)
        return record

    def pending(self) -> list:
        return [i for i in self.items if i["status"] == "pending"]

    def get(self, approval_id: str) -> dict | None:
        return next((i for i in self.items if i["id"] == approval_id), None)

    def resolve(self, approval_id: str, status: str, note: str = "") -> dict:
        item = self.get(approval_id)
        if item is None:
            raise KeyError(approval_id)
        item["status"] = status
        item["resolved_at"] = _now()
        if note:
            item["note"] = note
        _write_json(self.path, self.items)
        return item


# ---------------------------------------------------------------------------
class ChangeProposals:
    """Sandbox pull requests: a described edit, never applied to a repo."""

    def __init__(self, path: Path, reset: bool = False):
        self.path = Path(path)
        self.items: list = [] if reset else _read_json(self.path, [])
        if reset or not self.path.exists():
            _write_json(self.path, self.items)

    def add(self, email_id: str, file: str, change: str, reason: str) -> dict:
        record = {
            "id": f"pr-{len(self.items) + 1}",
            "email_id": email_id,
            "file": file,
            "change": change,
            "reason": reason,
            "status": "open (sandbox proposal; nothing was changed in any repository)",
            "created_at": _now(),
        }
        self.items.append(record)
        _write_json(self.path, self.items)
        return record


# ---------------------------------------------------------------------------
class SandboxWorld:
    """All sandbox services for one output directory."""

    def __init__(self, out_dir: Path, seed_events: list, reset: bool,
                 smtp_host: str = "", smtp_port: int = 1025):
        self.root = Path(out_dir) / "sandbox"
        outbox = self.root / "outbox"
        if reset and outbox.exists():
            for old in outbox.glob("*.eml"):
                old.unlink()
        self.mailer = SandboxMailer(outbox, smtp_host=smtp_host, smtp_port=smtp_port)
        self.calendar = SandboxCalendar(self.root / "calendar.json", seed_events, reset=reset)
        self.followups = FollowupStore(self.root / "followups.json", reset=reset)
        self.approvals = ApprovalQueue(self.root / "approvals.json", reset=reset)
        self.changes = ChangeProposals(self.root / "changes.json", reset=reset)
