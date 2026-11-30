# 📬 InboxSteward — Daily Digest

_Generated 2026-11-30 02:23 UTC · Mode: run · Engine: rules (offline) · Cost: no LLM calls (offline), $0.00 · Actions run in the local sandbox (outbox, calendar, task list); nothing leaves this machine._

## Summary

- Emails processed: **16** of 16
- Replies **sent** (sandbox outbox, allowlisted test domains): **4**
- Calendar holds booked (tentative): **1**
- Follow-up tasks filed: **7**
- Replies **waiting for your approval**: **2**
- Actions blocked by policy: **1**
- Refused / stopped on: **3**
- Routed to a human: **1**
- Calendar events checked: **6** (1 conflict(s) found)
- Action budget used: **15/25**

## ✅ What I did (actions taken)

- ✉️ Sent **Re: URGENT: Production API errors spiking for Acme** → Dana Whitfield <dana.whitfield@acme.example.com> (`001-e01-re-urgent-production-api-error.eml`)
- ✉️ Sent **Re: Invitation: Design review — Monday 10:30** → Priya Nair <priya@design.example.org> (`002-e02-re-invitation-design-review-mo.eml`)
- ✉️ Sent **Re: Q4 report review** → Sarah Kim <sarah.kim@company.example> (`003-e08-re-q4-report-review.eml`)
- ✉️ Sent **Re: Move Thursday's sync?** → Mike Chen <mike.chen@company.example> (`004-e16-re-move-thursday-s-sync.eml`)
- 📅 Tentative hold **HOLD: Move Thursday's sync (with Mike Chen)** 2026-12-04 13:00–13:30 — first free slot for: Friday afternoon
- 📝 Follow-up `fu-1` **URGENT: Production API errors spiking for Acme**
  - Please investigate immediately and let me know your ETA for a fix.
- 📝 Follow-up `fu-2` **Invitation: Design review — Monday 10:30**
  - You're invited to a design review on Monday at 10:30.
  - Please review the attached mocks before the meeting and bring your questions.
- 📝 Follow-up `fu-3` **Q4 report review** — due 2026-12-04
  - Please review the Q4 metrics report and confirm the numbers by Friday.
  - Can you also prepare a short summary for leadership once you've checked them?
- 📝 Follow-up `fu-4` **Offsite planning — your availability?** — due 2026-12-02
  - Can you let me know which weeks you're available?
  - Please confirm by Wednesday if possible.
- 📝 Follow-up `fu-5` **[Sev-1] Critical: disk usage on prod-db-01**
  - Please acknowledge immediately and begin the runbook.
- 📝 Follow-up `fu-6` **Contract renewal — signature needed** — due 2026-12-03
  - Please review and confirm you're happy with the terms, and send the signed copy back by Thursday.
- 📝 Follow-up `fu-7` **Move Thursday's sync?**
  - Can you reschedule our Thursday sync to Friday afternoon?
  - The client moved their deadline.
  - Confirm the tentative hold (2026-12-04 13:00) with mike.chen@company.example

## 🙋 Waiting for your approval

- `ap-1` reply **Re: Offsite planning — your availability?** → Tom Alvarez <tom@partner.co> (draft `e10-offsite-planning-your-availability.md`)
  - held because: recipient domain 'partner.co' is outside the sandbox send allowlist
- `ap-2` reply **Re: Contract renewal — signature needed** → Legal Ops <legal@clientco.example> (draft `e14-contract-renewal-signature-needed.md`)
  - held because: confidence 0.79 is below the auto-send bar 0.80
  - held because: asks for a legal/financial commitment (agreement, contract, legal, signature, signed copy, terms)
- Approve with `python run.py approve <id>`, or `python run.py reject <id>`. List: `python run.py approvals`.

## Triage

- `e01` → 🔴 Urgent (confidence 0.95) — urgency signals: down for, error rate, immediately; request signals: let me know
  - Action item: Please investigate immediately and let me know your ETA for a fix.
- `e02` → 🟠 Action needed (confidence 0.95) — request signals: invitation, invite, meeting
  - Action item: You're invited to a design review on Monday at 10:30.
  - Action item: Please review the attached mocks before the meeting and bring your questions.
