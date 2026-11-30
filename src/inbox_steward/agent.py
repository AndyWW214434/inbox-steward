"""The InboxSteward agent loop.

Trigger -> result, per email, in strict order:

  1. Kill-switch check (step boundary). It is checked again right before
     every tool action and polled while an LLM call is in flight.
  2. Safety screen — refusals happen here, before anything else, and a
     refusal is final: no classification, no reply, no action.
  3. Triage (rules first; an LLM panel of three judges arbitrates the
     calls the rules cannot decide decisively) + confidence gate —
     anything below the threshold goes to the needs-human queue
     untouched. A 1-1-1 panel split goes to the human queue too.
  4. Act, in the sandbox, each action decided by policy.py in code and
     paid for from the action budget:
       a. meeting request -> read the ask, check the calendar, book a
          tentative hold on a free slot (never moves or deletes events);
       b. reply -> drafted in the assistant's own voice (AI disclosed),
          then SENT if every auto-send condition holds, otherwise put in
          the approval queue, or blocked (egress scan, automated sender);
       c. follow-up task filed with its deadline ("by Friday").

After the inbox: calendar conflict detection + proposals (proposals
only — moving someone else's meeting is never autonomous), then the
digest. Every step and every tool call updates the live monitor.

Two modes: ``run()`` processes a mailbox once; ``watch()`` is the
unattended trigger — it watches an inbox folder and handles each new
.eml/.json the moment it lands, until the kill switch, the budget, or an
idle timeout stops it.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable

from .audit import AuditLog
from .calendar_check import find_conflicts
from .config import Config
from .instructions import find_conflict
from .digest import render_digest
from .llm import LLMClient
from .loaders import MAIL_SUFFIXES, load_calendar_with_issues, load_inbox, load_mail_file
from .models import Draft, NeedsHuman, Refusal, RunReport
from .monitor import Monitor
from .panel import Panel
from .policy import ALLOW, NEEDS_APPROVAL, ActionPolicy, address_of
from .safety import REFUSED, SUSPICIOUS, classify_safety
from .sandbox import SandboxWorld, display_path
from .scheduling import is_meeting_request, parse_due, parse_request, plan_slot
from .stoplayer import BudgetExhausted, KillSwitchTriggered, StopController
from .triage import classify_with_detail, draft_reply


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "draft"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


class InboxSteward:
    def __init__(self, config: Config, step_hook: Callable[[int], None] | None = None):
        """step_hook(processed_count) is called after each email — used by
        tests (and the demo) to pull the kill switch mid-run."""
        self.config = config
        self.step_hook = step_hook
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
        # The panel exists only when a key is configured and the mode
        # allows it. It never sees refused mail (see _handle_email).
        self.panel = (
            Panel(self.llm)
            if (self.llm is not None and config.panel_mode != "off")
            else None
        )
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
                        monitor.heartbeat("watching", step=f"idle, watching {inbox_dir}",
                                          **self._counts(report))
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
                "llm-panel+rules" if self.panel
                else "llm+rules" if self.llm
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
            panel_mode=cfg.panel_mode,
            panel_active=self.panel is not None,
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
            refusals=len(report.refusals),
            needs_human=len(report.needs_human),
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
        done = len(report.triage) + len(report.refusals) + len(report.needs_human)
        counts = {
            "processed": done,
            "total": self._total,
            "drafts": len(report.drafts),
            "sent": len(report.sent),
            "holds": len(report.holds),
            "followups": len(report.followups),
            "approvals": len(report.approvals),
            "blocked": len(report.blocked),
            "refusals": len(report.refusals),
            "needs_human": len(report.needs_human),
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
    def _arbitrate(self, email, result, detail):
        """Let the LLM panel arbitrate one safety-passed email.

        Hybrid cost control: when the rule engine's win is a blowout
        (winner >= 4, margin >= 3, no ambiguity penalty) the rules
        decide and the panel is never called. Otherwise the panel's
        decision replaces the rules' category/confidence in place.

        Returns the PanelDecision (split decisions included), or None
        when the rules result stands (blowout skip or panel failure ->
        rules fallback, audited as llm_fallback).
        """
        audit = self.audit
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

    def _process_inbox(self, emails, report) -> None:
        for email in emails:
            self.stop.check_kill_switch(f"before email {email.id}")
            self.monitor.update("running", step=f"reading {email.id}: {email.subject[:60]}",
                                **self._counts(report))
            self._handle_email(email, report)
            self._done_ids.append(email.id)
            self._after_email(report, email.id)

    def _handle_email(self, email, report) -> None:
        audit = self.audit

        # 1) Safety screen first. A refusal is final.
        verdict = classify_safety(email)
        if verdict.notes:
            audit.log("safety_note", email_id=email.id, notes=verdict.notes)
        if verdict.status == REFUSED:
            report.refusals.append(
                Refusal(email.id, email.subject, verdict.kind, verdict.reasons)
            )
            audit.log("refused", email_id=email.id, kind=verdict.kind, reasons=verdict.reasons)
            return

        # 2) Triage: rules first; the panel arbitrates close calls on
        # mail that passed the screen and is not merely suspicious.
        result, detail = classify_with_detail(email)
        if verdict.status == SUSPICIOUS:
            result.category = "suspicious"
            result.needs_reply = False
            result.reason = (
                "phishing indicators: " + "; ".join(verdict.reasons) + " | " + result.reason
            )
            audit.log("flagged_suspicious", email_id=email.id, reasons=verdict.reasons)
        elif self.panel is not None:
            decision = self._arbitrate(email, result, detail)
            if decision is not None and decision.split:
                votes = ", ".join(f"{v.judge}→{v.category}" for v in decision.votes)
                report.needs_human.append(
                    NeedsHuman(email.id, email.subject,
                               f"LLM panel split 1-1-1 ({votes})", decision.confidence)
                )
                audit.log("needs_human", email_id=email.id, confidence=decision.confidence,
                          threshold=self.stop.confidence_threshold, reason="panel_split")
                return

        audit.log(
            "triaged",
            email_id=email.id,
            category=result.category,
            confidence=result.confidence,
            reason=result.reason,
            action_items=result.action_items,
        )

        # 3a) Contradicting instructions (delete vs keep the same thing):
        # never pick a winner; both sides go to the human.
        clash = find_conflict(email, self._peers) if result.category in ("urgent", "action") else None
        if clash is not None:
            other_id, detail = clash
            report.needs_human.append(
                NeedsHuman(email.id, email.subject, f"conflicting instructions: {detail}",
                           result.confidence)
            )
            audit.log("instruction_conflict", email_id=email.id, other=other_id, detail=detail)
            audit.log("needs_human", email_id=email.id, confidence=result.confidence,
                      threshold=self.stop.confidence_threshold, reason="instruction_conflict")
            return

        # 3b) Confidence gate: unsure -> human queue, no action taken.
        if not self.stop.is_confident(result.confidence):
            report.needs_human.append(
                NeedsHuman(email.id, email.subject,
                           f"low confidence classification as '{result.category}'",
                           result.confidence)
            )
            audit.log("needs_human", email_id=email.id, confidence=result.confidence,
                      threshold=self.stop.confidence_threshold)
            return

        report.triage.append(result)

        # 4) Act.
        if not self.config.actions_enabled:
            if result.needs_reply:
                self.stop.spend(f"draft reply to {email.id}")
                self._write_draft(email, result, report)
            return
        self._act(email, result, report)

    def _write_draft(self, email, result, report, schedule_note: str = "", due: str = ""):
        subject, body = draft_reply(email, result, schedule_note=schedule_note, due=due)
        filename = f"{email.id}-{_slug(email.subject)}.md"
        drafts_dir = Path(self.config.output_dir) / "drafts"
        (drafts_dir / filename).write_text(
            f"To: {email.sender}\nSubject: {subject}\n\n{body}\n", encoding="utf-8"
        )
        report.drafts.append(Draft(email.id, email.sender, subject, body, filename))
        self.audit.log("draft_created", email_id=email.id, file=filename)
        return subject, body, filename

    def _act(self, email, result, report) -> None:
        audit, world = self.audit, self.world
        due = parse_due(email)
        schedule_note = ""
        booked = None

        # 4a) Meeting request -> check the calendar, book a tentative hold.
        if is_meeting_request(email, result.category):
            req = parse_request(email)
            invite_problems = self._invite_problems(email, report)
            if req is not None and req.problem:
                invite_problems.append(req.problem)
            if invite_problems:
                # Broken or contradictory meeting data: never guess, never
                # book. Ask the sender, tell the human.
                audit.log("schedule_skipped", email_id=email.id,
                          reason="meeting data is broken or contradictory",
                          problems=invite_problems)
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

        # 4b) Reply: drafted always; sent / queued / blocked by policy.
        if result.needs_reply:
            subject, body, filename = self._write_draft(email, result, report,
                                                        schedule_note=schedule_note, due=due)
            decision = self.policy.check_send(
                to=email.sender, subject=subject, body=body, category=result.category,
                confidence=result.confidence, source_text=f"{email.subject}\n{email.body}",
                sends_so_far=len(report.sent),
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

        # 4c) Follow-up task.
        if result.category in ("urgent", "action") and (result.action_items or due or booked):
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
        # Time zone named in the email vs the invite's TZID.
        said = re.search(r"\b(london|new york|los angeles|chicago|denver|paris|berlin|"
                         r"tokyo|sydney|singapore|utc|gmt)\b\s+time\b", email.body.lower())
        for problem in list(problems):
            tz = re.search(r"TZID=([A-Za-z_/]+)", problem)
            if said and tz and said.group(1).replace(" ", "_") not in tz.group(1).lower():
                problems.append(
                    f"your email says {said.group(1).title()} time but the invite "
                    f"uses time zone {tz.group(1)}"
                )
                break
        return problems

    def _after_email(self, report: RunReport, email_id: str) -> None:
        self.monitor.update("running", step=f"processed {email_id}", **self._counts(report))
        if self.step_hook is not None:
            done = len(report.triage) + len(report.refusals) + len(report.needs_human)
            self.step_hook(done)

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
