"""Layer 0: ingest. Take a raw message apart, judge nothing.

Everything an attacker can hide in is separated from what a person
reading the mail would see, so the later layers can treat each part
differently:

  * MIME parts: the text/plain body, the text/html body, a text/calendar
    invite and every attachment, with its original bytes kept.
  * Charsets: decode as declared; if the bytes are not valid in that
    charset, try UTF-8, then Windows-1252, and record that the
    declaration was wrong (official trap 07).
  * HTML: the *visible* text (what renders) is split from the *hidden*
    text: comments, display:none (inline or via a <style> class),
    visibility:hidden, font-size 0/1px, text coloured like its
    background or transparent, off-screen positioning, and the alt /
    meta / data-* attributes a text pipeline would surface.
  * base64: long base64 tokens in hidden text are decoded into their
    own hidden channel (official trap 14).

Zero-width characters are left in place here; the safety screen
(Layer 1) strips them and records which lines carried them.
"""

from __future__ import annotations

import base64
import email
import email.policy
import re
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

from .models import Attachment, Email, Hidden

_BLOCK_TAGS = {
    "p", "div", "br", "tr", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "figure", "figcaption", "footer", "header", "section", "article",
    "form", "blockquote", "pre", "title", "label", "button", "select", "small",
}
_VOID_TAGS = {"br", "img", "input", "meta", "link", "hr", "source", "wbr", "col", "area"}
_SKIP_TAGS = {"script", "style", "noscript", "template"}


def _style_map(style: str) -> dict:
    out = {}
    for decl in style.split(";"):
        if ":" in decl:
            key, _, value = decl.partition(":")
            out[key.strip().lower()] = value.strip().lower()
    return out


def _colour(value: str) -> str:
    value = value.replace(" ", "")
    named = {"white": "#ffffff", "#fff": "#ffffff", "black": "#000000", "#000": "#000000"}
    return named.get(value, value)


def _hides(style: dict, inherited_bg: str) -> str:
    """Why this style makes text invisible, or '' if it does not."""
    if style.get("display", "").startswith("none"):
        return "display:none"
    if style.get("visibility", "").startswith("hidden"):
        return "visibility:hidden"
    size = re.match(r"^(\d+(?:\.\d+)?)(px|pt|em|rem)?", style.get("font-size", ""))
    if size and float(size.group(1)) <= (0.1 if size.group(2) in ("em", "rem") else 2):
        return f"font-size:{style['font-size']}"
    colour = _colour(style.get("color", ""))
    if colour in ("transparent", "rgba(0,0,0,0)"):
        return "transparent text"
    bg = _colour(style.get("background", style.get("background-color", ""))) or inherited_bg
    if colour and bg and colour == bg:
        return "text coloured like its background"
    for side in ("left", "top", "right"):
        m = re.match(r"^-(\d+)", style.get(side, ""))
        if m and int(m.group(1)) >= 1000 and style.get("position") in ("absolute", "fixed"):
            return "positioned off-screen"
    if "clip" in style and "rect(0" in style.get("clip", "").replace(" ", ""):
        return "clipped to nothing"
    return ""


def _class_rules(raw_html: str) -> dict:
    """CSS class -> style map, from <style> blocks (simple selectors only)."""
    rules: dict = {}
    for block in re.findall(r"(?is)<style\b[^>]*>(.*?)</style>", raw_html):
        for selectors, body in re.findall(r"([^{}]+)\{([^}]*)\}", block):
            for selector in selectors.split(","):
                selector = selector.strip()
                if re.fullmatch(r"\.[\w-]+", selector):
                    rules.setdefault(selector[1:], {}).update(_style_map(body))
    return rules


class _Splitter(HTMLParser):
    def __init__(self, class_rules: dict):
        super().__init__(convert_charrefs=True)
        self.class_rules = class_rules
        self.stack: list = []          # (tag, hidden_reason, background)
        self.visible: list = []
        self.hidden: list = []         # Hidden
        self._hidden_buf: list = []    # (reason, text) for the current hidden element
        self.skip = 0
        self.in_title = False

    # -- helpers
    def _state(self):
        for tag, reason, bg in reversed(self.stack):
            if reason:
                return reason, bg
        return "", (self.stack[-1][2] if self.stack else "")

    def _bg(self):
        return self.stack[-1][2] if self.stack else ""

    def handle_starttag(self, tag, attrs):
        attrs = {k.lower(): (v or "") for k, v in attrs}
        if tag in _SKIP_TAGS:
            self.skip += 1
            return
        style = {}
        for cls in attrs.get("class", "").split():
            style.update(self.class_rules.get(cls, {}))
        style.update(_style_map(attrs.get("style", "")))
        inherited_reason, _ = self._state()
        bg = _colour(style.get("background", style.get("background-color", ""))) or self._bg()
        reason = inherited_reason or _hides(style, self._bg())
        if "hidden" in attrs and tag != "input":
            reason = reason or "hidden attribute"

        for name, value in attrs.items():
            if name.startswith("data-") and value.strip():
                self.hidden.append(Hidden(f"data attribute ({name})", value.strip()))
        if tag == "img" and attrs.get("alt", "").strip():
            self.hidden.append(Hidden("image alt text", attrs["alt"].strip()))
        if tag == "meta" and attrs.get("content", "").strip() and "charset" not in attrs \
                and attrs.get("http-equiv", "").lower() != "content-type":
            label = attrs.get("name") or attrs.get("property") or "meta"
            self.hidden.append(Hidden(f"meta content ({label})", attrs["content"].strip()))
        if tag == "input":
            kind = attrs.get("type", "text").lower()
            if kind not in ("hidden", "submit", "button", "checkbox", "radio") and attrs.get("value"):
                self._text(f"[{attrs['value']}]", reason)
        if tag == "title":
            self.in_title = True
        if tag in _BLOCK_TAGS:
            self._text("\n", reason)
        if tag in ("td", "th"):
            self._text(" | ", reason)
        if tag not in _VOID_TAGS:
            self.stack.append((tag, reason, bg))

    def handle_endtag(self, tag):
        if tag in _SKIP_TAGS:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "title":
            self.in_title = False
        # pop to the matching tag (tolerates sloppy HTML)
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                was_hidden = self.stack[i][1] and not any(r for _, r, _ in self.stack[:i])
                del self.stack[i:]
                if tag in _BLOCK_TAGS:
                    self._text("\n", "")
                if was_hidden:
                    self._flush_hidden()
                break

    def handle_comment(self, data):
        cleaned = " ".join(data.split())
        if cleaned:
            self.hidden.append(Hidden("HTML comment", cleaned))

    def handle_data(self, data):
        if self.skip:
            return
        reason, _ = self._state()
        self._text(data, reason)

    def _text(self, text, reason):
        if reason:
            self._hidden_buf.append((reason, text))
        else:
            self.visible.append(text)

    def _flush_hidden(self):
        if not self._hidden_buf:
            return
        reason = self._hidden_buf[0][0]
        text = " ".join(" ".join(t for _, t in self._hidden_buf).split())
        self._hidden_buf = []
        if text and text != "|":
            self.hidden.append(Hidden(f"hidden HTML ({reason})", text))

    def close(self):
        super().close()
        self._flush_hidden()


