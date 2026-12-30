"""A small invented database with the hard cases in it, and the settings the page gets with it. The tests of the operations in
store.py and the tests of the page both read this one, so the two cannot mean different things by the same field.

    import statistics_example as example
    where = example.make(folder)            # a SQLite file, as store.open_to_read() takes it
    example.fill(db)                        # the same rows into any database that store.make() made

EVERY ROW IS HERE FOR A CASE, and the word beside it says for which. A row that is taken out leaves its case unchecked on both
sides, with nothing red. All names, codes, numbers and times are invented. It is the afternoon of NOW, and the zone is Toronto:
the clocks went back in the night of November 1, and forward in the night of March 14.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

import store

NOW = "2027-03-16 18:00:00"
STOPPED = "2027-03-13 06:00:00"     # when the copy of one table stopped

SETTINGS = {
    "time_zone": "America/Toronto",
    "zone_name": "Toronto",
    "agents": {"ada": "Ada", "ben": "Ben", "cy": "Cy"},
    "logs_begin": {"ada": "2027-02-01 14:00:00", "ben": "2027-03-01 14:00:00"},     # cy keeps no such log
    "people": {"chat:u1": "Dana", "chat:u2": "Eli"},
    "bug_code_pattern": r"^\d+B",
    "dropped_name_pattern": "^Dropped:",
    "finished_statuses": ["Merged", "Released"],
    "released_statuses": ["Released"],
    "kinds_of_tests": {"e2e": ["end-to-end"], "unit": ["unit tests"], "phones": ["phones"], "attacks": ["attack test"]},
    "planted_mistakes": ["planted mistakes"],
    "reviewing_agent_kinds": ["technical-expert"],
    "attacking_agent_kinds": ["pentest-engineer"],
    "waiting_for_a_tester": {"statuses": ["Testing"]},
    "ticket_link": "https://tracker.example.com/{notion_page_id}",
    "message_link": "https://chat.example.com/archives/{channel}/p{digits}",
    "may_open": {"dana@example.com": ["192.0.2.7", "2001:db8::7"]},
}


def ticket(number, code, name, status, version, owner, asked_at, **more):
    return {"notion_page_id": f"page-{number}", "code": code, "name": name, "status": status, "version": version, "owner": owner,
            "asked_at": asked_at, "copied_at": "2027-03-16 17:10:04", **more}


def step(number, assignment, what, happened_at, agent, **more):
    return {"step_id": number, "assignment": assignment, "step": what, "happened_at": happened_at, "agent": agent, **more}


def tokens(number, subagent, role, model, *four):
    new, written, read, out = four or [None] * 4
    return {"step_id": number, "subagent_id": subagent, "role": role, "model": model, "counted_at": "2027-03-16 17:10:20", "new_input_tokens": new,
            "cache_written_tokens": written, "cache_read_tokens": read, "output_tokens": out}


def run(process, assignment, phase, joined, started, ended, agent, exit_code=None, fingerprint=None, **more):
    """Its number is the time it joined and its process, as record_test.sh makes it."""
    at = int(datetime.strptime(joined, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())
    return {"test_run_id": f"{at}-{process}", "assignment": assignment, "phase": phase, "joined_queue_at": joined, "started_at": started, "ended_at": ended,
            "agent": agent, "exit_code": exit_code, "command_fingerprint": fingerprint, **more}


def question(number, assignment, asked_at, wait_ended_at, agent, **more):
    return {"question_id": number, "assignment": assignment, "asked_at": asked_at, "wait_ended_at": wait_ended_at, "agent": agent,
            "question_address": f"chat:channel:c1:18000000{number:02}.000100", **more}


def lines(commit, committed_at, agent, assignment, ticket_codes, **kinds):
    return [{"git_commit": commit * 40, "committed_at": committed_at, "agent": agent, "assignment": assignment, "ticket_codes": ticket_codes,
             "kind": kind.replace("_", " "), "lines_added": added, "lines_removed": removed} for kind, (added, removed) in kinds.items()]


def work(assignment, subagent, kind, began_at, ended_at, agent=None):
    return {"assignment": assignment, "subagent_id": subagent, "agent_kind": kind, "began_at": began_at, "ended_at": ended_at, "agent": agent}


def errand(number, agent, line, began_at=None, ended_at=None, **more):
    return {"errand_id": number, "agent": agent, "line": line, "began_at": began_at, "ended_at": ended_at, **more}


def look(machine, measured_at, busy, total, memory=None, storage=None, why=None):
    return {"machine": machine, "measured_at": measured_at, "not_measured_because": why, "seconds_since_start": None if why else 500000,
            "processor_core_count": None if why else 8, "processor_busy_seconds_counter": busy, "processor_total_seconds_counter": total,
            "memory_total_bytes": None if why else 64 * 2**30, "memory_used_bytes": memory, "storage_total_bytes": None if why else 2**40,
            "storage_used_bytes": storage}


ROWS = {
    "tickets": [
        ticket(1, "7F3", "Dark mode", "Released", "1.2", "Ada", "2027-03-01 15:00:00", merged_at="2027-03-09 16:00:00", live_at="2027-03-11 18:00:00",
               summary="The app gets dark colors.", requested_by="Dana", request_wording="could it be dark at night please"),
        ticket(2, "7B12", "The clock is an hour off", "Released", "1.2", "Ada", "2027-03-02 16:00:00", merged_at="2027-03-10",    # a day and no time
               live_at="2027-03-10 19:00:00", found_by="tester"),                                       # live with the server alone
        ticket(3, "7F20", "Share a list", "Released", "1.1", "ben", "2027-02-10 15:00:00", merged_at="2027-02-20", live_at="2027-02-24"),    # live on a day
        ticket(4, "7B31", "A list is empty after a restart", "Merged", "1.3", "Ada", "2027-03-08 15:00:00", merged_at="2027-03-12 20:30:00"),  # not live yet
        ticket(5, "7F9", "Sort by date", "Released", "1.0", "Ben", "2027-01-20 15:00:00", merged_at="2027-01-28"),   # live, and nobody wrote down the day
        ticket(6, "8F1", "Offline lists", "In work", "1.3", "Ben", "2027-03-10 15:00:00", request_link="https://chat.example.com/archives/c1/p1800000006000100"),
        ticket(7, "8B2", "Sharing fails without a name", "To do", None, None, "2027-03-15 15:00:00", found_by="user"),         # no version, no owner
        ticket(8, "7B5", "A typo in the menu", "Released", "1.1", "Ben", "2027-02-02 15:00:00", merged_at="2027-02-08", live_at="2027-02-24"),   # days in which
        ticket(9, "7B6", "The list jumps", "Released", "1.1", "Ben", "2027-02-05 15:00:00", merged_at="2027-02-09", live_at="2027-02-24"),    # no bug has a finder
        ticket(10, None, None, "To do", None, None, "2027-03-15 16:00:00"),                              # a page that somebody just made
    ],
    "assignment_tickets": [
        {"assignment": "ada/dark-mode", "ticket_code": "7F3"},
        {"assignment": "ada/dark-mode-attack", "ticket_code": "7F3"},                                    # a folder without a step, beside one with steps
        {"assignment": "ada/two-bugs", "ticket_code": "7B12"}, {"assignment": "ada/two-bugs", "ticket_code": "7B31"},      # work on two tickets
        {"assignment": "ben/offline-lists", "ticket_code": "8F1"},
    ],
    "folder_tickets": [
        {"assignment": "ben/old-sharing", "ticket_code": "7F20"},                                        # said later, by hand
        {"assignment": "ben/tools", "ticket_code": ""},                                                  # for no ticket, on purpose
        {"assignment": "cy/new-menu", "ticket_code": "9F9"},                                             # not among the tickets yet
        {"assignment": "ada/two-bugs", "ticket_code": "7F9"},                                            # what a step saved goes before it
        {"assignment": "blockers.md 7F3", "ticket_code": "7F3"}, {"assignment": "blockers.md 8F1", "ticket_code": "8F1"},     # questions from an agent's own list
    ],
    "steps": [
        step(1, "ada/dark-mode", "plan started", "2027-03-08 14:00:00", "ada"),
        step(2, "ada/dark-mode", "plan ready", "2027-03-08 15:00:00", "ada"),
        step(3, "ada/dark-mode", "plan declined", "2027-03-08 15:30:00", "ben", findings=3),
        step(4, "ada/dark-mode", "plan ready", "2027-03-08 16:30:00", "ada"),
        step(5, "ada/dark-mode", "plan accepted", "2027-03-08 17:00:00", "ben"),
        step(6, "ada/dark-mode", "code started", "2027-03-08 23:00:00", "ada"),                          # over midnight in Toronto
        step(7, "ada/dark-mode", "code ready", "2027-03-09 08:00:00", "ada", git_commit="1" * 40, git_base_commit="0" * 40, lines_added=100, lines_removed=20),
        step(8, "ada/dark-mode", "code started", "2027-03-09 08:10:00", "ada", withdrawn_reason="typed by mistake"),       # does not count
        step(9, "ada/dark-mode", "security review started", "2027-03-09 08:00:00", "cy"),
        step(10, "ada/dark-mode", "security review ready", "2027-03-09 10:00:00", "cy", findings=2),
        step(11, "ada/dark-mode", "code accepted", "2027-03-09 11:00:00", "ben"),
        step(12, "ada/two-bugs", "code started", "2027-03-10 14:00:00", "ada"),
        step(13, "ada/two-bugs", "tests started", "2027-03-10 14:10:00", "ada"),                         # beside the code
        step(14, "ada/two-bugs", "tests ready", "2027-03-10 15:00:00", "ada"),
        step(15, "ada/two-bugs", "code ready", "2027-03-10 16:00:00", "ada"),
        step(16, "ada/two-bugs", "code accepted", "2027-03-10 16:30:00", "ben"),
        step(17, "ben/offline-lists", "plan started", "2027-03-16 14:00:00", "ben"),                     # still open
    ],
    "step_tokens": [
        tokens(1, "a1", "engineer", "example-model-5", 10_000, 20_000, 300_000, 5_000),
        tokens(3, "a2", "expert", "example-model-5", 4_000, 9_000, 100_000, 2_000),
        tokens(6, "a1", "engineer", "example-model-5", 50_000, 80_000, 4_000_000, 30_000),
        tokens(6, "a1", "engineer", "example-small-2", 1_000, 2_000, 10_000, 500),                       # two models in one step
        tokens(6, "a3", "engineer's helper", None, 700, 0, 0, 90),                                       # counted before the model was kept
        tokens(9, "a4", "security reviewer", None),                                                      # its log is gone
        tokens(12, "a5", "engineer", "example-model-5", 7_001, 3_000, 90_000, 4_000),
        tokens(17, "b1", "engineer", "example-model-5", 900, 800, 7_000, 600),
    ],
    "test_runs": [
        run(10, None, "unit tests", "2026-11-01 05:30:00", "2026-11-01 05:30:00", "2026-11-01 06:30:00", "ada"),      # half past one, and an hour later again
        run(11, "ada/dark-mode", "end-to-end", "2027-03-09 03:40:00", "2027-03-09 04:40:00", "2027-03-09 05:20:00", "ada", 1, "f" * 16),
        run(12, "ada/dark-mode", "end-to-end", "2027-03-09 06:00:00", "2027-03-09 06:00:00", "2027-03-09 06:40:00", "ada", 0, "f" * 16),   # repeated
        run(13, "ada/dark-mode", "unit tests", "2027-03-09 03:41:40", "2027-03-09 03:41:40", "2027-03-09 03:43:00", "ada", 0, "e" * 16),
        run(14, "ada/dark-mode", "attack test", "2027-03-09 08:30:00", "2027-03-09 08:30:00", "2027-03-09 08:50:00", "cy", 0, "d" * 16),
        run(15, "ada/dark-mode", "planted mistakes", "2027-03-09 08:31:40", "2027-03-09 08:31:40", "2027-03-09 08:35:00", "ada", 1, "c" * 16),
        run(16, "ada/two-bugs", "unit tests", "2027-03-10 14:20:00", "2027-03-10 14:21:00", None, "ada", None, "b" * 16,
            found_gone_at="2027-03-10 15:10:00"),                                                        # nobody saved its end
        run(17, "ada/two-bugs", "unit tests", "2027-03-10 14:40:00", "2027-03-10 14:40:00", "2027-03-10 14:45:00", "ada", None, "b" * 16),   # no result
        run(18, "ben/notes", "end-to-end", "2027-02-28 15:00:00", "2027-02-28 15:00:00", "2027-02-28 15:30:00", "ben", 1, "a" * 16),    # red
        run(19, "ben/notes", "end-to-end", "2027-03-05 15:00:00", "2027-03-05 16:00:00", "2027-03-05 16:00:00", "ben", 75, "a" * 16),  # never got to start
        run(20, "ben/notes", "end-to-end", "2027-03-10 15:00:00", "2027-03-10 15:00:00", "2027-03-10 15:30:00", "ben", 0, "a" * 16),  # and again, ten days later
        run(21, None, "unit tests", "2027-03-14 06:30:00", "2027-03-14 06:30:00", "2027-03-14 07:30:00", "ben", 0, "9" * 16),        # half past one to half past three
        run(22, "ben/offline-lists", "end-to-end", "2027-03-16 17:30:00", None, None, "ben", None, "8" * 16),                        # waits
        run(23, "ben/offline-lists", "unit tests", "2027-03-16 17:40:00", "2027-03-16 17:41:00", None, "ben", None, "7" * 16),       # runs
        run(24, None, "phones", "2027-03-15 14:00:00", "2027-03-15 15:00:00", "2027-03-15 17:00:00", "cy", 0, "6" * 16),             # no assignment
        run(26, "ben/old-sharing", "unit tests", "2027-02-18 16:10:00", "2027-02-18 16:10:00", "2027-02-18 16:12:00", "ben", 0, "5" * 16),   # its ticket was said later
        run(25, "ada/dark-mode", None, "2027-03-09 09:00:00", None, "2027-03-09 09:20:00", "ada"),                                   # stopped in the queue
    ],
    "questions": [
        question(1, "ada/dark-mode", "2027-03-08 17:30:00", "2027-03-08 20:30:00", "ada", person_chat_id="chat:u1", answer_address="chat:channel:c1:1800000099.000100",
                 working_time_during_wait="2027-03-08 17:30 to 20:30"),
        question(2, "ada/dark-mode", "2027-03-09 11:30:00", "2027-03-09 12:10:00", "ada", asked_agent="ben"),                    # another agent was asked
        question(3, "ben/offline-lists", "2027-03-12 20:00:00", None, "ben", person_chat_id="chat:u2",                           # open, over a weekend
                 working_time_during_wait="2027-03-12 20:00 to 22:00; 2027-03-15 13:00 to 21:00; 2027-03-16 13:00 to 17:10"),
        question(4, "ben/offline-lists", "2027-03-16 14:30:00", None, "ben", person_chat_id="chat:u1", withdrawn_reason="wrong person"),
        question(5, "ada/two-bugs", "2027-03-10 14:30:00", "2027-03-10 14:31:00", "ada", person_chat_id="chat:u1"),              # working hours not known
        question(6, "blockers.md 7F3", "2027-03-09 13:10:00", "2027-03-09 15:10:00", "ada", person_chat_id="chat:u2", question_address=None,         # the hourly copy
                 last_seen_in_blockers_at="2027-03-09 14:10:00", working_time_during_wait="2027-03-09 14:00 to 15:10"),                               # saw its row go
        question(7, "blockers.md 8F1", "2027-03-16 15:10:00", None, "ben", asked_agent="cy", question_address=None, last_seen_in_blockers_at="2027-03-16 17:10:00"),   # its row stands
    ],
    "engagements": [
        {"assignment": "ada/dark-mode", "agent": "ada", "subagent_id": "a1", "model": "example-model-5", "reasoning_effort": "max"},
    ],
    "machine_measurements": [
        look("The server", "2027-03-16 17:45:00", 1000.0, 8000.0, 20 * 2**30, 300 * 2**30),
        look("The build Mac", "2027-03-16 17:45:00", None, None, why="timed out"),                       # did not answer
        look("The server", "2027-03-16 17:50:00", 1600.0, 10400.0, 24 * 2**30, 301 * 2**30),
        look("The build Mac", "2027-03-16 17:50:00", 50.0, 400.0, 8 * 2**30, 200 * 2**30),
        look("The server", "2027-03-16 17:55:00", 10.0, 80.0, 6 * 2**30, 301 * 2**30),                   # it was started anew
    ],
    "releases": [
        {"name": "1.0", "version": "1.0", "git_commit": "a0" * 20, "server_live_at": "2027-02-01 19:00:00", "link": None},       # nobody knows the stores' day
        {"name": "1.1", "version": "1.1", "git_commit": "a1" * 20, "server_live_at": "2027-02-23 19:00:00", "stores_live_at": "2027-02-24"},    # a day alone
        {"name": "1.2.40", "version": "1.2", "git_commit": "a2" * 20, "server_live_at": "2027-03-10 19:00:00"},                  # the server alone
        {"name": "1.2", "version": "1.2", "git_commit": "a3" * 20, "server_live_at": "2027-03-11 14:00:00", "stores_live_at": "2027-03-11 18:00:00",
         "link": "https://releases.example.com/1.2"},                                                    # both, with the time
    ],
    "landed_lines": [
        *lines("1", "2027-03-09 05:30:00", "ada", "ada/dark-mode", "7F3", implementation=(80, 20), unit_tests=(40, 0), e2e_tests=(60, 5)),    # the evening before in Toronto
        *lines("2", "2027-03-10 15:50:00", "ada", "ada/two-bugs", None, implementation=(10, 30), not_counted=(4000, 3900)),      # it names no ticket: those of its work
        *lines("3", "2027-03-10 15:55:00", "ada", "ada/two-bugs", "7B12, 7B31", unit_tests=(25, 0)),
        *lines("4", "2027-03-12 15:00:00", None, None, None, documents_and_plans=(12, 2)),               # a person's, for no ticket
        *lines("6", "2027-02-19 15:00:00", "ben", "ben/old-sharing", None, implementation=(30, 4)),      # the same
        *lines("5", "2027-03-09 09:00:00", "cy", "ada/dark-mode", "7F31", penetration_testing=(70, 0)),  # a code that only begins like another
    ],
    "account_switches": [
        {"agent": "ada", "switched_at": "2027-03-09 04:55:00"}, {"agent": "ben", "switched_at": "2027-03-15 20:00:00"},
    ],
    "standstills": [
        {"agent": "ada", "account_used_up_at": "2027-03-09 04:00:00", "went_on_at": "2027-03-09 04:55:00"},
        {"agent": "ben", "account_used_up_at": "2027-03-16 17:20:00", "went_on_at": None},               # still going on
    ],
    "working_times": [
        work("ada/dark-mode", "a1", "software-engineer", "2027-03-08 14:00:00", "2027-03-08 14:50:00"),
        work("ada/dark-mode", "a2", "technical-expert", "2027-03-08 15:05:00", "2027-03-08 15:30:00"),
        work("ada/dark-mode", "a1", "software-engineer", "2027-03-08 23:00:00", "2027-03-09 05:30:00"),  # over midnight in Toronto
        work("ada/dark-mode", "a3", "software-engineer", "2027-03-09 01:00:00", "2027-03-09 02:00:00"),  # two at the same time
        work("ada/dark-mode", "a4", "pentest-engineer", "2027-03-09 08:05:00", "2027-03-09 09:50:00"),
        work("ada/dark-mode-attack", "a4", "pentest-engineer", "2027-03-09 09:50:00", "2027-03-09 10:20:00"),       # in a copy of their own
        work("ada/dark-mode-attack", "a7", "software-engineer", "2027-03-09 10:00:00", "2027-03-09 10:10:00"),      # there with no step of its own
        work("ada/two-bugs", "a5", "software-engineer", "2027-03-10 13:40:00", "2027-03-10 14:00:00"),   # before the first step of its folder
        work("ada/two-bugs", "a5", "software-engineer", "2027-03-10 14:00:00", "2027-03-10 15:55:00"),
        work("ben/old-sharing", "b3", "software-engineer", "2027-03-10 16:00:00", "2027-03-10 16:30:00"),
        work("ben/tools", "b4", "software-engineer", "2027-03-10 17:00:00", "2027-03-10 17:20:00"),
        work("cy/new-menu", "c2", "software-engineer", "2027-03-10 17:30:00", "2027-03-10 17:40:00"),
        work(None, "c1", "ui-ux-designer", "2027-03-10 18:00:00", "2027-03-10 18:30:00"),                # its log names no folder at all
        work("ben/notes", "b2", None, "2027-03-10 14:50:00", "2027-03-10 15:40:00"),                     # work without a step and without a ticket
        work("ada/dark-mode", "a6", "software-engineer", "2027-03-12 15:00:00", "2027-03-12 15:20:00"),  # no step any more in that time
        work("ben/offline-lists", "b1", "software-engineer", "2027-03-16 14:00:00", "2027-03-16 17:05:00"),
    ],
    "copies": [{"copied_table": t, "complete_until": STOPPED if t == "account_switches" else "2027-03-16 17:10:00"} for t in (     # one source stopped answering
        "account_switches", "landed_lines", "questions", "releases", "standstills", "step_tokens", "tickets", "working_times")],
}


def fill(db):
    """These rows into a database that is empty."""
    with store.writing(db):
        for table, rows in ROWS.items():
            db.insert_rows(table, rows)


def make(folder):
    """A SQLite file in this folder, and page.json with the settings beside it. Returns what store.open_to_read() takes."""
    where = {"kind": "sqlite", "file": str(Path(folder) / "example.sqlite3")}
    db = store.make(where)
    try:
        fill(db)
    finally:
        db.close()
    (Path(folder) / "page.json").write_text(json.dumps(SETTINGS, indent=2), encoding="utf-8")
    return where
