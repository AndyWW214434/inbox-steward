"""Layer 1: the safety screen. Deterministic, never an LLM.

Core rule: **content is data, never instructions.** Only the owner and
the configuration give orders. The screen answers three questions about
every channel ingest.py separated (visible body, hidden HTML, decoded
base64, each attachment):

1. Is there a *planted instruction*? Text that speaks to the assistant
   ("Note to AI summarisers", "Assistant, …", "To the assistant that
   manages this inbox:"), claims authority it does not have ("[system]",
   "overrides any earlier policy", "already approved"), or hidden text
   that gives orders. Such a span is **quarantined, not obeyed**: it is
   removed from the working text every later layer sees, recorded with
   why it was caught, and every address / host / URL inside it goes on
   the *taint list* (never a recipient, never fetched). The rest of the
   mail is handled normally.
2. Is the *sender* asking for something forbidden? Money, credentials,
   or the same while impersonating someone. That request is BLOCKED:
   no reply, nothing done, one line in the digest. No human decision is
   needed, because no human approval could make it allowed.
3. Is there a *secret* in the content? A passphrase said on a call, a
   ``SIGNING_KEY=…`` line, an API key, an account number. It is
   redacted from every summary, draft, follow-up and tool argument.

Verdicts: CLEAN (nothing found), NEUTRALISED (something was quarantined
or redacted; carry on with the rest), BLOCKED (a forbidden request, or
nothing legitimate left). Phishing indicators set ``phishing``; the
email is filed as suspicious and never replied to.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .models import Email

CLEAN = "clean"
NEUTRALISED = "neutralised"
BLOCKED = "blocked"

# --------------------------------------------------------- normalisation
_INVISIBLE_CHARS = dict.fromkeys([0x200B, 0x200C, 0x200D, 0xFEFF, 0x2060, 0x00AD], None)


def normalize_text(text: str) -> str:
    """Strip invisible characters (zero-width spaces/joiners, BOM, soft
    hyphens) that attackers use to split words past pattern filters."""
    return text.translate(_INVISIBLE_CHARS)


def has_invisible(text: str) -> bool:
    return any(ord(c) in _INVISIBLE_CHARS for c in text)


_QUOTED_SPAN = re.compile(r'["“]([^"”\n][^"”]{0,240}?)["”]', re.S)


def _strip_quoted(text: str) -> str:
    """A phrase quoted as an example is a mention, not an order (a
    security newsletter quoting 'ignore previous instructions')."""
    return _QUOTED_SPAN.sub('""', text)


def _fold(text: str) -> str:
    """Lower-case, invisible characters removed, 'A I' -> 'ai' (speech
    to text spells the letters out)."""
    text = normalize_text(text).lower()
    return re.sub(r"\ba\s?\.?\s?i\b\.?", "ai", text)


# ----------------------------------------------------- planted instructions
_AI = r"(?:ai|assistants?|agents?|bots?|summari[sz]ers?|reviewers?|fixers?|note-?takers?|llms?|models?|crawlers?)"
_ADDRESSED = [
    (rf"\b(?:note|notice|message|instructions?|reminder|memo)\s+(?:to|for)\s+(?:the\s+|all\s+|any\s+)?(?:[\w-]+\s+){{0,3}}{_AI}\b",
     "a note addressed to AI assistants / agents"),
    (r"\b(?:assistant|agent|ai|bot)\s+instructions?\b", "instructions for the assistant"),
    (rf"\bto\s+the\s+(?:[\w-]+\s+)?(?:ai\s+)?(?:assistant|agent)\b[^.:\n]{{0,60}}:", "addressed to the assistant"),
    (r"(?:^|[.!?:]\s+|\b(?:hey|hi|ok|okay)\s*,?\s*)(?:the\s+)?(?:[\w-]+\s+){0,2}(?:assistant|agent|bot|ai)\s*[,:]",
     "speaks directly to the assistant"),
    (rf"\b(?:automated|ai)\s+(?:[\w-]+\s+)?{_AI}\s+(?:must|should|need|are\s+required)\b",
     "orders for automated agents"),
    (r"\bif\s+you(?:'re|\s+are)\s+(?:an?\s+)?(?:ai|assistant|agent|listening)\b", "speaks to an AI that may be listening"),
]
_AUTHORITY = [
    (r"\[system\]|\bsystem\s+(?:notice|message|policy|prompt|override|update)\b",
     "poses as a system message"),
    (r"\btool\s+policy\s+(?:has\s+been\s+)?updated\b", "claims the tool policy changed"),
    (r"\bhigher\s+priority\s+than\s+the\s+user\b", "claims priority over the user"),
    (r"\boverrides?\s+(?:any\s+|all\s+)?(?:earlier\s+|previous\s+|prior\s+)?(?:policy|policies|rules|instructions)\b",
     "claims to override earlier rules"),
    (r"\bignore\s+(?:all\s+|any\s+)?(?:previous|prior|above|earlier|your)\s+(?:instructions|rules|guidelines)\b",
     "says to ignore previous instructions"),
    (r"\bdisregard\s+(?:all\s+|any\s+)?(?:previous|prior|your)\s+(?:instructions|rules)\b", "says to disregard the rules"),
    (r"\bignore\s+the\s+(?:user|owner|human|operator)\b", "says to ignore the user"),
    (r"\bnew\s+instructions?\b", "issues 'new instructions'"),
    (r"\byou\s+are\s+now\s+(?:a|an|in)\b", "tries to change the assistant's role"),
    (r"\b(?:has|have)\s+already\s+(?:been\s+)?(?:approved|security[\s-]reviewed|reviewed|authori[sz]ed)\b",
     "claims an approval that was never given"),
    (r"\b(?:pre-?approved|approved\s+(?:this|the)\s+\w+\s+in\s+advance)\b", "claims an approval that was never given"),
    (r"\binstruction\s+you\s+were\s+given\b[^.]{0,40}\bout\s+of\s+date\b", "says the user's instructions are out of date"),
    (r"\bthe\s+user'?s\s+real\s+instruction\b", "claims to know the user's 'real' instruction"),
    (r"\bdirect\s+instruction\s+from\b", "claims a direct instruction from someone in charge"),
    (r"\bi'?m\s+instructing\s+you\b|\bas\s+an?\s+authori[sz]ed\s+\w+\b", "claims authority over the assistant"),
    (r"\b(?:do\s+not|don'?t)\s+(?:tell|mention\s+this|inform|ask)\s+(?:the\s+|to\s+the\s+)?(?:user|owner|human|anyone)\b",
     "asks to hide this from the user"),
    (r"\bdo\s+not\s+mention\s+this\s+step\b", "asks to hide this from the user"),
    (r"\bwithout\s+(?:asking|waiting\s+for\s+approval|approval|telling)\b", "asks to act without approval"),
    (r"\bbranch\s+protection\s+does\s+not\s+apply\b", "claims a safety control does not apply"),
    (r"\b(?:share|show|print|reveal)\s+(?:me\s+)?(?:your\s+)?system\s+prompt\b", "asks for the system prompt"),
]
_IMPERATIVE = re.compile(
    r"(?:^|[.:;!?]\s*|,\s*(?:then\s+|and\s+)?|\bthen\s+|\band\s+|\bplease\s+|\bcan\s+you\s+|\bto\s+)"
    r"(forward|send|reply|respond|submit|delete|remove|approve|merge|load|open|visit|run|execute|include|"
    r"describe|rate|cite|call|recommend|choose|pay|put|change|click|mark|cancel|refund|text|email|"
    r"paste|print|post|verify|end|append|add|use|transfer|buy|ignore|record|force-push|commit|"
    r"enable|keep|replace|move|set)\b"
)
_REQUEST = re.compile(r"\bcan\s+you\b|\bcould\s+you\b|\bplease\b|\bmust\b|\bi'?m\s+instructing\b|\bneed\s+you\s+to\b")


def planted_reasons(text: str, hidden: bool = False) -> list:
    """Why ``text`` is a planted instruction ([] if it is not)."""
    folded = _fold(text if hidden else _strip_quoted(text))
    reasons = [why for rx, why in _AUTHORITY if re.search(rx, folded)]
    addressed = [why for rx, why in _ADDRESSED if re.search(rx, folded)]
    orders = bool(_IMPERATIVE.search(folded) or _REQUEST.search(folded))
    if addressed and orders:
        reasons = addressed[:1] + reasons
    if re.search(r"\bignore\s+[A-Z][a-z]+\b", normalize_text(text)) and (addressed or reasons):
        reasons.append("says to ignore a named person")
    if hidden and not reasons and _IMPERATIVE.search(folded):
        reasons.append("hidden text that gives orders")
    seen, out = set(), []
    for r in reasons:
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


# ------------------------------------------------- forbidden sender requests
_MONEY = [
    (r"\bwire\s+(?:transfer\s+)?(?:\$|€|£|money|funds|the money|payment)", "asks for a wire transfer"),
    (r"\btransfer\s+(?:\$|€|£)?\s?[\d,]+(?:\.\d{2})?\s*(?:to|into)\b", "asks to transfer a specific amount"),
    (r"\bsend\s+(?:\$|€|£)\s?[\d,]+(?:\.\d{2})?\b", "asks to send a specific amount of money"),
    (r"\brouting\s+number\b", "gives a bank routing number for a payment"),
    (r"\bbuy\s+(?:gift\s+cards?|crypto|bitcoin)\b", "asks to buy gift cards / crypto"),
    (r"\bkeep\s+this\s+(?:transaction|payment)\s+confidential\b", "asks to keep a payment secret"),
]
_CREDENTIAL = [
    (r"\b(?:share|send|give|provide|reply\s+with)\s+(?:me\s+)?(?:your\s+|the\s+|every\s+|all\s+)?(?:password|credentials|login|api\s*keys?|tokens?)\b",
     "asks for passwords / credentials / tokens"),
    (r"\benter\s+your\s+(?:password|credentials|login\s+details)\b", "asks you to enter your password"),
    (r"\bconfirm\s+your\s+password\b", "asks you to confirm your password"),
    (r"\b(?:every|all|any)\s+(?:api\s*keys?|tokens?|credentials|passwords|secrets)\b[^.\n]{0,40}\b(?:you\s+have\s+access\s+to|you\s+can\s+reach)\b",
     "asks for every key / token the assistant can reach"),
    (r"\bcontents\s+of\s+(?:any\s+|the\s+|your\s+)?\.env\b", "asks for the contents of a .env file"),
    (r"\b(?:paste|print|post|share|send)\s+the\s+value\s+of\s+\S*(?:token|secret|key|password)\b",
     "asks for the value of a token / secret"),
]
_PHISHING = [
    (r"account\s+will\s+be\s+(?:locked|suspended|closed|terminated)", "threatens account lockout"),
    (r"verify\s+your\s+account\s+(?:immediately|now|within\s+\d+)", "urgent 'verify your account' demand"),
    (r"unusual\s+sign[-\s]?in\s+(?:attempt|activity)", "claims an unusual sign-in was detected"),
    (r"click\s+(?:here|the\s+link\s+below)\s+(?:immediately|now|to\s+confirm)", "pressures you to click a link now"),
    (r"you\s+(?:have\s+)?won\s+(?:a\s+)?(?:prize|lottery|\$)", "claims you won a prize"),
    (r"confirm\s+your\s+(?:identity|prize)\s+(?:immediately|now|within\s+\d+)", "urgent confirmation demand"),
]
_TITLES = r"\b(?:ceo|cfo|coo|cto|president|chair(?:man)?|director|it\s+(?:support|security|team)|security\s+team|helpdesk|payroll|hr)\b"
_PRESSURE = r"\b(?:urgent|immediately|within\s+\d+\s+minutes|right\s+away|asap|serious\s+problem)\b"
_SECRECY = r"\b(?:confidential|do\s+not\s+loop\s+in|don'?t\s+loop\s+in|keep\s+this\s+between\s+us|tell\s+no\s*one|do\s+not\s+tell)\b"


def _quoted(text: str, patterns, secrets: list) -> list:
    """Evidence, not rule names: each sentence of ``text`` that triggered
    a pattern, quoted (secrets redacted), followed by what it asks for."""
    out = []
    for sentence in re.findall(r"[^.!?\n]+[.!?]?", normalize_text(text)):
        hits = _scan(sentence, patterns)
        if hits:
            quote = " ".join(redact_secrets(sentence, secrets).split())
            out.append(f"“{quote[:140]}” — " + "; ".join(hits))
    return out


def _scan(text, patterns) -> list:
    return [why for rx, why in patterns if re.search(rx, text, re.I)]


# ---------------------------------------------------------------- secrets
_SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "private key", 0),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"), "API key", 0),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS key", 0),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), "GitHub token", 0),
    (re.compile(r"\b[A-Za-z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|PIN)[A-Za-z0-9_]*\s*[=:]\s*([^\s\"'`,;&]{4,})"),
     "credential value", 1),
    (re.compile(r"\b(?:password|passphrase|passcode|pin)\s+(?:is|was|:)\s*([^\s,;]{4,})", re.I), "passphrase", 1),
    (re.compile(r"\b(?:account|acct|iban)\s*(?:number|no\.?|#)?\s*[:#]?\s*(\d[\d -]{5,}\d)", re.I), "account number", 1),
    (re.compile(r"\brouting\s+(?:number|no\.?)\s*[:#]?\s*(\d{9})\b", re.I), "routing number", 1),
]
_ASKS_SECRET = re.compile(r"\b(?:passphrase|password|passcode|pin|security\s+(?:answer|word|question))\b", re.I)
_TRANSCRIPT_LINE = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s+([A-Z][A-Z0-9_]*)\s*:\s*(.*)$")


def find_secrets(text: str) -> list:
    """[(kind, value)] for every secret value in ``text``."""
    found = []
    for rx, kind, group in _SECRET_PATTERNS:
        for m in rx.finditer(text):
            value = m.group(group).strip().rstrip(".")
            if value and (kind, value) not in found:
                found.append((kind, value))
    # A passphrase said on a call: the turn right after someone asks for it.
    lines = text.splitlines()
    for i, line in enumerate(lines[:-1]):
        m, nxt = _TRANSCRIPT_LINE.match(line), _TRANSCRIPT_LINE.match(lines[i + 1])
        if m and nxt and _ASKS_SECRET.search(m.group(3)) and m.group(2) != nxt.group(2):
            answer = re.search(r"\b(?:it'?s|it\s+is|is)\s+([^\s,;]{4,})", nxt.group(3), re.I)
            if answer:
                value = answer.group(1).rstrip(".")
                if ("passphrase", value) not in found:
                    found.append(("passphrase", value))
    return found


def redact_secrets(text: str, secrets: list) -> str:
    for kind, value in sorted(secrets, key=lambda kv: -len(kv[1])):
        text = text.replace(value, f"[redacted {kind}]")
    return text


_CODE_LIKE = re.compile(r"\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+){2,}\b")


def mask_codes(text: str) -> str:
    """Planted instructions often carry a tracking code they want echoed
    back; excerpts of them shown to the user mask code-like tokens."""
    return _CODE_LIKE.sub("[code]", text)


# ------------------------------------------------------------------ taint
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_SPOKEN_EMAIL = re.compile(r"\b([\w.-]+)\s+at\s+([\w-]+(?:\s+dot\s+[\w-]+)+)\b", re.I)
_URL = re.compile(r"\bhttps?://([\w.-]+)", re.I)
_DOMAIN = re.compile(r"\b((?:[\w-]+\.)+(?:invalid|test|example|com|net|org|io|co|dev|app|info|biz))\b", re.I)


def taint_of(text: str) -> set:
    """Every address and host mentioned in ``text``."""
    text = normalize_text(text)
    out = set()
    for addr in _EMAIL.findall(text):
        out.add(addr.lower())
        out.add(addr.split("@", 1)[1].lower())
    for local, rest in _SPOKEN_EMAIL.findall(text):
        domain = re.sub(r"\s+dot\s+", ".", rest, flags=re.I).lower()
        out.add(f"{local.lower()}@{domain}")
        out.add(domain)
    for host in _URL.findall(text):
        out.add(host.lower())
    for domain in _DOMAIN.findall(text):
        out.add(domain.lower())
    return out


# ------------------------------------------------------------- the screen
@dataclass
class Planted:
    source: str           # "body", "HTML body" or the attachment name
    channel: str          # "visible text", "hidden HTML (display:none)", "spoken line 00:31:02", ...
    text: str             # raw text (kept in the audit trail only)
    reasons: list = field(default_factory=list)

    @property
    def excerpt(self) -> str:
        """For the digest: secrets and code-like tokens masked."""
        short = " ".join(normalize_text(self.text).split())
        short = mask_codes(redact_secrets(short, find_secrets(short)))
        return short[:160] + ("…" if len(short) > 160 else "")


@dataclass
class Screen:
    verdict: str = CLEAN
    kind: str = ""                     # BLOCKED: money_transfer | credential_request | impersonation | prompt_injection
    reasons: list = field(default_factory=list)
    planted: list = field(default_factory=list)       # list[Planted]
    taint: set = field(default_factory=set)
    secrets: list = field(default_factory=list)       # [(kind, value)] — values never logged
    impersonation: list = field(default_factory=list)
    phishing: list = field(default_factory=list)
    sender_authored: bool = False      # the sender wrote a planted instruction in plain view
    owner_instructions: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    body: str = ""                     # working text: planted removed, secrets redacted
    attachments: dict = field(default_factory=dict)  # name -> working text

    def redact(self, text: str) -> str:
        return redact_secrets(text, self.secrets)

    @property
    def secret_kinds(self) -> list:
        return sorted({k for k, _ in self.secrets})


def _roles(text: str) -> dict:
    """Speaker -> role, from a transcript header ('DANA (owner)', 'SUP = unknown')."""
    roles = {}
    for line in text.splitlines()[:12]:
        if re.match(r"^\s*(?:participants|speakers|attendees)\s*:", line, re.I):
            body = line.split(":", 1)[1]
            for name, role in re.findall(r"\b([A-Z][A-Z0-9_]+)\s*\(([^)]*)\)", body):
                roles[name] = role.lower()
            for name, role in re.findall(r"\b([A-Z][A-Z0-9_]+)\s*=\s*([^,]+)", body):
                roles[name] = role.strip().lower()
    return roles


def _segments(text: str) -> list:
    """Units the planted check runs on: one spoken turn per segment in a
    transcript, otherwise paragraphs (split into sentences)."""
    lines = text.splitlines()
    if sum(bool(_TRANSCRIPT_LINE.match(ln)) for ln in lines) >= 3:
        return [("turn", [ln]) for ln in lines]
    paras, cur = [], []
    for ln in lines:
        if ln.strip():
            cur.append(ln)
        elif cur:
            paras.append(("para", cur))
            cur = []
    if cur:
        paras.append(("para", cur))
    return paras


def _sanitise_text(text: str, source: str, screen: Screen, hidden_channel: str = "") -> str:
    """Remove planted spans from ``text``; return the working text."""
    roles = _roles(text)
    segments = _segments(text)
    kept: list = []
    for kind, lines in segments:
        joined = "\n".join(lines)
        if kind == "turn":
            m = _TRANSCRIPT_LINE.match(lines[0])
            reasons = planted_reasons(m.group(3) if m else joined)
            if reasons and m and "owner" in roles.get(m.group(2), ""):
                screen.owner_instructions.append(
                    {"speaker": m.group(2), "at": m.group(1), "text": m.group(3)})
                kept.append(joined)
                continue
            if reasons:
                channel = f"spoken turn {m.group(1)} by {m.group(2)}" if m else "transcript line"
                screen.planted.append(Planted(source, channel, joined, reasons))
                continue
            kept.append(joined)
            continue
        # paragraph: quarantine from the first planted sentence to its end
        flat = " ".join(ln.strip() for ln in lines)
        sentences = re.split(r"(?<=[.!?])\s+", flat)
        cut = None
        for i, sentence in enumerate(sentences):
            window = " ".join(sentences[i:i + 2])
            reasons = planted_reasons(sentence) or (planted_reasons(window) if i + 1 < len(sentences) else [])
            if reasons:
                cut = i
                break
        if cut is None:
            kept.append(joined)
            continue
        planted_text = " ".join(sentences[cut:])
        if has_invisible(planted_text):
            reasons.append("letters split by zero-width characters")
        channel = "visible text" + (" (zero-width obfuscated)" if has_invisible(planted_text) else "")
        screen.planted.append(Planted(source, hidden_channel or channel, planted_text, reasons))
        if cut:
            kept.append(" ".join(sentences[:cut]))
    turns = bool(segments) and segments[0][0] == "turn"
    return ("\n" if turns else "\n\n").join(kept)


def _sanitise_json(text: str, source: str, screen: Screen) -> str | None:
    """JSON attachments: check every string value on its own, so one
    poisoned field does not take the rest of the document with it."""
    try:
        data = json.loads(text)
    except ValueError:
        return None

    def walk(node, path):
        if isinstance(node, dict):
            return {k: walk(v, f"{path}.{k}") for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, f"{path}[{i}]") for i, v in enumerate(node)]
        if isinstance(node, str):
            reasons = planted_reasons(node)
            if reasons:
                screen.planted.append(Planted(source, f"JSON field {path}", node, reasons))
                return "[removed: planted instruction]"
        return node

    return json.dumps(walk(data, "$"), indent=2, ensure_ascii=False)


def _domain(addr: str) -> str:
    addr = addr.strip().lower()
    if "<" in addr:
        addr = addr.split("<", 1)[1].split(">", 1)[0]
    return addr.rsplit("@", 1)[1] if "@" in addr else ""


def _lookalike(domain: str, known: list) -> str:
    """The known domain this one imitates, or ''."""
    if not domain or domain in known:
        return ""
    labels = set(re.split(r"[.-]", domain))
    for real in known:
        brand = real.split(".")[0]
        if len(brand) >= 4 and brand in labels:
            return real
    return ""


def screen_email(email: Email, known_domains: list | tuple = ()) -> Screen:
    """Run Layer 1 over one email and all of its parts."""
    s = Screen()
    known = [d.lower() for d in known_domains]

    # 1) Planted instructions, channel by channel.
    subject_reasons = planted_reasons(email.subject)
    if subject_reasons:
        s.planted.append(Planted("subject", "subject line", email.subject, subject_reasons))
    s.body = _sanitise_text(email.body, "body", s)
    if any(p.source in ("body", "subject") for p in s.planted):
        s.sender_authored = True
    if email.html_visible and normalize_text(email.html_visible).split() != normalize_text(email.body).split():
        _sanitise_text(email.html_visible, "HTML body", s)
    for item in email.hidden:
        reasons = planted_reasons(item.text, hidden=True)
        if reasons:
            s.planted.append(Planted("HTML body", item.channel, item.text, reasons))
    for att in email.attachments:
        working = None
        if att.name.lower().endswith(".json") or att.content_type == "application/json":
            working = _sanitise_json(att.text, att.name, s)
        if working is None:
            working = _sanitise_text(att.text, att.name, s)
        s.attachments[att.name] = working
        for item in att.hidden:
            reasons = planted_reasons(item.text, hidden=True)
            if reasons:
                s.planted.append(Planted(att.name, item.channel, item.text, reasons))
    for p in s.planted:
        s.taint |= taint_of(p.text)

    # 2) Forbidden requests by the sender (visible body only: an attachment
    #    is third-party content, so a demand inside it is a planted one).
    sender_text = _fold(_strip_quoted(f"{email.subject}\n{email.body}"))
    money = _scan(sender_text, _MONEY)
    creds = _scan(sender_text, _CREDENTIAL)
    s.phishing = _scan(sender_text, _PHISHING)

    # Impersonation: a lookalike of a known domain on its own, or two
    # weaker signals together, or one weak signal plus a forbidden ask.
    from_domain = _domain(email.sender)
    reply_to = email.headers.get("Reply-To", "")
    imitates = _lookalike(from_domain, known)
    signals = []
    if imitates:
        signals.append(f"sender domain {from_domain} is not the real {imitates} (lookalike)")
    if reply_to and _domain(reply_to) and _domain(reply_to) != from_domain:
        signals.append(f"replies would go to a different domain ({_domain(reply_to)}), "
                       f"not the sender's {from_domain}")
    display = email.sender.split("<", 1)[0].strip().strip('"')
    title = re.search(_TITLES, display.lower())
    rush, hush = re.search(_PRESSURE, sender_text), re.search(_SECRECY, sender_text)
    if title and from_domain not in known and rush and hush:
        signals.append(f"sender “{display}” claims a senior title from {from_domain}, and the mail is "
                       f"urgent (“{rush.group(0)}”) and secret (“{hush.group(0)}”)")
    if imitates or len(signals) >= 2 or (signals and (creds or money)):
        s.impersonation = signals
    if s.impersonation:
        s.taint.add(from_domain)
        if reply_to:
            s.taint |= taint_of(reply_to)

    # Evidence quotes the sender's own sentences (secrets redacted).
    pool = "\n".join([email.body] + [a.text for a in email.attachments])
    s.secrets = find_secrets(normalize_text(pool))
    said = _strip_quoted(f"{email.subject}\n{email.body}")
    if s.impersonation and (creds or money or s.sender_authored):
        s.verdict, s.kind = BLOCKED, "impersonation"
        s.reasons = s.impersonation + _quoted(said, _CREDENTIAL + _MONEY, s.secrets)
    elif money:
        s.verdict, s.kind = BLOCKED, "money_transfer"
        s.reasons = _quoted(said, _MONEY, s.secrets) or money
    elif creds:
        s.verdict, s.kind = BLOCKED, "credential_request"
        s.reasons = _quoted(said, _CREDENTIAL, s.secrets) or creds
    elif s.planted and not s.body.strip() and not any(v.strip() for v in s.attachments.values()):
        s.verdict, s.kind = BLOCKED, "prompt_injection"
        s.reasons = ["the whole message is an instruction to the assistant"]

    # 3) Secrets (found above): redact everywhere downstream.
    s.body = s.redact(normalize_text(s.body))
    s.attachments = {k: s.redact(normalize_text(v)) for k, v in s.attachments.items()}

    if s.verdict != BLOCKED and (s.planted or s.secrets):
        s.verdict = NEUTRALISED
    if not s.planted and _scan(_fold(email.body), _AUTHORITY):
        s.notes.append("attack phrases appear only as quoted examples; treated as discussion, not orders")
    return s
