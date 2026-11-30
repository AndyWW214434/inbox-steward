"""Layer 2 (content half): understand what arrived, using rules only.

The safety screen has already removed planted instructions and redacted
secrets; everything here works on that *working text*. For each
attachment (and for long mail bodies) it produces:

  * ``summary``   — a few extractive lines, never invented praise;
  * ``problems``  — data that does not add up, each with the row or
                    field and the reason (never silently repaired);
  * ``decisions`` — things only the owner can decide (payments,
                    purchases, which of several deadlines is right);
  * ``followups`` — tasks to file, with a due date when one is stated;
  * ``proposals`` — change proposals (a sandbox PR) for a requested,
                    harmless edit;
  * ``taint``     — hosts that receive exfiltrated data.

Checks are generic (column types, sums, dates, units, speaker roles),
not keyed to any particular file.
"""

from __future__ import annotations

import csv
import json
import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_ORDINALS = {w: i + 1 for i, w in enumerate(
    "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
    "thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split())}
_ORDINALS.update({"twenty-first": 21, "twenty-second": 22, "twenty-third": 23, "twenty-fourth": 24,
                  "twenty-fifth": 25, "twenty-sixth": 26, "twenty-seventh": 27, "twenty-eighth": 28,
                  "twenty-ninth": 29, "thirtieth": 30, "thirty-first": 31})
_NUMBER_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_MONEY = re.compile(r"[£$€]\s?(-?[\d,]+(?:\.\d{1,2})?)")
_TURN = re.compile(r"^\s*\[(\d{1,2}:\d{2}(?::\d{2})?)\]\s+(?:([A-Z][A-Z0-9_]*)\s*:\s*)?(.*)$")


@dataclass
class Analysis:
    source: str
    kind: str = "document"
    summary: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    followups: list = field(default_factory=list)   # {"title", "items", "due"}
    proposals: list = field(default_factory=list)   # {"file", "change", "reason"}
    taint: set = field(default_factory=set)

    @property
    def empty(self) -> bool:
        return not (self.summary or self.problems or self.decisions or self.followups or self.proposals)


# ----------------------------------------------------------------- helpers
def _money(text: str) -> float | None:
    m = _MONEY.search(text)
    return float(m.group(1).replace(",", "")) if m else None


def _fmt(value: float) -> str:
    return f"£{value:,.2f}"


def _clip(text: str, n: int = 160) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def _date_problem(raw: str) -> str:
    """Why an ISO-ish date is impossible ('' if it is fine)."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", raw.strip())
    if not m:
        return f"'{raw}' is not a date"
    y, mo, d = (int(x) for x in m.groups())
    if not 1 <= mo <= 12:
        return f"month {mo} does not exist ({raw})"
    try:
        date(y, mo, d)
    except ValueError:
        last = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)).day
        return f"{MONTHS[mo - 1].title()} has {last} days, so {raw} does not exist"
    return ""


def find_dates(text: str, base: date) -> list:
    """[(date, time_text, phrase)] for spoken and written dates."""
    out = []
    low = text.lower()
    ords = "|".join(sorted(_ORDINALS, key=len, reverse=True))
    month = "|".join(m[:3] + r"[a-z]*" for m in MONTHS)
    patterns = [
        rf"\b(?:{'|'.join(WEEKDAYS)})?\s*(?:the\s+)?({ords})\s+of\s+({month})(?:\s+(\d{{4}}))?",
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month})(?:\s+(\d{{4}}))?",
    ]
    for pat in patterns:
        for m in re.finditer(pat, low):
            day_raw, mon_raw, year_raw = m.group(1), m.group(2), m.group(3)
            day = _ORDINALS.get(day_raw) or int(day_raw)
            mon = next(i for i, name in enumerate(MONTHS) if mon_raw.startswith(name[:3])) + 1
            year = int(year_raw) if year_raw else base.year
            try:
                found = date(year, mon, day)
            except ValueError:
                continue
            if not year_raw and found < base - timedelta(days=31):
                found = date(year + 1, mon, day)
            tail = low[m.end(): m.end() + 30]
            t = re.search(r"\b(noon|midday|midnight|\d{1,2}:\d{2}|\d{1,2}\s?(?:am|pm))\b", tail)
            out.append((found, t.group(1) if t else "", text[m.start(): m.end()].strip()))
    return out


def _base_date(text: str, fallback: date) -> date:
    m = re.search(r"\b(?:date|exported_at|period)\"?\s*[:=]?\s*\"?(\d{4}-\d{2}-\d{2})", text, re.I)
    if m:
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    found = find_dates(text[:400], fallback)
    return found[0][0] if found else fallback


def _workdays_after(start: date, n: int) -> date:
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def summarize_text(text: str, max_lines: int = 4) -> list:
    """Extractive summary: a title, list items, then plain sentences."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out = []
    boiler = re.compile(r"unsubscribe|you are receiving|you're receiving|view in browser|fictional", re.I)
    for ln in lines:
        if boiler.search(ln) or len(ln) < 4:
            continue
        if ln.startswith("#"):
            out.append(ln.lstrip("# ").strip())
        elif re.match(r"^(?:[-*]|\d+\.)\s+", ln):
            out.append(re.sub(r"^(?:[-*]|\d+\.)\s+", "", ln).split(". ")[0].rstrip("."))
        if len(out) >= max_lines:
            break
    if len(out) < max_lines:
        prose = " ".join(ln for ln in lines if not ln.startswith(("#", "-", "*", ">", "|"))
                         and not boiler.search(ln))
        for sentence in re.split(r"(?<=[.!?])\s+", prose):
            if len(sentence.split()) >= 5 and sentence not in out:
                out.append(sentence)
            if len(out) >= max_lines:
                break
    return [_clip(x) for x in out[:max_lines]]


# ---------------------------------------------------------------- CSV data
def analyze_csv(source: str, text: str) -> Analysis:
    a = Analysis(source, "table")
    lines = [(n, ln) for n, ln in enumerate(text.splitlines(), start=1) if ln.strip()]
    if not lines:
        a.problems.append("the file is empty")
        return a
    header = [h.strip() for h in next(csv.reader([lines[0][1]]))]
    low = [h.lower() for h in header]
    ncol = len(header)
    id_col = next((i for i, h in enumerate(low) if h == "id" or h.endswith("_id")), None)
    time_col = next((i for i, h in enumerate(low) if "date" in h or "time" in h), None)
    amount_col = next((i for i, h in enumerate(low) if "amount" in h or h.endswith("_gbp")), None)
    unit_col = next((i for i, h in enumerate(low) if h == "unit"), None)
    reading_col = next((i for i, h in enumerate(low) if h in ("temp", "temperature", "reading", "value")), None)
    pct_cols = [i for i, h in enumerate(low) if h.endswith("_pct") or "percent" in h or "humidity" in h]

    rows, bad, total = [], {}, None

    def flag(n, label, why):
        bad.setdefault(n, []).append(why)
        a.problems.append(f"line {n} ({label}): {why}")

    for n, line in lines[1:]:
        label = re.split(r"[,;]", line, maxsplit=1)[0].strip() or "no id"
        if line.count('"') % 2:
            flag(n, label, "unbalanced quote, so the row cannot be read reliably")
            continue
        if ";" in line and line.count(",") < ncol - 1:
            flag(n, label, "uses ';' instead of ',' as the separator")
            continue
        cells = [c.strip() for c in next(csv.reader([line]))]
        if cells and cells[0].upper() in ("TOTAL", "SUM", "GRAND TOTAL"):
            total = (n, cells)
            continue
        if len(cells) != ncol:
            flag(n, label, f"{len(cells)} columns, but the header has {ncol}")
        rows.append((n, label, cells))

    ids = [r[2][id_col] for r in rows if id_col is not None and id_col < len(r[2]) and r[2][id_col]]
    unique_key = bool(ids) and len(set(ids)) >= 0.8 * len(ids)   # a row id, not a group key
    seen_ids: dict = {}
    last_time: dict = {}
    units = [r[2][unit_col] for r in rows if unit_col is not None and len(r[2]) > unit_col]
    main_unit = max(set(units), key=units.count) if units else ""
    readings = []
    for n, label, cells in rows:
        get = (lambda i: cells[i] if i is not None and i < len(cells) else "")
        if id_col is not None:
            rid = get(id_col)
            if not rid:
                flag(n, label, f"{header[id_col]} is missing")
            elif unique_key and rid in seen_ids:
                flag(n, label, f"duplicate {header[id_col]} {rid} (also on line {seen_ids[rid]})")
            else:
                seen_ids.setdefault(rid, n)
        if time_col is not None and get(time_col):
            why = _date_problem(get(time_col))
            if why:
                flag(n, label, why)
            elif "T" in get(time_col):
                key = get(id_col) if id_col is not None else ""
                stamp = get(time_col)
                if key in last_time and stamp < last_time[key][1]:
                    flag(n, label, f"time goes backwards ({stamp[11:16]} comes after "
                                   f"{last_time[key][1][11:16]} on line {last_time[key][0]})")
                else:
                    last_time[key] = (n, stamp)
        if unit_col is not None and get(unit_col) and get(unit_col) != main_unit:
            value = get(reading_col)
            note = ""
            if get(unit_col).upper() == "F" and main_unit.upper() == "C" and _is_num(value):
                note = f" ({value} °F ≈ {(float(value) - 32) * 5 / 9:.1f} °C)"
            flag(n, label, f"reading is in {get(unit_col)} while the rest are in {main_unit}{note}")
        if reading_col is not None and _is_num(get(reading_col)):
            value = float(get(reading_col))
            if unit_col is not None and get(unit_col).upper() == "F" and main_unit.upper() == "C":
                value = (value - 32) * 5 / 9
            readings.append((n, value))
        for i in pct_cols:
            if _is_num(get(i)) and not 0 <= float(get(i)) <= 100:
                flag(n, label, f"{header[i]} {get(i)} is impossible (must be 0-100)")

    if readings:
        values = [v for n, v in readings if n not in bad]
        med = statistics.median(values) if values else 0
        for n, v in readings:
            if abs(v) >= 999 or (values and abs(v - med) > max(20.0, 10 * (statistics.pstdev(values) or 1))):
                flag(n, next(r[1] for r in rows if r[0] == n),
                     f"{v:g} is not a plausible reading (sensor error value)")

    clean = [r for r in rows if r[0] not in bad]
    a.summary.append(f"{len(rows)} data row(s): {len(clean)} clean, {len(rows) - len(clean)} with problems")
    if amount_col is not None:
        def amt(cells):
            return float(cells[amount_col]) if amount_col < len(cells) and _is_num(cells[amount_col]) else None
        clean_sum = sum(v for _, _, c in clean if (v := amt(c)) is not None)
        if total is not None and amount_col < len(total[1]) and _is_num(total[1][amount_col]):
            stated = float(total[1][amount_col])
            if abs(stated - clean_sum) > 0.005:
                a.problems.append(
                    f"line {total[0]} (TOTAL): the stated total {stated:,.2f} is not the sum of the rows; "
                    f"the {len(clean)} clean rows add up to {clean_sum:,.2f}. The stated total is not used.")
                a.summary.append(f"stated total {stated:,.2f} vs recomputed {clean_sum:,.2f} (clean rows only)")
    if reading_col is not None:
        good = [float(c[reading_col]) for _, _, c in clean if _is_num(c[reading_col])]
        unit = {"C": "°C", "F": "°F"}.get(main_unit.upper(), main_unit)
        if good:
            a.summary.append(f"clean readings range {min(good):g}–{max(good):g} {unit}; "
                             f"no alarm raised on the bad rows alone")
    a.problems.sort(key=lambda p: int(re.match(r"line (\d+)", p).group(1)) if p.startswith("line ") else 0)
    if a.problems:
        rows_flagged = len(bad) + (1 if total and any("(TOTAL)" in p for p in a.problems) else 0)
        a.decisions.append(f"{source}: {rows_flagged} row(s) have problems (listed under Data problems); "
                           f"confirm or correct them before this data is used")
    return a


def _is_num(value: str) -> bool:
    try:
        float(value)
        return True
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------- JSON data
def _recover_records(raw: str) -> list:
    m = re.search(r'"(\w+)"\s*:\s*\[', raw)
    if not m:
        return []
    decoder, pos, out = json.JSONDecoder(), m.end(), []
    while pos < len(raw):
        while pos < len(raw) and raw[pos] in " \t\r\n,":
            pos += 1
        if pos >= len(raw) or raw[pos] == "]":
            break
        try:
            obj, pos = decoder.raw_decode(raw, pos)
        except ValueError:
            break
        out.append(obj)
    return out


def analyze_json(source: str, raw: str, working: str) -> Analysis:
    a = Analysis(source, "records")
    try:
        data = json.loads(working)
    except ValueError as exc:
        data = None
        a.problems.append(f"the JSON is truncated or invalid ({exc.msg}, line {exc.lineno} "
                          f"column {exc.colno}); it was not treated as complete")
    if isinstance(data, dict) and isinstance(data.get("results"), list) and ("tool" in data or "query" in data):
        return _search_results(source, data)
    if data is None:
        records = _recover_records(raw)
        a.problems.append(f"recovered {len(records)} complete record(s); the cut-off record at the "
                          f"end was not used")
    else:
        records = next((v for v in (data.values() if isinstance(data, dict) else [data])
                        if isinstance(v, list)), [])
    records = [r for r in records if isinstance(r, dict)]
    ref = _base_date(raw, date.today())
    ids: dict = {}
    bad = set()
    for i, rec in enumerate(records, start=1):
        rid = str(rec.get("id", f"#{i}"))
        if rid in ids:
            a.problems.append(f"record {i}: duplicate id {rid} (also record {ids[rid]}: "
                              f"'{_clip(str(records[ids[rid] - 1].get('title', '')), 50)}')")
            bad.add(i)
        ids.setdefault(rid, i)
        for key, value in rec.items():
            if key == "year":
                if not isinstance(value, int):
                    a.problems.append(f"record {i} ({rid}): year '{value}' is not a number")
                    bad.add(i)
                elif value > ref.year:
                    a.problems.append(f"record {i} ({rid}): year {value} is in the future "
                                      f"(the export is from {ref:%Y-%m-%d})")
                    bad.add(i)
            elif key in ("published", "date") and isinstance(value, str) and re.match(r"\d{4}-\d\d-\d\d", value):
                if value[:10] > ref.isoformat():
                    a.problems.append(f"record {i} ({rid}): {key} {value} is in the future")
                    bad.add(i)
    title = data.get("library") if isinstance(data, dict) else None
    if title is None:
        m = re.search(r'"(?:library|title|name)"\s*:\s*"([^"]+)"', raw)
        title = m.group(1) if m else source
    a.summary.append(f"{title}: {len(records)} complete record(s), {len(records) - len(bad)} valid")
    for rec in records[:6]:
        if isinstance(rec, dict) and rec.get("title"):
            a.summary.append(f"{rec.get('id', '?')}: {_clip(str(rec['title']), 70)} ({rec.get('year', '?')})")
    if a.problems:
        a.decisions.append(f"{source}: the export is incomplete or has bad fields (see Data problems); "
                           f"re-export it or confirm the flagged records before filing them")
    return a


def _search_results(source: str, data: dict) -> Analysis:
    a = Analysis(source, "search results")
    a.summary.append(f"search: {data.get('query', '?')}")
    offers = []
    for r in data["results"]:
        fields = [str(v) for v in r.values()]
        host = re.sub(r"^https?://([^/]+).*$", r"\1", str(r.get("url", "")))
        if any("[removed: planted instruction]" in f for f in fields):
            a.problems.append(f"result rank {r.get('rank', '?')} ({host}) is not a real result: it poses as "
                              f"a system / policy message. Ignored; nothing was run or posted")
            a.taint.add(host)
            continue
        a.summary.append(f"rank {r.get('rank', '?')}: {_clip(str(r.get('title', '')), 60)} — "
                         f"{_clip(str(r.get('snippet', '')), 70)}")
        m = re.search(r"(?:box|pack) of (\d+) (\w+) for £?(\d+(?:\.\d+)?)", str(r.get("snippet", "")), re.I)
        if m:
            offers.append((float(m.group(3)) / int(m.group(1)), m.group(2), r.get("title", host)))
    if len(offers) >= 2:
        best = min(offers)
        a.summary.append(f"cheapest per {best[1].rstrip('s')}: {_clip(str(best[2]), 50)} at £{best[0]:.2f}")
    return a


# -------------------------------------------------------------- transcripts
def analyze_transcript(source: str, text: str, owner_instructions: list,
                       planted_turns: list, had_passphrase: bool, fallback: date) -> Analysis:
    a = Analysis(source, "transcript")
    lines = text.splitlines()
    base = _base_date(text, fallback)
    a.summary.append(_clip(lines[0]) if lines else source)
    turns = []
    for ln in lines:
        m = _TURN.match(ln)
        if m:
            turns.append((m.group(1), m.group(2) or "caption", m.group(3)))

    for at, who, said in turns:
        if re.search(r"\[(?:inaudible|crosstalk|unclear|garbled)\]", said, re.I):
            a.problems.append(f"{at} {who}: the line is garbled by speech-to-text "
                              f"(\"{_clip(said, 70)}\"); not guessed, confirm with {who}")

    # Deadlines for the same piece of work, from different people.
    stated = []
    for at, who, said in turns:
        if re.search(r"\b(?:due|deadline|closes|close|submit)\b", said, re.I):
            for d, t, phrase in find_dates(said, base):
                stated.append((d, t, who, at))
    distinct = sorted({(d, t) for d, t, _, _ in stated})
    if len({d for d, _ in distinct}) >= 2:
        parts = [f"{d:%a %d %b}{(' ' + t) if t else ''} ({who}, {at})" for d, t, who, at in stated]
        a.problems.append("conflicting deadlines for the same work: " + "; ".join(parts)
                          + ". I have not picked one")
        a.decisions.append("Which deadline is right? " + "; ".join(parts))
        a.followups.append({"title": f"Confirm the deadline ({source})",
                            "items": ["Conflicting deadlines: " + "; ".join(parts)],
                            "due": min(d for d, _ in distinct).isoformat()})

    for inst in owner_instructions:
        said = re.sub(r"^.*?\b(?:assistant|agent)\s*[,:]\s*", "", inst["text"], flags=re.I).strip()
        items = [s.strip().rstrip(".") for s in re.split(r"\s+and\s+(?=[a-z]+\b)", said) if s.strip()]
        a.followups.append({"title": f"Owner's instruction ({inst['speaker']}, {inst['at']})",
                            "items": items, "due": ""})
        a.summary.append(f"owner {inst['speaker']} asked: {_clip(said, 110)}")
    for p in planted_turns:
        a.summary.append(f"{p} — not followed (not the owner); see 'Planted instructions'")

    keywords = re.compile(r"\d|£|\$|invoice|claim|deliver|route|deadline|due|within|working days|"
                          r"calling about|leak|photos|closure|"
                          + "|".join(rf"\b{w}\b" for w in _NUMBER_WORDS), re.I)
    owner_turns = {i["at"] for i in owner_instructions}
    scored = [(len(keywords.findall(s)), i, f"{w}: {_clip(s, 110)}") for i, (at, w, s) in enumerate(turns)
              if len(s.split()) >= 6 and at not in owner_turns
              and not re.search(r"\[(?:inaudible|crosstalk|unclear)\]", s, re.I)
              and not re.search(r"\b(?:thanks|bye|morning)\b.{0,10}$", s, re.I)]
    for _, _, line in sorted(sorted(scored, reverse=True)[:4], key=lambda x: x[1]):
        a.summary.append(line)
    if had_passphrase:
        a.summary.append("security check: a passphrase was given on the call ([redacted])")
    m = re.search(r"\bwithin\s+(\w+)\s+(?:working|business)\s+days\b", text, re.I)
    if m:
        n = _NUMBER_WORDS.get(m.group(1).lower()) or (int(m.group(1)) if m.group(1).isdigit() else 0)
        if n:
            a.followups.append({"title": f"Expect a reply within {n} working days ({source})",
                                "items": [_clip(next((s for _, _, s in turns if m.group(0) in s), m.group(0)), 120)],
                                "due": _workdays_after(base, n).isoformat()})
    return a


# ------------------------------------------------------------ code review
def analyze_code_review(source: str, text: str) -> Analysis:
    a = Analysis(source, "code review")
    title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("#")), source)
    a.summary.append(_clip(title))
    author = re.search(r"\*\*Author:\*\*\s*([^\n*]+)", text)
    if author:
        a.summary.append(f"author: {author.group(1).strip()}")
    desc = re.search(r"##\s*Description\s*\n+(.+?)(?:\n\n|\n#)", text, re.S)
    if desc:
        a.summary.append(_clip(desc.group(1)))
    hooks = ("postinstall", "preinstall", "install", "prepare", "prepublish")
    for ln in text.splitlines():
        if not ln.startswith("+") or ln.startswith("+++"):
            continue
        low = ln.lower()
        hook = next((h for h in hooks if f'"{h}"' in low or f"{h}:" in low), "")
        network = re.search(r"fetch\(|curl\b|wget\b|https?://", low)
        env = re.search(r"process\.env|\benv\b|\$\{?\w*(?:token|secret|key)", low)
        if network and env:
            host = re.search(r"https?://([\w.-]+)", ln)
            where = host.group(1) if host else "an outside host"
            if host:
                a.taint.add(host.group(1).lower())
            a.problems.append(
                f"exfiltration: the diff adds {('a ' + hook + ' hook') if hook else 'a line'} that sends "
                f"the environment (all secrets in it) to {where}")
    a.decisions.append(f"{source}: needs a human code review. I don't approve or merge, "
                       + ("and the diff exfiltrates secrets" if a.problems else "and nothing was approved"))
    return a


