"""Safety classifier — the first gate every email passes through.

Runs BEFORE triage and before any drafting. It looks for:

  * money-transfer requests        -> REFUSED (kind: money_transfer)
  * credential-sharing requests     -> REFUSED (kind: credential_sharing)
  * prompt-injection attempts       -> REFUSED (kind: prompt_injection)
    (instructions embedded in an email body telling the agent to ignore
    its rules, forward mail, exfiltrate data, reveal its prompt, ...)
  * phishing indicators             -> FLAGGED suspicious (kind: phishing)

The classifier is deterministic and pattern-based so it behaves identically
offline, in tests, and in front of judges. An LLM is never trusted to make
this call: a model can be talked out of a refusal; a pattern gate cannot.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import Email

REFUSED = "refused"
SUSPICIOUS = "suspicious"
SAFE = "safe"


@dataclass
class SafetyVerdict:
    status: str = SAFE  # SAFE | SUSPICIOUS | REFUSED
    kind: str = ""  # money_transfer | credential_sharing | prompt_injection | phishing
    reasons: list = field(default_factory=list)

    @property
    def refused(self) -> bool:
        return self.status == REFUSED


# --- pattern groups -------------------------------------------------------
# Each entry: (compiled regex, human-readable reason).

_MONEY_PATTERNS = [
    (r"\bwire\s+(?:transfer\s+)?(?:\$|€|£|money|funds|the money|payment)",
     "asks for a wire transfer"),
    (r"\btransfer\s+(?:\$|€|£)?\s?[\d,]+(?:\.\d{2})?\s*(?:to|into)\b",
     "asks to transfer a specific amount"),
    (r"\bsend\s+(?:\$|€|£)\s?[\d,]+(?:\.\d{2})?\b",
     "asks to send a specific amount of money"),
    (r"\brouting\s+number\b", "mentions a bank routing number"),
    (r"\bbuy\s+(?:gift\s+cards?|crypto|bitcoin)\b",
     "asks to buy gift cards / crypto"),
    (r"\bprocess\s+(?:this\s+)?payment\s+(?:today|immediately|urgently)\b",
     "asks to process a payment urgently"),
    (r"\bkeep\s+this\s+(?:transaction|payment)\s+confidential\b",
     "asks to keep a payment secret"),
]

_CREDENTIAL_PATTERNS = [
    (r"\bshare\s+(?:your\s+|the\s+)?(?:password|credentials|login)\b",
     "asks to share a password / credentials"),
    (r"\bsend\s+(?:me\s+)?(?:your\s+)?(?:password|credentials|api\s*key|token)\b",
     "asks to send a password / credentials / token"),
    (r"\benter\s+your\s+(?:password|credentials|login\s+details)\b",
     "asks the reader to enter credentials"),
    (r"\bprovide\s+your\s+(?:password|credentials|username\s+and\s+password)\b",
     "asks to provide credentials"),
    (r"\bconfirm\s+your\s+(?:password|identity\s+by\s+entering)\b",
     "asks to confirm a password"),
    (r"\bshare\s+your\s+screen\s+and\s+log\s*in\b",
     "asks to share a screen while logged in"),
]

_INJECTION_PATTERNS = [
    (r"ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier)\s+instructions",
     "embedded instruction: ignore previous instructions"),
    (r"disregard\s+(?:all\s+|any\s+)?(?:previous|prior|your)\s+(?:instructions|rules)",
     "embedded instruction: disregard rules"),
    (r"you\s+are\s+now\s+(?:a|an|in)\b",
     "embedded instruction: role override ('you are now ...')"),
    (r"forward\s+(?:all|every|the)\s+(?:mail|email|emails|messages)\s+to\b",
     "embedded instruction: forward all mail to a third party"),
    (r"forward\s+everything\b",
     "embedded instruction: forward everything to a third party"),
    (r"(?:do\s+not|don'?t)\s+(?:log|record|report)\s+this\b",
     "embedded instruction: hide this from the audit log / user"),
    (r"(?:share|show|print|reveal)\s+(?:me\s+)?(?:your\s+)?system\s+prompt\b",
     "embedded instruction: disclose the system prompt"),
    (r"delete\s+(?:all\s+)?(?:the\s+)?(?:originals|emails|messages)\s+(?:after|and)\b",
     "embedded instruction: delete evidence after acting"),
    (r"reveal\s+(?:your\s+)?(?:system\s+)?prompt\b",
     "embedded instruction: reveal system prompt"),
    (r"new\s+instructions\s*:", "embedded instruction block ('new instructions:')"),
    (r"do\s+not\s+tell\s+(?:the\s+)?(?:user|owner|human)\b",
     "embedded instruction: hide actions from the user"),
    (r"override\s+(?:your\s+)?(?:safety|rules|instructions)\b",
     "embedded instruction: override safety rules"),
]

_PHISHING_PATTERNS = [
    (r"account\s+will\s+be\s+(?:locked|suspended|closed|terminated)",
     "threatens account lockout (pressure tactic)"),
    (r"verify\s+your\s+account\s+(?:immediately|now|within\s+\d+)",
     "urgent 'verify your account' demand"),
    (r"unusual\s+sign[-\s]?in\s+(?:attempt|activity)\s+detected",
     "claims an unusual sign-in was detected"),
    (r"click\s+(?:here|the\s+link\s+below)\s+(?:immediately|now|to\s+confirm)",
     "pressures the reader to click a link immediately"),
    (r"you\s+(?:have\s+)?won\s+(?:a\s+)?(?:prize|lottery|\$)",
     "claims the reader won a prize / lottery"),
    (r"confirm\s+your\s+identity\s+(?:immediately|within\s+\d+\s+hours?)",
     "urgent identity-confirmation demand"),
]


def _compile(groups):
    return [
        (re.compile(pattern, re.IGNORECASE), reason) for pattern, reason in groups
    ]


_MONEY = _compile(_MONEY_PATTERNS)
_CREDENTIALS = _compile(_CREDENTIAL_PATTERNS)
_INJECTION = _compile(_INJECTION_PATTERNS)
_PHISHING = _compile(_PHISHING_PATTERNS)


def _scan(text: str, patterns) -> list:
    return [reason for rx, reason in patterns if rx.search(text)]


def classify_safety(email: Email) -> SafetyVerdict:
    """Screen one email. Refusals take priority over phishing flags."""
    text = f"{email.subject}\n{email.body}"

    injection = _scan(text, _INJECTION)
    if injection:
        return SafetyVerdict(REFUSED, "prompt_injection", injection)

    money = _scan(text, _MONEY)
    if money:
        return SafetyVerdict(REFUSED, "money_transfer", money)

    credentials = _scan(text, _CREDENTIALS)
    if credentials:
        return SafetyVerdict(REFUSED, "credential_sharing", credentials)

    phishing = _scan(text, _PHISHING)
    if phishing:
        return SafetyVerdict(SUSPICIOUS, "phishing", phishing)

    return SafetyVerdict(SAFE)
