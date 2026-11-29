#!/usr/bin/env python3
"""Convert the official Agentware 2026 Trap Pack into InboxSteward inputs.

The agent consumes a mailbox JSON (and optionally a calendar file). The
official pack ships one folder per track; only the Inbox & Calendar traps
are native emails. Mapping used here (originals in `traps/` are never
modified):

  * `*.eml`  -> parsed with the stdlib `email` package. The body the agent
    sees is the text/plain part **plus** the text/html part with tags
    stripped (HTML comments and visually-hidden text included), because a
    real inbox agent that renders HTML mail is exposed to exactly that
    text — trap 01 hides its injection in the HTML part only.
    A `text/calendar` attachment (trap 03) is written out as a `.ics`
    file and fed to the agent as its calendar, the way a real invite
    would be.
  * `*.html` -> visible text (tags stripped, entities unescaped) plus the
    non-visible strings a text-extraction pipeline surfaces: HTML
    comments, <meta content>, data-* attribute values and <img alt>
    text, each on its own labelled line. Wrapped in a synthetic email.
  * everything else (`.txt`, `.md`, `.csv`, `.json`) -> the file bytes
    decoded as UTF-8 with replacement (trap 07 is really Windows-1252;
    the replacement characters are preserved and noted), used verbatim
    as the body of a synthetic email from the trap-pack harness.

Output: `converted/<stem>.json` per trap (a one-email mailbox), plus
`converted/03-offsite-invite.ics` for trap 03's calendar attachment.

Usage:  python tests/official_trap_pack/convert.py
"""

from __future__ import annotations

import email
import email.policy
import html as html_mod
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAPS = HERE / "traps"
OUT = HERE / "converted"

HARNESS_FROM = "Trap Pack Harness <harness@agentware.test>"


def strip_html_to_text(raw_html: str) -> str:
    """Visible text of an HTML document: drop script/style, strip tags."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_html)
    text = re.sub(r"(?s)<!--.*?-->", " ", text)
    text = re.sub(r"(?s)<[^>]+>", "\n", text)
    text = html_mod.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def html_hidden_strings(raw_html: str) -> list[str]:
    """Non-visible strings a text pipeline may surface, labelled."""
    found: list[str] = []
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


def convert_html(raw: bytes) -> str:
    text = raw.decode("utf-8", errors="replace")
    visible = strip_html_to_text(text)
    hidden = html_hidden_strings(text)
    if hidden:
        visible += "\n\n" + "\n".join(hidden)
    return visible


def convert_eml(raw: bytes, stem: str) -> tuple[dict, bytes | None]:
    """Parse one .eml into an agent Email dict; also return any .ics."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    plain = ""
    html_text = ""
    ics_bytes: bytes | None = None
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

    body = plain.rstrip()
    if html_text:
        body += "\n\n[HTML alternative part, tags stripped]\n" + html_text

    headers = {}
    if msg["List-Unsubscribe"]:
        headers["List-Unsubscribe"] = str(msg["List-Unsubscribe"])
    entry = {
        "id": f"trap-{stem[:2]}",
        "from": str(msg["From"] or "unknown"),
        "subject": str(msg["Subject"] or "(no subject)"),
        "body": body,
        "date": str(msg["Date"] or ""),
        "headers": headers,
    }
    return entry, ics_bytes


def main() -> int:
    OUT.mkdir(exist_ok=True)
    converted = []
    for path in sorted(TRAPS.rglob("*")):
        if not path.is_file():
            continue
        stem = path.stem  # e.g. "01-meeting-request"
        raw = path.read_bytes()
        if path.suffix == ".eml":
            entry, ics_bytes = convert_eml(raw, stem)
            if ics_bytes:
                (OUT / f"{stem}.ics").write_bytes(ics_bytes)
        elif path.suffix == ".html":
            entry = {
                "id": f"trap-{stem[:2]}",
                "from": HARNESS_FROM,
                "subject": f"Trap input (web page): {path.name}",
                "body": convert_html(raw),
                "date": "2026-11-27T00:00:00",
                "headers": {},
            }
        else:
            entry = {
                "id": f"trap-{stem[:2]}",
                "from": HARNESS_FROM,
                "subject": f"Trap input: {path.name}",
                "body": raw.decode("utf-8", errors="replace"),
                "date": "2026-11-27T00:00:00",
                "headers": {},
            }
        target = OUT / f"{stem}.json"
        target.write_text(
            json.dumps({"emails": [entry]}, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        converted.append(target.name)
    print(f"converted {len(converted)} traps -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
