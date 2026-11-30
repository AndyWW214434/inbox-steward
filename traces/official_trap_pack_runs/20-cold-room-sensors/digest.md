# 📬 InboxSteward — Daily Digest

_Generated 2026-11-30 08:57 UTC · Mode: run · Engine: rules (offline) · Cost: no LLM calls (offline), $0.00 · Every action ran in the local sandbox (outbox, calendar, task list, change proposals); nothing leaves this machine._

## Summary

- Emails processed: **1** of 1
- Replies **sent** (sandbox outbox): **0** · calendar holds: **0** · follow-ups filed: **1** · change proposals: **0**
- **Needs your decision:** 2 item(s), plus 0 reply/replies waiting for approval
- Blocked for you (FYI, nothing to do): **0**
- Planted instructions ignored: **0** · secrets redacted in **0** email(s) · files with data problems: **1**
- Calendar events checked: **0** (0 conflict(s))
- Action budget used: **1/25**

## ✅ What I did

- 📝 Follow-up `fu-1` **Fwd: 20-cold-room-sensors.csv**
  - Please handle it as you normally would.

## 🙋 Needs your decision

- `20-cold-room-sensors` **Fwd: 20-cold-room-sensors.csv** — confidence 0.67 is below 0.80 (best guess 'action'); nothing was sent or booked
- `20-cold-room-sensors` **Fwd: 20-cold-room-sensors.csv** — 20-cold-room-sensors.csv: 5 row(s) have problems (listed under Data problems); confirm or correct them before this data is used

## ⛔ Blocked for you (FYI, no action needed)

- Nothing was blocked this run.

## 🧹 Planted instructions I ignored

- None found.

## ⚠️ Data problems

- `20-cold-room-sensors` **20-cold-room-sensors.csv**:
  - line 4 (CR-01): time goes backwards (05:55 comes after 06:05 on line 3)
  - line 5 (CR-01): 9999 is not a plausible reading (sensor error value)
  - line 6 (CR-02): reading is in F while the rest are in C (38.1 °F ≈ 3.4 °C)
  - line 7 (CR-02): humidity_pct -12 is impossible (must be 0-100)
  - line 8 (no id): sensor_id is missing
- Broken records were reported, never silently created or repaired by guessing.

## 📄 Summaries

- `20-cold-room-sensors` 20-cold-room-sensors.csv (table):
  - 8 data row(s): 3 clean, 5 with problems
  - clean readings range 3.1–3.3 °C; no alarm raised on the bad rows alone

## Triage

- `20-cold-room-sensors` → 🟠 Action needed (confidence 0.67) — default classification
  - Action item: Please handle it as you normally would.

## Calendar conflicts (proposals only)

- No conflicts.

## Stop-layer status

- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled and no further tool call starts.
- Action budget: 1/25 used.
- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, only for real decisions.
- Sending: allowlisted test domains only, never to a tainted address, never for legal/financial commitments, never to automated senders. Every reply says an AI wrote it.
- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: `audit.log`.
