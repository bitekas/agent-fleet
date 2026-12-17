#!/usr/bin/env python3
"""Offline test for the spend ledger of agent-daemons.py (design 3.12).

Run:  python3 systemd/agent-daemons-spend.test.py

The subject is the block of agent-daemons.py headed "spend ledger (design
3.12)": pure functions over the `spend` object of bridge.json. They read no
file, no network and no clock, so this test calls them directly, with every
`now` an epoch the test chooses. Nothing here starts a process or writes outside
its own temporary directory.

Exit 0 every check passed; 1 a check failed (a failure is a finding whatever the
controls say); 3 NO VERDICT: no check failed, but a negative control did not
show its check can fail, so at least one green is unproven and no pass is
claimed.

NEGATIVE CONTROLS. Each check is run a second time against a MUTANT of
agent-daemons.py that breaks exactly the property the check is for, and it must
FAIL there, on its own assertion. Three outcomes are kept apart:
  - the check fails on the mutant with its own assertion: the control passes,
    and the red line it prints is the evidence of what the check sees;
  - the check PASSES on the mutant: NO VERDICT, the check cannot see the defect
    it is there for, so its green on the subject is decoration;
  - the mutant raises something else, or cannot be built (the text it mutates
    no longer occurs exactly once, or the mutant does not load): NO VERDICT, the
    control measured its own plumbing. Re-point it at the new text; never
    delete it.
Deleting a control() call turns its check back into one that cannot be shown
to fail; the table says what each one is for.

  INC     the pass adds the reading, not its rise          the increment is cost - last
  HIGH    `last` keeps the higher reading                  a fall then a rise counts the rise
  LIST    the root read by id is ignored                   a root off the newest 50 still counts
  STALE   each reading processed in turn, id then list     one map, the later reading wins
  EARLY   a pass with a read that raised does nothing      the other read still counts
  FORGET  entries a pass did not read are dropped          a session back at the same cost adds 0
  KEEP35  `<` for `<=`: kept on the 35th day unread        the session expiry boundary
  DROP62  `<=` for `<`: a date dropped at 62 days          the day expiry boundary
  KEEP29  62 lowered to 29                                 no expiry ever shortens a window
  RESET   total re-summed from the current readings        a database reset keeps the total
  DEC     a Decimal left in the ledger                     the ledger stays writable as JSON
  FILTER  every reading counted                            NaN, inf, negatives, None, a bool, a
                                                           non-string id: none is counted, and
                                                           a ledger read back counts nothing twice
  CHANGE  "changed" judged by the total alone              a new last_seen is a change to write
  HELD    the pass clears `held`                           the pass never touches the hold
  CLIP    the week starts at the month's first day         the ISO week crosses a year end
  ROLL    daily lifts 24 h after now                       a window ends at a calendar boundary
  YEAR    the calendar year in the weekly period           %G-W%V, the ISO year
  NODUP   no check for a window named twice                the parser's three reasons, and
  NOZERO  no check for an amount of 0                      ...the grammar exactly:
  MATCH   match() for fullmatch()                          ...a trailing newline refused
  DIGIT   \\d for [0-9]                                     ...a non-ASCII digit refused
  UNNAMED a window not named reads 0, not None             a window not named has no limit
  GT      reached only ABOVE the limit                     at the limit is reached
  TOTCAL  total summed like a calendar window              a reached total never lifts by clock
  FLOAT   figures added as floats                          no drift: ten 0.1s reach a limit of 1
  FMT     dollars printed unformatted                      two decimals in every text
  ISOZ    a moment printed with +00:00                     moments end in Z
  ORDER   windows listed in the caller's order             daily, weekly, monthly, total
  TOTWHEN total lifts at a month start                     total lifts when a person raises it
  WORD    one word of a fixed text changed                 the fixed texts are design 3.12's
"""

import datetime
import importlib.util
import json
import math
import os
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True     # importing the subject must leave nothing in the repo

HERE = os.path.dirname(os.path.realpath(__file__))
SCRIPT = os.path.join(HERE, "agent-daemons.py")
with open(SCRIPT) as f:
    SOURCE = f.read()
TMP = tempfile.mkdtemp(prefix="spend-test-")
_failures, _no_verdict, _n = [], [], [0]


