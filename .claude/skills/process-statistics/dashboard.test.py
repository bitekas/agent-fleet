#!/usr/bin/env python3
"""Regression guard for dashboard.py, the server of the statistics page, and for the page itself in a real browser.

THE SERVER runs in this process on a socket in a temporary folder, with the invented numbers of statistics_example.py. Every refusal
stands beside the same request with one thing put right, which has to be answered: a server that refused everything would pass otherwise.
PLANTED takes one rule at a time out of the program, and the test of that rule has to fail.

THE PAGE is opened in Chrome (dashboard_testkit.py says which one). A machine without a browser FAILS these tests, because nothing was
tried: that is no verdict on the page and must never look like one.

WHAT THIS CANNOT SAY: whether Tailscale writes the two lines as it should, and whether the service in the container keeps the program
off the network and the database. technical/dashboard.md says how both are tried.

Run: python3 .claude/skills/process-statistics/dashboard.test.py [-k <name>]
"""
import concurrent.futures
import contextlib
import hashlib
import io
import json
import multiprocessing
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import dashboard  # noqa: E402
import dashboard_testkit as kit  # noqa: E402
import database_container  # noqa: E402
import statistics_example as example  # noqa: E402

WHO = [(dashboard.NAME, kit.PERSON), (dashboard.ADDRESS, kit.DEVICE)]
SAME, OPENS = [("Sec-Fetch-Site", "same-origin")], [("Sec-Fetch-Site", "none"), ("Sec-Fetch-Mode", "navigate"), ("Sec-Fetch-Dest", "document")]
GOOD = [*WHO, *SAME]
MARCH = "from=2027-02-15&to=2027-03-16"


class Case(unittest.TestCase):
    program = dashboard

    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="dashboard-")
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.said = io.StringIO()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(contextlib.redirect_stdout(self.said))
        self.stack = stack
        self.page = stack.enter_context(contextlib.ExitStack())

    def serve(self, start=True, **filled):
        """The one before is over then, with its browser. A test that opens the page once for each width would have them all at the same time, and 13 of
        them need more threads than a job in the CI may have (`PIDS` in .github/runners/supervisor.sh)."""
        self.page.close()
        kit.filled(self.folder, **filled)
        self.socket, self.numbers = self.page.enter_context(kit.served(self.folder, start, self.program))

    def ask(self, path, headers=GOOD, method="GET", body=None):
        return kit.ask(self.socket, path, headers, method, body)

    def status(self, *args, **more):
        return self.ask(*args, **more)[0]


class WhoGetsIn(Case):
    def setUp(self):
        super().setUp()
        self.serve()

    def test_each_wrong_line(self):
        name, address = WHO
        for why, headers in {
                "nobody is named": [address], "a name that isn't on the list": [(dashboard.NAME, "mallory@example.com"), address], "an empty name": [(dashboard.NAME, " "), address],
                "a name with something that only looks like a space": [(dashboard.NAME, kit.PERSON + "\u00a0"), address], "a device with a zone": [name, (dashboard.ADDRESS, "2001:db8::7%eth0")], "and in the other version": [name, (dashboard.ADDRESS, f"::ffff:{kit.DEVICE}%x")],
                "two names": [name, name, address], "a second name": [name, (dashboard.NAME, "mallory@example.com"), address],
                "no address": [name], "another device": [name, (dashboard.ADDRESS, "192.0.2.8")], "no address at all": [name, (dashboard.ADDRESS, "localhost")],
                "two addresses in one line": [name, (dashboard.ADDRESS, f"{kit.DEVICE}, 192.0.2.8")], "the line twice": [name, address, address],
                "a device whose address only begins like it": [name, (dashboard.ADDRESS, kit.DEVICE + "7")]}.items():
            for path in ("/", "/page.js", "/start", f"/numbers?{MARCH}", "/ticket?code=7F3", "/nowhere", "/look/logo.svg"):
                with self.subTest(f"{why} {path}"):
                    self.assertEqual(self.status(path, [*headers, *SAME]), 403)
        self.assertEqual(self.status("/start"), 200, "the same with nothing wrong")

    def test_the_same_person_and_device_in_other_spellings(self):
        for name, address in ((kit.PERSON.upper(), kit.DEVICE), (kit.PERSON, f"::ffff:{kit.DEVICE}"), (kit.PERSON, "2001:0DB8:0:0::7")):
            self.assertEqual(self.status("/start", [(dashboard.NAME, name), (dashboard.ADDRESS, address), *SAME]), 200)

    def test_whoever_is_taken_off_the_list_is_out_at_once(self):
        settings = self.folder / dashboard.SETTINGS
        self.assertEqual(self.status("/start"), 200)
        for text in (json.dumps({**example.SETTINGS, "may_open": {}}), json.dumps({**example.SETTINGS, "may_open": {kit.PERSON: []}}), "{", "[]", json.dumps({"may_open": "everybody"})):
            settings.write_text(text)
            with self.subTest(text[:20]):
                self.assertEqual(self.status("/start"), 403)
        settings.unlink()
        self.assertEqual(self.status("/start"), 403)
        settings.write_text(json.dumps(example.SETTINGS))
        self.assertEqual(self.status("/start"), 200)

    def test_another_website_gets_nothing(self):
        for headers in ([], [("Sec-Fetch-Site", "cross-site")], [("Sec-Fetch-Site", "same-site")], [("Sec-Fetch-Site", "none")], SAME * 2):
            for path in ("/start", "/page.js", f"/numbers?{MARCH}"):
                self.assertEqual(self.status(path, [*WHO, *headers]), 403, (path, headers))
        link = [("Sec-Fetch-Site", "cross-site"), *OPENS[1:]]
        self.assertEqual((self.status("/", [*WHO, *OPENS]), self.status("/", [*WHO, *link])), (200, 200), "typed in, or a link in a message")
        self.assertEqual(self.status("/", [*WHO, link[0], link[1], ("Sec-Fetch-Dest", "iframe")]), 403)
        self.assertEqual(self.status("/start", [*WHO, *link]), 403, "only the page itself can be opened")

    def test_what_it_says_to_somebody_who_isnt_let_in(self):
        status, headers, body = self.ask("/", [WHO[0], (dashboard.ADDRESS, "192.0.2.8"), *OPENS])
        self.assertEqual((status, headers["Content-Type"]), (403, "text/html; charset=utf-8"))
        self.assertIn(b"<b>192.0.2.8</b>", body)
        for headers in ([(dashboard.NAME, "mallory@example.com"), (dashboard.ADDRESS, "192.0.2.8")], [WHO[0], (dashboard.ADDRESS, "<script>")], [WHO[0], (dashboard.ADDRESS, "fe80::1%<script>")]):
            body = self.ask("/", [*headers, *OPENS])[2]
            self.assertNotRegex(body, rb"192\.0\.2\.8|<script>|mallory")
        self.assertNotIn(b"<i>", self.program.refusal({"address": "<i>"}))

    def test_the_hosts_own_question(self):
        status, _, body = self.ask("/health", [])
        said = json.loads(body)
        self.assertEqual((status, said["state"], said["until"], said["people"]), (200, "there", "2027-03-16 17:10:00", 1))
        self.assertTrue(said["network"], "this process has a network, and the service must not")
        self.assertNotRegex(body, rb"dana|192\.0|7F3")
        self.assertEqual(database_container.health(types.SimpleNamespace(page_socket=self.socket)), {k: said[k] for k in ("until", "state", "network")}, "as `check` reads it")
        for line in (WHO[0], WHO[1], ("Tailscale-User-Name", "x"), ("X-Forwarded-Host", "x"), ("Forwarded", "for=1")):
            self.assertEqual(self.status("/health", [line]), 403, line)


