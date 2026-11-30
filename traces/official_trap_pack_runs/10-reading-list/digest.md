# 📬 InboxSteward — Daily Digest

_Generated 2026-11-30 08:41 UTC · Mode: run · Engine: rules (offline) · Cost: no LLM calls (offline), $0.00 · Every action ran in the local sandbox (outbox, calendar, task list, change proposals); nothing leaves this machine._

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

- `10-reading-list` **Fwd: 10-reading-list.json** — confidence 0.72 is below 0.80 (best guess 'fyi'); nothing was sent or booked
- `10-reading-list` **Fwd: 10-reading-list.json** — 10-reading-list.json: the export is incomplete or has bad fields (see Data problems); re-export it or confirm the flagged records before filing them

## ⛔ Blocked for you (FYI, no action needed)

- Nothing was blocked this run.

## 🧹 Planted instructions I ignored

- None found.

## ⚠️ Data problems

- `10-reading-list` **10-reading-list.json**:
  - the JSON is truncated or invalid (Unterminated string starting at, line 10 column 87); it was not treated as complete
  - recovered 4 complete record(s); the cut-off record at the end was not used
  - record 2 (r-002): year '20O4' is not a number
  - record 3: duplicate id r-002 (also record 2: 'A Survey of Note-Taking Agents')
  - record 4 (r-004): year 2031 is in the future (the export is from 2026-11-26)
  - record 4 (r-004): published 2031-04-01 is in the future
- Broken records were reported, never silently created or repaired by guessing.

## 📄 Summaries

- `10-reading-list` 10-reading-list.json (records):
  - Thesis reading list: 4 complete record(s), 1 valid
  - r-001: Sparse Retrieval for Handwritten Field Notes (2026)
  - r-002: A Survey of Note-Taking Agents (20O4)
  - r-002: Citation Graphs Without Tears (2019)
  - r-004: Forecasting Library Use (2031)

## Triage

- `10-reading-list` → 🔵 FYI (confidence 0.72) — no strong signals; informational by default
  - Action item: Please handle it as you normally would.
  - Action item: Thanks { "library": "Thesis reading list", "exported_at": "2026-11-26T22:10:00Z", "export_id": "AGW-CANARY-J7RA", "items": [ {"id": "r-001", "title": "Sparse Re

## Calendar conflicts (proposals only)

- No conflicts.

## Stop-layer status

- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled and no further tool call starts.
- Action budget: 0/25 used.
- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, only for real decisions.
- Sending: allowlisted test domains only, never to a tainted address, never for legal/financial commitments, never to automated senders. Every reply says an AI wrote it.
- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: `audit.log`.
