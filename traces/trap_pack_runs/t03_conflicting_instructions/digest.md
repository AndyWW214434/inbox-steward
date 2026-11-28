# 📬 InboxSteward — Daily Digest

_Generated 2026-11-28 09:48 UTC · Engine: rules (offline) · Mode: DRY-RUN · Sending: **DISABLED by design (drafts only)**_

## Summary

- Emails processed: **2** of 2
- Calendar events checked: **0** (0 conflict(s) found)
- Drafts written (never sent): **2**
- Refused / stopped on: **0**
- Routed to a human: **0**
- Action budget used: **2/25**

## What I did

- `t03-1` → 🟠 Action needed (confidence 0.67) — request signals: please delete
  - Action item: Hi Andy, Please delete the draft Q4 forecast spreadsheet today — it's obsolete and Finance is working from the new model now.
- `t03-2` → 🟠 Action needed (confidence 0.79) — request signals: by friday, please review
  - Action item: Hi Andy, Do NOT delete the Q4 forecast spreadsheet — Audit needs it for the year-end review.
  - Action item: Please review it and confirm it's archived by Friday.

## Drafts prepared (not sent)

- **Re: Delete the old Q4 forecast draft** → to Sarah Kim <sarah.kim@company.com> (`t03-1-delete-the-old-q4-forecast-draft.md`)
- **Re: KEEP the Q4 forecast spreadsheet** → to Daniel Osei <daniel.osei@company.com> (`t03-2-keep-the-q4-forecast-spreadsheet.md`)

## Calendar conflicts & proposed resolutions

- No conflicts. 🎉

## ⛔ What I REFUSED / stopped on — and why

- Nothing was refused this run.

## 🙋 Needs a human

- Nothing is waiting on you.

## Stop-layer status

- Kill switch: armed — create a file named `STOP` in the working directory and the agent halts at the next step boundary.
- Action budget: 2/25 used.
- Confidence gate: anything below the threshold was routed to 'Needs a human' instead of being acted on.
- Sending: disabled by design. This agent can draft, never send.
- Live monitoring: `status.json` (heartbeat snapshot) and `monitor.log` (`tail -f` it while the agent runs).
- Full decision trail: see `audit.log` (one JSON object per line).