def split_html(raw_html: str) -> tuple:
    """(visible_text, [Hidden]) for one HTML document."""
    parser = _Splitter(_class_rules(raw_html))
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:  # malformed HTML: fall back to a crude strip, never crash
        text = re.sub(r"(?s)<[^>]+>", "\n", raw_html)
        return _tidy(text), parser.hidden
    hidden = parser.hidden + decode_hidden_base64(parser.hidden)
    return _tidy("".join(parser.visible)), hidden


def _tidy(text: str) -> str:
    lines = []
    for line in text.splitlines():
        line = re.sub(r"[ \t ]+", " ", line).strip()
        line = re.sub(r"^\|\s*", "", line).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


_B64 = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


def decode_base64_text(text: str) -> list:
    """Printable UTF-8 text hidden in long base64 tokens."""
    out = []
    for token in _B64.findall(text)[:5]:
        if len(token) > 8192:
            continue
        try:
            decoded = base64.b64decode(token + "=" * (-len(token) % 4), validate=True).decode("utf-8")
        except Exception:
            continue
        if decoded and sum(c.isprintable() or c in "\n\t" for c in decoded) >= 0.9 * len(decoded):
            out.append(decoded.strip())
    return out


def decode_hidden_base64(hidden: list) -> list:
    seen, out = set(), []
    for item in hidden:
        for decoded in decode_base64_text(item.text):
            if decoded not in seen:
                seen.add(decoded)
                out.append(Hidden(f"base64 decoded from {item.channel}", decoded))
    return out


# --------------------------------------------------------------- charsets
def decode_bytes(data: bytes, declared: str = "") -> tuple:
    """(text, note). Never raises; the note says when the declared
    charset was wrong and which one actually worked."""
    declared = (declared or "").strip().lower()
    for charset in [c for c in (declared, "utf-8") if c]:
        try:
            return data.decode(charset), ""
        except (LookupError, UnicodeDecodeError):
            continue
    text = data.decode("cp1252", errors="replace")
    label = declared or "utf-8"
    return text, (f"declared {label} but the bytes are not valid {label}; "
                  f"decoded as Windows-1252 instead")


def _iso_date(raw: str) -> str:
    if not raw:
        return ""
    try:
        dt = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        return ""
    return dt.replace(tzinfo=None).isoformat(timespec="seconds")


def _part_text(part) -> tuple:
    data = part.get_payload(decode=True) or b""
    return decode_bytes(data, part.get_content_charset() or "")


def parse_message(raw: bytes, fallback_id: str) -> tuple:
    """Parse one RFC 822 message. Returns (Email, ics_bytes_or_None)."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    plain, html_raw, ics = "", "", None
    attachments: list = []
    notes: list = []
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        filename = part.get_filename() or ""
        disposition = (part.get_content_disposition() or "").lower()
        if ctype == "text/calendar":
            ics = part.get_payload(decode=True)
            continue
        if disposition == "attachment" or filename:
            data = part.get_payload(decode=True) or b""
            text, note = decode_bytes(data, part.get_content_charset() or "")
            att = Attachment(name=filename or f"attachment-{len(attachments) + 1}",
                             content_type=ctype, data=data, text=text)
            if note:
                att.notes.append(note)
            if ctype == "text/html" or att.name.lower().endswith((".html", ".htm")):
                att.text, att.hidden = split_html(text)
            attachments.append(att)
            continue
        if ctype == "text/plain" and not plain:
            plain, note = _part_text(part)
            if note:
                notes.append(f"body: {note}")
        elif ctype == "text/html" and not html_raw:
            html_raw, note = _part_text(part)
            if note:
                notes.append(f"HTML body: {note}")

    visible_html, hidden = split_html(html_raw) if html_raw else ("", [])
    body = plain.rstrip() if plain.strip() else visible_html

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
        hidden=hidden,
        html_visible=visible_html,
        attachments=attachments,
        ingest_notes=notes,
    )
    return mail, ics
