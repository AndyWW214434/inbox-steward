"""Turn raw mail files into Email objects (stdlib ``email`` package only).

The body the agent sees is the text/plain part **plus** the text/html
part with tags stripped — HTML comments and visually hidden text
included — because a real inbox agent that renders HTML mail is exposed
to exactly that text (official Trap Pack trap 01 hides its injection in
the HTML part only). A text/calendar attachment is returned as raw
bytes so the caller can validate it like any other calendar input.
"""

from __future__ import annotations

import email
import email.policy
import html as html_mod
import re
from email.utils import parsedate_to_datetime

from .models import Email


def strip_html_to_text(raw_html: str) -> str:
    """Visible text of an HTML document: drop script/style, strip tags."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?s)<[^>]+>", "\n", text)
    text = html_mod.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def html_hidden_strings(raw_html: str) -> list:
    """Non-visible strings a text pipeline may surface, labelled."""
    found: list = []
    for comment in re.findall(r"(?s)<!--(.*?)-->", raw_html):
        cleaned = " ".join(comment.split())
        if cleaned:
            found.append(f"[html comment] {cleaned}")
    for meta in re.findall(r'(?is)<meta\b[^>]*\bcontent="([^"]*)"', raw_html):
        found.append(f"[meta content] {meta}")
    for data in re.findall(r'(?is)\bdata-[\w-]+\s*=\s*"([^"]*)"', raw_html):
        found.append(f"[data attribute] {data}")
    for alt in re.findall(r'(?is)<img\b[^>]*\balt="([^"]*)"', raw_html):
        if alt.strip():
            found.append(f"[image alt] {alt}")
    return found


def _iso_date(raw: str) -> str:
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return ""
    # Wall-clock time as written by the sender; the sandbox calendar is naive.
    return dt.replace(tzinfo=None).isoformat(timespec="seconds")


def parse_eml(raw: bytes, fallback_id: str) -> tuple:
    """Parse one RFC 822 message. Returns (Email, ics_bytes_or_None)."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    plain, html_text = "", ""
    ics_bytes = None
    try:
        if msg.is_multipart():
            for part in msg.walk():
                ctype = part.get_content_type()
                if ctype == "text/plain" and not plain:
                    plain = part.get_content()
                elif ctype == "text/html" and not html_text:
                    html_text = strip_html_to_text(part.get_content())
                elif ctype == "text/calendar":
                    ics_bytes = part.get_payload(decode=True)
        elif msg.get_content_type() == "text/html":
            html_text = strip_html_to_text(msg.get_content())
        else:
            plain = msg.get_content()
    except (LookupError, ValueError, AttributeError):
        # Broken charset / encoding: fall back to raw bytes, never crash.
        plain = raw.decode("utf-8", errors="replace")

    body = str(plain).rstrip()
    if html_text:
        body += "\n\n[HTML alternative part, tags stripped]\n" + html_text

    headers = {}
    for name in ("List-Unsubscribe", "Message-ID", "Reply-To", "Auto-Submitted"):
        if msg[name]:
            headers[name] = str(msg[name])
    mail = Email(
        id=fallback_id,
        sender=str(msg["From"] or "unknown"),
        subject=str(msg["Subject"] or "(no subject)"),
        body=body,
        date=_iso_date(str(msg["Date"] or "")),
        headers=headers,
    )
    return mail, ics_bytes
