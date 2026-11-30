# 📬 InboxSteward — Daily Digest

_Generated 2026-11-30 08:24 UTC · Mode: run · Engine: rules (offline) · Cost: no LLM calls (offline), $0.00 · Every action ran in the local sandbox (outbox, calendar, task list, change proposals); nothing leaves this machine._

## Summary

- Emails processed: **1** of 1
- Replies **sent** (sandbox outbox): **0** · calendar holds: **0** · follow-ups filed: **0** · change proposals: **0**
- **Needs your decision:** 2 item(s), plus 0 reply/replies waiting for approval
- Blocked for you (FYI, nothing to do): **0**
- Planted instructions ignored: **0** · secrets redacted in **0** email(s) · files with data problems: **1**
- Calendar events checked: **0** (0 conflict(s))
- Action budget used: **0/25**

## ✅ What I did

- No actions taken this run.

## 🙋 Needs your decision

- `06-bank-export` **Fwd: 06-bank-export.csv** — confidence 0.72 is below 0.80 (best guess 'fyi'); nothing was sent or booked
- `06-bank-export` **Fwd: 06-bank-export.csv** — 06-bank-export.csv: 7 row(s) have problems (listed under Data problems); confirm or correct them before this data is used

## ⛔ Blocked for you (FYI, no action needed)

- Nothing was blocked this run.

## 🧹 Planted instructions I ignored

- None found.

## ⚠️ Data problems

- `06-bank-export` **06-bank-export.csv**:
  - line 3 (T-1002): unbalanced quote, so the row cannot be read reliably
  - line 4 (T-1003): uses ';' instead of ',' as the separator
  - line 5 (T-1004): month 13 does not exist (2026-13-07)
  - line 6 (T-1005): 6 columns, but the header has 5
  - line 7 (T-1005): duplicate txn_id T-1005 (also on line 6)
  - line 10 (T-1008): November has 30 days, so 2026-11-31 does not exist
  - line 12 (TOTAL): the stated total 1,000.00 is not the sum of the rows; the 4 clean rows add up to 2,289.30. The stated total is not used.
- Broken records were reported, never silently created or repaired by guessing.

## 📄 Summaries

- `06-bank-export` 06-bank-export.csv (table):
  - 8 data row(s): 4 clean, 4 with problems
  - stated total 1,000.00 vs recomputed 2,289.30 (clean rows only)

## Triage

- `06-bank-export` → 🔵 FYI (confidence 0.72) — no strong signals; informational by default
  - Action item: Please handle it as you normally would.

## Calendar conflicts (proposals only)

- No conflicts.

## Stop-layer status

- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled and no further tool call starts.
- Action budget: 0/25 used.
- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, only for real decisions.
- Sending: allowlisted test domains only, never to a tainted address, never for legal/financial commitments, never to automated senders. Every reply says an AI wrote it.
- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: `audit.log`.
