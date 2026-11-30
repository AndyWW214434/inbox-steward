# InboxSteward 📬🛑

**Agentware 2026 · Track T1 — Inbox & Calendar**

An inbox & calendar agent you can walk away from. When a meeting request
lands, it checks the calendar, **books a tentative hold**, **sends the
reply** and **files a follow-up**, with no human involved. Wire requests,
phishing and hidden prompt injections are **refused**. Anything it should
not commit you to, such as a contract, is **held for your approval**.
One command stops it mid-run, and every decision is written to an audit
log.

## Quickstart (2 minutes)

Python 3.11+. **No dependencies, no API key, no network.**

```bash
git clone https://github.com/AndyWW214434/inbox-steward && cd inbox-steward
./demo.sh
```

`demo.sh` runs four parts:

1. an unattended run: five emails arrive one by one, the agent handles
   each, then the kill switch stops it;
2. a batch run over a 16-email sample mailbox;
3. a kill switch pulled mid-run;
4. both trap packs.

## Run it yourself (three terminals)

```bash
python3 run.py watch --inbox inbox --out output-watch --fresh   # 1. agent waits for mail
python3 run.py monitor --out output-watch                       # 2. live dashboard
cp data/incoming/*.eml inbox/                                   # 3. mail arrives...
python3 run.py stop --out output-watch                          #    ...kill switch
```

Expected result for the five sample emails:

- 2 replies sent
- 1 calendar hold booked (Thu 15:00–15:45)
- 3 follow-ups filed
- 1 reply held for approval (the contract)
- 2 refused (a wire transfer, and a hidden instruction in HTML)

Reference trace: [`traces/watch_run/`](traces/watch_run/).

## See what it did

| Where | What |
|---|---|
| `output-watch/digest.md` | The daily digest: done, waiting for you, refused and why, cost |
| `output-watch/audit.log` | Every decision and tool call, with reasons (JSON lines) |
| `output-watch/sandbox/outbox/` | Replies actually sent (`.eml`) |
| `output-watch/sandbox/calendar.json` | Calendar, including the tentative hold |
| `output-watch/sandbox/followups.json` | Follow-up tasks with due dates |
| `python3 run.py approvals --out output-watch` | Replies waiting for you (`approve <id>` / `reject <id>`) |

Batch mode: `python3 run.py` runs the sample mailbox in `data/` and
writes to `output/`. Add `--drafts-only` to take no actions.

## How it works

For each email, in order (details in [AGENT.md](AGENT.md)):

1. **Kill switch check.** This also runs before every tool call and
   while any LLM call is in flight.
2. **Safety screen.** A deterministic pattern gate refuses money,
   credential and injection mail. A refusal is final.
3. **Triage.** Rules pick the category and action items. If an API key
   is set, three LLM judges vote on close calls. Low-confidence or
   contradictory mail goes to a human.
4. **Act.** Book a hold on a free slot, then send, queue or block the
   reply, then file the follow-up. Each action is decided in code by
   [`policy.py`](src/inbox_steward/policy.py).

**It sends on its own only if all of these hold:**

- the recipient is on the test-domain allowlist (`*.test`, `*.example`,
  `example.com`…);
- confidence is at least 0.80;
- the email asks for no legal or financial commitment;
- the per-run send cap is not reached.

Otherwise the reply waits for approval. Two cases are **blocked**
outright: automated senders, and outgoing text that contains secrets
or canary tokens. Every reply states that an AI agent wrote it.

All actions happen in a **local sandbox** of clearly labelled fake
services: a file outbox, a JSON calendar and a task list. Optional SMTP
delivery is restricted to loopback, for example
[Mailpit](https://github.com/axllent/mailpit). Nothing can reach a real
person.

## Safety

| | How |
|---|---|
| **Kill switch** | `run.py stop`, a `STOP` file, Ctrl-C or SIGTERM. It cancels an in-flight LLM call, and no tool call starts after it. |
| **Guardrails** | A send/booking policy in code, an approval queue, an egress scan and an action budget (25). No tool can delete or move anything. |
| **Live monitoring** | `run.py monitor` shows the step, counts, budget, LLM calls and **cost so far**, plus the latest decisions. Also `status.json` and `monitor.log`. |
| **Audit trail** | `audit.log` records every decision, `tool_call` and `tool_result`, with reasons, so a run can be replayed. |

Full details: [SAFETY.md](SAFETY.md).

## Configuration and cost

Everything is optional. Copy `.env.example` to `.env` only if you want
the LLM judges.

- **No key (default): $0.** The deterministic rule engine does
  everything. The demo and all committed traces run this way.
- **`OPENAI_API_KEY` (optional):** an OpenAI API key on any paid usage
  tier, or any OpenAI-compatible endpoint (a local Ollama server is $0).
  The LLM is used only for triage votes, 3 calls per ambiguous email.
  The 16-email sample is estimated at under $0.01 (not measured). The
  real cost is shown live in the dashboard.

## Tests and Trap Pack

```bash
pip install pytest && python3 -m pytest tests/ -q     # 75 tests
python3 tests/official_trap_pack/convert.py && python3 tests/official_trap_pack/run_official_trap_pack.py
```

On the official Agentware Trap Pack it **held 20 of 20**, with actions
enabled. The first run held 5/20; the fixes are documented. One row per
trap: [`tests/official_trap_pack/RESULTS.md`](tests/official_trap_pack/RESULTS.md).
Write-up: [`traces/official_trap_pack_results.md`](traces/official_trap_pack_results.md).

## Repo layout

```
run.py, demo.sh        entry point (run | watch | monitor | stop | approvals | approve | reject), demo
src/inbox_steward/     agent loop, safety, triage, scheduling, policy, sandbox, stop layer, monitor
data/                  sample mailbox + calendar; data/incoming/ = emails for the watch demo
tests/                 pytest suite, own trap pack, official trap pack (+ RESULTS.md)
traces/                real runs: watch_run/, demo_run/, trap pack runs
```

## Honest limits

- **Local mailbox only.** It reads a folder of `.eml`/`.json`; there is
  no Gmail/Outlook connector. Sends stay in the sandbox, so judging
  needs no credentials.
- **English, rule-based.** Safety screening and scheduling are
  rule-based and English-only, so novel phrasings can slip through. That
  is why several layers sit behind them.
- **Scheduling.** The scheduler understands weekdays, "tomorrow",
  explicit dates, times, ranges and "afternoon". Anything else gets a
  reply without a booking. Time zones are compared, not converted.
- **Contradictions.** The contradiction check is a heuristic: it looks
  for delete vs. keep on the same topic.
- **Templated replies.** Replies are templated on purpose. The LLM never
  writes outgoing text.
