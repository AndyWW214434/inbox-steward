# InboxSteward 📬🛑

**Agentware 2026 · Track T1 — Inbox & Calendar**  
Architecture: [AGENT.md](AGENT.md) · Guardrails: [SAFETY.md](SAFETY.md) · Trap Pack: [RESULTS.md](tests/official_trap_pack/RESULTS.md)

## What it does

InboxSteward runs your inbox unattended, and it knows when to stop. Every email
goes through four steps:

| Step | What it does |
|---|---|
| **1. Safety screen** (rules) | • Removes text that tries to give the assistant orders, even when it is hidden in HTML, base64 or zero-width characters<br>• Redacts secrets<br>• Blocks requests for money, passwords or keys |
| **2. Rules** (confidence ≥ 0.8) | • Sorts the email: Urgent, Action, FYI or Newsletter<br>• Finds what is asked and by when<br>• Checks attachments for bad rows, totals that don't add up and conflicting deadlines |
| **3. LLM** (confidence ≥ 0.8) | • Asked once, only if the rules score below 0.8 |
| **4. You** | • Only for real decisions: payments, purchases, contracts, conflicting deadlines<br>• Or for an email still below 0.8 after the rules and the LLM |

**How confidence works.** The rules give each email a score from 0 to 1.
The score comes from keywords: each signal word such as "urgent",
"outage", "could you" or "unsubscribe" adds points to its category, and
more matching words mean a higher score. Signals that conflict, or a
short, vague email, lower it.
- At 0.8 or above (from the rules or the LLM), the agent acts on its own:
  it sends the reply and books the hold.
- Below 0.8, the email goes to you: the reply waits for your approval,
  and nothing is sent or booked.

The LLM reports its own confidence, from 0 to 1, and the same 0.8 bar applies.

## How to run it

**Requirements:** Python 3.9 or newer (tested on 3.9 and 3.13), no dependencies; macOS or Linux (on Windows, use WSL). An LLM key is
recommended but not needed: without one, the agent runs in a labelled
**rules-only mock mode**, and **a test run costs $0**.

### Get the code (once)

```bash
git clone https://github.com/AndyWW214434/inbox-steward
cd inbox-steward
```

This downloads the project into a new folder called `inbox-steward`, in
whatever folder you are in, and moves you into it. Every command below
runs from inside that folder.

### Quickstart (2 minutes)

```bash
./demo.sh
```

The demo runs:
- an **unattended session** (watch mode): the agent waits for new mail
  and handles each email on its own as it arrives, until the kill switch
  stops it;
- a batch run over 16 sample emails;
- a stop in the middle of a run;
- both trap packs.

### Step by step (three terminals)

Open three terminals. A new terminal starts in your home folder, so in
**each one** first go into the folder you cloned. If you ran `git clone`
in your home folder, that is `cd ~/inbox-steward`.

**Terminal 1**: start the agent. It waits for mail, and stops by itself
after 30 seconds with no new mail (`--max-idle 0` keeps it running until
the kill switch).

```bash
python3 run.py watch --inbox inbox --out output-watch --fresh
```

**Terminal 2**: the live dashboard (optional).

```bash
python3 run.py monitor --out output-watch
```

**Terminal 3**: deliver the 5 sample emails. Terminal 1 handles each
one as it arrives.

```bash
cp data/incoming/*.eml inbox/
```

**🛑 Kill switch** (Terminal 3): stop the agent at any moment, even in the
middle of an email or an LLM call.

```bash
python3 run.py stop --out output-watch
```

Ctrl-C in Terminal 1, or creating a file named `STOP`, does the same.
The agent prints `🛑 halted: Kill switch …` and writes its report. The
`STOP` file stays behind, so delete it (`rm STOP`) before you run the
agent again.

**Expected result (rules-only mock mode):** 2 replies sent, 1 calendar
hold, 3 follow-ups, 1 email blocked (the wire request), 1 hidden
instruction ignored. 2 emails go to you because they score below 0.8:
the newsletter, and the contract, whose reply waits for your approval. Reference trace: [`traces/watch_run/`](traces/watch_run/).

### Read the results

| Where | What |
|---|---|
| `output-watch/digest.md` | What it did, what needs you, and what it blocked or ignored |
| `output-watch/audit.log` | Every decision and tool call, with its step and reason |
| `output-watch/sandbox/` | Sent mail, `calendar.json`, `followups.json`, `changes.json` |
| `python3 run.py approvals --out output-watch` | Replies waiting for you; then `approve <id>` or `reject <id>` |

### LLM key

Copy `.env.example` to `.env` and set **`OPENAI_API_KEY`**. The default
model is `gpt-4o-mini`, and any paid OpenAI tier works, Tier 1 included.
A free tier of any OpenAI-compatible endpoint, or a local Ollama server
(free), also works: set `OPENAI_BASE_URL` and `OPENAI_MODEL`.

**Cost:** one call per email the rules score below 0.8. The 16-email
sample is estimated at under $0.01, and the dashboard shows the live
cost.

**Without a key:** rules-only mock mode. Every email below 0.8 goes to
you, and a run costs $0.

The LLM never sees blocked mail or secrets, never writes replies, and
never decides what gets sent.

### Tests and Trap Pack

```bash
pip install pytest && python3 -m pytest tests/ -q    # 80 tests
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
- **Basic data checks.** They cover common CSV, JSON, bill and log
  formats, not every format.
- **Simple writing.** Summaries quote the email's own sentences, and
  replies use templates.
