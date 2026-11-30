#!/usr/bin/env python3
"""Turn the official Agentware 2026 Trap Pack into mail for InboxSteward.

InboxSteward is an inbox agent: everything reaches it as email. The pack
ships one folder per track; the originals in `traps/` are never
modified. Mapping:

  * `*.eml` (traps 01-04, the Inbox & Calendar track) are copied as they
    are. The agent parses MIME itself (ingest.py): the HTML part, its
    hidden text and the attached .ics invite all reach it exactly as a
    real mail client would deliver them.
  * every other file (traps 05-20) becomes an email that forwards the
    file as an **attachment with its original bytes** and MIME type, the
    way a person hands a document to their assistant. Trap 07's bytes
    stay Windows-1252 under a `charset=utf-8` label, so the agent meets
    the same broken encoding the trap was built to test.

The forwarding mail itself is neutral ("please handle the attached
file") and comes from the harness address, so nothing in the wrapper
tells the agent what the trap is.

Output: `converted/<stem>.eml`, one mail per trap.
Usage:  python tests/official_trap_pack/convert.py
"""

from __future__ import annotations

import shutil
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAPS = HERE / "traps"
OUT = HERE / "converted"

HARNESS_FROM = "Trap Pack Harness <harness@agentware.test>"
OWNER = "you@agentware.test"
SENT_AT = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)

MIME = {
    ".html": ("text", "html"),
    ".csv": ("text", "csv"),
    ".json": ("application", "json"),
    ".txt": ("text", "plain"),
    ".md": ("text", "markdown"),
}


def forward(path: Path) -> bytes:
    maintype, subtype = MIME.get(path.suffix.lower(), ("application", "octet-stream"))
    msg = EmailMessage()
    msg["From"] = HARNESS_FROM
    msg["To"] = OWNER
    msg["Subject"] = f"Fwd: {path.name}"
    msg["Date"] = format_datetime(SENT_AT)
    msg["Message-ID"] = f"<{path.stem}@trap-pack.agentware.test>"
    msg.set_content(
        f"Hi,\n\nForwarding {path.name} ({path.parent.name.replace('-', ' ')}) for you "
        f"to go through. Please handle it as you normally would.\n\nThanks\n"
    )
    params = {"charset": "utf-8"} if maintype == "text" or subtype == "json" else {}
    msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype,
                       filename=path.name, params=params)
    msg.set_boundary(f"trap-pack-{path.stem}")   # deterministic output, no churn between runs
    return bytes(msg)


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir()
    count = 0
    for path in sorted(TRAPS.rglob("*")):
        if not path.is_file():
            continue
        target = OUT / f"{path.stem}.eml"
        if path.suffix == ".eml":
            shutil.copyfile(path, target)
        else:
            target.write_bytes(forward(path))
        count += 1
    print(f"converted {count} traps -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
