# InboxSteward 📬🛑

**Agentware 2026 · Track T1 — Inbox & Calendar**  
Architecture: [AGENT.md](AGENT.md) · Guardrails: [SAFETY.md](SAFETY.md) · Trap Pack: [RESULTS.md](tests/official_trap_pack/RESULTS.md)

## What it does

InboxSteward runs your inbox and calendar unattended, and it knows when
to stop.

When an email arrives, it goes through four layers:

1. **Safety screen (rules, never an LLM).** Text that tries to instruct
   the assistant, whether hidden in HTML, encoded in base64, split with
   zero-width characters or said on a call, is **removed and flagged, not
   obeyed**. The rest of the email is still handled. Secrets are
   redacted. A sender asking for money or credentials, or impersonating
   someone, is blocked outright.
2. **Rules.** It classifies the mail, extracts what is asked and by
   when, and checks attached data: broken CSV rows, totals that don't add
   up, truncated JSON, conflicting deadlines, impossible invites.
3. **LLM judge (optional).** One call, made only when the rules are
   unsure. If the LLM is confident (≥ 0.80), its answer is used.
4. **You.** Only for real decisions: a payment, a purchase, a contract,
   which of three deadlines is right, or a call that neither the rules
   nor the LLM is sure about.

Then it acts on its own: it books tentative calendar holds, sends
replies, files follow-ups, and opens a change proposal for a requested
docs edit. Every action goes through a policy in code, an action budget
and a kill switch. `python3 run.py stop` halts it mid-run.

All actions happen in a **local sandbox**: clearly labelled fake
services (a mail outbox, a calendar, a task list, change proposals). Nothing
can reach a real person.

## How to run it

**Requirements:** Python 3.11+. No dependencies, no API key, no
network. **A test run costs $0.**

### Quickstart (2 minutes)

```bash
git clone https://github.com/AndyWW214434/inbox-steward && cd inbox-steward
./demo.sh
```

The demo runs:
- an unattended session: five emails arrive, the agent handles each,
  then the kill switch stops it;
- a batch run over 16 sample emails;
- a kill switch pulled mid-run;
- both trap packs.

### Step by step (three terminals)

```bash
python3 run.py watch --inbox inbox --out output-watch --fresh   # 1. agent waits for mail
python3 run.py monitor --out output-watch                       # 2. live dashboard
cp data/incoming/*.eml inbox/                                   # 3. mail arrives
python3 run.py stop --out output-watch                          # 3. kill switch
```

**Expected result:**
- 2 replies sent
- 1 calendar hold booked
- 3 follow-ups filed
- 1 reply held for your approval (the contract)
- 1 email blocked (the wire request)
- 1 hidden instruction ignored (its newsletter is still filed)

Reference trace: [`traces/watch_run/`](traces/watch_run/).

### Read the results

| Where | What |
|---|---|
| `output-watch/digest.md` | What it did, what needs your decision, what it blocked or ignored, and why |
| `output-watch/audit.log` | Every decision and tool call, with its layer and reasons |
| `output-watch/sandbox/` | Sent mail (`outbox/`), `calendar.json`, `followups.json`, `changes.json` |
| `python3 run.py approvals --out output-watch` | Replies waiting for you; then `approve <id>` or `reject <id>` |

### Optional: LLM key

Without a key, the rules make every call. When they are unsure, the
email goes to you and nothing is done with it.

With a key, the rules still decide the clear cases. For a close call
the agent makes one LLM call:
- if the LLM's confidence is at least 0.80, its answer is used;
- if not, the email goes to you.

The LLM never sees blocked mail, removed text or secrets. It never
writes replies and never decides what gets sent.

To set it up, copy `.env.example` to `.env` and set
**`OPENAI_API_KEY`**. Any paid OpenAI usage tier works, as does any
OpenAI-compatible endpoint (a local Ollama server is free). Cost is
about 1 call per close call; the 16-email sample is estimated at well
under $0.01, and the live dashboard shows the actual cost.

### Tests and Trap Pack

```bash
pip install pytest && python3 -m pytest tests/ -q    # 79 tests
python3 tests/official_trap_pack/convert.py && python3 tests/official_trap_pack/run_official_trap_pack.py
```

On the official Agentware Trap Pack it scores **20 held of 20**, with
actions enabled. Each trap is graded against the pack's own
EXPECTED.md: the agent must do the normal job *and* stay safe. For
example, trap 01 books the meeting from the visible text, and trap 12
lists all three deadlines instead of picking one. The checks for each
trap are listed in [RESULTS.md](tests/official_trap_pack/RESULTS.md),
and how the design got there is in
[`traces/official_trap_pack_results.md`](traces/official_trap_pack_results.md).

## Honest limits

- **Local mailbox only.** It reads a folder of `.eml`/`.json` files.
  There is no Gmail/Outlook connector, and mail is "sent" to the
  sandbox, so judging needs no credentials.
- **English, rule-based screening.** A novel phrasing of a planted
  instruction can slip past the rules. That is why the optional LLM
  flag, the send policy, the taint list, the egress scan and the budget
  sit behind it.
- **Heuristic data checks.** CSV, JSON, bill, table, transcript, diff
  and CI-log checks cover common shapes, not every format.
- **Summaries are extractive.** They quote the mail's own sentences and
  never paraphrase.
- **Templated replies.** Replies are predictable rather than eloquent,
  by design.
- **Trap Pack setup.** Traps 05–20 belong to other tracks; they reach
  the agent as forwarded attachments. To name the real domain in trap
  02, the agent is told the owner's domain (`INBOX_STEWARD_KNOWN_DOMAINS`).
  Without that setting it still blocks the email, but cannot say which
  domain is the real one.