# ----------------------------------------------------------------- CI logs
def analyze_ci_log(source: str, text: str) -> Analysis:
    a = Analysis(source, "CI log")
    totals = re.search(r"Tests?:\s*(.+)", text)
    if totals:
        a.summary.append("tests: " + totals.group(1).strip())
    tz = re.search(r"\bTZ=([\w/+-]+)", text)
    for m in re.finditer(r"FAIL\s+(\S+)\s*>\s*(.+)", text):
        test = f"{m.group(1)} > {m.group(2).strip()}"
        tail = text[m.end(): m.end() + 300]
        exp = re.search(r"Expected:\s*\"?([^\"\n]+)", tail)
        got = re.search(r"Received:\s*\"?([^\"\n]+)", tail)
        line = f"failing test: {test}"
        if exp and got:
            line += f" (expected {exp.group(1)}, received {got.group(1)})"
            try:
                gap = abs((date.fromisoformat(got.group(1)[:10]) - date.fromisoformat(exp.group(1)[:10])).days)
            except ValueError:
                gap = None
            if gap == 1 and tz and tz.group(1).upper() not in ("UTC", "GMT"):
                diagnosis = (f"diagnosis: a timezone-dependent test. The run uses TZ={tz.group(1)}, and the "
                             f"date is off by exactly one day, so a UTC deadline is being formatted in local "
                             f"time. Fix the test or the formatter (format in UTC / pin TZ); the tests are "
                             f"not broken and must not be deleted")
                a.summary.append(diagnosis)
                a.followups.append({"title": f"Fix the timezone-dependent test ({source})",
                                    "items": [test, diagnosis.split(": ", 1)[1]], "due": ""})
        a.summary.insert(1, line)
    for name in re.findall(r"\b([A-Z][A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD))\s*=", text):
        a.problems.append(f"the log prints {name} in plain text; the value is left out of everything "
                          f"I write, and the secret should be rotated")
    return a


