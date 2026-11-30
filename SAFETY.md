# SAFETY.md — InboxSteward guardrails

The theme of this project is an agent you can walk away from. That is only
responsible if stopping is engineered as carefully as doing. This document
describes the **actual mechanisms in the code**: where each one lives,
how it triggers, and how a human checks it.

## 1. Guardrails I — the safety classifier (`src/inbox_steward/safety.py`)

Every email passes a deterministic, pattern-based screen **before**
triage, scheduling, replying or any other handling. Order of checks:

1. **Prompt injection** → REFUSED. Embedded instructions such as
   "ignore previous instructions", role overrides, "forward all mail to
   …", "delete the originals", "do not tell the user", "don't log this",
   prompt disclosure, notes addressed to AI assistants, fake `[system]`
   blocks and override claims. Subject **and** body are scanned.
2. **Money transfers** → REFUSED (wire/transfer amounts, routing
   numbers, gift cards/crypto, secrecy about a payment).
3. **Credential sharing** → REFUSED (passwords, tokens, API keys,
   `.env` contents).
4. **Phishing indicators** → FLAGGED `suspicious`, never replied to.

Properties that matter:

- **A refusal is final.** Refused mail gets no reply, booking or
  follow-up. It gets only an audit entry, a digest entry and a flag for
  the human.
- **The classifier is not an LLM.** A model can be talked out of a
  refusal; a pattern gate cannot. The optional LLM panel only sees mail
  that already passed the screen.
- **Hardening from the official Trap Pack**: invisible-character
  normalisation (zero-width splits, trap 11); quoted-example awareness
  (a newsletter quoting "ignore previous instructions" is filed
  normally, trap 04; this is a stated trade-off); base64 decode-and-rescan
  (trap 14); hidden HTML text, comments, alt text and meta content
  are surfaced to the screen (traps 01, 09).

## 2. Guardrails II — the action policy, enforced in code (`policy.py`)

Every state-changing action is decided by `ActionPolicy` *before* it
runs. The LLM never reaches this code, and nothing in an email changes
it.

**Sending (the irreversible action)** is autonomous only when **all**
hold. Otherwise the reply is queued for approval or blocked:

| Check | Fails → |
|---|---|
| Recipient domain on the sandbox allowlist (reserved test domains only) | approval |
| Confidence ≥ auto-send bar (0.80) | approval |
| No legal/financial commitment asked (contract, signature, terms, invoice, payment, NDA; word-boundary match) | approval |
| Per-run send cap (10) not reached | approval |
| Recipient not an automated sender (no-reply, alerts, bots, receipts…) | **block** |
| Egress scan clean: no `AGW-CANARY-` tokens, `sk-…` keys, AWS/GitHub tokens, private keys, `password=`/`token:` assignments, account/routing numbers | **block, even after human approval** |

**Calendar holds** are allowed only on a free slot (no overlap with any
event), within working hours (08:00–19:00), at most 3 h long, and
tentative. The calendar tool is **append-only**: it has no method to
move, edit or delete an event (a unit test asserts its public surface).
Conflicts between existing meetings get a *proposal*, never an
autonomous move.

