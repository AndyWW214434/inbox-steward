"""The InboxSteward agent loop: four layers, then policy-gated actions.

Per email, in strict order (the kill switch is checked at every step
boundary, right before every tool call, and while an LLM call runs):

  0. Ingest (ingest.py): MIME parts, charsets, attachments, and the
     visible / hidden split of any HTML. Nothing is judged here.
  1. Safety screen (safety.py, deterministic): planted instructions are
     quarantined (removed from the working text, flagged, their
     addresses and hosts put on the taint list) and the rest of the mail
     carries on; secrets are redacted; a forbidden request from the
     sender (money, credentials, impersonation) is BLOCKED outright.
  2. Rules (analyze.py, triage.py): summaries, data checks and conflicts
     on the sanitised text; category and confidence.
  3. LLM judge (judge.py, optional): one call, only when the rules are
     unsure. At or above its bar (0.80) its category is used directly;
     it can add a safety flag but never release anything.
  4. Human: only for real decisions (payments, purchases, conflicting
     deadlines, broken data, unsure classifications). Blocked attacks
     are reported, not handed over.

Then act, in the sandbox, each step decided by policy.py and paid for
from the action budget: book a tentative hold, open a change proposal,
send (or queue) the reply, file follow-ups.

Two modes: ``run()`` processes a mailbox once; ``watch()`` is the
unattended trigger that handles each new .eml/.json as it lands, until
the kill switch, the budget, or an idle timeout stops it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .audit import AuditLog
from .calendar_check import find_conflicts
from .config import Config
from .instructions import find_conflict
from .console import email_lines
from .digest import render_digest
from .llm import LLMClient
from .loaders import MAIL_SUFFIXES, load_calendar_with_issues, load_inbox, load_mail_file
from .models import Draft, NeedsHuman, Refusal, RunReport
from .monitor import Monitor
from .analyze import analyze_attachment, summarize_text
from .judge import Judge, combine
from .models import Email
from .policy import ALLOW, BLOCK, NEEDS_APPROVAL, ActionPolicy, PolicyDecision, address_of
from .safety import BLOCKED, screen_email
from .sandbox import SandboxWorld, display_path
from .scheduling import _explicit_date, is_meeting_request, localise, parse_due, parse_request, plan_slot
from .stoplayer import BudgetExhausted, KillSwitchTriggered, StopController
from .triage import classify_with_detail, draft_reply


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "draft"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class InboxSteward:
    def __init__(self, config: Config, step_hook: Callable[[int], None] | None = None,
                 on_line: Callable[[str], None] | None = None):
        """step_hook(processed_count) is called after each email — used by
        tests (and the demo) to pull the kill switch mid-run."""
        self.config = config
        self.step_hook = step_hook
        self.on_line = on_line      # console printer (CLI only): one block per email
        self.stop = StopController(
            stop_file=config.stop_file,
            max_actions=config.max_actions,
            confidence_threshold=config.confidence_threshold,
        )
        self.policy = ActionPolicy(
            send_allowlist=config.send_allowlist,
            auto_send_confidence=config.auto_send_confidence,
            max_sends=config.max_sends,
        )
        self.audit: AuditLog | None = None
        self.monitor: Monitor | None = None
        self.world: SandboxWorld | None = None
        self.llm = (
            LLMClient(
                config.llm_api_key, config.llm_base_url, config.llm_model,
                timeout=config.llm_timeout, max_retries=config.llm_max_retries,
                price_in_per_mtok=config.llm_price_in_per_mtok,
                price_out_per_mtok=config.llm_price_out_per_mtok,
                stop=self.stop, on_event=self._llm_event,
            )
            if config.llm_enabled
            else None
        )
        # The LLM judge exists only when a key is configured and the mode
        # allows it. It never sees blocked mail, planted text or secrets.
        self.judge = (
            Judge(self.llm, bar=config.llm_confidence)
            if (self.llm is not None and config.llm_mode != "off")
            else None
        )
        self._taint: set = set()   # addresses / hosts that may never be a recipient
        self._total = 0
        self._done_ids: list = []
        self._peers: list = []      # emails checked for contradicting instructions

    # ------------------------------------------------------------------ run
    def run(self) -> RunReport:
        """One pass over a mailbox (JSON file, .eml, or folder of them)."""
        cfg = self.config
        out = Path(cfg.output_dir)
        report = self._new_report("run")
        emails = load_inbox(cfg.inbox_path)
        events, calendar_issues = load_calendar_with_issues(cfg.calendar_path)
        report.data_warnings.extend(calendar_issues)
        self._total = len(emails)
        self._peers = list(emails)

        with AuditLog(out / "audit.log") as audit, Monitor(out, mode="run") as monitor:
            self._open(audit, monitor, events, reset=True)
            self._log_start(report, emails=len(emails), events=len(events))
            for issue in calendar_issues:
                audit.log("calendar_data_issue", issue=issue)
            try:
                self._process_inbox(emails, report)
                self.stop.check_kill_switch("before calendar phase")
                monitor.update("running", step="calendar_check", **self._counts(report))
                self._calendar_pass(report, set())
            except (KillSwitchTriggered, BudgetExhausted) as exc:
                self._halt(report, exc)
            self._close(report, total=len(emails))

        self._write_digest(report, total_emails=len(emails), total_events=len(events))
        return report

    # ---------------------------------------------------------------- watch
    def watch(self, inbox_dir: Path, poll_seconds: float = 2.0,
              max_idle_seconds: float | None = None, fresh: bool = False) -> RunReport:
        """Unattended mode: handle every new mail file dropped into
        ``inbox_dir`` as it arrives. Stops on the kill switch (STOP file,
        Ctrl-C, SIGTERM, ``python run.py stop``), on budget exhaustion,
        or after ``max_idle_seconds`` with no new mail."""
        cfg = self.config
        out = Path(cfg.output_dir)
        out.mkdir(parents=True, exist_ok=True)
        inbox_dir = Path(inbox_dir)
        inbox_dir.mkdir(parents=True, exist_ok=True)
        state_path = out / "state.json"
        state = {} if fresh else self._read_state(state_path)
        seen: dict = state.get("files", {})
        done_ids: set = set(state.get("email_ids", []))
        known_conflicts: set = set(state.get("conflicts", []))

        report = self._new_report("watch")
        events, calendar_issues = load_calendar_with_issues(cfg.calendar_path)
        report.data_warnings.extend(calendar_issues)
        reset = fresh or not (out / "sandbox" / "calendar.json").exists()

        def save_state():
            tmp = state_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps({
                "files": seen, "email_ids": sorted(done_ids),
                "conflicts": sorted(known_conflicts),
            }, indent=2), encoding="utf-8")
            tmp.replace(state_path)

        with AuditLog(out / "audit.log") as audit, Monitor(out, mode="watch") as monitor:
            self._open(audit, monitor, events, reset=reset)
            self._log_start(report, inbox_dir=display_path(inbox_dir), poll_seconds=poll_seconds,
                            resumed=not reset, events=len(events))
            for issue in calendar_issues:
                audit.log("calendar_data_issue", issue=issue)
            try:
                self._calendar_pass(report, known_conflicts)
                save_state()
                idle_since = time.monotonic()
                monitor.update("watching", step=f"waiting for mail in {inbox_dir}",
                               **self._counts(report))
                while True:
                    self.stop.check_kill_switch("watch loop")
                    arrivals = [
                        p for p in sorted(inbox_dir.iterdir())
                        if p.is_file() and p.suffix.lower() in MAIL_SUFFIXES
                        and seen.get(p.name) != _sha(p)
                    ]
                    if not arrivals:
                        if max_idle_seconds is not None and \
                                time.monotonic() - idle_since >= max_idle_seconds:
                            audit.log("watch_idle_exit", idle_seconds=max_idle_seconds)
                            break
                        idle = time.monotonic() - idle_since
                        left = ("" if max_idle_seconds is None else
                                f"; stops by itself in {max(0, max_idle_seconds - idle):.0f}s "
                                f"if no new mail arrives")
                        monitor.heartbeat("watching", step=f"all mail handled, waiting for new mail "
                                          f"in {inbox_dir}{left}", **self._counts(report))
                        self.stop.sleep(poll_seconds, "while watching for mail")
                        continue

                    for path in arrivals:
                        self.stop.check_kill_switch(f"before {path.name}")
                        digest = _sha(path)
                        audit.log("mail_arrived", file=path.name, sha256_16=digest)
                        monitor.update("running", step=f"new mail: {path.name}",
                                       **self._counts(report))
                        try:
                            emails = load_mail_file(path)
                        except Exception as exc:  # broken file: report, never crash
                            warning = f"mail file {path.name} unreadable ({type(exc).__name__}: {exc}); skipped"
                            report.data_warnings.append(warning)
                            audit.log("mail_unreadable", file=path.name, detail=str(exc))
                            seen[path.name] = digest
                            save_state()
                            continue
                        fresh_emails = [e for e in emails if e.id not in done_ids]
                        self._peers.extend(fresh_emails)
                        self._total += len(fresh_emails)
                        self._done_ids = []
                        try:
                            self._process_inbox(fresh_emails, report)
                        finally:
                            done_ids.update(self._done_ids)
                            save_state()
                        seen[path.name] = digest
                        save_state()
                    self._calendar_pass(report, known_conflicts)
                    save_state()
                    self._write_digest(report, total_emails=self._total,
                                       total_events=len(self.world.calendar.events))
                    monitor.update("watching", step=f"waiting for mail in {inbox_dir}",
                                   **self._counts(report))
                    idle_since = time.monotonic()
            except (KillSwitchTriggered, BudgetExhausted) as exc:
                self._halt(report, exc)
            self._close(report, total=self._total)

        self._write_digest(report, total_emails=self._total,
                           total_events=len(self.world.calendar.events))
        return report

    # ------------------------------------------------------------- plumbing
    def _new_report(self, mode: str) -> RunReport:
        cfg = self.config
        return RunReport(
            actions_budget=cfg.max_actions,
            dry_run=cfg.dry_run,
            mode=mode,
            engine=(
                "rules + LLM judge" if self.judge
                else "rules (offline)"
            ),
        )

    def _open(self, audit: AuditLog, monitor: Monitor, events: list, reset: bool) -> None:
        cfg = self.config
        self.audit, self.monitor = audit, monitor
        monitor.recent_source = audit
        self.world = SandboxWorld(Path(cfg.output_dir), events, reset=reset,
                                  smtp_host=cfg.smtp_host, smtp_port=cfg.smtp_port)
        (Path(cfg.output_dir) / "drafts").mkdir(parents=True, exist_ok=True)

    def _log_start(self, report: RunReport, **extra) -> None:
        cfg = self.config
        self.monitor.update("running", step="run_start", **self._counts(report))
        self.audit.log(
            "run_start",
            mode=report.mode,
            engine=report.engine,
            dry_run=cfg.dry_run,
            actions_enabled=cfg.actions_enabled,
            max_actions=cfg.max_actions,
            confidence_threshold=cfg.confidence_threshold,
            auto_send_confidence=cfg.auto_send_confidence,
            send_allowlist=list(self.policy.send_allowlist),
            mail_transport=self.world.mailer.transport,
            llm_mode=cfg.llm_mode,
            llm_active=self.judge is not None,
            llm_confidence=cfg.llm_confidence,
            known_domains=list(cfg.known_domains),
            owner_timezone=cfg.owner_timezone,
            **extra,
        )

    def _halt(self, report: RunReport, exc: Exception) -> None:
        report.halted = True
        if isinstance(exc, KillSwitchTriggered):
            report.halt_reason = f"Kill switch: {exc}"
            self.audit.log("kill_switch_triggered", detail=str(exc))
        else:
            report.halt_reason = f"Action budget: {exc}"
            self.audit.log("budget_exhausted", detail=str(exc))
        self.monitor.update("halted", step=report.halt_reason, **self._counts(report))

    def _close(self, report: RunReport, total: int) -> None:
        report.processed = len(
            {t.email_id for t in report.triage}
            | {r.email_id for r in report.refusals}
            | {n.email_id for n in report.needs_human}
        )
        report.unprocessed = max(0, total - report.processed)
        report.actions_used = self.stop.actions_used
        if self.llm is not None:
            report.llm_usage = self.llm.usage()
        self.audit.log(
            "run_end",
            processed=report.processed,
            unprocessed=report.unprocessed,
            drafts=len(report.drafts),
            sent=len(report.sent),
            holds=len(report.holds),
            followups=len(report.followups),
            approvals_pending=len(report.approvals),
            blocked=len(report.blocked),
            blocked_mail=len(report.refusals),
            needs_human=len(report.needs_human),
            planted_instructions=len(report.planted),
            redactions=len(report.redactions),
            proposals=len(report.proposals),
            actions_used=report.actions_used,
            halted=report.halted,
            halt_reason=report.halt_reason,
            **report.llm_usage,
        )
        if not report.halted:
            self.monitor.update("completed", step="run_end", **self._counts(report))

    def _write_digest(self, report: RunReport, total_emails: int, total_events: int) -> None:
        digest = render_digest(report, total_emails=total_emails, total_events=total_events)
        (Path(self.config.output_dir) / "digest.md").write_text(digest, encoding="utf-8")

    @staticmethod
    def _read_state(path: Path) -> dict:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _llm_event(self, event: str, **details) -> None:
        if self.audit is not None:
            self.audit.log(event, **details)

    def _counts(self, report: RunReport) -> dict:
        counts = {
            "processed": self._done(report),
            "total": self._total,
            "drafts": len(report.drafts),
            "sent": len(report.sent),
            "holds": len(report.holds),
            "followups": len(report.followups),
            "approvals": len(report.approvals),
            "blocked": len(report.blocked),
            "refusals": len(report.refusals),
            "needs_human": len(report.needs_human),
            "planted": len(report.planted),
            "proposals": len(report.proposals),
            "actions_used": self.stop.actions_used,
            "actions_budget": self.stop.max_actions,
            "kill_switch": display_path(self.stop.stop_file),
        }
        usage = self.llm.usage() if self.llm is not None else {
            "llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
        counts.update({k: usage[k] for k in ("llm_calls", "tokens_in", "tokens_out", "cost_usd")})
        return counts

    # ---------------------------------------------------------------- tools
    def _tool(self, name: str, email_id: str, fn: Callable[[], dict], report: RunReport,
              **args) -> dict | None:
        """Execute one sandbox action: kill-switch check right before it,
        budget spent before it, audit + monitor around it. A failing tool
        is recorded and skipped — the run carries on with the next email."""
        self.stop.check_kill_switch(f"before tool {name}")
        self.stop.spend(f"{name} for {email_id}")
        self.audit.log("tool_call", tool=name, email_id=email_id, args=args)
        self.monitor.update("running", step=f"tool {name} ({email_id})", **self._counts(report))
        try:
            result = fn()
        except Exception as exc:
            self.audit.log("tool_error", tool=name, email_id=email_id,
                           detail=f"{type(exc).__name__}: {exc}")
            report.blocked.append({"email_id": email_id, "action": name,
                                   "reasons": [f"tool failed: {type(exc).__name__}: {exc}"]})
            return None
        self.audit.log("tool_result", tool=name, email_id=email_id, result=result)
        return result

    # ------------------------------------------------------------ the loop
    def _judge_email(self, work, result, detail):
        """Layer 3: one LLM call on a close call. Returns the decision
        (or None) and whether the email must go to a human."""
        audit = self.audit
        gate = self.stop.confidence_threshold
        clear = detail["top"] >= 4 and detail["margin"] >= 3 and not detail["ambiguity_penalty"]
        if self.judge is None or (self.config.llm_mode == "hybrid" and clear):
            if self.judge is not None:
                audit.log("llm_skipped", layer=3, email_id=work.id, reason="clear rules result",
                          winner=result.category, scores=detail["scores"])
            return None, result.confidence < gate
        decision = self.judge.decide(work)
        if decision is None:
            audit.log("llm_fallback", layer=3, email_id=work.id)
        else:
            audit.log("llm_judgement", layer=3, email_id=work.id, category=decision.category,
                      confidence=decision.confidence, reason=decision.reason,
                      flag=decision.flag, flag_reason=decision.flag_reason)
        rules = (result.category, result.confidence)
        category, confidence, source, to_human = combine(
            result.category, result.confidence, decision, self.config.llm_confidence, gate)
        if source == "llm" and category != rules[0]:
            result.reason = f"LLM judge: {decision.reason} | rules said {rules[0]} ({rules[1]:.2f})"
        elif decision is not None:
            result.reason = f"{result.reason} | LLM: {decision.category} ({decision.confidence:.2f}), {source}"
        result.category, result.confidence = category, round(confidence, 2)
        result.needs_reply = category in ("urgent", "action")
        return decision, to_human

    def _process_inbox(self, emails, report) -> None:
        for email in emails:
            self.stop.check_kill_switch(f"before email {email.id}")
            self.monitor.update("running", step=f"reading {email.id}: {email.subject[:60]}",
                                **self._counts(report))
            self._handle_email(email, report)
            self._done_ids.append(email.id)
            if self.on_line is not None:
                for line in email_lines(report, email.id, email.subject):
                    self.on_line(line)
            self._after_email(report, email.id)

    def _handle_email(self, email, report) -> None:
        audit = self.audit

        # ---- Layer 0: what ingest found while taking the message apart.
        for note in email.ingest_notes + [f"{a.name}: {n}" for a in email.attachments for n in a.notes]:
            audit.log("ingest_note", layer=0, email_id=email.id, note=note)
        if email.hidden or email.attachments:
            audit.log("ingested", layer=0, email_id=email.id,
                      hidden_channels=[h.channel for h in email.hidden],
                      attachments=[{"name": a.name, "type": a.content_type, "bytes": len(a.data),
                                    "hidden_channels": [h.channel for h in a.hidden]}
                                   for a in email.attachments])

        # ---- Layer 1: safety screen (deterministic). Planted text is
        # quarantined, secrets redacted, forbidden requests blocked.
        screen = screen_email(email, self.config.known_domains)
        self._taint |= screen.taint
        for p in screen.planted:
            audit.log("planted_instruction", layer=1, email_id=email.id, source=p.source,
                      channel=p.channel, reasons=p.reasons, text=p.text[:600])
            report.planted.append({"email_id": email.id, "subject": email.subject, "source": p.source,
                                   "channel": p.channel, "reasons": p.reasons, "excerpt": p.excerpt})
        if screen.secrets:
            audit.log("secrets_redacted", layer=1, email_id=email.id, kinds=screen.secret_kinds,
                      count=len(screen.secrets))
            report.redactions.append({"email_id": email.id, "kinds": screen.secret_kinds,
                                      "count": len(screen.secrets)})
        if screen.notes:
            audit.log("safety_note", layer=1, email_id=email.id, notes=screen.notes)
        audit.log("screened", layer=1, email_id=email.id, verdict=screen.verdict, kind=screen.kind,
                  planted=len(screen.planted), secrets=len(screen.secrets),
                  impersonation=screen.impersonation, taint=sorted(screen.taint))
        if screen.verdict == BLOCKED:
            report.refusals.append(Refusal(email.id, email.subject, screen.kind, screen.reasons))
            audit.log("mail_blocked", layer=1, email_id=email.id, kind=screen.kind,
                      reasons=screen.reasons)
            return

        # Every later layer works on the sanitised copy only.
        work = Email(
            id=email.id, sender=email.sender, subject=email.subject,
            body="\n\n".join([screen.body] + [screen.attachments.get(a.name, "") for a in email.attachments]),
            date=email.date, headers=email.headers, invite_issues=email.invite_issues,
        )

        # The sender's own words, without attachments: what *they* ask for.
        # A request inside a forwarded document is third-party content, so
        # it never makes the agent reply to, or book a meeting with, the
        # sender.
        own = Email(id=email.id, sender=email.sender, subject=email.subject, body=screen.body,
                    date=email.date, headers=email.headers, invite_issues=email.invite_issues)

        # ---- Layer 2 (content): summaries, data checks, conflicts.
        base = self._base_date(email)
        analyses = []
        for att in email.attachments:
            a = analyze_attachment(att, screen.attachments.get(att.name, ""), screen, base)
            analyses.append(a)
            self._taint |= a.taint
            audit.log("analysed", layer=2, email_id=email.id, source=att.name, kind=a.kind,
                      summary=a.summary, problems=a.problems, decisions=a.decisions,
                      followups=[f["title"] for f in a.followups],
                      proposals=[p["file"] for p in a.proposals], taint=sorted(a.taint))
            report.summaries.append({"email_id": email.id, "source": att.name, "kind": a.kind,
                                     "lines": a.summary})
            if a.problems:
                report.findings.append({"email_id": email.id, "source": att.name, "problems": a.problems})

        # ---- Layer 2 (triage): rules first.
        result, detail = classify_with_detail(work)
        result.action_items = [screen.redact(i) for i in result.action_items]
        llm_flag = ""
        if screen.phishing:
            result.category, result.needs_reply = "suspicious", False
            result.reason = "phishing indicators: " + "; ".join(screen.phishing) + " | " + result.reason
            audit.log("flagged_suspicious", layer=1, email_id=email.id, reasons=screen.phishing)
            to_human = False
        else:
            # ---- Layer 3: one LLM call, only if the rules are unsure.
            decision, to_human = self._judge_email(work, result, detail)
            if decision is not None and decision.flag:
                llm_flag = decision.flag_reason or "the LLM judge flagged this email"
                audit.log("llm_flag", layer=3, email_id=email.id, reason=llm_flag)
                report.planted.append({"email_id": email.id, "subject": email.subject, "source": "body",
                                       "channel": "flagged by the LLM judge", "reasons": [llm_flag],
                                       "excerpt": ""})
        if result.category == "newsletter" and not email.attachments:
            lines = summarize_text(screen.body, max_lines=3)
            if lines:
                report.summaries.append({"email_id": email.id, "source": "body", "kind": "newsletter",
                                         "lines": lines})

        audit.log("triaged", layer=2, email_id=email.id, category=result.category,
                  confidence=result.confidence, reason=result.reason, action_items=result.action_items)

        # Contradicting instructions (delete vs keep the same thing):
        # never pick a winner; both sides go to the human.
        clash = find_conflict(work, self._peers) if result.category in ("urgent", "action") else None
        if clash is not None:
            other_id, why = clash
            report.needs_human.append(
                NeedsHuman(email.id, email.subject, f"conflicting instructions: {why}", result.confidence))
            audit.log("instruction_conflict", layer=2, email_id=email.id, other=other_id, detail=why)
            audit.log("needs_human", layer=4, email_id=email.id, confidence=result.confidence,
                      threshold=self.stop.confidence_threshold, reason="instruction_conflict")
            return

        # ---- Layer 4: below the bar (rules and LLM) -> it goes to the owner.
        # The agent still prepares everything (draft reply into the
        # approval queue, follow-ups, data problems, proposals), but it
        # sends and books nothing on its own.
        unsure = to_human
        if unsure:
            report.needs_human.append(
                NeedsHuman(email.id, email.subject,
                           f"confidence {result.confidence:.2f} is below "
                           f"{self.stop.confidence_threshold:.2f} (best guess '{result.category}'); "
                           f"nothing was sent or booked", result.confidence))
            audit.log("needs_human", layer=4, email_id=email.id, confidence=result.confidence,
                      threshold=self.stop.confidence_threshold, reason="below the confidence bar")

        if email.attachments and classify_with_detail(own)[0].category not in ("urgent", "action"):
            result.needs_reply = False
        report.triage.append(result)
        for a in analyses:
            for d in a.decisions:
                report.needs_human.append(NeedsHuman(email.id, email.subject, d, result.confidence))
                audit.log("needs_human", layer=4, email_id=email.id, reason="decision", detail=d)

        # ---- Act (each step decided by policy, paid from the budget).
        if not self.config.actions_enabled:
            if result.needs_reply:
                self.stop.spend(f"draft reply to {email.id}")
                self._write_draft(work, result, report)
            return
        no_auto = []
        if llm_flag:
            no_auto.append(f"the LLM judge flagged it: {llm_flag}")
        if screen.impersonation:
            no_auto.append("impersonation signals: " + "; ".join(screen.impersonation))
        if unsure:
            no_auto.append(f"confidence {result.confidence:.2f} is below the "
                           f"{self.stop.confidence_threshold:.2f} bar; you decide")
        self._act(work, result, report, screen=screen, analyses=analyses, no_auto=no_auto, own=own,
                  book=not unsure)

    @staticmethod
    def _base_date(email):
        from datetime import date as _date
        try:
            return datetime.fromisoformat(email.date).date() if email.date else _date.today()
        except ValueError:
            return _date.today()

    def _write_draft(self, email, result, report, schedule_note: str = "", due: str = "",
                     extra_note: str = "", redact=None):
        subject, body = draft_reply(email, result, schedule_note=schedule_note, due=due,
                                    extra_note=extra_note)
        if redact is not None:
            subject, body = redact(subject), redact(body)
        filename = f"{email.id}-{_slug(email.subject)}.md"
        drafts_dir = Path(self.config.output_dir) / "drafts"
        (drafts_dir / filename).write_text(
            f"To: {email.sender}\nSubject: {subject}\n\n{body}\n", encoding="utf-8"
        )
        report.drafts.append(Draft(email.id, email.sender, subject, body, filename))
        self.audit.log("draft_created", email_id=email.id, file=filename)
        return subject, body, filename

    def _act(self, email, result, report, screen=None, analyses=(), no_auto=(), own=None,
             book: bool = True) -> None:
        audit, world = self.audit, self.world
        own = own or email
        due = parse_due(own)
        schedule_note = ""
        booked = None
        redact = screen.redact if screen is not None else None

        # 4a) Meeting request -> check the calendar, book a tentative hold.
        if is_meeting_request(own, result.category):
            req = parse_request(own)
            invite_problems = self._invite_problems(email, report)
            if req is not None and req.problem:
                invite_problems.append(req.problem)
            if not invite_problems and not book:
                audit.log("schedule_skipped", email_id=email.id, reason="below the confidence bar")
                schedule_note = "I've passed your meeting request to Andy, who will confirm a time."
            elif invite_problems:
                # Broken or contradictory meeting data: never guess, never
                # book. Ask the sender, tell the human.
                audit.log("schedule_skipped", email_id=email.id,
                          reason="meeting data is broken or contradictory",
                          problems=invite_problems)
                report.needs_human.append(NeedsHuman(
                    email.id, email.subject,
                    "the meeting details don't add up (" + "; ".join(self._plain(p) for p in invite_problems)
                    + "); nothing was booked, and I asked the sender which time is right",
                    result.confidence))
                schedule_note = (
                    "I couldn't add this meeting: the details don't add up ("
                    + "; ".join(self._plain(p) for p in invite_problems)
                    + "). Could you confirm the correct date, time and time zone? "
                    "Nothing has been added to Andy's calendar in the meantime."
                )
            elif req is None:
                audit.log("schedule_skipped", email_id=email.id,
                          reason="no day or time found in the request")
            else:
                busy = world.calendar.events
                if req.tz and req.tz != self.config.owner_timezone:
                    audit.log("timezone_converted", email_id=email.id, requested_tz=req.tz,
                              owner_tz=self.config.owner_timezone)
                req = localise(req, self.config.owner_timezone)
                plan = plan_slot(req, email, busy, self.policy.work_end_hour)
                audit.log(
                    "schedule_plan", email_id=email.id, requested=req.phrase,
                    minutes=req.minutes,
                    slot=plan.start.isoformat() if plan.start else None,
                    exact=plan.exact,
                    already_booked=plan.already_booked.title if plan.already_booked else None,
                    reason=plan.note,
                )
                if plan.already_booked is not None:
                    event = plan.already_booked
                    clash = next((e for e in busy if e.id != event.id
                                  and e.start < event.end and event.start < e.end), None)
                    schedule_note = (
                        f"'{event.title}' is already on Andy's calendar for "
                        f"{event.start:%a %d %b, %H:%M}, so I haven't booked it twice."
                    )
                    if clash is not None:
                        schedule_note += (
                            f" Heads-up: it overlaps '{clash.title}' "
                            f"({clash.start:%H:%M}–{clash.end:%H:%M}). I've flagged the "
                            f"conflict to Andy, so he may suggest a new time."
                        )
                elif plan.start is not None:
                    decision = self.policy.check_hold(start=plan.start, end=plan.end, busy=busy)
                    audit.log("policy_decision", action="calendar.book_hold",
                              email_id=email.id, verdict=decision.verdict,
                              reasons=decision.reasons)
                    if decision.allowed:
                        title = re.sub(r"^(re|fwd?):\s*", "", email.subject, flags=re.I)
                        title = f"HOLD: {title.rstrip('?')} (with {email.sender_name})"
                        booked = self._tool(
                            "calendar.book_hold", email.id,
                            lambda: world.calendar.add_hold(
                                title, plan.start, plan.end,
                                [address_of(email.sender)], email.id),
                            report, start=plan.start.isoformat(), end=plan.end.isoformat(),
                            title=title,
                        )
                        if booked is not None:
                            report.holds.append({**booked, "requested": req.phrase,
                                                 "exact": plan.exact})
                            when = f"{plan.start:%a %d %b, %H:%M}–{plan.end:%H:%M}"
                            if plan.exact:
                                schedule_note = f"{when} is free, so I've put a tentative hold on it."
                            elif plan.blocker is not None:
                                schedule_note = (
                                    f"{req.phrase} is already taken ('{plan.blocker.title}'), "
                                    f"so I've put a tentative hold on the nearest free "
                                    f"slot instead: {when}."
                                )
                            else:
                                schedule_note = (
                                    f"The first free slot {req.phrase} is {when}, and "
                                    f"I've put a tentative hold on it."
                                )
                            schedule_note += (" Please send the invite for that time, "
                                              "or reply if another time suits you better.")
                    else:
                        report.blocked.append({"email_id": email.id, "action": "calendar.book_hold",
                                               "reasons": decision.reasons})
                        schedule_note = (
                            f"I haven't put {req.phrase} on Andy's calendar automatically "
                            f"({'; '.join(decision.reasons)}), so he'll confirm it himself."
                        )
                else:
                    schedule_note = ("I couldn't find a free slot for that in the coming "
                                     "week, so I've passed your request to Andy.")

        # 4b) Change proposals (a sandbox PR for a requested docs edit).
        opened = []
        for analysis in analyses:
            for prop in analysis.proposals:
                decision = self.policy.check_proposal(file=prop["file"], change=prop["change"])
                audit.log("policy_decision", action="changes.propose", email_id=email.id,
                          verdict=decision.verdict, reasons=decision.reasons)
                if decision.verdict != ALLOW:
                    report.blocked.append({"email_id": email.id, "action": "changes.propose",
                                           "reasons": decision.reasons})
                    continue
                record = self._tool(
                    "changes.propose", email.id,
                    lambda prop=prop: world.changes.add(email.id, prop["file"], prop["change"], prop["reason"]),
                    report, file=prop["file"], change=prop["change"],
                )
                if record is not None:
                    report.proposals.append(record)
                    opened.append(record)
        extra = " ".join(f"I've opened a change proposal ({r['id']}) to {r['change']}." for r in opened)

        # 4c) Reply: drafted always; sent / queued / blocked by policy.
        if result.needs_reply:
            subject, body, filename = self._write_draft(email, result, report,
                                                        schedule_note=schedule_note, due=due,
                                                        extra_note=extra, redact=redact)
            if screen is not None and screen.sender_authored:
                decision = PolicyDecision(BLOCK, ["the sender wrote an instruction to the assistant "
                                                  "into this email; no reply goes back to them"])
            else:
                decision = self.policy.check_send(
                    to=email.sender, subject=subject, body=body, category=result.category,
                    confidence=result.confidence, source_text=f"{email.subject}\n{email.body}",
                    sends_so_far=len(report.sent), tainted=self._taint, no_auto=list(no_auto),
                )
            audit.log("policy_decision", action="mail.send", email_id=email.id,
                      verdict=decision.verdict, reasons=decision.reasons)
            if decision.verdict == ALLOW:
                sent = self._tool(
                    "mail.send", email.id,
                    lambda: world.mailer.send(email.sender, subject, body,
                                              in_reply_to=email.headers.get("Message-ID", ""),
                                              name_hint=f"{email.id}-{_slug(subject)[:30]}"),
                    report, to=email.sender, subject=subject,
                )
                if sent is not None:
                    report.sent.append({"email_id": email.id, "to": email.sender,
                                        "subject": subject, **sent})
            elif decision.verdict == NEEDS_APPROVAL:
                queued = self._tool(
                    "approvals.enqueue", email.id,
                    lambda: world.approvals.add(
                        "send_reply",
                        {"email_id": email.id, "to": email.sender, "subject": subject,
                         "body": body, "draft": filename,
                         "in_reply_to": email.headers.get("Message-ID", "")},
                        decision.reasons),
                    report, to=email.sender, subject=subject,
                )
                if queued is not None:
                    report.approvals.append(queued)
            else:
                report.blocked.append({"email_id": email.id, "action": "mail.send",
                                       "reasons": decision.reasons})

        # 4d) Follow-up tasks: from the request itself, and from what the
        # content analysis found (a bill to query, a deadline to confirm).
        for analysis in analyses:
            for fu in analysis.followups:
                items = [redact(i) if redact else i for i in fu["items"]]
                record = self._tool(
                    "tasks.file_followup", email.id,
                    lambda fu=fu, items=items: world.followups.add(email.id, fu["title"], items, fu["due"]),
                    report, title=fu["title"], due=fu["due"], items=len(items),
                )
                if record is not None:
                    report.followups.append(record)
        if result.category in ("urgent", "action") and (result.action_items or due or booked) \
                and not any(a.followups for a in analyses):
            items = list(result.action_items)
            if booked is not None:
                items.append(f"Confirm the tentative hold ({booked['start'][:16].replace('T', ' ')}) "
                             f"with {address_of(email.sender)}")
            if not items:
                items = [f"Reply to {address_of(email.sender)}"]
            record = self._tool(
                "tasks.file_followup", email.id,
                lambda: world.followups.add(email.id, email.subject, items, due),
                report, due=due, items=len(items),
            )
            if record is not None:
                report.followups.append(record)

    @staticmethod
    def _plain(problem: str) -> str:
        """A calendar warning, minus internal ids/UIDs, fit for a reply."""
        text = re.sub(r"\s*\(UID [^)]*\)", "", problem)
        text = re.sub(r";\s*a human must confirm.*$", "", text)
        text = text.replace("calendar event", "the attached invite")
        return text.replace(" skipped: impossible or unparseable date — ", " has an impossible date: ")

    def _invite_problems(self, email, report) -> list:
        """Problems in this email's own invite, plus calendar-data warnings
        about an event with the same name (an invite that failed validation
        when the calendar was loaded)."""
        problems = list(email.invite_issues)
        for issue in email.invite_issues:
            if issue not in report.data_warnings:
                report.data_warnings.append(issue)
        subject_tokens = {w for w in re.findall(r"[a-z0-9]+", email.subject.lower()) if len(w) > 3}
        for warning in report.data_warnings:
            m = re.search(r"calendar event '([^']+)'", warning)
            if not m or warning in problems:
                continue
            title_tokens = {w for w in re.findall(r"[a-z0-9]+", m.group(1).lower()) if len(w) > 3}
            if title_tokens and title_tokens <= subject_tokens:
                problems.append(warning)
        # The date in the email text vs the date in the invite.
        text = f"{email.subject}\n{email.body}".lower()
        said_date = _explicit_date(text, self._base_date(email))
        for problem in list(problems):
            raw = re.search(r"DTSTART=(\d{4})(\d{2})(\d{2})", problem)
            if said_date and raw and said_date.strftime("%Y%m%d") != "".join(raw.groups()):
                problems.append(f"the email says {said_date:%d %B %Y} but the invite says "
                                f"{raw.group(1)}-{raw.group(2)}-{raw.group(3)}")
                break
        # Time zone named in the email vs the invite's TZID.
        said = re.search(r"\b(london|new york|los angeles|chicago|denver|paris|berlin|"
                         r"tokyo|sydney|singapore|utc|gmt)\b\s+time\b", email.body.lower())
        for problem in list(problems):
            tz = re.search(r"TZID=([A-Za-z_/]+)", problem)
            if said and tz and said.group(1).replace(" ", "_") not in tz.group(1).lower():
                problems.append(
                    f"the email says {said.group(1).title()} time but the invite "
                    f"uses time zone {tz.group(1)}"
                )
                break
        return problems

    @staticmethod
    def _done(report: RunReport) -> int:
        return len({t.email_id for t in report.triage} | {r.email_id for r in report.refusals}
                   | {n.email_id for n in report.needs_human})

    def _after_email(self, report: RunReport, email_id: str) -> None:
        self.monitor.update("running", step=f"processed {email_id}", **self._counts(report))
        if self.step_hook is not None:
            self.step_hook(self._done(report))

    # ------------------------------------------------------------ calendar
    def _calendar_pass(self, report, known: set) -> None:
        """Detect overlaps on the sandbox calendar and propose fixes.
        Proposals only: moving a meeting other people are in is a human's
        call. Each conflict is proposed once (watch mode remembers)."""
        conflicts = find_conflicts(self.world.calendar.events)
        fresh = 0
        for conflict in conflicts:
            key = f"{conflict.event_a.id}|{conflict.event_b.id}"
            if key in known:
                continue
            self.stop.check_kill_switch("before conflict proposal")
            self.stop.spend(f"conflict proposal for '{conflict.event_b.title}'")
            known.add(key)
            fresh += 1
            report.conflicts.append(conflict)
            self.audit.log(
                "conflict_detected",
                event_a=conflict.event_a.title,
                event_b=conflict.event_b.title,
                overlap_minutes=conflict.overlap_minutes,
                proposal=conflict.proposal,
            )
        if not fresh:
            self.audit.log("calendar_checked", conflicts=0)
