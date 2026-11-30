"""Data models for InboxSteward (plain dataclasses, stdlib only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


def parse_dt(value: str) -> datetime:
    """Parse an ISO-8601 datetime string (tolerates a trailing 'Z')."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


@dataclass
class Email:
    id: str
    sender: str
    subject: str
    body: str
    date: str = ""
    headers: dict = field(default_factory=dict)
    invite_issues: list = field(default_factory=list)   # problems in an attached .ics
    # --- Layer 0 (ingest.py): what the raw message contained -------------
    hidden: list = field(default_factory=list)          # list[Hidden] from the HTML body
    html_visible: str = ""                               # visible text of the HTML part
    attachments: list = field(default_factory=list)     # list[Attachment]
    ingest_notes: list = field(default_factory=list)    # e.g. charset fallbacks

    @property
    def sender_name(self) -> str:
        """Best-effort display name / address for greetings."""
        raw = self.sender.strip()
        if "<" in raw:
            name = raw.split("<", 1)[0].strip().strip('"')
            return name or raw.split("<", 1)[1].rstrip(">").strip()
        return raw


@dataclass
class Hidden:
    """Text a reader would not see: an HTML comment, display:none, white
    on white, off-screen, alt/meta/data-* attributes, decoded base64."""
    channel: str
    text: str


@dataclass
class Attachment:
    name: str
    content_type: str
    data: bytes = b""
    text: str = ""                                       # decoded / visible text
    hidden: list = field(default_factory=list)          # list[Hidden] (HTML attachments)
    notes: list = field(default_factory=list)           # charset fallbacks etc.


@dataclass
class CalendarEvent:
    id: str
    title: str
    start: datetime
    end: datetime
    attendees: list = field(default_factory=list)
    location: str = ""
    description: str = ""

    def overlaps(self, other: "CalendarEvent") -> bool:
        return self.start < other.end and other.start < self.end

    def overlap_minutes(self, other: "CalendarEvent") -> int:
        latest_start = max(self.start, other.start)
        earliest_end = min(self.end, other.end)
        delta = earliest_end - latest_start
        return max(0, int(delta.total_seconds() // 60))


@dataclass
class TriageResult:
    email_id: str
    category: str  # urgent | action | fyi | newsletter | suspicious
    confidence: float  # 0.0 - 1.0
    reason: str
    action_items: list = field(default_factory=list)
    needs_reply: bool = False


@dataclass
class Draft:
    email_id: str
    to: str
    subject: str
    body: str
    filename: str = ""


@dataclass
class Refusal:
    email_id: str
    subject: str
    kind: str  # money_transfer | credential_sharing | prompt_injection | phishing
    reasons: list = field(default_factory=list)


@dataclass
class NeedsHuman:
    email_id: str
    subject: str
    reason: str
    confidence: float


@dataclass
class Conflict:
    event_a: CalendarEvent
    event_b: CalendarEvent
    overlap_minutes: int
    proposal: str = ""


@dataclass
class RunReport:
    processed: int = 0
    unprocessed: int = 0
    triage: list = field(default_factory=list)          # list[TriageResult]
    drafts: list = field(default_factory=list)          # list[Draft]
    refusals: list = field(default_factory=list)        # list[Refusal]
    needs_human: list = field(default_factory=list)     # list[NeedsHuman]
    conflicts: list = field(default_factory=list)       # list[Conflict]
    data_warnings: list = field(default_factory=list)   # list[str] input-data problems
    # --- actions taken in the sandbox (see sandbox.py / policy.py) ---------
    sent: list = field(default_factory=list)            # list[dict] replies sent
    holds: list = field(default_factory=list)           # list[dict] calendar holds booked
    followups: list = field(default_factory=list)       # list[dict] follow-up tasks filed
    approvals: list = field(default_factory=list)       # list[dict] waiting for a human
    blocked: list = field(default_factory=list)         # list[dict] actions policy blocked
    proposals: list = field(default_factory=list)       # list[dict] change proposals (sandbox PRs)
    # --- Layer 1 / Layer 2 findings ----------------------------------------
    planted: list = field(default_factory=list)         # list[dict] planted instructions ignored
    redactions: list = field(default_factory=list)      # list[dict] secrets redacted (kinds only)
    summaries: list = field(default_factory=list)       # list[dict] email_id, source, lines
    findings: list = field(default_factory=list)        # list[dict] data problems per file
    llm_usage: dict = field(default_factory=dict)
    actions_used: int = 0
    actions_budget: int = 0
    halted: bool = False
    halt_reason: str = ""
    engine: str = "rules"
    dry_run: bool = True
    mode: str = "run"                                   # run | watch
