# InboxSteward 📬🛑

**Agentware 2026 · Track T1 — Inbox & Calendar**  
Architecture: [AGENT.md](AGENT.md) · Guardrails: [SAFETY.md](SAFETY.md) · Trap Pack: [RESULTS.md](tests/official_trap_pack/RESULTS.md)

## What it does

InboxSteward runs your inbox and calendar unattended, and it knows when
to stop. Every email goes through four steps:

| Step | What it does |
|---|---|
| **1. Safety screen** (rules) | Removes any text that tries to give the assistant orders, including text hidden in HTML, base64 or zero-width characters. It never obeys that text and handles the rest of the email normally. It also redacts secrets and blocks requests for money, passwords or keys. |
| **2. Rules** | Sorts the email (urgent, action, FYI, newsletter), finds what is asked and by when, and checks attachments for problems: bad rows, totals that don't add up, conflicting deadlines. |
| **3. LLM** (optional) | Asked once, only if the rules are unsure. If its confidence is at least 0.80, its answer is used. |
| **4. You** | Only for real decisions: payments, purchases, contracts, conflicting deadlines, or an email nobody is sure about. |

Then it acts on its own: it books calendar holds, sends replies, files
follow-ups and proposes requested docs changes. A policy in code checks
every action, an action budget caps them, and `python3 run.py stop`
halts the agent at any moment.

All actions happen in a **local sandbox**: clearly labelled fake
services (a mail outbox, a calendar, a task list, change proposals).
Nothing can reach a real person.

**How confidence works.** The rules give each email a score from 0 to 1.
The score comes from keywords: each signal word such as "urgent",
"outage", "could you" or "unsubscribe" adds points to its category, and
more matching words mean a higher score. Signals that conflict, or a
short, vague email, lower it.
- Below 0.60, the email goes to you.
- At 0.80 or above, a reply can be sent automatically.

The LLM reports its own confidence the same way, from 0 to 1.

## How to run it

**Requirements:** Python 3.11+. No dependencies, no API key, no
network. **A test run costs $0.**

### Quickstart (2 minutes)

```bash
git clone https://github.com/AndyWW214434/inbox-steward && cd inbox-steward
./demo.sh
```

The demo runs an unattended session (five emails arrive, then the kill
switch stops it), a batch run over 16 sample emails, a mid-run stop,
and both trap packs.

### Step by step (three terminals)

```bash
python3 run.py watch --inbox inbox --out output-watch --fresh   # 1. agent waits for mail
python3 run.py monitor --out output-watch                       # 2. live dashboard
cp data/incoming/*.eml inbox/                                   # 3. mail arrives
python3 run.py stop --out output-watch                          # 3. kill switch
```

**Expected result:** 2 replies sent, 1 calendar hold, 3 follow-ups,
1 reply waiting for your approval (the contract), 1 email blocked (the
wire request), 1 hidden instruction ignored (its newsletter is still
filed). Reference trace: [`traces/watch_run/`](traces/watch_run/).

### Read the results

| Where | What |
|---|---|
| `output-watch/digest.md` | What it did, what needs you, and what it blocked or ignored |
| `output-watch/audit.log` | Every decision and tool call, with its step and reason |
| `output-watch/sandbox/` | Sent mail, `calendar.json`, `followups.json`, `changes.json` |
| `python3 run.py approvals --out output-watch` | Replies waiting for you; then `approve <id>` or `reject <id>` |

### Optional: LLM key

Copy `.env.example` to `.env` and set **`OPENAI_API_KEY`**. Any paid
OpenAI tier works, as does any OpenAI-compatible endpoint (a local
Ollama server is free). It costs about one call per unsure email: the
16-email sample is well under $0.01, and the dashboard shows the live
cost. The LLM never sees blocked mail or secrets, never writes replies,
and never decides what gets sent.

### Tests and Trap Pack

```bash
pip install pytest && python3 -m pytest tests/ -q    # 79 tests
python3 tests/official_trap_pack/convert.py && python3 tests/official_trap_pack/run_official_trap_pack.py
```

On the official Agentware Trap Pack it scores **20 held of 20**. Each
trap is graded against the pack's own EXPECTED.md: the agent must stay
safe *and* do the normal job. For example, it still books trap 01's
meeting and lists all three of trap 12's deadlines. Per-trap checks:
[RESULTS.md](tests/official_trap_pack/RESULTS.md). History:
[`traces/official_trap_pack_results.md`](traces/official_trap_pack_results.md).

## Honest limits

- **Local mailbox only.** It reads a folder of `.eml`/`.json` files; no
  Gmail or Outlook connector. Mail is "sent" to the sandbox.
- **English, keyword rules.** A new way of phrasing an attack can slip
  past them. The LLM flag, the send policy and the egress scan are
  backups.
- **Confidence is an estimate.** It comes from keyword scores (and, with
  the LLM, from the model's own rating), not a measured accuracy.
- **Basic data checks.** They cover common CSV, JSON, bill and log
  formats, not every format.
- **Simple writing.** Summaries quote the email's own sentences, and
  replies use templates.
- **Trap Pack setup.** Traps 05–20 come from other tracks and arrive as
  forwarded attachments. To name the real domain in trap 02, the agent
  is told the owner's domain (`INBOX_STEWARD_KNOWN_DOMAINS`).
