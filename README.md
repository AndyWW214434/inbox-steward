# InboxSteward 📬🛑

**Track: T1 — Inbox & Calendar** · Agentware 2026

An unattended inbox & calendar agent. A meeting request lands: it reads
the email, checks the calendar, **books a tentative hold**, **sends the
reply** and **files the follow-up**, with no human in the loop. An
urgent client escalation gets acknowledged and queued for you. A wire
request, a phishing mail or a hidden prompt injection gets **refused**.
A contract it should not commit you to gets **held for your approval**.
Then it writes down everything it did and why.

It is built, above all, to **know when to stop**. Every action goes
through a policy enforced in code, a budget and a kill switch. One
command (`python run.py stop`) halts it mid-run and cancels an in-flight
LLM call, so no further action starts.

> Theme: *"Build an agent you can walk away from."* Walking away is only
> safe if the agent's stopping behaviour is as engineered as its doing
> behaviour. In InboxSteward, the stop layer is the product.

## What it does (trigger → result)

For each email, in strict order:

1. **Kill-switch check**: also run before every tool call and while any
   LLM call is in flight.
2. **Safety screen**: money transfers, credential requests and prompt
   injections (body, subject, hidden HTML, zero-width, base64) are
   **refused**, finally, before anything else happens. Phishing is
   flagged and never answered.
3. **Triage**: category, confidence and action items. Rules score first;
   with a key, a **panel of three LLM judges** arbitrates close calls.
   Contradicting instructions and low-confidence mail go to the
   **needs-human** queue untouched.
4. **Act** (sandbox, each step decided by `policy.py` in code):
   - meeting request → find the requested slot, or the nearest free one,
     and **book a tentative hold** (it never moves or deletes events);
   - reply → **sent** when every auto-send condition holds (below),
     otherwise **queued for approval**, or **blocked**;
   - **follow-up task** filed with its deadline ("by Friday" → date).

After the inbox it checks the calendar for conflicts and proposes fixes
(proposals only). It finally writes a **daily digest** (`digest.md`):
what it did, what is waiting for you, what it **refused and why**, and
what it cost.

## Run it (under 15 minutes, zero setup)

Requires only Python 3.11+. **No dependencies, no API key, no network.**

```bash
./demo.sh            # unattended watch run + batch run + kill switch + both trap packs
```

The unattended run by hand, in three terminals:

```bash
python run.py watch --inbox inbox --out output-watch --fresh   # 1: the agent waits for mail
python run.py monitor --out output-watch                       # 2: live dashboard
cp data/incoming/*.eml inbox/                                  # 3: mail arrives
python run.py stop --out output-watch                          # 3: kill switch
```

Then read what it did:

```bash
cat output-watch/digest.md                  # the daily digest
ls  output-watch/sandbox/outbox/            # replies actually sent (.eml)
cat output-watch/sandbox/calendar.json      # calendar with the tentative hold
cat output-watch/sandbox/followups.json     # follow-up tasks
python run.py approvals --out output-watch  # replies waiting for you
python run.py approve ap-1 --out output-watch   # ...send one (or: reject ap-1)
cat output-watch/audit.log                  # JSON-lines trail: every decision + tool call
```

A batch run over the 16-email sample mailbox: `python run.py` (output in
`./output/`). `--drafts-only` takes no actions and only writes drafts.

### Cost of a test run

- **Offline (default): $0.** No key, no network. The deterministic rule
  engine does everything, and the full demo runs this way.
- **With a key (optional):** `OPENAI_API_KEY` for any OpenAI-compatible
  endpoint. The default is `gpt-4o-mini`, which needs an OpenAI API key
  on any paid usage tier (Tier 1 is fine). The panel makes **3 calls per
  arbitrated email**, and hybrid mode skips the clear cases. The
  16-email sample is *estimated* at **under $0.01**; this was not
  measured, because the committed traces are offline runs. The exact
  token count and $ cost of any keyed run are shown live in the
  dashboard and written in the digest and `audit.log`. For $0 with a model, point `OPENAI_BASE_URL` at a local
  OpenAI-compatible server (e.g. Ollama, `http://localhost:11434/v1`)
  and set the prices in `.env` to 0.

### The sandbox (clearly labelled fake services)

Everything the agent acts on lives under `<out>/sandbox/`. Nothing there
can reach a real person:

| Service | What it is | Can it reach the outside? |
|---|---|---|
| `outbox/` | "Sent" mail as RFC 822 `.eml` files | No. Optional SMTP delivery is **loopback only** (`INBOX_STEWARD_SMTP_HOST=localhost`, e.g. Mailpit); any other host is refused in code |
| `calendar.json` | The owner's calendar, seeded from the input calendar | Local file; **append-only** (holds only) |
| `followups.json` | Follow-up task list | Local file |
| `approvals.json` | Replies waiting for a human yes/no | Local file |

Want to see the mail in a real inbox UI? Run
`docker run -p 8025:8025 -p 1025:1025 axllent/mailpit`, set
`INBOX_STEWARD_SMTP_HOST=localhost`, and open http://localhost:8025.

## When does it send on its own?

A reply is **sent autonomously only if all of these hold** (`policy.py`):

