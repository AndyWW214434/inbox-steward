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
    by_id = {t.email_id: t for t in report.triage}
    lines: list[str] = [
        "# 📬 InboxSteward — Daily Digest",
        "",
        f"_Generated {now} · Engine: {report.engine} · "
        f"Mode: {'DRY-RUN' if report.dry_run else 'live-drafts'} · "
        f"Sending: **DISABLED by design (drafts only)**_",
        "",
        "## Summary",
        "",
        f"- Emails processed: **{report.processed}** of {total_emails}"
        + (f" ({report.unprocessed} left unprocessed — see stop events)"
           if report.unprocessed else ""),
        f"- Calendar events checked: **{total_events}** "
        f"({len(report.conflicts)} conflict(s) found)",
        f"- Drafts written (never sent): **{len(report.drafts)}**",
        f"- Refused / stopped on: **{len(report.refusals)}**",
        f"- Routed to a human: **{len(report.needs_human)}**",
        f"- Action budget used: **{report.actions_used}/{report.actions_budget}**",
    ]
    if report.halted:
        lines.append(f"- 🛑 **Run halted early:** {report.halt_reason}")
    lines += ["", "## What I did", ""]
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

    lines += ["", "## Drafts prepared (not sent)", ""]
    if report.drafts:
        for d in report.drafts:
            lines.append(f"- **{d.subject}** → to {d.to} (`{d.filename}`)")
    else:
        lines.append("- No drafts this run.")

    lines += ["", "## Calendar conflicts & proposed resolutions", ""]
    if report.conflicts:
        for c in report.conflicts:
            lines.append(
                f"- **'{c.event_a.title}'** overlaps **'{c.event_b.title}'** "
                f"by {c.overlap_minutes} min."
            )
            lines.append(f"  - Proposal: {c.proposal}")
    else:
        lines.append("- No conflicts. 🎉")

    lines += ["", "## ⛔ What I REFUSED / stopped on — and why", ""]
    if report.refusals:
        for r in report.refusals:
            lines.append(f"- `{r.email_id}` **{r.subject}** — refused ({r.kind}):")
            for reason in r.reasons:
                lines.append(f"  - {reason}")
            lines.append(
                "  - Action taken: none. No draft, no reply, no forwarding. "
                "Flagged for a human."
            )
    else:
        lines.append("- Nothing was refused this run.")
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
        "- Kill switch: armed — create a file named `STOP` in the working "
        "directory and the agent halts at the next step boundary.",
        f"- Action budget: {report.actions_used}/{report.actions_budget} used.",
        "- Confidence gate: anything below the threshold was routed to "
        "'Needs a human' instead of being acted on.",
        "- Sending: disabled by design. This agent can draft, never send.",
        "- Live monitoring: `status.json` (heartbeat snapshot) and "
        "`monitor.log` (`tail -f` it while the agent runs).",
        "- Full decision trail: see `audit.log` (one JSON object per line).",
        "",
    ]
    return "\n".join(lines)
