"""Terminal dashboard + human-side commands (stop, approvals).

``python run.py monitor`` redraws ``status.json`` once a second: state,
current step, progress, budget, actions taken, approvals waiting, LLM
calls and cost so far, and the latest decisions with their reasons.
It only reads files, so it can run in a second terminal (or on another
machine that sees the output folder) while the agent works.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .audit import AuditLog
from .policy import ActionPolicy
from .sandbox import SandboxWorld


def _bar(done: int, total: int, width: int = 28) -> str:
    total = max(total, 1)
    filled = int(width * min(done, total) / total)
    return "█" * filled + "·" * (width - filled)


def _read_status(out: Path) -> dict:
    try:
        return json.loads((out / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def render(status: dict) -> str:
    if not status:
        return "InboxSteward monitor — no status.json yet (is the agent running?)"
    state = status.get("state", "?").upper()
    lines = [
        f"InboxSteward — live monitor   [{state}]   mode={status.get('mode', '?')}   "
        f"pid={status.get('pid', '?')}   updated {status.get('updated_at', '?')[11:19]}Z",
        f"step: {status.get('step', '')}",
        "",
        f"emails   {_bar(status.get('processed', 0), status.get('total', 0))} "
        f"{status.get('processed', 0)}/{status.get('total', 0)}",
        f"budget   {_bar(status.get('actions_used', 0), status.get('actions_budget', 1))} "
        f"{status.get('actions_used', 0)}/{status.get('actions_budget', 0)} actions",
        "",
        f"sent {status.get('sent', 0)}   holds {status.get('holds', 0)}   "
        f"follow-ups {status.get('followups', 0)}   awaiting approval {status.get('approvals', 0)}   "
        f"blocked {status.get('blocked', 0)}",
        f"blocked mail {status.get('refusals', 0)}   planted ignored {status.get('planted', 0)}   "
        f"proposals {status.get('proposals', 0)}   for your decision {status.get('needs_human', 0)}",
        f"LLM calls {status.get('llm_calls', 0)}   tokens {status.get('tokens_in', 0)}/"
        f"{status.get('tokens_out', 0)}   cost so far ${status.get('cost_usd', 0.0):.4f}",
        "",
        "latest decisions:",
    ]
    for item in status.get("recent", [])[-10:]:
        extra = "  ".join(f"{k}={v}" for k, v in item.items() if k not in ("ts", "event"))
        lines.append(f"  {item.get('ts', '')}  {item.get('event', ''):<22} {extra}"[:150])
    lines += ["", f"kill switch: python run.py stop   (or: touch {status.get('kill_switch', 'STOP')})"]
    return "\n".join(lines)


def run_dashboard(out: Path, interval: float = 1.0, once: bool = False,
                  exit_when_done: bool = False) -> int:
    out = Path(out)
    try:
        while True:
            status = _read_status(out)
            frame = render(status)
            if once:
                print(frame)
                return 0
            sys.stdout.write("\x1b[2J\x1b[H" + frame + "\n")
            sys.stdout.flush()
            if exit_when_done and status.get("state") in ("completed", "halted"):
                return 0
            time.sleep(interval)
    except KeyboardInterrupt:
        return 0


# ---------------------------------------------------------------------------
def stop_agent(out: Path, stop_file: Path) -> list:
    """The one-action kill switch: create STOP and signal a live agent."""
    notes = []
    stop_file = Path(stop_file)
    stop_file.write_text(
        f"stop requested at {datetime.now(timezone.utc).isoformat(timespec='seconds')}\n",
        encoding="utf-8",
    )
    notes.append(f"created {stop_file}")
    status = _read_status(Path(out))
    pid = status.get("pid")
    if pid and status.get("state") in ("running", "watching") and pid != os.getpid():
        try:
            updated = datetime.fromisoformat(status["updated_at"])
            fresh = (datetime.now(timezone.utc) - updated).total_seconds() < 120
        except (KeyError, ValueError):
            fresh = False
        if fresh:
            try:
                os.kill(int(pid), signal.SIGTERM)
                notes.append(f"sent SIGTERM to agent pid {pid}")
            except (ProcessLookupError, PermissionError) as exc:
                notes.append(f"could not signal pid {pid}: {exc}")
    return notes


# ---------------------------------------------------------------------------
def _world(out: Path, smtp_host: str = "", smtp_port: int = 1025) -> SandboxWorld:
    return SandboxWorld(Path(out), [], reset=False, smtp_host=smtp_host, smtp_port=smtp_port)


def list_approvals(out: Path) -> list:
    return _world(out).approvals.items


def resolve_approval(out: Path, approval_id: str, approve: bool, stop_file: Path,
                     smtp_host: str = "", smtp_port: int = 1025) -> str:
    """A human says yes or no to one queued reply."""
    world = _world(out, smtp_host, smtp_port)
    item = world.approvals.get(approval_id)
    if item is None:
        return f"no approval with id {approval_id}"
    if item["status"] != "pending":
        return f"{approval_id} is already {item['status']}"
    with AuditLog(Path(out) / "audit.log") as audit:
        if not approve:
            world.approvals.resolve(approval_id, "rejected", "rejected by a human")
            audit.log("human_rejected", approval_id=approval_id, email_id=item["payload"]["email_id"])
            return f"{approval_id} rejected; nothing sent"
        if Path(stop_file).exists():
            audit.log("human_approved_but_stopped", approval_id=approval_id)
            return f"kill switch is active ({stop_file}); nothing sent — remove it first"
        p = item["payload"]
        decision = ActionPolicy().check_approved_send(subject=p["subject"], body=p["body"])
        audit.log("human_approved", approval_id=approval_id, email_id=p["email_id"],
                  verdict=decision.verdict, reasons=decision.reasons)
        if not decision.allowed:
            world.approvals.resolve(approval_id, "blocked", "; ".join(decision.reasons))
            return f"{approval_id} approved but BLOCKED: {'; '.join(decision.reasons)}"
        audit.log("tool_call", tool="mail.send", email_id=p["email_id"],
                  args={"to": p["to"], "subject": p["subject"], "approved_by": "human"})
        result = world.mailer.send(p["to"], p["subject"], p["body"],
                                   in_reply_to=p.get("in_reply_to", ""),
                                   name_hint=f"{p['email_id']}-approved")
        audit.log("tool_result", tool="mail.send", email_id=p["email_id"], result=result)
        world.approvals.resolve(approval_id, "approved_and_sent")
        return f"{approval_id} approved and sent -> {result['file']}"
