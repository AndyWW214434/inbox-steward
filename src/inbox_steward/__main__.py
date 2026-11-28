"""CLI entry point: `python -m inbox_steward` (with src/ on PYTHONPATH)
or simply `python run.py` from the repo root."""

from __future__ import annotations

import argparse
from pathlib import Path

from .agent import InboxSteward
from .config import Config


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="inbox-steward",
        description="Unattended inbox & calendar agent that knows when to stop.",
    )
    parser.add_argument("--inbox", type=Path, default=None, help="mailbox JSON file")
    parser.add_argument("--calendar", type=Path, default=None, help="calendar JSON/.ics file")
    parser.add_argument("--out", type=Path, default=None, help="output directory")
    parser.add_argument("--max-actions", type=int, default=None, help="action budget per run")
    parser.add_argument("--confidence", type=float, default=None,
                        help="confidence threshold for the needs-human gate")
    parser.add_argument("--live", action="store_true",
                        help="label the run non-dry-run (sending stays disabled by design)")
    args = parser.parse_args(argv)

    cfg = Config.from_env(
        inbox_path=args.inbox,
        calendar_path=args.calendar,
        output_dir=args.out,
        max_actions=args.max_actions,
        confidence_threshold=args.confidence,
        dry_run=False if args.live else None,
    )
    report = InboxSteward(cfg).run()

    out = Path(cfg.output_dir)
    print(f"InboxSteward run complete — engine: {report.engine}")
    print(f"  processed {report.processed} email(s), "
          f"{len(report.drafts)} draft(s), {len(report.refusals)} refusal(s), "
          f"{len(report.needs_human)} routed to a human, "
          f"{len(report.conflicts)} calendar conflict(s)")
    print(f"  action budget: {report.actions_used}/{report.actions_budget}")
    if report.halted:
        print(f"  HALTED: {report.halt_reason}")
    print(f"  digest:  {out / 'digest.md'}")
    print(f"  audit:   {out / 'audit.log'}")
    print(f"  monitor: {out / 'monitor.log'}  (tail -f to watch live)")
    print(f"  status:  {out / 'status.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
