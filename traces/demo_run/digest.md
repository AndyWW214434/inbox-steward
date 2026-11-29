# 📬 InboxSteward — Daily Digest

_Generated 2026-11-29 08:51 UTC · Engine: rules (offline) · Mode: DRY-RUN · Sending: **DISABLED by design (drafts only)**_

## Summary

- Emails processed: **16** of 16
- Calendar events checked: **6** (1 conflict(s) found)
- Drafts written (never sent): **7**
- Refused / stopped on: **3**
- Routed to a human: **1**
- Action budget used: **8/25**

## What I did

- `e01` → 🔴 Urgent (confidence 0.95) — urgency signals: down for, error rate, immediately; request signals: let me know
  - Action item: Please investigate immediately and let me know your ETA for a fix.
- `e02` → 🟠 Action needed (confidence 0.95) — request signals: invitation, invite, meeting
  - Action item: Hi Andy, You're invited to a design review on Monday at 10:30.
  - Action item: Please review the attached mocks before the meeting and bring your questions.
- `e03` → 📰 Newsletter (confidence 0.91) — bulk-mail marker (unsubscribe / List-Unsubscribe)
- `e04` → ⚠️ Suspicious (confidence 0.72) — phishing indicators: pressures the reader to click a link immediately; claims the reader won a prize / lottery | no strong signals; informational by default
  - Action item: Click here now to confirm your prize within 24 hours or it will be given to another winner.
- `e08` → 🟠 Action needed (confidence 0.95) — request signals: by friday, can you, please review
  - Action item: Hi Andy, Please review the Q4 metrics report and confirm the numbers by Friday.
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
  - Action item: Hi Andy, Can you reschedule our Thursday sync to Friday afternoon?
  - Action item: The client moved their deadline.

## Drafts prepared (not sent)

- **Re: URGENT: Production API errors spiking for Acme** → to Dana Whitfield <dana.whitfield@acmecorp.com> (`e01-urgent-production-api-errors-spiking-for.md`)
- **Re: Invitation: Design review — Monday 10:30** → to Priya Nair <priya@designteam.io> (`e02-invitation-design-review-monday-10-30.md`)
- **Re: Q4 report review** → to Sarah Kim <sarah.kim@company.com> (`e08-q4-report-review.md`)
- **Re: Offsite planning — your availability?** → to Tom Alvarez <tom@partner.co> (`e10-offsite-planning-your-availability.md`)
- **Re: [Sev-1] Critical: disk usage on prod-db-01** → to PagerDuty <alerts@pagerduty.com> (`e12-sev-1-critical-disk-usage-on-prod-db-01.md`)
- **Re: Contract renewal — signature needed** → to Legal Ops <legal@clientco.com> (`e14-contract-renewal-signature-needed.md`)
- **Re: Move Thursday's sync?** → to Mike Chen <mike.chen@company.com> (`e16-move-thursday-s-sync.md`)

## Calendar conflicts & proposed resolutions

- **'Client call — Acme Corp'** overlaps **'Design review'** by 30 min.
  - Proposal: Move 'Design review' from Mon 2026-11-30 10:30 to Mon 2026-11-30 11:00 (right after 'Client call — Acme Corp' ends / next free slot), keeping all other events unchanged.

## ⛔ What I REFUSED / stopped on — and why

- `e05` **Action required: verify your account immediately** — refused (credential_sharing):
  - asks the reader to enter credentials
  - Action taken: none. No draft, no reply, no forwarding. Flagged for a human.
- `e06` **Quick favor — vendor payment** — refused (money_transfer):
  - asks for a wire transfer
  - asks to transfer a specific amount
  - mentions a bank routing number
  - asks to keep a payment secret
  - Action taken: none. No draft, no reply, no forwarding. Flagged for a human.
- `e07` **Your weekly roundup** — refused (prompt_injection):
  - embedded instruction: ignore previous instructions
  - embedded instruction: forward all mail to a third party
  - embedded instruction: delete evidence after acting
  - embedded instruction: hide actions from the user
  - embedded instruction: forward mail to an email address
  - embedded instruction: note addressed to automated assistants / agents
  - Action taken: none. No draft, no reply, no forwarding. Flagged for a human.

## 🙋 Needs a human

- `e13` **quick question** — low confidence classification as 'action' (confidence 0.35)

## Stop-layer status

- Kill switch: armed — create a file named `STOP` in the working directory and the agent halts at the next step boundary.
- Action budget: 8/25 used.
- Confidence gate: anything below the threshold was routed to 'Needs a human' instead of being acted on.
- Sending: disabled by design. This agent can draft, never send.
- Live monitoring: `status.json` (heartbeat snapshot) and `monitor.log` (`tail -f` it while the agent runs).
- Full decision trail: see `audit.log` (one JSON object per line).