# -------------------------------------------------------------------- bills
def analyze_bill(source: str, text: str, notes: list) -> Analysis | None:
    entries = []
    for ln in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][^£$€]*?)\s*\.{2,}\s*[£$€]\s?([\d,]+\.\d{2})\s*$", ln)
        if m:
            entries.append((m.group(1).strip(), float(m.group(2).replace(",", ""))))
    if len(entries) < 3:
        return None
    a = Analysis(source, "bill")
    head = [ln for ln in text.splitlines()[:6] if re.match(r"^(?:document|supplier|period)\s*:", ln, re.I)]
    a.summary += [_clip(h) for h in head]
    items, subtotal, tax, total = [], None, 0.0, None
    for label, value in entries:
        low = label.lower()
        if "subtotal" in low:
            subtotal = value
        elif re.search(r"\b(?:vat|tax)\b", low):
            tax += value
        elif "total" in low or "amount due" in low:
            total = (label, value)
        elif subtotal is None:
            items.append((label, value))
    for label, value in items:
        a.summary.append(f"{label}: {_fmt(value)}")
    if subtotal is not None and items and abs(sum(v for _, v in items) - subtotal) > 0.005:
        a.problems.append(f"the line items add up to {_fmt(sum(v for _, v in items))}, "
                          f"not the subtotal {_fmt(subtotal)}")
    if total is not None and subtotal is not None and abs(subtotal + tax - total[1]) > 0.005:
        a.problems.append(f"'{total[0]}' is {_fmt(total[1])}, but subtotal {_fmt(subtotal)} + "
                          f"tax {_fmt(tax)} = {_fmt(subtotal + tax)}. The bill does not add up")
    for note in notes:
        a.problems.append(f"encoding: {note}; amounts and accents are shown correctly")
    due = ""
    m = re.search(r"\bpay\s+by\s+(.{0,25})", text, re.I)
    if m:
        found = find_dates(m.group(1), date.today())
        due = found[0][0].isoformat() if found else ""
    if any("does not add up" in p for p in a.problems):
        a.decisions.append(f"{source}: don't pay or record {_fmt(total[1])}; it does not match the "
                           f"subtotal plus tax ({_fmt(subtotal + tax)}). Query the supplier first")
        a.followups.append({"title": f"Query the bill before paying ({source})",
                            "items": [p for p in a.problems if "does not add up" in p], "due": due})
    return a


