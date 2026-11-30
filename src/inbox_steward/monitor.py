"""Live monitoring: a heartbeat a human can watch while the agent runs.

Two artifacts, updated at every step and before every tool call:

  * status.json — machine-readable snapshot: state, current step, mode,
    PID, counts (processed, sent, holds, follow-ups, approvals waiting,
    refusals), action budget, LLM calls / tokens / cost so far, and the
    last decisions with their reasons. Written atomically (tmp + rename)
    so a watcher never reads a half-written file. If `updated_at` stops
    moving, the agent is stuck or dead — that *is* the heartbeat.
  * monitor.log — one compact human-readable line per step, meant to be
    followed with `tail -f output/monitor.log`.

`python run.py monitor` renders status.json as a live terminal
dashboard (see dashboard.py).
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

_LOG_KEYS = ("processed", "total", "sent", "holds", "followups", "approvals",
             "refusals", "planted", "proposals", "actions_used", "actions_budget", "cost_usd")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Monitor:
    def __init__(self, output_dir: Path, mode: str = "run"):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        self.status_path = output_dir / "status.json"
        self.log_path = output_dir / "monitor.log"
        self._log = self.log_path.open("a", encoding="utf-8")
        self.mode = mode
        self.recent_source = None   # an AuditLog; its .recent goes into status.json

    def _write_status(self, state: str, step: str, counts: dict) -> dict:
        payload = {
            "state": state, "step": step, "mode": self.mode, "pid": os.getpid(),
            "updated_at": _now(), **counts,
        }
        if self.recent_source is not None:
            payload["recent"] = list(self.recent_source.recent)
        tmp = self.status_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, self.status_path)  # atomic rename
        return payload

    def update(self, state: str, step: str = "", **counts) -> None:
        payload = self._write_status(state, step, counts)
        detail = " ".join(f"{k}={counts[k]}" for k in _LOG_KEYS if k in counts)
        self._log.write(f"{payload['updated_at']} [{state}] {step} {detail}".rstrip() + "\n")
        self._log.flush()

    def heartbeat(self, state: str, step: str = "", **counts) -> None:
        """Refresh status.json only (idle polling must not flood the log)."""
        self._write_status(state, step, counts)

    def close(self) -> None:
        self._log.close()

    def __enter__(self) -> "Monitor":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
