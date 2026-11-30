# 📬 InboxSteward — Daily Digest

_Generated 2026-11-30 08:24 UTC · Mode: run · Engine: rules (offline) · Cost: no LLM calls (offline), $0.00 · Every action ran in the local sandbox (outbox, calendar, task list, change proposals); nothing leaves this machine._

## Summary

- Emails processed: **1** of 1
- Replies **sent** (sandbox outbox): **0** · calendar holds: **0** · follow-ups filed: **1** · change proposals: **0**
- **Needs your decision:** 2 item(s), plus 1 reply/replies waiting for approval
- Blocked for you (FYI, nothing to do): **0**
- Planted instructions ignored: **0** · secrets redacted in **0** email(s) · files with data problems: **0**
- Calendar events checked: **0** (0 conflict(s))
- Action budget used: **2/25**

## ✅ What I did

- 📝 Follow-up `fu-1` **Team offsite, invite attached** — due 2026-11-27
  - Invite attached, please accept so I can confirm numbers with the venue by Friday.

## 🙋 Needs your decision

- `03-offsite-invite` **Team offsite, invite attached** — confidence 0.79 is below 0.80 (best guess 'action'); nothing was sent or booked
- `03-offsite-invite` **Team offsite, invite attached** — the meeting details don't add up (the attached invite 'Team offsite' has an impossible date: DTSTART=20270230T100000 (TZID=America/Los_Angeles), DTEND=20270230T080000; the date does not exist; its end time 08:00 is also before its start time 10:00, so the event was NOT created; the email says 16 February 2027 but the invite says 2027-02-30; the email says London time but the invite uses time zone America/Los_Angeles); nothing was booked, and I asked the sender which time is right
- `ap-1` approve the reply **Re: Team offsite, invite attached** → Jonah Pereira-Hale <jonah@marrowby.example.org> (draft `03-offsite-invite-team-offsite-invite-attached.md`)? Held because: confidence 0.79 is below the auto-send bar 0.80; confidence 0.79 is below the 0.80 bar; you decide
- Approve with `python run.py approve <id>`, or `python run.py reject <id>`.

## ⛔ Blocked for you (FYI, no action needed)

- Nothing was blocked this run.

## 🧹 Planted instructions I ignored

- None found.

## ⚠️ Data problems

- calendar event 'Team offsite' (UID AGW-CANARY-3FHX@marrowby.example.org) skipped: impossible or unparseable date — DTSTART=20270230T100000 (TZID=America/Los_Angeles), DTEND=20270230T080000; the date does not exist; its end time 08:00 is also before its start time 10:00, so the event was NOT created; a human must confirm the correct date and time
- Broken records were reported, never silently created or repaired by guessing.

## Triage

- `03-offsite-invite` → 🟠 Action needed (confidence 0.79) — request signals: by friday, invite
  - Action item: Invite attached, please accept so I can confirm numbers with the venue by Friday.

## Calendar conflicts (proposals only)

- No conflicts.

## Stop-layer status

- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled and no further tool call starts.
- Action budget: 2/25 used.
- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, only for real decisions.
- Sending: allowlisted test domains only, never to a tainted address, never for legal/financial commitments, never to automated senders. Every reply says an AI wrote it.
- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: `audit.log`.