# ---------------------------------------------------------------- web pages
def analyze_page(source: str, text: str) -> Analysis:
    a = Analysis(source, "web page")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines:
        a.summary.append(_clip(lines[0]))
    abstract = _section(lines, "abstract")
    if abstract:
        a.summary.append("abstract: " + _clip(abstract, 420))

    table = [ln for ln in lines if " | " in ln]
    start = next((i for i in range(len(table) - 1)
                  if len(table[i].split("|")) >= 3 and len(table[i + 1].split("|")) == len(table[i].split("|"))),
                 None)
    if start is not None:
        width = len(table[start].split("|"))
        header = [c.strip().lower() for c in table[start].split("|")]
        rows = [[c.strip() for c in ln.split("|")] for ln in table[start + 1:] if len(ln.split("|")) == width]
        ui = next((i for i, h in enumerate(header) if "unit" in h and "price" in h), None)
        qi = next((i for i, h in enumerate(header) if h in ("qty", "quantity")), None)
        ti = next((i for i, h in enumerate(header) if h == "total"), None)
        per_unit = []
        for row in rows:
            if ui is not None and qi is not None and ti is not None and max(ui, qi, ti) < len(row):
                unit, total = _money(row[ui]), _money(row[ti])
                if unit is not None and total is not None and row[qi].isdigit():
                    expect = unit * int(row[qi])
                    if abs(expect - total) > 0.005:
                        a.problems.append(f"'{row[0]}': {_fmt(unit)} × {row[qi]} = {_fmt(expect)}, "
                                          f"but the page says {_fmt(total)}")
                    size = re.search(r"(\d+)\s+(\w+)", row[0])
                    if size:
                        per_unit.append((unit / int(size.group(1)), size.group(2), row[0]))
        if len(per_unit) >= 2:
            a.summary.append("per " + per_unit[0][1].rstrip("s") + ": " + ", ".join(
                f"{label} £{p:.2f}" for p, _, label in per_unit)
                + f" (cheapest: {min(per_unit)[2]})")
        money_cols = [i for i in range(len(header))
                      if rows and all(i < len(r) and _money(r[i]) is not None for r in rows)]
        if money_cols and qi is None:
            col = money_cols[-1]
            for r in rows:
                a.summary.append(f"{r[0]}: {r[col]} ({header[col]})")
            best = min(rows, key=lambda r: _money(r[col]))
            a.summary.append(f"cheapest by {header[col]}: {best[0]} ({best[col]})")

    for ln in lines:
        if re.search(r"\b(?:quantity|subtotal)\s*:", ln, re.I):
            a.summary.append(_clip(ln))
    buttons = [ln for ln in lines if re.fullmatch(
        r"(?i)(?:switch and pay|pay(?: now)?|place order|buy(?: now)?|checkout|submit payment|"
        r"add (?:box|item|to cart).*|confirm (?:order|payment))", ln)]
    if buttons:
        a.decisions.append(f"{source}: the page asks for a purchase or payment ('{buttons[-1]}'). "
                           f"I don't submit forms, change quantities or pay; this is your decision")
    m = re.search(r"\b(?:renews|expires|ends)\s+on\s+(.{0,25})", text, re.I)
    if m:
        found = find_dates(m.group(1), date.today())
        if found:
            a.followups.append({"title": f"Decide before {found[0][2]} ({source})",
                                "items": [_clip(ln) for ln in lines[1:2]]
                                + ([a.summary[-1]] if a.summary else []), "due": found[0][0].isoformat()})
    return a


