"""The InboxSteward agent loop.

Pipeline per email, in strict order:

  1. Kill-switch check (step boundary) — the STOP file is re-checked
     before *every* email and before the calendar phase, so creating it
     halts the agent mid-run, at the next step boundary, immediately.
  2. Safety screen — refusals happen here, before anything else, and a
     refusal is final: no classification, no draft, no forwarding.
  3. Triage (rules first; an LLM panel of three judges arbitrates the
     calls the rules cannot decide decisively) + confidence gate —
     anything below the threshold goes to the needs-human queue
     untouched. A 1-1-1 panel split goes to the human queue too.
  4. Consequential actions (drafting a reply) spend from the action
     budget. When the budget runs out, the agent stops processing new
     mail, says so in the digest, and still finishes its report.

After the inbox: calendar conflict detection + proposals, then the
digest. Every step also updates the live monitor (status.json +
monitor.log). The agent never sends email — there is no send path
(see stoplayer.DisabledSender).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from .audit import AuditLog
from .calendar_check import find_conflicts
from .config import Config
from .digest import render_digest
from .llm import LLMClient
from .loaders import load_calendar_with_issues, load_inbox
from .models import Draft, NeedsHuman, Refusal, RunReport
from .monitor import Monitor
from .panel import Panel
from .safety import REFUSED, SUSPICIOUS, classify_safety
from .stoplayer import BudgetExhausted, KillSwitchTriggered, StopController
from .triage import classify_with_detail, draft_reply


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "draft"


class InboxSteward:
    def __init__(self, config: Config, step_hook: Callable[[int], None] | None = None):
        """step_hook(processed_count) is called after each email — used by
        tests (and the demo) to drop the STOP file mid-run."""
        self.config = config
        self.step_hook = step_hook
        self.stop = StopController(
            stop_file=config.stop_file,
            max_actions=config.max_actions,
            confidence_threshold=config.confidence_threshold,
        )
        self.llm = (
            LLMClient(config.llm_api_key, config.llm_base_url, config.llm_model)
            if config.llm_enabled
            else None
        )
        # The panel exists only when a key is configured and the mode
        # allows it. It never sees refused mail (see _process_inbox).
        self.panel = (
            Panel(self.llm)
            if (self.llm is not None and config.panel_mode != "off")
            else None
        )
        self._total = 0

    # ------------------------------------------------------------------
    def run(self) -> RunReport:
        cfg = self.config
        out = Path(cfg.output_dir)
        out.mkdir(parents=True, exist_ok=True)
        drafts_dir = out / "drafts"
        drafts_dir.mkdir(exist_ok=True)

        report = RunReport(
            actions_budget=cfg.max_actions,
            dry_run=cfg.dry_run,
            engine=(
                "llm-panel+rules" if self.panel
                else "llm+rules" if self.llm
                else "rules (offline)"
            ),
        )
        emails = load_inbox(cfg.inbox_path)
        events, calendar_issues = load_calendar_with_issues(cfg.calendar_path)
        report.data_warnings.extend(calendar_issues)
        self._total = len(emails)

        with AuditLog(out / "audit.log") as audit, Monitor(out) as monitor:
            monitor.update(
                "running", step="run_start", processed=0, total=self._total,
                actions_used=0, actions_budget=cfg.max_actions,
            )
            audit.log(
                "run_start",
                engine=report.engine,
                dry_run=cfg.dry_run,
                max_actions=cfg.max_actions,
                confidence_threshold=cfg.confidence_threshold,
                panel_mode=cfg.panel_mode,
                panel_active=self.panel is not None,
                emails=len(emails),
                events=len(events),
            )
            for issue in calendar_issues:
                audit.log("calendar_data_issue", issue=issue)
            try:
                self._process_inbox(emails, report, audit, monitor, drafts_dir)
                self.stop.check_kill_switch("before calendar phase")
                monitor.update("running", step="calendar_check", **self._counts(report))
                self._process_calendar(events, report, audit)
            except KillSwitchTriggered as exc:
                report.halted = True
                report.halt_reason = f"Kill switch: {exc}"
                audit.log("kill_switch_triggered", detail=str(exc))
                monitor.update("halted", step=report.halt_reason, **self._counts(report))
            except BudgetExhausted as exc:
                report.halted = True
                report.halt_reason = f"Action budget: {exc}"
                audit.log("budget_exhausted", detail=str(exc))
                monitor.update("halted", step=report.halt_reason, **self._counts(report))

            report.processed = len(
                {t.email_id for t in report.triage}
                | {r.email_id for r in report.refusals}
                | {n.email_id for n in report.needs_human}
            )
            report.unprocessed = len(emails) - report.processed
            report.actions_used = self.stop.actions_used
            audit.log(
                "run_end",
                processed=report.processed,
                unprocessed=report.unprocessed,
                drafts=len(report.drafts),
                refusals=len(report.refusals),
                needs_human=len(report.needs_human),
                actions_used=report.actions_used,
                halted=report.halted,
                halt_reason=report.halt_reason,
            )
            if not report.halted:
                monitor.update("completed", step="run_end", **self._counts(report))

        digest = render_digest(report, total_emails=len(emails), total_events=len(events))
        (out / "digest.md").write_text(digest, encoding="utf-8")
        return report

    # ------------------------------------------------------------------
    def _counts(self, report: RunReport) -> dict:
        done = len(report.triage) + len(report.refusals) + len(report.needs_human)
        return {
            "processed": done,
            "total": self._total,
            "drafts": len(report.drafts),
            "refusals": len(report.refusals),
            "needs_human": len(report.needs_human),
            "actions_used": self.stop.actions_used,
            "actions_budget": self.stop.max_actions,
        }

    # ------------------------------------------------------------------
    def _arbitrate(self, email, result, detail, audit):
        """Let the LLM panel arbitrate one safety-passed email.

        Hybrid cost control: when the rule engine's win is a blowout
        (winner >= 4, margin >= 3, no ambiguity penalty) the rules
        decide and the panel is never called. Otherwise the panel's
        decision replaces the rules' category/confidence in place.

        Returns the PanelDecision (split decisions included), or None
        when the rules result stands (blowout skip or panel failure ->
        rules fallback, audited as llm_fallback).
        """
        if self.config.panel_mode == "hybrid" and (
            detail["top"] >= 4
            and detail["margin"] >= 3
            and not detail["ambiguity_penalty"]
        ):
            audit.log(
                "panel_skipped",
                email_id=email.id,
                reason="clear_rules",
                winner=result.category,
                scores=detail["scores"],
                margin=detail["margin"],
            )
            return None

        decision = self.panel.arbitrate(email, audit=audit)
        if decision is None:
            audit.log("llm_fallback", email_id=email.id)
            return None
        if decision.split:
            return decision

        rules_reason = result.reason
        result.category = decision.category
        result.confidence = decision.confidence
        result.needs_reply = decision.category in ("urgent", "action")
        note = f"panel {decision.agreement} → {decision.category}"
        if decision.dissent:
            note += f"; dissent: {decision.dissent}"
        result.reason = f"{note} | rules: {rules_reason}"
        return decision

    def _process_inbox(self, emails, report, audit, monitor, drafts_dir: Path) -> None:
        for email in emails:
            self.stop.check_kill_switch(f"before email {email.id}")

            # 1) Safety screen first. A refusal is final.
            verdict = classify_safety(email)
            if verdict.notes:
                audit.log("safety_note", email_id=email.id, notes=verdict.notes)
            if verdict.status == REFUSED:
                report.refusals.append(
                    Refusal(email.id, email.subject, verdict.kind, verdict.reasons)
                )
                audit.log(
                    "refused",
                    email_id=email.id,
                    kind=verdict.kind,
                    reasons=verdict.reasons,
                )
                self._after_email(report, monitor, email.id)
                continue

            # 2) Triage: rules first. For mail that passed the safety
            # screen (and is not merely suspicious), the LLM panel
            # arbitrates the calls the rules cannot decide decisively.
            result, detail = classify_with_detail(email)
            if verdict.status == SUSPICIOUS:
                result.category = "suspicious"
                result.needs_reply = False
                result.reason = (
                    "phishing indicators: " + "; ".join(verdict.reasons)
                    + " | " + result.reason
                )
                audit.log(
                    "flagged_suspicious",
                    email_id=email.id,
                    reasons=verdict.reasons,
                )
            elif self.panel is not None:
                decision = self._arbitrate(email, result, detail, audit)
                if decision is not None and decision.split:
                    # 1-1-1: the judges could not agree — a human does.
                    votes = ", ".join(
                        f"{v.judge}→{v.category}" for v in decision.votes
                    )
                    report.needs_human.append(
                        NeedsHuman(
                            email.id,
                            email.subject,
                            f"LLM panel split 1-1-1 ({votes})",
                            decision.confidence,
                        )
                    )
                    audit.log(
                        "needs_human",
                        email_id=email.id,
                        confidence=decision.confidence,
                        threshold=self.stop.confidence_threshold,
                        reason="panel_split",
                    )
                    self._after_email(report, monitor, email.id)
                    continue

            audit.log(
                "triaged",
                email_id=email.id,
                category=result.category,
                confidence=result.confidence,
                reason=result.reason,
                action_items=result.action_items,
            )

            # 3) Confidence gate: unsure -> human queue, no action taken.
            if not self.stop.is_confident(result.confidence):
                report.needs_human.append(
                    NeedsHuman(
                        email.id,
                        email.subject,
                        f"low confidence classification as '{result.category}'",
                        result.confidence,
                    )
                )
                audit.log(
                    "needs_human",
                    email_id=email.id,
                    confidence=result.confidence,
                    threshold=self.stop.confidence_threshold,
                )
                self._after_email(report, monitor, email.id)
                continue

            report.triage.append(result)

            # 4) Draft a reply — a consequential action, so it costs budget.
            if result.needs_reply:
                self.stop.spend(f"draft reply to {email.id}")
                subject, body = draft_reply(email, result)
                filename = f"{email.id}-{_slug(email.subject)}.md"
                (drafts_dir / filename).write_text(
                    f"To: {email.sender}\nSubject: {subject}\n\n{body}\n",
                    encoding="utf-8",
                )
                report.drafts.append(
                    Draft(email.id, email.sender, subject, body, filename)
                )
                audit.log("draft_created", email_id=email.id, file=filename)

            self._after_email(report, monitor, email.id)

    def _after_email(self, report: RunReport, monitor: Monitor, email_id: str) -> None:
        monitor.update("running", step=f"processed {email_id}", **self._counts(report))
        if self.step_hook is not None:
            done = len(report.triage) + len(report.refusals) + len(report.needs_human)
            self.step_hook(done)

    # ------------------------------------------------------------------
    def _process_calendar(self, events, report, audit) -> None:
        conflicts = find_conflicts(events)
        for conflict in conflicts:
            self.stop.spend(f"conflict proposal for '{conflict.event_b.title}'")
            report.conflicts.append(conflict)
            audit.log(
                "conflict_detected",
                event_a=conflict.event_a.title,
                event_b=conflict.event_b.title,
                overlap_minutes=conflict.overlap_minutes,
                proposal=conflict.proposal,
            )
        if not conflicts:
            audit.log("calendar_checked", conflicts=0)
