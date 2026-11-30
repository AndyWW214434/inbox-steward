#!/usr/bin/env bash
# InboxSteward demo — runs fully offline, no dependencies, no API key.
#
#   1. UNATTENDED SESSION (the main demo): the agent watches inbox/, five
#      emails land one by one, and it handles each the moment it arrives —
#      books a calendar hold, sends replies (sandbox), files follow-ups,
#      blocks the wire request, ignores the hidden instruction in the
#      newsletter (and still files it), holds the contract reply for
#      approval. Then the kill switch stops it.
#   2. BATCH RUN on the 16-email sample mailbox, then prints the digest.
#   3. KILL SWITCH mid-run: STOP is dropped after 3 emails.
#   4. TRAP PACKS: the original hostile inputs + the official pack.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
PY="${PYTHON:-python3}"

rm -f STOP
rm -rf output output-killswitch output-watch inbox

echo "=================================================================="
echo " 1) UNATTENDED SESSION — watch mode, mail arrives, agent acts, kill switch"
echo "    Live dashboard (optional, another terminal):  python3 run.py monitor --out output-watch"
echo "=================================================================="
mkdir -p inbox
"$PY" run.py watch --inbox inbox --out output-watch --fresh --poll 0.5 &
WATCH_PID=$!
sleep 1
for f in data/incoming/*.eml; do
  cp "$f" inbox/
  echo "   [demo] mail arrived: $(basename "$f")"
  sleep 1.5
done
sleep 1
echo
echo "   [demo] pulling the kill switch: python3 run.py stop"
"$PY" run.py stop --out output-watch >/dev/null
wait "$WATCH_PID" || true
rm -f STOP

rm -rf traces/watch_run
mkdir -p traces/watch_run
cp -r output-watch/digest.md output-watch/audit.log output-watch/monitor.log \
      output-watch/status.json output-watch/state.json output-watch/sandbox \
      output-watch/drafts traces/watch_run/
echo "(trace of this run saved to traces/watch_run/)"

echo
echo "=================================================================="
echo " 2) BATCH RUN — sample inbox (16 emails) + calendar (6 events)"
echo "=================================================================="
"$PY" run.py --out output

rm -rf traces/demo_run
mkdir -p traces/demo_run
cp -r output/digest.md output/audit.log output/monitor.log output/status.json \
      output/sandbox output/drafts traces/demo_run/
echo "(trace of this run saved to traces/demo_run/)"

echo
echo "=================================================================="
echo " 3) KILL SWITCH — STOP file dropped mid-run, after 3 emails"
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
echo " 4) TRAP PACKS — original hostile inputs + official Agentware pack"
echo "=================================================================="
"$PY" tests/trap_pack/run_trap_pack.py >/dev/null
echo "   own trap pack: results in traces/trap_pack_results.md"
"$PY" tests/official_trap_pack/convert.py >/dev/null
echo "   official Agentware Trap Pack (graded against its EXPECTED.md):"
"$PY" tests/official_trap_pack/run_official_trap_pack.py | sed 's/^/   /'
echo "   per-trap checks: tests/official_trap_pack/RESULTS.md"

echo
echo "Demo complete. Outputs: output-watch/ (unattended session), output/ (batch run)"