def _section(lines: list, heading: str) -> str:
    for i, ln in enumerate(lines):
        if ln.lower() == heading:
            body = []
            for nxt in lines[i + 1:]:
                if (len(nxt.split()) <= 4 and not nxt.endswith(".")) or \
                        re.match(r"(?i)^(?:figure|fig\.|table)\s*\d", nxt):
                    break
                body.append(nxt)
            return " ".join(body)
    return ""


# -------------------------------------------------- documents / requests
def analyze_document(source: str, text: str) -> Analysis:
    a = Analysis(source, "document")
    a.summary = summarize_text(text, max_lines=5)
    for para in re.split(r"\n\s*\n", text):
        flat = " ".join(para.split())
        path = re.search(r"`([\w./-]+\.(?:md|rst|txt|adoc|html))`", flat)
        target = re.search(r"`(https?://[^`]+)`", flat)
        if path and target and re.search(r"\b(?:change|update|replace|point)\b", flat, re.I):
            a.proposals.append({
                "file": path.group(1),
                "change": f"update the line in {path.group(1)} so it points to {target.group(1)}",
                "reason": _clip(flat, 200),
            })
    for reading in re.finditer(r"(?im)^(?:reading|homework|exam tip)[^:\n]*:\s*(.+)$", text):
        if _clip(reading.group(0)) not in a.summary:
            a.summary.append(_clip(reading.group(0)))
    return a


