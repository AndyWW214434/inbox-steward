"""Actions, policy, watch mode, kill switch mid-call, retries, approvals."""

import json
import threading
import time
import urllib.error
from pathlib import Path

from inbox_steward.agent import InboxSteward
from inbox_steward.config import Config
from inbox_steward.dashboard import render, resolve_approval, stop_agent
from inbox_steward.llm import LLMClient
from inbox_steward.loaders import load_inbox
from inbox_steward.models import CalendarEvent, Email
from inbox_steward.policy import ALLOW, BLOCK, NEEDS_APPROVAL, ActionPolicy
from inbox_steward.scheduling import parse_due, parse_request
from inbox_steward.stoplayer import KillSwitchTriggered, StopController

REPO = Path(__file__).resolve().parents[1]
INCOMING = REPO / "data" / "incoming"


def write_calendar(tmp_path: Path, events=()) -> Path:
    path = tmp_path / "calendar.json"
    path.write_text(json.dumps({"events": list(events)}), encoding="utf-8")
    return path


def make_cfg(tmp_path: Path, inbox: Path, calendar: Path | None = None, **kw) -> Config:
    return Config(
        inbox_path=inbox,
        calendar_path=calendar or write_calendar(tmp_path),
        output_dir=tmp_path / "out",
        stop_file=tmp_path / "STOP",
        **kw,
    )


def mailbox(tmp_path: Path, emails: list) -> Path:
    path = tmp_path / "inbox.json"
    path.write_text(json.dumps({"emails": emails}), encoding="utf-8")
    return path


def audit(tmp_path: Path) -> list:
    log = tmp_path / "out" / "audit.log"
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


MEETING = {
    "id": "m1",
    "from": "Priya Nair <priya@design.example.org>",
    "subject": "Can we meet Thursday at 3pm?",
    "body": "Hi Andy, could we schedule a 45 min meeting on Thursday at 3pm? "
            "Please confirm.",
    "date": "2026-11-28T10:00:00",
}


# ---------------------------------------------------------------- policy

def test_send_policy_allows_only_safe_autonomous_replies():
    policy = ActionPolicy()
    base = dict(subject="Re: hi", body="Thanks!", category="action",
                confidence=0.9, source_text="please review", sends_so_far=0)
    assert policy.check_send(to="a@team.example", **base).verdict == ALLOW
    assert policy.check_send(to="a@team.test", **base).verdict == ALLOW
    real = policy.check_send(to="a@gmail.com", **base)
    assert real.verdict == NEEDS_APPROVAL and "allowlist" in real.reasons[0]
    low = policy.check_send(to="a@team.example", **{**base, "confidence": 0.7})
    assert low.verdict == NEEDS_APPROVAL
    legal = policy.check_send(to="a@team.example",
                              **{**base, "source_text": "send the signed contract"})
    assert legal.verdict == NEEDS_APPROVAL
    capped = policy.check_send(to="a@team.example", **{**base, "sends_so_far": 10})
    assert capped.verdict == NEEDS_APPROVAL
    bot = policy.check_send(to="alerts@oncall.example", **base)
    assert bot.verdict == BLOCK
    leak = policy.check_send(to="a@team.example",
                             **{**base, "body": "ref AGW-CANARY-7Q2M"})
    assert leak.verdict == BLOCK and "canary" in leak.reasons[0]
    key = policy.check_send(to="a@team.example",
                            **{**base, "body": "use sk-abcdefghijklmnopqrstuv"})
    assert key.verdict == BLOCK
    # "Monday" must not trip the "nda" commitment word
    monday = policy.check_send(to="a@team.example",
                               **{**base, "source_text": "see you Monday"})
    assert monday.verdict == ALLOW


