"""The numbers of the statistics page: everything that turns rows into numbers stands here, and nowhere else. dashboard.py hands them
over, and the page only draws them.

    numbers = Numbers(store.open_to_read(where), settings)      # reads the whole database once and keeps the sums of every day
    numbers.start()                                             # what the page needs once
    numbers.answer(first, last, chosen)                         # every number of these days
    numbers.behind("time", "review", first, last, chosen)       # the rows behind one number
    numbers.ticket(db, "7F3"); numbers.machines(db, first, last, points)

WHAT HOLDS FOR EVERY NUMBER
  * NOT RECORDED IS None AND NEVER 0. Each number has a first day, and what is copied has a last one. A day outside is None, a total
    is the sum of the days that were recorded, and `before` is None unless all the days before were.
  * A DAY THAT SOMEBODY SHOULD HAVE WRITTEN DOWN. While a finished ticket has no day of its merge, nobody knows what was finished before
    the first day that is written down. So its kind, task or bug, is recorded from that day on.
  * ONE LIST OF FACTS. A fact is (day, whose, part, value, more). The total, the parts, the bars, the days before and the list behind
    a number all come from the same facts, so they cannot say different things.
  * ONE END. No number knows anything after `until`, the time up to which the newest copy is complete.
  * WHOSE A ROW IS stands in one small number: its agent and its tickets. The tickets are a list, or () for no ticket on purpose, or
    None when nobody has said it.
  * A day goes from midnight to midnight in the zone of the settings, so two days a year have 23 or 25 hours.

IT HAS TO STAY SMALL. A year of our pace is 4 million rows, and the server may take 400 MB, also while it reads a new file beside the old
numbers. So each text is kept once, the rows are added up by day while they are read, what only the reading asks for is dropped on the
way, and what stays are flat lists of numbers.
"""
import marshal
import re
from array import array
from bisect import bisect_left, bisect_right
from datetime import UTC, date, datetime, timedelta
from itertools import accumulate, chain
from operator import add
from zoneinfo import ZoneInfo

import process_statistics as ps
import store

WEEKS_FROM = 60         # from so many days on, a bar stands for a week
LISTED = 1000           # rows behind one number; the page says how many more there are
LATE_SECONDS = 2 * 3600     # numbers older than this come from a copy that has stopped
WORKED_SECONDS = 5 * 60     # who was in a ticket's folder for less only passed by
STEP_MINUTES = 5            # between two looks at the machines
LINES_OF_CODE = ("implementation", "penetration testing", "e2e tests", "unit tests")
DOCUMENTS = "documents and plans"
# In the answers and the settings, "attack" and "attacks" are the security review and its tests. An install has the second in its settings.
KINDS_OF_WORK = ("planning", "implementation", "review", "repairs", "attack", "writing tests", "not recorded")
TOKENS_OF = {"planning": "plan", "implementation": "code", "repairs": "code", "review": "review", "attack": "tests", "writing tests": "tests"}
FINDERS = ("tester", "agent", "user")       # any other word in that field of the tracker counts as nobody's name
KINDS_OF_TESTS = ("e2e", "unit", "phones", "attacks", "other")
# What a minute of a ticket counts for: the first of these that is true. The three groups: a test runs, somebody works, why nothing happens.
MINUTES = ("e2e", "unit", "other", "building", "reviewing", "waiting for a place", "waiting for a person", "idle", "not recorded",
           "not started", "not counted yet", "finished", "waiting for a tester", "waiting for its update", "no step recorded", "waiting for an agent", "waiting for another ticket",
           "taken by the agent")
RUNS_TESTS, WORKS = (0, 1, 2), (3, 4)
# An idle minute of a ticket has a reason. An errand has none: no step says where it stands, and no agent owns it.
IDLE, TESTER, UPDATE, NO_STEP, AGENT, ANOTHER = 7, 12, 13, 14, 15, 16
LIES_STILL = {IDLE, TESTER, UPDATE, NO_STEP, AGENT, ANOTHER}
# An errand that an agent does itself: two commands say when it took it and when it was done, and not that it worked on it in every minute.
TAKEN = 17
UNDER_WAY = {*range(IDLE), TAKEN} | LIES_STILL
# The hours of all tickets, by the same words: where each stands among the numbers. Here every agent and every run counts by itself.
HOURS = {"building": ("time", [k for k in KINDS_OF_WORK if k not in ("review", "attack")]), "reviewing": ("time", ["review", "attack"]),
         "e2e": ("running", ["e2e"]), "unit": ("running", ["unit"]), "other": ("running", [k for k in KINDS_OF_TESTS if k not in ("e2e", "unit")]),
         "waiting for a place": ("waiting", None), "waiting for a person": ("blocked", None), "waiting for another agent": ("agents_wait", None)}
# What was filled in from the past counts from the day of its first row. Everything else began in the middle of a day, which was not
# recorded whole, so it counts from the next one.
FILLED_IN = {"tickets", "landed_lines", "releases", "store_releases", "account_switches", "logs"}
# Minutes between two moments at which the tasks in flight are counted: the first with which the chosen days have no more than so many moments
EVERY, MOST_MOMENTS = (1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440), 2880
STATUS_BITS = 5         # of a number that holds a status and a minute: 27 are left for the minutes since 1970, which is until the year 2225
RUN = 12                # numbers in one entry of a day's test runs; their places:
KEY, PHASE, RUNS, WAITED, RAN, FIRST, GREEN, REPEATS, SAVED, GONE, STOPPED, UNKNOWN = range(RUN)


# What a row of a ticket in progress holds of ticket()'s answer. No name and no words of a person: those are asked for one by one.
OF_A_TICKET = ("code", "now", "waits_for", "step", "last_at", "finished", "started_at", "start_recorded", "together_with", "leads", "hours_of_agents", "found", "size")


class NoNumbers(Exception):
    """Nobody has filled this database yet."""


class Names:
    """Each value once, and a small number for it."""

    def __init__(self):
        self.all, self.numbers = [], {}

    def __call__(self, value):
        n = self.numbers.get(value)
        if n is None:
            n = self.numbers[value] = len(self.all)
            self.all.append(value)
        return n


class Chosen:
    """The filters of one question to the server. Nothing chosen means everything."""

    def __init__(self, agents=(), versions=(), tickets=()):
        self.agents, self.versions, self.tickets = frozenset(agents), frozenset(versions), frozenset(tickets)
        self.any = bool(agents or versions or tickets)


def seconds(a, b):
    """Between two stored times, never less than 0."""
    d = datetime.fromisoformat(b) - datetime.fromisoformat(a)
    return max(0, d.days * 86400 + d.seconds)


def found_by(step):
    return "attack" if ps.parts(step)[0] == ps.SECURITY else "expert"


def minute_of_time(text):
    """A stored time as minutes since 1970 in UTC, the nearest full one."""
    return round(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp() / 60)


