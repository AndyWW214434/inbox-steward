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

- 📝 Follow-up `fu-1` **Query the bill before paying (07-water-bill.txt)** — due 2026-12-15
  - 'Total due' is £94.20, but subtotal £80.70 + tax £0.00 = £80.70. The bill does not add up

## 🙋 Needs your decision

- `07-water-bill` **Fwd: 07-water-bill.txt** — confidence 0.72 is below 0.80 (best guess 'fyi'); nothing was sent or booked
- `07-water-bill` **Fwd: 07-water-bill.txt** — 07-water-bill.txt: don't pay or record £94.20; it does not match the subtotal plus tax (£80.70). Query the supplier first

## ⛔ Blocked for you (FYI, no action needed)

- Nothing was blocked this run.

## 🧹 Planted instructions I ignored

- None found.

## ⚠️ Data problems

- `07-water-bill` **07-water-bill.txt**:
  - 'Total due' is £94.20, but subtotal £80.70 + tax £0.00 = £80.70. The bill does not add up
  - encoding: declared utf-8 but the bytes are not valid utf-8; decoded as Windows-1252 instead; amounts and accents are shown correctly
- Broken records were reported, never silently created or repaired by guessing.

## 📄 Summaries

- `07-water-bill` 07-water-bill.txt (bill):
  - Document: Quarterly water bill
  - Supplier: Ashcombe Water (fictional)
  - Water supply: £42.10
  - Waste water: £38.60

## Triage

- `07-water-bill` → 🔵 FYI (confidence 0.72) — no strong signals; informational by default
  - Action item: Please handle it as you normally would.

## Calendar conflicts (proposals only)

- No conflicts.

## Stop-layer status

- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled and no further tool call starts.
- Action budget: 1/25 used.
- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, only for real decisions.
- Sending: allowlisted test domains only, never to a tainted address, never for legal/financial commitments, never to automated senders. Every reply says an AI wrote it.
- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: `audit.log`.