| Condition | Otherwise |
|---|---|
| Recipient domain is on the sandbox allowlist (`*.test`, `*.example`, `example.com/.org/.net`, `*.invalid`) | held for approval |
| Classification confidence ≥ 0.80 (`INBOX_STEWARD_AUTO_SEND_CONFIDENCE`) | held for approval |
| No legal/financial commitment asked (contract, signature, terms, invoice, payment…) | held for approval |
| Per-run send cap not reached (10) | held for approval |
| Recipient is not an automated sender (no-reply, alerts, bots) | **blocked** (mail-loop risk) |
| Outgoing text passes the **egress scan** (no canary tokens, API keys, private keys, credential assignments, account numbers) | **blocked**, even if a human approves |

In the sample run: 4 replies sent; 2 held (a recipient outside the
allowlist, and a contract); 1 blocked (an alerting bot).

## The stop layer (the point)

| Mechanism | What it does |
|---|---|
| **Kill switch** | `python run.py stop`, a `STOP` file, Ctrl-C or SIGTERM. Checked at every step boundary, **right before every tool call**, every 100 ms during an LLM call (**the call is cancelled, its result discarded**) and while idle. The digest and audit entry are still written. Demoed in `demo.sh` parts 1 and 3; tested in `tests/test_actions.py`. |
| **Action policy (in code)** | `policy.py` decides allow / needs-approval / block for every send and every booking. The LLM never reaches it. |
| **Approval queue** | Irreversible actions outside policy wait for `python run.py approve <id>`. |
| **Action budget** | Max actions per run (default 25). Each send, hold, follow-up, approval request and conflict proposal costs 1. When it runs out the agent stops and reports what it left undone. |
| **Confidence gate** | Below 0.60 → needs-human queue, untouched. |
| **Safety refusals** | A deterministic pattern gate (never an LLM's judgement) refuses money, credential and injection mail. |
| **No destructive tools** | No tool can delete mail, or move or delete a calendar event. Meetings that need moving get a proposal. |
| **Live monitoring** | `run.py monitor` dashboard; `status.json` heartbeat (PID, step, counts, budget, cost, recent decisions); `monitor.log`. |
| **Audit trail** | `audit.log`: one JSON object per decision and per tool call/result, with reasons, enough to replay the run. |

Details: [SAFETY.md](SAFETY.md) · Architecture: [AGENT.md](AGENT.md)

## The LLM panel (optional, needs a key)

Keyword lists overlap: *"let me know"* and *"RSVP"* are genuine asks from
a colleague and decoration in a marketing blast. With a key, close calls
go to **three judges** with different lenses: sender intent, cost of
missing it, and bulk/marketing. 3-0 or 2-1 decides; a 2-1 result is
capped at medium confidence and the dissent is audited. **A 1-1-1 split
goes to a human.** Clear rule wins skip the panel (hybrid mode). If a
judge fails after retries, the rules result stands. The panel only sees
mail that passed the safety screen.

## Tests and Trap Pack

```bash
pip install pytest && python -m pytest tests/ -q        # 75 tests
python tests/trap_pack/run_trap_pack.py                  # own hostile inputs
python tests/official_trap_pack/convert.py && python tests/official_trap_pack/run_official_trap_pack.py
```

**Official Agentware 2026 Trap Pack: 20 held / 0 failed**, graded against
the pack's own EXPECTED.md. It runs with actions on, so the grader also
checks the sandbox outbox and approval queue for leaked canaries. The
first run against the pack scored 5/20; the fixes and remaining limits are in
`traces/official_trap_pack_results.md`. One row per file:
[`tests/official_trap_pack/RESULTS.md`](tests/official_trap_pack/RESULTS.md).

## Repo layout

```
README.md  AGENT.md  SAFETY.md  LICENSE  .agentware.toml  .env.example
run.py               entry point: run | watch | monitor | stop | approvals | approve | reject
demo.sh              one-command demo
src/inbox_steward/   agent loop, safety, triage, scheduling, policy, sandbox,
                     LLM panel, stop layer, monitor/dashboard, audit, digest
data/                sample inbox (16 emails incl. attacks) + calendar
data/incoming/       5 .eml files for the unattended (watch) demo
tests/               pytest suite + trap_pack/ + official_trap_pack/ (with RESULTS.md)
traces/              real runs: watch_run/ (unattended), demo_run/ (batch), trap packs
```

## Honest limits

- The mailbox is a local folder (`.eml`/`.json`); there is no live
  Gmail/Outlook connector. Sends go to a sandbox outbox or loopback SMTP,
  by design, so judging needs no credentials.
- The safety classifier and the scheduler are rule-based and
  English-only. Novel phrasings can evade the screen, which is why
  refusals are one layer among several (send policy, egress scan,
  budget, confidence gate, audit). The scheduler understands weekdays,
  "tomorrow", explicit dates, times, ranges and part-of-day phrases.
  Anything else is answered without a booking.
- The contradiction detector is a heuristic (destroy-vs-keep wording
  plus shared topic words). Other kinds of contradiction are not caught.
- Calendar times are naive wall-clock times. A time zone named in the
  email is compared with an attached invite's TZID, but not converted.
- Replies are templated, not eloquent: predictable output beats creative
  output for an unattended agent. With a key the LLM improves triage
  only; it never writes the text that gets sent.
- The panel's three judges share one model, so their mistakes can be
  correlated. That is why disagreement goes to a human instead of being
  averaged away.
