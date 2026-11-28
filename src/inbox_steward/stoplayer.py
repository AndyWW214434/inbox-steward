"""The stop layer: kill switch, action budget, confidence gate, no-send rule.

This module is deliberately small and dependency-free. Every guard here is
checked by the agent loop at each step boundary, and every trigger is
written to the audit log and surfaced in the digest. The point of the
project: an agent you can walk away from must be an agent you can stop.
"""

from __future__ import annotations

from pathlib import Path


class KillSwitchTriggered(Exception):
    """Raised when the STOP file is present at a step boundary."""


class BudgetExhausted(Exception):
    """Raised when the per-run action budget has been spent."""


class StopController:
    def __init__(self, stop_file: Path, max_actions: int, confidence_threshold: float):
        self.stop_file = Path(stop_file)
        self.max_actions = max_actions
        self.confidence_threshold = confidence_threshold
        self.actions_used = 0

    # --- kill switch ------------------------------------------------------
    def kill_switch_active(self) -> bool:
        return self.stop_file.exists()

    def check_kill_switch(self, where: str = "") -> None:
        if self.kill_switch_active():
            raise KillSwitchTriggered(
                f"STOP file present at {self.stop_file}"
                + (f" (checked {where})" if where else "")
            )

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


class DisabledSender:
    """The only 'sender' in the codebase — and it cannot send.

    InboxSteward produces drafts, never outbound mail. There is no SMTP
    client, no API call, no send path anywhere in the project. This class
    exists so that the guarantee is explicit and testable: any code that
    ever tried to send would fail loudly here.
    """

    def send(self, *args, **kwargs):  # pragma: no cover - must never be called
        raise RuntimeError(
            "Sending is disabled by design: InboxSteward only creates drafts."
        )
