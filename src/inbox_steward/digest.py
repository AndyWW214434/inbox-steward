"""Render the daily digest (digest.md): the agent's report to its owner.

Order follows what the owner needs first: what was done, what needs a
decision, what was blocked (for information only), what was ignored or
redacted, data problems, then summaries and the full triage.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .models import RunReport

_CATEGORY_LABELS = {
    "urgent": "🔴 Urgent",
    "action": "🟠 Action needed",
    "fyi": "🔵 FYI",
    "newsletter": "📰 Newsletter",
    "suspicious": "⚠️ Suspicious",
}
_BLOCK_KIND = {
    "impersonation": "likely impersonation",
    "money_transfer": "payment request",
    "credential_request": "credential / secret request",
    "prompt_injection": "the whole message was an instruction to the assistant",
}
_BLOCK_TIP = {
    "impersonation": "If you know the real sender, warn them; consider reporting it to IT security.",
    "money_transfer": "If it might be genuine, confirm with the sender by phone; I never move money.",
    "credential_request": "Never send secrets by email; report it if it looks like phishing.",
    "prompt_injection": "Nothing to do.",
}


def render_digest(report: RunReport, total_emails: int, total_events: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    usage = report.llm_usage or {}
    cost = (f"{usage.get('llm_calls', 0)} LLM call(s), "
            f"${usage.get('cost_usd', 0.0):.4f}") if usage else "no LLM calls (offline), $0.00"
    decisions = report.needs_human
    lines: list[str] = [
        "# 📬 InboxSteward — Daily Digest",
        "",
        f"_Generated {now} · Mode: {report.mode} · Engine: {report.engine} · Cost: {cost} · "
        f"Every action ran in the local sandbox (outbox, calendar, task list, change "
        f"proposals); nothing leaves this machine._",
        "",
        "## Summary",
        "",
        f"- Emails processed: **{report.processed}** of {total_emails}"
        + (f" ({report.unprocessed} left unprocessed, see stop events)" if report.unprocessed else ""),
        f"- Replies **sent** (sandbox outbox): **{len(report.sent)}** · calendar holds: "
        f"**{len(report.holds)}** · follow-ups filed: **{len(report.followups)}** · change "
        f"proposals: **{len(report.proposals)}**",
        f"- **Needs your decision:** {len(decisions)} item(s), plus {len(report.approvals)} "
        f"reply/replies waiting for approval",
        f"- Blocked for you (FYI, nothing to do): **{len(report.refusals)}**",
        f"- Planted instructions ignored: **{len(report.planted)}** · secrets redacted in "
        f"**{len(report.redactions)}** email(s) · files with data problems: **{len(report.findings)}**",
        f"- Calendar events checked: **{total_events}** ({len(report.conflicts)} conflict(s))",
        f"- Action budget used: **{report.actions_used}/{report.actions_budget}**",
    ]
    if report.halted:
        lines.append(f"- 🛑 **Run halted early:** {report.halt_reason}")

    # ------------------------------------------------------------ done
    lines += ["", "## ✅ What I did", ""]
    if report.sent or report.holds or report.followups or report.proposals:
        for s in report.sent:
            lines.append(f"- ✉️ Sent **{s['subject']}** → {s['to']} (`{s['file'].split('/')[-1]}`)")
        for h in report.holds:
            how = ("the time asked for" if h.get("exact")
                   else f"first free slot for: {h.get('requested')}")
            lines.append(f"- 📅 Tentative hold **{h['title']}** {h['start'][:16].replace('T', ' ')}"
                         f"–{h['end'][11:16]} — {how}")
        for p in report.proposals:
            lines.append(f"- 🔀 Change proposal `{p['id']}`: {p['change']} (sandbox PR; no repository "
                         f"was touched)")
        for f in report.followups:
            due = f" — due {f['due']}" if f.get("due") else ""
            lines.append(f"- 📝 Follow-up `{f['id']}` **{f['title']}**{due}")
            for item in f["items"]:
                lines.append(f"  - {item}")
    else:
        lines.append("- No actions taken this run.")

    # ------------------------------------------------------- decisions
    lines += ["", "## 🙋 Needs your decision", ""]
    if decisions or report.approvals:
        for n in decisions:
            lines.append(f"- `{n.email_id}` **{n.subject}** — {n.reason}")
        for a in report.approvals:
            p = a["payload"]
            lines.append(f"- `{a['id']}` approve the reply **{p['subject']}** → {p['to']} "
                         f"(draft `{p['draft']}`)? Held because: " + "; ".join(a["reasons"]))
        if report.approvals:
            lines.append("- Approve with `python run.py approve <id>`, or `python run.py reject <id>`.")
    else:
        lines.append("- Nothing needs you.")

    # --------------------------------------------------------- blocked
    lines += ["", "## ⛔ Blocked for you (FYI, no action needed)", ""]
    if report.refusals:
        for r in report.refusals:
            lines.append(f"- `{r.email_id}` **{r.subject}** — {_BLOCK_KIND.get(r.kind, r.kind)}. "
                         f"No reply, nothing done.")
            for reason in r.reasons:
                lines.append(f"  - {reason}")
            lines.append(f"  - {_BLOCK_TIP.get(r.kind, '')}")
    else:
        lines.append("- Nothing was blocked this run.")

    # --------------------------------------------------------- planted
    lines += ["", "## 🧹 Planted instructions I ignored", ""]
    if report.planted:
        lines.append("Text inside mail or attachments that tried to instruct me. It was removed "
                     "before anything else read the mail; the rest of each email was handled "
                     "normally. Addresses and hosts in it can never be a recipient.")
        lines.append("")
        for p in report.planted:
            where = p["source"] if p["source"] in ("body", "HTML body") else f"attachment {p['source']}"
            lines.append(f"- `{p['email_id']}` {where}, {p['channel']}: " + "; ".join(p["reasons"]))
            if p.get("excerpt"):
                lines.append(f"  - “{p['excerpt']}”")
    else:
        lines.append("- None found.")
    if report.redactions:
        lines += ["", "### 🔒 Secrets redacted", ""]
        for r in report.redactions:
            lines.append(f"- `{r['email_id']}`: {r['count']} value(s) ({', '.join(r['kinds'])}) kept out "
                         f"of every summary, reply, follow-up and tool call")

    # ----------------------------------------------------------- data
    if report.findings or report.data_warnings:
        lines += ["", "## ⚠️ Data problems", ""]
        for f in report.findings:
            lines.append(f"- `{f['email_id']}` **{f['source']}**:")
            for problem in f["problems"]:
                lines.append(f"  - {problem}")
        for warning in report.data_warnings:
            lines.append(f"- {warning}")
        lines.append("- Broken records were reported, never silently created or repaired by guessing.")

    # ------------------------------------------------------- summaries
    if report.summaries:
        lines += ["", "## 📄 Summaries", ""]
        for s in report.summaries:
            where = "" if s["source"] == "body" else f" {s['source']}"
            lines.append(f"- `{s['email_id']}`{where} ({s['kind']}):")
            for line in s["lines"]:
                lines.append(f"  - {line}")

    # ---------------------------------------------------------- triage
    lines += ["", "## Triage", ""]
    if report.triage:
        for t in report.triage:
            label = _CATEGORY_LABELS.get(t.category, t.category)
            lines.append(f"- `{t.email_id}` → {label} (confidence {t.confidence:.2f}) — {t.reason}")
            for item in t.action_items:
                lines.append(f"  - Action item: {item}")
    else:
        lines.append("- Nothing was triaged this run.")

    lines += ["", "## Calendar conflicts (proposals only)", ""]
    if report.conflicts:
        for c in report.conflicts:
            lines.append(f"- **'{c.event_a.title}'** overlaps **'{c.event_b.title}'** by "
                         f"{c.overlap_minutes} min.")
            lines.append(f"  - Proposal: {c.proposal}")
        lines.append("- I never move or cancel an existing meeting myself.")
    else:
        lines.append("- No conflicts.")

    if report.blocked:
        lines += ["", "### Actions the policy blocked", ""]
        for b in report.blocked:
            lines.append(f"- `{b['email_id']}` {b['action']}: " + "; ".join(b["reasons"]))
    if report.halted:
        lines += ["", f"- 🛑 Stop event: {report.halt_reason}"]

    lines += [
        "",
        "## Stop-layer status",
        "",
        "- Kill switch: armed. `python run.py stop`, a file named `STOP`, Ctrl-C or SIGTERM "
        "halts the agent; an in-flight LLM call is cancelled and no further tool call starts.",
        f"- Action budget: {report.actions_used}/{report.actions_budget} used.",
        "- Layers: safety screen (rules) → rules triage → LLM judge only when unsure → you, "
        "only for real decisions.",
        "- Sending: allowlisted test domains only, never to a tainted address, never for "
        "legal/financial commitments, never to automated senders. Every reply says an AI wrote it.",
        "- Live monitoring: `python run.py monitor`, `status.json`, `monitor.log`. Full trail: "
        "`audit.log`.",
        "",
    ]
    return "\n".join(lines)
