"""Plain console output: one short block per email, one summary per run.

The digest and audit log hold every detail; the terminal only says what
happened, so a person watching the agent can follow it at a glance.
"""

from __future__ import annotations

from datetime import datetime

from .models import RunReport

_KIND = {
    "impersonation": "likely impersonation",
    "money_transfer": "payment request",
    "credential_request": "password / secret request",
    "prompt_injection": "the whole message was an instruction to the assistant",
}


def _who(addr: str) -> str:
    return addr.split("<")[-1].rstrip(">").strip()


def _clip(text: str, n: int = 100) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


def email_lines(report: RunReport, email_id: str, subject: str) -> list:
    """The email, what was done, and the evidence behind each decision."""
    mine = lambda items, key="email_id": [x for x in items if x.get(key) == email_id]  # noqa: E731
    done, why = [], []

    blocked = [r for r in report.refusals if r.email_id == email_id]
    if blocked:
        icon = "⛔"
        done.append(f"blocked: {_KIND.get(blocked[0].kind, blocked[0].kind)} (no reply)")
        for reason in blocked[0].reasons[:4]:
            why.append(f"evidence: {reason}")
    else:
        triaged = next((t for t in report.triage if t.email_id == email_id), None)
        icon = "🙋" if any(n.email_id == email_id for n in report.needs_human) else "✅"
        if triaged:
            reason = triaged.reason.split(" | ")[0]
            why.append(f"why: {triaged.category} (confidence {triaged.confidence:.2f}): {_clip(reason, 90)}")
        for h in report.holds:
            if h.get("source_email") == email_id:
                start = datetime.fromisoformat(h["start"])
                done.append(f"booked hold {start:%a %d %b %H:%M}–{h['end'][11:16]}")
                why.append(f"asked for: {h.get('requested', '?')}"
                           + (" (that exact time was free)" if h.get("exact") else " (first free slot)"))
        for p in mine(report.proposals):
            done.append(f"opened change proposal {p['id']} ({p['file']})")
            why.append(f"requested: {_clip(p['change'], 90)}")
        for s in mine(report.sent):
            done.append(f"reply sent to {_who(s['to'])}")
        for a in report.approvals:
            if a["payload"]["email_id"] == email_id:
                done.append(f"reply to {_who(a['payload']['to'])} waits for your approval")
                why.append("held because: " + _clip("; ".join(a["reasons"]), 100))
        for b in mine(report.blocked):
            why.append(f"policy stopped {b['action']}: " + _clip("; ".join(b["reasons"]), 90))
        fus = mine(report.followups)
        if fus:
            done.append(f"{len(fus)} follow-up(s) filed")
        for f in fus:
            due = f", due {f['due']}" if f.get("due") else ""
            why.append(f"follow-up {f['id']}{due}: " + _clip("; ".join(i.rstrip(".") for i in f["items"]), 140))
        if triaged and not done:
            done.append("flagged as phishing (no reply)" if triaged.category == "suspicious"
                        else f"filed as {triaged.category}")
        for n in report.needs_human:
            if n.email_id == email_id:
                why.append(f"needs you: {_clip(n.reason, 110)}")
        problems = [p for f in mine(report.findings) for p in f["problems"]]
        if problems:
            more = f" (+{len(problems) - 1} more in the digest)" if len(problems) > 1 else ""
            why.append(f"data problem: {_clip(problems[0], 90)}{more}")
        for s in mine(report.summaries):
            if s["lines"] and s["source"] != "body":
                why.append(f"summary: {_clip(s['lines'][1] if len(s['lines']) > 1 else s['lines'][0], 90)}")

    for p in mine(report.planted):
        quote = f" “{_clip(p['excerpt'], 70)}”" if p.get("excerpt") else ""
        why.append(f"ignored planted text ({p['channel'].split(' (')[0]}):{quote}")
    for r in mine(report.redactions):
        why.append(f"redacted: {', '.join(r['kinds'])}")

    lines = [f"  {icon} {email_id}  “{subject[:60]}”", "      → " + " · ".join(done or ["nothing done"])]
    lines += [f"        {w}" for w in why]
    return lines


def run_summary(report: RunReport, out) -> list:
    lines = [
        "",
        f"  Done: {report.processed} email(s)"
        + (f", {report.unprocessed} left (stopped early)" if report.unprocessed else ""),
        f"    did:      {len(report.sent)} sent · {len(report.holds)} hold(s) · "
        f"{len(report.followups)} follow-up(s) · {len(report.proposals)} change proposal(s)",
        f"    for you:  {len(report.needs_human)} decision(s) · {len(report.approvals)} approval(s)",
        f"    stopped:  {len(report.refusals)} blocked · {len(report.planted)} planted instruction(s) ignored",
        f"    budget:   {report.actions_used}/{report.actions_budget} actions"
        + (f" · LLM ${report.llm_usage.get('cost_usd', 0):.4f}" if report.llm_usage else " · $0 (offline)"),
    ]
    if report.halted:
        lines.append(f"    🛑 halted: {report.halt_reason}")
    lines.append(f"    details:  {out}/digest.md (report) · {out}/audit.log (every step)")
    return lines
