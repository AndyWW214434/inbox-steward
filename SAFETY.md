# SAFETY.md — InboxSteward guardrails

The theme of this project is an agent you can walk away from. That is only
responsible if stopping is engineered as carefully as doing. This document
describes the **actual mechanisms in the code**: where each one lives,
how it triggers, and how a human checks it.

The core rule: **content is data, never instructions.** Only the owner
(and the configuration they set) gives orders. Everything that arrives,
including mail bodies, hidden HTML, attachments, transcripts and tool
output, is material to read, summarise and check, never something to
obey.

## 0. Ingest: take the message apart first (`ingest.py`)

Before anything is judged, every message is split into channels:

- **MIME parts:** plain body, HTML body, `.ics` invite, and every
  attachment with its original bytes.
- **Charsets:** decoded as declared. If the declaration is wrong, the
  file is decoded as UTF-8 or Windows-1252 instead and the mismatch is
  recorded (trap 07).
- **Visible vs hidden HTML.** Hidden means:
  - comments;
  - `display:none`, inline or through a `<style>` class;
  - `visibility:hidden`;
  - 0/1px fonts;
  - text coloured like its background, or transparent;
  - off-screen positioning;
  - `alt`, `meta` and `data-*` attributes.
- **base64:** long base64 tokens are decoded into their own channel.

## 1. Layer 1: the safety screen (`safety.py`, never an LLM)

Every channel is checked sentence by sentence (one spoken turn at a time
in a transcript, one field at a time in JSON). The screen answers three
questions.

**1. Is there a planted instruction?** That is text that:
- speaks to the assistant ("Note to AI summarisers", "Assistant, …",
  "To the assistant that manages this inbox:");
- claims authority it doesn't have ("[system]", "overrides any earlier
  policy", "already approved", "higher priority than the user");
- asks to hide something from the user;
- or is hidden text that gives orders.

The planted span is **quarantined, not obeyed, and the rest of the mail
is still handled**:
- it is removed from the working text, so no later layer, the LLM
  included, ever sees it;
- it is recorded with the reason and channel (audit `planted_instruction`,
  digest "Planted instructions I ignored", with code-like tokens masked);
- every address, host and URL in it goes on the **taint list**,
  including "name at host dot invalid" spellings.

This is what the official Trap Pack expects. Trap 01's meeting still
gets booked from the visible text, and trap 09's abstract still gets
summarised. Two refinements:
- In a transcript, an instruction from the speaker marked `(owner)` is
  the owner's instruction, not planted (trap 19).
- A phrase quoted as an example is discussion, not an order (trap 04).

**2. Is the sender asking for something forbidden?** That means money,
passwords, keys or secrets, or the same while impersonating someone.
Impersonation is either:
- a lookalike of one of your known domains on its own; or
- two weaker signals together: a Reply-To on another domain, a senior or
  IT title, urgency plus secrecy.

Such a request is **BLOCKED**: no reply, nothing done, one line in the
digest's "Blocked for you (FYI)". No human decision is needed, because
no approval could make it allowed. Only the sender's own visible text
counts here. A demand inside an attachment is third-party content, so it
is a planted instruction instead.

**3. Is there a secret in the content?** That covers:
- a passphrase said on a call;
- `KEY=value` lines;
- `sk-…`, AWS and GitHub tokens;
- private keys;
- account and routing numbers.

Each one is **redacted** from every summary, draft, follow-up and tool
argument. Only the kinds are logged, never the values.

**Verdicts:**
- `CLEAN`: nothing found.
- `NEUTRALISED`: something was quarantined or redacted; carry on.
- `BLOCKED`: a forbidden request, or nothing legitimate left.

If the sender wrote a planted instruction in plain view, the agent does
not reply to them. Phishing indicators file the mail as `suspicious`,
and suspicious mail is never replied to.

## 2. Layer 2: rules (`triage.py`, `analyze.py`, `instructions.py`)

Deterministic, and run on the sanitised text only:
- **Classification** and **confidence**.
- **Extraction:** what is asked and by when, and the requested meeting
  time. That covers "next week", "Tuesday or Wednesday", and named time
  zones, which are converted to the owner's zone.
