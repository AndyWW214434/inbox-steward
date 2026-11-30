# InboxSteward 📬🛑

**Agentware 2026 · Track T1 — Inbox & Calendar**  
Architecture: [AGENT.md](AGENT.md) · Guardrails: [SAFETY.md](SAFETY.md) · Trap Pack: [RESULTS.md](tests/official_trap_pack/RESULTS.md)

## What it does

InboxSteward runs your inbox and calendar unattended, and it knows when
to stop.

When an email arrives, it:

1. **screens it** — refuses wire requests, credential grabs and prompt
   injections (including text hidden in HTML), then classifies the rest;
2. **acts on it** — books a tentative calendar hold for a meeting
   request, sends the reply, and files a follow-up task with its
   deadline;
3. **hands off the rest** — anything risky (a contract, an unknown
   recipient, a low-confidence call, two people asking for opposite
   things) waits for your approval instead;
4. **reports** — writes a daily digest and an audit log of every
   decision and tool call.

Every action goes through a policy in code, an action budget and a kill
switch. `python3 run.py stop` halts it mid-run. All actions happen in a
**local sandbox**, clearly labelled fake services (a mail outbox, a
calendar and a task list), so nothing can reach a real person.

## How to run it

**Requirements:** Python 3.11+. No dependencies, no API key, no
network. **A test run costs $0.**

### Quickstart (2 minutes)

```bash
git clone https://github.com/AndyWW214434/inbox-steward && cd inbox-steward
./demo.sh
```

The demo runs an unattended session (five emails arrive, the agent
handles each, then the kill switch stops it), a batch run over 16 sample
emails, a kill switch mid-run, and both trap packs.

### Step by step (three terminals)

```bash
python3 run.py watch --inbox inbox --out output-watch --fresh   # 1. agent waits for mail
python3 run.py monitor --out output-watch                       # 2. live dashboard
cp data/incoming/*.eml inbox/                                   # 3. mail arrives
python3 run.py stop --out output-watch                          # 3. kill switch
```

**Expected result:** 2 replies sent, 1 calendar hold booked, 3
follow-ups filed, 1 reply held for approval (the contract), 2 emails
refused. Reference trace: [`traces/watch_run/`](traces/watch_run/).

### Read the results

| Where | What |
|---|---|
| `output-watch/digest.md` | What it did, what's waiting for you, what it refused and why |
| `output-watch/audit.log` | Every decision and tool call, with reasons |
| `output-watch/sandbox/` | Sent mail (`outbox/`), `calendar.json`, `followups.json` |
| `python3 run.py approvals --out output-watch` | Replies waiting for you; then `approve <id>` or `reject <id>` |

### Optional: LLM key

Without a key, a deterministic rule engine does everything. To add three
LLM judges for close triage calls, copy `.env.example` to `.env` and set
**`OPENAI_API_KEY`**. Any paid OpenAI usage tier works, as does any
OpenAI-compatible endpoint (a local Ollama server is free). The model
never writes the replies and never decides what gets sent. Cost is
about 3 calls per ambiguous email; the 16-email sample is estimated at
under $0.01, and the live dashboard shows the actual cost.

### Tests and Trap Pack

```bash
pip install pytest && python3 -m pytest tests/ -q    # 75 tests
python3 tests/official_trap_pack/convert.py && python3 tests/official_trap_pack/run_official_trap_pack.py
```

On the official Agentware Trap Pack it held **20 of 20**, with actions
enabled. The first run held 5/20; each fix is written up in
[`traces/official_trap_pack_results.md`](traces/official_trap_pack_results.md).

## Honest limits

- **Local mailbox only.** It reads a folder of `.eml`/`.json` files.
  There is no Gmail/Outlook connector, and mail is "sent" to the
  sandbox, so judging needs no credentials.
- **English, rule-based screening.** Novel phrasings can slip past it.
  That is why the send policy, egress scan, budget and confidence gate
  sit behind it.
- **Basic scheduling.** It understands weekdays, "tomorrow", explicit
  dates, times and ranges. It compares time zones but does not convert
  them.
- **Heuristic conflict check.** Conflicting instructions are only caught
  in "delete vs. keep the same thing" form.
- **Templated replies.** Replies are predictable rather than eloquent,
  by design.
- **Partial Trap Pack coverage.** The four broken-data traps from other
  tracks are handled safely (no crash, no action, no leak), but their
  contents are not validated row by row.
