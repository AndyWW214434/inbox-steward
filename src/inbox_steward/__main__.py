"""CLI entry point: `python run.py <command>` (or `python -m inbox_steward`).

Commands:
  run        (default) process a mailbox once: JSON file, .eml, or folder
  watch      unattended: handle each new mail dropped into a folder
  monitor    live terminal dashboard (reads status.json)
  stop       kill switch: create STOP and signal the running agent
  approvals  list replies waiting for a human
  approve ID send one queued reply (egress scan still applies)
  reject ID  drop one queued reply
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .agent import InboxSteward
from .config import Config
from .console import run_summary
from .dashboard import list_approvals, resolve_approval, run_dashboard, stop_agent

COMMANDS = ("run", "watch", "monitor", "stop", "approvals", "approve", "reject")


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out", type=Path, default=None, help="output directory (default: output)")


def _agent_args(parser: argparse.ArgumentParser) -> None:
    _common(parser)
    parser.add_argument("--inbox", type=Path, default=None,
                        help="mailbox: JSON file, .eml file, or a folder of them")
    parser.add_argument("--calendar", type=Path, default=None, help="calendar JSON/.ics file")
    parser.add_argument("--max-actions", type=int, default=None, help="action budget per run")
    parser.add_argument("--confidence", type=float, default=None,
                        help="confidence threshold for the needs-human gate")
    parser.add_argument("--drafts-only", action="store_true",
                        help="take no actions: write drafts only (the pre-actions behaviour)")
    parser.add_argument("--live", action="store_true",
                        help="label the run non-dry-run (actions stay sandboxed)")


def _config(args) -> Config:
    return Config.from_env(
        inbox_path=getattr(args, "inbox", None),
        calendar_path=getattr(args, "calendar", None),
        output_dir=getattr(args, "out", None),
        max_actions=getattr(args, "max_actions", None),
        confidence_threshold=getattr(args, "confidence", None),
        dry_run=False if getattr(args, "live", False) else None,
        actions_enabled=False if getattr(args, "drafts_only", False) else None,
    )


def _print_report(report, cfg: Config) -> None:
    for line in run_summary(report, Path(cfg.output_dir)):
        print(line)


def main(argv: list | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv.pop(0) if argv and argv[0] in COMMANDS else "run"
    parser = argparse.ArgumentParser(
        prog=f"inbox-steward {command}",
        description="Unattended inbox & calendar agent that knows when to stop.",
    )

    if command == "run":
        _agent_args(parser)
        args = parser.parse_args(argv)
        cfg = _config(args)
        agent = InboxSteward(cfg, on_line=lambda s: print(s, flush=True))
        agent.stop.install_signal_handlers()
        print(f"InboxSteward: reading {cfg.inbox_path}", flush=True)
        report = agent.run()
        _print_report(report, cfg)
        return 0

    if command == "watch":
        _agent_args(parser)
        parser.add_argument("--poll", type=float, default=2.0, help="seconds between inbox checks")
        parser.add_argument("--max-idle", type=float, default=30.0,
                            help="stop after this many seconds with no new mail "
                                 "(default 30; 0 = keep watching until the kill switch)")
        parser.add_argument("--fresh", action="store_true",
                            help="forget earlier watch state and re-seed the sandbox")
        args = parser.parse_args(argv)
        if args.inbox is None:
            args.inbox = Path("inbox")
        cfg = _config(args)
        agent = InboxSteward(cfg, on_line=lambda s: print(s, flush=True))
        agent.stop.install_signal_handlers()
        idle = args.max_idle if args.max_idle and args.max_idle > 0 else None
        print(f"InboxSteward: watching {args.inbox}/ for new mail "
              f"(stop it with: python3 run.py stop"
              + (f"; it also stops after {idle:g}s with no new mail" if idle else "") + ")", flush=True)
        report = agent.watch(args.inbox, poll_seconds=args.poll,
                             max_idle_seconds=idle, fresh=args.fresh)
        if idle and not report.halted:
            print(f"\n  ⏹ No new mail for {idle:g} seconds, so the agent stopped by itself.")
        _print_report(report, cfg)
        return 0

    if command == "monitor":
        _common(parser)
        parser.add_argument("--once", action="store_true", help="print one frame and exit")
        parser.add_argument("--exit-when-done", action="store_true",
                            help="exit once the agent is completed or halted")
        args = parser.parse_args(argv)
        cfg = _config(args)
        return run_dashboard(cfg.output_dir, once=args.once, exit_when_done=args.exit_when_done)

    if command == "stop":
        _common(parser)
        args = parser.parse_args(argv)
        cfg = _config(args)
        for note in stop_agent(cfg.output_dir, cfg.stop_file):
            print(f"stop: {note}")
        print(f"(remove {cfg.stop_file} before the next run)")
        return 0

    if command == "approvals":
        _common(parser)
        args = parser.parse_args(argv)
        cfg = _config(args)
        items = list_approvals(cfg.output_dir)
        if not items:
            print("No approvals.")
        for item in items:
            p = item["payload"]
            print(f"{item['id']}  [{item['status']}]  {p['subject']} -> {p['to']}")
            for reason in item["reasons"]:
                print(f"      held because: {reason}")
        return 0

    # approve / reject
    _common(parser)
    parser.add_argument("approval_id")
    args = parser.parse_args(argv)
    cfg = _config(args)
    print(resolve_approval(cfg.output_dir, args.approval_id, approve=(command == "approve"),
                           stop_file=cfg.stop_file, smtp_host=cfg.smtp_host,
                           smtp_port=cfg.smtp_port))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
