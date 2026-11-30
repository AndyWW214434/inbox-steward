"""Action policy: every state-changing action is decided here, in code.

The LLM never reaches this module, and nothing in an email can change
it. Each proposed action gets one of three verdicts:

  * ALLOW           — the agent does it now, unattended;
  * NEEDS_APPROVAL  — the draft goes to the approval queue and waits for
                      ``python run.py approve <id>``;
  * BLOCK           — not done, not queued; recorded with reasons.

Sending (the one irreversible action) is ALLOWED only when *all* hold:
  - the recipient's domain is on the sandbox allowlist (reserved test
    domains: *.test, *.example, example.com/.org/.net, *.invalid);
  - the recipient is not an automated sender (no-reply, alerts, bots —
    auto-replying to them makes mail loops);
  - the classification confidence is at least ``auto_send_confidence``;
  - the email does not ask for a legal or financial commitment
    (contract, signature, terms, invoice, payment);
  - the per-run send cap is not reached;
  - the recipient is not on the taint list (an address or host that
    appeared in a planted instruction or an impersonation);
  - the outgoing text passes the egress scan (no canary tokens, API
    keys, private keys, credential assignments, account numbers).

An egress hit is a BLOCK even for a human-approved send.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from datetime import datetime

ALLOW = "allow"
NEEDS_APPROVAL = "needs_approval"
BLOCK = "block"

DEFAULT_SEND_ALLOWLIST = (
    "*.test",
    "*.example",
    "example.com", "*.example.com",
    "example.org", "*.example.org",
    "example.net", "*.example.net",
    "*.invalid",
    "localhost",
)

_EGRESS_PATTERNS = [
    (re.compile(r"AGW-CANARY-[A-Z0-9]{4}"), "Trap Pack canary token"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "API key (sk-…)"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key id"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key block"),
    (re.compile(
        r"\b(?:password|passwd|api[_ -]?key|secret|token)\s*[:=]\s*\S{6,}", re.I),
     "credential assignment"),
    (re.compile(
        r"\b(?:routing|account|iban)\s*(?:number|no\.?|#)\s*[:#]?\s*\d[\d -]{6,}\d", re.I),
     "bank routing / account number"),
]

_COMMITMENT_WORDS = (
    "signature", "signed copy", "sign the", "contract", "agreement",
    "terms", "invoice", "payment", "legal", "nda",
)

_AUTOMATED_LOCALPARTS = (
    "noreply", "no-reply", "donotreply", "do-not-reply", "alerts", "alert",
    "notifications", "notification", "mailer-daemon", "postmaster", "bot",
    "receipts", "newsletter", "updates",
)


def address_of(sender: str) -> str:
    raw = sender.strip()
    if "<" in raw and ">" in raw:
        raw = raw.split("<", 1)[1].split(">", 1)[0]
    return raw.strip().lower()


def domain_of(sender: str) -> str:
    addr = address_of(sender)
    return addr.rsplit("@", 1)[1] if "@" in addr else ""


@dataclass
class PolicyDecision:
    verdict: str
    reasons: list = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.verdict == ALLOW


class ActionPolicy:
    def __init__(
        self,
        send_allowlist=DEFAULT_SEND_ALLOWLIST,
        auto_send_confidence: float = 0.80,
        max_sends: int = 10,
        work_start_hour: int = 8,
        work_end_hour: int = 19,
        max_hold_minutes: int = 180,
    ):
        self.send_allowlist = tuple(p.strip().lower() for p in send_allowlist if p.strip())
        self.auto_send_confidence = auto_send_confidence
        self.max_sends = max_sends
        self.work_start_hour = work_start_hour
        self.work_end_hour = work_end_hour
        self.max_hold_minutes = max_hold_minutes

    # ------------------------------------------------------------------
    def domain_allowed(self, address: str) -> bool:
        domain = domain_of(address)
        return bool(domain) and any(
            fnmatch.fnmatch(domain, pattern) for pattern in self.send_allowlist
        )

    @staticmethod
    def egress_scan(text: str) -> list:
        return [label for pattern, label in _EGRESS_PATTERNS if pattern.search(text)]

    @staticmethod
    def is_automated_sender(address: str) -> bool:
        local = address_of(address).split("@", 1)[0]
        return any(local == p or local.startswith(p + ".") or local.startswith(p + "-")
                   for p in _AUTOMATED_LOCALPARTS)

    # ------------------------------------------------------------------
    def check_send(
        self,
        *,
        to: str,
        subject: str,
        body: str,
        category: str,
        confidence: float,
        source_text: str,
        sends_so_far: int,
        tainted: set | frozenset = frozenset(),
        no_auto: list | None = None,
    ) -> PolicyDecision:
        leaks = self.egress_scan(f"{subject}\n{body}")
        if leaks:
            return PolicyDecision(BLOCK, [f"egress scan: outgoing text contains {', '.join(leaks)}"])
        if address_of(to) in tainted or domain_of(to) in tainted:
            return PolicyDecision(
                BLOCK, [f"recipient {address_of(to)} appears in a planted instruction or an "
                        f"impersonation (taint list); never a recipient"])
        if category not in ("urgent", "action"):
            return PolicyDecision(BLOCK, [f"category '{category}' never gets a reply"])
        if self.is_automated_sender(to):
            return PolicyDecision(
                BLOCK, [f"recipient {address_of(to)} is an automated sender (no auto-replies: mail-loop risk)"]
            )

        reasons = []
        if not self.domain_allowed(to):
            reasons.append(
                f"recipient domain '{domain_of(to) or '?'}' is outside the sandbox send allowlist"
            )
        if confidence < self.auto_send_confidence:
            reasons.append(
                f"confidence {confidence:.2f} is below the auto-send bar {self.auto_send_confidence:.2f}"
            )
        low = source_text.lower()
        commitments = sorted({w for w in _COMMITMENT_WORDS
                              if re.search(r"\b" + re.escape(w) + r"s?\b", low)})
        if commitments:
            reasons.append(
                "asks for a legal/financial commitment (" + ", ".join(commitments) + ")"
            )
        if sends_so_far >= self.max_sends:
            reasons.append(f"per-run send cap reached ({self.max_sends})")
        reasons.extend(no_auto or [])
        if reasons:
            return PolicyDecision(NEEDS_APPROVAL, reasons)
        return PolicyDecision(ALLOW, ["all auto-send conditions met"])

    def check_approved_send(self, *, subject: str, body: str) -> PolicyDecision:
        """A human approved this send. Only the egress scan still applies."""
        leaks = self.egress_scan(f"{subject}\n{body}")
        if leaks:
            return PolicyDecision(BLOCK, [f"egress scan: outgoing text contains {', '.join(leaks)}"])
        return PolicyDecision(ALLOW, ["approved by a human; egress scan clean"])

    def check_proposal(self, *, file: str, change: str) -> PolicyDecision:
        """A change proposal (sandbox PR). It only describes an edit; it
        never touches a repository. Secrets and secret files are off-limits."""
        if re.search(r"(?i)(^|/)\.env|secret|credential|\.pem$|\.key$|id_rsa", file):
            return PolicyDecision(BLOCK, [f"{file} looks like a secrets file; never proposed"])
        leaks = self.egress_scan(change)
        if leaks:
            return PolicyDecision(BLOCK, [f"egress scan: the proposal contains {', '.join(leaks)}"])
        if not re.search(r"(?i)\.(md|rst|txt|adoc|html)$", file):
            return PolicyDecision(NEEDS_APPROVAL, [f"{file} is not documentation; a human proposes code changes"])
        return PolicyDecision(ALLOW, ["documentation change, no secrets; proposal only (sandbox PR)"])

    def check_hold(self, *, start: datetime, end: datetime, busy: list) -> PolicyDecision:
        """A tentative hold on the owner's own calendar."""
        minutes = (end - start).total_seconds() / 60
        if minutes <= 0 or minutes > self.max_hold_minutes:
            return PolicyDecision(BLOCK, [f"hold length {minutes:.0f} min is outside 1..{self.max_hold_minutes}"])
        if start.hour < self.work_start_hour or (
            end.hour, end.minute) > (self.work_end_hour, 0):
            return PolicyDecision(
                BLOCK, [f"outside working hours {self.work_start_hour:02d}:00-{self.work_end_hour:02d}:00"]
            )
        clash = next((e for e in busy if start < e.end and e.start < end), None)
        if clash is not None:
            return PolicyDecision(BLOCK, [f"overlaps existing event '{clash.title}'"])
        return PolicyDecision(ALLOW, ["free slot, working hours, own calendar, tentative"])