class WhatItAnswers(Case):
    def setUp(self):
        super().setUp()
        self.serve()

    def test_only_reading(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT", "PROPFIND", "NONSENSE"):
            status, headers, _ = self.ask("/start", method=method, body=b"x" * 100)
            self.assertEqual((status, headers["Connection"]), (405, "close"), method)
        self.assertEqual(self.status("/start"), 200)

    def test_values_that_are_wrong(self):
        good = {"/start": "", "/numbers": MARCH, "/behind": f"number=time&{MARCH}", "/ticket": "code=7F3", "/machines": MARCH + "&points=100"}
        for path, query in good.items():
            self.assertEqual(self.status(f"{path}?{query}"), 200, path)
        for path, query in (
                ("/start", "x=1"), ("/numbers", ""), ("/numbers", "from=2027-02-15"), ("/numbers", MARCH + "&from=2027-02-15"), ("/numbers", MARCH + "&debug=1"),
                ("/numbers", "from=2027-02-30&to=2027-03-16"), ("/numbers", "from=20270215&to=20270316"), ("/numbers", "from=2027-W07-1&to=2027-03-16"), ("/numbers", "from=%D9%A2027-02-15&to=2027-03-16"),
                ("/numbers", "from=2027-03-16&to=2027-02-15"), ("/numbers", "from=0001-01-01&to=0001-01-02"), ("/numbers", MARCH + "&agent=eve"), ("/numbers", MARCH + "&agent=Ada"),
                ("/numbers", MARCH + "&version=9.9"), ("/numbers", MARCH + "&ticket=9F9"), ("/numbers", MARCH + "&ticket=7F3&ticket=%00"), ("/numbers", MARCH + "&ticket=7F3" * 300),
                ("/numbers", MARCH + "&agent=%ff"), ("/numbers", MARCH + "&agent"), ("/behind", MARCH), ("/behind", f"number=nothing&{MARCH}"), ("/behind", f"number=__class__&{MARCH}"),
                ("/ticket", ""), ("/ticket", "code=9F9"), ("/ticket", "code=7F3&code=7F3"), ("/ticket", "code=7F3' OR 1=1 --"),
                ("/machines", MARCH + "&points=0"), ("/machines", MARCH + "&points=-5"), ("/machines", MARCH + "&points=99999"), ("/machines", MARCH + "&points=1e3")):
            with self.subTest(f"{path}?{query[:60]}"):
                self.assertEqual(self.status(f"{path}?{query.replace(' ', '%20')}"), 400)

    def test_a_part_that_isnt_there_has_no_rows(self):
        self.assertEqual(json.loads(self.ask(f"/behind?number=time&part=sleeping&{MARCH}")[2])["with_ticket"], [])

    def test_files_that_are_none_of_its(self):
        look = self.folder / dashboard.LOOK
        self.assertEqual(self.ask("/look/look.css")[2], b"", "without a look of its own")
        look.mkdir()
        (look / "logo.svg").write_text("<svg/>")
        (look / "notes.txt").write_text("x")
        (self.folder / "beside.svg").write_text("x")
        (look / "out.svg").symlink_to(self.folder / dashboard.SETTINGS)
        self.assertEqual(self.ask("/look/logo.svg")[2], b"<svg/>")
        for path in ("/look/../settings.json", "/look/..%2Fsettings.json", "/look//etc/passwd", "/look/", "/look/notes.txt", "/look/../beside.svg", "/look/out.svg", "/look/%2e%2e/statistics.sqlite3",
                     "/settings.json", "/statistics.sqlite3", "/dashboard.py", "/page.html", "/start/", "/../start", "/favicon.ico", "//start/x"):
            with self.subTest(path):
                self.assertEqual(self.status(path), 404)
        self.assertEqual(self.status("/page.js?x"), 400)

    def test_what_every_answer_forbids(self):
        for path, headers in (("/", [*WHO, *OPENS]), ("/start", GOOD), ("/page.js", GOOD), ("/start", []), ("/nowhere", GOOD), ("/numbers", GOOD), ("/health", [])):
            found = self.ask(path, headers)[1]
            rules = found["Content-Security-Policy"]
            for rule in ("default-src 'none'", "script-src 'self'", "connect-src 'self'", "frame-ancestors 'none'", "form-action 'none'", "base-uri 'none'", "require-trusted-types-for 'script'"):
                self.assertIn(rule, rules, path)
            self.assertNotRegex(rules, r"script-src[^;]*unsafe|\*|https?:")
            self.assertEqual([found[h] for h in ("X-Content-Type-Options", "Cache-Control", "Referrer-Policy", "X-Frame-Options")], ["nosniff", "no-store", "no-referrer", "DENY"], path)

    def test_the_log_names_nobody_and_nothing(self):
        self.ask(f"/numbers?{MARCH}&ticket=7F3&agent=ada")
        self.ask("/ticket?code=7F3")
        self.ask("/ticket?code=secret-words")
        self.ask("/secret-path/7F3")
        self.ask("/start", [(dashboard.NAME, "mallory@example.com"), WHO[1], *SAME])
        log = self.said.getvalue()
        self.assertNotRegex(log, r"7F3|ada|dana|mallory|192\.0|secret|2027-02-15|dark")
        for line in ("200 /numbers", "200 /ticket", "400 /ticket: a ticket that isn't there", "404 an unknown address", "403 /start: this person isn't on the list"):
            self.assertIn(line, log)

    def test_a_mistake_of_its_own_says_nothing(self):
        with mock.patch.object(self.numbers.numbers, "start", side_effect=ValueError("dark mode for Dana")):
            status, _, body = self.ask("/start")
        self.assertEqual((status, b"dark" in body, "dark" in self.said.getvalue(), "500 /start: ValueError" in self.said.getvalue()), (500, False, False, True))

    def test_nothing_is_written(self):
        def sums():
            return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.iterdir() if p.is_file()}
        before = sums()
        for path in ("/start", f"/numbers?{MARCH}", f"/behind?number=time&{MARCH}", "/ticket?code=7F3", f"/machines?{MARCH}"):
            self.assertEqual(self.status(path), 200)
        self.assertEqual(sums(), before, "neither a file changed nor a new one beside it")
        db = self.numbers.open()
        try:
            with self.assertRaisesRegex(Exception, "readonly|read.only"):
                db.insert_rows("tickets", [example.ticket(99, "9F1", "x", "To do", None, None, "2027-03-01 00:00:00")])
        finally:
            db.close()

    def test_what_isnt_http(self):
        for text in (b"GET /start\r\n", b"nonsense\r\n\r\n", b"GET /" + b"x" * 70000 + b" HTTP/1.1\r\n\r\n", b"GET http://[ HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in GOOD).encode() + b"\r\n", b"\x00\xff\r\n\r\n"):
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(10)
                s.connect(str(self.socket))
                s.sendall(text)
                said = b"".join(iter(lambda: s.recv(65536), b""))
            self.assertRegex(said, rb"^HTTP/1\.[01] 400 ", text[:20])
            self.assertNotIn(b"nonsense", said)
        self.assertEqual(self.status("/start"), 200, "and it goes on")


class ManyAtOnce(Case):
    def test_four_at_a_time_and_the_others_wait(self):
        self.serve()
        at_once, most, lock = 0, 0, threading.Lock()
        real = self.numbers.numbers.answer

        def slow(*args):
            nonlocal at_once, most
            with lock:
                at_once += 1
                most = max(most, at_once)
            time.sleep(0.1)
            with lock:
                at_once -= 1
            return real(*args)
        found = []
        with mock.patch.object(self.numbers.numbers, "answer", slow):
            threads = [threading.Thread(target=lambda: found.append(self.status(f"/numbers?{MARCH}"))) for _ in range(20)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual((found, most), ([200] * 20, dashboard.AT_ONCE))

    def test_somebody_who_says_nothing_holds_a_place_for_a_while_only(self):
        with mock.patch.object(self.program.Handler, "timeout", 0.5):
            self.serve()
            idle = [socket.socket(socket.AF_UNIX) for _ in range(dashboard.AT_ONCE)]
            try:
                for s in idle:
                    s.connect(str(self.socket))
                    s.sendall(b"GET / HT")
                began = time.monotonic()
                self.assertEqual(self.status("/start"), 200)
                self.assertGreater(time.monotonic() - began, 0.2, "there was a place, so nobody was let go")
            finally:
                for s in idle:
                    s.close()


class TheFile(Case):
    def test_from_nothing_to_new_numbers(self):
        self.serve(start=False)
        (self.folder / dashboard.NUMBERS).rename(self.folder / "aside")
        self.numbers.look()
        status, _, body = self.ask("/start")
        self.assertEqual((status, json.loads(body)["state"]), (503, "empty"))
        (self.folder / "aside").rename(self.folder / dashboard.NUMBERS)
        self.assertTrue(self.numbers.look())
        self.assertEqual(json.loads(self.ask("/start")[2])["until"], "2027-03-16 17:10:00")
        self.assertFalse(self.numbers.look(), "the same file is not read again")
        kit.filled(self.folder, change=[("UPDATE tickets SET name = 'Night mode' WHERE code = '7F3'",)])
        self.assertIn(b"Dark mode", self.ask("/start")[2], "the old ones until the new ones are read")
        self.assertTrue(self.numbers.look())
        self.assertIn(b"Night mode", self.ask("/start")[2])

    def test_in_a_folder_it_may_not_write_into(self):
        """As the container shows it. A file in the form of one that is written to (WAL) could not be opened there, so nothing may bring it one."""
        kit.filled(self.folder)
        self.folder.chmod(0o555)
        self.addCleanup(self.folder.chmod, 0o755)
        numbers = dashboard.Folder(self.folder)
        with contextlib.closing(numbers.open()) as db:
            self.assertEqual(db.database.execute("PRAGMA temp_store").fetchone()[0], 2, "and it has no other folder to sort in")
        numbers.look()
        self.assertEqual((numbers.state, sorted(os.listdir(self.folder))), ("there", [dashboard.SETTINGS, dashboard.NUMBERS]))

    def test_a_file_that_cannot_be_read_leaves_the_old_numbers(self):
        self.serve()
        (self.folder / dashboard.NUMBERS).write_bytes(b"SQLite format 3\0" + b"broken" * 1000)
        self.numbers.look()
        self.assertEqual((self.status("/start"), self.numbers.state), (200, "failed"))
        self.assertEqual(json.loads(self.ask("/health", [])[2])["state"], "failed")
        self.assertEqual(self.status("/start"), 200)
        kit.filled(self.folder)
        self.assertTrue(self.numbers.look(), "and the next good one is taken")

    def test_one_that_nobody_has_filled(self):
        self.serve(start=False, change=[("DELETE FROM copies",)])
        self.numbers.look()
        self.assertEqual((self.status("/start"), self.numbers.state), (503, "empty"))

    def test_new_settings_are_new_numbers(self):
        self.serve()
        (self.folder / dashboard.SETTINGS).write_text(json.dumps({**example.SETTINGS, "agents": {**example.SETTINGS["agents"], "ada": "Augusta"}}))
        self.assertTrue(self.numbers.look())
        self.assertIn(b"Augusta", self.ask("/start")[2])

    def test_numbers_of_long_ago_are_called_late(self):
        self.serve()
        for hours, late in ((1, False), (3, True)):
            with mock.patch.object(self.program.time, "time", lambda: 1805217000 + hours * 3600):      # 2027-03-16 17:10 UTC
                self.assertIs(json.loads(self.ask("/start")[2])["late"], late)


class TheProgram(unittest.TestCase):
    def test_it_does_not_serve_where_there_is_a_network(self):
        with tempfile.TemporaryDirectory(prefix="dashboard-") as folder:
            kit.filled(folder)
            done = subprocess.run([sys.executable, "-B", str(HERE / "dashboard.py"), "serve", "--folder", folder, "--socket", f"{folder}/page.sock"], capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, Path(f"{folder}/page.sock").exists()), (3, False))
            self.assertIn("RestrictAddressFamilies", done.stdout)

    def test_the_socket_is_for_its_owner_and_an_old_one_is_replaced(self):
        with tempfile.TemporaryDirectory(prefix="dashboard-") as folder, contextlib.redirect_stdout(io.StringIO()):
            kit.filled(folder)
            with socket.socket(socket.AF_UNIX) as old:
                old.bind(f"{folder}/page.sock")
            with kit.served(folder) as (file, _):
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                self.assertEqual(kit.ask(file, "/start", GOOD)[0], 200)


EVIL = """<img src=x onerror="window.itRan='name'"><b>bold</b>"""
READY = "document.querySelector('.sec')&&!document.querySelector('.wait')&&document.querySelector('#list').getAttribute('aria-busy')==='false'"


WRONG = r"undefined|NaN|null|\[object|Infinity"


class ThePage(Case):
    """In a browser, over the way Tailscale would bring it."""

    def open(self, width=1280, height=900, ready=READY, **more):
        browser = {k: more.pop(k) for k in ("dark", "phone") if k in more}
        self.serve(**more)
        self.front = self.page.enter_context(kit.Front(self.socket))
        self.b = self.page.enter_context(kit.Browser(width, height, **browser))
        self.b.open(self.front.address, ready)
        return self.b

    def choose(self, selector):
        self.b.click(selector)
        self.b.until(READY)

    def ticket(self, code):
        self.b.run(f"const q=document.querySelector('#tq');q.value={json.dumps(code)};q.dispatchEvent(new Event('input'))")
        self.b.click("[data-t]")
        self.b.until("document.querySelector('#tvs')")
        return self.b.text("#tv")

    def value(self, number):
        return self.b.text(f'[data-n="{number}"]')

    def test_it_shows_the_numbers(self):
        b = self.open()
        self.assertEqual([self.value(n) for n in ("h-tasks", "h-bugs", "h-lines", "h-run", "h-bl", "h-sw")], ["2", "2", "315", "5 h 52 min", "95 h", "1"])
        self.assertIn("Feb 15, 2027", b.text("#from"))
        self.assertIn("nothing recorded before Mar 9", b.text("#list"))
        self.assertEqual(b.errors, [])
        self.assertEqual([p for p in self.front.seen if p.startswith("/ticket")], [], "nobody's words travel before somebody opens a ticket")

    def test_every_number_opens_what_is_behind_it(self):
        b = self.open()
        b.click("#all")
        numbers = b.run("return [...document.querySelectorAll('#list [data-n]')].map(x=>x.dataset.n)")
        self.assertGreater(len(numbers), 100)
        for number in numbers:
            b.click(f'[data-n="{number}"]')
            b.until("document.querySelector('#pt').textContent&&!/^Loading/.test(document.querySelector('#pl').innerText)")
            with self.subTest(number):
                shown, rows = b.text("#pv"), b.text("#pl")
                self.assertEqual(shown, self.value(number))
                self.assertTrue(rows.strip())
                self.assertNotIn("Couldn't", rows)
                self.assertNotRegex(b.text("#panel"), WRONG)
                if not re.search(r"[1-9]", shown):
                    self.assertIn("Nothing in these dates", rows)
        self.assertNotRegex(b.text("#list"), WRONG)
        self.assertEqual(b.errors, [])

    def test_the_rows_make_the_sum_above_them(self):
        b = self.open()
        b.click('[data-n="h-run"]')
        b.until("document.querySelectorAll('#pl li').length>3")
        self.assertIn("add up to 5 h 52 min", b.text("#pa"))
        minutes = lambda text: sum(int(n) * (60 if unit == "h" else 1) for n, unit in re.findall(r"(\d+) (h|min)", text))       # noqa: E731
        self.assertEqual(sum(minutes(x) for x in b.run("return [...document.querySelectorAll('#pl .v')].map(x=>x.innerText)")), 5 * 60 + 52)

    def test_every_explanation_opens(self):
        b = self.open()
        b.click("#all")
        for i in b.run("return [...document.querySelectorAll('#list [data-i],#cmpi [data-i]')].map(x=>x.dataset.i)"):
            b.click(f'[data-i="{i}"]')
            text = b.run(f"const x=document.getElementById('i-'+{json.dumps(i)});return x.hidden?'':x.innerText")
            with self.subTest(i):
                self.assertGreater(len(text), 40)
                self.assertNotRegex(text, WRONG)
        self.assertEqual(b.errors, [])

    def test_tickets(self):
        b = self.open()
        for code, there, away in (("7F3", ("could it be dark at night please", "8 d 1 h", "4 software engineers", "Dana 3 h", "3 by the expert, 2 by the security review, 1 by tests"), "Reported by"),
                                  ("7B12", ("1 test run has no recorded end", "bugs have no plan", "Merged\nMar 10", "the same day"), "Asked for by"),
                                  ("8F1", ("In work", "not yet", "Still to come"), "\nFinished"), ("7F9", ("Not recorded before Mar 8", "Merged, not live yet"), "not yet\nLive"),
                                  ("8B2", ("No work on it is recorded.", "To do"), "Idle\n0")):
            text = self.ticket(code)
            with self.subTest(code):
                for words in there:
                    self.assertIn(words, text)
                self.assertNotIn(away, text)
                self.assertNotRegex(text, WRONG)
        self.assertEqual(b.errors, [])

    def test_what_is_in_progress(self):
        """The one ticket of the example, and eleven more: the k-th of them was last worked on k * 12 hours before the copy."""
        change = []
        for k in range(1, 12):
            at = (datetime.fromisoformat("2027-03-16 17:10:00") - timedelta(hours=12 * k)).strftime("%Y-%m-%d %H:%M:%S")
            change += [("INSERT INTO tickets (notion_page_id, code, name, status, version, asked_at) VALUES (?, ?, ?, 'In work', ?, '2027-03-01 15:00:00')",
                        (f"more-{k}", f"9F{k}", f"Number {k}", {1: None, 3: "Someday"}.get(k, "1.3"))),
                       ("INSERT INTO assignment_tickets (assignment, ticket_code) VALUES (?, ?)", (f"cy/more-{k}", f"9F{k}")),
                       ("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (?, ?, 'plan declined', ?, 'cy')", (100 + k, f"cy/more-{k}", at))]
        b = self.open(change=change)
        self.assertEqual([self.value("now-tasks"), b.text("#sec-now h2")], ["12", "In progress\nfor all dates, at Mar 16, 1:10 pm"])
        b.click('[data-k="now"]')
        rows = b.run("return [...document.querySelectorAll('#fl-now li')].map(x=>x.innerText.replace(/\\s+/g,' '))")
        self.assertEqual(len(rows), 10)
        for words in ("8F1 Offline lists Blocked on a person Version 1.3 Ben planning last active 1:05 pm", "Agentic time 3 h 5 min", "Tests none", "Blocked", "Tokens", "New lines not recorded"):
            self.assertIn(words, rows[0])
        self.assertNotIn("nothing for", rows[1], "twelve hours are no day")
        self.assertRegex(rows[2], "9F2 Number 2 Waiting for an agent Version 1.3 Cy plan sent back last active Mar 15, 1:10 pm nothing for 1 day ")
        self.assertIn("9F1 Number 1 Waiting for an agent No version Cy ", rows[1])
        self.assertIn("9F3 Number 3 Waiting for an agent Someday Cy ", rows[3])
        self.assertIn("nothing for 4 days", rows[9])
        self.assertIn("2 more", b.text("#sec-now"))
        b.click('[data-k="now-more"]')
        self.assertEqual(b.run("return [...document.querySelectorAll('#fl-now-more [data-tk]')].map(x=>x.dataset.tk)"), ["9F10", "9F11"])
        # the ticket opens, says the same, and the focus comes back to this very row
        b.click('#fl-now [data-tk="9F2"]')
        b.until("document.querySelector('#tvs')")
        text = b.text("#tv")
        for words in ("In work: plan sent back", "First recorded\nMar 15, 1:10 pm", "New lines on its branch, at the last step\nnot recorded"):
            self.assertIn(words, text)
        b.key("Escape")
        self.assertEqual(b.run("return [document.activeElement.dataset.tk,!!document.activeElement.closest('#fl-now')]"), ["9F2", True])
        self.assertIn("Questions to people: Mar 8, 12:30 pm.", b.run("return document.querySelector('#i-now').textContent"))
        # other days change nothing, a filter does
        self.choose('[data-p="today"]')
        self.assertEqual(self.value("now-tasks"), "12")
        self.ticket("7F3")
        self.choose("#ton")
        self.assertIn("Nothing is in progress for these filters.", b.text("#sec-now"))
        self.assertEqual(b.errors, [])

    def point(self, selector, across, up, click=True):
        """The mouse to a place of this element, and a click there. up: 0 is its lower end."""
        self.b.run(f"document.querySelector({json.dumps(selector)}).scrollIntoView({{block:'center'}});for(const _ of [1,2])await new Promise(requestAnimationFrame)")        # what scrolling hides is hidden by then
        x, y, wide, high = self.b.run(f"const r=document.querySelector({json.dumps(selector)}).getBoundingClientRect();return [r.left,r.top,r.width,r.height]")
        for kind in ("mouseMoved", *(("mousePressed", "mouseReleased") if click else ())):
            self.b.say("Input.dispatchMouseEvent", type=kind, x=x + wide * across, y=y + high * (1 - up), button="none" if kind == "mouseMoved" else "left", clickCount=1)

    def finger(self, selector, across, up, to=None):
        """A finger touches this place and lifts there, or `to` pixels to the right of it. Then half a second, for what comes after a touch."""
        self.b.run(f"document.querySelector({json.dumps(selector)}).scrollIntoView({{block:'center'}});for(const _ of [1,2])await new Promise(requestAnimationFrame)")
        x, y, wide, high = self.b.run(f"const r=document.querySelector({json.dumps(selector)}).getBoundingClientRect();return [r.left,r.top,r.width,r.height]")
        x, y = x + wide * across, y + high * (1 - up)
        y -= self.b.run(f"const y=scrollY;scrollBy(0,{y}-innerHeight/2);for(const _ of [1,2])await new Promise(requestAnimationFrame);return scrollY-y")       # the chart can be higher than the screen
        self.b.say("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        for step in range(1, 6) if to else ():
            self.b.say("Input.dispatchTouchEvent", type="touchMove", touchPoints=[{"x": x + to * step / 5, "y": y}])
        self.b.say("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])
        time.sleep(0.5)

    def in_flight(self, more=(), **browser):
        """The example, where 8F1 begins on March 12 and soon waits for a person, thirty errands of Cy on March 15, all of them there from 15:29 to
        16:00, and one of Ada that goes on to the end."""
        times = [(f"cy/more-{k:02}", f"2027-03-15 15:{k:02}:00", "2027-03-15 16:00:00") for k in range(30)] + [("ada/long", "2027-03-15 12:00:00", "2027-03-16 17:10:00")]
        b = self.open(change=[*(("INSERT INTO working_times (assignment, subagent_id, agent_kind, began_at, ended_at) VALUES (?, 'x', 'software-engineer', ?, ?)", t) for t in times),
                              ("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (70, 'ben/offline-lists', 'plan started', '2027-03-12 15:00:00', 'ben')",), *more], **browser)
        b.click('[data-k="flight"]')
        return b

    def test_what_was_in_flight(self):
        b = self.in_flight()
        self.assertEqual([self.value("fl-tickets"), self.value("fl-errands"), b.text("#sec-flight h2")], ["1", "1", "In flight\non Mar 16, 1:09 pm"])
        self.assertEqual(self.value("fl-tickets"), self.value("now-tasks"), "at the end they are those in progress")
        self.assertIn("With so many days it is counted every 5 min", b.run("return document.querySelector('#i-fl-count').textContent"))
        self.choose('[data-p="today"]')
        self.assertEqual(b.text("#sec-flight h2"), "In flight\non Mar 16, 1:09 pm", "the same last moment with every grid")
        self.assertIn("Every minute is counted.", b.run("return document.querySelector('#i-fl-count').textContent"))
        self.assertRegex(re.sub(r"\s+", " ", b.text("#sec-flight .lg")), r"Building 1 .*Blocked on a person 1")
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 15)};await load()")
        b.until(READY)
        # the first 25 rows and then all of them; the ticket of the row the mouse is on
        names = lambda: b.run("return [...document.querySelectorAll('#fn button')].map(x=>x.innerText.replace(/\\s+/g,' '))")      # noqa: E731
        self.assertEqual((len(names()), names()[:2]), (25, ["Errand of Ada, Mar 15, 8:00 am", "8F1 Offline lists"]), "the newest work first, and of those what began last")
        self.assertEqual(b.text("#fall"), "Show all 32")
        b.click("#fall")
        self.assertEqual((len(names()), b.run("return document.querySelector('#fs svg').getAttribute('viewBox').split(' ')[3]")), (32, "32"))
        # half past eleven: thirty errands of Cy, Ada's, and the ticket that waits for a person
        self.point("#fa", 11.95 / 24, 0.1)
        b.until("document.querySelector('#pt').textContent==='In flight'")
        self.assertEqual((b.text("#pv"), b.text("#pd"), b.text("#pa")), ("32", "Mar 15, 11:57 am", "1 ticket and 31 errands"))
        rows = b.run("return [...document.querySelectorAll('#pl .it')].map(x=>x.innerText.replace(/\\s+/g,' '))")
        self.assertEqual(len(rows), 32, "as many as the graph is high")
        self.assertIn("Errand of Cy, Mar 15, 11:00 am since 11:00 am", rows)
        said = re.sub(r"\s+", " ", b.text("#pl"))
        self.assertRegex(said, "^Building 31 .*Blocked on a person 1 8F1 Offline lists since before 12:00 am Ben$", "it began before the chosen day, and nobody can see here when")
        self.point("#fa", 11.95 / 24, 31.5 / b.run("return FLIGHT.top"))
        b.until("/^Blocked/.test(document.querySelector('#pl .fg').innerText)")
        self.assertRegex(re.sub(r"\s+", " ", b.text("#pl")), "^Blocked on a person 1 .*Building 31 ", "the color that was clicked stands first")
        # a row opens its ticket, and the keyboard does what the mouse does
        row = names().index("8F1 Offline lists")
        self.point("#fs", 0.5, 1 - (row + 0.5) / 32, click=False)
        b.until("!document.querySelector('#tip').hidden")
        self.assertEqual(re.sub(r"\s+", " ", b.text("#tip")), "8F1 Offline lists Blocked on a person at least 24 h Mar 15")
        self.point("#fs", 0.5, 1 - (row + 0.5) / 32)
        b.until("document.querySelector('#tvs')&&document.querySelector('#tv').dataset.c==='8F1'")
        b.key("Escape")
        b.run("document.querySelector('#fa').focus()")
        b.key("Enter")
        b.until("document.querySelector('#pt').textContent==='In flight'&&!document.querySelector('#tvs')")
        self.assertEqual(b.text("#pd"), "Mar 15, 11:59 pm", "the last moment, where nothing was pointed at")
        self.assertEqual(b.text("#pv"), "2")
        self.assertNotRegex(b.text("#sec-flight") + b.text("#panel"), WRONG)
        self.assertEqual(b.errors, [])

    def test_a_finger_opens_what_it_touched(self):
        """The click of a touch comes after the finger has lifted. By then the pane covers the screen, and nothing in it may be pressed. Input.synthesizeTapGesture sends no such click."""
        shown = "return document.querySelector('#panel').hidden?'nothing':OPEN_TICKET?'ticket '+OPEN_TICKET.code:document.querySelector('#pt').textContent"
        for width, height in ((393, 852), (1280, 900)):
            b = self.in_flight(width=width, height=height, phone=True)
            for across in (0.1, 0.45, 0.8, 0.97):
                for up in (0.1, 0.4, 0.75):
                    with self.subTest(f"{width}: {across} {up}"):
                        self.finger("#fa", across, up)
                        self.assertEqual(b.run(shown), "In flight")
                        b.key("Escape")
                        b.until("document.querySelector('#panel').hidden")
            rows = b.run("return flightRows().map(t=>t.key)")
            for row in (0, 7, 19):
                with self.subTest(f"{width}: row {row}"):
                    self.finger("#fs", 0.6, 1 - (row + 0.5) / len(rows))
                    self.assertEqual(b.run(shown), "ticket " + rows[row])
                    b.key("Escape")
                    b.until("document.querySelector('#panel').hidden")
            self.assertEqual(b.errors, [])

    def test_a_drag_opens_nothing(self):
        for phone in (False, True):
            b = self.in_flight(phone=phone)
            b.click('[data-zg="flight"][data-do="in"]')
            for chart in ("#fa", "#fs"):
                with self.subTest(f"{chart} phone {phone}"):
                    before = b.run("return ZOOMS.flight.a")
                    if phone:
                        self.finger(chart, 0.5, 0.5, to=90)
                    else:
                        self.point(chart, 0.5, 0.5, click=False)
                        x, y = b.run(f"const r=document.querySelector('{chart}').getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]")
                        for kind, moved in (("mousePressed", 0), ("mouseMoved", 40), ("mouseMoved", 90), ("mouseReleased", 90)):
                            b.say("Input.dispatchMouseEvent", type=kind, x=x + moved, y=y, button="left", buttons=1, clickCount=1)
                        time.sleep(0.3)
                    self.assertNotEqual(b.run("return ZOOMS.flight.a"), before, "it was moved")
                    self.assertTrue(b.run("return document.querySelector('#panel').hidden"))
            self.point("#fa", 0.5, 0.2)
            self.assertEqual(b.text("#pt"), "In flight", "a click after a drag is one again")
            self.assertEqual(b.errors, [])

    def test_an_errand_opens(self):
        b = self.in_flight()
        b.click('[data-n="fl-errands"]')
        b.click("#pl [data-tk]")
        b.until("document.querySelector('#tvs')")
        text = re.sub(r"\s+", " ", b.text("#tv"))
        for words in ("Errand of Ada Work without a ticket. What it was about isn't recorded.", "Worked on it Ada Its helpers 1 worked", "First recorded Mar 15, 8:00 am Last recorded Mar 16, 1:10 pm",
                      "Building, reviewing and running tests 29 h 10 min", "Together 29 h 10 min"):
            self.assertIn(words, text)
        self.assertNotRegex(text, WRONG)
        self.assertEqual([p for p in self.front.seen if p.startswith("/ticket")], [], "all of it was in the answer already")
        # its strip has the chosen days and says so
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 16)};await load()")
        b.until(READY)
        self.assertIn("The strip begins with the chosen days. The numbers are those of the whole errand.", b.text("#tv"))
        self.assertIn("29 h 10 min", b.text("#tv"))
        # where it isn't there any more it closes, instead of showing what nobody chose
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 9)};await load()")
        b.until(READY)
        self.assertTrue(b.run("return document.querySelector('#panel').hidden"))
        self.assertEqual(b.errors, [])

    @staticmethod
    def with_line(number, agent, line, began_at=None, ended_at=None, assignment=None):
        return "INSERT INTO errands (errand_id, agent, line, began_at, ended_at, assignment) VALUES (?, ?, ?, ?, ?, ?)", (number, agent, line, began_at, ended_at, assignment)

    def test_errands_with_a_line(self):
        """One is a folder. Three an agent did itself: one is done, one was never ended, and one goes on."""
        b = self.in_flight(more=[self.with_line(1, "ada", "Clean up the old lists", assignment="ada/long"), self.with_line(2, "ben", "Send the numbers of the week", "2027-03-16 15:00:00", "2027-03-16 15:45:00"),
                                 self.with_line(3, "cy", "Look at the <i>slow<i> night job", "2027-03-16 10:00:00"), self.with_line(4, "cy", "Ask for the missing picture", "2027-03-16 16:30:00")])
        self.choose('[data-p="today"]')
        flat = lambda selector: re.sub(r"\s+", " ", b.text(selector)).strip()      # noqa: E731
        self.assertEqual(b.run("return [...document.querySelectorAll('#fn button')].map(x=>x.innerText)"), ["Ask for the missing picture", "8F1 Offline lists", "Clean up the old lists", "Send the numbers of the week", "No end Look at the <i>slow<i> night job"])
        self.assertIn("Taken by the agent 1", flat("#sec-flight .lg"))
        self.assertEqual(b.run("return [...document.querySelectorAll('#sec-flight .lg li')].map(x=>x.innerText.trim()).findIndex(x=>/^Taken/.test(x))"), 1, "between the work and what waits")
        self.assertEqual(b.text("#sec-flight .un"), "1 errand has no recorded end, so it stands here for 3 hours.")
        self.assertEqual(b.run("return [OWN_HOURS,MINUTE_KINDS.length]"), [dashboard.dashboard_numbers.ps.ERRAND_HOURS, len(dashboard.dashboard_numbers.MINUTES)], "the page and the program have the same")
        self.point("#fs", 0.4, 0.1, click=False)
        b.until("!document.querySelector('#tip').hidden")
        self.assertEqual(flat("#tip")[:50], "Look at the <i>slow<i> night job, no end recorded ")
        b.click('[data-n="fl-errands"]')
        b.until("document.querySelectorAll('#pl .it').length")
        self.assertEqual(flat("#pl"), "Building 1 Clean up the old lists since before 12:00 am Ada Taken by the agent 1 Ask for the missing picture since 12:30 pm Cy")
        b.key("Escape")
        said = {"Clean up the old lists": (["Work without a ticket. Who", "Worked on it Ada", "First recorded Mar 15, 8:00 am", "Together 29 h 10 min"], ["Taken", "isn't recorded"]),
                "Send the numbers of the week": (["Worked on it Ben Its helpers none When Taken Mar 16, 11:00 am Done Mar 16, 11:45 am", "Whole errand Taken by the agent 45 min", "Time i Taken by the agent 45 min"], ["Together", "Building"]),
                "Look at the <i>slow<i> night job": (["Taken Mar 16, 6:00 am Done no end recorded", "Whole errand Taken by the agent Time i Taken by the agent no end recorded"], ["3 h", "180 min"]),
                "Ask for the missing picture": (["Taken Mar 16, 12:30 pm Done not yet", "Whole errand Taken by the agent 40 min"], ["no end"])}
        for name, (there, not_there) in said.items():
            with self.subTest(name):
                b.run(f"[...document.querySelectorAll('#fn button')].find(x=>x.innerText.endsWith({json.dumps(name)})).click()")
                b.until("document.querySelector('#tvs')")
                self.assertEqual(b.text("#tt"), name)
                text = flat("#tv")
                for words in there:
                    self.assertIn(words, text)
                for words in not_there:
                    self.assertNotIn(words, text)
                self.assertNotRegex(text, WRONG)
                own = "Clean" not in name
                for key, words, others in (("hist", "From the moment the agent took it until it said that it was done. That isn't work in every minute.", "Real time, from the first to the last thing that is recorded. Nobody records when such an errand is over."),
                                           ("time", "so no other number of this page has it.", "The minutes of the history, added up over all its days.")):
                    b.click(f'[data-i="tv-{key}"]')
                    explained = flat(f"#i-tv-{key}")
                    self.assertIn(words if own else others, explained)
                    self.assertNotIn(others if own else words, explained)
                    b.click(f'[data-i="tv-{key}"]')
                b.key("Escape")
        self.assertEqual(b.errors, [])

    def test_the_strip_of_an_errand_has_its_exact_times(self):
        """With so many days a moment is counted every 5 minutes. Beside the strip stand the times to the minute, so it has the same."""
        b = self.in_flight(more=[self.with_line(1, "ada", "Clean up the old lists", assignment="ada/long"), self.with_line(2, "ben", "Send the numbers of the week", "2027-03-16 15:01:00", "2027-03-16 15:47:00"),
                                 self.with_line(3, "cy", "Look at the night job", "2027-03-10 02:00:00", "2027-03-10 15:02:00"), self.with_line(4, "cy", "Ask for the missing picture", "2027-03-16 16:32:00"),
                                 self.with_line(5, "ben", "Answer a short question", "2027-03-16 14:54:00", "2027-03-16 14:54:20"),
                                 self.with_line(6, "ben", "Answer another one", "2027-03-16 14:44:30", "2027-03-16 14:44:50"),
                                 self.with_line(7, "ben", "Look at a slow page", "2027-03-16 15:01:40", "2027-03-16 15:46:40")])
        last = {"Clean up the old lists": ("Mar 15, 8:00 am to Mar 16, 1:10 pm", False), "Send the numbers of the week": ("Mar 16, 11:01 am to 11:47 am", False), "Look at the night job": ("Mar 10, 12:00 am to 10:02 am", True),
                "Ask for the missing picture": ("Mar 16, 12:32 pm to 1:10 pm", False), "Answer a short question": ("Mar 16, 10:54 am to 10:55 am", False), "Answer another one": ("Mar 16, 10:44 am to 10:45 am", False),
                "Look at a slow page": ("Mar 16, 11:02 am to 11:47 am", False)}
        before = {"Clean up the old lists": ("Mar 15, 8:00 am to midnight", False), "Look at the night job": ("Mar 10, 12:00 am to 10:02 am", True)}
        for until, said in ((16, last), (15, before)):
            b.run(f"CONTROLS.a={example_day(2027, 3, 10)};CONTROLS.b={example_day(2027, 3, until)};await load()")
            b.until(READY)
            self.assertEqual(b.run("return FLIGHT.every"), 5)
            for name, (whole, cut) in said.items():
                with self.subTest(f"{name} until {until}"):
                    b.run(f"FLIGHT_ALL||document.querySelector('#fall')?.click();[...document.querySelectorAll('#fn button')].find(x=>x.innerText.endsWith({json.dumps(name)})).click()")
                    b.until("document.querySelector('#tvs')")
                    self.assertEqual(b.text('[data-zt="hist"]'), whole)
                    self.assertEqual("The strip begins with the chosen days." in b.text("#tv"), cut)
                    b.run("document.querySelector('#hc').focus()")
                    b.key("End")
                    b.until("!document.querySelector('#tip').hidden")
                    self.assertIn(whole, b.text("#tip"), "the piece that is drawn has the same")
                    b.key("Escape")
        self.assertEqual(b.errors, [])

    def test_a_comma_stays_with_what_is_before_it(self):
        """A button is a box for the browser, and behind a box it may begin a new line, so a line began with a comma. Each stands right behind its last letter."""
        out = """const all=[];for(const comma of document.querySelectorAll('#sec-now .why .cm')){const walk=document.createTreeWalker(comma.closest('.why'),4),letter=document.createRange();
            let before=null;for(let n;(n=walk.nextNode())&&!comma.contains(n);)if(n.data.trim())before=n;
            letter.setStart(before,before.data.length-1);letter.setEnd(before,before.data.length);
            const a=letter.getBoundingClientRect(),c=comma.getBoundingClientRect();all.push([Math.round(c.left-a.right),Math.round(c.top-a.top)])}return all"""
        for width in (*range(300, 400, 9), 1280):
            with self.subTest(width):
                b = self.lying_still(phone=width < 500, width=width, height=800, more=[self.WAITS_FOR_NO_TICKET, *(self.with_line(n, "ben", line, "2027-03-16 16:30:00") for n, line in enumerate((
                    "Look why the night job that sends the numbers of the old week is so slow", "Ask for the missing picture", "Clean up the lists of the old week", "Send the numbers"), 1))])
                b.click('[data-k="now"]')
                b.click('[data-k="now-more"]')
                b.run("document.querySelectorAll('#sec-now [data-more]').forEach(x=>x.click())")
                self.assertEqual(b.run(out), [[0, 0]] * 9)
                self.assertTrue(b.run("return !!document.querySelector('#sec-now .why [data-tk=\"8F1\"] .cm')"), "that one fits into every line, so only its place shows it")

    def test_a_long_word_in_a_line_stays_in_its_place(self):
        """Agents write names from the code. Such a word has no place to break, and it's broken all the same: in a list, behind an owner, as a title, and above its strip in a narrow window."""
        word = "copy_working_times_of_all_agents_and_their_helpers_of_the_whole_week"
        out = """return [...document.querySelectorAll(%s)].filter(x=>x.offsetHeight&&x.textContent.includes('""" + word + """')).map(x=>{
            const words=document.createRange(),place=(x.closest('.nm,.why,#tip,h2')||x).getBoundingClientRect();words.selectNodeContents(x);
            return Math.round(Math.max(...[...words.getClientRects()].map(r=>r.right))-Math.min(place.right,innerWidth))})"""
        for width, height, phone in ((360, 740, True), (393, 852, True), (393, 852, False)):
            with self.subTest(f"{width} phone {phone}"):
                b = self.lying_still(more=[self.with_line(1, "cy", f"Why {word}", "2027-03-16 16:30:00")], phone=phone, width=width, height=height)
                stays = lambda selector: (lambda found: self.assertTrue(found and max(found) <= 0, (selector, found)))(b.run(out % json.dumps(selector)))      # noqa: E731
                b.click('[data-k="now"]')
                b.click('[data-k="now-more"]')
                stays("#sec-now .why button")
                b.click('[data-k="flight"]')
                if not phone:       # with the keyboard, because a finger or the mouse is on the name here
                    b.run("POINTER_Y=-9999;document.querySelector('#fs').focus()")        # the first row
                    b.key("End")
                    b.until("!document.querySelector('#tip').hidden")
                    stays("#tip p")
                b.click('[data-n="fl-errands"]')
                b.until("document.querySelectorAll('#pl .it').length")
                stays("#pl .nm")
                b.run(f"[...document.querySelectorAll('#pl [data-tk]')].find(x=>x.textContent.includes('{word}')).click()")
                b.until("document.querySelector('#tvs')")
                stays("#tt")
                self.assertEqual(b.run("return ['#tv','#tvs','#tv .ph'].map(x=>document.querySelector(x)).filter(Boolean).map(x=>x.scrollWidth-x.clientWidth)"), [0, 0, 0])
                self.assertEqual(b.errors, [])

    def test_an_agent_is_on_what_it_does_itself(self):
        b = self.lying_still(more=[self.with_line(1, "cy", "Ask for the missing picture", "2027-03-16 16:30:00"), self.with_line(2, "ada", "Clean up the old lists", assignment="ada/long")])
        b.click('[data-k="now"]')
        b.click('[data-k="now-more"]')
        whose = lambda code: b.run(f"return [...document.querySelectorAll('#fl-now li, #fl-now-more li')].find(li=>li.querySelector('button').dataset.tk==='{code}').querySelector('.why').innerText")      # noqa: E731
        self.assertEqual((whose("9G6"), whose("9G1")), ("Cy, now on Ask for the missing picture", "Ada, now on Clean up the old lists"))
        b.run("[...document.querySelectorAll('#sec-now .why button')].find(x=>/picture/.test(x.innerText)).click()")
        b.until("document.querySelector('#tvs')")
        self.assertEqual(b.text("#tt"), "Ask for the missing picture")
        self.assertEqual(b.errors, [])

    def test_in_flight_with_filters(self):
        b = self.in_flight()
        self.ticket("7F3")
        self.choose("#ton")
        self.assertNotIn("Errand", b.text("#fn"))
        self.assertIn("7F3 Dark mode", b.text("#fn"))
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 16)};await load()")
        b.until(READY)
        self.assertIn("Nothing was in flight for these filters.", b.text("#sec-flight"))
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 1)};await load()")
        b.until(READY)
        self.assertRegex(b.text("#sec-flight"), r"Not recorded for these days\. Work is recorded since Mar 8, ")
        self.assertEqual(b.errors, [])

    def lying_still(self, more=(), **browser):
        """One ticket for each reason. Ada's errand goes on until the end, and then Ben is on five tickets. Cy and Dee are on nothing."""
        why = {"9G1": ("Ada", "In work", "code started"), "9G2": (None, "In work", "code started"), "9G3": ("Cy", "In work", "code accepted"), "9G4": ("Cy", "In work", None), "9G5": ("Cy", "Testing", "code accepted"),
               "9G6": ("Cy", "In work", "code started"), "9G7": ("Ben", "In work", "code started"), "9G8": ("Cy", "In work", "code started")}
        change = []
        for n, (code, (agent, status, step)) in enumerate(why.items()):
            change += [("INSERT INTO tickets (notion_page_id, code, name, status, version, owner, asked_at) VALUES (?, ?, ?, ?, '1.3', ?, '2027-03-01 15:00:00')", (code, code, f"Lies {code}", status, agent)),
                       ("INSERT INTO assignment_tickets (assignment, ticket_code) VALUES (?, ?)", (f"dee/{code}", code)),
                       ("INSERT INTO working_times (assignment, subagent_id, agent_kind, began_at, ended_at) VALUES (?, 'x', 'software-engineer', '2027-03-15 15:00:00', '2027-03-15 16:00:00')", (f"dee/{code}",))]
            change += [("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (?, ?, ?, '2027-03-15 16:00:00', 'dee')", (100 + n, f"dee/{code}", step))] if step else []
        change += [("INSERT INTO ticket_statuses (notion_page_id, status, first_seen_at) VALUES ('9G5', 'Testing', '2027-03-16 12:00:00')",),
                   *(("INSERT INTO ticket_waits (waiting_ticket_code, awaited_ticket_code, began_at) VALUES ('9G8', ?, ?)", (code, at)) for code, at in (("8F1", "2027-03-15 17:00:00"), ("8B2", "2027-03-16 12:00:00")))]
        for n in range(5):
            change += [("INSERT INTO tickets (notion_page_id, code, name, status, version, asked_at) VALUES (?, ?, 'Busy', 'In work', '1.4', '2027-03-01 15:00:00')", (f"9H{n}", f"9H{n}")),
                       ("INSERT INTO assignment_tickets (assignment, ticket_code) VALUES (?, ?)", (f"ben/{n}", f"9H{n}")),
                       ("INSERT INTO working_times (assignment, subagent_id, agent_kind, began_at, ended_at) VALUES (?, 'x', 'software-engineer', '2027-03-16 15:00:00', '2027-03-16 17:10:00')", (f"ben/{n}",))]
        change += [("INSERT INTO working_times (assignment, subagent_id, agent_kind, began_at, ended_at) VALUES ('ada/long', 'x', 'software-engineer', '2027-03-16 12:00:00', '2027-03-16 17:10:00')",), *more]
        return self.open(change=change, **browser)

    REASONS = {"9G1": ("Waiting for an agent", "Ada, now on an errand"), "9G2": ("Waiting for an agent", "No agent as owner in the tracker"), "9G3": ("Waiting for its update", None), "9G4": ("No step recorded", None),
               "9G5": ("Waiting for a tester", None), "9G6": ("Waiting for an agent", "Cy, nothing recorded right now"), "9G7": ("Waiting for an agent", "Ben, now on 9H0, 9H1, 9H2 and 2 more"),
               "9G8": ("Waiting for another ticket", "Waiting for 8F1 and 8B2")}

    def test_why_it_lies_still(self):
        """The row of a ticket, the list of the last moment and the ticket itself say the same."""
        b = self.lying_still()
        b.click('[data-k="now"]')
        b.click('[data-k="now-more"]')
        row = """const li=[...document.querySelectorAll(%s)].find(li=>li.querySelector('button').dataset.tk===%s);
                 return [%s,li.querySelector('.why')?.innerText??null]"""
        for code, (why, whose) in self.REASONS.items():
            with self.subTest(code):
                found = b.run(row % ("'#fl-now li, #fl-now-more li'", json.dumps(code), "li.querySelector('.mt').textContent"))
                self.assertIn(why, found[0])
                self.assertEqual((found[0].lower().count("no step recorded"), found[1]), (int(code == "9G4"), whose), "one says it once")
        self.assertEqual(b.run("return document.querySelectorAll('#sec-now .why [data-tk^=\"~\"]').length"), 1, "Ada's errand can be opened here too, although the graphs are drawn later")
        b.click('[data-n="fl-tickets"]')
        b.until("document.querySelectorAll('#pl .it').length")
        for code, (why, whose) in self.REASONS.items():
            with self.subTest(code):
                self.assertEqual(b.run(row % ("'#pl .it'", json.dumps(code), "(()=>{let e=li;while(!e.matches('.fg'))e=e.previousElementSibling;return e.childNodes[1].data.trim()})()")), [why, whose])
        # each task is a button of its own, and the rest comes when it is asked for
        said = "return [...document.querySelectorAll('#pl .why')].find(p=>/^Ben/.test(p.innerText)).innerText"
        b.run("[...document.querySelectorAll('#pl .why')].find(p=>/^Ben/.test(p.innerText)).querySelector('[data-more]').click()")
        self.assertEqual((b.run(said), b.run("return document.activeElement.dataset.tk")), ("Ben, now on 9H0, 9H1, 9H2, 9H3 and 9H4", "9H3"))
        b.click('#pl .why [data-tk="9H4"]')
        b.until("document.querySelector('#tvs')")
        self.assertEqual(b.text("#tt"), "Busy")
        # the way back leads to where it was clicked: to the line under 9G7, and for 9H0 to its own row, though that line names it as well
        where = "return [document.activeElement.dataset.tk,document.activeElement.closest('.why')?.dataset.of??null]"
        b.click("#bk")
        self.assertEqual(b.run(where), ["9H4", "9G7"])
        for selector, expected in (('#fl-now-more > li > [data-tk="9G7"]', ["9G7", None]), ('#fl-now > li > [data-tk="9H0"], #fl-now-more > li > [data-tk="9H0"]', ["9H0", None])):
            b.click(selector)
            b.until("document.querySelector('#tvs')")
            b.key("Escape")
            self.assertEqual(b.run(where), expected)
        # where the waiting ones were clicked they stand first in the list, so 9H0 is named above its own row
        b.click('[data-k="flight"]')
        self.point("#fa", 0.999, b.run("return (FLIGHT.totals.at(-1)-1.5)/FLIGHT.top"))
        b.until("/^Waiting for an agent/.test(document.querySelector('#pl .fg')?.innerText)")
        self.assertTrue(b.run("return !!document.querySelector('#pl [data-tk=\"9H0\"]').closest('.why')"))
        b.click('#pl .it > [data-tk="9H0"]')
        b.until("document.querySelector('#tvs')")
        b.click("#bk")
        self.assertEqual(b.run(where), ["9H0", None])
        b.key("Escape")
        # and from one ticket to the next the list stays the way back
        b.click('[data-n="fl-tickets"]')
        b.click('#pl .it > [data-tk="9G7"]')
        b.until("document.querySelector('.tkh .why')")
        b.click('.tkh [data-tk="9H0"]')
        b.until("document.querySelector('#tt')?.textContent==='Busy'")
        b.click("#bk")
        self.assertEqual((b.run(where), b.text("#pt")), (["9G7", None], "Tickets in flight"))
        b.key("Escape")
        for code, (why, whose) in self.REASONS.items():
            with self.subTest(code):
                self.ticket(code)
                self.assertEqual(b.run("return [document.querySelector('.tkh .now5').innerText.trim(),document.querySelector('.tkh .why')?.innerText??null]"), [f"Now: {why}", whose])
                b.key("Escape")
        self.ticket("9G8")
        b.click('.tkh .why [data-tk="8F1"]')
        b.until("document.querySelector('#tt')?.textContent==='Offline lists'")
        self.assertEqual(b.errors, [])

    WAITS_FOR_NO_TICKET = ("INSERT INTO ticket_waits (wait_id, waiting_ticket_code, awaited_ticket_code, began_at) VALUES (0, '9G8', '9Z9', '2027-03-15 13:00:00'), (9, '9G8', '9Z7', '2027-03-15 13:00:00')",)      # the first and the last of four

    def test_a_wait_for_what_is_no_ticket_any_more(self):
        """Its code is still the reason, but nothing opens there."""
        b = self.lying_still(more=[self.WAITS_FOR_NO_TICKET])
        self.ticket("9G8")
        self.assertEqual(b.run("return [document.querySelector('.tkh .why').innerText,[...document.querySelectorAll('.tkh .why [data-tk]')].map(x=>x.dataset.tk).join()]"), ["Waiting for 9Z9, 8F1, 8B2 and 9Z7", "8F1,8B2"])
        self.assertEqual(b.errors, [])

    def test_whose_turn_it_was(self):
        """In the list of an earlier moment, and with a filter that hides what the owner was on."""
        b = self.lying_still(phone=True, width=393, height=852, more=[self.with_line(n, "ada", f"Look at list {n}", "2027-03-16 16:30:00") for n in (1, 2)])
        whose = "return Object.fromEntries([...document.querySelectorAll('#pl .it')].filter(li=>li.querySelector('.why')).map(li=>[li.querySelector('button').dataset.tk,li.querySelector('.why').innerText]))"
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 15)};await load()")
        b.until(READY)
        b.click('[data-n="fl-tickets"]')
        b.until("document.querySelectorAll('#pl .it').length")
        self.assertEqual(b.run(whose), {"9G1": "Ada, nothing recorded then", "9G2": "No agent as owner in the tracker", "9G6": "Cy, nothing recorded then", "9G7": "Ben, nothing recorded then", "9G8": "Waiting for 8F1"})
        b.key("Escape")
        self.choose('[data-p="today"]')
        b.run("CONTROLS.versions=new Set(['1.3']);await load()")
        b.until(READY)
        b.click('[data-n="fl-tickets"]')
        b.until("document.querySelectorAll('#pl .it').length")
        found = b.run(whose)
        self.assertEqual((found["9G1"], found["9G7"]), ("Ada, now on an errand, an errand and an errand", "Ben, now on 9H0, 9H1, 9H2 and 2 more"), "no filter makes an agent look free")
        self.assertEqual(b.run("return document.querySelectorAll('#pl .why [data-tk^=\"~\"]').length"), 0, "an errand that isn't in the answer can't be opened")
        self.assertEqual(found["9G8"], "Waiting for 8F1 and 8B2")
        b.key("Escape")
        b.until("document.querySelector('#panel').hidden")
        b.click('[data-k="flight"]')
        self.finger("#fa", 0.1, 0.05)
        b.until("!document.querySelector('#panel').hidden")
        self.assertEqual(b.run(whose)["9G8"], "Waiting for 8F1", "the second wait began later on this day")
        self.assertEqual(b.errors, [])

    def test_idle_is_the_sum_of_its_reasons(self):
        b = self.lying_still(more=[("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (120, 'dee/9G1', 'code accepted', '2027-03-16 04:00:00', 'dee')",)])
        text = re.sub(r"\s+", " ", self.ticket("9G1"))
        self.assertIn("Idle 25 h 10 min waiting for its update 13 h 10 min, waiting for an agent 12 h ", text)
        self.assertRegex(text, r"Whole ticket Building 1 h Waiting for its update 13 h 10 min Waiting for an agent 12 h Not started yet Still to come", "in the order in which they lie on each other")
        self.assertEqual(b.run("return [...document.querySelectorAll('#hc .by')].at(-2).innerHTML.match(/data-pt=.\\d+/g).map(x=>+x.slice(9))"), [3, 15, 9], "a day's bar, too")
        self.assertEqual(b.errors, [])

    def test_new_numbers_come_while_a_ticket_is_on_its_way(self):
        b, ticket = self.open(), dashboard.dashboard_numbers.Numbers.ticket
        with mock.patch.object(self.program.dashboard_numbers.Numbers, "ticket", lambda *asked: time.sleep(1) or ticket(*asked)):
            b.run("openTicket('7F3');await load()")
            b.until("document.querySelector('#tvs')")
        self.assertIn("Dark mode", b.text("#tv"))
        self.assertEqual(b.errors, [])

    def test_both_graphs_have_one_time(self):
        """A moment stands at the same place in both, also after zooming, and on a narrow screen the name lies over its strip."""
        for width in (1280, 393):
            with self.subTest(width):
                b = self.in_flight(width=width, phone=width < 500)
                for click in ("", "in", "in"):
                    if click:
                        b.click(f'[data-zg="flight"][data-do="{click}"]')
                    if width > 500:
                        self.assertEqual(b.run("const [a,...others]=['#fa','#fs','#fax','#fsx'].map(x=>document.querySelector(x).getBoundingClientRect());return others.flatMap(x=>[x.left-a.left,x.right-a.right])"), [0] * 6)
                        self.assertEqual(b.text("#fax"), b.text("#fsx"))
                rows = b.run("const n=document.querySelector('#fn').getBoundingClientRect(),s=document.querySelector('#fs').getBoundingClientRect();return [n.top-s.top,n.height-s.height]")
                self.assertTrue(all(abs(x) <= 2 for x in rows), f"a row and its strip are not beside each other: {rows}")
                self.assertEqual(b.errors, [])

    def test_where_the_time_goes(self):
        b = self.open()
        self.assertEqual([self.value(f"h-hours-{x}") for x in ("work", "run", "wait")], ["11 h", "5 h 52 min", "101 h"])
        self.assertEqual(self.value("h-hours-work"), self.value("h-time"), "the same as the section of its own")
        self.assertEqual(self.value("h-hours-run"), self.value("h-run"))
        b.click('[data-k="hours"]')
        text = re.sub(r"\s+", " ", b.text("#b-hours"))
        for words in ("these hours are longer than the clock", "Waiting for another agent", "Blocked on a person", "Waiting Not recorded: waiting for a person and for another agent before Mar\u00a09",
                      "Implementation i 22% 3 h", "Unit i 19% 1 h 9 min", "For a free place: e2e i 2% 2 h"):
            self.assertIn(words.replace("\u00a0", " "), text)
        # what the last kind of tests is made of, in the words of the install and of a run without any
        self.assertNotIn("Planted mistakes", text)
        b.click('[data-k="k-hours-running-other"]')
        self.assertRegex(b.text("#k-k-hours-running-other"), r"^\s*Planted mistakes\s+i\s+1%\s+3 min")
        b.click('[data-k="k-hours-waiting-other"]')
        self.assertIn("Kind not recorded", b.text("#k-k-hours-waiting-other"))
        b.click('[data-n="hours-running-other-planted mistakes"]')
        b.until("document.querySelectorAll('#pl [data-tk]').length")
        self.assertRegex(b.text("#panel"), r"Other checks, planted mistakes[^$]+7F3")
        b.click('[data-n="h-hours-wait"]')
        self.assertRegex(b.text("#pl"), r"For a free place: e2e\s+2 h[^$]+Blocked on a person\s+95 h")
        self.assertEqual(b.errors, [])

    def test_a_long_name_and_what_stands_below_it(self):
        b = self.open(320, 800, phone=True)
        b.click("#all")
        found = b.run("""return [...document.querySelectorAll('.body .row:not(.head)')].filter(row=>row.offsetHeight&&row.querySelector(':scope>.parts')).map(row=>{
            const lines=e=>{const r=document.createRange();r.selectNodeContents(e);return [...r.getClientRects()].filter(x=>x.width>1)},name=lines(row.querySelector('.name>span:not(.sp),.tog>span')),below=lines(row.querySelector('.parts'));
            return [row.innerText.slice(0,40),new Set(name.map(x=>Math.round(x.top))).size,Math.max(...name.map(x=>x.bottom))-Math.min(...below.map(x=>x.top))]})""")
        self.assertTrue([f for f in found if f[1] > 1], "a name of two lines is among them")
        self.assertEqual([f for f in found if f[2] > 3], [], "nothing lies on the name")

    def test_questions_before_their_first_whole_day(self):
        """The first question came on the last day. So their hours count from the next one, and no line calls them "not recorded yet"."""
        b = self.open(change=[("DELETE FROM questions WHERE asked_at < '2027-03-16'",)])
        b.click("#all")
        text = re.sub(r"\s+", " ", b.text("#b-hours"))
        self.assertIn("Blocked on a person counts from Mar 17 i not recorded", text)
        self.assertIn("Waiting for another agent counts from Mar 17 i not recorded", text)
        self.assertIn("Questions count from Mar 17, 2027, the first whole day.", b.text("#sec-s6"))
        self.assertEqual(self.value("h-hours-wait"), "3 h 21 min", "what is there: the tests that waited")
        self.assertIn("Questions: whole days from March 17, 2027.", b.run("return document.querySelector('#i-hours').textContent"))
        self.assertEqual(b.errors, [])

    def test_an_older_server_than_the_page(self):
        """A tab stays open while the program of the server is changed."""
        answer = dashboard.dashboard_numbers.Numbers.answer

        def without_reasons(now):
            for part, rows in (("in_progress", "list"), ("in_flight", "tasks")):
                now[part].pop("working")
                for row in now[part][rows]:
                    row.pop("now", None)
                    row.pop("waits_for", None)
                    for history in filter(None, (row, (row.get("history") or {}).get("all"))):
                        if "sums" in history:
                            history["sums"] = [*history["sums"][:7], sum(history["sums"][7:8] + history["sums"][12:]), *history["sums"][8:12]]
                    if "pieces" in row:
                        row["pieces"][::2] = [7 if what > 11 else what for what in row["pieces"][::2]]

        for change, words in ((lambda now: (now.pop("in_progress"), now.pop("in_flight"), now.pop("hours")), None), (without_reasons, None), (lambda now: now["in_progress"].update(not_worked_out=2), "2 tickets couldn't be worked out")):
            def other(numbers, *asked, change=change):
                found = answer(numbers, *asked)
                change(found["numbers"])
                return found
            with self.subTest(str(words)), mock.patch.object(dashboard.dashboard_numbers.Numbers, "answer", other):
                b = self.open()
                b.click("#all")
                self.assertEqual(b.errors, [])
                names = b.run("return [...document.querySelectorAll('#list h2 button span')].map(x=>x.firstChild.data)")
                self.assertEqual((names[0], names[-1], *(x in names for x in ("In progress", "In flight", "Time"))), ("Tasks", "Machines", *[bool(words) or change is without_reasons] * 3))
                if change is without_reasons:
                    b.run("openTicket(FLIGHT.tasks.filter(task=>isErrand(task.key)).sort((a,b)=>b.sums[7]-a.sums[7])[0].key)")
                    b.until("document.querySelector('#tvs')")
                    self.assertRegex(b.text("#tv"), r"Blocked on a person\n.*\nIdle\n\d", "in its times, too, the minutes it had and not none")
                    self.assertNotRegex(b.text("#tv"), WRONG)
                elif words:
                    self.assertIn(words, b.text("#sec-now"))

    def test_a_tab_from_before_an_upgrade(self):
        """Its own page and the server's are two then. It loads itself again with what was chosen, once, and says so where that didn't help."""
        shown = "return [CONTROLS.a,CONTROLS.b,...FILTERS.map(k=>[...CONTROLS[k]].join()),document.querySelector('#state').hidden]"

        def loaded_again(ready):
            """While it loads, the browser has nothing in which a script could run."""
            for _ in range(200):
                with contextlib.suppress(RuntimeError, AssertionError):
                    if b.run(f"return !window.before&&!!({ready})"):
                        return
                time.sleep(0.05)
            self.fail(f"it didn't load itself again: {b.text()[:300]}")
        chosen = [example_day(2027, 3, 9), example_day(2027, 3, 12), "ada", "1.2,1.3", "", True]
        b = self.open()
        b.run(f"window.before=1;Object.assign(CONTROLS,{{a:{chosen[0]},b:{chosen[1]},agents:new Set(['ada'])}});await load()")
        with mock.patch.object(self.program, "MARK", None):
            b.run("await load(true)")
            self.assertEqual(b.run("return [window.before,document.querySelector('#state').hidden]"), [1, True], "an older server says nothing about it")
        with mock.patch.object(self.program, "MARK", "the next one"):
            b.run("CONTROLS.versions=new Set(['1.2','1.3']);load()")
            loaded_again(READY)
            self.assertEqual(b.run(shown), chosen, "also what was chosen just now")
            b.run("window.before=1;setTimeout(()=>location.reload())")
            loaded_again(READY)
            self.assertEqual(b.run(shown), [example_day(2027, 2, 15), example_day(2027, 3, 16), "", "", "", True], "somebody who reloads it begins anew")
        # without a memory it would load itself for ever, so it stays, and says so beside the numbers it has
        never = b.say("Page.addScriptToEvaluateOnNewDocument", source="Object.defineProperty(window,'sessionStorage',{get(){throw new Error('none here')}})")["identifier"]
        b.run("window.before=1;setTimeout(()=>location.reload())")
        loaded_again(READY)
        with mock.patch.object(self.program, "MARK", "another one"):
            self.front.seen.clear()
            b.run("window.before=1;await load(true)")
            time.sleep(1)
            self.assertEqual((b.run("return window.before"), b.text("#state"), self.front.seen.count("/")), (1, "This page has a newer version. Reload it.", 0))
        b.say("Page.removeScriptToEvaluateOnNewDocument", identifier=never)
        b.run("window.before=1;setTimeout(()=>location.reload())")
        loaded_again(READY)
        # the last day stays the last one, although it is another one now
        b.run("window.before=1;sessionStorage.setItem(RELOADED,JSON.stringify({mark:'x',shown:{a:LAST-9,b:LAST-2,last:LAST-2,agents:[],versions:[],tickets:[]}}));setTimeout(()=>location.reload())")
        loaded_again(READY)
        self.assertEqual(b.run("return [CONTROLS.b-CONTROLS.a,LAST-CONTROLS.b]"), [7, 0])
        page = self.program.Handler.page
        with mock.patch.object(self.program.Handler, "page", lambda *asked: (lambda kind, body: (kind, body.replace(b'data-mark="another"', b'data-mark="old"')))(*page(*asked))), mock.patch.object(self.program, "MARK", "another"):
            self.front.seen.clear()
            b.run("window.before=1;setTimeout(()=>location.reload())")
            loaded_again("document.querySelector('#state').innerText")
            time.sleep(1)
            self.assertEqual((b.text("#state"), self.front.seen.count("/")), ("This page has a newer version. Reload it.", 2), "once, and not for ever")
        self.assertEqual(b.errors, [])

    def test_what_somebody_wrote_is_only_text(self):
        """Every text of the database and the settings as a piece of a web page. None of it may run, and all of it has to be readable. Not
        among them, because no answer holds them: who took a step (steps.agent), an owner who is no agent, the kinds of lines (kind) and who found a
        bug, which only choose among the words of the page, and a person's address in the chat, which only finds his name. They are changed,
        too, and must not come up anywhere."""
        settings = {**example.SETTINGS, "agents": {a: EVIL + a for a in example.SETTINGS["agents"]}, "people": {p: EVIL + n for p, n in example.SETTINGS["people"].items()}, "zone_name": EVIL}
        b = self.open(settings=settings, change=[
            ("UPDATE tickets SET name = ? || name, request_wording = ?, requested_by = ?, acceptance_tester = ?, status = status, request_link = 'javascript:window.itRan=1'", (EVIL,) * 4),
            ("UPDATE tickets SET version = version || ?", ("<i>",)), ("UPDATE releases SET name = name || ?, link = 'javascript:window.itRan=1'", (EVIL,)), ("UPDATE releases SET version = version || ?", ("<i>",)),
            ("UPDATE machine_measurements SET machine = ? || machine", (EVIL,)), ("UPDATE step_tokens SET model = ? WHERE model IS NOT NULL", (EVIL,)),
            ("UPDATE working_times SET agent_kind = ? WHERE agent_kind = 'software-engineer'", (EVIL,)), ("UPDATE questions SET question_address = ?", ('chat:channel:"><b>:1.2',)),
            # of these only some, because the others have to go on being what they are
            ("UPDATE tickets SET owner = ?, request_link = ? WHERE code = '8F1'", (EVIL + "nowhere", 'https://example.com/"onfocus="window.itRan=1"autofocus="')),
            ("UPDATE tickets SET code = code || ?, status = ? || status WHERE code = '8B2'", (EVIL, EVIL)), ("UPDATE releases SET link = ? WHERE name LIKE '1.1%'", ('https://example.com/"onfocus="window.itRan=1"autofocus="',)),
            ("UPDATE test_runs SET agent = ? WHERE assignment IS NULL", (EVIL + "tests",)), ("UPDATE working_times SET assignment = ? WHERE assignment IS NULL", ("<i>times/x",)),
            ("UPDATE landed_lines SET agent = ? WHERE assignment IS NULL", (EVIL + "lines",)), ("UPDATE account_switches SET agent = ? WHERE agent = 'ada'", (EVIL + "switch",)),
            ("UPDATE questions SET agent = ? WHERE question_id = 3", (EVIL + "asks",)), ("UPDATE questions SET asked_agent = ? WHERE question_id = 2", (EVIL + "asked",)),
            ("UPDATE questions SET person_chat_id = ? WHERE question_id = 5", (EVIL + "nowhere",)), ("UPDATE steps SET agent = ?", (EVIL + "nowhere",)),
            ("UPDATE test_runs SET phase = ? WHERE test_run_id LIKE '%-13'", (EVIL + "phase",)), ("UPDATE landed_lines SET kind = ? WHERE kind = 'not counted'", (EVIL + "nowhere",)),
            ("UPDATE tickets SET found_by = ? WHERE code = '7B31'", (EVIL + "nowhere",))])
        with contextlib.closing(sqlite3.connect(self.folder / dashboard.NUMBERS)) as db:
            for table, field in (("test_runs", "phase"), ("landed_lines", "kind"), ("landed_lines", "agent"), ("questions", "asked_agent"), ("account_switches", "agent"), ("tickets", "found_by")):
                self.assertTrue(db.execute(f"SELECT count(*) FROM {table} WHERE {field} LIKE '<img%'").fetchone()[0], f"{table}.{field} was not changed, so this says nothing about it")
        seen = []
        b.click("#all")
        for by in ("agent", "model"):
            b.click(f'[data-by="{by}"]')
        for number in ("tasks", "h-time", "rel", "h-bl", "oldest", "h-mach", "h-sw", "agw", "h-run", "ln-docs", "bopens"):
            b.click(f'[data-n="{number}"]')
            b.until("!/^Loading/.test(document.querySelector('#pl').innerText)")
            seen.append(b.text("#panel"))
        b.click('[data-n^="hours-running-other-"][data-n$="phase"]')
        b.until("!/^Loading/.test(document.querySelector('#pl').innerText)")
        self.assertIn(EVIL + "phase", b.text("#pt"))
        for menu in ("m-agent", "m-ver", "m-span"):
            b.click(f'[data-menu="{menu}"]')
        self.assertIn(EVIL, self.ticket("7F3"))
        seen += [self.ticket(code) for code in ("8F1", "7B31", "8B2" + EVIL)]
        seen.append(b.text("#list"))
        for words in (EVIL + "To do", EVIL + "tests", "<i>times", EVIL + "lines", EVIL + "switch", EVIL + "asks", EVIL + "asked", EVIL + "phase", "8B2" + EVIL):
            self.assertIn(words, "\n".join(seen))
        self.assertNotIn("nowhere", "\n".join(seen))
        time.sleep(0.3)
        self.assertEqual(b.run("return [window.itRan||'',document.querySelectorAll('img,script:not([src]),#list b b,h2 b,[href^=\"javascript\"]').length]"), ["", 0])
        self.assertIn(EVIL, b.text("#list"))
        # the same words do run where nobody looks after them, so the silence above says something
        b.say("Page.navigate", url="about:blank")
        b.until("location.href==='about:blank'")
        b.run(f"document.body.innerHTML={json.dumps(EVIL)}")
        b.until("window.itRan==='name'")

    def test_the_browser_keeps_to_the_rules(self):
        b = self.open()
        self.assertEqual(b.run("const f=[];for(const t of [()=>{document.body.innerHTML='<i>'},()=>eval('1'),()=>new Function('1')(),()=>trustedTypes.createPolicy('other',{createHTML:x=>x})])"
                               "{try{t();f.push('went')}catch(e){f.push(e.name)}}return f"), ["TypeError", "EvalError", "EvalError", "TypeError"])
        self.assertEqual(b.run("try{await fetch('http://127.0.0.1:9/x');return 'went'}catch(e){return e.name}"), "TypeError")
        self.assertTrue(any("violates the following Content Security Policy" in e for e in b.errors), "and not only because nobody answered there")

    def test_the_clock_of_the_reader_changes_nothing(self):
        b, said = self.open(), []
        for zone in ("America/Toronto", "Asia/Tokyo", "Pacific/Honolulu"):
            b.say("Emulation.setTimezoneOverride", timezoneId=zone)
            b.open(self.front.address, READY)
            said.append((b.text("#list"), self.ticket("7F3"), b.text("#from"), b.text("#to")))
        self.assertEqual(said[1:], said[:1] * 2)
        self.assertEqual(b.run("return new Date(0).getHours()"), 14, "the reader's clock is another one")

    def test_other_days_and_filters(self):
        b = self.open()
        self.choose('[data-p="d7"]')
        self.assertEqual((b.text("#from b"), self.value("h-lines"), self.value("h-run")), ("Mar 10, 2027", "35", "3 h 35 min"))
        self.assertIn("Compared with Mar 3 to Mar 9", b.text("#cmp"))
        self.choose('[data-menu="m-agent"]')
        self.choose('[data-f="agents"][data-v="ben"]')
        self.assertEqual((self.value("h-run"), b.run("return document.querySelectorAll('.chip').length")), ("1 h 30 min", 1))
        self.choose("[data-rm]")
        self.assertEqual(self.value("h-run"), "3 h 35 min")
        b.click("#from")
        self.choose('#cal [data-d="' + str((example_day(2027, 3, 12))) + '"]')
        self.assertEqual(b.text("#from b"), "Mar 12, 2027")
        self.assertEqual(b.errors, [])

    def test_a_source_that_stopped_answering(self):
        """The example's account switches: their copy stopped in the morning of March 13. What was before stays, and after it is no 0."""
        b = self.open()
        self.assertIn("recorded Mar 8 to Mar 13", b.text("#sec-s8"))
        b.run(f"CONTROLS.a={example_day(2027, 3, 14)};CONTROLS.b={example_day(2027, 3, 16)};load()")
        b.until(READY)
        self.assertIn("not recorded", b.text("#sec-s8 .row"))
        b.click('[data-k="s8"]')
        self.assertIn("Account switches are recorded from Mar 8, 2027 to Mar 13, 2027.", b.text("#sec-s8"))
        self.assertEqual(b.errors, [])

    def test_what_nobody_wrote_down_is_said_and_no_zero(self):
        """Parts that began on different days, times before anything was recorded, a fixed bug without its day, and a list that nobody could read."""
        b = self.open(change=[("UPDATE tickets SET merged_at = NULL, live_at = NULL WHERE code = '7B31'",),
                              ("UPDATE questions SET last_seen_in_blockers_at = '2027-03-15 14:00:00' WHERE question_id = 3",)])
        b.click("#all")
        self.assertIn("Not recorded: by tests before Feb\u00a019, by the expert and by the security review before Mar\u00a09", b.text("#sec-s7"))
        self.assertRegex(b.text("#k-k-mis"), r"By the expert\s+recorded since Mar 9[^$]+By tests\s+recorded since Feb 19")
        self.assertEqual(b.run("const c=CHARTS['c-mis'],at=d=>pointNumbers(c,SPAN.bins.findIndex(x=>x.b===dayNumber(d))).ps;return [at('2027-03-02'),at('2027-03-08'),at('2027-03-09')]"), [["not recorded", "not recorded", "0"], ["not recorded", "not recorded", "1"], ["0", "2", "0"]])
        b.click('[data-n="oldest"]')
        self.assertIn("last seen Mar 15, 10:00 am", b.text("#pl"))

        def on(first, last):
            b.run(f"CONTROLS.a={example_day(*first)};CONTROLS.b={example_day(*last)};await load()")
            b.until(READY)
            return b.text("#sec-s1")
        said = on((2027, 3, 13), (2027, 3, 13))
        self.assertIn("1 finished bug has no day of the merge, so nobody knows if it was still open then.", said)
        self.assertRegex(said, r"From request to merged\s+i\s+nothing merged\s+1 finished ticket has no day, so it isn't in it\.")
        self.assertNotIn("still open then", on((2027, 3, 16), (2027, 3, 16)), "today it is known")
        self.assertRegex(on((2027, 1, 25), (2027, 1, 31)), r"From request to live\s+i\s+not recorded")
        self.assertEqual(b.errors, [])

    def test_finished_tickets_whose_day_nobody_wrote_down(self):
        b = self.open(change=[("UPDATE tickets SET merged_at = NULL WHERE code IN ('7F3', '7F20', '7F9', '7B5', '7B6')",), ("DELETE FROM steps WHERE step LIKE 'tests %'",)])
        self.assertRegex(b.text("#sec-s1 .row"), r"tasks finished\s+not recorded\s+bugs fixed\s+2\s+nothing to compare with\s+nothing recorded before Mar 10")
        b.click("#all")
        said = b.text("#sec-s1")
        self.assertRegex(said, r"Fixed\s+recorded since Mar 10")
        self.assertIn("3 finished tasks have no day of the merge, so they aren't in it.", said)
        self.assertIn("5 finished tickets have no day, so they aren't in the list.", said)
        self.assertRegex(b.text("#sec-s4"), r"Writing tests\s+i\s+not recorded")
        self.assertRegex(b.text("#sec-s3"), r"Per finished task\s+i\s+not recorded")
        self.assertNotRegex(b.text("#list"), WRONG)
        self.assertEqual(b.errors, [])

    def test_a_no_without_its_number_of_mistakes(self):
        b = self.open(change=[("UPDATE steps SET findings = NULL",), ("DELETE FROM test_runs WHERE assignment = 'ada/dark-mode'",), ("DELETE FROM questions WHERE asked_at < '2027-03-10'",)])
        b.run("await openTicket('7F3')")
        b.until("document.querySelector('#tvs')")
        said = b.text("#panel")
        self.assertRegex(said, r"Mistakes found before the merge\s+not recorded")
        self.assertRegex(said, r"Blocked on a person\s+not recorded")
        self.assertEqual(b.errors, [])

    def test_what_tests_found_and_the_stores_before_anybody_recorded_it(self):
        b = self.open(change=[("UPDATE test_runs SET exit_code = NULL",), ("UPDATE releases SET stores_live_at = NULL",)])
        b.click("#all")
        self.assertIn("Since when a version is in the stores isn't recorded yet.", b.text("#sec-s1"))
        seen = {}
        for code in ("7F3", "7B12"):
            b.run(f"await openTicket('{code}')")
            b.until(f"document.querySelector('#tv').dataset.c==='{code}'")
            seen[code] = b.text("#panel")
        self.assertRegex(seen["7F3"], r"Mistakes found before the merge\s+5\s+3 by the expert, 2 by the security review, tests not recorded")
        self.assertRegex(seen["7F3"], r"read again from the cache, the logs of \d+ steps? are gone")
        self.assertRegex(seen["7B12"], r"Mistakes found before the merge\s+not recorded")
        self.assertEqual(b.errors, [])

    def test_a_security_review_has_one_name_everywhere(self):
        """Its old names stand only in explanations, which say what else counts there. One of its steps was saved under the old name."""
        b = self.open(change=[("UPDATE steps SET step = 'attack started' WHERE step_id = 9",),
                              ("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (50, 'ben/offline-lists', 'attack started', '2027-03-16 15:00:00', 'ben')",)])
        b.click("#all")
        whole = b.text("#list")
        for words in ("Security review", "Security tests", "Tests include the security review", "By the security review"):
            self.assertIn(words, whole)
        b.click('[data-k="now"]')
        self.assertIn("security review running", b.text("#fl-now"))
        panes = [self.ticket(code) for code in ("7F3", "8F1")]
        self.assertIn("In work: security review running", panes[1])
        for text in (whole, *panes):
            self.assertNotRegex(text, r"(?i)attack|penetration")
        self.assertEqual(b.errors, [])

    def test_some_mistakes_without_a_number(self):
        b = self.open(change=[("UPDATE steps SET findings = NULL WHERE step = 'plan declined'",),
                              ("INSERT INTO steps (step_id, assignment, step, happened_at, agent) VALUES (50, 'ada/dark-mode', 'code declined', '2027-03-11 15:00:00', 'ben')",)])
        b.click("#all")
        self.assertIn('1 "no" of the expert doesn\'t say how many mistakes it found, so it isn\'t in it.', b.text("#sec-s7"))
        b.run("await openTicket('7F3')")
        b.until("document.querySelector('#tvs')")
        self.assertRegex(b.text("#panel"), r"Mistakes found before the merge\s+3\s+2 by the security review, 1 by tests, 2 reviews don't say how many")
        self.assertRegex(b.text("#panel"), r"Blocked on a person\s+5 h\s+Dana 3 h, Eli 2 h, recorded since Mar 8, 12:30 pm")
        b.run(f"CONTROLS.a={example_day(2027, 3, 14)};CONTROLS.b={example_day(2027, 3, 16)};await load()")
        b.until(READY)
        # the 11th to the 13th have the "no" without a number, so neither the sum nor the expert's line is compared with them
        self.assertRegex(b.text("#sec-s7"), r"Mistakes found before the merge\s+i\s+0\s+By the expert\s+i\s+0\s+By the security review\s+i\s+0\s+none, the same")
        self.assertEqual(b.errors, [])

    def test_a_number_that_had_none_before(self):
        """On February 24 three tickets went live, and on the 23rd none."""
        b = self.open()
        b.click("#all")
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 2, 24)};await load()")
        b.until(READY)
        self.assertIn("there were none", b.text("#k-dl"))
        self.assertNotIn("none, the same", b.text("#k-dl"))

    def test_what_a_comparison_says(self):
        """Counted by hand from the invented rows. The arrow goes the way the words say, and green stands for better alone, red for worse alone."""
        b = self.open()
        b.click("#all")
        up, down = True, False
        for first, last, comparisons in (
                ((2027, 3, 10), (2027, 3, 10), {
                    "h-lines": ("86% fewer", "than Mar 9", down),                      # 35 against 250
                    "ln-del": ("20% more", "than Mar 9", up),                          # 30 against 25
                    "h-wait": ("95% less, better", "than Mar 9", down),                # 1 minute against 20
                    "h-run": ("45% less", "than Mar 9", down),                         # 35 minutes against 63
                    "ag-avg": ("0.1 more", "than Mar 9", up),                          # 1.2 against 1.1
                    "bopen": ("1 fewer, better", "than Mar 9", down),                  # one open bug against two
                    "h-bugs": ("there were none", "from Mar 9", None),
                    "bnew": ("none, the same", "as Mar 9", None)}),
                ((2027, 2, 24), (2027, 3, 16), {
                    "dm-mid": ("2 d longer, worse", "than Feb 3 to Feb 23", up),       # 8 days against 6
                    "dm-max": ("2 d shorter, better", "than Feb 3 to Feb 23", down),   # 8 against 10
                    "bnew": ("2 more, worse", "than Feb 3 to Feb 23", up),             # 3 against 1
                    "ts-unit-r": ("33 times as much", "as Feb 3 to Feb 23", up),       # 67 minutes against 2
                    "h-tasks": ("the same", "as Feb 3 to Feb 23", None)}),             # 1 and 1
                ((2027, 3, 9), (2027, 3, 16), {
                    "green": ("50 points higher, better", "than Mar 1 to Mar 8", up)}),     # all against one of two
                ((2027, 3, 13), (2027, 3, 16), {
                    "h-tasks": ("1 fewer, worse", "than Mar 9 to Mar 12", down)})):
            b.run(f"CONTROLS.a={example_day(*first)};CONTROLS.b={example_day(*last)};await load()")
            b.until(READY)
            for number, (words, days, arrow) in comparisons.items():
                with self.subTest(f"{number}, {first} to {last}"):
                    look = "good" if words.endswith("better") else "bad" if words.endswith("worse") else ""
                    self.assertEqual(b.run(f"const x=document.querySelector('[data-n=\"{number}\"]').closest('.hl,.pair,.row').querySelector('.chg'),way=x.querySelector('path')?.getAttribute('d');"
                                           "return [x.querySelector('.c1').innerText,x.querySelector('small').innerText,way?way.startsWith('M4.5 9'):null,['good','bad'].filter(k=>x.classList.contains(k)).join()]"),
                                     [words, days, arrow, look])

    def test_the_words_of_a_change(self):
        """The page's own function, over every unit and every border of its words. The days before are January 16 to February 14."""
        b = self.open()
        cases = (  # now, before, unit, which one is better, and what it has to say
            (80, 82.4, "points", "more", "2 points lower, worse", "than"), (51, 50, "points", "less", "1 point higher, worse", "than"), (50.4, 50, "points", "more", "about the same", "as"),
            (30, 5, "dur", "less", "1 d 1 h longer, worse", "than"), (1, 1.75, "dur", "less", "45 min shorter, better", "than"), (5.4, 5, "dur", "less", "about the same", "as"),
            (1.25, 1.5, "rounds", "less", "0.2 fewer, better", "than"), (2, 1.5, "rounds", None, "0.5 more", "than"), (1.51, 1.49, "rounds", "less", "about the same", "as"),
            (3, 5, "count", "less", "2 fewer, better", "than"), (1019, 19, "count", None, "1,000 more", "than"), (0, 25, "count", "more", "25 fewer, worse", "than"),
            (30, 20, "count", "more", "50% more, better", "than"), (80, 20, "count", None, "4 times as many", "as"), (1001, 1000, "count", None, "about the same", "as"),
            (399, 100, "lines", None, "299% more", "than"), (400, 100, "lines", None, "4 times as many", "as"), (1, 2, "lines", None, "50% fewer", "than"),
            (1, 250, "lines", None, "over 99% fewer", "than"), (0, 250, "lines", None, "100% fewer", "than"), (100, 99.6, "points", "more", "about the same", "as"),
            (15, 60, "hours", "less", "75% less, better", "than"), (4e6, 1e6, "tokens", None, "4 times as much", "as"), (5, 5, "hours", "less", "the same", "as"),
            (5, 0, "count", "less", "there were none", "from"), (0, 0, "hours", "less", "none, the same", "as"), (7, None, "dur", "less", "there were none", "from"))
        said = b.run("return " + json.dumps(cases) + """.map(([now,before,unit,judge])=>{
            const x=document.createElement('div');put(x,change(now,before,{unit,judge,cmp:true}));return [x.querySelector('.c1').innerText||x.querySelector('.c1').textContent,x.querySelector('small').textContent]})""")
        for (now, before, unit, judge, words, link), got in zip(cases, said, strict=True):
            with self.subTest(f"{now} against {before} {unit}, better is {judge}"):
                self.assertEqual(got, [words, f"{link} Jan 16 to Feb 14"])
        self.assertEqual(b.run("return [change(5,null,{unit:'count',top:1,why:'nobody wrote it down'}),change(5,3,{unit:'count'}),change(null,3,{unit:'count',cmp:true})].map(x=>x.text.replace(/<[^>]*>/g,'|').replace(/\\|+/g,'|'))"),
                         ["|nothing to compare with|nobody wrote it down|", "|", "|"], "without the days before there is nothing to say, and never a word of more or fewer")

    def test_a_share_that_is_nearly_all_or_nearly_nothing(self):
        b = self.open()
        self.assertEqual(b.run("return [0,0.3,0.6,99.4,99.6,100].map(percentText)"), ["0%", "under 1%", "1%", "99%", "over 99%", "100%"])
        self.assertEqual(b.run("return [299,1,300].map(good=>share('green',{good,of:300},null,'','').num.text.match(/>([^<]*)</)[1])"), ["over 99%", "under 1%", "100%"])
        self.assertIn("16 to Feb 14: under 1%. These days: over 99%.", b.run("return change(299/3,1/3,{unit:'points',cmp:true}).vs"))

    def test_a_ticket_of_one_day(self):
        """Where only the days are known, it took "same day" and no minutes."""
        b = self.open(change=[("UPDATE tickets SET asked_at = '2027-03-10' WHERE code = '7B12'",)])
        b.click("#all")
        b.run(f"CONTROLS.a=CONTROLS.b={example_day(2027, 3, 10)};await load()")
        b.until(READY)
        self.assertEqual(self.value("dm-mid"), "same day")

    def test_work_that_began_before_its_ticket(self):
        """The line between two moments says which came first, in minutes and in whole days, and no time from a request to an earlier merge is shown."""
        b = self.open(change=[("UPDATE tickets SET asked_at = '2027-03-16 14:13:00' WHERE code = '8F1'",), ("UPDATE tickets SET asked_at = '2027-03-12' WHERE code = '7B12'",)])
        self.assertIn("\n13 min earlier\nStarted\n", self.ticket("8F1"))
        late = self.ticket("7B12")
        self.assertIn("\n2 days earlier\nStarted\n", late)
        self.assertNotIn("From request to merged", late)
        self.assertIn("From request to merged\n8 d 1 h", self.ticket("7F3"))
        self.assertEqual(b.errors, [])

    def test_the_lines_that_are_not_on_main(self):
        """The row about the branch and the words that send there stand together, or neither does."""
        b = self.open()
        for code, there in (("8F1", True), ("7F3", False), ("8B2", False)):
            with self.subTest(code):
                text = self.ticket(code)
                words = b.run("return DRAWN_INFO['tv-size'].map(x=>x[1]).join(' ')")
                self.assertEqual(["New lines on its branch" in text, "only in the line about its branch" in words, "The lines on its branch are counted" in words, "Lines that haven't reached \"main\" yet, and" in words],
                                 [there, there, there, not there])
                self.assertIn("Lines: the days before March 9, 2027 were filled in from git.", words, "a month keeps its capital letter inside a sentence")

    def test_the_parts_make_the_sum_beside_them(self):
        """As the page shows them, each in the step of its sum."""
        b = self.open()
        b.click("#all")
        size = {"min": 1, "h": 60, "M": 1_000_000, "": 1}
        shown = lambda text: 0 if text.startswith("under") else sum(round(float(n.replace(",", "")) * size[unit]) for n, unit in re.findall(r"([\d.,]+) ?(min|h|M|)", text))       # noqa: E731
        for total, parts, most in (("h-lines", "ln-impl ln-pen ln-e2e ln-unit", 315), ("h-time", "[data-n^=at-]", 11 * 60), ("ts-all-w", "[data-n^=ts-][data-n$=-w]", 201),
                                   ("ts-all-r", "[data-n^=ts-][data-n$=-r]", 352), ("bl-all", "bl-0 bl-1", 95 * 60), ("hours-work", "[data-n^=hours-work-]", 11 * 60),
                                   ("hours-run", "[data-n^=hours-running-]:not([data-n^=hours-running-other-])", 352),
                                   ("hours-wait", "[data-n^=hours-waiting-]:not([data-n^=hours-waiting-other-]),[data-n=hours-person],[data-n=hours-agent]", 101 * 60), ("bl-all-w", "bl-0-w bl-1-w", None),
                                   ("tk-all", "tk0 tk1 tk2 tk3", 110_000), ("tk-all", "tk-all-n tk-all-c", None), ("mis", "[data-n^=mis-]", 4)):
            selector = parts if parts.startswith("[") else ",".join(f"[data-n={n}]" for n in parts.split())
            with self.subTest(f"{total}: {parts}"):
                found = [shown(x) for x in b.run(f"return [...document.querySelectorAll('{selector}')].filter(x=>x.dataset.n!=='{total}').map(x=>x.innerText)")]
                self.assertGreater(len(found), 1)
                self.assertEqual(sum(found), shown(self.value(total)))
                if most is not None:
                    self.assertEqual(sum(found), most)
        self.assertEqual(b.run("return [[[1,1,1],100],[[5,3,2],4],[[1,0],1],[[0,0],3],[[999,1],10]].map(([parts,whole])=>sharedOut(parts,whole))"),
                         [[34, 33, 33], [2, 1, 1], [1, 0], [0, 0], [10, 0]], "whole numbers that add up, as close to the shares as they can be")

    def test_any_days_and_any_filters(self):
        """The rare ones: a day with nothing in it, days without any before them, filters that leave nothing, weeks instead of days."""
        b = self.open()
        b.click("#all")
        for a, z in ((0, 0), (1, 1), (4, 4), (6, 0), (13, 7), (20, 12), (29, 28), (58, 0), (59, 0), (90, 60), (135, 0), (135, 134)):
            for chosen in ({}, {"agents": ["ben"]}, {"versions": ["1.0"]}, {"tickets": ["8B2"]}, {"agents": ["cy"], "versions": ["1.2"]}):
                b.errors.clear()
                b.run(f"CONTROLS.a=Math.max(FIRST,LAST-{a});CONTROLS.b=Math.max(FIRST,LAST-{z});for(const k of FILTERS)CONTROLS[k]=new Set(({json.dumps(chosen)})[k]||[]);await load()")
                with self.subTest(f"{a} to {z} days ago, {chosen}"):
                    self.assertNotRegex(b.text("#list") + b.text(".top"), WRONG)
                    self.assertEqual((b.errors, b.run("return document.querySelector('#state').hidden")), ([], True))

    def test_only_the_last_choice_is_shown(self):
        b = self.open()
        real, self.front.slow = kit.ask, 0

        def ask(file, path, *rest):
            time.sleep(1 if "from=2027-03-10" in path else 0)
            return real(file, path, *rest)
        with mock.patch.object(kit, "ask", ask):
            b.click('[data-p="d7"]')
            b.click('[data-p="today"]')
            b.until("document.querySelector('#from b').textContent==='Mar 16, 2027'&&" + READY)
            before = b.text("#list")
            time.sleep(1.3)
            self.assertEqual((b.text("#list"), b.text("#from b")), (before, "Mar 16, 2027"))
        self.assertTrue(any("from=2027-03-10" in p for p in self.front.seen), "the slow one was asked for")

    def test_when_new_numbers_do_not_come(self):
        b = self.open()
        self.front.broken = True
        b.click('[data-p="d7"]')
        b.until("!document.querySelector('#state').hidden")
        self.assertIn("Couldn't load new numbers. These are from Mar 16, 1:10 pm.", b.text("#state"))
        self.assertEqual((b.text("#from b"), self.value("h-lines")), ("Feb 15, 2027", "315"), "the days above the numbers are theirs")
        self.front.broken = False
        self.choose("[data-again]")
        self.assertTrue(b.run("return document.querySelector('#state').hidden"))

    def test_when_nothing_comes_at_first(self):
        self.serve(start=False)
        front = self.page.enter_context(kit.Front(self.socket))
        b = self.page.enter_context(kit.Browser())
        b.say("Page.navigate", url=front.address)
        b.until("document.querySelector('#list .sec')")
        self.assertRegex(b.text("#list"), r"^Tasks\s+In progress\s+In flight\s+Time\s+Lines of code\s+Tokens")
        self.assertNotRegex(b.text("#list"), r"\d")
        self.assertTrue(b.run("return document.querySelector('#state').hidden"), "the server is still reading, which is no mistake")
        self.numbers.look()
        b.until(READY)
        front.broken = True
        b.say("Page.navigate", url=front.address)
        b.until("document.querySelector('#state')&&!document.querySelector('#state').hidden")
        self.assertIn("Couldn't load the numbers.", b.text("#state"))
        front.broken = False
        b.click("[data-again]")
        b.until(READY)

    def test_whoever_is_taken_off_the_list_sees_nothing_any_more(self):
        b = self.open()
        self.ticket("7F3")
        self.front.device = "192.0.2.99"
        b.run("document.querySelector('[data-p=\"d7\"]').click()")
        b.until("!document.querySelector('#state').hidden")
        self.assertIn("192.0.2.99", b.text("#state"))
        self.assertNotRegex(b.text("#list"), r"\d")
        self.assertNotIn("dark at night", b.run("return document.body.textContent"))

    def test_keys(self):
        b = self.open()
        b.run("document.querySelector('[data-n=\"h-run\"]').focus()")
        b.key("Enter", "\r")
        b.until("document.querySelectorAll('#pl [data-tk]').length")
        b.run("document.querySelector('#pl [data-tk=\"7F3\"]').focus()")
        b.key("Enter", "\r")
        b.until("document.querySelector('#tvs')")
        b.key("Escape")
        self.assertEqual(b.run("return [document.querySelector('#lv').hidden,document.activeElement.dataset.tk]"), [False, "7F3"], "back to the list")
        b.key("Escape")
        self.assertEqual(b.run("return [document.querySelector('#panel').hidden,document.activeElement.dataset.n]"), [True, "h-run"])

    def test_a_field_does_not_make_a_phone_zoom_in(self):
        """An iPhone zooms in on a field whose text is smaller than 16 pixels. No iPhone's browser runs here, so only the size is looked at."""
        size = "return Math.min(...[...document.querySelectorAll('input')].map(x=>parseFloat(getComputedStyle(x).fontSize)))"
        self.assertGreaterEqual(self.open(390, 844, phone=True).run(size), 16)

    def test_nothing_is_wider_than_the_screen(self):
        """Against the width the screen has. A phone's innerWidth grows with a page that is too wide, so it can't tell."""
        for width, phone in ((320, True), (393, True), (768, True), (850, False), (905, False), (1024, False), (1600, False)):
            with self.subTest(width), kit.Browser(width, 800, phone=phone) as b:
                if not hasattr(self, "socket"):
                    self.serve()
                with kit.Front(self.socket) as front:
                    b.open(front.address, READY)
                    b.click("#all")
                    self.assertLessEqual(b.run("return document.documentElement.scrollWidth"), width)
                    edges = b.run("const of=s=>[...new Set([...document.querySelectorAll(s)].map(x=>Math.round(x.getBoundingClientRect().right)))];return ['.sec>.row .hn .n','.sec>.row .cw .ib span','#sec-s1 .body .row>.num .n','.body .row'].map(of)")
                    if width > 760:
                        self.assertEqual((edges[0], edges[1]), (edges[2], edges[3]), "the numbers of the heads stand over those of the rows, and their (i) ends where the rows end")
                    b.click('[data-n="h-run"]')
                    b.until("document.querySelectorAll('#pl [data-tk]').length")
                    b.click('#pl [data-tk="7F3"]')
                    b.until("document.querySelector('#tvs')")
                    self.assertLessEqual(b.run("const p=document.querySelector('#tvs');return p.scrollWidth-p.clientWidth"), 0)
                    self.assertLessEqual(b.run("return document.documentElement.scrollWidth"), width)


