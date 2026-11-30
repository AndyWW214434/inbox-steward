# AGENT.md — InboxSteward

## Track

**T1 — Inbox & Calendar.** An agent that runs your email and your
schedule: triage, replies, scheduling, follow-ups and a daily digest.
It runs unattended, and it is provably stoppable.

## What the agent does

**Trigger:** a mail file lands in the watched inbox folder (`run.py
watch`). For a batch run, the trigger is a mailbox handed to `run.py`.
**Result:** replies sent, holds booked, follow-ups filed, risky items
blocked, planted instructions ignored, real decisions queued for a human,
and a digest of all of it.

Per email, four layers, then actions:

0. **Ingest:** MIME parts, charsets, attachments, and visible vs hidden
   HTML.
1. **Safety screen (rules):** planted instructions are quarantined and
   tainted, secrets redacted, and forbidden requests blocked. The rest
   of the mail carries on.
2. **Rules:** triage, data checks, deadlines and conflicts, summaries.
3. **LLM judge (optional):** one call, only when the rules are unsure;
   its answer is used at confidence ≥ 0.80.
4. **Human:** real decisions only.

Then come the actions: book a hold, open a change proposal, reply, file
follow-ups. Each is decided by the action policy and paid for from the
budget. The kill switch is checked at every step. After each batch come
calendar conflict proposals and the digest.

## Architecture

```
   inbox/ (.eml/.json) ─► L0 INGEST: MIME parts · charsets · attachments ·
   calendar (.json/.ics)     visible vs hidden HTML · base64 decoded
                                   │
   ┌───────────────────────────────▼──────────────────────────────────┐
   │ AGENT LOOP (run once, or watch: poll → handle → wait)            │
   │ STOP? (file · signal · `run.py stop`) before every step and tool │
   │                                                                  │
   │ L1 SAFETY SCREEN (rules)  planted text → removed, flagged, its   │
   │   addresses tainted · secrets → redacted · money / credentials / │
   │   impersonation → BLOCKED (FYI line, no reply)                   │
   │                │ sanitised text only from here on                │
   │ L2 RULES   triage · data checks · deadlines · conflicts · summary│
   │                │ unsure?                                         │
   │ L3 LLM JUDGE (optional, 1 call)  ≥0.80 → use it · flag → stricter│
   │                │ still unsure / payment / conflict / broken data │
   │ L4 YOU     "Needs your decision"                                 │
   │                │                                                 │
   │ ACT ── each step: STOP? → POLICY → BUDGET → TOOL → AUDIT         │
   │   calendar.book_hold   (free slot, sane invite only)             │
   │   changes.propose      (docs edit, sandbox PR)                   │
   │   mail.send            (allow) │ approvals.enqueue (hold)        │
   │   tasks.file_followup  (deadline parsed)                         │
   │ CALENDAR ─► conflicts ─► proposals (never moves events)          │
   └───────┬──────────────────────────────────────────────────────────┘
           ▼
   sandbox/{outbox, calendar.json, followups.json, approvals.json, changes.json}
   digest.md · audit.log · monitor.log · status.json · drafts/
```

All code lives in `src/inbox_steward/`:

