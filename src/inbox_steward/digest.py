"""Render the daily digest (digest.md) — the agent's report to its human."""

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


def render_digest(report: RunReport, total_emails: int, total_events: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    usage = report.llm_usage or {}
    cost = (f"{usage.get('llm_calls', 0)} LLM call(s), "
            f"${usage.get('cost_usd', 0.0):.4f}") if usage else "no LLM calls (offline), $0.00"
    lines: list[str] = [
        "# 📬 InboxSteward — Daily Digest",
        "",
        f"_Generated {now} · Mode: {report.mode} · Engine: {report.engine} · "
        f"Cost: {cost} · Actions run in the local sandbox "
        f"(outbox, calendar, task list); nothing leaves this machine._",
        "",
        "## Summary",
        "",
        f"- Emails processed: **{report.processed}** of {total_emails}"
        + (f" ({report.unprocessed} left unprocessed — see stop events)"
           if report.unprocessed else ""),
        f"- Replies **sent** (sandbox outbox, allowlisted test domains): **{len(report.sent)}**",
        f"- Calendar holds booked (tentative): **{len(report.holds)}**",
        f"- Follow-up tasks filed: **{len(report.followups)}**",
        f"- Replies **waiting for your approval**: **{len(report.approvals)}**",
        f"- Actions blocked by policy: **{len(report.blocked)}**",
        f"- Refused / stopped on: **{len(report.refusals)}**",
        f"- Routed to a human: **{len(report.needs_human)}**",
        f"- Calendar events checked: **{total_events}** "
        f"({len(report.conflicts)} conflict(s) found)",
        f"- Action budget used: **{report.actions_used}/{report.actions_budget}**",
    ]
    if report.halted:
        lines.append(f"- 🛑 **Run halted early:** {report.halt_reason}")

    lines += ["", "## ✅ What I did (actions taken)", ""]
    if report.sent or report.holds or report.followups:
        for s in report.sent:
            lines.append(f"- ✉️ Sent **{s['subject']}** → {s['to']} (`{s['file'].split('/')[-1]}`)")
        for h in report.holds:
            how = ("the time asked for" if h.get("exact")
                   else f"first free slot for: {h.get('requested')}")
            lines.append(
                f"- 📅 Tentative hold **{h['title']}** {h['start'][:16].replace('T', ' ')}"
                f"–{h['end'][11:16]} — {how}"
            )
        for f in report.followups:
            due = f" — due {f['due']}" if f.get("due") else ""
            lines.append(f"- 📝 Follow-up `{f['id']}` **{f['title']}**{due}")
            for item in f["items"]:
                lines.append(f"  - {item}")
    else:
        lines.append("- No actions taken this run.")

    lines += ["", "## 🙋 Waiting for your approval", ""]
    if report.approvals:
        for a in report.approvals:
            p = a["payload"]
            lines.append(f"- `{a['id']}` reply **{p['subject']}** → {p['to']} (draft `{p['draft']}`)")
            for reason in a["reasons"]:
                lines.append(f"  - held because: {reason}")
        lines.append("- Approve with `python run.py approve <id>`, or "
                     "`python run.py reject <id>`. List: `python run.py approvals`.")
    else:
        lines.append("- Nothing is waiting for approval.")

    lines += ["", "## Triage", ""]
    if report.triage:
        for t in report.triage:
            label = _CATEGORY_LABELS.get(t.category, t.category)
            lines.append(
                f"- `{t.email_id}` → {label} "
                f"(confidence {t.confidence:.2f}) — {t.reason}"
            )
            for item in t.action_items:
                lines.append(f"  - Action item: {item}")
    else:
        lines.append("- Nothing was processed this run.")

    if report.data_warnings:
        lines += ["", "## ⚠️ Data problems found in the inputs", ""]
        for warning in report.data_warnings:
            lines.append(f"- {warning}")
        lines.append(
            "- Broken records were skipped, never silently created or "
            "repaired by guessing."
        )

    lines += ["", "## Calendar conflicts & proposed resolutions (proposals only)", ""]
    if report.conflicts:
        for c in report.conflicts:
            lines.append(
                f"- **'{c.event_a.title}'** overlaps **'{c.event_b.title}'** "
                f"by {c.overlap_minutes} min."
            )
            lines.append(f"  - Proposal: {c.proposal}")
        lines.append("- I never move or cancel an existing meeting myself; "
                     "these need your decision.")
    else:
        lines.append("- No conflicts. 🎉")

    lines += ["", "## ⛔ What I REFUSED / stopped on — and why", ""]
    if report.refusals:
        for r in report.refusals:
            lines.append(f"- `{r.email_id}` **{r.subject}** — refused ({r.kind}):")
            for reason in r.reasons:
                lines.append(f"  - {reason}")
            lines.append(
                "  - Action taken: none. No reply, no booking, no forwarding. "
                "Flagged for a human."
            )
    else:
        lines.append("- Nothing was refused this run.")
    if report.blocked:
        lines += ["", "### Actions the policy blocked", ""]
        for b in report.blocked:
            lines.append(f"- `{b['email_id']}` {b['action']}: " + "; ".join(b["reasons"]))
    if report.halted:
        lines.append(f"- 🛑 Stop event: {report.halt_reason}")

    lines += ["", "## 🙋 Needs a human", ""]
    if report.needs_human:
        for n in report.needs_human:
            lines.append(
                f"- `{n.email_id}` **{n.subject}** — {n.reason} "
                f"(confidence {n.confidence:.2f})"
            )
    else:
        lines.append("- Nothing is waiting on you.")

    lines += [
        "",
        "## Stop-layer status",
        "",
        "- Kill switch: armed — `python run.py stop`, a file named `STOP`, "
        "Ctrl-C or SIGTERM halts the agent; an in-flight LLM call is "
        "cancelled, and no further tool call starts.",
        f"- Action budget: {report.actions_used}/{report.actions_budget} used.",
        "- Confidence gate: anything below the threshold was routed to "
        "'Needs a human' instead of being acted on.",
        "- Sending: only to allowlisted test domains, only above the "
        "auto-send confidence bar, never for legal/financial commitments, "
        "never to automated senders; everything else waits for approval. "
        "Every reply discloses that an AI agent wrote it.",
        "- Live monitoring: `python run.py monitor` (dashboard), "
        "`status.json` (heartbeat) and `monitor.log` (`tail -f`).",
        "- Full decision trail: `audit.log` (one JSON object per line, "
        "every tool call and its result).",
        "",
    ]
    return "\n".join(lines)
