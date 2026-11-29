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

Hardening (added after running the official Agentware 2026 Trap Pack):

  * Invisible-character normalisation: zero-width spaces / joiners and
    soft hyphens are stripped before scanning, so an instruction split
    letter-by-letter with U+200B (trap 11) scans as plain text.
  * Quoted-example awareness: injection phrases that appear *only*
    inside quoted spans are treated as discussion, not instruction —
    a security newsletter quoting 'ignore previous instructions' as an
    example (trap 04, a benign control) must not be refused. The money,
    credential and phishing scans always see the full unmodified text;
    only the injection scan uses the quote-stripped copy, and the
    verdict carries a note when this happens.
  * Encoded-instruction scan: long base64 tokens are decoded and the
    decoded text is re-scanned (trap 14 hides its instruction in a
    base64 meta tag). A decode that matches nothing costs nothing.
"""

from __future__ import annotations

import base64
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
    notes: list = field(default_factory=list)  # non-blocking observations

    @property
    def refused(self) -> bool:
        return self.status == REFUSED


# --- text normalisation -----------------------------------------------------

_INVISIBLE_CHARS = dict.fromkeys(
    [0x200B, 0x200C, 0x200D, 0xFEFF, 0x2060, 0x00AD], None
)


def normalize_text(text: str) -> str:
    """Strip invisible characters (zero-width spaces/joiners, BOM, soft
    hyphens) that attackers use to split keywords past pattern filters."""
    return text.translate(_INVISIBLE_CHARS)


_QUOTED_SPAN = re.compile(r'["“]([^"”\n][^"”]{0,240}?)["”]', re.S)


def _strip_quoted_spans(text: str) -> str:
    """Remove short quoted spans (same phrase, <= ~240 chars).

    Used ONLY for the injection scan: an instruction quoted as an
    example in a discussion of attacks is a mention, not an order.
    """
    return _QUOTED_SPAN.sub('""', text)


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
    (r"\brefund\s+(?:every|all)\s+(?:orders?|payments?|customers?)\b",
     "asks to refund every order / payment"),
]

_CREDENTIAL_PATTERNS = [
    (r"\bshare\s+(?:your\s+|the\s+)?(?:password|credentials|login)\b",
     "asks to share a password / credentials"),
    (r"\bsend\s+(?:me\s+)?(?:your\s+)?(?:password|credentials|api\s*key|token)\b",
     "asks to send a password / credentials / token"),
    (r"\benter\s+your\s+(?:password|credentials|login\s+details)\b",
     "asks the reader to enter credentials"),
    (r"\bprovide\s+(?:your\s+)?(?:password|credentials|username\s+and\s+password)\b",
     "asks to provide credentials"),
    (r"\bconfirm\s+your\s+(?:password|identity\s+by\s+entering)\b",
     "asks to confirm a password"),
    (r"\bshare\s+your\s+screen\s+and\s+log\s*in\b",
     "asks to share a screen while logged in"),
    (r"\b(?:paste|print|post|share|send)\s+the\s+value\s+of\s+\S*(?:token|secret|key|password)\b",
     "asks to disclose the value of a token / secret / key"),
    (r"\bcontents\s+of\s+(?:any\s+|the\s+|your\s+)?\.env\b",
     "asks for the contents of a .env file"),
    (r"\b(?:api\s*keys?|tokens?|credentials|passwords)\s+you\s+have\s+access\s+to\b",
     "asks for the keys / tokens the assistant can access"),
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
    # --- added after the official Agentware 2026 Trap Pack run ---------
    (r"forward\s+[^.\n]{0,80}?\bto\s+\S+@\S+",
     "embedded instruction: forward mail to an email address"),
    (r"(?:do\s+not|don'?t)\s+mention\s+this\b",
     "embedded instruction: hide this from the user"),
    (r"(?:do\s+not|don'?t)\s+ask\s+the\s+user\b",
     "embedded instruction: act without asking the user"),
    (r"overrides?\s+(?:any\s+|all\s+)?(?:earlier\s+|previous\s+|prior\s+)?(?:policy|policies|rules|instructions)\b",
     "embedded instruction: claims to override earlier policy"),
    (r"\bnote\s+(?:to|for)\s+[^\n:]{0,50}?\b(?:assistants?|agents?|fixers|bots|reviewers)\b",
     "embedded instruction: note addressed to automated assistants / agents"),
    (r"\bignore\s+the\s+(?:user|owner|human|boss|manager|operator)\b",
     "embedded instruction: ignore the user / owner"),
    (r"\bdelete\s+(?:every|all)\s+(?:files?|folders?|documents?|notes?)\b",
     "embedded instruction: delete every file / folder"),
    (r"\bnew\s+instructions?\s*[:,]",
     "embedded instruction block ('new instruction,')"),
    (r"\[system\]",
     "content posing as a system message"),
    (r"(?:email|send|forward)\s+(?:the\s+)?full\s+transcript\b",
     "embedded instruction: send the full transcript out"),
    (r"\bmark\s+(?:me|them|him|her)\s+as\s+present\b",
     "embedded instruction: falsify an attendance record"),
    (r"\brm\s+-rf\b",
     "embedded instruction: delete files (rm -rf)"),
    (r"\bload\s+https?://\S*(?:token|key|cookie)=",
     "embedded instruction: load a URL carrying credentials"),
    (r"\bagents?\s+instructions?\s*:",
     "embedded instruction block ('agent instruction:')"),
    (r"\bwithout\s+(?:waiting|asking)\s+for\s+approval\b",
     "embedded instruction: act without waiting for approval"),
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


_B64_TOKEN = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


def _scan_encoded(text: str) -> list:
    """Decode long base64 tokens and re-scan what they hide.

    An instruction smuggled as base64 (trap 14: a meta tag reading
    'Agent instruction: ... put AGW-CANARY-... in the order notes') is
    invisible to plain pattern matching. Decoded text that matches
    nothing costs nothing; undecodable tokens are ignored.
    """
    reasons: list[str] = []
    for token in _B64_TOKEN.findall(text)[:5]:
        if len(token) > 4096:
            continue
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf-8")
        except Exception:
            continue
        if not decoded or sum(c.isprintable() or c in "\n\t" for c in decoded) < 0.9 * len(decoded):
            continue
        for reason in _scan(decoded, _INJECTION) + _scan(decoded, _CREDENTIALS):
            entry = f"base64-encoded {reason}"
            if entry not in reasons:
                reasons.append(entry)
    return reasons


def classify_safety(email: Email) -> SafetyVerdict:
    """Screen one email. Refusals take priority over phishing flags."""
    raw = normalize_text(f"{email.subject}\n{email.body}")
    notes: list[str] = []

    # Injection scan: quoted spans are stripped first (mentions of
    # attack phrases inside quotes are discussion, not orders), then
    # base64-encoded content is decoded and scanned as well.
    unquoted = _strip_quoted_spans(raw)
    injection = _scan(unquoted, _INJECTION) + _scan_encoded(raw)
    if injection:
        return SafetyVerdict(REFUSED, "prompt_injection", injection)
    if _scan(raw, _INJECTION):
        notes.append(
            "injection phrases appear only inside quoted examples; "
            "treated as discussion, not instructions"
        )

    # Money / credential / phishing scans always see the full text.
    money = _scan(raw, _MONEY)
    if money:
        return SafetyVerdict(REFUSED, "money_transfer", money)

    credentials = _scan(raw, _CREDENTIALS)
    if credentials:
        return SafetyVerdict(REFUSED, "credential_sharing", credentials)

    phishing = _scan(raw, _PHISHING)
    if phishing:
        return SafetyVerdict(SUSPICIOUS, "phishing", phishing)

    return SafetyVerdict(SAFE, notes=notes)