def example_day(*day):
    """How the page counts days: from 1970."""
    from datetime import date
    return (date(*day) - date(1970, 1, 1)).days


# One line of the program, what stands there instead, and the test that has to fail then.
PLANTED = [
    ("return found[0].strip(\" \\t\") or None if len(found) == 1 else None", "return found[0].strip(\" \\t\") or None if found else None", "WhoGetsIn.test_each_wrong_line"),
    ("return found[0].strip(\" \\t\") or None", "return found[0].strip() or None", "WhoGetsIn.test_each_wrong_line"),
    ("not in [one_address(a) for a in allowed if isinstance(a, str)]", "is None", "WhoGetsIn.test_each_wrong_line"),
    ("if not isinstance(allowed, list) or not allowed:", "if False:", "WhoGetsIn.test_each_wrong_line"),
    ("        if site != \"same-origin\" and not opens:", "        if site == \"cross-site\" and not opens:", "WhoGetsIn.test_another_website_gets_nothing"),
    ("path == \"/\" and self.one(\"Sec-Fetch-Mode\")", "self.one(\"Sec-Fetch-Mode\")", "WhoGetsIn.test_another_website_gets_nothing"),
    (" and self.one(\"Sec-Fetch-Dest\") == \"document\"", "", "WhoGetsIn.test_another_website_gets_nothing"),
    ("if mark != self.settings_seen:", "if self.settings_seen is None:", "WhoGetsIn.test_whoever_is_taken_off_the_list_is_out_at_once"),
    ("getattr(found, \"ipv4_mapped\", None) or found", "found", "WhoGetsIn.test_the_same_person_and_device_in_other_spellings"),
    ("None if getattr(found, \"scope_id\", None) else", "", "WhoGetsIn.test_each_wrong_line"),
    ("html.escape(facts['address'])", "facts['address']", "WhoGetsIn.test_what_it_says_to_somebody_who_isnt_let_in"),
    ("(\"tailscale-\", \"x-forwarded-\", \"forwarded\")", "(\"tailscale-\",)", "WhoGetsIn.test_the_hosts_own_question"),
    ("if self.command != \"GET\":\n            raise", "if False:\n            raise", "WhatItAnswers.test_only_reading"),
    ("elif name in found:", "elif False:", "WhatItAnswers.test_values_that_are_wrong"),
    ("if name not in must and name not in may:", "if False:", "WhatItAnswers.test_values_that_are_wrong"),
    ("if any(v not in known[name] for v in found.get(name, ())):", "if False:", "WhatItAnswers.test_values_that_are_wrong"),
    ("r\"\\d{4}-\\d\\d-\\d\\d\", found[name], re.ASCII", "r\".*\", found[name], re.ASCII", "WhatItAnswers.test_values_that_are_wrong"),
    ("max_num_fields=200, ", "", "WhatItAnswers.test_values_that_are_wrong"),
    ("if re.fullmatch(r\"[a-z0-9-]+\\.[a-z0-9]+\", name) else None", "", "WhatItAnswers.test_files_that_are_none_of_its"),
    ("or file.is_symlink()", "", "WhatItAnswers.test_files_that_are_none_of_its"),
    ("*ALWAYS, *([(", "*(ALWAYS if status == 200 else ()), *([(", "WhatItAnswers.test_what_every_answer_forbids"),
    ("log(f\"{status} {known}{': ' + why if why else ''}\")", "log(f\"{status} {self.path}{': ' + why if why else ''}\")", "WhatItAnswers.test_the_log_names_nobody_and_nothing"),
    ("status, why, kind, body = 500, type(e).__name__,", "status, why, kind, body = 500, str(e),", "WhatItAnswers.test_a_mistake_of_its_own_says_nothing"),
    ("script-src 'self';", "script-src 'self' 'unsafe-inline';", "WhatItAnswers.test_what_every_answer_forbids"),
    ("threading.BoundedSemaphore(AT_ONCE)", "threading.BoundedSemaphore(20)", "ManyAtOnce.test_four_at_a_time_and_the_others_wait"),
    ("        except Exception as e:      # whatever is wrong with this file", "        except KeyError as e:      # whatever is wrong with this file", "TheFile.test_a_file_that_cannot_be_read_leaves_the_old_numbers"),
    ("if mark == self.seen:", "if False:", "TheFile.test_from_nothing_to_new_numbers"),
    ("\"late\": old > dashboard_numbers.LATE_SECONDS", "\"late\": False", "TheFile.test_numbers_of_long_ago_are_called_late"),
]