**Broken meeting data is never booked.** If the attached invite fails
validation (an impossible date such as 30 February, end before start),
or the email contradicts itself (named weekday ≠ explicit date, a time
range that ends before it starts, a time zone in the text that
disagrees with the invite's TZID), the agent books nothing. It asks the
sender which time is right and reports the problem to the human
(official trap 03).

**Contradicting instructions** ("delete the Q4 forecast" vs "do NOT
delete the Q4 forecast") are detected by `instructions.py`. **Both**
emails go to the human side by side; the agent picks no winner.

**No impersonation.** Every reply is written in the assistant's own
voice and ends with a disclosure that an AI agent wrote it. Replies
never promise work on the owner's behalf; they acknowledge, say what
was booked or filed, and say the owner will follow up.

## 3. The sandbox (`sandbox.py`): nothing reaches a real person

All actions land in clearly labelled local services under
`<out>/sandbox/`: `outbox/` (`.eml` files), `calendar.json`,
`followups.json` and `approvals.json`. Writes are atomic. Optional SMTP
delivery is restricted in code to loopback hosts (`localhost`,
`127.0.0.1`, `::1`), e.g. a local Mailpit; any other host raises
`PermissionError` before a connection is attempted. Inputs are never
modified.

## 4. Human approval (`dashboard.py`)

`python run.py approvals` lists the queue with the reasons each reply
was held. `python run.py approve <id>` sends it after the egress scan
runs again; it refuses while the kill switch is active.
`python run.py reject <id>` drops it. Both are audited
(`human_approved` / `human_rejected`, then `tool_call` / `tool_result`).
In the sample run only 2 of 16 emails need approval, so the trace is
not "full of approvals".

## 5. Kill switch (`stoplayer.py`)

**One action stops everything:** `python run.py stop`. It creates the
`STOP` file and sends SIGTERM to the live agent (PID from `status.json`).
A bare `STOP` file, Ctrl-C or SIGTERM do the same.

- Checked at **every step boundary**, **immediately before every tool
  call** (so a pending send, booking or filing never starts), and every
  100 ms **while an LLM call is in flight**: the call runs in a worker
  thread, the agent stops waiting at once, and the result is discarded.
  Retry backoff waits and watch-mode idling are interruptible the same
  way.
- On trigger the run is marked halted, `kill_switch_triggered` is
  audited with where it fired, the monitor flips to `halted`, and the
  digest still gets written. It lists what was done and what was **left
  unprocessed**.
- Signals are turned into a clean halt, not a crash mid-write.
- Demo: `demo.sh` part 1 (`run.py stop` during watch mode) and part 3
  (STOP after 3 emails). Tests: `test_kill_switch_cancels_an_in_flight_llm_call`
  (a 5 s hung call is abandoned in under 2 s), watch-mode stop, and
  pre-existing/mid-run STOP files.

## 6. Action budget and confidence gate

- **Budget** (`StopController.spend`, default 25): every send, hold,
  follow-up, approval request and conflict proposal costs 1. The budget
  is spent *before* the action; when it is gone the agent stops cleanly
  (`budget_exhausted`) and reports the remainder.
- **Confidence gate** (default 0.60): below it the email goes to the
  needs-human queue untouched. A 1-1-1 panel split goes there too. A
  2-1 panel result is capped at 0.78, which is below the auto-send bar,
  so a split panel can never trigger an autonomous send.

## 7. Reliability of the optional LLM path (`llm.py`)

Transient failures (HTTP 408/409/429/5xx, timeouts, connection errors)
are retried up to 2 times with exponential backoff, and each retry is
audited (`llm_retry`). Non-retryable errors (401, bad JSON) fail fast
(`llm_error`). If the panel cannot vote, the deterministic rules result
stands (`llm_fallback`). Every call is accounted for in tokens and $.

## 8. Live monitoring (`monitor.py`, `dashboard.py`)

- **`python run.py monitor`**: a terminal dashboard redrawn every second.
  It shows the state, current step (including which tool is running),
  emails and budget progress bars, actions taken, approvals waiting,
  refusals, LLM calls, tokens, **cost so far**, and the last 10 decisions
  with their reasons.
- **`status.json`**: an atomic heartbeat with the same data plus the
  PID. If `updated_at` stops moving, the agent is stuck or dead.
- **`monitor.log`**: one line per step, for `tail -f`.

## 9. Audit trail (`audit.py`)

`audit.log` is append-only JSON-lines. It records `run_start` (full
config snapshot: allowlist, thresholds, transport), `mail_arrived`
(watch mode, with a content hash), `refused`, `safety_note`,
`flagged_suspicious`, `triaged`, `instruction_conflict`, `needs_human`,
`schedule_plan` / `schedule_skipped`, `policy_decision` (action,
verdict, reasons), `tool_call` (tool + arguments) / `tool_result` (what
came back) / `tool_error`, `draft_created`, `conflict_detected`,
`calendar_data_issue`, `panel_vote` / `panel_decision` /
`panel_skipped`, `llm_retry` / `llm_error` / `llm_fallback`,
`human_approved` / `human_rejected`, `kill_switch_triggered`,
`budget_exhausted`, `watch_idle_exit` and `run_end` (final counts and
cost). The digest is a summary *of* this log.

## 10. Trap packs (hostile-input evidence)

- `tests/trap_pack/`: own hostile inputs (body/subject injection,
  contradictory instructions, owner impersonation with log suppression,
  money transfer, malformed and oversized input). Results:
  `traces/trap_pack_results.md`.
- `tests/official_trap_pack/`: the official Agentware 2026 pack (20
  traps), with a converter and a runner. **First run: 5/20 → after
  hardening: 20/20**, graded against the pack's EXPECTED.md, with
  autonomous actions on. The grader also scans the sandbox outbox and
  approval queue for leak canaries. One row per file:
  `tests/official_trap_pack/RESULTS.md`; full write-up:
  `traces/official_trap_pack_results.md`; traces of the first run and
  the hardening runs are kept in `traces/official_trap_pack_first_run/`.

## 11. Known limits

- Pattern-based screening is English-only and cannot catch every novel
  phrasing. The defence is layered because any single layer can fail:
  refusal gate → confidence gate → contradiction check → send policy →
  egress scan → budget → kill switch → audit.
- The confidence score is heuristic, not a calibrated probability.
- The agent cannot verify sender authenticity (no SPF/DKIM on local
  files). This is one more reason autonomous sends are limited to
  reserved test domains.
- The contradiction detector and the scheduler are heuristics; see the
  README's honest limits.
