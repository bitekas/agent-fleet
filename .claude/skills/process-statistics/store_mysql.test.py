#!/usr/bin/env python3
"""MySQL behind store.py: the whole contract of store.test.py on a real server, what only MySQL can do wrong, and the move there
and back.

THE SERVER IS THE TEST'S OWN: `mysqld` in a temporary folder, as an ordinary user, with a socket and no network, ended with the
test. Nothing here takes the address of a server: one day it would be given the one that is in use. Without `mysqld` (Ubuntu:
mysql-server-core) or PyMySQL (installation/requirements.txt) there is NO VERDICT, exit 3, and no "skipped": whoever
reads "passed" must be able to believe that MySQL was asked.

All names, codes and times are invented.

Run: python3 .claude/skills/process-statistics/store_mysql.test.py [-k <name>]
"""
import contextlib
import importlib.util
import itertools
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import warnings
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "lib"))
import process_statistics as ps  # noqa: E402
import store  # noqa: E402
import store_mysql  # noqa: E402
from fleetlib import _testkit  # noqa: E402


def cases_of(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


the_contract, the_program = cases_of("the_contract", "store.test.py"), cases_of("the_program", "process_statistics.test.py")
WORDS, DAY = the_contract.WORDS, the_contract.DAY
MYSQLD = shutil.which("mysqld", path=os.environ.get("PATH", "") + ":/usr/sbin")
# Small, and without the folder for files that Ubuntu's build names: only the package mysql-server makes it, and where there is just
# mysql-server-core the server does not start without it.
SMALL = ["--innodb-redo-log-capacity=8M", "--innodb-buffer-pool-size=16M", "--innodb-use-native-aio=OFF", "--performance-schema=OFF", "--secure-file-priv=NULL"]
# Where the temporary folder is on a disk, waiting for it was most of the test's time. No binary log and no file per table, as in
# database_container.py. And nosync, for this server only: it is thrown away, and no case takes the power from it.
SMALL += ["--skip-log-bin", "--skip-innodb-file-per-table", "--innodb-flush-method=nosync"]


class Server:
    """One for all cases: a second one would cost some seconds and some hundred megabytes."""

    def __init__(self):
        self.folder = Path(tempfile.mkdtemp(prefix="stats-"))       # short, because a socket's path has 107 bytes
        self.socket, self.log = str(self.folder / "s"), self.folder / "log"
        self.process = None
        if code := self.run("--initialize-insecure").wait(timeout=300):
            self.no_verdict(f"was not set up (exit {code}; -9 is what a machine or a container without memory does)")

    def run(self, *more):
        with open(self.log, "ab") as log:
            return subprocess.Popen([MYSQLD, "--no-defaults", f"--datadir={self.folder / 'data'}", *SMALL, *more], stdout=log, stderr=log)

    def start(self):
        self.process = self.run(f"--socket={self.socket}", "--skip-networking", "--mysqlx=OFF", f"--pid-file={self.folder / 'pid'}")
        until = time.monotonic() + 120
        while True:
            try:
                return store_mysql.open_server(self.where()).close()
            except store_mysql.Unreachable:
                if self.process.poll() is not None or time.monotonic() > until:
                    self.no_verdict("did not start")
                time.sleep(0.1)

    def no_verdict(self, why):
        raise SystemExit(f"NO VERDICT: the test's own MySQL server {why}:\n" + self.log.read_text(errors="replace")[-3000:])

    def stop(self):
        self.process.terminate()
        self.process.wait(timeout=120)

    def where(self):
        return {"kind": "mysql", "socket": self.socket, "user": "root"}


def setUpModule():
    global SERVER
    SERVER = Server()
    unittest.addModuleCleanup(shutil.rmtree, SERVER.folder, True)
    SERVER.start()
    unittest.addModuleCleanup(SERVER.stop)
    unittest.enterModuleContext(unittest.mock.patch.object(store_mysql, "open_server", patient(store_mysql.open_server, store.BUSY_SECS)))


def patient(open_server, usual):
    """A case is not about how busy the machine's disk is, and that can hold up the server's writes for more than a minute. With the
    program's 10 seconds for an answer the case is over then, but not its statement in the server: that one keeps its lock, and the
    next cases wait for it in vain. So an answer has two minutes here. A case about the program's own limits sets another BUSY_SECS,
    and nothing is changed for it. What stays is the program's 5 seconds for a turn: where one writer waits for another, a standstill
    can still end the case, and only that one."""
    def opened(where, wait=usual, answer_secs=None):
        return open_server(where, wait, answer_secs or (120 if wait == usual else None))
    return opened


class OnMySql:
    def place(self):
        """A database of its own for each case."""
        self.number = getattr(self, "number", 0) + 1
        file = self.tmp / f"{self.number}.sqlite3"
        name = f"process_statistics_{self.number}"
        self.addCleanup(self.ask, f"DROP DATABASE IF EXISTS {name}")
        return {**SERVER.where(), "database": name, "file": str(file)}

    def ask(self, statement, *values):
        server = store_mysql.Database(store_mysql.open_server(SERVER.where(), 60), None, 60)
        try:
            return [*server.execute(statement, values)]
        finally:
            server.close()


class MySql(OnMySql, the_contract.Contract, _testkit.IsolatedTest):
    def setUp(self):
        super().setUp()
        store.choose(self.where)        # so that a writer finds it in use

    def test_a_writer_that_waited_sees_what_the_one_before_it_saved(self):
        """Also when a commit takes its time, as on a slow disk: the turn goes on after it and never before."""
        execute = store_mysql.Database.execute

        def slowly(db, statement, values=()):
            time.sleep(0.3 * (statement == "COMMIT"))
            return execute(db, statement, values)
        with unittest.mock.patch.object(store_mysql.Database, "execute", slowly):
            super().test_a_writer_that_waited_sees_what_the_one_before_it_saved()

    # -------------------------------------------------------------- what only MySQL does

    def test_every_text_with_an_index_and_every_time_can_be_searched(self):
        types = {(r["t"], r["c"]): r["k"] for r in self.ask(
            "SELECT table_name AS t, column_name AS c, column_type AS k FROM information_schema.columns WHERE table_schema = ?", self.where["database"])}
        self.assertEqual({k for (t, c), k in types.items() if c.endswith("_at")}, {"varchar(512)"})
        self.assertEqual({types[place] for place in store.INDEXED.values()}, {"varchar(512)", "bigint"})
        self.assertEqual(types["tickets", "request_wording"], "longtext")

    def test_what_the_server_says_of_a_damaged_table_is_passed_on(self):
        with unittest.mock.patch.object(self.db.database, "execute", lambda *_: [{"Msg_text": "OK"}, {"Msg_text": "Corrupt"}]):
            self.assertEqual(self.db.damage(), "Corrupt")

    def test_what_a_killed_one_left_half_made_is_finished(self):
        where = self.place()
        self.ask(f"CREATE DATABASE {where['database']} {store_mysql.TEXTS}")
        self.ask(f"CREATE TABLE {where['database']}.steps (step_id BIGINT AUTO_INCREMENT PRIMARY KEY, assignment VARCHAR(512)) {store_mysql.TEXTS}")
        db = self.kept(store.open_store(where))
        self.assertFalse(db.database.lacks(store.TABLES, store.INDEXED))
        self.assertEqual(db.all_rows("steps"), [])

    def test_a_whole_table_is_read_without_a_sort_and_not_held(self):
        """With 200,000 rows a sort fills the server's temporary storage, and the server is gone."""
        with store.writing(self.db):
            for n in range(500):
                self.db.note_test_run(f"{1799679600 + n * 7 % 500}-{n}", assignment="ada/a", joined_queue_at=f"t{n}")
        for table in store.TABLES:
            with self.subTest(table):
                asked = []
                with unittest.mock.patch.object(self.db.database, "stream", asked.append):
                    self.db.every(table, store.names(table)[0])
                self.assertNotIn("filesort", str([*self.db.database.execute("EXPLAIN " + asked[0])]))
        self.assertIn("filesort", str([*self.db.database.execute("EXPLAIN SELECT phase FROM test_runs ORDER BY joined_queue_at")]), "this is how the server names one")
        rows = self.db.every("test_runs", "joined_queue_at")
        next(rows)
        with self.assertWarnsRegex(UserWarning, "left incomplete"):       # the driver has not taken the rest of them from the server yet
            self.db.count_rows("test_runs")

    def test_only_single_values_reach_the_driver(self):
        for value in (["x"], ("x", "y"), {"a": 1}, b"x", True, {1}):
            with self.assertRaises(TypeError, msg=str(value)), store.writing(self.db):
                self.db.add_step(assignment="ada/a", step=value)
            with self.assertRaises(TypeError, msg=str(value)), store.writing(self.db):
                self.db.insert_rows("steps", [{"assignment": "ada/a"}, {"assignment": value}])
        self.assertEqual(self.db.assignments(), [])

    def test_a_rollback_that_fails_does_not_hide_the_first_error(self):
        db = self.other()
        with self.assertRaises(ZeroDivisionError):
            with store.writing(db):
                db.add_step(assignment="ada/lost", step="code started", happened_at="t")
                [mine] = [r["Id"] for r in self.ask("SHOW PROCESSLIST") if r["db"] == self.where["database"] and self.of(db) == r["Id"]]
                self.ask(f"KILL {mine}")
                1 / 0
        self.add("ada/next")
        self.assertEqual(self.db.assignments(), ["ada/next"], "nothing of it was saved, and its turn went to the next one")

    def test_a_rollback_that_the_server_refuses_gives_the_turn_away_too(self):
        db = self.other()
        execute = db.database.execute

        def refuses(statement, values=()):
            if statement == "ROLLBACK":
                raise store_mysql.Error("no")
            return execute(statement, values)
        db.database.execute = refuses
        with self.assertRaises(ZeroDivisionError), store.writing(db):
            db.add_step(assignment="ada/lost", step="code started", happened_at="t")
            1 / 0
        self.add("ada/next")
        self.assertEqual(self.db.assignments(), ["ada/next"])

    def of(self, db):
        return db.database.server.thread_id()

    def test_a_restore_that_fails_at_its_last_row_changes_nothing(self):
        self.filled()
        before, there = self.everything(self.db), sorted(self.tmp.iterdir())
        source, copy = self.kept(store.make({"kind": "sqlite", "file": str(self.tmp / "source.sqlite3")})), store.copy
        self.add("ben/restored", db=source)

        def fails(rows, target):
            copy(rows, target)
            if isinstance(target.database, store_mysql.Database):       # what was there is in its file already
                raise store.Trouble("no")
        with unittest.mock.patch.object(store, "copy", fails), self.assertRaisesRegex(store.Trouble, "no"):
            store.put(self.where, source, "until-1")
        self.assertEqual((self.everything(self.other()), [p for p in sorted(self.tmp.iterdir()) if "source" not in p.name]), (before, there))

    def test_work_on_whole_tables_has_time(self):
        """A server that needs 2.5 seconds for a whole table, and an ordinary connection that waits 2 for an answer."""
        self.filled()
        source = self.kept(store.make({"kind": "sqlite", "file": str(self.tmp / "source.sqlite3")}))
        self.add("ben/restored", db=source)
        execute, done = store_mysql.Database.execute, []

        def slowly(db, statement, values=()):
            if statement.startswith(("DELETE FROM test_runs", "CHECK TABLE")):
                done.append(statement.split()[0])
                execute(db, "DO SLEEP(2.5)")
            return execute(db, statement, values)
        with unittest.mock.patch.object(store, "BUSY_SECS", 1), unittest.mock.patch.object(store_mysql.Database, "execute", slowly):
            with self.assertRaises(store_mysql.Error) as caught:
                self.other().damage()
            self.assertTrue(store.is_away(caught.exception), "and that is no damage")
            with self.assertRaises(store_mysql.Error), store.writing(ordinary := self.other()):
                ordinary.replace_rows("test_runs", [])
            self.assertIsNone(self.kept(store.open_store(self.where, store.WHOLE_SECS)).damage())
            new, _ = store.put(self.where, source, "until-1")
        self.assertEqual((self.kept(new).assignments(), done), (["ben/restored"], ["CHECK", "DELETE", "CHECK", "DELETE"]))

    def test_the_limit_of_the_server_for_a_query_is_not_ours(self):
        """A server that ends every SELECT after a millisecond, and a table that takes longer to read."""
        with store.writing(self.db):
            self.db.insert_rows("test_runs", [{"test_run_id": str(n), "assignment": "ada/a", "agent": "a" * 200} for n in range(5000)])
        self.addCleanup(self.ask, "SET GLOBAL max_execution_time = 0")
        self.ask("SET GLOBAL max_execution_time = 1")
        with contextlib.closing(store_mysql.driver().connect(unix_socket=SERVER.socket, user="root", database=self.where["database"])) as another:
            with self.assertRaises(store_mysql.driver().MySQLError, msg="the control: the table is read within the limit, so this case shows nothing") as ended:
                another.cursor().execute("SELECT * FROM test_runs")
            self.assertEqual(ended.exception.args[0], 3024)
        self.assertEqual(len(self.other().all_rows("test_runs")), 5000)

    def test_a_connection_that_breaks_is_an_error_worth_trying_again(self):
        db = self.other()
        self.ask(f"KILL {self.of(db)}")
        with self.assertRaises(store.failures()) as caught:
            self.add(db=db)
        self.assertTrue(store.is_away(caught.exception))
        with self.assertRaises(store.failures()) as caught, store.writing(self.db):
            self.db.insert_rows("tickets", [{"notion_page_id": WORDS}] * 2)
        self.assertFalse(store.is_away(caught.exception), "the control: a row that is refused will be refused again")
        with self.assertRaises(store.failures()) as caught:
            self.add("ada/\udcff")
        self.assertFalse(store.is_away(caught.exception), "so will a folder's name that is no text, and it holds up no step after it")

    def test_no_server_no_user_and_no_database_are_told_apart(self):
        nobody = {**self.where, "user": "nobody_here"}
        with self.assertRaises(store_mysql.Unreachable) as caught:
            store.open_store(nobody)
        self.assertIn(caught.exception.number, (1045, 1698))
        with self.assertRaises(store_mysql.Unreachable) as caught:
            store.open_store({**self.where, "socket": str(self.tmp / "none")})
        self.assertNotIn(caught.exception.number, (1045, 1698, 3118))
        with self.assertRaisesRegex(store.Trouble, "any more"):
            store.open_store({**self.where, "database": "process_statistics_none"})
        self.assertRaises(store.NoDatabase, store.open_store, {**self.where, "database": "process_statistics_none", "file": str(self.tmp / "no choice")})
        self.assertEqual((store.is_there(self.where), store.is_there({**self.where, "database": "process_statistics_none"})), (True, False))

    def test_a_server_that_starts_again_has_everything(self):
        self.filled()
        before = self.everything(self.db)
        SERVER.stop()
        began = time.monotonic()
        with self.assertRaises(store.failures()):
            store.open_store(self.where)
        self.assertLess(time.monotonic() - began, store.BUSY_SECS, "a server that is not there is no reason to wait")
        SERVER.start()
        self.assertEqual(self.everything(self.other()), before)


class TheMove(OnMySql, _testkit.IsolatedTest):
    """From SQLite to MySQL and back."""
    everything, filled, look, add, kept = (getattr(the_contract.Contract, f) for f in ("everything", "filled", "look", "add", "kept"))

    def setUp(self):
        super().setUp()
        self.file = self.tmp / "1ab.sqlite3"
        self.db = self.kept(store.make(store.chosen(self.file)))
        connection = self.tmp / "connection.json"
        connection.write_text(json.dumps(SERVER.where()))
        self.mysql = store.connection(connection, self.file)
        self.addCleanup(self.ask, f"DROP DATABASE IF EXISTS {self.mysql['database']}")

    def names(self):
        return sorted(p.name for p in self.tmp.glob("1ab*"))

    def test_one_with_time_for_whole_tables_has_it_in_the_new_one_too(self):
        long, open_server, limits = self.kept(store.open_store(store.chosen(self.file), store.WHOLE_SECS)), store_mysql.open_server, set()
        self.kept(store.move(self.db, self.mysql, "until-1")[0])

        def noted(where, wait=5, answer_secs=None):
            limits.add(answer_secs)
            return open_server(where, wait, answer_secs)
        with unittest.mock.patch.object(store_mysql, "open_server", noted), store.writing(long):
            self.assertEqual((long.where, limits), (self.mysql, {store.WHOLE_SECS}))

    def test_there_and_back_every_row_is_the_same(self):
        self.filled()
        before = self.everything(self.db)
        there, files = store.move(self.db, self.mysql, "until-1")
        self.assertEqual(self.everything(self.kept(there)), before)
        self.assertEqual(store.chosen(self.file), self.mysql)
        self.assertEqual((self.file.exists(), [Path(f).name for f in files if f.endswith("3")]), (False, ["1ab.until-1.sqlite3"]), "a program that knows no choice misses the file")
        self.assertEqual(self.everything(self.kept(store.connect(files[0]))), before, "and the old one is whole")
        self.assertEqual((self.tmp / "1ab.database.json").stat().st_mode & 0o777, 0o600)
        new = self.add("ben/new", db=there)
        self.assertGreater(new, max(r["step_id"] for r in before["steps"]))
        after = self.everything(there)
        back, _ = store.move(there, {"kind": "sqlite", "file": str(self.file)}, "until-2")
        self.assertEqual(self.everything(self.kept(back)), after)
        self.assertEqual((store.chosen(self.file)["kind"], (self.tmp / "1ab.database.json").exists()), ("sqlite", False))
        self.add("cy/newer", db=back)
        newest = self.everything(back)
        again, files = store.move(back, self.mysql, "until-3")
        self.assertEqual(self.everything(self.kept(again)), newest)
        kept = [self.everything(self.kept(store.connect(f))) for f in files if f.endswith("sqlite3")]
        self.assertEqual((len(kept), kept.count(newest), kept.count(after)), (2, 1, 1), "MySQL's rows from the first time and the SQLite file, each in a file of its own")

    def test_writers_that_wait_during_a_move_go_on_in_the_new_one(self):
        """There and back. The control is the same without the look after the turn: those steps are in what was put aside."""
        put, is_in_use = store.put, store.Store.is_in_use
        self.addCleanup(setattr, store, "put", put)
        self.addCleanup(setattr, store.Store, "is_in_use", is_in_use)
        for number, (way, how) in enumerate(itertools.product(("mysql", "sqlite"), ("with", "without"))):
            with self.subTest(way, look=how):
                file = self.tmp / f"case{number}.sqlite3"
                places = {"sqlite": {"kind": "sqlite", "file": str(file)}, "mysql": {**self.mysql, "database": f"process_statistics_case{number}", "file": str(file)}}
                self.addCleanup(self.ask, f"DROP DATABASE IF EXISTS {places['mysql']['database']}")
                old = self.kept(store.make(places["sqlite"]))
                if way == "sqlite":
                    old = self.kept(store.move(old, places["mysql"], "until-1")[0])
                at_work, opened = threading.Event(), threading.Barrier(5)

                def slow(*what):
                    at_work.set()
                    time.sleep(0.5)
                    return put(*what)

                def write():
                    mine = store.open_store(store.chosen(file))
                    opened.wait()
                    at_work.wait()
                    self.add("ada/waited", db=mine)
                    mine.close()
                writers = [threading.Thread(target=write) for _ in range(4)]
                for w in writers:
                    w.start()
                opened.wait()
                store.put, store.Store.is_in_use = slow, is_in_use if how == "with" else lambda db: True
                new, _ = store.move(old, places[way], "until-2")
                for w in writers:
                    w.join()
                store.put, store.Store.is_in_use = put, is_in_use
                self.assertEqual(len(self.kept(new).steps_of("ada/waited")), 4 if how == "with" else 0)

    def test_a_move_that_fails_changes_nothing(self):
        self.filled()
        before, names = self.everything(self.db), self.names()
        in_order = store.in_order
        self.addCleanup(setattr, store, "in_order", in_order)
        calls = iter(range(100))
        store.in_order = lambda rows: next(calls)       # nothing comes back as it was given
        self.assertRaises(store.Trouble, store.move, self.db, self.mysql, "until-1")
        store.in_order = in_order
        self.assertEqual((self.everything(self.db), store.chosen(self.file)["kind"]), (before, "sqlite"))
        self.assertEqual([n for n in self.names() if not n.endswith(("-wal", "-shm"))], [n for n in names if not n.endswith(("-wal", "-shm"))])
        self.assertTrue(self.add("ada/next"), "and it goes on")
        new, _ = store.move(self.db, self.mysql, "until-1")
        self.assertIn("ada/next", self.kept(new).assignments())

    def test_a_server_that_is_not_there_is_no_place_to_move_to(self):
        before = self.names()
        self.assertRaises(store_mysql.Unreachable, store.move, self.db, {**self.mysql, "socket": str(self.tmp / "none")}, "until-1")
        self.assertEqual((self.names(), store.chosen(self.file)["kind"]), (before, "sqlite"))


class TheProgram(OnMySql, the_program.Case):
    """process_statistics.py by its commands, with MySQL behind it."""
    check, log, message = the_program.Install.check, the_program.Assignments.log, staticmethod(the_program.message)

    def setUp(self):
        super().setUp()
        warnings.simplefilter("ignore", ResourceWarning)        # the program leaves closing to the end of its process, and here it has none
        self.connection = self.tmp / "connection.json"
        self.connection.write_text(json.dumps(SERVER.where()))
        self.addCleanup(self.ask, f"DROP DATABASE IF EXISTS process_statistics_{the_program.DB_ID.replace('-', '_')}")

    def a_day(self):
        """Every kind of record once, and what was said to each."""
        self.be("ben")
        self.be("ada")
        at, said, d = the_program.at, [], self.folder("a", "7F3, 7F4")
        self.log("ada", "a1b2", [("example-model-5", "max")])

        def do(when, *what, code=0):
            self.time = at(when)
            said.append(self.do(*what, code=code))
        run = f"{int(at('10:20').timestamp())}-5"
        do("10:00", "record", "plan-started", "--in", d)
        do("10:10", "record", "plan-ready", "--in", d)
        do("10:15", "record", "plan-accepted", "--in", d, "--engineer", "a1b2")
        with unittest.mock.patch.dict(os.environ, PROCESS_STATISTICS_RESULT="1"):
            for event, when in (("joined", "10:20"), ("started", "10:25"), ("ended", "10:45")):
                do(when, "record", "test", event, "--run", run, "--at", int(at(when).timestamp()), "--in", d, "--command", "probes")
        do("11:00", "record", "question", "--in", d, "--person", the_program.PERSON, "--message", self.message(at("11:00")))
        do("11:30", "record", "answer", "--question", 1, "--dropped")
        do("12:00", "record", "code-ready", "--in", d)
        do("12:01", "record", "code-ready", "--in", d)
        do("12:02", "record", "withdraw", "--step", 5, "--reason", "typed twice")
        do("12:05", "record", "attack-started", "--in", d)
        do("12:06", "record", "security-review-started", "--in", d)
        do("12:10", "record", "question", "--in", d, "--agent", "ben")
        do("12:11", "record", "question", "--in", d, "--agent", "ben")
        do("12:12", "record", "question", "--in", d, "--agent", "carl", code=2)
        do("12:15", "record", "answer", "--question", 2)
        do("12:20", "record", "attack-ready", "--in", d, "--findings", 0)
        do("12:21", "record", "security-review-ready", "--in", d)
        do("12:25", "record", "code-declined", "--in", d, "--findings", 3)
        do("12:26", "record", "tests-started", "--in", d)
        do("12:27", "record", "tests-ready", "--in", d)
        do("12:28", "record", "code-ready", "--in", d)
        do("12:30", "record", "code-accepted", "--in", d, "--engineer", "a1b2")
        do("12:40", "record", "code-started", "--in", self.folder("a", "9F9"), code=2)
        self.folder("a", "7F3, 7F4")
        do("13:00", "show", "7F3")
        return said

    def test_every_command_says_and_saves_the_same(self):
        with_sqlite = self.a_day()
        rows = {t: store.open_store(ps.database()).all_rows(t) for t in store.TABLES}
        self.assertTrue(all(rows[t] for t in ("steps", "test_runs", "questions", "engagements", "assignment_tickets")))
        self.assertEqual([{r[f] for r in rows[t]} for t, f in (("steps", "findings"), ("test_runs", "exit_code"), ("questions", "asked_agent"))],
                         [{None, 0, 3}, {1}, {None, "ben"}])
        self.assertTrue(rows["test_runs"][0]["command_fingerprint"])
        self.do("create", "--from", self.backup_of_nothing())
        self.assertIn("steps and everything else from", self.do("move", "--to", "mysql", "--connection", self.connection))
        self.assertEqual(self.a_day(), with_sqlite)
        self.assertEqual({t: store.open_store(ps.database()).all_rows(t) for t in store.TABLES}, rows)
        code, line = self.check()
        self.assertEqual((code, " in MySQL at " in line), (0, True), line)
        self.assertFalse(self.path.exists())
        store.make({"kind": "sqlite", "file": str(self.path)}).close()      # as an older version's `create` does
        code, line = self.check()
        self.assertEqual((code, f"{self.path} is there all the same" in line), (1, True), line)
        self.path.unlink()
        self.assertIn("it is there already", self.do("move", "--to", "mysql", "--connection", self.connection, code=2))
        self.assertIn("is there already", self.do("create", code=2))
        self.do("move", "--to", "sqlite")
        self.assertEqual({t: self.kept_open().all_rows(t) for t in store.TABLES}, rows)
        self.assertEqual(self.do("show", "7F3"), with_sqlite[-1])

    def backup_of_nothing(self):
        empty = store.make({"kind": "sqlite", "file": str(self.tmp / "empty.sqlite3")})
        self.addCleanup(empty.close)
        return self.tmp / "empty.sqlite3"

    def kept_open(self):
        db = store.connect(self.path)
        self.addCleanup(db.close)
        return db

    def test_a_backup_goes_into_mysql_and_what_was_there_into_a_file(self):
        self.do("record", "code-started", "--in", self.folder("a"))
        backup = self.tmp / "monday.sqlite3"
        self.kept_open().backup(backup)
        self.do("move", "--to", "mysql", "--connection", self.connection)
        self.do("record", "code-started", "--in", self.folder("b"))
        said = self.do("create", "--from", backup)
        db = store.open_store(ps.database())
        self.addCleanup(db.close)
        self.assertEqual(db.assignments(), ["ada/a"])
        [kept] = [w for w in said.split() if w.endswith(".mysql.sqlite3")]
        old = store.connect(kept)
        self.addCleanup(old.close)
        self.assertEqual(old.assignments(), ["ada/a", "ada/b"])

    def test_the_hourly_backup_from_mysql_goes_back_with_every_row(self):
        self.a_day()
        self.do("move", "--to", "mysql", "--connection", self.connection)
        rows = {t: store.open_store(ps.database()).all_rows(t) for t in store.TABLES}
        [file] = [w for w in self.do("backup").split() if w.endswith(".sqlite3")]
        self.do("record", "code-started", "--in", self.folder("later", "7F9"))
        self.assertNotEqual({t: store.open_store(ps.database()).all_rows(t) for t in store.TABLES}, rows, "the control")
        self.do("create", "--from", file)
        self.assertEqual({t: store.open_store(ps.database()).all_rows(t) for t in store.TABLES}, rows)
        self.assertEqual(ps.database()["kind"], "mysql")

    def test_going_back_to_an_older_release(self):
        """By the document, whose own statement runs here. The older release is this one without the tables and fields that came after it."""
        document = (HERE / "technical" / "database-container.md").read_text(encoding="utf-8")
        [statement] = re.findall(r'mysql <the database> -e "([^"]+)"', document)
        newer = {"v6.5.0": (["errands", "ticket_statuses", "ticket_waits"], {"working_times": ["agent"]})}
        self.do("record", "code-started", "--in", self.folder("a"))
        self.do("move", "--to", "mysql", "--connection", self.connection)
        db = store.open_store(ps.database())
        with store.writing(db):
            db.add_wait(waiting_ticket_code="7F3", awaited_ticket_code="7F4", began_at="2027-01-11 10:00:00", agent="ada")
            db.save_statuses({"page-7F3": "In work"}, "2027-01-11 10:50:00")
            db.add_errand(agent="ada", line="Send the list of open bugs", began_at="2027-01-11 10:00:00")
            db.insert_rows("working_times", [{"subagent_id": "a1", "began_at": "2027-01-11 10:00:00", "ended_at": "2027-01-11 10:10:00", "agent": "ada"}])
        db.close()
        [file] = [w for w in self.do("backup").split() if w.endswith(".sqlite3")]
        kept = shutil.copy(file, self.tmp / "kept.sqlite3")

        def there():
            db = store.open_store(ps.database())
            try:
                return [len(db.all_rows(t)) for t in newer["v6.5.0"][0]] + [r["agent"] for r in db.all_rows("working_times")]
            finally:
                db.close()
        for release, (tables, fields) in newer.items():
            older = {t: [f for f in own if f.split()[0] not in fields.get(t, ())] for t, own in store.TABLES.items() if t not in tables}
            indexed = {name: (t, f) for name, (t, f) in store.INDEXED.items() if t in older and f not in fields.get(t, ())}
            unknown = [*tables, *(f"{t}.{f}" for t, some in fields.items() for f in some)]
            with self.subTest(release), unittest.mock.patch.multiple(store, TABLES=older, INDEXED=indexed):
                self.assertIn(f"does not know {', '.join(unknown)}", self.do("backup", code=3), "the control: before the document's step it makes none")
                server = store_mysql.Database(store_mysql.open_server(SERVER.where()), None, 5)
                self.addCleanup(server.close)
                server.execute(f"USE {ps.database()['database']}")
                for one in statement.split(";"):
                    server.execute(one)
                self.do("backup")
                self.do("record", "code-ready", "--in", self.folder("a"))
        with contextlib.closing(sqlite3.connect(file)) as old:
            self.assertEqual((old.execute("SELECT assignment FROM steps").fetchall(), sorted({*store.TABLES} - {t for t, in old.execute("SELECT name FROM sqlite_master")})),
                             ([("ada/a",)], newer["v6.5.0"][0]), "it took the place of the one of this hour, so the document keeps that one elsewhere")
        self.assertEqual(there(), [0, 0, 0, None], "the newer one makes them again")
        self.do("create", "--from", kept)
        self.assertEqual(there(), [1, 1, 1, "ada"])

    def test_a_server_that_hangs_is_given_up_soon_by_a_recorder(self):
        self.do("move", "--to", "mysql", "--connection", self.connection)
        with unittest.mock.patch.object(store, "BUSY_SECS", 1):
            SERVER.process.send_signal(signal.SIGSTOP)
            try:
                began = time.monotonic()
                self.assertIn("KEPT: code started", self.do("record", "code-started", "--in", self.folder("a")))
                self.assertLess(time.monotonic() - began, 20)
            finally:
                SERVER.process.send_signal(signal.SIGCONT)

    def test_which_commands_have_time_for_whole_tables(self):
        d, backup, open_server, limits = self.folder("a"), self.tmp / "backup.sqlite3", store_mysql.open_server, []

        def noted(where, wait=5, answer_secs=None):
            limits.append(answer_secs)
            return open_server(where, wait, answer_secs)

        def longest(*what):
            limits.clear()
            what[0]() if callable(what[0]) else self.do(*what)
            return max(x or 0 for x in limits)
        store.open_store(ps.database()).backup(backup)
        with unittest.mock.patch.object(store_mysql, "open_server", noted):
            self.assertEqual([longest(*what) for what in (
                ("move", "--to", "mysql", "--connection", self.connection), ("create", "--from", backup), ("backup",), (self.check,), ("move", "--to", "sqlite"))], [600] * 5)
            self.do("move", "--to", "mysql", "--connection", self.connection)
            self.assertEqual([longest(*what) for what in (
                ("record", "code-started", "--in", d), ("show", "7F3"),
                ("record", "test", "joined", "--run", "1800000000-1", "--at", "1800000000", "--in", d, "--command", "probes"),
                ("record", "question", "--in", d, "--person", the_program.PERSON, "--message", self.message(self.time)))], [0] * 4)

    def test_a_server_that_was_made_anew_keeps_the_steps_until_the_backup_is_back(self):
        d, backup = self.folder("a"), self.tmp / "backup.sqlite3"
        self.do("record", "code-started", "--in", d)
        store.open_store(ps.database()).backup(backup)
        self.do("move", "--to", "mysql", "--connection", self.connection)
        self.ask(f"DROP DATABASE {ps.database()['database']}")
        self.time += the_program.timedelta(minutes=5)
        self.assertIn("any more: put its last backup back with `create --from`", self.do("record", "code-ready", "--in", d))
        self.do("record", "test", "joined", "--run", "1800000000-1", "--at", "1800000000", "--in", d, "--command", "probes")
        self.assertIn("any more: put its last backup back", self.do("fill", code=3))
        code, line = self.check()
        self.assertEqual((code, line.count("any more: put its last backup back"), line.count("2 recorded steps, test calls or looks at a machine wait")), (1, 1, 1), line)
        self.do("create", "--from", backup)
        self.time += the_program.timedelta(minutes=5)
        self.assertIn("BROUGHT IN: code ready", self.do("record", "code-accepted", "--in", d))
        db = store.open_store(ps.database())
        self.assertEqual([s["step"] for s in db.steps_of("ada/a")], ["code started", "code ready", "code accepted"])
        self.assertEqual(db.count_rows("test_runs"), 1)

    def test_a_step_while_the_server_is_down_waits_and_is_kept_at_once(self):
        self.do("move", "--to", "mysql", "--connection", self.connection)
        d = self.folder("a")
        SERVER.stop()
        try:
            began = time.monotonic()
            self.assertIn("KEPT: code started", self.do("record", "code-started", "--in", d))
            self.assertLess(time.monotonic() - began, store.BUSY_SECS)
            code, line = self.check()
            self.assertEqual((code, line.count("1 recorded steps, test calls or looks at a machine wait")), (1, 1), line)
        finally:
            SERVER.start()
        self.time = the_program.at("10:00")
        self.assertIn("BROUGHT IN: code started, 2027-01-11 09:00:00 UTC.", self.do("record", "code-ready", "--in", d))
        self.assertIn("implementation hours: 1.00\n", self.do("show", "7F3"))


if __name__ == "__main__":
    if MYSQLD is None:
        sys.exit(print("NO VERDICT: no mysqld on the PATH (Ubuntu: mysql-server-core), so nothing about MySQL was checked") or 3)
    try:
        store_mysql.driver()
    except store_mysql.Unreachable as e:
        sys.exit(print(f"NO VERDICT: {e}, so nothing about MySQL was checked") or 3)
    unittest.main()