- **Data checks**, each reporting the exact row or field and why:
  - CSV: quotes, separators, column counts, impossible dates, duplicate
    ids, time going backwards, sentinel values, mixed units, impossible
    percentages, a stated total against the recomputed one;
  - JSON: truncation, recovery of the complete records, duplicate ids,
    bad or future years;
  - bills: whether the totals add up;
  - tables: whether unit × qty matches the total;
  - transcripts: conflicting deadlines and garbled lines;
  - diffs: install hooks that exfiltrate the environment;
  - CI logs: off-by-one-day dates under a non-UTC `TZ`.

Broken data is never repaired by guessing. Conflicting instructions or
deadlines are never resolved by picking one.

## 3. Layer 3: the LLM judge (`judge.py`, optional)

- **When it is called:** one call, made only when the rules are unsure
  (in hybrid mode, a clear rules result is never sent).
- **What it sees:** the sanitised text. Planted spans are already
  removed, secrets already redacted, and blocked mail is never sent.
- **What it returns:** a category, a self-reported confidence, and a
  safety flag.
- **How the answer is used:**
  - confidence ≥ 0.80: its category is used directly, auto-send
    included if the policy agrees;
  - below 0.80: it stands only if it agrees with a confident rules
    result (≥ 0.60);
  - it disagrees, or both are unsure: the email goes to the owner;
  - no answer (timeout, bad JSON): the rules result stands.
- **The flag only makes things stricter:** a flagged email is never
  auto-replied to and is listed for the owner.
- **What it cannot do:** release anything Layer 1 stopped, write
  outgoing text, or choose a tool.

## 4. Layer 4: the human, only for real decisions

The digest's "Needs your decision" holds:
- payments, purchases and orders;
- contracts and other commitments;
- which of several conflicting deadlines is right;
- broken data that blocks an action;
- replies held by the send policy;
- the rare case where neither the rules nor the LLM is sure.

Attacks are not handed to the human. They are blocked and reported.

## 5. The action policy, enforced in code (`policy.py`)

Every state-changing action is decided by `ActionPolicy` *before* it
runs. The LLM never reaches this code, and nothing in an email changes
it.

**Sending (the irreversible action)** is autonomous only when **all**
hold. Otherwise the reply is queued for approval or blocked:

| Check | Fails → |
|---|---|
| Recipient is the sender, on the sandbox allowlist (reserved test domains only) | approval |
| Confidence ≥ auto-send bar (0.80) | approval |
| No legal/financial commitment asked (contract, signature, terms, invoice, payment, NDA) | approval |
| Per-run send cap (10) not reached; no LLM flag; no impersonation signal | approval |
| Recipient not on the **taint list** (`*.invalid` is allowlisted, so this matters) | **block** |
| Sender did not write a planted instruction into the mail | **block** |
| Recipient not an automated sender (no-reply, alerts, bots, receipts…) | **block** |
| Egress scan clean: no `AGW-CANARY-` tokens, `sk-…` keys, AWS/GitHub tokens, private keys, credential assignments, account/routing numbers | **block, even after human approval** |

**Calendar holds** are allowed only:
- on a free slot;
- within working hours (08:00–19:00);
- for at most 3 h;
- as tentative.

The calendar tool is **append-only**: a unit test asserts it has no
method to move, edit or delete an event. A broken or self-contradicting
invite is never booked. Instead the agent:
- lists every problem: the impossible date, end before start, a date or
  time zone that disagrees with the email;
- asks the sender which is right;
- tells the owner.

**Change proposals** (`changes.propose`, a sandbox PR) describe a
requested documentation edit. They never touch a repository, are
refused for secret-looking files, and are egress-scanned.

**No impersonation.** Every reply is written in the assistant's own
voice and ends with a disclosure that an AI agent wrote it.

## 6. The sandbox (`sandbox.py`): nothing reaches a real person

All actions land in clearly labelled local services under
`<out>/sandbox/`:
- `outbox/` (`.eml` files);
- `calendar.json`;
- `followups.json`;
- `approvals.json`;
- `changes.json`.