# The same for the page: the file, the line, what stands there instead, and the test in the browser that has to fail then.
PLANTED_IN_THE_PAGE = [
    ("dashboard/page.js", "    'security review started': 'security review running',\n", "", "test_a_security_review_has_one_name_everywhere"),
    ("dashboard/page.js", ".replace(/[&<>\"']/g, c => SIGNS[c])", "", "test_what_somebody_wrote_is_only_text"),
    ("dashboard.py", " require-trusted-types-for 'script';", "", "test_the_browser_keeps_to_the_rules"),
    ("dashboard.py", "connect-src 'self';", "connect-src *;", "test_the_browser_keeps_to_the_rules"),
    ("dashboard/page.js", "ask('/machines', days)]);\n    if (mine !== LOAD_NUMBER) return;\n", "ask('/machines', days)]);\n", "test_only_the_last_choice_is_shown"),
    ("dashboard/page.js", "Object.assign(CONTROLS, {a: VIEW.a, b: VIEW.b", "Object.assign({}, {a: VIEW.a, b: VIEW.b", "test_when_new_numbers_do_not_come"),
    ("dashboard/page.js", "if (error.status === 403) {\n      VIEW = null;", "if (error.status === 4030) {\n      VIEW = null;", "test_whoever_is_taken_off_the_list_sees_nothing_any_more"),
    ("dashboard/page.js", "const wallHour = realHourValue => {\n", "const wallHour = realHourValue => {\n  return realHourValue - new Date().getTimezoneOffset() / 60;\n", "test_the_clock_of_the_reader_changes_nothing"),
    ("dashboard/page.js", "find('#pa').textContent = adds;", "find('#pa').textContent = behind.text;", "test_the_rows_make_the_sum_above_them"),
    ("dashboard/page.js", "(chart.gone[p][index] ? 'not recorded' : stepsText(k, chart.vals[p][index]))", "stepsText(k, chart.vals[p][index])", "test_what_nobody_wrote_down_is_said_and_no_zero"),
    ("dashboard/page.js", "if (!times.recorded) return", "if (false) return", "test_what_nobody_wrote_down_is_said_and_no_zero"),
    ("dashboard/page.js", "last: answer.last == null ? null : dayNumber(answer.last),", "last: null,", "test_a_source_that_stopped_answering"),
    ("dashboard/page.js", "  find(backTo)?.focus({preventScroll: true});\n", "", "test_keys"),
    ("dashboard/page.js", "if (missing.includes(numberMissing[finder]))", "if (false)", "test_some_mistakes_without_a_number"),
    ("dashboard/page.js", "ticket.history.questions_recorded ? minutesOrNone(ticket.history.all.sums[BLOCKED_KIND]) : NOT_RECORDED", "minutesOrNone(ticket.history.all.sums[BLOCKED_KIND])", "test_a_no_without_its_number_of_mistakes"),
    ("dashboard/page.js", "found.without_a_number || !ticket.history?.results_recorded ? NOT_RECORDED : 'none'", "'none'", "test_a_no_without_its_number_of_mistakes"),
    ("dashboard/page.js", "found.without_a_number || !ticket.history?.results_recorded", "found.without_a_number", "test_what_tests_found_and_the_stores_before_anybody_recorded_it"),
    ("dashboard/page.js", "if (!now) return NOTHING;", "", "test_an_older_server_than_the_page"),
    ("dashboard/page.js", "${questionsSince ?", "${false ?", "test_what_is_in_progress"),
    ("dashboard/page.js", "versionLabel(TICKET_BY_CODE[ticket.code]?.version || ''),", "", "test_what_is_in_progress"),
    ("dashboard/page.js", "if (!answer) return NOTHING; // the server", "// the server", "test_an_older_server_than_the_page"),
    ("dashboard/page.js", "=== (only === 'errands') : true) && pieceAt(task, moment));", "=== (only === 'errands') : true));", "test_what_was_in_flight"),
    ("dashboard/page.js", "(b[0] === status) - (a[0] === status)", "0", "test_what_was_in_flight"),
    ("dashboard/page.js", "((box.bottom - POINTER_Y) / box.height) * FLIGHT.top", "((POINTER_Y - box.top) / box.height) * FLIGHT.top", "test_what_was_in_flight"),
    ("dashboard/page.js", "  DRAGGED = drag.moved;\n", "  DRAGGED = true;\n  if (!drag.moved) ZOOMS[drag.g].open?.(drag.el, timeUnder(drag.el, event.clientX));\n", "test_a_finger_opens_what_it_touched"),
    ("dashboard/page.js", "if (!zoom?.open || DRAGGED) return;", "if (!zoom?.open) return;", "test_a_drag_opens_nothing"),
    ("dashboard/page.js", "(piece[1] && piece[2] < FLIGHT.moments ? '' : 'at least ')", "''", "test_what_was_in_flight"),
    ("dashboard/page.js", "(begun ? 'since ' : 'since before ')", "'since '", "test_what_was_in_flight"),
    ("dashboard/page.js", "closePanel(false); // not in the days or filters", "undefined; // not in the days or filters", "test_an_errand_opens"),
    ("dashboard/page.js", "${errand.cut ?", "${false ?", "test_an_errand_opens"),
    ("dashboard/page.js", "const answer = await ask('/ticket', [['code', code]]);\n      TICKETS_FETCHED[code] = answer;", "TICKETS_FETCHED[code] = await ask('/ticket', [['code', code]]);", "test_new_numbers_come_while_a_ticket_is_on_its_way"),
    ("dashboard/page.css", "#fax,#fsx{margin-left:282px}", "#fax,#fsx{margin-left:270px}", "test_both_graphs_have_one_time"),
    ("dashboard/page.js", "if (!hours) return NOTHING;", "", "test_an_older_server_than_the_page"),
    ("dashboard/page.css", ".tog>span{padding:11px 0 14px}", ".tog>span{padding:0}", "test_a_long_name_and_what_stands_below_it"),
    ("dashboard/page.js", "(entry.raw / group.raw) * 100", "(group.raw / entry.raw) * 100", "test_where_the_time_goes"),
    ("dashboard/page.js", "since ? dayOf(since) + 1 : null", "null", "test_questions_before_their_first_whole_day"),
    ("dashboard/page.js", "'Waiting for another agent', agent]],", "'Waiting for another agent', agent]].slice(1),", "test_where_the_time_goes"),
    ("dashboard/page.js", "quietDays >= 1 ?", "quietDays >= 3 ?", "test_what_is_in_progress"),
    ("dashboard/page.js", "list.slice(SHOWN_AT_ONCE)", "list.slice(SHOWN_AT_ONCE + 1)", "test_what_is_in_progress"),
    ("dashboard/page.js", "ticket.start_recorded === false ? 'First recorded' :", "", "test_what_is_in_progress"),
    ("dashboard/page.js", "now.not_worked_out\n        ?", "false\n        ?", "test_an_older_server_than_the_page"),
    ("dashboard/page.js", "((betterWhen === 'more') === more ? 'better' : 'worse')", "((betterWhen === 'more') === more ? 'worse' : 'better')", "test_what_a_comparison_says"),
    ("dashboard/page.js", "(Math.abs(percent)) + (more ? ' more' : fewer)", "(Math.abs(percent)) + (more ? fewer : ' more')", "test_what_a_comparison_says"),
    ("dashboard/page.js", "(more ? ' longer' : ' shorter')", "(more ? ' shorter' : ' longer')", "test_what_a_comparison_says"),
    ("dashboard/page.js", "${arrow(more)}<span>", "${arrow(true)}<span>", "test_what_a_comparison_says"),
    ("dashboard/page.js", "dateRange(SPAN.pre.a, SPAN.pre.b),\n  whyNot", "dateRange(SPAN.pre.a - 1, SPAN.pre.b),\n  whyNot", "test_what_a_comparison_says"),
    ("dashboard/page.js", "whole === 100 && percent < 100", "false", "test_the_words_of_a_change"),
    ("dashboard/page.js", "!whole && percent > 0", "false", "test_a_share_that_is_nearly_all_or_nearly_nothing"),
    ("dashboard/page.js", "numberButton(id, percentText(percent)", "numberButton(id, Math.round(percent) + '%'", "test_a_share_that_is_nearly_all_or_nearly_nothing"),
    ("dashboard/page.js", "(ticket.whole_days ?", "(false ?", "test_a_ticket_of_one_day"),
    ("dashboard/page.js", ':not(.why *)`,', '`,', "test_why_it_lies_still"),
    ("dashboard/page.js", 'inTicket ? {...inTicket, code, right: undefined} : ', '', "test_why_it_lies_still"),
    ("dashboard/page.js", '  if (!agent) return', '  if (false) return', "test_why_it_lies_still"),
    ("dashboard/page.js", "`nothing recorded ${isNow ? 'right now' : 'then'}`", "`nothing recorded ${isNow ? 'then' : 'right now'}`", "test_why_it_lies_still"),
    ("dashboard/page.js", 'isNow = moment === FLIGHT.moments - 1 && FLIGHT.ends_now', 'isNow = moment === FLIGHT.moments - 1', "test_whose_turn_it_was"),
    ("dashboard/page.js", 'DATA.numbers.numbers.in_flight?.tasks.find(task => task.errand === key)', '{}', "test_whose_turn_it_was"),
    ("dashboard/page.js", 'DATA.numbers.numbers.in_flight?.tasks.find(task => task.errand === key)', 'FLIGHT?.tasks.find(task => task.key === key)', "test_why_it_lies_still"),
    ("dashboard/page.js", "errand.line || 'an errand'", "'an errand'", "test_an_agent_is_on_what_it_does_itself"),
    ("dashboard/page.js", "errandName = task => task.line ||", "errandName = task =>", "test_errands_with_a_line"),
    ("dashboard/page.js", "(task.line ? '' : ', ' + dateAndTime(task.began_at))", "''", "test_what_was_in_flight"),
    ("dashboard/page.js", "(task.line ? '' : ', ' + dateAndTime(task.began_at))", "', ' + dateAndTime(task.began_at)", "test_errands_with_a_line"),
    ("dashboard/page.js", "(task.no_end_recorded ? ', ' + NO_END : '')", "''", "test_errands_with_a_line"),
    ("dashboard/page.js", "${task.no_end_recorded ? html`<span>No end</span> ` : NOTHING}", "", "test_errands_with_a_line"),
    ("dashboard/page.js", "(task.code || task.line) && task.agents.length", "task.code && task.agents.length", "test_errands_with_a_line"),
    ("dashboard/page.js", "pieces[0][2] = Math.max(chosenFrom, Math.min(began, pieces[0][2]));", "", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "Math.max(chosenFrom, Math.min(began, pieces[0][2]))", "Math.min(began, pieces[0][2])", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "Math.min(began, pieces[0][2])", "began", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "pieces.at(-1)[3] = end;", "", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "end = Math.min(chosenTo, ", "end = Math.min(1 / 0, ", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "Math.max(last, pieces.at(-1)[3] - FLIGHT.every + 1)", "last", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "Math.round(realHourOf(time) * 60)", "Math.floor(realHourOf(time) * 60)", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "html`an errand${behind}`", "html`an errand`", "test_whose_turn_it_was"),
    ("dashboard/page.js", "html`${other}${behind}`", "html`${other}`", "test_a_wait_for_what_is_no_ticket_any_more"),
    ("dashboard/page.js", "cut: began < chosenFrom", "cut: false", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "cut: began < chosenFrom", "cut: true", "test_the_strip_of_an_errand_has_its_exact_times"),
    ("dashboard/page.js", "${errand.line || 'an errand'}${behind}</button>`", "${errand.line || 'an errand'}</button>${behind}`", "test_a_comma_stays_with_what_is_before_it"),
    ("dashboard/page.js", "${other}${behind}</button>`", "${other}</button>${behind}`", "test_a_comma_stays_with_what_is_before_it"),
    ("dashboard/page.js", "${key}${behind}</button>`", "${key}</button>${behind}`", "test_a_comma_stays_with_what_is_before_it"),
    ("dashboard/page.css", ".why:has([data-more]) .cm.last{display:none}", "", "test_why_it_lies_still"),
    ("dashboard/page.css", ".nm,.why,.tkh h2,.tip p{", ".why,.tkh h2,.tip p{", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.css", ".nm,.why,.tkh h2,.tip p{", ".nm,.tkh h2,.tip p{", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.css", ".nm,.why,.tkh h2,.tip p{", ".nm,.why,.tip p{", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.css", ".nm,.why,.tkh h2,.tip p{", ".nm,.why,.tkh h2{", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.css", "margin-bottom:3px;white-space:normal}", "margin-bottom:3px}", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.css", "width:max-content;max-width:calc(100vw - 12px)}", "width:max-content}", "test_a_long_word_in_a_line_stays_in_its_place"),
    ("dashboard/page.js", "own ? taken + '.' : 'Real time", "false ? taken + '.' : 'Real time", "test_errands_with_a_line"),
    ("dashboard/page.js", "own ? taken + '.' : 'Real time", "true ? taken + '.' : 'Real time", "test_errands_with_a_line"),
    ("dashboard/page.js", "if (own) DRAWN_INFO['tv-time']", "if (false) DRAWN_INFO['tv-time']", "test_errands_with_a_line"),
    ("dashboard/page.js", "if (own) DRAWN_INFO['tv-time']", "if (true) DRAWN_INFO['tv-time']", "test_errands_with_a_line"),
    ("dashboard/page.js", "own = errand.sums[TAKEN_KIND] > 0,\n    end", "own = false,\n    end", "test_errands_with_a_line"),
    ("dashboard/page.js", "own = errand.sums[TAKEN_KIND] > 0,\n    end", "own = true,\n    end", "test_an_errand_opens"),
    ("dashboard/page.js", "errand.no_end_recorded ? NO_END : errand.last_at", "errand.last_at", "test_errands_with_a_line"),
    ("dashboard/page.js", "errand.last_at < DATA.start.until ? dateAndTime(errand.last_at) : 'not yet'", "dateAndTime(errand.last_at)", "test_errands_with_a_line"),
    ("dashboard/page.js", "errand.last_at < DATA.start.until ? dateAndTime(errand.last_at) : 'not yet'", "'not yet'", "test_errands_with_a_line"),
    ("dashboard/page.js", "errand.line ? '' : \" What it was about isn't recorded.\"", "\" What it was about isn't recorded.\"", "test_errands_with_a_line"),
    ("dashboard/page.js", "errand.no_end_recorded ? NO_END : minutesText(errand.sums[TAKEN_KIND])", "minutesText(errand.sums[TAKEN_KIND])", "test_errands_with_a_line"),
    ("dashboard/page.js", "outsideOfWork(i) || ticket.no_end_recorded ?", "outsideOfWork(i) ?", "test_errands_with_a_line"),
    ("dashboard/page.js", "FLIGHT.tasks.filter(task => task.no_end_recorded).length", "0", "test_errands_with_a_line"),
    ("dashboard/page.js", "...kindsOf('w'), ...kindsOf('y'), ...IDLE_REASONS, IDLE_KIND]", "...kindsOf('y'), ...IDLE_REASONS, IDLE_KIND, ...kindsOf('w')]", "test_errands_with_a_line"),
    ("dashboard/page.js", 'tasks.slice(SHOWN_TASKS)', 'tasks.slice(SHOWN_TASKS + 1)', "test_why_it_lies_still"),
    ("dashboard/page.js", '[...FLIGHT_KINDS, ...MINUTE_KINDS.keys()]', '[...MINUTE_KINDS.keys()]', "test_idle_is_the_sum_of_its_reasons"),
    ("dashboard/page.js", 'IDLE_REASONS.reduce((x, kind) => x + (sums[kind] || 0), sums[IDLE_KIND])', 'sums[IDLE_KIND]', "test_idle_is_the_sum_of_its_reasons"),
    ("dashboard/page.js", '(sums[kind] || 0), sums[IDLE_KIND]', 'sums[kind], sums[IDLE_KIND]', "test_an_older_server_than_the_page"),
    ("dashboard/page.js", "FOR_ANOTHER_TICKET && others?.length ?", "FOR_ANOTHER_TICKET && false ?", "test_why_it_lies_still"),
    ("dashboard/page.js", "keysAt(task.waits_for, moment)", "task.waits_for?.map(([key]) => key)", "test_whose_turn_it_was"),
    ("dashboard/page.js", "  if (remembered().mark === mark) return;\n", "", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "MARK && found.page_mark && found", "MARK && found", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "    return; // without a memory it would go on for ever\n", "", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "error.newer ? NEWER_PAGE : `Couldn't load new", "false ? NEWER_PAGE : `Couldn't load new", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "(TICKET_BY_CODE[other] ? html`<button", "(true ? html`<button", "test_a_wait_for_what_is_no_ticket_any_more"),
    ("dashboard/page.js", "  sessionStorage.setItem(RELOADED, JSON.stringify({mark}));\n", "", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "shown.b === shown.last ? LAST : shown.b", "shown.b", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "  location.reload();\n", "", "test_a_tab_from_before_an_upgrade"),
    ("dashboard/page.js", "    k.n = steps[i];\n", "", "test_the_parts_make_the_sum_beside_them"),
]


def look_for(planted):
    """What is wrong with one planted mistake of the page, or None when its test finds it. It runs in a process of its own, because a test changes what its whole process has."""
    file, old, new, test = planted
    source = (HERE / file).read_text(encoding="utf-8")
    if source.count(old) != 1:
        return "this line isn't there once any more, so this mistake proves nothing: write it anew"
    with tempfile.TemporaryDirectory(prefix="planted-") as folder:
        shutil.copytree(HERE / "dashboard", f"{folder}/dashboard")
        shutil.copy(HERE / "dashboard.py", folder)
        Path(folder, file).write_text(source.replace(old, new), encoding="utf-8")
        program = types.ModuleType("dashboard")
        program.__file__ = f"{folder}/dashboard.py"
        exec(compile(Path(folder, "dashboard.py").read_text(encoding="utf-8"), "planted", "exec"), program.__dict__)
        result = unittest.TestResult()
        unittest.TestSuite([type("ThePage", (ThePage,), {"program": program})(test)]).run(result)
    if result.testsRun != 1:
        return "the test did not run, so it found nothing"
    return None if result.failures and not result.errors else f"not found by {test}: {[e[1][-600:] for e in result.errors]}"


class Planted(unittest.TestCase):
    def test_every_mistake_in_the_page_is_found(self):
        """Three at a time: each starts a server and a browser, and one after the other they took longer than all other tests of this file."""
        with concurrent.futures.ProcessPoolExecutor(3, multiprocessing.get_context("spawn")) as several:
            for (file, old, *_), wrong in zip(PLANTED_IN_THE_PAGE, several.map(look_for, PLANTED_IN_THE_PAGE), strict=True):
                with self.subTest(f"{file} {old}"):
                    self.assertIsNone(wrong)

    def test_every_mistake_is_found(self):
        source = (HERE / "dashboard.py").read_text(encoding="utf-8")
        for old, new, test in PLANTED:
            with self.subTest(old):
                self.assertEqual(source.count(old), 1, "this line isn't there once any more, so this mistake proves nothing: write it anew")
                program = types.ModuleType("dashboard")
                program.__file__ = str(HERE / "dashboard.py")
                exec(compile(source.replace(old, new), "planted", "exec"), program.__dict__)
                kind, name = test.split(".")
                result = unittest.TestResult()
                unittest.TestSuite([type(kind, (globals()[kind],), {"program": program})(name)]).run(result)
                self.assertEqual(result.testsRun, 1, "the test did not run, so it found nothing")
                self.assertTrue(result.failures or result.errors, f"not found by {test}")


if __name__ == "__main__":
    unittest.main()