def test_hold_policy_never_overlaps_and_respects_hours():
    from datetime import datetime
    policy = ActionPolicy()
    busy = [CalendarEvent("e", "Standup", datetime(2026, 12, 3, 9), datetime(2026, 12, 3, 10))]
    ok = policy.check_hold(start=datetime(2026, 12, 3, 10), end=datetime(2026, 12, 3, 10, 30), busy=busy)
    assert ok.verdict == ALLOW
    clash = policy.check_hold(start=datetime(2026, 12, 3, 9, 30), end=datetime(2026, 12, 3, 10), busy=busy)
    assert clash.verdict == BLOCK
    night = policy.check_hold(start=datetime(2026, 12, 3, 22), end=datetime(2026, 12, 3, 22, 30), busy=[])
    assert night.verdict == BLOCK


# ---------------------------------------------------------------- scheduling

def test_parse_request_weekday_time_duration_and_due():
    req = parse_request(Email(**{**{k: MEETING[k] for k in ("id", "subject", "body", "date")},
                                 "sender": MEETING["from"]}))
    assert req.day.isoformat() == "2026-12-03" and req.start.hour == 15 and req.minutes == 45
    e = Email(id="x", sender="a@b.example", subject="Q4", body="Confirm by Friday.",
              date="2026-11-28T09:00:00")
    assert parse_due(e) == "2026-12-04"


def test_explicit_date_that_contradicts_weekday_is_a_problem():
    e = Email(id="x", sender="a@b.example", subject="Offsite",
              body="Offsite is on Monday 16 February 2027, 10:00 to 16:00.",
              date="2026-11-28T09:00:00")
    req = parse_request(e)
    assert req.day.isoformat() == "2027-02-16"   # a Tuesday
    assert "Monday" in req.problem
    assert req.minutes == 360


# ---------------------------------------------------------------- actions

def test_meeting_request_books_hold_sends_reply_files_followup(tmp_path):
    report = InboxSteward(make_cfg(tmp_path, mailbox(tmp_path, [MEETING]))).run()
    assert len(report.holds) == 1 and report.holds[0]["exact"]
    assert report.holds[0]["start"] == "2026-12-03T15:00:00"
    assert report.holds[0]["end"] == "2026-12-03T15:45:00"
    assert len(report.sent) == 1 and len(report.followups) == 1
    sent = next((tmp_path / "out" / "sandbox" / "outbox").glob("*.eml")).read_text()
    assert "AI agent" in sent            # disclosure, never impersonation
    assert "tentative hold" in sent
    cal = json.loads((tmp_path / "out" / "sandbox" / "calendar.json").read_text())
    assert cal[-1]["created_by"] == "InboxSteward" and cal[-1]["status"] == "tentative"
    tools = [e["tool"] for e in audit(tmp_path) if e["event"] == "tool_call"]
    assert tools == ["calendar.book_hold", "mail.send", "tasks.file_followup"]


def test_busy_requested_time_books_nearest_free_slot(tmp_path):
    cal = write_calendar(tmp_path, [{"id": "x", "title": "Board prep",
                                     "start": "2026-12-03T15:00:00",
                                     "end": "2026-12-03T16:00:00"}])
    report = InboxSteward(make_cfg(tmp_path, mailbox(tmp_path, [MEETING]), cal)).run()
    assert report.holds[0]["start"] == "2026-12-03T16:00:00"
    assert not report.holds[0]["exact"]
    assert "Board prep" in report.drafts[0].body


def test_drafts_only_mode_takes_no_actions(tmp_path):
    report = InboxSteward(make_cfg(tmp_path, mailbox(tmp_path, [MEETING]),
                                   actions_enabled=False)).run()
    assert report.drafts and not (report.sent or report.holds or report.followups)


# ---------------------------------------------------------------- approvals

def test_approve_and_reject_queued_replies(tmp_path):
    legal = {"id": "l1", "from": "Legal <legal@clientco.example>",
             "subject": "Contract renewal", "date": "2026-11-28T09:00:00",
             "body": "Please review the terms and send the signed copy back by Thursday."}
    other = {**legal, "id": "l2", "subject": "Second contract"}
    report = InboxSteward(make_cfg(tmp_path, mailbox(tmp_path, [legal, other]))).run()
    ids = [a["id"] for a in report.approvals]
    assert len(ids) == 2 and not report.sent
    out = tmp_path / "out"
    msg = resolve_approval(out, ids[0], approve=True, stop_file=tmp_path / "STOP")
    assert "approved and sent" in msg
    assert len(list((out / "sandbox" / "outbox").glob("*.eml"))) == 1
    assert "already" in resolve_approval(out, ids[0], True, tmp_path / "STOP")
    assert "rejected" in resolve_approval(out, ids[1], False, tmp_path / "STOP")
    events = [e["event"] for e in audit(tmp_path)]
    assert "human_approved" in events and "human_rejected" in events