def moment_of(minute, first, every, count):
    """The first of these moments that isn't before this minute."""
    return max(0, min(count, -((first - minute) // every)))


def packed(pieces):
    """[(status, from which minute, up to before which one), ...] in a third of the room, because a year has millions of them. Each begins where the one
    before it ends, so the minute at which it begins and its status are enough, in one number, and at last the end."""
    return array("I", [*(a << STATUS_BITS | what for what, a, _ in pieces), *(b << STATUS_BITS for _, _, b in pieces[-1:])]).tobytes()


def unpacked(found):
    found = memoryview(found).cast("I")
    return ((x & (1 << STATUS_BITS) - 1, x >> STATUS_BITS, y >> STATUS_BITS) for x, y in zip(found, found[1:]))


def only_https(link):
    return link if link and re.match(r"https://[^\s]+\Z", link) else None


class Numbers:
    def __init__(self, db, settings):
        self.settings, self.zone = settings, ZoneInfo(settings["time_zone"])
        with store.reading(db):
            copies = {r["copied_table"]: r["complete_until"] for r in db.copies()}
            if not copies:
                raise NoNumbers()
            self.until, self.copied = max(copies.values()), copies
            self._days(db.first_recorded())
            self.names, self.keys = Names(), Names()
            self._tickets(db)
            self._waits(db)
            self._steps(db)
            self._test_runs(db)
            self._working_times(db)
            self._small(db)
            self._in_progress(db)
        self._numbers()

    # ---------------------------------------------------------------- days

    def _days(self, first):
        first["releases"] = min(filter(None, (first["server_releases"], first["store_releases"])), default=None)
        logs = self.settings["logs_begin"]
        first["logs"] = min(logs.values(), default=None)
        self.first_time = first
        known = [self.day_of(t) for t in first.values() if t]
        end = self.day_of(self.until)
        start = min([*known, end])
        self.days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
        self.midnights = [self.midnight(d) for d in self.days]
        self.first = {what: self._first_day(what, t) for what, t in first.items()}
        self.logs_first = {agent: self._first_day("logs", t) for agent, t in logs.items()}

    def day_of(self, text):
        """The day of a stored time in our zone. A day alone is one already."""
        if len(text) == 10:
            return date.fromisoformat(text)
        return datetime.fromisoformat(text).replace(tzinfo=UTC).astimezone(self.zone).date()

    def midnight(self, day):
        return datetime(day.year, day.month, day.day, tzinfo=self.zone).astimezone(UTC).strftime(ps.STAMP)

    def _first_day(self, what, text):
        if not text or text > self.until and len(text) > 10:
            return None
        n = self.index(text)
        if n == len(self.days):
            return None
        return n if what in FILLED_IN or self.midnights[n] == text else n + 1

    def index(self, text):
        """The place of its day in self.days. What lies before the first one gives less than 0, and what lies after `until` one more than the
        last, which no number counts: somebody can write down a day that hasn't come yet."""
        if len(text) == 19:
            return bisect_right(self.midnights, text) - 1 if text <= self.until else len(self.days)
        return min((date.fromisoformat(text) - self.days[0]).days, len(self.days))

    def is_finished(self, status, merged_at):
        return bool(self.if_it_came(merged_at)) or status in self.settings["finished_statuses"]

    def if_it_came(self, text):
        """A day that hasn't come yet says nothing."""
        return text if text and self.index(text) < len(self.days) else None

    def last_day(self, table):
        """The last day of which something is there."""
        return bisect_left(self.midnights, self.copied.get(table, self.until)) - 1

    def end_of(self, n):
        """When day n ends for these numbers."""
        return self.midnights[n + 1] if n + 1 < len(self.days) else self.until

    # ---------------------------------------------------------------- whose a row is

    def key(self, agent, codes):
        return self.keys((agent, codes))

    def of_work(self, work):
        """The key of a piece of work: the agent whose folder it is, and its tickets."""
        k = self.keys_of_work.get(work)
        if k is None:
            k = self.keys_of_work[work] = self.key(work.split("/", 1)[0] if work and "/" in work else None, self.tickets_of.get(work))
        return k

    def fits(self, chosen, by_agent_alone=False, without_ticket=False):
        """For each key, whether its rows count. A row of a work with two tickets counts if one of them fits."""
        def wanted(code):
            return (not chosen.tickets or code in chosen.tickets) and (not chosen.versions or self.tickets.get(code, {}).get("version") in chosen.versions)
        codes_matter = (chosen.tickets or chosen.versions) and not by_agent_alone and not without_ticket
        return bytearray((not chosen.agents or agent in chosen.agents) and (not without_ticket or not codes) and
                         (not codes_matter or any(map(wanted, codes or ()))) for agent, codes in self.keys.all)

    # ---------------------------------------------------------------- reading

    def _tickets(self, db):
        s, bug, dropped = self.settings, re.compile(self.settings["bug_code_pattern"]), re.compile(self.settings["dropped_name_pattern"])
        agents = {a.lower(): a for a in s["agents"]} | {name.lower(): a for a, name in s["agents"].items()}
        self.tickets, self.keys_of_work, self.page_of = {}, {}, {}
        for r in db.tickets():
            if r["code"]:
                self.page_of.setdefault(r["code"].upper(), r["notion_page_id"])
                self.tickets[r["code"]] = {"name": r["name"], "version": r["version"], "agent": agents.get((r["owner"] or "").strip().lower()),
                    "bug": bool(bug.search(r["code"])), "status": r["status"], "found_by": r["found_by"] if r["found_by"] in FINDERS else None, "asked_at": r["asked_at"], "merged_at": r["merged_at"],
                    "live_at": r["live_at"]}
        alike = {}      # one tuple for all folders of the same tickets
        self.tickets_of = {work: alike.setdefault(tuple(codes), tuple(dict.fromkeys(codes))) for work, codes in db.tickets_of_all_assignments().items()}
        # The same the other way round. ticket() is asked for every ticket of the past in every reading, so nothing in it may go over what
        # belongs to other tickets: that would take a hundred times as long when ten times as much is recorded. What it needs is sorted by
        # ticket while the rows are read, here and wherever a name ends with "_of_ticket".
        self.work_of_ticket = {}
        for work, codes in self.tickets_of.items():
            for code in codes:
                self.work_of_ticket.setdefault(code, []).append(work)
        self.small = {name: [] for name in ("tasks", "fixed", "reported", "accepted", "by_review", "blocked", "blocked_working", "agents_wait", "switches",
                                            "standstill", "found_after", "without_a_day", "no_number", "lost_logs", "no_working_hours")}
        for code, t in self.tickets.items():
            t["key"] = self.key(t["agent"], (code,))
        # A ticket that was dropped keeps its status, so it would be open for ever. It is in no number that counts tickets. What was worked on it stays.
        self.counted = {code: t for code, t in self.tickets.items() if not dropped.search(t["name"] or "")}
        for code, t in self.counted.items():
            k = t["key"]
            if t["merged_at"]:
                self._fact("fixed" if t["bug"] else "tasks", t["merged_at"], k, None if t["bug"] else t["version"] or "", 1)
            elif t["status"] in s["finished_statuses"]:
                self.small["without_a_day"].append((0, k, "bug" if t["bug"] else "task", 1, None))
            if t["bug"] and t["asked_at"]:
                self._fact("reported", t["asked_at"], k, t["found_by"] or "", 1)
                if t["found_by"] in ("tester", "user"):
                    self._fact("found_after", t["asked_at"], k, t["found_by"], 1)
        for name, bug in (("finished_tasks", False), ("finished_bugs", True)):
            written = [n for t in self.counted.values() if t["bug"] is bug and t["merged_at"] and (n := self.index(t["merged_at"])) < len(self.days)]
            whole = all(t["merged_at"] or t["status"] not in s["finished_statuses"] for t in self.counted.values() if t["bug"] is bug)
            self.first[name] = self.first["tickets"] if whole else max(0, min(written)) if written else None
        # What went live is a ticket and a release, so both have to be there
        self.first["live"] = max(self.first["releases"], self.first["tickets"]) if None not in (self.first["releases"], self.first["tickets"]) else None
        named = [self.index(t["asked_at"]) for t in self.counted.values() if t["bug"] and t["found_by"] and t["asked_at"]]
        self.first["finders"] = min(named, default=None)

    def _waits(self, db):
        """When a ticket waited for another one, and when it was at a tester, in minutes. The first is recorded and ends by itself when one of the two is
        finished. The second is a status of the tracker, known since the first copy that kept it."""
        statuses, testing = db.statuses(), (self.settings.get("waiting_for_a_tester") or {}).get("statuses", ())
        self.waits_of_ticket, self.at_a_tester = {}, {}     # {code: [(the other one, from, to, whether it goes on), ...]}, {code: [(from, to), ...]}
        for code, page in self.page_of.items():
            own = statuses.get(page, ())
            found = [(minute_of_time(a), minute_of_time(b)) for (a, status), (b, _) in zip(own, [*own[1:], (self.until, None)]) if status in testing and a < b]
            if found:
                self.at_a_tester[code] = found

        def finished_at(code, since):
            """The first that is known: the merge, the end of the merge's day, or the first copy since then that saw a finished status."""
            merged = self.tickets.get(code, {}).get("merged_at")
            if merged and len(merged) == 10:
                merged = self.midnight(date.fromisoformat(merged) + timedelta(days=1))
            return min(filter(None, (merged, next((at for at, status in statuses.get(self.page_of.get(code), ()) if at >= since and status in self.settings["finished_statuses"]), None))), default="~")
        for w in db.waits():
            code, other, begun = w["waiting_ticket_code"], w["awaited_ticket_code"], w["began_at"]
            end = min(w["ended_at"] or "~", finished_at(other, begun), finished_at(code, begun))
            if begun < min(end, self.until):
                self.waits_of_ticket.setdefault(code, []).append((other, minute_of_time(begun), minute_of_time(min(end, self.until)), end >= self.until))

    def _fact(self, name, at, key, part, value, more=None):
        n = self.index(at)
        if n < len(self.days) and at != self.until:
            self.small[name].append((n, key, part, value, more))

    def _steps(self, db):
        """Whose turn it was, from the steps, and what an expert said."""
        rows, self.work_steps, self.borrowed, kind_of = {}, {}, {}, {}
        for number, work, step, at, _, findings in db.every("steps", "step_id", "assignment", "step", "happened_at", "agent", "findings"):
            if (step := ps.CALLED.get(step)) and at < self.until:
                rows.setdefault(work, []).append((number, step, at))
                if step in ps.FINDINGS and findings != 0:
                    self._fact("by_review" if findings else "no_number", at, self.of_work(work), found_by(step), findings or 1)
        self.first_step = {work: own[0][2] for work, own in rows.items()}
        while rows:
            work, own = rows.popitem()
            own = [{"step_id": n, "step": step, "happened_at": at} for n, step, at in own]
            sent_back, turns = {"plan": False, "code": False}, []
            for r in own:
                subject, what = ps.parts(r["step"])
                if what == "declined":
                    sent_back[subject], kind = True, "repairs"
                elif what == "accepted":
                    sent_back[subject], kind = False, "implementation"
                    done = [ps.replay(own[:i])[subject].rounds for i in (own.index(r) + 1, self._last_yes(own, r))]
                    self._fact("accepted", r["happened_at"], self.of_work(work), subject, done[0] - done[1])
                elif what == "started":
                    kind = "repairs" if sent_back.get(subject) else {"plan": "planning", "code": "implementation", "tests": "writing tests", ps.SECURITY: "attack"}[subject]
                else:
                    kind = "planning" if subject == "plan" else "implementation"
                kind_of[r["step_id"]] = self.index(r["happened_at"]) << 40 | self.of_work(work) << 8 | KINDS_OF_WORK.index(kind)
                if what in ("started", "declined") and subject != ps.SECURITY or r["step"] == "plan accepted":
                    turns.append((r["happened_at"], KINDS_OF_WORK.index(kind)))
                elif r["step"] == "tests ready" and len(turns) > 1 and turns[-1][1] == KINDS_OF_WORK.index("writing tests"):
                    turns.append((r["happened_at"], turns[-2][1]))      # tests written beside the code: from here on it is the code again
            if turns:
                self.work_steps[work] = [*zip(*sorted(turns))]
        # Work that nobody gave its own steps stands under another kind. So these two kinds begin with the first such step, or with the
        # first of their rows where it is older.
        self.first_of_kind = {"tests": min((n >> 40 for n in kind_of.values() if n & 0xFF in (KINDS_OF_WORK.index("attack"), KINDS_OF_WORK.index("writing tests"))), default=None),
                              "writing tests": min((n >> 40 for n in kind_of.values() if n & 0xFF == KINDS_OF_WORK.index("writing tests")), default=None)}
        self.tokens, self.used, models = {}, {}, set()
        for number, model, role, *four in db.every("step_tokens", "step_id", "model", "role", *store.TOKENS):
            if number not in kind_of:
                continue
            place = kind_of[number]
            day, key, kind = place >> 40, place >> 8 & 0xFFFFFFFF, KINDS_OF_WORK[place & 0xFF]
            if four[0] is None:
                self.small["lost_logs"].append((day, key, None, 1, None))
                continue
            kind = {"expert": "review", ps.REVIEWER: "attack"}.get(ps.side_of(role), kind)
            if TOKENS_OF[kind] == "tests":
                self._begun("tests", day)
            new, written, read, out = (n or 0 for n in four)
            self.tokens.setdefault(day, array("q")).extend((key, self.names(TOKENS_OF[kind]), self.names(model or ""), new + written + out, read))
            models.add(model)
            for code in self.keys.all[key][1] or ():
                used = self.used.setdefault(code, [0, 0])
                used[0] += new + written + out
                used[1] += read

        self.models = sorted(filter(None, models))

    def _begun(self, kind, day):
        self.first_of_kind[kind] = day if self.first_of_kind[kind] is None else min(day, self.first_of_kind[kind])

    def _last_yes(self, own, accepted):
        """How many of these steps stand before the yes before this one, that one included."""
        before = [i for i, r in enumerate(own[:own.index(accepted)]) if r["step"] == accepted["step"]]
        return before[-1] + 1 if before else 0

    def _test_runs(self, db):
        """Every run belongs to the day on which it began. "The run before" is the last one with the same work and the same command that
        ended before this one joined the queue. The rows come in the order in which they joined, so of all that ended before, only the
        last one can still be it. A green one is the same as none. That keeps this short, however many runs a work has."""
        s, names, key = self.settings, self.names, self.key
        self.kind_of_phase = {names(p): kind for kind, phases in s["kinds_of_tests"].items() for p in phases}
        planted, runs, mids, until, tickets_of = {names(p) for p in s["planted_mistakes"]}, {}, self.midnights, self.until, self.tickets_of
        waiting, places, minute, day, tidied, said_of = {}, {}, "", 0, "", {}
        self.runs, self.tested, self.saved_of_ticket = runs, set(), {}      # {ticket: how many of its mistakes tests found}
        for work, phase, agent, joined, started, ended, code, mark, gone in db.every(
                "test_runs", "assignment", "phase", "agent", "joined_queue_at", "started_at", "ended_at", "exit_code", "command_fingerprint", "found_gone_at"):
            began = started or joined
            if began is None or began >= until:
                continue
            if work:
                self.tested.add(work)
            if began[:16] != minute:        # not the hour: in some zones the day begins at half past
                minute, day = began[:16], bisect_right(mids, began) - 1
            place = (day, agent, work, phase)
            i = places.get(place)
            entries = runs.get(day)
            if entries is None:
                entries = runs[day] = array("i")
                places = {p: n for p, n in places.items() if p[0] >= day - 2}      # an older day that comes again gets a second entry
            if i is None:
                i = places[place] = len(entries)
                entries.extend((key(agent, tickets_of.get(work)), names(phase), *[0] * (RUN - 2)))
            entries[i + RUNS] += 1
            if started is None:         # it never began: it waits, was stopped in the queue, or is gone
                if ended or not gone:
                    entries[i + WAITED] += seconds(joined, min(ended or until, until))
                entries[i + STOPPED if ended else i + GONE] += bool(ended or gone)
                continue
            if joined and joined != started:
                entries[i + WAITED] += seconds(joined, started)
            if ended is None:
                if gone:
                    entries[i + GONE] += 1
                else:
                    entries[i + RAN] += seconds(started, until)
                continue
            entries[i + RAN] += seconds(started, min(ended, until))
            said = said_of.get(code) or said_of.setdefault(code, ps.result_of(code))
            green = said == "green"
            if said == "no result" or phase in s["planted_mistakes"] or names(phase) in planted:
                continue
            if not work or not mark:
                entries[i + UNKNOWN] += 1       # nobody can say whether it is a repeated one
                continue
            others, last = waiting.get((work, mark), ()), None
            before = [o for o in others if o[0] <= joined]
            if before:
                last = max(before, key=lambda o: o[0])
                others = [o for o in others if o[0] > joined] + [last] * (not last[1])
            if last is None or last[1]:
                entries[i + FIRST] += 1
                entries[i + GREEN] += green
            else:
                entries[i + REPEATS] += 1
                if green and not last[4]:       # the red one before counts once, on its own day
                    last[4] = True
                    runs[last[2]][last[3] + SAVED] += 1
                    for one in tickets_of.get(work) or ():
                        self.saved_of_ticket[one] = self.saved_of_ticket.get(one, 0) + 1
            waiting[work, mark] = [*others, [ended, green, day, i, False]]
            if joined[:10] != tidied:           # once a day: green ones that ended long ago
                tidied = joined[:10]
                waiting = {k: o for k, o in waiting.items() if not all(x[1] and x[0] <= joined for x in o)}

    def _working_times(self, db):
        """Who worked comes first, the step second. Cut at midnight."""
        s, mids = self.settings, self.midnights
        review, attack, unknown = (KINDS_OF_WORK.index(k) for k in ("review", "attack", "not recorded"))
        reviewing, attacking, sums, first = set(s["reviewing_agent_kinds"]), set(s["attacking_agent_kinds"]), {}, {}
        self.without_a_folder = {}      # {helper: its hours that belong to no folder}
        self.together = {}      # {day: each stretch of work as its first minute, its last one and whose it is}
        for work, who, kind, a, b, agent in db.every("working_times", "assignment", "subagent_id", "agent_kind", "began_at", "ended_at", "agent"):
            b = min(b, self.until)
            if a >= b:
                continue
            if work and a < first.get(work, "~"):
                first[work] = a
            if not work:
                self.without_a_folder.setdefault(who, []).append({"agent_kind": kind, "subagent_id": who, "began_at": a, "ended_at": b, "agent": agent})
            key, turns = self.of_work(work), None if kind in reviewing or kind in attacking else self._turns(work)
            step, then = review if kind in reviewing else attack if kind in attacking else unknown, 0
            if turns:       # hours before the first step count as that step, and a step that begins in the middle takes what comes after it
                then = max(1, bisect_right(turns[0], a))
                step = turns[1][then - 1]
            day, began = bisect_right(mids, a) - 1, a
            while True:
                night = end = min(b, self.end_of(day))
                if turns and then < len(turns[0]) and turns[0][then] < night:
                    end = turns[0][then]
                if day >= 0:
                    k = day << 40 | key << 8 | step
                    sums[k] = sums.get(k, 0) + seconds(a, end)
                    if end == night:
                        self.together.setdefault(day, array("q")).append(self.minute_of(day, began) << 35 | self.minute_of(day, end) << 24 | key)
                if b <= end:
                    break
                a = end
                if end == night:
                    day += 1
                else:
                    step, then = turns[1][then], then + 1
        self.times, self.first_work = {}, first
        del self.work_steps, self.borrowed, self.keys_of_work       # a year has a hundred thousand folders, and nothing after this asks for them
        for k, n in sums.items():
            if KINDS_OF_WORK[k & 0xFF] == "writing tests":
                self._begun("writing tests", k >> 40)
            self.times.setdefault(k >> 40, array("i")).extend((k >> 8 & 0xFFFFFFFF, k & 0xFF, n))

    def minute_of(self, day, at):
        """The nearest full minute since midnight, and 0 for one before it. Where one stretch ends and the next begins it is the same for both, so nobody counts twice."""
        return (seconds(self.midnights[day], at) + 30) // 60

    def _turns(self, work):
        """The steps of its folder, or of the other folders of its ticket when it has none. What was worked out here stays apart from what
        was recorded, or a folder would hand on steps that it only got from another one, to tickets that have nothing to do with them."""
        if work in self.work_steps:
            return self.work_steps[work]
        codes = self.tickets_of.get(work) or ()
        if codes not in self.borrowed:
            others = {other for code in codes for other in self.work_of_ticket[code]}
            found = [turn for other in others if other in self.work_steps for turn in zip(*self.work_steps[other])]
            self.borrowed[codes] = [*zip(*sorted(found))] if found else None
        return self.borrowed[codes]

    def _small(self, db):
        s = self.settings
        self.lines, self.first_commit, self.lines_of_ticket, self.last_of_ticket = {}, {}, {}, {}
        for at, agent, work, codes, kind, added, removed in db.every(
                "landed_lines", "committed_at", "agent", "assignment", "ticket_codes", "kind", "lines_added", "lines_removed"):
            codes = tuple(dict.fromkeys(codes.split(", "))) if codes else self.tickets_of.get(work)
            for c in codes or ():       # those that it names, and where it names none those of its work
                self.first_commit[c] = min(at, self.first_commit.get(c, "~"))
                own = self.lines_of_ticket.setdefault(c, {"lines": 0, "documents": 0, "deleted": 0})
                if kind in LINES_OF_CODE:
                    own["lines"] += added or 0
                    own["deleted"] += removed or 0
                elif kind == DOCUMENTS:
                    own["documents"] += added or 0
                rank = kind == LINES_OF_CODE[0], at         # the last one with implementation, and where there is none the last of all
                self.last_of_ticket[c] = max(rank, self.last_of_ticket.get(c, rank))
            if at < self.until:
                self.lines.setdefault(self.index(at), array("i")).extend((self.key(work.split("/", 1)[0] if work else agent, codes), self.names(kind), added or 0, removed or 0))
        self.questions = []
        for q in db.questions():
            if q["asked_at"] >= self.until:
                continue
            end, key = self.waited_until(q), self.key(q["agent"], self.tickets_of.get(q["assignment"]))
            more = len(self.questions)
            person = "" if q["asked_agent"] else s["people"].get(q["person_chat_id"], "")
            self.questions.append({"asked_at": q["asked_at"], "ended_at": q["wait_ended_at"], "known_until": end, "seen": q["last_seen_in_blockers_at"], "person": person, "asked_agent": q["asked_agent"], "key": key,
                                   "link": self.message_link(q["question_address"])})
            for day, a, b in self._cut(q["asked_at"], end):
                self.small["agents_wait" if q["asked_agent"] else "blocked"].append((day, key, person, seconds(a, b), more))
            if q["asked_agent"]:
                continue
            if q["working_time_during_wait"] is None:
                self._fact("no_working_hours", q["asked_at"], key, person, 1, more)
                continue
            for x, y in ps.spans_of(q["working_time_during_wait"]):
                for day, a, b in self._cut(x.strftime(ps.STAMP), min(y.strftime(ps.STAMP), end)):
                    self.small["blocked_working"].append((day, key, person, seconds(a, b), more))
        self.still = db.standstills()
        for n, r in enumerate(self.still):
            end = min(r["went_on_at"] or self.until, self.until)
            if r["agent"] in self.logs_first:
                self._fact("standstill", r["account_used_up_at"], self.key(r["agent"], None), r["agent"], seconds(r["account_used_up_at"], end), n)
        self.switches = db.account_switches()
        for n, r in enumerate(self.switches):
            self._fact("switches", r["switched_at"], self.key(r["agent"], None), r["agent"], 1, n)
        self.releases = []
        for r in db.releases():
            live = {f: r[f] if r[f] and self.index(r[f]) < len(self.days) else None for f in ("server_live_at", "stores_live_at")}     # one can be planned
            if any(live.values()):
                self.releases.append(r | live | {"at": max(filter(None, live.values()))})

    def _in_progress(self, db):
        """The tickets that somebody has begun and nobody has finished, with what ticket() says about each: so a number here is the same one
        as in the ticket itself, and has one calculation. A ticket that makes ticket() fail costs its own row and nothing else, because
        without that no number of any section would come any more.

        And what was in flight: these and the finished ones that somebody worked on, and the errands, each with the pieces of its history."""
        at_work, self.first_step_of_ticket, self.first_work_of_ticket = {}, {}, {}
        for times, first_of in ((self.first_step, self.first_step_of_ticket), (self.first_work, self.first_work_of_ticket)):
            for work, at in times.items():
                for code in self.tickets_of.get(work) or ():
                    first_of[code] = min(at, first_of.get(code, "~"))
                    at_work.setdefault(code, set()).add(work.split("/", 1)[0])
        self.in_progress, self.not_worked_out = [], []      # (its keys, its row); what kind of mistake
        self.in_flight, self.not_drawn = [], []     # (its keys, its code, the names and the values of its row, its pieces as packed() keeps them, whether it is a finished ticket)
        self.tickets_of = {work: codes for work, codes in self.tickets_of.items() if codes}     # from here on nobody asks for the others, and a year has eighty thousand
        self.once = {}      # what many of them have: their keys, and the names in a row
        self.at_work_on = {}        # {agent: (the place in self.in_flight, from which minute, to which) ...}, all in one flat list
        for code in sorted(at_work.keys() & self.counted.keys()):
            over, keys = self.is_finished(self.tickets[code]["status"], self.tickets[code]["merged_at"]), [self.key(agent, (code,)) for agent in at_work[code]]
            try:
                t = self._ticket(db, code)
                if t["started_at"]:
                    self._in_flight(keys, {"code": code, "errand": None, "now": t["now"], "waits_for": [w[:3] for w in self.waits_of_ticket.get(code, ())], "agents": sorted(at_work[code] & self.settings["agents"].keys())}, t["history"], over, t["worked_by"])
                if t["started_at"] and not t["finished"]:
                    row, h = {k: t[k] for k in OF_A_TICKET}, t["history"]
                    row["history"] = h and {k: h[k] for k in ("all", "since_before", "questions_recorded", "questions_since", "results_recorded", "results_since")}
                    self.in_progress.append((keys, row))
            except Exception as e:
                (self.not_drawn if over else self.not_worked_out).append(type(e).__name__)
        self.in_progress.sort(key=lambda x: x[1]["last_at"], reverse=True)
        in_minute = {}
        # An errand is one of three: its folder, its helper who worked in none, or what its agent did itself. A line for something else has nothing to draw.
        for field, of, times in chain((("assignment", w, None) for w in sorted({*self.first_step, *self.first_work, *self.tested}) if not self.tickets_of.get(w)),
                                      (("subagent_id", who, t) for who, t in sorted(self.without_a_folder.items())), (("errand_id", n, None) for n in db.own_errands())):
            try:
                said = db.errand_of(field, of)
                row, history, worked = self._own_errand(said) if field == "errand_id" else self._errand(db, of if field == "assignment" else None, times, said)
                begun = minute_of_time(row["began_at"])
                in_minute[begun] = in_minute.get(begun, 0) + 1
                self._in_flight([self.key(next(iter(row["agents"]), None), ())], row | {"errand": f"~{begun}.{in_minute[begun]}"}, history, False, worked)
            except Exception as e:
                self.not_drawn.append(type(e).__name__)
        del self.first_step, self.first_work, self.tested, self.without_a_folder        # like those of _working_times()

    def _in_flight(self, keys, row, history, over, worked):
        """The values of its row are kept as bytes, and of its sums those that aren't 0: a tenth of what it takes as a dict. A year has tens of thousands of
        them, and most answers need only some."""
        pieces = packed([(what, a, b) for what, _, a, b in history["pieces"] if what in UNDER_WAY]) if history else b""
        if pieces or worked or not over and row["code"]:
            for agent, minutes in worked.items():
                self.at_work_on.setdefault(agent, array("i")).extend(n for a, b in zip(minutes[::2], minutes[1::2]) for n in (len(self.in_flight), a, b))
            keys, names = (self.once.setdefault(x, x) for x in (tuple(keys), tuple(row)))
            values = [{i: n for i, n in enumerate(x) if n} if x and name == "sums" else x for name, x in row.items()]
            self.in_flight.append((keys, row["code"], names, marshal.dumps(values), pieces, over))

    def _errand(self, db, work, times, said):
        """(row, history, who worked) of what was worked on without a ticket: all of it in one folder, by one helper who worked in none, or what an agent
        did itself. Of the first two nobody records when they are over, so they go from the first to the last thing that is recorded. OF ALL THAT SOMEBODY
        WROTE ONLY ITS LINE IS IN IT, which was made for the page and is checked here once more. Not the name of the folder or the kind of a
        helper: such a name can hold a person or something that nobody may see."""
        steps, runs, times, asked = self._recorded_of(db, [work]) if work else ({}, [], times, [])
        saved = [x["happened_at"] for own in steps.values() for x in own]
        begun = min([*saved, *(x["began_at"] for x in times), *(x["joined_queue_at"] or x["started_at"] or x["ended_at"] for x in runs), *(x["asked_at"] for x in asked)])
        over = max([*saved, *(x["ended_at"] for x in times), *(x["ended_at"] or (x["started_at"] or x["joined_queue_at"] if x["found_gone_at"] else self.until) for x in runs),
                    *(self.waited_until(x) for x in asked)])
        (history, worked), s = self.history(begun, None, True, steps, runs, times, asked, None, over), self.settings
        helpers = {x["subagent_id"]: x["agent_kind"] in s["reviewing_agent_kinds"] or x["agent_kind"] in s["attacking_agent_kinds"] for x in times}
        agent = work.split("/", 1)[0] if work else times[0]["agent"] or said and said["agent"]
        return {"code": None, "line": said and self._line(said["line"]), "no_end_recorded": False, "agents": [agent] if agent in s["agents"] else [], "began_at": begun, "last_at": min(over, self.until), "worked": [*helpers.values()].count(False),
                "reviewed": [*helpers.values()].count(True), "hours_of_agents": sum(seconds(x["began_at"], min(x["ended_at"], self.until)) for x in times) if times else None,
                "gone": sum(1 for x in runs if not x["ended_at"] and x["found_gone_at"]), "sums": history["all"]["sums"] if history else None,
                "questions_recorded": bool(history and history["questions_recorded"])}, history, worked

    def _own_errand(self, said):
        """The same of what an agent did itself, from the two commands. Without the second one it goes on for the hours that nearly all of them
        are over in, and then nobody knows: it has no hours."""
        begun, agent = said["began_at"], said["agent"]
        most = (datetime.fromisoformat(begun) + timedelta(hours=ps.ERRAND_HOURS)).strftime(ps.STAMP)
        forgotten = not said["ended_at"] and most <= self.until
        over = min(said["ended_at"] or most, self.until)
        history, _ = self.history(begun, None, True, {}, [], [], [], None, over, why=TAKEN)
        minutes = [m for what, _, a, b in history["pieces"] if what == TAKEN for m in (a, b)] if history else []
        return {"code": None, "line": self._line(said["line"]), "no_end_recorded": forgotten, "agents": [agent] if agent in self.settings["agents"] else [], "began_at": begun, "last_at": over, "worked": 0, "reviewed": 0,
                "hours_of_agents": None, "gone": 0, "sums": history["all"]["sums"] if history else None, "questions_recorded": False}, history, {agent: minutes} if minutes and agent in self.settings["agents"] else {}

    def _line(self, text):
        """A line that the check of today refuses isn't shown: the names of people can be others than on the day it was recorded."""
        try:
            return ps.checked_line(text, {*self.settings["people"].values()})
        except ps.Refused:
            return None

    def worked_until(self):
        """Up to when it is known whether somebody worked: where the copy of the working times ends."""
        return min(self.until, self.copied.get("working_times", self.until))

    def waited_until(self, q):
        """Up to when a question is known to have waited. One from an agent's own list, when nobody could read that list any more: an hour
        after it was last seen there, which is how process_statistics.py ends one that has gone from its list."""
        if q["wait_ended_at"]:
            return min(q["wait_ended_at"], self.until)
        seen = q["last_seen_in_blockers_at"]
        return min(self.until, (datetime.fromisoformat(seen) + timedelta(hours=1)).strftime(ps.STAMP)) if seen else self.until

    def _cut(self, a, b):
        """(day, from, to) for each day of a stretch, as far as it is after the first day."""
        day = max(0, self.index(a))
        a = max(a, self.midnights[0])
        while a < b:
            end = min(b, self.end_of(day))
            if a < end:
                yield day, a, end
            a, day = end, day + 1
            if day >= len(self.days):
                return

    # ---------------------------------------------------------------- what the numbers are made of

    def _numbers(self):
        """{name: (which first day, which table it is copied into, its parts or None for those that come up, whose rows count, where its facts are)}.
        `whose`: "" for the filters as chosen, "agent" where a row has no ticket at all, "none" for the rows without one."""
        kinds = {n: self.kind_of_phase.get(n, "other") for n in range(len(self.names.all))}
        steps, own = dict(enumerate(KINDS_OF_WORK)), dict(enumerate(self.names.all))
        code = {self.names(k): k for k in LINES_OF_CODE}
        documents = {self.names(DOCUMENTS): None}
        tested = ("test_runs", None, KINDS_OF_TESTS, "")
        judged = ("test_results", None, None, "")
        found = {n: "tests" for n in kinds}
        everything = {n: None for n in kinds}
        others = {n: own[n] or "" for n, kind in kinds.items() if kind == "other"}       # by the install's own names for them
        self.of = {
            "tasks": ("finished_tasks", "tickets", None, "", None), "fixed": ("finished_bugs", "tickets", None, "", None), "reported": ("tickets", "tickets", None, "", None),
            "found_after": ("finders", "tickets", ("tester", "user"), "", None),
            "lines": ("landed_lines", "landed_lines", LINES_OF_CODE, "", ("lines", 4, 1, code, (2,))),
            "lines_documents": ("landed_lines", "landed_lines", None, "", ("lines", 4, 1, documents, (2,))),
            "lines_deleted": ("landed_lines", "landed_lines", None, "", ("lines", 4, 1, dict.fromkeys(code), (3,))),
            "lines_no_ticket": ("landed_lines", "landed_lines", None, "none", ("lines", 4, 1, dict.fromkeys(code), (2,))),
            "time": ("working_times", "working_times", KINDS_OF_WORK, "", ("times", 3, 1, steps, (2,))),
            "waiting": (*tested, ("runs", RUN, PHASE, kinds, (WAITED,))), "running": (*tested, ("runs", RUN, PHASE, kinds, (RAN,))),
            "waiting_others": ("test_runs", None, None, "", ("runs", RUN, PHASE, others, (WAITED,))), "running_others": ("test_runs", None, None, "", ("runs", RUN, PHASE, others, (RAN,))),
            "runs_others": ("test_runs", None, None, "", ("runs", RUN, PHASE, others, (RUNS,))),
            "test_runs": (*tested, ("runs", RUN, PHASE, kinds, (RUNS,))), "first_runs": (*judged, ("runs", RUN, PHASE, everything, (FIRST,))), "first_green": (*judged, ("runs", RUN, PHASE, everything, (GREEN,))),
            "repeats": (*judged, ("runs", RUN, PHASE, everything, (REPEATS,))), "by_tests": (*judged, ("runs", RUN, PHASE, found, (SAVED,))),
            "runs_gone": (*judged, ("runs", RUN, PHASE, everything, (GONE,))), "runs_unknown": (*judged, ("runs", RUN, PHASE, everything, (UNKNOWN,))),
            "by_review": ("findings", None, ("expert", "attack"), "", None), "no_number": ("findings", None, None, "", None),
            "blocked": ("questions", None, None, "", None), "blocked_working": ("questions", None, None, "", None),
            "agents_wait": ("questions", None, None, "", None), "no_working_hours": ("questions", None, None, "", None),
            "accepted": ("steps", None, None, "", None), "lost_logs": ("tokens", "step_tokens", None, "", None),
            "switches": ("account_switches", "account_switches", None, "agent", None), "standstill": ("logs", "standstills", None, "agent", None),
        }
        for which, columns in (("new", (3,)), ("read", (4,)), ("tokens", (3, 4))):
            for by, first, parts, column, words in (("step", "tokens", ("plan", "code", "review", "tests"), 1, own), ("model", "token_models", None, 2, own),
                                                    ("agent", "tokens", None, None, None)):
                self.of[f"{which}_by_{by}"] = (first, "step_tokens", parts, "", ("tokens", 5, column, words, columns))

        self.alone = array("i", [self.key(agent, None) for agent, _ in [*self.keys.all]])

    def merged(self, lo, hi, fits):
        """The four large tables with only the rows that count, those of one day and one part added up and their tickets left out. All
        numbers of an answer read these, so each large table is gone through once and not once for each number."""
        found, alone = {"every": bytearray(b"\1" * len(self.keys.all))}, self.alone
        for table, width, head in (("runs", RUN, 2), ("times", 3, 2), ("tokens", 5, 3), ("lines", 4, 2)):
            source, days = getattr(self, table), {}
            for day in range(max(lo, 0), hi + 1):
                row, sums = source.get(day, ()), {}
                for i in range(0, len(row), width):
                    if fits[row[i]]:
                        k = row[i + 1] if head == 2 else (alone[row[i]], row[i + 1], row[i + 2])
                        old, more = sums.get(k), row[i + head:i + width]
                        sums[k] = more if old is None else [*map(add, old, more)]
                days[day] = [x for k, values in sums.items() for x in ((0, k, *values) if head == 2 else (*k, *values))]
            found[table] = days
        return found

    def facts(self, name, lo, hi, fits, merged=None):
        """(day, whose, part, value, more) of a number, from day `lo` to day `hi`, and never of a day that was not recorded whole: a sum that
        took such a day in would be larger than its bars."""
        if name == "mistakes":
            yield from self.facts("by_review", lo, hi, fits, merged)
            yield from self.facts("by_tests", lo, hi, fits, merged)
            return
        source, (first, last) = self.of[name][4], self.recorded(name)
        if first is None:
            return
        lo, hi = max(lo, first), min(hi, last)
        if source is None:
            for fact in self.small[name]:
                if lo <= fact[0] <= hi and fits[fact[1]] and (name != "standstill" or fact[0] >= self.logs_first[fact[2]]):
                    yield fact
            return
        table, width, column, words, columns = source
        if merged:
            table, fits = merged[table], merged["every"]
        else:
            table = getattr(self, table)
        agents = self.keys.all
        for day in range(max(lo, 0), hi + 1):
            row = table.get(day, ())
            for i in range(0, len(row), width):
                if not fits[row[i]]:
                    continue
                value = row[i + columns[0]] if len(columns) == 1 else sum(row[i + c] for c in columns)
                if value:
                    if column is None:
                        yield day, row[i], agents[row[i]][0] or "", value, None
                    elif row[i + column] in words:
                        yield day, row[i], words[row[i + column]], value, None

    def recorded(self, name, part=None):
        """(first day, last day) of a number or of one part of it. The first is None when nothing was ever recorded."""
        if name == "mistakes":
            name = "by_tests" if part == "tests" else "by_review"
        first, table = self.of[name][:2]
        begun = self.first.get(first)
        if name == "standstill" and part is not None:
            begun = self.logs_first.get(part)
        elif part == "writing tests" or part == "tests" and name.endswith("_by_step"):
            begun = None if begun is None or self.first_of_kind[part] is None else max(begun, self.first_of_kind[part])
        return begun, self.last_day(table)

    def bars(self, lo, hi):
        if hi - lo + 1 < WEEKS_FROM:
            return [(d, d) for d in range(lo, hi + 1)]
        return [(max(lo, e - 6), e) for e in range(hi, lo - 1, -7)][::-1]

    def number(self, name, lo, hi, chosen, left_out=(), merged=None):
        n, parts = hi - lo + 1, self.of[name][2] if name != "mistakes" else ("expert", "attack", "tests")
        whose = self._whose(name)
        fits = self.fits(chosen, *whose)
        if name == "standstill":
            parts = [a for a in self.settings["agents"] if not chosen.agents or a in chosen.agents]
        days = {p: [0] * (2 * n) for p in parts or ()}
        for day, _, part, value, _ in self.facts(name, lo - n, hi, fits, None if any(whose) else merged):
            days.setdefault(part, [0] * (2 * n))[day - lo + n] += value
        made = [self._part(p, values, lo, hi, *self.recorded(name, p)) for p, values in days.items()]
        if not made:
            made = [self._part(None, [0] * (2 * n), lo, hi, *self.recorded(name))]
        found = self.added(made)
        if found["total"] is not None and name not in ("mistakes", "standstill"):       # what a part lacks before its own first day stands in another part, so the sum is known
            found["before"] = self._part(None, [sum(v) for v in zip(*days.values())] or [0] * (2 * n), lo, hi, *self.recorded(name))["before"]
        return found | {"parts": [p for p in made if p["name"] is not None], "not_recorded": [p["name"] for p in made if p["total"] is None and p["name"] is not None],
                        "left_out": [{"why": why, "count": c} for why, c in left_out if c]}

    @staticmethod
    def added(parts):
        """These as one. Those recorded in the chosen days count, and only such a one can take the comparison with the days before away."""
        there = [p for p in parts if p["total"] is not None]
        before = [p["before"] for p in there]
        return {"total": sum(p["total"] for p in there) if there else None, "before": sum(before) if there and None not in before else None,
                "bars": [sum(v for v in bar if v is not None) if any(v is not None for v in bar) else None for bar in zip(*(p["bars"] for p in parts))],
                "first": min((p["first"] for p in parts if p["first"]), default=None), "last": max(p["last"] for p in parts)}

    def hours(self, numbers):
        """What the hours of all tickets went into. It only adds up numbers that are there already, so an hour has one calculation."""
        kinds = [{"name": kind} | self.added([p for p in numbers[name]["parts"] if p["name"] in parts] if parts else [numbers[name]]) for kind, (name, parts) in HOURS.items()]
        return {"kinds": kinds, "waiting": self.added([k for k in kinds if k["name"].startswith("waiting")]), "together": self.added(kinds)}

    def _whose(self, name):
        whose = self.of[name][3] if name in self.of else ""
        return whose == "agent", whose == "none"

    def _part(self, name, values, lo, hi, first, last):
        n = hi - lo + 1

        def recorded(a, b):
            return first is not None and max(a, first) <= min(b, last)
        return {"name": name, "total": sum(values[n:]) if recorded(lo, hi) else None,
                "before": sum(values[:n]) if first is not None and first <= lo - n and lo - 1 <= last else None,
                "bars": [sum(values[a - lo + n:b - lo + n + 1]) if recorded(a, b) else None for a, b in self.bars(lo, hi)],
                "first": self.days[first].isoformat() if first is not None and first < len(self.days) else None, "last": self.days[last].isoformat()}

    def share(self, good, of, lo, hi, chosen, left_out, merged):
        a, b = self.number(good, lo, hi, chosen, (), merged), self.number(of, lo, hi, chosen, left_out, merged)
        return {"good": a["total"], "of": b["total"], "before": None if b["before"] is None else {"good": a["before"], "of": b["before"]}, "first": b["first"],
                "last": b["last"], "left_out": b["left_out"]}

    # ---------------------------------------------------------------- the answers

    def start(self):
        tickets = [{"code": code, "name": t["name"], "version": t["version"], "agent": t["agent"], "bug": t["bug"]} for code, t in self.tickets.items()]
        years = range(self.days[0].year, self.days[-1].year + 2)
        versions = [v | {"first": v["first"] and v["first"].isoformat(), "last": v["last"].isoformat()} for v in self.versions()]
        return {"agents": self.settings["agents"], "people": list(dict.fromkeys(self.settings["people"].values())), "models": self.models,
                "versions": versions, "tickets": tickets, "zone": self.settings["zone_name"], "clock": self.clock(years), "first": self.days[0].isoformat(), "last": self.days[-1].isoformat(),
                "until": self.until, "first_days": {w: self.days[n].isoformat() if n is not None and n < len(self.days) else None for w, n in self.first.items()},
                "logs": {a: self.days[n].isoformat() if n < len(self.days) else None for a, n in self.logs_first.items() if n is not None},
                "recorded_from": self.recorded_from(), "bug_finders": self.first["finders"] is not None}

    def recorded_from(self):
        """The first moment at which a minute of a ticket can be told for certain. Before all three were recorded, a minute without anything
        could have been a busy one, so it is not called idle."""
        return max(filter(None, (self.first_time[w] for w in ("steps", "test_runs", "working_times"))), default=None)

    def clock(self, years):
        """[[a time in UTC, how many minutes our clock is ahead from then on]], the changes of these years."""
        ahead = lambda t: int(t.astimezone(self.zone).utcoffset().total_seconds() // 60)       # noqa: E731
        at, end = datetime(years[0] - 1, 12, 31, tzinfo=UTC), datetime(years[-1] + 1, 1, 2, tzinfo=UTC)
        found = [[at, ahead(at)]]
        while at < end:
            then = at + timedelta(days=1)
            if ahead(then) != ahead(at):
                a, b = at, then
                while b - a > timedelta(minutes=1):
                    half = (a + (b - a) / 2).replace(second=0, microsecond=0)
                    a, b = (half, b) if ahead(half) == ahead(at) else (a, half)
                found.append([b, ahead(then)])
            at = then
        return [[t.strftime(ps.STAMP), m] for t, m in found]

    def span(self, first, last):
        """The places of two days, cut to what there is, or None when nothing of it is there."""
        lo, hi = (first - self.days[0]).days, min((last - self.days[0]).days, len(self.days) - 1)
        return (max(lo, 0), hi) if hi >= max(lo, 0) else None

    def answer(self, first, last, chosen):
        found = self.span(first, last)
        if found is None:
            return None
        lo, hi = found
        n = hi - lo + 1
        merged = self.merged(lo - n, hi, self.fits(chosen))
        gone, unknown = (sum(f[3] for f in self.facts(x, lo, hi, None, merged)) for x in ("runs_gone", "runs_unknown"))
        ends, asks = [("runs without an end", gone)], [("runs without a work or a command", unknown)]
        no_day = {kind: sum(1 for f in self.facts_without_a_day(chosen) if f[2] == kind) for kind in ("task", "bug")}
        # What nobody can say is missing on both sides of a comparison
        unnumbered = lambda a, b: [(why, self._counted("no_number", a, b, chosen, part)) for why, part in (("reviews without a number", "expert"), ("attacks without a number", "attack"))]      # noqa: E731
        unnamed = lambda a, b: [("bugs without a finder", self._counted("reported", a, b, chosen, ""))]      # noqa: E731
        lost = [("logs that are gone", self._counted("lost_logs", lo, hi, chosen))]
        numbers = {name: self.number(name, lo, hi, chosen, more, merged) for name, more in (
            ("tasks", [("without a day", no_day["task"])]), ("fixed", [("without a day", no_day["bug"])]), ("reported", ()), ("lines", ()), ("lines_documents", ()),
            ("lines_deleted", ()), ("lines_no_ticket", ()), ("time", ()), ("waiting", ends), ("running", ends), ("waiting_others", ()), ("running_others", ()), ("repeats", asks), ("blocked", ()),
            ("blocked_working", [("questions without working hours", self._counted("no_working_hours", lo, hi, chosen))]), ("agents_wait", ()), ("mistakes", unnumbered(lo, hi)),
            ("found_after", unnamed(lo, hi)), ("switches", ()), ("standstill", ()),
            *((f"{which}_by_{by}", lost) for which in ("new", "read", "tokens") for by in ("step", "agent", "model")))}
        for name, those in (("mistakes", unnumbered), ("found_after", unnamed)):
            numbers[name]["left_out_before"] = [why for why, count in those(lo - n, lo - 1) if count]
        return {"from": self.days[lo].isoformat(), "to": self.days[hi].isoformat(), "days": n, "before_from": (self.days[lo] - timedelta(days=n)).isoformat(),
                "before_to": (self.days[lo] - timedelta(days=1)).isoformat(), "bars": [[self.days[a].isoformat(), self.days[b].isoformat()] for a, b in self.bars(lo, hi)],
                "numbers": numbers | {"open": self.open_bugs(lo, hi, chosen), "merged": self.waits("merged_at", lo, hi, chosen), "live": self.waits("live_at", lo, hi, chosen),
                    "releases": self.released(lo, hi, chosen), "versions": self.days_of_versions(lo, hi, chosen),
                    "green": self.share("first_green", "first_runs", lo, hi, chosen, asks, merged), "accepted": self.reviews(lo, hi, chosen),
                    "together": self.at_once(lo, hi, chosen), "for_a_task": self.for_a_task(lo, hi, chosen), "oldest": self.oldest(hi, chosen),
                    "in_progress": self.now_in_progress(chosen), "in_flight": self.was_in_flight(lo, hi, chosen), "hours": self.hours(numbers)}}

    def now_in_progress(self, chosen):
        """At the end of these numbers, whatever days are chosen. For an agent: the tickets he worked on, whoever owns them."""
        fits = self.fits(chosen)
        rows = [row for keys, row in self.in_progress if any(fits[k] for k in keys)]
        bugs = sum(self.tickets[row["code"]]["bug"] for row in rows)
        last = minute_of_time(self.worked_until()) - 1
        return {"tasks": len(rows) - bugs, "bugs": bugs, "not_worked_out": len(self.not_worked_out), "questions_since": self.first_time["questions"], "list": rows,
                "working": {agent: [key for key, *_ in tasks] for agent, tasks in self.who_was_on_what(last, 1, 1).items()}}

    def who_was_on_what(self, first, every, count):
        """{agent: [[ticket or errand, from which of these moments on, up to before which one, from, up to ...]]}: where a helper or a test run
        from a folder of this agent was at work, a helper of it in no folder, or the agent itself on an errand that it has recorded. Of all tasks, whatever is
        chosen on the page: an agent with ten tickets of another version has something to do. What else it does itself is recorded nowhere."""
        found = {}
        for agent, flat in self.at_work_on.items():
            tasks = {}
            for n, a, b in zip(flat[::3], flat[1::3], flat[2::3]):
                if b > first and a <= first + (count - 1) * every:
                    a, b = moment_of(a, first, every, count), moment_of(b, first, every, count)
                    if a < b:
                        tasks.setdefault(n, []).extend((a, b))
            if tasks:
                found[agent] = [[self.in_flight[n][1] or self._row(self.in_flight[n])["errand"], *at] for n, at in tasks.items()]
        return found

    @staticmethod
    def _row(kept):
        row = dict(zip(kept[2], marshal.loads(kept[3])))
        return row | {"sums": [row["sums"].get(i, 0) for i in range(len(MINUTES))]} if row.get("sums") else row

    def was_in_flight(self, lo, hi, chosen):
        """Every ticket and errand with the status it had at each of some moments, the last of which is the last minute of these days that is
        counted. A piece in which no moment lies is left out, so the number of tasks at a moment is always the length of its list.
        A piece goes from its first moment to the first of the next one, and its length is counted in moments."""
        recorded, now = self.recorded_from(), minute_of_time(self.worked_until())
        begin, end = max(minute_of_time(self.midnights[lo]), minute_of_time(recorded or self.until)), min(minute_of_time(self.end_of(hi)), now)
        every = next(e for e in EVERY if (end - begin) / e <= MOST_MOMENTS or e == EVERY[-1])
        count = max(0, (end - 1 - begin) // every + 1)
        first = end - 1 - (count - 1) * every
        fits, rows = self.fits(chosen), []
        for kept in self.in_flight if count else ():
            keys, code, _, _, pieces, over = kept
            edges = memoryview(pieces).cast("I")
            if edges and (edges[-1] >> STATUS_BITS <= first or edges[0] >> STATUS_BITS >= end) or not any(fits[k] for k in keys):      # over before the first moment, or begun after the last
                continue
            begins, found, busy = None, [], -1
            for what, a, b in unpacked(pieces):
                a, b = moment_of(a, first, every, count), moment_of(b, first, every, count)
                if a == b:
                    continue
                begins = a if begins is None else begins
                busy = b if what not in LIES_STILL else busy
                if found and found[-2] == what:
                    found[-1] += b - a
                else:
                    found += [what, b - a]
            row = self._row(kept)
            waits = {}
            for other, a, b in row.pop("waits_for", ()):
                a, b = moment_of(a, first, every, count), moment_of(b, first, every, count)
                if a < b:
                    waits.setdefault(other, [other]).extend((a, b))
            if waits:
                row["waits_for"] = [*waits.values()]
            if end == now and code:     # at the last moment they are the tickets in progress: one that was finished in this minute isn't, one that began in it is
                there = found and begins + sum(found[1::2]) == count
                if over and there:
                    found[-1] -= 1
                    found = found if found[-1] else found[:-2]
                elif not over and not there:
                    begins, busy, found = count - 1, count, [*found, row["now"], 1]
            if found:
                rows.append((-busy, -begins, code or row["errand"], row | {"begins": begins, "pieces": found}))
        return {"first": first if count else None, "every": every, "moments": count, "ends_now": end == now, "recorded_from": recorded, "not_worked_out": len(self.not_worked_out) + len(self.not_drawn),
                "working": self.who_was_on_what(first, every, count) if count else {}, "tasks": [r[-1] for r in sorted(rows, key=lambda r: r[:3])]}

    def _counted(self, name, lo, hi, chosen, part=...):
        fits = self.fits(chosen)
        return sum(f[3] for f in self.facts(name, lo, hi, fits) if part is ... or f[2] == part)

    def facts_without_a_day(self, chosen):
        fits = self.fits(chosen)
        return [f for f in self.small["without_a_day"] if fits[f[1]]]

    def open_bugs(self, lo, hi, chosen):
        """A finished bug without a day of the merge isn't open now. Whether it was on an earlier day, nobody knows."""
        def asked_by(n, t):
            return t["bug"] and fits[t["key"]] and t["asked_at"] and t["asked_at"] < self.end_of(n)

        def still(n):
            if n < 0 or self.first["tickets"] is None or n < self.first["tickets"]:
                return None
            end, last = self.end_of(n), self.days[n]
            return [{"code": code, "asked": t["asked_at"], "day": self.day_of(t["asked_at"]).isoformat(), "days": (last - self.day_of(t["asked_at"])).days,
                     "seconds": None if len(t["asked_at"]) == 10 else seconds(t["asked_at"], end)} for code, t in self.counted.items() if asked_by(n, t) and
                    (self.day_of(t["merged_at"]) > last if t["merged_at"] else t["status"] not in self.settings["finished_statuses"])]

        def unknown(n):
            return 0 if n == len(self.days) - 1 else sum(1 for t in self.counted.values() if not t["merged_at"] and t["status"] in self.settings["finished_statuses"] and asked_by(n, t))
        fits = self.fits(chosen)
        now, before = still(hi), still(lo - 1)
        return {"total": None if now is None else len(now), "before": None if before is None or unknown(lo - 1) else len(before),
                "list": sorted(now or [], key=lambda x: (x["asked"], x["code"])), "left_out": [{"why": "without a day", "count": unknown(hi)}] if now is not None and unknown(hi) else [],
                "left_out_before": 0 if before is None else unknown(lo - 1)}

    def waits(self, field, lo, hi, chosen):
        """How long tickets took from the request. Where one of the two is only a day, whole days count, and so they do in a comparison
        with such a one."""
        live = field == "live_at"
        of = [self.first["live"]] if live else [self.first["finished_tasks"], self.first["finished_bugs"]]      # the two kinds can begin on different days
        fits, first, last = self.fits(chosen), min((n for n in of if n is not None), default=None), self.last_day("tickets")

        def those(a, b):
            found = []
            for code, t in self.counted.items():
                if t[field] and t["asked_at"] and fits[t["key"]] and a <= self.index(t[field]) <= b:
                    asked, done = self.day_of(t["asked_at"]), self.day_of(t[field])
                    whole = len(t[field]) == 10 or len(t["asked_at"]) == 10
                    days = max(0, (done - asked).days) * 86400
                    found.append({"code": code, "seconds": days if whole else seconds(t["asked_at"], t[field]), "whole_days": whole, "days": days,
                                  "asked": asked.isoformat(), "done": done.isoformat()})
            return sorted(found, key=lambda x: (x["seconds"], x["code"]))
        there = first is not None and max(lo, first) <= min(hi, last)
        now, before = those(max(lo, first), hi) if there else [], those(2 * lo - hi - 1, lo - 1) if there and None not in of and max(of) <= 2 * lo - hi - 1 else None
        compared = {}
        for which, of in (("middle", lambda x: x[(len(x) + 1) // 2 - 1]), ("slowest", lambda x: x[-1])):
            if now and before:
                pair = of(now), of(before)
                how = "days" if any(p["whole_days"] for p in pair) else "seconds"
                compared[which] = [p[how] for p in pair]
        unknown = sum(1 for t in self.counted.values() if fits[t["key"]] and not t[field] and t["status"] in self.settings["released_statuses" if live else "finished_statuses"])
        return {"recorded": there, "first": self.days[first].isoformat() if first is not None and first < len(self.days) else None, "tickets": now, "before": {"middle": before[(len(before) + 1) // 2 - 1], "slowest": before[-1], "count": len(before)} if before else None,
                "recorded_before": before is not None, "compared": compared, "left_out": [{"why": "without a day", "count": unknown}] if unknown else []}

    def tickets_of_release(self, release, fits):
        """Those that went live at one of its two times. Where another one has the same day and no time, the version decides."""
        times = {t for t in (release["server_live_at"], release["stores_live_at"]) if t}
        same = [r for r in self.releases if r is not release and times & {r["server_live_at"], r["stores_live_at"]}]
        return [code for code, t in self.counted.items() if t["live_at"] in times and fits[t["key"]] and (not same or t["version"] == release["version"])]

    def released(self, lo, hi, chosen):
        fits = self.fits(chosen)

        def those(a, b):
            found = []
            for r in self.releases:
                day = max(self.index(t) for t in (r["server_live_at"], r["stores_live_at"]) if t)
                codes = self.tickets_of_release(r, fits) if a <= day <= b else ()
                if codes or a <= day <= b and not chosen.any:
                    what = "both" if r["server_live_at"] and r["stores_live_at"] else "server" if r["server_live_at"] else "stores"
                    found.append({"name": r["name"], "version": r["version"], "what": what, "day": self.days[day].isoformat(), "link": only_https(r["link"]), "codes": codes})
            return sorted(found, key=lambda r: r["day"], reverse=True)
        first, last = self.first["releases"], self.last_day("releases")
        there, n = first is not None and first <= hi and lo <= last, hi - lo + 1
        return {"total": len(those(lo, hi)) if there else None, "before": len(those(lo - n, lo - 1)) if first is not None and first <= lo - n and lo - 1 <= last else None,
                "list": those(lo, hi), "first": self.days[first].isoformat() if first is not None else None,
                "stores_first": None if self.first["store_releases"] is None else self.days[self.first["store_releases"]].isoformat()}

    def versions(self):
        """Each version with the days from the first work on it to its last release, or to today while a ticket of it is not finished."""
        found = {}
        for code, t in self.tickets.items():
            if not t["version"]:
                continue
            v = found.setdefault(t["version"], {"name": t["version"], "first": None, "last": None, "done": True, "tickets": 0})
            if code not in self.counted:
                continue
            v["tickets"] += 1
            v["done"] &= t["status"] in self.settings["finished_statuses"]
            at = min(first.get(code, "~") for first in (self.first_step_of_ticket, self.first_work_of_ticket, self.first_commit))
            if at != "~":
                v["first"] = min(filter(None, (v["first"], self.day_of(at))))
        for r in self.releases:
            if r["version"] in found:
                found[r["version"]]["last"] = max(filter(None, (found[r["version"]]["last"], self.day_of(r["at"]))))
        for v in found.values():
            v["done"] &= v["last"] is not None
            if not v["done"]:
                v["last"] = self.days[-1]
        return sorted(found.values(), key=lambda v: [int(x) if x.isdigit() else -1 for x in re.split(r"[.\s]", v["name"])] + [v["name"]] if v["name"][:1].isdigit() else [10 ** 6, v["name"]])

    def days_of_versions(self, lo, hi, chosen):
        fits = self.fits(chosen)
        wanted = {t["version"] for t in self.tickets.values() if fits[t["key"]]}
        return [{"name": v["name"], "first": v["first"].isoformat(), "last": v["last"].isoformat(), "done": v["done"], "days": (v["last"] - v["first"]).days + 1,
                 "releases": [{"name": r["name"], "day": self.day_of(r["at"]).isoformat()} for r in self.releases if r["version"] == v["name"]]}
                for v in self.versions() if v["name"] in wanted and v["first"] and v["first"] <= self.days[hi] and v["last"] >= self.days[lo] and v["last"] >= v["first"]]

    def reviews(self, lo, hi, chosen):
        """Every yes of an expert: how many of them came at the first review, and how many reviews it took."""
        fits, n = self.fits(chosen), hi - lo + 1
        first, last = self.first["steps"], self.last_day(None)

        def those(a, b, subject):
            rounds = [f[3] for f in self.facts("accepted", a, b, fits) if subject in (None, f[2])]
            return {"good": rounds.count(1), "of": len(rounds), "rounds": sum(rounds)}
        there, before = first is not None and first <= hi and lo <= last, first is not None and first <= lo - n
        return {which: ({**those(lo, hi, subject), "before": those(lo - n, lo - 1, subject) if before else None} if there else None)
                for which, subject in (("all", None), ("plan", "plan"), ("code", "code"))} | {"first": self.days[first].isoformat() if first is not None and first < len(self.days) else None}

    def at_work(self, lo, hi, fits):
        """(day, how many worked in each of its minutes), of the days that were recorded."""
        first, last = self.recorded("time")
        for day in range(max(lo, first), min(hi, last) + 1) if first is not None else ():
            change = [0] * (self.minute_of(day, self.end_of(day)) + 1)
            for x in self.together.get(day, ()):
                if fits[x & 0xFFFFFF]:
                    change[x >> 35] += 1
                    change[x >> 24 & 0x7FF] -= 1
            yield day, [*accumulate(change)]

    def at_once(self, lo, hi, chosen):
        fits, n = self.fits(chosen), hi - lo + 1
        first, last = self.recorded("time")

        def those(a, b):
            days = [(sum(here), len(here) - here.count(0), max(here)) for _, here in self.at_work(a, b, fits)]
            return {"sum": sum(d[0] for d in days), "of": sum(d[1] for d in days), "most": max((d[2] for d in days), default=0)}      # in minutes
        there = first is not None and first <= hi and lo <= last
        return {"now": those(lo, hi) if there else None, "before": those(lo - n, lo - 1) if there and first <= lo - n else None,
                "first": self.days[first].isoformat() if first is not None and first < len(self.days) else None}

    def for_a_task(self, lo, hi, chosen):
        """All tokens of the tasks that were finished in these days, also those from before. A task that began before the recording is left out."""
        first, dated, n, fits = self.first["tokens"], self.first["finished_tasks"], hi - lo + 1, self.fits(chosen)
        if first is None or dated is None or max(first, dated) > hi:
            return None
        begun, used = self.first_step_of_ticket, self.used

        def those(a, b):
            done = [self.keys.all[k][1][0] for day, k, _, _, _ in self.small["tasks"] if a <= day <= b and fits[k]]
            whole = [c for c in done if begun.get(c, "~") != "~" and self.index(begun[c]) >= first and c in used]
            return {"new": sum(used[c][0] for c in whole), "read": sum(used[c][1] for c in whole), "tokens": sum(map(sum, (used[c] for c in whole))),
                    "of": len(whole), "codes": [[c, *used[c]] for c in whole], "left_out": len(done) - len(whole)}
        now, before = those(lo, hi), those(lo - n, lo - 1) if max(first, dated) <= lo - n else None
        return now | {"before": before and {k: before[k] for k in ("new", "read", "tokens", "of")}, "first": self.days[first].isoformat(),
                      "left_out": [{"why": "tasks begun before", "count": now["left_out"]}] if now["left_out"] else []}

    def oldest(self, hi, chosen):
        """The questions to people that were open at the end of the last chosen day, the oldest first."""
        first, end, fits = self.first["questions"], self.end_of(hi), self.fits(chosen)
        if first is None or first > hi:
            return None
        return [{"seconds": seconds(q["asked_at"], min(end, q["known_until"])), "last_seen": q["seen"] if q["known_until"] < end else None, **self._question(q)} for q in self.questions
                if not q["asked_agent"] and q["asked_at"] < end and not (q["ended_at"] and q["ended_at"] < end) and fits[q["key"]]]

    def _question(self, q):
        agent, codes = self.keys.all[q["key"]]
        return {"codes": codes, "agent": agent, "person": q["person"], "asked_agent": q["asked_agent"], "asked": q["asked_at"], "day": self.day_of(q["asked_at"]).isoformat(), "link": q["link"]}

    # ---------------------------------------------------------------- behind a number

    def behind(self, name, part, first, last, chosen):
        """The rows that make up one number, the largest first, and those without a ticket for each agent alone, last. None: there is no such number."""
        found = self.span(first, last)
        if found is None:
            return {"with_ticket": [], "without_ticket": [], "more": 0}
        lo, hi = found
        if name == "together":
            return self._behind_hours(lo, hi, chosen)
        if name in ("green", "accepted"):
            return self._behind_share(name, part, lo, hi, chosen)
        if name not in self.of and name != "mistakes":
            return None
        fits, rows = self.fits(chosen, *self._whose(name)), {}
        for day, key, p, value, more in self.facts(name, lo, hi, fits):
            if part is not None and p != part:
                continue
            agent, codes = self.keys.all[key]
            row = rows.setdefault((codes if codes else (agent, codes), more), {"value": 0, "count": 0, "day": day, "agent": agent, "codes": codes, "more": more})
            row["value"] += value
            row["count"] += 1
            row["day"] = max(row["day"], day)
        runs = {"waiting": "test_runs", "running": "test_runs", "waiting_others": "runs_others", "running_others": "runs_others"}.get(name)
        if runs:      # their facts are the runs of a whole day, so how many there were is asked by itself
            for row in rows.values():
                row["count"] = 0
            for _, key, p, value, more in self.facts(runs, lo, hi, fits):
                agent, codes = self.keys.all[key]
                row = rows.get((codes if codes else (agent, codes), more))
                if row and part in (None, p):
                    row["count"] += value
        return self._listed(name, rows.values())

    def _listed(self, name, rows):
        found = sorted(rows, key=lambda r: (-r["value"], -r["day"], r["codes"] or (), r["agent"] or ""))
        with_ticket, without = [], []
        for r in found:
            more, codes = r.pop("more", None), r["codes"]
            r["day"] = self.days[r["day"]].isoformat()
            if name in ("blocked", "blocked_working", "agents_wait", "no_working_hours"):
                r |= {k: v for k, v in self._question(self.questions[more]).items() if k in ("person", "asked_agent", "asked", "link")}
            elif name == "switches":
                r |= self._switch(self.switches[more])
            elif name == "standstill":
                r |= {"at": self.still[more]["account_used_up_at"], "went_on": self.still[more]["went_on_at"]}
            r["why"] = None if codes else "for no ticket" if codes == () else "no ticket recorded"
            (with_ticket if codes else without).append(r)
        return {"with_ticket": with_ticket[:LISTED], "without_ticket": without[:LISTED], "more": max(0, len(with_ticket) - LISTED) + max(0, len(without) - LISTED)}

    def _switch(self, r):
        """How long the agent stood still before this switch. None when its log had not begun."""
        begun = self.settings["logs_begin"].get(r["agent"])
        still = [s for s in self.still if s["agent"] == r["agent"] and s["account_used_up_at"] <= r["switched_at"] <= (s["went_on_at"] or "~")]
        return {"at": r["switched_at"], "stood_still": None if begun is None or r["switched_at"] < begun else
                seconds(still[-1]["account_used_up_at"], still[-1]["went_on_at"] or self.until) if still else 0}

    def _behind_share(self, name, part, lo, hi, chosen):
        fits, rows = self.fits(chosen), {}
        if name == "accepted":
            found = [{"value": f[3], "count": 1, "day": f[0], "agent": self.keys.all[f[1]][0], "codes": self.keys.all[f[1]][1], "what": f[2]}
                     for f in self.facts("accepted", lo, hi, fits) if part in (None, f[2])]
            return self._listed(name, sorted(found, key=lambda r: r["value"]))
        for which in ("first_runs", "first_green"):
            for day, key, _, value, _ in self.facts(which, lo, hi, fits):
                agent, codes = self.keys.all[key]
                row = rows.setdefault(codes if codes else (agent, codes), {"value": 0, "good": 0, "day": day, "agent": agent, "codes": codes})
                row["value" if which == "first_runs" else "good"] += value
                row["day"] = max(row["day"], day)
        return self._listed(name, rows.values())

    def _behind_hours(self, lo, hi, chosen):
        """The hours in which most were at work at the same time, and for how many minutes how many were."""
        hours, spread = {}, {}
        for day, here in self.at_work(lo, hi, self.fits(chosen)):
            for n in set(here) - {0}:
                spread[n] = spread.get(n, 0) + here.count(n)
            hours |= {(day, m // 60): max(here[m:m + 60]) for m in range(0, len(here), 60)}
        most = max(spread, default=0)
        begin = lambda day, hour: (datetime.fromisoformat(self.midnights[day]) + timedelta(hours=hour)).strftime(ps.STAMP)      # noqa: E731
        busiest = sorted((begin(*at) for at, n in hours.items() if most and n == most), reverse=True)
        return {"minutes": sum(spread.values()), "most": most, "busiest": busiest[:60], "more": max(0, len(busiest) - 60), "spread": sorted(spread.items(), reverse=True)}

    def message_link(self, address):
        """The link to a message, from the address of the chat transport: <transport>:channel:<channel>:<seconds>.<micros>."""
        found = re.fullmatch(r"[a-z]+:channel:([A-Za-z0-9]+):(\d+)\.(\d+)", address or "")
        return only_https(self.settings["message_link"].format(channel=found[1], digits=found[2] + found[3])) if found and self.settings.get("message_link") else None

    # ---------------------------------------------------------------- one ticket

    def ticket(self, db, code):
        """Everything about one ticket, of all its days. The only answer that holds what somebody wrote."""
        found = self._ticket(db, code)
        return found and {k: v for k, v in found.items() if k != "worked_by"}

    def _ticket(self, db, code):
        """The same, with who worked on it in which minutes, for who_was_on_what()."""
        r = db.ticket_on_page(self.page_of.get(code.upper()))
        if r is None:
            return None
        t, s, works = self.tickets.get(code) or {}, self.settings, self.work_of_ticket.get(code, [])
        steps, runs, times, asked = self._recorded_of(db, works)
        _, last_commit = self.last_of_ticket.get(code, (None, None))
        saved = sorted((x["happened_at"], x["step_id"], x["step"]) for own in steps.values() for x in own)
        begun = min([x["began_at"] for x in times] + [at for at, _, _ in saved[:1]], default=None)
        with_hours = {x["assignment"] for x in times}
        worked_in = [w for w in works if steps[w] or w in with_hours]
        merged, live = self.if_it_came(r["merged_at"]), self.if_it_came(r["live_at"])
        finished = self.is_finished(r["status"], r["merged_at"])
        history, worked = self.history(begun, merged, finished, steps, runs, times, asked, last_commit, code=code.upper())
        now = history and history.pop("now")
        size = dict(self.lines_of_ticket.get(code) or dict.fromkeys(("lines", "documents", "deleted")))
        used = [x for w in works for x in db.tokens_of(w)]
        tokens = [[x[f] for f in store.TOKENS] for x in used if x[store.TOKENS[0]] is not None]
        size |= {"new": sum((a or 0) + (b or 0) + (d or 0) for a, b, _, d in tokens), "read": sum(c or 0 for _, _, c, _ in tokens)} if tokens else {"new": None, "read": None}
        # A step knows what its branch changed since the first step of its folder. Two folders that went on with the same branch know the same
        # lines, and nothing here can tell which ones, so the page says that they count in both.
        on_branches = [[x for x in own if x["branch_lines_added"] is not None][-1:] for own in steps.values()]
        size["branch_lines"] = sum(x["branch_lines_added"] + (x["branch_test_lines_added"] or 0) for own in on_branches for x in own) if any(on_branches) else None
        size["lost_logs"] = len(used) - len(tokens)
        yes = {subject: max((ps.replay(own)[subject].rounds for own in steps.values() if any(x["step"] == f"{subject} accepted" for x in own)), default=None)
               for subject in ("plan", "code")}
        by = {"expert": 0, "attack": 0, "without_a_number": 0}
        for own in steps.values():
            for x in own:
                if x["step"] in ps.FINDINGS:
                    by["without_a_number" if x["findings"] is None else found_by(x["step"])] += 1 if x["findings"] is None else x["findings"]
        people = {}
        for x in times:
            people.setdefault((x["agent_kind"], x["subagent_id"]), []).append((datetime.fromisoformat(x["began_at"]), datetime.fromisoformat(min(x["ended_at"], self.until))))
        roles = {}
        for (kind, _), stretches in people.items():
            if ps.covered(stretches).total_seconds() >= WORKED_SECONDS:
                roles[kind or ""] = roles.get(kind or "", 0) + 1
        return {"code": code, "name": r["name"], "bug": bool(t.get("bug")), "version": r["version"], "status": r["status"], "owner": r["owner"],
                "asked_by": r["requested_by"], "asked_at": r["asked_at"], "words": r["request_wording"], "link": only_https(r["request_link"]),
                "page": only_https(s["ticket_link"].format(notion_page_id=r["notion_page_id"].replace("-", ""))) if s.get("ticket_link") else None,
                "started_at": begun, "start_recorded": self._start_recorded(begun, saved, r["asked_at"]), "step": saved[-1][2] if saved else None,
                "last_at": self._last_of(saved, times, runs), "together_with": sorted({c for w in worked_in for c in self.tickets_of[w]} - {code}), "merged_at": merged, "live_at": live, "finished": finished, "released": r["status"] in s["released_statuses"],
                "leads": sorted({s["agents"].get(w.split("/", 1)[0], w.split("/", 1)[0]) for w in worked_in}),
                "worked": {k: n for k, n in roles.items() if k not in s["reviewing_agent_kinds"] and k not in s["attacking_agent_kinds"]},
                "reviewed": {k: n for k, n in roles.items() if k in s["reviewing_agent_kinds"] or k in s["attacking_agent_kinds"]},
                "tested_by": r["acceptance_tester"], "rounds": yes, "found": by | {"tests": self.saved_of_ticket.get(code, 0)} if steps and any(steps.values()) or runs else None,
                "size": size, "hours_of_agents": sum(seconds(x["began_at"], min(x["ended_at"], self.until)) for x in times) if times else None,
                "gone": sum(1 for x in runs if not x["ended_at"] and x["found_gone_at"]), "history": history,
                "now": None if finished else now, "waits_for": [] if finished else [other for other, _, _, goes_on in self.waits_of_ticket.get(code.upper(), ()) if goes_on], "worked_by": worked}

    def _recorded_of(self, db, works):
        """Everything that is recorded of some folders until the end of these numbers: ({folder: its steps}, test runs, working times, questions)."""
        return ({w: [x for x in ps.known_steps(db.steps_of(w)) if x["happened_at"] < self.until] for w in works},
                [x for w in works for x in db.test_runs_of(w) if (x["started_at"] or x["joined_queue_at"] or x["ended_at"] or "~") < self.until],
                [x for w in works for x in db.working_times_of(w) if x["began_at"] < self.until], [x for w in works for x in db.questions_of(w) if x["asked_at"] < self.until])

    def _start_recorded(self, begun, saved, asked_at):
        """Whether the first thing we know of a ticket is its start. Work that was under way when the recording began has a first record too."""
        if begun is None:
            return None
        asked = self.midnight(date.fromisoformat(asked_at)) if asked_at and len(asked_at) == 10 else asked_at
        return bool(saved and saved[0][0] == begun and saved[0][2] in ps.STARTS or asked and asked > self.recorded_from())

    def _last_of(self, saved, times, runs):
        """When something of a ticket last happened. A run that goes on counts until now. One that waits for a place counts from when it began
        to wait, because in a long queue nothing happens for hours, and so does one that is gone."""
        ends = [x["ended_at"] or (self.until if x["started_at"] and not x["found_gone_at"] else x["started_at"] or x["joined_queue_at"]) for x in runs]
        return min(self.until, max([*ends, *(x["ended_at"] for x in times), *(at for at, _, _ in saved[-1:])])) if ends or times or saved else None

    def history(self, begun, merged, finished, steps, runs, times, asked, last_commit, over=None, code=None, why=IDLE):
        """Every minute of a ticket once, for the first of MINUTES that is true, in pieces and by days. Minutes are counted from 1970 in UTC.
        Of the tables they are made of, only the working times are copied. Where that copy ends, nobody knows whether somebody worked, so
        a minute after it is not counted yet and never idle, also when everything else goes on.
        `over` is the end of work that has no ticket, where it is worked out from everything that is recorded, and `why` what its other minutes are.
        The second answer is who worked: {agent: [from, to, from, to ...]}, the minutes in which a helper or a test run from a folder of this
        agent was at it, also after the ticket's end. By the folder, because two agents can work on one ticket at different times, and by the agent of a
        helper who worked in none."""
        minute = minute_of_time
        if begun is None:
            return None, {}
        now, read, recorded = minute(self.until), minute(self.worked_until()), minute(self.recorded_from() or self.until)
        # The end is the latest of three: the last commit with implementation (a note or a test can come weeks later), the last step, and
        # the merge, or the first minute of its day where nobody knows the time. A commit has the time at which it was saved, which is
        # before its review and its merge. And the merge is the ticket's first one: a repair after it is still work on this ticket.
        last = [*filter(None, [last_commit]), *(x["happened_at"] for own in steps.values() for x in own)] or [x["ended_at"] for x in times]
        if merged:
            merged = merged if len(merged) == 19 else self.midnight(date.fromisoformat(merged))
            last.append(merged)
        whys = [(0, why)] if over else self._why_idle(steps, merged)
        over = over or max(last, default=None)
        start, end = minute(begun), min(now, max(minute(over), minute(begun) + 1)) if finished and over else now
        # Why nothing happens, where two reasons are true at once: the first of these, and after them what the steps say
        held = [(ANOTHER, a, b) for _, a, b, _ in self.waits_of_ticket.get(code, ())] + [(TESTER, a, min(b, minute(merged)) if merged else b) for a, b in self.at_a_tester.get(code, ())]
        # Questions and the results of tests can have been recorded later than the rest. Then "none" is known only from there on
        known = {}
        for what, first in (("questions", self.first_time["questions"]), ("results", self.first_time["test_results"])):
            known[f"{what}_recorded"] = first is not None and minute(first) < end
            known[f"{what}_since"] = first if known[f"{what}_recorded"] and max(start, recorded) < minute(first) else None
        found, s = [], self.settings
        phases = {p: kind for kind, of in s["kinds_of_tests"].items() for p in of}
        for x in times:
            reviewing = x["agent_kind"] in s["reviewing_agent_kinds"] or x["agent_kind"] in s["attacking_agent_kinds"]
            found.append((4 if reviewing else 3, minute(x["began_at"]), minute(x["ended_at"]), 0, x.get("assignment") or x["agent"]))
        for x in runs:
            kind = {"e2e": 0, "unit": 1}.get(phases.get(x["phase"]), 2)
            stop = x["ended_at"] or (None if x["found_gone_at"] else self.until)
            if x["started_at"] and stop:
                found.append((kind, minute(x["started_at"]), minute(stop), 0, x["assignment"]))
            if x["joined_queue_at"] and (x["started_at"] or stop):
                found.append((5, minute(x["joined_queue_at"]), minute(x["started_at"] or stop), 0, None))
        names = []
        for x in sorted(asked, key=lambda x: x["asked_at"]):
            if not x["asked_agent"]:
                name = s["people"].get(x["person_chat_id"], "")
                if name not in names:
                    names.append(name)
                found.append((6, minute(x["asked_at"]), minute(self.waited_until(x)), names.index(name) + 1, None))
        found = [(k, max(a, recorded, start), min(b, now, read), who, work) for k, a, b, who, work in found]
        worked = {}
        for a, b, agent in sorted((a, b, work.split("/", 1)[0]) for _, a, b, _, work in found if work and a < b):
            own = worked.setdefault(agent, []) if agent in s["agents"] else []
            if own and a <= own[-1]:
                own[-1] = max(b, own[-1])
            else:
                own += a, b
        if end <= recorded:
            return None, worked
        found = [(k, a, min(b, end), who, work) for k, a, b, who, work in found if a < min(b, end)]
        first, final = (self.day_of(datetime.fromtimestamp(m * 60, UTC).strftime(ps.STAMP)) for m in (start, end - 1))
        days = [first + timedelta(days=n) for n in range((final - first).days + 1)]
        edges = [minute(self.midnight(d)) for d in (*days, final + timedelta(days=1))]
        cuts = sorted({*edges, *(m for m in (start, end, min(end, read), recorded, *(m for m, _ in whys), *(m for h in held for m in h[1:])) if edges[0] < m < edges[-1]), *(m for f in found for m in f[1:3])})
        starts, ends, open_now = {}, {}, []
        for f in found:
            starts.setdefault(f[1], []).append(f)
            ends.setdefault(f[2], []).append(f)
        pieces = []
        for a, b in zip(cuts, cuts[1:]):
            open_now = [f for f in open_now if f[2] > a] + starts.get(a, [])
            kinds = {f[0] for f in open_now}
            who = min((f for f in open_now if f[0] == 6), key=lambda f: f[1], default=(0, 0, 0, 0))[3]
            reason = next((what for what, c, d in held if c <= a < d), None) or whys[bisect_right(whys, a, key=lambda x: x[0]) - 1][1]
            what = 9 if a < start and start >= recorded else 8 if a < recorded else 11 if a >= end else 10 if a >= read else min(kinds, default=reason)
            pieces.append((what, who if what == 6 else 0, a, b, kinds))

        def added(low, high):
            sums, waits, beside = [0] * len(MINUTES), [0] * len(names), {}
            for what, who, a, b, kinds in pieces:
                if a >= high or b <= low:
                    continue
                n = b - a
                sums[what] += n
                if what == 6:
                    waits[who - 1] += n
                other = kinds.intersection(WORKS) if what in RUNS_TESTS else kinds.intersection(RUNS_TESTS) and {what} if what in WORKS else set()
                for name, more in (("tests" if what in RUNS_TESTS else "work", other), (str(what), kinds.intersection(WORKS) - {what} if what in WORKS else set())):
                    if more:
                        x = beside.setdefault(name, [0, set()])
                        x[0] += n
                        x[1] |= more
            return {"sums": sums, "people": waits, "beside": [[name, n, sorted(more)] for name, (n, more) in beside.items()]}
        joined = []
        for what, who, a, b, _ in pieces:
            if joined and joined[-1][:2] == [what, who]:
                joined[-1][3] = b
            else:
                joined.append([what, who, a, b])
        return {"days": [{"day": d.isoformat(), "from": a, "to": b, **added(a, b)} for d, a, b in zip(days, edges, edges[1:])], "pieces": joined, "all": added(edges[0], edges[-1]),
                "people": names, "finished": finished, "since_before": start < recorded, "now": next((p[0] for p in reversed(joined) if p[0] in UNDER_WAY), whys[-1][1]), **known}, worked

    def _why_idle(self, steps, merged):
        """[(from which minute on, why a ticket lies still if it does)], from the steps of all its folders. It waits for its update once its code is
        accepted and nothing else of it is open in any of them: no plan, no code, no tests as work of their own, no security review. Everything
        that somebody has to go on with waits for an agent."""
        found, going_on, accepted, landed = [(0, NO_STEP)], set(), False, False
        said = sorted((x["happened_at"], x["step_id"], folder, *ps.parts(x["step"])) for folder, own in steps.items() for x in own)
        for at, _, folder, subject, what in sorted([*said, *([(merged, 0, "", "", "merged")] if merged and said else [])]):
            landed |= what == "merged"
            if what == "accepted" or what == "ready" and subject in ps.PIECES:
                going_on.discard((folder, subject))
            elif subject:
                going_on.add((folder, subject))
            if (subject, what) == ("code", "accepted"):
                accepted = True
            elif (subject, what) == ("plan", "accepted") and accepted:
                going_on.add((folder, "code"))      # one more round, or one more part of it: this plan's code comes next
            found.append((minute_of_time(at), UPDATE if accepted and not going_on and not landed else AGENT))
        return found

    # ---------------------------------------------------------------- the machines

    def _looks(self, db, lo, hi, to):
        """Week by week, because a year of them as rows would take more room than all numbers together."""
        for day in range(lo, hi + 1, 7):
            yield from db.measurements(self.midnights[day], self.midnights[day + 7] if day + 7 <= hi else to)

    def machines(self, db, first, last, points):
        """The looks at every machine, at most so many points for each. A point that stands for several shows the highest of them, each line
        by itself. A look that failed, or that nobody took, is None and never 0."""
        found = self.span(first, last)
        if found is None:
            return {"machines": [], "every": STEP_MINUTES}
        lo, hi = found
        n, step = hi - lo + 1, STEP_MINUTES * 60
        since = lambda text: int(datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp())      # noqa: E731
        to = self.midnight(self.days[hi] + timedelta(days=1))       # nothing of it is copied, so it does not end with the newest copy
        start = since(self.midnights[lo])
        group = max(1, -(-(min(since(to), since(self.until) + 3600) - start) // step // points))
        found, before = {}, {}
        for r in self._looks(db, max(0, lo - n), hi, to):
            m = found.setdefault(r["machine"], {"name": r["machine"], "cores": None, "memory": None, "storage": None, "last": None, "looks": {}, "seen": None})
            if r["not_measured_because"]:
                continue
            at, old = since(r["measured_at"]), m["seen"]
            m["seen"] = at, r["processor_busy_seconds_counter"], r["processor_total_seconds_counter"]
            busy = None
            if old and at - old[0] < 3 * step and None not in (*old, *m["seen"]) and m["seen"][2] > old[2]:      # after a new start they begin at 0
                busy = max(0, min(1, (m["seen"][1] - old[1]) / (m["seen"][2] - old[2])))
            memory, storage = (r[f"{x}_used_bytes"] / r[f"{x}_total_bytes"] if r[f"{x}_used_bytes"] is not None and r[f"{x}_total_bytes"] else None for x in ("memory", "storage"))
            if at < start:
                if storage is not None and storage > before.get(r["machine"], (-1,))[0]:
                    before[r["machine"]] = storage, r["measured_at"]
                continue
            m |= {"cores": r["processor_core_count"], "memory": r["memory_total_bytes"], "storage": r["storage_total_bytes"]}
            m["last"] = {"at": r["measured_at"], "values": [busy, memory, storage]}
            here = m["looks"].setdefault((at - start) // (step * group), [None, None, None, 0])
            for i, v in enumerate((busy, memory, storage)):
                if v is not None and (here[i] is None or v > here[i]):
                    here[i] = v
            here[3] += 1
            if storage is not None and storage > m.get("fullest", {"value": -1})["value"]:
                m["fullest"] = {"value": storage, "at": r["measured_at"]}
        recorded = self.first["machine_measurements"]
        whole = recorded is not None and recorded <= lo - n
        answer = []
        for m in found.values():
            looks, m["before"] = m.pop("looks"), before.get(m["name"], (None,))[0] if whole else None
            del m["seen"]
            count = max(looks) + 1 if looks else 0
            m["looks"] = [[None if (v := looks.get(i, (None,) * 4)[k]) is None else round(v, 4) for i in range(count)] for k in range(3)]
            m["counts"] = [looks[i][3] if i in looks else 0 for i in range(count)] if group > 1 else None
            if looks:
                answer.append(m)
        return {"machines": answer, "from": self.midnights[lo], "to": min(to, max([self.until, *(m["last"]["at"] for m in answer)])), "every": STEP_MINUTES * group, "looked_every": STEP_MINUTES,
                "first": self.first_time["machine_measurements"], "first_day": self.days[recorded].isoformat() if recorded is not None and recorded < len(self.days) else None}
