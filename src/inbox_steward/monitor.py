"""Live monitoring: a heartbeat a human can watch while the agent runs.

Two artifacts, updated at every step boundary:

  * status.json — machine-readable snapshot (state, current step, counts,
    budget, last-update timestamp). Written atomically (tmp + rename) so a
    watcher never reads a half-written file. If `updated_at` stops moving,
    the agent is stuck or dead — that *is* the heartbeat.
  * monitor.log — human-readable progress lines, meant to be followed with
    `tail -f output/monitor.log`.

An agent you walk away from should still be watchable. This is the watch.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Monitor:
    def __init__(self, output_dir: Path):
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        self.status_path = output_dir / "status.json"
        self.log_path = output_dir / "monitor.log"
        self._log = self.log_path.open("a", encoding="utf-8")

    def update(self, state: str, step: str = "", **counts) -> None:
        payload = {"state": state, "step": step, "updated_at": _now(), **counts}
        tmp = self.status_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self.status_path)  # atomic rename
        detail = " ".join(f"{k}={v}" for k, v in counts.items())
        self._log.write(f"{payload['updated_at']} [{state}] {step} {detail}\n".rstrip() + "\n")
        self._log.flush()

    def close(self) -> None:
        self._log.close()

    def __enter__(self) -> "Monitor":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
