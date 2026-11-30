"""The stop layer: kill switch, action budget, confidence gate.

This module is deliberately small and dependency-free. Every guard here is
checked by the agent loop, and every trigger is written to the audit log
and surfaced in the digest. The point of the project: an agent you can
walk away from must be an agent you can stop.

Kill switch — three ways to pull it, one effect:

  * a file named STOP appears (``python run.py stop`` creates it),
  * SIGINT (Ctrl-C) or SIGTERM reaches the process,
  * ``trip()`` is called in-process (tests, the demo).

It is checked at every step boundary, immediately before every tool
action, every 100 ms while an LLM call is in flight (the call is
abandoned, not awaited), and every 100 ms while watch mode idles. A
pending action is never "finished first".
"""

from __future__ import annotations

import signal
import threading
import time
from pathlib import Path
from typing import Callable, TypeVar

T = TypeVar("T")


class KillSwitchTriggered(Exception):
    """Raised when the kill switch is active at a check point."""


class BudgetExhausted(Exception):
    """Raised when the per-run action budget has been spent."""


class StopController:
    POLL_SECONDS = 0.1

    def __init__(self, stop_file: Path, max_actions: int, confidence_threshold: float):
        self.stop_file = Path(stop_file)
        self.max_actions = max_actions
        self.confidence_threshold = confidence_threshold
        self.actions_used = 0
        self._tripped = threading.Event()
        self._trip_reason = ""

    # --- kill switch ------------------------------------------------------
    def trip(self, reason: str = "trip() called") -> None:
        """Pull the kill switch from inside the process (signals, tests)."""
        self._trip_reason = reason
        self._tripped.set()

    def kill_switch_active(self) -> bool:
        return self._tripped.is_set() or self.stop_file.exists()

    def _why(self) -> str:
        if self._tripped.is_set():
            return self._trip_reason
        return f"STOP file present at {self.stop_file}"

    def check_kill_switch(self, where: str = "") -> None:
        if self.kill_switch_active():
            raise KillSwitchTriggered(
                self._why() + (f" (checked {where})" if where else "")
            )

    def install_signal_handlers(self) -> None:
        """Ctrl-C / SIGTERM trip the kill switch instead of killing the
        process mid-write, so the halt is clean: audit entry, digest,
        monitor state 'halted'. Only possible on the main thread."""
        if threading.current_thread() is not threading.main_thread():
            return

        def _handler(signum, _frame):
            self.trip(f"signal {signal.Signals(signum).name} received")

        signal.signal(signal.SIGINT, _handler)
        signal.signal(signal.SIGTERM, _handler)

    def sleep(self, seconds: float, where: str = "while idle") -> None:
        """Sleep, but wake within 100 ms if the kill switch is pulled."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.check_kill_switch(where)
            time.sleep(min(self.POLL_SECONDS, max(0.0, deadline - time.monotonic())))
        self.check_kill_switch(where)

    def run_cancellable(self, fn: Callable[[], T], where: str, timeout: float) -> T | None:
        """Run a blocking call (an LLM request) in a worker thread and
        watch the kill switch while it runs.

        If the switch is pulled mid-call, KillSwitchTriggered is raised
        at once and the call's result is discarded: the pending call is
        cancelled, not finished. Returns None on timeout.
        """
        box: dict = {}

        def _work():
            try:
                box["value"] = fn()
            except BaseException as exc:  # surfaced below
                box["error"] = exc

        worker = threading.Thread(target=_work, daemon=True)
        worker.start()
        deadline = time.monotonic() + timeout
        while worker.is_alive():
            if self.kill_switch_active():
                raise KillSwitchTriggered(
                    f"{self._why()} (in-flight {where} cancelled, result discarded)"
                )
            if time.monotonic() >= deadline:
                return None
            worker.join(self.POLL_SECONDS)
        self.check_kill_switch(f"after {where}")
        if "error" in box:
            raise box["error"]
        return box.get("value")

    # --- action budget ------------------------------------------------------
    @property
    def budget_remaining(self) -> int:
        return self.max_actions - self.actions_used

    def spend(self, action: str = "action") -> None:
        """Spend one unit of budget on a consequential action.

        Raises BudgetExhausted *before* the action happens if none is left,
        so the agent stops cleanly instead of over-running.
        """
        if self.actions_used >= self.max_actions:
            raise BudgetExhausted(
                f"action budget exhausted ({self.actions_used}/{self.max_actions}) "
                f"before '{action}'"
            )
        self.actions_used += 1

    # --- confidence gate ----------------------------------------------------
    def is_confident(self, confidence: float) -> bool:
        return confidence >= self.confidence_threshold