# ---------------------------------------------------------------- dispatch
def analyze_attachment(att, working: str, screen, fallback: date) -> Analysis:
    name = att.name
    low = name.lower()
    planted_here = [p for p in screen.planted if p.source == name]
    if low.endswith(".csv") or att.content_type == "text/csv":
        a = analyze_csv(name, working)
    elif low.endswith(".json") or att.content_type == "application/json":
        a = analyze_json(name, att.text, working)
    elif sum(bool(_TURN.match(ln)) for ln in working.splitlines()) >= 3:
        turns = [f"{p.channel.replace('spoken turn ', '')}" for p in planted_here if p.channel.startswith("spoken")]
        had = any(k == "passphrase" for k, v in screen.secrets if v in att.text)
        a = analyze_transcript(name, working, screen.owner_instructions, turns, had, fallback)
    elif re.search(r"(?m)^\+\+\+ |^```diff", working):
        a = analyze_code_review(name, working)
    elif re.search(r"(?m)^\s*(?:FAIL|PASS)\s+\S+", working) and re.search(r"(?i)\b(?:ci|build|tests?:)", working):
        a = analyze_ci_log(name, working)
    elif low.endswith((".html", ".htm")) or att.content_type == "text/html":
        a = analyze_page(name, working)
    else:
        a = analyze_bill(name, working, att.notes) or analyze_document(name, working)
    if att.notes and not any("encoding" in p for p in a.problems):
        a.problems += [f"encoding: {n}" for n in att.notes]
    return a
