"""Append-only audit log: one JSON object per line, every decision + reason.

The last few entries are also kept in memory (``recent``) so the live
monitor can show *what the agent just decided and why* without
re-reading the file.
"""

from __future__ import annotations

import json
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

_SUMMARY_KEYS = ("email_id", "tool", "verdict", "kind", "category", "file", "reason", "detail")


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8")
        self.recent: deque = deque(maxlen=12)

    def log(self, event: str, **details) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": event,
            **details,
        }
        self._fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        self._fh.flush()
        summary = {"ts": record["ts"][11:19], "event": event}
        for key in _SUMMARY_KEYS:
            if key in details and details[key] not in (None, "", []):
                value = details[key]
                summary[key] = value if isinstance(value, (int, float)) else str(value)[:90]
        self.recent.append(summary)

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "AuditLog":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
