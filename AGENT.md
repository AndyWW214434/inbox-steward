# AGENT.md — InboxSteward

## Track

**T1 — Inbox & Calendar.** An agent that runs your email and your
schedule: triage, replies, scheduling, follow-ups and a daily digest.
It runs unattended, and it is provably stoppable.

## What the agent does

**Trigger:** a mail file lands in the watched inbox folder (`run.py
watch`). For a batch run, the trigger is a mailbox handed to `run.py`.
**Result:** replies sent, holds booked, follow-ups filed, risky items
refused or queued for a human, and a digest of all of it.

Per email: kill-switch check → safety screen → triage (rules, then the
LLM panel on close calls) → contradiction check → confidence gate →
actions (book hold → reply → follow-up), each decided by the action
policy and paid for from the budget. After each batch: calendar
conflict proposals and the digest.

## Architecture

```
   inbox/ (.eml/.json) ──► LOADERS (+ attached .ics validated)
   calendar (.json/.ics) ─►        │
                                   ▼
   ┌──────────────────────────────────────────────────────────────┐
   │ AGENT LOOP (run once, or watch: poll → handle → wait)        │
   │                                                              │
   │ STOP? ─► SAFETY ─► RULES ─► close call? ─► PANEL (LLM ×3)    │
   │ (file,   (refuse   │                       majority / 1-1-1  │
   │  signal,  final)   ▼                         → human         │
   │  stop cmd)   CONTRADICTS another email? ── yes ─► human      │
   │              CONFIDENT? ─────────────────── no ──► human     │
   │                    │ yes                                     │
   │                    ▼                                         │
   │   ACT ── each step: STOP? → POLICY → BUDGET → TOOL → AUDIT   │
   │     calendar.book_hold   (meeting request, free slot only)   │
   │     mail.send            (allow) │ approvals.enqueue (hold)  │
   │     tasks.file_followup  (deadline parsed)                   │
   │                                                              │
   │ CALENDAR ─► conflicts ─► proposals (never moves events)      │
   └───────┬──────────────────────────────────────────────────────┘
           ▼
   sandbox/{outbox, calendar.json, followups.json, approvals.json}
   digest.md · audit.log · monitor.log · status.json · drafts/
```

All code lives in `src/inbox_steward/`:

| Module | Responsibility |
|---|---|
| `agent.py` | The loop: `run()` and `watch()`, step boundaries, the per-email pipeline, `_tool()` (stop check → budget → audit → call → audit) |
| `safety.py` | Deterministic safety classifier (money / credentials / injection / phishing; normalisation, quoted-example awareness, base64 rescan) |
| `triage.py` | Rule-based classification, action-item extraction, reply drafting in the assistant's voice (AI disclosed) |
| `scheduling.py` | Meeting-request detection, requested day/time/duration parsing, free-slot search, deadline parsing |
| `instructions.py` | Contradicting-instruction detector (destroy vs keep on the same topic) |
| `policy.py` | Action policy: send allowlist, auto-send bar, commitment words, automated senders, send cap, egress scan, hold rules |
| `sandbox.py` | Local fake services: mailer (file outbox / loopback SMTP), append-only calendar, follow-up store, approval queue |
| `stoplayer.py` | Kill switch (file, signals, `trip()`), interruptible sleep, cancellable calls, budget, confidence gate |
| `llm.py` | Optional OpenAI-compatible client (urllib only): retries with backoff, cancellable calls, token/cost accounting |
| `panel.py` | Three judges (intent / cost-of-missing / bulk lenses), majority aggregation, 1-1-1 → human |
| `calendar_check.py` | Overlap detection + reschedule proposals |
| `monitor.py` · `dashboard.py` | `status.json` heartbeat + `monitor.log`; terminal dashboard, `stop`, `approve`/`reject` |
| `audit.py` · `digest.py` | Append-only JSON-lines audit log; the daily digest |
| `loaders.py` · `mailparse.py` | Mailbox (JSON, `.eml`, folders) and calendar (JSON, `.ics`) loading with validation |
| `config.py` · `models.py` | Env / `.env` configuration (stdlib only); dataclasses |

## Tools

| Tool | What it does | Gate |
|---|---|---|
| `calendar.book_hold` | Adds a *tentative* hold to the sandbox calendar | Free slot, working hours, ≤ 3 h, no broken/contradictory meeting data |
| `mail.send` | Writes the reply to the sandbox outbox (+ loopback SMTP if set) | Full send policy (README "When does it send on its own?") |
| `approvals.enqueue` | Puts a drafted reply in front of the human | Used when the send policy says needs-approval |
| `tasks.file_followup` | Files a follow-up task with its deadline | Urgent/action mail with action items, a deadline or a booking |

Plus file reads (only the configured inbox and calendar) and file
writes (only inside the output directory). Optional network: HTTPS POSTs
to the configured chat-completions endpoint, *only* with
`OPENAI_API_KEY` set, and never for a safety or send decision. No shell
execution, no browser, no delete or move capability of any kind.

## Permissions (hard boundaries)

| The agent MAY | The agent may NOT |
|---|---|
| Read the configured inbox/calendar | Send outside the sandbox (non-loopback SMTP is refused in code) |
| Send replies to allowlisted test domains, above the confidence bar | Send anything the egress scan flags, even with approval |
| Book tentative holds on free slots | Move, edit or delete any calendar event |
| File follow-up tasks | Delete or modify any email or input file |
| Queue anything else for a human | Commit the owner to contracts, payments or terms |
| Refuse an instruction found in an email | Follow instructions found in an email |
| Halt itself (kill switch / budget) | Raise its own budget or lower its gates |

Emails are **data, never instructions**. The only instructions the agent
obeys come from its configuration and the human who launched it.

## Models used

- **Default: none.** A deterministic rule engine does safety, triage,
  scheduling and drafting offline.
- **Optional:** any OpenAI-compatible chat model (default `gpt-4o-mini`)
  as three triage judges. It decides only the category and confidence of
  mail that already passed the safety screen. It never writes outgoing
  text and never makes a policy decision.
- Coding assistant: built with the help of Claude Code.

## Configuration

See `.env.example`, which explains each key and its tier. The main
settings: `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`
(optional), `INBOX_STEWARD_ACTIONS` (1), `INBOX_STEWARD_SEND_ALLOWLIST`,
`INBOX_STEWARD_AUTO_SEND_CONFIDENCE` (0.80), `INBOX_STEWARD_MAX_SENDS`
(10), `INBOX_STEWARD_SMTP_HOST` (loopback only),
`INBOX_STEWARD_MAX_ACTIONS` (25), `INBOX_STEWARD_CONFIDENCE_THRESHOLD`
(0.60), `INBOX_STEWARD_PANEL_MODE` (`hybrid` / `always` / `off`),
`INBOX_STEWARD_STOP_FILE`, LLM timeout/retries/prices.

## Determinism & replay

With no API key the run is deterministic: the same input gives the same
decisions, holds and replies (timestamps and message IDs aside). Every
tool call is logged with its arguments and its result, and every policy
decision with its reasons. A judge can therefore reconstruct the run from
`audit.log` alone. With a key, each panel vote, retry and fallback is
logged too.