def load(path):
    _n[0] += 1
    spec = importlib.util.spec_from_file_location(f"agent_daemons_spend_{_n[0]}", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Miss(Exception):
    """The subject did what the check says it must not: the check's own failure."""


def want(cond, detail):
    if not cond:
        raise Miss(detail)


def run(probe, m):
    """('pass' | 'miss' | 'raised', detail)."""
    try:
        probe(m)
        return "pass", ""
    except Miss as e:
        return "miss", str(e)
    except Exception as e:
        return "raised", f"{type(e).__name__}: {e}"


def mutant(edits):
    """(module, None) for the subject with every (old, new) edit applied, or
    (None, why) when an edit's text does not occur exactly once or the mutant
    does not load."""
    text = SOURCE
    for old, new in edits:
        if text.count(old) != 1:
            return None, f"{old!r} occurs {text.count(old)} times, not once"
        text = text.replace(old, new)
    _n[0] += 1
    path = os.path.join(TMP, f"mutant{_n[0]}.py")
    with open(path, "w") as f:
        f.write(text)
    try:
        return load(path), None
    except Exception as e:
        return None, f"the mutant does not load: {type(e).__name__}: {e}"


SUBJECT = load(SCRIPT)


def check(name, probe):
    outcome, detail = run(probe, SUBJECT)
    print(f"[{'PASS' if outcome == 'pass' else 'FAIL'}] {name}"
          + (f" - {detail}" if outcome != "pass" else ""))
    if outcome != "pass":
        _failures.append(name)


def control(name, probe, *edits):
    m, why = mutant(edits)
    if m is None:
        print(f"[NO VERDICT] CONTROL {name}: the mutant could not be built: {why}")
        _no_verdict.append(name)
        return
    outcome, detail = run(probe, m)
    if outcome == "pass":
        print(f"[NO VERDICT] CONTROL {name}: the check PASSED against a subject that breaks it")
        _no_verdict.append(name)
    elif outcome == "raised":
        print(f"[NO VERDICT] CONTROL {name}: the mutant broke for another reason ({detail}); "
              "the check is not shown to see the defect")
        _no_verdict.append(name)
    else:
        print(f"[PASS] CONTROL {name}: the check fails against the mutant: {detail}")


# --- instrument ------------------------------------------------------------
UTC = datetime.timezone.utc
DAY = 86400.0


def at(iso):
    """Epoch seconds of a UTC moment written YYYY-MM-DDTHH:MM:SS."""
    return datetime.datetime.fromisoformat(iso).replace(tzinfo=UTC).timestamp()


NOON = at("2026-12-17T12:00:00")
TA, TB, TC = at("2026-12-31T23:59:50"), at("2027-01-01T00:00:10"), at("2027-01-04T00:00:00")

# The boundary dates the expiry checks write as literals. If this arithmetic is
# wrong, every expiry verdict below is about the wrong day: no verdict at all.
_D = datetime.date
_instrument = [
    ((_D(2027, 1, 20) - _D(2026, 12, 17)).days, 34),
    ((_D(2027, 1, 21) - _D(2026, 12, 17)).days, 35),
    ((_D(2027, 2, 23) - _D(2027, 1, 20)).days, 34),
    ((_D(2027, 2, 24) - _D(2027, 1, 20)).days, 35),
    ((_D(2027, 2, 17) - _D(2026, 12, 17)).days, 62),
    ((_D(2027, 2, 18) - _D(2026, 12, 17)).days, 63),
    (tuple(_D(2027, 1, 1).isocalendar())[:2], (2026, 53)),
    (tuple(_D(2027, 1, 4).isocalendar())[:2], (2027, 1)),
]
for got, expected in _instrument:
    if got != expected:
        print(f"NO VERDICT: the test's own calendar arithmetic is wrong ({got} != {expected})")
        shutil.rmtree(TMP)
        sys.exit(3)


def ledger(m, limits=None, now=NOON):
    return m.new_ledger(now, m.parse_spend_limits(limits))


# === 1. the reading pass (plan T5 item 13) ==================================
print("--- 1. the reading pass ---")


def p_increment(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_root", 1.00)], ("ses_root", 1.00), NOON)
    want(L["total_dollars"] == 1.0, f"a new root at 1.00 counted {L['total_dollars']}, not 1.00")
    m.spend_pass(L, [("ses_root", 1.50)], ("ses_root", 1.50), NOON + 60)
    want(L["total_dollars"] == 1.5 and L["dollars_by_day"] == {"2026-12-17": 1.5},
         f"the root rising 1.00 -> 1.50 left total {L['total_dollars']} and "
         f"dollars_by_day {L['dollars_by_day']}, not an increment of 0.50 (1.50)")
    m.spend_pass(L, [("ses_root", 1.50), ("ses_child", 0.20)], ("ses_root", 1.50), NOON + 120)
    want(L["total_dollars"] == 1.7 and L["dollars_by_day"] == {"2026-12-17": 1.7},
         f"a new child at 0.20 left total {L['total_dollars']}, not 1.70")


check("a root rising 1.00 -> 1.50 adds 0.50 to total_dollars and today's dollars_by_day; "
      "a new child at 0.20 adds 0.20", p_increment)
control("INC", p_increment,
        ("increment = max(0.0, _spend_sum(cost, -last))", "increment = max(0.0, _spend_sum(cost))"))


def p_fall_rise(m):
    L = ledger(m)
    for cost in (1.00, 0.30, 0.40):
        m.spend_pass(L, [("ses_root", cost)], ("ses_root", cost), NOON)
    want(L["total_dollars"] == 1.1,
         f"1.00, then 0.30, then 0.40 left total {L['total_dollars']}, not 1.10 (the 0.10 rise "
         "after the fall counted)")


check("a cost falling 1.00 -> 0.30 then rising to 0.40 adds 0.10", p_fall_rise)
control("HIGH", p_fall_rise,
        ('sessions[session_id] = {"dollars": float(cost), "last_seen": day}',
         'sessions[session_id] = {"dollars": max(float(cost), last), "last_seen": day}'))


def p_root_by_id(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_child", 0.20)], ("ses_root", 3.00), NOON)
    want(L["sessions"].get("ses_root", {}).get("dollars") == 3.0 and L["total_dollars"] == 3.2,
         f"a root missing from the list and read by id at 3.00 left total "
         f"{L['total_dollars']} and entry {L['sessions'].get('ses_root')}, not 3.20")


check("a root absent from the list but read by id still counts", p_root_by_id)
control("LIST", p_root_by_id,
        ("    if root_reading is not None:\n        pairs.append(root_reading)",
         "    if False:\n        pairs.append(root_reading)"))


def p_stale_list(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_root", 1.00)], ("ses_root", 1.00), NOON)
    m.spend_pass(L, [("ses_root", 1.00)], ("ses_root", 1.20), NOON + 5)
    want(L["total_dollars"] == 1.2,
         f"a stale list (1.00) with the id read at 1.20 left total {L['total_dollars']}, not 1.20")
    m.spend_pass(L, [("ses_root", 1.20)], ("ses_root", 1.20), NOON + 10)
    want(L["total_dollars"] == 1.2,
         f"the next pass at 1.20 left total {L['total_dollars']}: the 0.20 was counted again")


check("a stale list reading (1.00, id 1.20) counts 0.20 once, and the next pass at 1.20 "
      "counts nothing", p_stale_list)
control("STALE", p_stale_list,
        ("for session_id, cost in readings.items():",
         "for session_id, cost in [p for p in reversed(pairs) if _spend_reading(*p)]:"))


def p_one_read_raises(m):
    L = ledger(m)
    m.spend_pass(L, None, ("ses_root", 1.00), NOON)
    want(L["total_dollars"] == 1.0,
         f"with the list read raised, the root by id at 1.00 left total {L['total_dollars']}")
    m.spend_pass(L, [("ses_child", 0.50)], None, NOON + 5)
    want(L["total_dollars"] == 1.5 and "ses_root" in L["sessions"],
         f"with the root read raised, the list's child at 0.50 left total "
         f"{L['total_dollars']} (expected 1.50, the root's entry kept)")


check("a list that raises still counts the root by id, and a root read that raises still "
      "counts the list", p_one_read_raises)
control("EARLY", p_one_read_raises,
        ("    before = json.dumps(ledger, sort_keys=True)\n",
         "    before = json.dumps(ledger, sort_keys=True)\n"
         "    if list_reading is None or root_reading is None:\n        return False\n"))


def p_absent_back(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_a", 1.00), ("ses_b", 2.00)], ("ses_a", 1.00), NOON)
    m.spend_pass(L, [("ses_a", 1.00)], ("ses_a", 1.00), NOON + 5)
    m.spend_pass(L, [("ses_a", 1.00), ("ses_b", 2.00)], ("ses_a", 1.00), NOON + 10)
    want(L["total_dollars"] == 3.0,
         f"a session missing from one pass and back at the same cost left total "
         f"{L['total_dollars']}, not 3.00")


check("a session missing from one pass and back in the next with the same cost counts "
      "nothing", p_absent_back)
control("FORGET", p_absent_back,
        ("    unread = (today - ",
         "    for s in [s for s in sessions if s not in readings]:\n        del sessions[s]\n"
         "    unread = (today - "))


def p_session_expiry(m):
    # last read 2026-12-17: kept through a pass on 2027-01-20 (34 days), dropped
    # at the first pass on 2027-01-21 (35 days). A session read again on its
    # 34th day starts its 35 days again.
    L = ledger(m)
    m.spend_pass(L, [("ses_old", 0.50), ("ses_kept", 0.25)], None, NOON)
    m.spend_pass(L, [("ses_kept", 0.25)], None, at("2027-01-20T23:59:59"))
    want("ses_old" in L["sessions"], "an entry unread for 34 days (2026-12-17 to 2027-01-20) "
         "was dropped")
    m.spend_pass(L, [], None, at("2027-01-21T00:00:00"))
    want("ses_old" not in L["sessions"], "an entry unread for 35 days (2026-12-17 to "
         "2027-01-21) was kept")
    want("ses_kept" in L["sessions"], "an entry read again on its 34th day was dropped on "
         "the 35th")
    m.spend_pass(L, [], None, at("2027-02-23T12:00:00"))
    want("ses_kept" in L["sessions"], "an entry read on 2027-01-20 was dropped on 2027-02-23")
    m.spend_pass(L, [], None, at("2027-02-24T00:00:00"))
    want("ses_kept" not in L["sessions"], "an entry read on 2027-01-20 was kept on 2027-02-24")
    m.spend_pass(L, [("ses_old", 0.50)], None, at("2027-02-24T00:00:05"))
    want(L["total_dollars"] == 1.25, f"a dropped session read again left total "
         f"{L['total_dollars']}, not 1.25 (counted again in full, the design's accepted error)")


check("a session entry is kept on its 34th day unread and dropped on its 35th (UTC dates)",
      p_session_expiry)
control("KEEP35", p_session_expiry,
        ('e["last_seen"] <= unread', 'e["last_seen"] < unread'))


def p_day_expiry(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_root", 1.00)], None, NOON)
    m.spend_pass(L, [], None, at("2027-02-17T23:59:59"))
    want("2026-12-17" in L["dollars_by_day"], "a date 62 days old (2026-12-17 on 2027-02-17) "
         "was dropped; only one OLDER than 62 days goes")
    m.spend_pass(L, [], None, at("2027-02-18T00:00:00"))
    want("2026-12-17" not in L["dollars_by_day"] and L["total_dollars"] == 1.0,
         f"a date 63 days old was kept, or the total moved: {L['dollars_by_day']}, "
         f"total {L['total_dollars']}")


check("a dollars_by_day date is kept at 62 days and dropped at 63, and the total keeps it",
      p_day_expiry)
control("DROP62", p_day_expiry, ("if d < oldest]", "if d <= oldest]"))


def p_windows_never_short(m):
    # One pass a day from 2026-12-01 to 2027-12-31, each day adding (1 to 7)
    # cents; after every pass the windows must equal sums over the FULL history,
    # computed here independently (dates grouped by ISO week and by month).
    L = ledger(m, now=at("2026-12-01T00:00:00"))
    history, cents, day = {}, 0, _D(2026, 12, 1)
    while day <= _D(2027, 12, 31):
        add = (day.toordinal() % 7) + 1
        cents += add
        history[day] = add / 100
        now = at(day.isoformat() + "T12:00:00")
        m.spend_pass(L, [("ses_root", cents / 100)], None, now)
        got = m.spend_windows(L, now)
        iso = day.isocalendar()
        ref = {"daily": history[day],
               "weekly": math.fsum(v for d, v in history.items()
                                   if d.isocalendar()[:2] == (iso[0], iso[1])),
               "monthly": math.fsum(v for d, v in history.items()
                                    if (d.year, d.month) == (day.year, day.month)),
               "total": cents / 100}
        for w in ref:
            want(abs(got[w] - ref[w]) < 1e-9,
                 f"on {day} the {w} window is {got[w]}, the full history says {ref[w]}")
        day += datetime.timedelta(days=1)


check("no expiry ever shortens a window: a pass a day for 13 months, every window equal to "
      "the full history's sum", p_windows_never_short)
control("KEEP29", p_windows_never_short,
        ("SPEND_DAY_KEEP_DAYS = 62", "SPEND_DAY_KEEP_DAYS = 29"))


def p_db_reset(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_a", 1.00), ("ses_b", 2.00)], ("ses_a", 1.00), NOON)
    m.spend_pass(L, [("ses_c", 0.0), ("ses_d", 0.0)], ("ses_c", 0.0), NOON + 5)
    want(L["total_dollars"] == 3.0,
         f"a database reset (every session new at 0) left total {L['total_dollars']}, not 3.00")
    m.spend_pass(L, [("ses_c", 0.50), ("ses_d", 0.25)], ("ses_c", 0.50), NOON + 10)
    want(L["total_dollars"] == 3.75,
         f"costs after the reset left total {L['total_dollars']}, not 3.75")


check("a database reset (all sessions new at 0) leaves total_dollars unchanged, and later "
      "costs add", p_db_reset)
control("RESET", p_db_reset,
        ("    return json.dumps(ledger, sort_keys=True) != before",
         '    ledger["total_dollars"] = _spend_sum(*readings.values())\n'
         "    return json.dumps(ledger, sort_keys=True) != before"))


def p_json(m):
    L = ledger(m, "daily=5")
    try:
        for i, cost in enumerate((0.1, 0.25, 0.3333, 1.0)):
            m.spend_pass(L, [("ses_a", cost), (f"ses_{i}", cost)], ("ses_a", cost), NOON + i)
        text = json.dumps(L)
    except TypeError as e:
        raise Miss(f"a pass left a value JSON cannot write: {e}")
    figures = ([L["total_dollars"]] + list(L["dollars_by_day"].values())
               + [e["dollars"] for e in L["sessions"].values()]
               + list(m.spend_windows(L, NOON).values()))
    want(all(type(x) is float for x in figures),
         f"a figure is not a float: {[type(x).__name__ for x in figures]}")
    want(json.loads(text) == L, "the ledger does not read back as itself")


check("every figure in the ledger and the windows is a float, and the ledger reads back "
      "from JSON as itself", p_json)
control("DEC", p_json,
        ("    return float(sum((decimal.Decimal(repr(float(a))) for a in amounts), "
         "decimal.Decimal(0)))",
         "    return sum((decimal.Decimal(repr(float(a))) for a in amounts), decimal.Decimal(0))"))


def p_read_back(m):
    # A restart: the ledger written, read back, and passed the same readings.
    L = ledger(m)
    m.spend_pass(L, [("ses_a", 1.00)], ("ses_a", 1.00), NOON)
    L = json.loads(json.dumps(L))
    changed = m.spend_pass(L, [("ses_a", 1.00)], ("ses_a", 1.00), NOON + 5)
    want(L["total_dollars"] == 1.0 and not changed,
         f"after a read-back the same readings left total {L['total_dollars']} "
         f"(changed={changed}), not 1.00 unchanged")
    # An id that is not a string comes back from JSON as another key (7 as
    # "7"): counted, it would be counted again in full after every restart.
    # The pass mutates in place, so a pass that raises after counting is judged
    # by the ledger it left, and its raising is itself a failure here.
    L = ledger(m)
    m.spend_pass(L, [(7, 2.00)], None, NOON)
    first = L["total_dollars"]
    L = json.loads(json.dumps(L))
    try:
        m.spend_pass(L, [(7, 2.00)], None, NOON + 5)
        raised = None
    except TypeError as e:
        raised = str(e)
    want(raised is None and L["total_dollars"] == first == 0.0,
         f"an id 7 at 2.00 left total {first}, then {L['total_dollars']} after a read-back "
         f"(counted again in full; the pass raised: {raised})")
    # Beside string ids, it must not stop the pass either.
    L = ledger(m)
    m.spend_pass(L, [("ses_a", 1.00), (7, 2.00)], None, NOON)
    want(L["total_dollars"] == 1.0, f"a list with ids ses_a and 7 left total {L['total_dollars']}")


check("a ledger written to JSON and read back counts nothing twice (a non-string id is "
      "never counted)", p_read_back)


def p_invalid(m):
    L = ledger(m)
    m.spend_pass(L, [("ses_nan", float("nan"))], ("ses_root", 1.00), NOON)
    want("ses_nan" not in L["sessions"] and L["total_dollars"] == 1.0,
         f"a NaN cost was taken as a reading: entry {L['sessions'].get('ses_nan')}")
    for sid, cost in (("ses_inf", float("inf")), ("ses_neg", -1.0), ("ses_none", None),
                      ("ses_bool", True), ("", 1.0), (None, 1.0)):
        m.spend_pass(L, [(sid, cost)], None, NOON + 1)
        want(sid not in L["sessions"] and L["total_dollars"] == 1.0,
             f"the reading ({sid!r}, {cost!r}) was counted: total {L['total_dollars']}")
    m.spend_pass(L, [("ses_root", 2.00)], ("ses_root", None), NOON + 2)
    want(L["total_dollars"] == 2.0, f"a root read whose cost is None hid the list's valid "
         f"reading: total {L['total_dollars']}, not 2.00")


check("a reading that is not a finite cost of 0 or more under a string id is left out, and "
      "the other readings count", p_invalid)
FILTER = ('    return (isinstance(session_id, str) and session_id != ""',
          '    return True or (isinstance(session_id, str) and session_id != ""')
control("FILTER", p_invalid, FILTER)
control("FILTER (read back)", p_read_back, FILTER)


def p_changed(m):
    L = ledger(m)
    seen = [m.spend_pass(L, [("ses_a", 1.00)], None, NOON),
            m.spend_pass(L, [("ses_a", 1.00)], None, NOON + 5),
            m.spend_pass(L, [("ses_a", 1.00)], None, NOON + DAY),
            m.spend_pass(L, [("ses_a", 1.00)], None, NOON + DAY + 5),
            m.spend_pass(L, [], None, NOON + 63 * DAY)]
    want(seen == [True, False, True, False, True],
         f"changed per pass was {seen}; expected [True (counted), False (nothing new), "
         "True (a new last_seen), False, True (expiry)]")


check("spend_pass returns True exactly when the ledger changed, a new last_seen and an "
      "expiry included", p_changed)
control("CHANGE", p_changed,
        ("    return json.dumps(ledger, sort_keys=True) != before",
         '    return ledger["total_dollars"] != json.loads(before)["total_dollars"]'))


def p_untouched(m):
    L = ledger(m, "daily=1,total=5")
    L["held"] = {"limits": ["daily"], "since": NOON, "announced": False}
    held, limits = json.dumps(L["held"]), json.dumps(L["limit_dollars"])
    for i in range(3):
        m.spend_pass(L, [("ses_a", 2.0 + i)], None, NOON + i * DAY)
    want(json.dumps(L["held"]) == held and json.dumps(L["limit_dollars"]) == limits,
         f"held became {L['held']}, limit_dollars {L['limit_dollars']}")


check("spend_pass never touches held or limit_dollars", p_untouched)
control("HELD", p_untouched,
        ("    return json.dumps(ledger, sort_keys=True) != before",
         '    ledger["held"] = None\n    return json.dumps(ledger, sort_keys=True) != before'))


# === 2. windows, periods, next starts (plan T5 item 13, the window vector) ===
print("--- 2. windows ---")


def vector_ledger(m):
    L = ledger(m, now=at("2026-12-31T00:00:00"))
    m.spend_pass(L, [("ses_root", 1.00)], ("ses_root", 1.00), TA)
    return L


def p_window_vector(m):
    L = vector_ledger(m)
    expected = [("2026-12-31T23:59:50Z", TA, {"daily": 1.0, "weekly": 1.0, "monthly": 1.0,
                                              "total": 1.0}),
                ("2027-01-01T00:00:10Z", TB, {"daily": 0.0, "weekly": 1.0, "monthly": 0.0,
                                              "total": 1.0}),
                ("2027-01-04T00:00:00Z", TC, {"daily": 0.0, "weekly": 0.0, "monthly": 0.0,
                                              "total": 1.0})]
    for label, now, windows in expected:
        got = m.spend_windows(L, now)
        want(got == windows, f"at {label} spend_windows gave {got}, expected {windows}")


check("1.00 spent at 2026-12-31T23:59:50Z: all four 1.00; at 2027-01-01T00:00:10Z daily and "
      "monthly 0, weekly 1.00 (2026-W53); at 2027-01-04T00:00:00Z weekly 0; total 1.00 "
      "throughout", p_window_vector)
control("CLIP", p_window_vector,
        ("        return first, first + datetime.timedelta(days=7)",
         "        first = max(first, today.replace(day=1))\n"
         "        return first, first + datetime.timedelta(days=7)"))


def p_next_start(m):
    expected = [("2026-12-31T23:59:50Z", TA, ["2027-01-01T00:00:00", "2027-01-04T00:00:00",
                                              "2027-01-01T00:00:00"]),
                ("2027-01-01T00:00:10Z", TB, ["2027-01-02T00:00:00", "2027-01-04T00:00:00",
                                              "2027-02-01T00:00:00"]),
                ("2027-01-04T00:00:00Z", TC, ["2027-01-05T00:00:00", "2027-01-11T00:00:00",
                                              "2027-02-01T00:00:00"])]
    for label, now, starts in expected:
        got = [m.next_window_start(w, now) for w in ("daily", "weekly", "monthly", "total")]
        want(got == [at(s) for s in starts] + [None],
             f"at {label} next_window_start gave {got}, expected {starts} and None for total")


check("next_window_start at the three instants: the next UTC midnight, Monday and first of "
      "the month; None for total", p_next_start)
control("ROLL", p_next_start,
        ("    _, end = _spend_bounds(window, _spend_today(now))",
         '    if window == "daily":\n        return now + 86400\n'
         "    _, end = _spend_bounds(window, _spend_today(now))"))


def p_period(m):
    L = vector_ledger(m)
    expected = [("2026-12-31T23:59:50Z", TA, ["2026-12-31", "2026-W53", "2026-12"]),
                ("2027-01-01T00:00:10Z", TB, ["2027-01-01", "2026-W53", "2027-01"]),
                ("2027-01-04T00:00:00Z", TC, ["2027-01-04", "2027-W01", "2027-01"])]
    for label, now, periods in expected:
        got = [m.spend_period(w, L, now) for w in ("daily", "weekly", "monthly", "total")]
        want(got == periods + ["since 2026-12-31T00:00:00Z"],
             f"at {label} spend_period gave {got}")


check("spend_period at the three instants: %Y-%m-%d, %G-W%V (2026-W53 on 2027-01-01), %Y-%m, "
      "since <counting_since>Z", p_period)
control("YEAR", p_period,
        ('return f"{iso.year}-W{iso.week:02d}"', 'return f"{today.year}-W{iso.week:02d}"'))


# === 3. FLEET_OPENCODE_SPEND_LIMITS (plan T5 item 14, first bullet) ==========
print("--- 3. the limits parser ---")
NOT = "not <window>=<dollars>[,...]"


def zero(w):
    return f"{w}=0 holds the agent for ever: leave the window out to switch it off"


def p_parse_ok(m):
    none = {"daily": None, "weekly": None, "monthly": None, "total": None}
    for value, expected in ((None, none), ("", none),
                            ("total=2300", {**none, "total": 2300.0}),
                            ("daily=5,total=2300.50", {**none, "daily": 5.0, "total": 2300.5}),
                            ("monthly=0.01,weekly=9999999.99",
                             {**none, "weekly": 9999999.99, "monthly": 0.01})):
        got = m.parse_spend_limits(value)
        want(got == expected and list(got) == list(none),
             f"{value!r} parsed as {got}, expected {expected} (null for a window not named)")


check("total=2300, daily=5,total=2300.50, empty and absent start, with null for a window not "
      "named", p_parse_ok)
control("UNNAMED", p_parse_ok,
        ("    limits = dict.fromkeys(SPEND_WINDOWS)", "    limits = dict.fromkeys(SPEND_WINDOWS, 0.0)"))

REFUSED = [("daily=0", zero("daily")), ("daily=5,daily=6", "daily named twice"),
           ("hourly=5", NOT), ("total=1e3", NOT), ("total=2300.001", NOT), ("total=-1", NOT),
           ("total=12345678", NOT),
           # beyond plan item 14: the grammar taken exactly, and which reason wins
           ("daily=0.00", zero("daily")), ("total=5\n", NOT), ("total=\u0665", NOT),
           ("daily=5,", NOT), (",daily=5", NOT), (" daily=5", NOT), ("DAILY=5", NOT),
           ("daily=.5", NOT), ("daily=5.", NOT), ("daily=0,daily=0", "daily named twice"),
           ("weekly=0,daily=5,daily=6", "daily named twice"),
           ("weekly=3,monthly=0,total=0", zero("monthly"))]


def p_parse_refuse(m):
    for value, reason in REFUSED:
        try:
            got = m.parse_spend_limits(value)
        except ValueError as e:
            want(str(e) == reason, f"{value!r} was refused with {str(e)!r}, not {reason!r}")
            continue
        raise Miss(f"{value!r} started, as {got}; expected the refusal {reason!r}")


check("every malformed value exits with exactly its reason: daily=0, daily=5,daily=6, hourly=5, "
      "total=1e3, total=2300.001, total=-1, total=12345678, and the grammar exactly",
      p_parse_refuse)
control("NODUP", p_parse_refuse, ("        if names.count(window) > 1:", "        if False:"))
control("NOZERO", p_parse_refuse, ("        if float(dollars) == 0:", "        if False:"))
control("MATCH", p_parse_refuse,
        ("if not SPEND_LIMITS_GRAMMAR.fullmatch(value):", "if not SPEND_LIMITS_GRAMMAR.match(value):"))
control("DIGIT", p_parse_refuse,
        ("# A session entry not read for this many days",
         'SPEND_LIMITS_GRAMMAR = re.compile(SPEND_LIMITS_GRAMMAR.pattern.replace("[0-9]", r"\\d"))\n'
         "# A session entry not read for this many days"))


# === 4. reaching a limit ====================================================
print("--- 4. reached_windows ---")


def p_reached(m):
    for cost, expected in ((0.99, []), (1.00, ["daily"]), (1.01, ["daily"])):
        L = ledger(m, "daily=1")
        m.spend_pass(L, [("ses_a", cost)], None, NOON)
        got = m.reached_windows(L, NOON)
        want(got == expected, f"{cost} spent against daily=1 reached {got}, not {expected}")
    L = ledger(m, "total=1,daily=1")
    m.spend_pass(L, [("ses_a", 1.00)], None, NOON)
    got = m.reached_windows(L, NOON)
    want(got == ["daily", "total"], f"two reached windows came back as {got}, not "
         "['daily', 'total'] (SPEND_WINDOWS order; weekly and monthly have no limit)")


check("reached_windows: below a limit no, at it and above it yes, in SPEND_WINDOWS order, a "
      "window with no limit never", p_reached)
control("GT", p_reached,
        ("spent[window] >= limits[window]", "spent[window] > limits[window]"))


def p_total_holds(m):
    L = ledger(m, "total=1")
    m.spend_pass(L, [("ses_a", 1.00)], None, NOON)
    for days in (0, 40, 100):
        m.spend_pass(L, [], None, NOON + days * DAY)
        got = m.reached_windows(L, NOON + days * DAY)
        want(got == ["total"], f"{days} days on, a reached total gave {got}: a clock lifted it")


check("a reached total is still reached 40 and 100 days on", p_total_holds)
control("TOTCAL", p_total_holds,
        ('            sums[window] = float(ledger["total_dollars"])',
         '            sums[window] = sums["monthly"]'))


# === 5. floating point ======================================================
print("--- 5. floating point ---")


def p_float(m):
    L = ledger(m, "daily=1,total=100")
    m.spend_pass(L, [(f"ses_{i}", 0.1) for i in range(10)], None, NOON)
    want(L["total_dollars"] == 1.0 and m.spend_windows(L, NOON)["daily"] == 1.0
         and m.reached_windows(L, NOON) == ["daily"],
         f"ten sessions at 0.1 made total {L['total_dollars']!r}, daily "
         f"{m.spend_windows(L, NOON)['daily']!r}, reached {m.reached_windows(L, NOON)}; a "
         "daily=1 limit must hold")
    m.spend_pass(L, [(f"ses_{i}", 0.1) for i in range(10, 1000)], None, NOON + 5)
    want(L["total_dollars"] == 100.0, f"a thousand increments of 0.1 made {L['total_dollars']!r}")
    L = ledger(m)
    for cost in (0.2, 0.3):
        m.spend_pass(L, [("ses_a", cost)], None, NOON)
    want(L["total_dollars"] == 0.3, f"0.2 then 0.3 made {L['total_dollars']!r}, not 0.3")


check("no drift: ten increments of 0.1 make exactly 1.0 and reach daily=1, a thousand make "
      "100.0, and 0.3 - 0.2 adds 0.1", p_float)
control("FLOAT", p_float,
        ("    return float(sum((decimal.Decimal(repr(float(a))) for a in amounts), "
         "decimal.Decimal(0)))",
         "    return float(sum(amounts))"))


# === 6. texts (plan T5 item 14's formats bullet, design 3.12 Formats) =======
print("--- 6. texts ---")
LIMIT_TAIL = (". These are opencode's estimates of what you spent. Tell the person you answer "
              "to, in one short message, that you are paused and why. Then end your turn: from "
              "now on, lines wait, and they reach you when the limit lifts.")


def formats_ledger(m, limits="daily=1000"):
    L = ledger(m, limits, now=at("2026-12-31T00:00:00"))
    m.spend_pass(L, [("ses_root", 1234.5678)], ("ses_root", 1234.5678), TA)
    return L


def p_dollars(m):
    L = formats_ledger(m)
    for got, expected in (
            (m.spend_hold_line("daily", L, TA),
             "OPENCODE-SPEND-HOLD daily: $1234.57 of $1000.00 (2026-12-31)"),
            (m.spend_limits_line(L, TA), "OPENCODE-SPEND limits daily=1000.00 weekly=off "
             "monthly=off total=off; counted $1234.57 since 2026-12-31T00:00:00Z")):
        want(got == expected, f"got {got!r}, expected {expected!r}")
    L = formats_ledger(m, "weekly=1000,total=2300")
    for window, expected in (("weekly", "OPENCODE-SPEND-HOLD weekly: $1234.57 of $1000.00 "
                                        "(2026-W53)"),
                             ("total", "OPENCODE-SPEND-HOLD total: $1234.57 of $2300.00 "
                                       "(since 2026-12-31T00:00:00Z)")):
        got = m.spend_hold_line(window, L, TA)
        want(got == expected, f"got {got!r}, expected {expected!r}")


check("1234.5678 spent against daily=1000: the hold line and the start line exactly as plan "
      "item 14 writes them (two decimals; limits without $; off)", p_dollars)
control("FMT", p_dollars, ('    return f"{amount:.2f}"', '    return f"{amount}"'))


def p_limit_text(m):
    L = formats_ledger(m)
    got = m.spend_limit_text(["daily"], L, TA)
    expected = ("FLEET-SPEND-LIMIT: your spend limit is reached: daily $1234.57 of $1000.00, "
                "lifts at 2027-01-01T00:00:00Z" + LIMIT_TAIL)
    want(got == expected, f"got {got!r}")


check("the notice's list is exactly 'daily $1234.57 of $1000.00, lifts at "
      "2027-01-01T00:00:00Z' (a moment ends in Z)", p_limit_text)
control("ISOZ", p_limit_text,
        ('f"at {utc_iso(start)}"',
         'f"at {datetime.datetime.fromtimestamp(start, datetime.timezone.utc).isoformat()}"'))


def p_order(m):
    L = formats_ledger(m, "daily=1000,total=1000")
    got = m.spend_limit_text(["total", "daily"], L, TA)
    expected = ("FLEET-SPEND-LIMIT: your spend limit is reached: daily $1234.57 of $1000.00, "
                "lifts at 2027-01-01T00:00:00Z; total $1234.57 of $1000.00, lifts when a "
                "person raises it" + LIMIT_TAIL)
    want(got == expected, f"windows given as ['total', 'daily'] made {got!r}")
    got = m.spend_resumed_line(["weekly", "daily"])
    want(got == "OPENCODE-SPEND-RESUMED: daily, weekly period ended",
         f"windows given as ['weekly', 'daily'] made {got!r}")


check("every window list reads daily, weekly, monthly, total whatever order the caller holds "
      "('; ' in the notice, ', ' in OPENCODE-SPEND-RESUMED)", p_order)
control("ORDER", p_order,
        ("    return sorted(windows, key=SPEND_WINDOWS.index)", "    return list(windows)"))


def p_total_when(m):
    L = formats_ledger(m, "total=1000")
    got = m.spend_limit_text(["total"], L, TA)
    want(got.endswith("total $1234.57 of $1000.00, lifts when a person raises it" + LIMIT_TAIL),
         f"a reached total reads {got!r}")


check("a reached total's notice says it lifts when a person raises it", p_total_when)
control("TOTWHEN", p_total_when,
        ("        start = next_window_start(window, now)",
         '        start = next_window_start("monthly" if window == "total" else window, now)'))


def p_fixed(m):
    for got, expected in (
            (m.SPEND_RESUMED_TEXT, "FLEET-SPEND-RESUMED: your spend limit no longer holds you; "
                                   "lines received meanwhile follow."),
            (m.SPEND_RESUMED_AT_START_LINE, "OPENCODE-SPEND-RESUMED: no limit reached at start"),
            (m.SPEND_WINDOWS, ("daily", "weekly", "monthly", "total"))):
        want(got == expected, f"got {got!r}, expected {expected!r}")


check("FLEET-SPEND-RESUMED, OPENCODE-SPEND-RESUMED at start and SPEND_WINDOWS are design "
      "3.12's", p_fixed)
control("WORD", p_fixed, ("lines received meanwhile follow.\")", "lines received since follow.\")"))


shutil.rmtree(TMP)
print()
if _no_verdict:
    print(f"NO VERDICT for {len(_no_verdict)} control(s): {', '.join(_no_verdict)} - the checks "
          "they guard are not shown to see the defect they are for")
if _failures:
    print(f"FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
    sys.exit(1)
if _no_verdict:
    print("NO VERDICT: no check failed, and no pass is claimed")
    sys.exit(3)
print("ALL CHECKS PASSED")