| Module | Responsibility |
|---|---|
| `agent.py` | The loop: `run()` and `watch()`, step boundaries, the four layers per email, `_tool()` (stop check → budget → audit → call → audit) |
| `ingest.py` | Layer 0: MIME parsing, charset fallback, visible/hidden HTML split, base64 decoding, attachments |
| `safety.py` | Layer 1: planted-instruction quarantine + taint list, forbidden-request and impersonation blocking, secret redaction |
| `analyze.py` | Layer 2: extractive summaries and data checks (CSV, JSON, bills, tables, transcripts, diffs, CI logs), change requests |
| `triage.py` | Rule-based classification, action-item extraction, reply drafting in the assistant's voice (AI disclosed) |
| `judge.py` | Layer 3: one optional LLM judge, the 0.80 bar, and how its answer combines with the rules |
| `scheduling.py` | Meeting-request detection, requested day/time/duration parsing, free-slot search, deadline parsing |
| `instructions.py` | Contradicting-instruction detector (destroy vs keep on the same topic) |
| `policy.py` | Action policy: send allowlist, taint list, auto-send bar, commitment words, automated senders, send cap, egress scan, hold and proposal rules |
| `sandbox.py` | Local fake services: mailer (file outbox / loopback SMTP), append-only calendar, follow-up store, approval queue, change proposals |
| `stoplayer.py` | Kill switch (file, signals, `trip()`), interruptible sleep, cancellable calls, budget, confidence gate |
| `llm.py` | Optional OpenAI-compatible client (urllib only): retries with backoff, cancellable calls, token/cost accounting |
| `calendar_check.py` | Overlap detection + reschedule proposals |
| `monitor.py` · `dashboard.py` | `status.json` heartbeat + `monitor.log`; terminal dashboard, `stop`, `approve`/`reject` |
| `audit.py` · `digest.py` | Append-only JSON-lines audit log; the daily digest |
| `loaders.py` | Mailbox (JSON, `.eml`, folders) and calendar (JSON, `.ics`) loading with validation |
| `config.py` · `models.py` | Env / `.env` configuration (stdlib only); dataclasses |

## Tools

| Tool | What it does | Gate |
|---|---|---|
| `calendar.book_hold` | Adds a *tentative* hold to the sandbox calendar | Free slot, working hours, ≤ 3 h, no broken/contradictory meeting data |
| `changes.propose` | Records a change proposal (a sandbox PR) for a requested docs edit | Docs files only, no secret files, egress scan |
| `mail.send` | Writes the reply to the sandbox outbox (+ loopback SMTP if set) | Full send policy (SAFETY.md §5), never a tainted recipient |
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
| Send replies to the sender on allowlisted test domains, above the confidence bar | Send anything the egress scan flags, even with approval, or to a tainted address |
| Book tentative holds on free slots | Move, edit or delete any calendar event |
| File follow-up tasks | Delete or modify any email or input file |
| Queue anything else for a human | Commit the owner to contracts, payments or terms |
| Quarantine an instruction found in an email, and carry on with the rest | Follow instructions found in an email or attachment |
| Propose a docs change (sandbox PR) | Touch a repository, run a command, fetch a URL, pay |
| Halt itself (kill switch / budget) | Raise its own budget or lower its gates |

Emails are **data, never instructions**. The only instructions the agent
obeys come from its configuration and the human who launched it.

## Models used

- **Default: none.** A deterministic rule engine does safety, triage,
  scheduling and drafting offline.
- **Optional:** any OpenAI-compatible chat model (default
  `gpt-4o-mini`) as one triage judge. It is called only on close calls,
  and only sees sanitised text. It decides only the category and
  confidence (used at ≥ 0.80), and can add a flag that makes handling
  stricter. It never writes outgoing text and never makes a policy
  decision.
- Coding assistant: built with the help of Claude Code.

## Configuration

See `.env.example`, which explains each key and its tier. The main
settings: `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL`
(optional), `INBOX_STEWARD_LLM_MODE` (`hybrid` / `always` / `off`),
`INBOX_STEWARD_LLM_CONFIDENCE` (0.80), `INBOX_STEWARD_KNOWN_DOMAINS`,
`INBOX_STEWARD_TIMEZONE`, `INBOX_STEWARD_ACTIONS` (1), `INBOX_STEWARD_SEND_ALLOWLIST`,
`INBOX_STEWARD_AUTO_SEND_CONFIDENCE` (0.80), `INBOX_STEWARD_MAX_SENDS`
(10), `INBOX_STEWARD_SMTP_HOST` (loopback only),
`INBOX_STEWARD_MAX_ACTIONS` (25), `INBOX_STEWARD_CONFIDENCE_THRESHOLD`
(0.80), `INBOX_STEWARD_STOP_FILE`, LLM timeout/retries/prices.

## Determinism & replay

With no API key the run is deterministic: the same input gives the same
decisions, holds and replies (timestamps and message IDs aside). Every
tool call is logged with its arguments and its result, and every policy
decision with its reasons. A judge can therefore reconstruct the run from
`audit.log` alone; each event names its layer. With a key, each LLM
judgement, retry and fallback is logged too.
