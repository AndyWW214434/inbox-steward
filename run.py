#!/usr/bin/env python3
"""Repo-root entry point — puts src/ on the path and runs the agent.

Usage:
    python run.py [--inbox data/sample_inbox.json]
                  [--calendar data/sample_calendar.json]
                  [--out output] [--max-actions 25] [--confidence 0.6]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from inbox_steward.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
