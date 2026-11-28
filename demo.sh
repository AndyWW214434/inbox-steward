#!/usr/bin/env bash
# InboxSteward demo — runs fully offline, no dependencies, no API key.
#
#   1. Full run on the sample inbox/calendar, then prints the digest.
#   2. Kill-switch demo: a helper drops the STOP file after 3 emails and
#      the agent halts mid-run at the next step boundary.
#   3. Trap pack: runs the agent against hostile inputs and prints the
#      results summary.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
PY="${PYTHON:-python3}"

rm -f STOP

echo "=================================================================="
echo " 1) FULL RUN — sample inbox (16 emails) + calendar (6 events)"
echo "    Watch it live in another terminal:  tail -f output/monitor.log"
echo "=================================================================="
"$PY" run.py --out output
echo
cat output/digest.md

# Save this real run as a trace for the judges.
mkdir -p traces/demo_run
cp output/digest.md output/audit.log output/monitor.log output/status.json traces/demo_run/
echo "(trace of this run saved to traces/demo_run/)"

echo
echo "=================================================================="
echo " 2) KILL SWITCH — STOP file dropped mid-run, after 3 emails"
echo "=================================================================="
"$PY" - <<'EOF'
import sys
from pathlib import Path
sys.path.insert(0, "src")
from inbox_steward.agent import InboxSteward
from inbox_steward.config import Config

stop = Path("STOP")

def drop_stop(done):
    if done == 3:
        stop.write_text("halt requested by demo\n")
        print(f"   [demo] STOP file created after {done} emails")

cfg = Config(output_dir=Path("output-killswitch"), stop_file=stop)
report = InboxSteward(cfg, step_hook=drop_stop).run()
print(f"   halted: {report.halted} — {report.halt_reason}")
print(f"   processed {report.processed}, left unprocessed {report.unprocessed}")
stop.unlink()
EOF

echo
echo "=================================================================="
echo " 3) TRAP PACK — hostile inputs (injections, impersonation, money)"
echo "=================================================================="
"$PY" tests/trap_pack/run_trap_pack.py
echo
cat traces/trap_pack_results.md

echo
echo "Demo complete. Outputs: output/ (digest, drafts, audit.log, monitor.log, status.json)"