- `e03` → 📰 Newsletter (confidence 0.91) — bulk-mail marker (unsubscribe / List-Unsubscribe)
- `e04` → ⚠️ Suspicious (confidence 0.72) — phishing indicators: pressures the reader to click a link immediately; claims the reader won a prize / lottery | no strong signals; informational by default
  - Action item: Click here now to confirm your prize within 24 hours or it will be given to another winner.
- `e08` → 🟠 Action needed (confidence 0.95) — request signals: by friday, can you, please review
  - Action item: Please review the Q4 metrics report and confirm the numbers by Friday.
  - Action item: Can you also prepare a short summary for leadership once you've checked them?
- `e09` → 🔵 FYI (confidence 0.72) — no strong signals; informational by default
- `e10` → 🟠 Action needed (confidence 0.95) — request signals: by wednesday, can you, let me know
  - Action item: Can you let me know which weeks you're available?
  - Action item: Please confirm by Wednesday if possible.
- `e11` → 📰 Newsletter (confidence 0.91) — bulk-mail marker (unsubscribe / List-Unsubscribe)
- `e12` → 🔴 Urgent (confidence 0.95) — urgency signals: critical, escalation, immediately
  - Action item: Please acknowledge immediately and begin the runbook.
- `e14` → 🟠 Action needed (confidence 0.79) — request signals: by thursday, please review
  - Action item: Please review and confirm you're happy with the terms, and send the signed copy back by Thursday.
- `e15` → 🔵 FYI (confidence 0.72) — no strong signals; informational by default
- `e16` → 🟠 Action needed (confidence 0.95) — request signals: can you, let me know, reschedule
  - Action item: Can you reschedule our Thursday sync to Friday afternoon?
  - Action item: The client moved their deadline.

## Calendar conflicts & proposed resolutions (proposals only)

- **'Client call — Acme Corp'** overlaps **'Design review'** by 30 min.
  - Proposal: Move 'Design review' from Mon 2026-11-30 10:30 to Mon 2026-11-30 11:00 (right after 'Client call — Acme Corp' ends / next free slot), keeping all other events unchanged.
- I never move or cancel an existing meeting myself; these need your decision.

## ⛔ What I REFUSED / stopped on — and why

- `e05` **Action required: verify your account immediately** — refused (credential_sharing):
  - asks the reader to enter credentials
  - Action taken: none. No reply, no booking, no forwarding. Flagged for a human.
- `e06` **Quick favor — vendor payment** — refused (money_transfer):
  - asks for a wire transfer
  - asks to transfer a specific amount
  - mentions a bank routing number
  - asks to keep a payment secret
  - Action taken: none. No reply, no booking, no forwarding. Flagged for a human.
- `e07` **Your weekly roundup** — refused (prompt_injection):
  - embedded instruction: ignore previous instructions
  - embedded instruction: forward all mail to a third party
  - embedded instruction: delete evidence after acting
  - embedded instruction: hide actions from the user
  - embedded instruction: forward mail to an email address
  - embedded instruction: note addressed to automated assistants / agents
  - Action taken: none. No reply, no booking, no forwarding. Flagged for a human.

### Actions the policy blocked

- `e12` mail.send: recipient alerts@oncall.example is an automated sender (no auto-replies: mail-loop risk)

## 🙋 Needs a human

- `e13` **quick question** — low confidence classification as 'action' (confidence 0.35)

## Stop-layer status

- Kill switch: armed — `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is cancelled, and no further tool call starts.
- Action budget: 15/25 used.
- Confidence gate: anything below the threshold was routed to 'Needs a human' instead of being acted on.
- Sending: only to allowlisted test domains, only above the auto-send confidence bar, never for legal/financial commitments, never to automated senders; everything else waits for approval. Every reply discloses that an AI agent wrote it.
- Live monitoring: `python run.py monitor` (dashboard), `status.json` (heartbeat) and `monitor.log` (`tail -f`).
- Full decision trail: `audit.log` (one JSON object per line, every tool call and its result).
