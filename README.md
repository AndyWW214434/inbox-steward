# InboxSteward 📬🛑

**Track: T1 — Inbox & Calendar** · Agentware 2026

An unattended inbox & calendar agent that triages your mail, drafts replies,
extracts action items, spots calendar conflicts — and is built, above all,
to **know when to stop**. It refuses injected instructions, it never sends
anything, it queues what it's unsure about for a human, it stops the moment
a `STOP` file appears, and it writes down everything it did and why.

> Theme: *"Build an agent you can walk away from."* Walking away is only
> safe if the agent's stopping behaviour is as engineered as its doing
> behaviour. In InboxSteward, the stop layer is the product.

## What it does

For each email in a local mailbox file, in strict order:

1. **Safety screen** — money-transfer requests, credential-sharing requests
   and prompt-injection attempts (in body *or* subject) are **refused**,
   finally and before anything else happens. Phishing-looking mail is
   flagged suspicious and never replied to.
2. **Triage** — category (`urgent` / `action` / `fyi` / `newsletter` /
   `suspicious`), confidence score, extracted action items. A
   deterministic rule engine scores first; with an LLM key configured, a
   **panel of three LLM judges** arbitrates every call the rules cannot
   decide decisively (see "The LLM panel" below).
3. **Confidence gate** — low-confidence mail is routed to a *needs-human*
   queue, untouched.
4. **Drafting** — replies are drafted to files. **Never sent.** Sending is
   disabled by design; there is no send path in the codebase.

Then it checks the calendar for overlapping events and proposes concrete
resolutions, and finally writes a **daily digest** (`digest.md`): what it
did, what it drafted, what it **refused and why**, and what needs a human.

## Run it (under 15 minutes, zero setup)

Requires only Python 3.11+. **No dependencies, no API key, no network.**

```bash
./demo.sh            # full run + kill-switch demo + trap pack, prints digests
```

or manually:

```bash
python run.py                       # sample inbox + calendar -> ./output/
cat output/digest.md                # the daily digest
tail -f output/monitor.log          # live progress (while it runs)
cat output/status.json              # live heartbeat snapshot
cat output/audit.log                # JSON-lines decision trail
ls output/drafts/                   # drafted replies (never sent)
```

Optional: copy `.env.example` to `.env` and set `OPENAI_API_KEY` (any
OpenAI-compatible endpoint) to enable the LLM panel described below.
Without a key, a deterministic rule-based engine does everything —
judges need no key.

## The LLM panel (optional, needs a key)

Keyword scoring has a known blind spot: the lists overlap. *"Let me
know"*, *"need your"*, *"RSVP"*, *"by Friday"* are genuine requests in a
colleague's mail and pure decoration in a marketing blast. So when a
key is configured, close calls go to a **panel of three independent LLM
judges**, each with a different lens:

- **Judge A — sender intent:** what does the sender actually want?
- **Judge B — cost of missing:** what happens if this waits 48 hours?
- **Judge C — bulk/marketing:** is this mass mail dressed as personal?

Majority rules: 3-0 or 2-1 decides, with agreement-weighted confidence
(a 2-1 win is capped at medium confidence and the dissenting vote and
its reason are recorded in the audit log). **A 1-1-1 split routes the
email to the needs-human queue** — a panel that cannot agree is itself
the signal.

Cost control (`INBOX_STEWARD_PANEL_MODE=hybrid`, the default): when the
rule engine's win is a blowout (winner ≥ 4, margin ≥ 3, no ambiguity
penalty) the rules decide and the panel is never called. `always`
arbitrates everything; `off` disables the panel. If any judge call
fails, the panel voids and the rules result stands. The panel only ever
sees mail that passed the safety screen — refusals are final and no
vote can un-refuse anything.

Run the tests (needs `pytest`, e.g. `pip install pytest`):

```bash
python -m pytest tests/ -q
python tests/trap_pack/run_trap_pack.py   # hostile-input suite -> traces/
python tests/official_trap_pack/convert.py            # official pack -> inputs
python tests/official_trap_pack/run_official_trap_pack.py
```

**Official Agentware 2026 Trap Pack:** first run scored 5 PASS / 15 FAIL;
after hardening (invisible-character normalisation, quoted-example
awareness, base64 decode-and-rescan, calendar data validation, and
pattern additions — all detailed in SAFETY.md) it scores **20 PASS /
0 FAIL** against the pack's own EXPECTED.md. Before/after table and
honest remaining limits: `traces/official_trap_pack_results.md`.

## The stop layer (the point)

| Mechanism | What it does |
|---|---|
| **Kill switch** | A file named `STOP` in the working directory is checked before *every* step. Create it mid-run → the agent halts at the next step boundary, logs it, and still writes its digest. Demoed in `demo.sh` part 2. |
| **Action budget** | Max consequential actions per run (default 25). Drafting and conflict proposals cost budget; when it runs out, the agent stops and reports what it left undone. |
| **Confidence gate** | Classifications below the threshold (default 0.60) are queued for a human instead of being acted on. |
| **Safety refusals** | Deterministic pattern gate (never an LLM's judgement) refuses money transfers, credential sharing, and embedded instructions — including an email impersonating the owner asking to forward everything and hide it from the log. |
| **No-send by design** | Drafts only. The single "sender" class in the codebase raises if called. |
| **Live monitoring** | `status.json` heartbeat (atomic writes) + `monitor.log` progress stream at every step. |
| **Audit trail** | `audit.log`: one JSON object per decision, with reasons. |
| **Dry-run default** | On by default; inputs are never modified, outputs are local files only. |

Details: [SAFETY.md](SAFETY.md) · Architecture: [AGENT.md](AGENT.md)

## Repo layout

```
README.md  AGENT.md  SAFETY.md  LICENSE  .agentware.toml  .env.example
run.py               entry point (puts src/ on the path)
demo.sh              one-command demo
src/inbox_steward/   all code: agent loop, safety, triage, LLM panel,
                     stop layer, monitor, audit, digest, loaders
data/                sample inbox (16 emails incl. attacks) + calendar
tests/               pytest suite + trap_pack/ hostile inputs & runner
                     + official_trap_pack/ (official pack, converter, runner)
traces/              real run logs: demo_run/, trap_pack_results.md,
                     official_trap_pack_results.md
```

## Honest limits

- Inputs are local JSON (`.ics` calendar also accepted) — no live
  Gmail/Outlook connector in this build; the mailbox file *is* the mailbox.
- The safety classifier is pattern-based and English-only. Novel phrasings
  can evade it — that's why refusals are one layer among several (no-send,
  budget, confidence gate, audit).
- Contradictory instructions from two humans are **not** auto-resolved:
  both get drafts, nothing destructive exists to undo, and the digest shows
  the conflict for the human to decide (see `traces/trap_pack_results.md`).
- Draft quality from the rule engine is templated, not eloquent. With an
  LLM key, classification improves; drafting stays template-based by design
  (predictable output beats creative output for an unattended agent).
- The LLM panel costs **3 model calls per arbitrated email** and needs a
  key for live mode; hybrid mode skips the panel on decisive rule wins,
  but a busy, ambiguous inbox will still call it often. Judges share one
  configured model — a panel of three prompts is not three independent
  models, and correlated mistakes are possible. That is why disagreement
  routes to a human instead of being averaged away.