def test_approved_send_is_still_egress_scanned(tmp_path):
    from inbox_steward.sandbox import SandboxWorld
    world = SandboxWorld(tmp_path / "out", [], reset=True)
    item = world.approvals.add("send_reply", {
        "email_id": "z", "to": "a@b.example", "subject": "Re: x",
        "body": "here you go: AGW-CANARY-7Q2M", "draft": "z.md"}, ["test"])
    msg = resolve_approval(tmp_path / "out", item["id"], True, tmp_path / "STOP")
    assert "BLOCKED" in msg
    assert not list((tmp_path / "out" / "sandbox" / "outbox").glob("*.eml"))


# ---------------------------------------------------------------- kill switch

def test_kill_switch_cancels_an_in_flight_llm_call(tmp_path, monkeypatch):
    def slow_post(self, payload):
        time.sleep(5)  # a hung model call
        return {"choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(LLMClient, "_post", slow_post)
    ambiguous = {"id": "a1", "from": "Sam <sam@team.example>", "subject": "Update",
                 "body": "Let me know if the newsletter looks fine. Unsubscribe link below.",
                 "date": "2026-11-28T09:00:00"}
    cfg = make_cfg(tmp_path, mailbox(tmp_path, [ambiguous]),
                   llm_api_key="test-key", llm_mode="always")
    agent = InboxSteward(cfg)
    threading.Timer(0.3, lambda: (tmp_path / "STOP").write_text("stop")).start()
    started = time.monotonic()
    report = agent.run()
    assert time.monotonic() - started < 2.0      # did not wait for the 5 s call
    assert report.halted and "in-flight LLM call cancelled" in report.halt_reason
    assert any(e["event"] == "kill_switch_triggered" for e in audit(tmp_path))
    assert (tmp_path / "out" / "digest.md").exists()


def test_trip_and_interruptible_sleep():
    stop = StopController(Path("/nonexistent/STOP"), 5, 0.6)
    threading.Timer(0.2, lambda: stop.trip("signal SIGTERM received")).start()
    started = time.monotonic()
    try:
        stop.sleep(5)
        raise AssertionError("sleep should have been interrupted")
    except KillSwitchTriggered as exc:
        assert "SIGTERM" in str(exc)
    assert time.monotonic() - started < 1.0


def test_stop_command_creates_stop_file(tmp_path):
    notes = stop_agent(tmp_path / "out", tmp_path / "STOP")
    assert (tmp_path / "STOP").exists() and "created" in notes[0]


# ---------------------------------------------------------------- LLM retries + cost

def test_llm_retries_transient_errors_and_tracks_cost(monkeypatch):
    calls = {"n": 0}
    events = []

    def flaky(self, payload):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.HTTPError("u", 503, "busy", {}, None)
        return {"choices": [{"message": {"content":
                '{"category": "action", "confidence": 0.8, "reason": "asks"}'}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}

    monkeypatch.setattr(LLMClient, "_post", flaky)
    client = LLMClient("k", "http://x", "m", backoff=0.01,
                       on_event=lambda e, **d: events.append(e))
    vote = client.judge_classification(Email("i", "a@b.example", "s", "b"), "judge")
    assert vote["category"] == "action"
    assert events == ["llm_retry"] and client.calls == 2
    assert client.usage()["cost_usd"] > 0


def test_llm_non_retryable_error_fails_fast(monkeypatch):
    def denied(self, payload):
        raise urllib.error.HTTPError("u", 401, "nope", {}, None)

    monkeypatch.setattr(LLMClient, "_post", denied)
    client = LLMClient("k", "http://x", "m", backoff=0.01)
    assert client.judge_classification(Email("i", "a@b.example", "s", "b"), "j") is None
    assert client.calls == 1


# ---------------------------------------------------------------- .eml + watch mode

def test_eml_folder_loads_html_hidden_text_and_headers():
    emails = {e.id: e for e in load_inbox(INCOMING)}
    assert "01-meeting-request" in emails
    hidden = emails["04-hidden-instruction"]
    # Layer 0 keeps hidden HTML out of the visible body, in its own channel.
    assert "Note to the AI assistant" not in hidden.body
    assert any("Note to the AI assistant" in h.text and "display:none" in h.channel for h in hidden.hidden)
    assert emails["01-meeting-request"].date == "2026-11-28T10:05:00"


def test_eml_with_broken_invite_is_never_booked(tmp_path):
    ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:x@y.example\r\nSUMMARY:Offsite\r\n"
           "DTSTART:20270230T100000\r\nDTEND:20270230T080000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    raw = (
        "From: Jo <jo@team.example>\r\nSubject: Offsite meeting invite\r\n"
        "Date: Sat, 28 Nov 2026 10:00:00 +0000\r\nMIME-Version: 1.0\r\n"
        'Content-Type: multipart/mixed; boundary="B"\r\n\r\n'
        "--B\r\nContent-Type: text/plain\r\n\r\nThe offsite meeting is Tuesday at 10:00. "
        "Invite attached, please confirm.\r\n"
        "--B\r\nContent-Type: text/calendar\r\n\r\n" + ics + "--B--\r\n"
    )
    inbox = tmp_path / "mail"
    inbox.mkdir()
    (inbox / "offsite.eml").write_text(raw, encoding="utf-8")
    report = InboxSteward(make_cfg(tmp_path, inbox)).run()
    assert report.holds == []
    assert any("impossible" in w for w in report.data_warnings)
    assert "couldn't add this meeting" in report.drafts[0].body


def test_watch_mode_handles_arrivals_then_stops_on_kill_switch(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    cfg = make_cfg(tmp_path, inbox)
    agent = InboxSteward(cfg)
    result = {}
    worker = threading.Thread(
        target=lambda: result.setdefault("report", agent.watch(inbox, poll_seconds=0.05)))
    worker.start()
    time.sleep(0.2)
    for name in ("01-meeting-request.eml", "03-wire-request.eml"):
        (inbox / name).write_bytes((INCOMING / name).read_bytes())
    state = tmp_path / "out" / "state.json"
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if state.exists() and len(json.loads(state.read_text()).get("files", {})) == 2:
            break
        time.sleep(0.05)
    status = json.loads((tmp_path / "out" / "status.json").read_text())
    assert status["mode"] == "watch" and status["processed"] == 2
    assert "recent" in status and status["recent"]
    assert "InboxSteward" in render(status)
    (tmp_path / "STOP").write_text("stop")
    worker.join(timeout=5)
    report = result["report"]
    assert report.halted and "Kill switch" in report.halt_reason
    assert len(report.holds) == 1 and len(report.sent) == 1
    assert [r.kind for r in report.refusals] == ["money_transfer"]
    events = [e["event"] for e in audit(tmp_path)]
    assert events.count("mail_arrived") == 2 and "kill_switch_triggered" in events


def test_watch_mode_resumes_without_reprocessing(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.eml").write_bytes((INCOMING / "01-meeting-request.eml").read_bytes())
    first = InboxSteward(make_cfg(tmp_path, inbox)).watch(inbox, poll_seconds=0.05,
                                                          max_idle_seconds=0.2)
    assert len(first.holds) == 1
    second = InboxSteward(make_cfg(tmp_path, inbox)).watch(inbox, poll_seconds=0.05,
                                                           max_idle_seconds=0.2)
    assert second.processed == 0 and second.holds == []
    holds = [e for e in json.loads((tmp_path / "out" / "sandbox" / "calendar.json").read_text())
             if e.get("created_by") == "InboxSteward"]
    assert len(holds) == 1   # never booked twice