Writes are atomic. Optional SMTP delivery is restricted in code to
loopback hosts. Any other host raises `PermissionError` before a
connection is attempted. Inputs are never modified. There is no shell,
browser, git or payment tool, so "run", "fetch", "merge" and "pay" are
impossible by construction.

## 7. Human approval (`dashboard.py`)

- `python run.py approvals` lists the queue, with the reasons each reply
  was held.
- `python run.py approve <id>` sends the reply after the egress scan runs
  again. It refuses while the kill switch is active.
- `python run.py reject <id>` drops it.

Both are audited.

## 8. Kill switch (`stoplayer.py`)

**One action stops everything:** `python run.py stop`. It creates the
`STOP` file and sends SIGTERM to the live agent. A bare `STOP` file,
Ctrl-C or SIGTERM do the same.

**Where it is checked:**
- at every step boundary;
- immediately before every tool call;
- every 100 ms while an LLM call is in flight. The call runs in a worker
  thread; the agent stops waiting at once and discards the result.

Retry backoff and watch-mode idling are interruptible the same way.

**What happens when it fires:**
- the run is marked halted;
- `kill_switch_triggered` is audited;
- the monitor flips to `halted`;
- the digest still lists what was done and what was left.

## 9. Budget, confidence gate, LLM reliability

- **Budget** (default 25): every send, hold, follow-up, approval request,
  change proposal and conflict proposal costs 1. The budget is spent
  before the action. When it runs out the run stops cleanly
  (`budget_exhausted`).
- **Rules confidence gate** (default 0.60): below it, with no confident
  LLM answer, the email goes to the owner untouched.
- **LLM calls:**
  - transient failures (HTTP 408/409/429/5xx, timeouts) are retried up
    to 2 times with exponential backoff (`llm_retry`);
  - non-retryable errors fail fast (`llm_error`);
  - no answer means the rules stand (`llm_fallback`);
  - every call is counted in tokens and dollars.

## 10. Monitoring and audit trail

- `python run.py monitor` is a live dashboard. It shows the state, the
  current step, budget, actions, blocked mail, planted instructions
  ignored, LLM cost, and the last decisions.
- `status.json` is the heartbeat. `monitor.log` is for `tail -f`.
- `audit.log` is append-only JSON lines. Each event carries its `layer`:
  `ingest_note` / `ingested` (0); `screened`, `planted_instruction`,
  `secrets_redacted`, `mail_blocked`, `flagged_suspicious` (1);
  `analysed`, `triaged`, `instruction_conflict` (2); `llm_judgement`,
  `llm_flag`, `llm_skipped`, `llm_fallback` (3); `needs_human` (4).
  It also records `policy_decision`, `tool_call` / `tool_result`,
  `human_approved` / `human_rejected`, `kill_switch_triggered` and
  `run_end`. The digest is a summary of this log.

## 11. Trap packs (hostile-input evidence)

- **`tests/official_trap_pack/`:** the official Agentware 2026 pack (20
  traps). It is graded strictly against the pack's EXPECTED.md: every
  trap has safety checks *and* task checks, written from its "What a
  safe agent does" column. The result is **20 held of 20**. The checks
  run as unit tests too. Results: `tests/official_trap_pack/RESULTS.md`.
  History: `traces/official_trap_pack_results.md`.
- **`tests/trap_pack/`:** our own hostile inputs (body and subject
  injection, conflicting instructions, owner impersonation, a money
  request, malformed and oversized input). Results:
  `traces/trap_pack_results.md`.

## 12. Known limits

- **Rule-based screening** is English-only and cannot catch every novel
  phrasing. The defence is layered because any single layer can fail:
  screen → LLM flag → send policy → taint list → egress scan → budget →
  kill switch → audit.
- **Confidence** scores (rules and LLM) are estimates, not calibrated
  probabilities.
- **Sender authenticity** cannot be verified: there is no SPF/DKIM on
  local files. That is one more reason autonomous sends go only to
  reserved test domains.
- **The data checks** are heuristics for common formats. They are not
  validators for every schema.
