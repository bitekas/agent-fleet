#!/usr/bin/env python3
"""Regression guard for task_tracker.py and installation/check.

HERMETIC. Every case runs against Notion, a small server on 127.0.0.1 that holds
one page of databases in memory, and against its own copy of a config.json in a
temporary install root. No case can reach the real API: task_tracker.API is the
local server's address, and a token that is not the test's is refused by it.

THE SERVER IS STRICT WHERE THE REAL ONE IS, because a lenient fake proves nothing:
it returns two rows a page however many were asked for, leaves archived tasks out
unless asked, returns only the title unless `filter_properties` names fields and then only
those, and answers 400 to a field type or a name it does not know or a second title. Its shapes are copied from
developers.notion.com, version 2026-12-01. These answers are the real API's, measured
2026-12-23: a view keeps the order it was sent and stores a field the request left out as
hidden; a field added later is not in it until it is written again; `starts_with` ignores
the case of letters; a page's address carries its title; a tracker whose page is in the
trash still returns its fields and views, and 404 for its tasks.

EVERY WRITE IS LOGGED (`server.writes`), so "it wrote nothing" and "it changed only
this" are read off the log, not off the script's own words.

CONTROLS. Each finding is asserted by its text on a tracker with exactly that fault
planted, beside a sound tracker that passes. A case whose fault was not reached
fails on the text.

Run: python3 .claude/skills/task-tracker/task_tracker.test.py [-k <name>]
"""
import contextlib
import copy
import io
import json
import os
import re
import runpy
import sys
import tempfile
import threading
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import task_tracker as tt  # noqa: E402
from fleetlib import _testkit  # noqa: E402

TOKEN = "ntn_testtoken"
PAGE = "0123456789abcdef0123456789abcdef"
CHECK = str(HERE / "installation" / "check")
TYPES = {"title", "rich_text", "select", "multi_select", "date", "url", "people", "status", "number", "relation"}
MEASURED = {f: f.replace("_", " ").capitalize() for f in tt.STATISTICS}
FOUR = ["Code", "Short description", "Target version", "Owner"]


class Notion(HTTPServer):
    """One workspace: databases, their data source and views, pages. `on` maps
    "<METHOD> <path prefix>" to a function run before that request is answered;
    what it returns, when not None, is (status, body, headers) and is the answer."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.dbs, self.views, self.rows, self.blocks = {}, {}, {}, []
        self.requests, self.on, self.n = [], {}, 0
        self.trashed = set()    # databases whose page is in the trash: all of them still reads, but its tasks

    def id(self):
        self.n += 1
        return f"{self.n:08x}-0000-4000-8000-000000000000"

    @property
    def writes(self):
        return [(m, p) for m, p in self.requests if m != "GET" and not p.split("?")[0].endswith("/query")]

    def props(self, given):
        out = {}
        for name, spec in given.items():
            # Notion keeps a description that is given here, though its reference names the key only in answers.
            (kind, conf), = ((k, v) for k, v in spec.items() if k not in ("type", "description"))
            if kind not in TYPES:
                raise ValueError(f"unknown type {kind}")
            if kind in ("select", "multi_select", "status"):
                conf = {"options": [], **conf}
            out[name] = {"id": f"p%3A{self.id()[:8]}", "name": name, "type": kind, kind: copy.deepcopy(conf),
                         "description": spec.get("description")}
        return out

    def add_db(self, title, props):
        d, s = self.id(), self.id()
        self.dbs[d] = {"object": "database", "id": d, "url": f"https://www.notion.com/x/{d}",
                       "data_sources": [{"id": s, "name": title}], "source": {"id": s, "properties": self.props(props)}}
        self.blocks.append({"id": d, "type": "child_database", "child_database": {"title": title}})
        self.add_view(d, "Default view", None)
        return d

    def add_view(self, d, name, conf, first=False):
        v = self.id()
        self.views = {**({} if first else self.views), v: {
            "id": v, "name": name, "type": "table", "db": d, "data_source_id": self.dbs[d]["source"]["id"],
            "configuration": conf}, **(self.views if first else {})}
        if conf:
            self.views[v]["configuration"] = self.listed(self.views[v], conf)
        return v

    def listed(self, view, conf):
        """A written configuration, as Notion keeps it: a field the request left out is hidden."""
        self.sent = conf["properties"]
        said = {c["property_id"] for c in self.sent}
        rest = [p["id"] for p in self.dbs[view["db"]]["source"]["properties"].values() if p["id"] not in said]
        return {**conf, "properties": copy.deepcopy(conf["properties"])
                + [{"property_id": i, "visible": False} for i in rest]}

    def add_row(self, d, code, archived=False, field="Code"):
        r = self.id()
        props = self.dbs[d]["source"]["properties"]
        self.rows[r] = {"id": r, "url": f"https://www.notion.com/x/{r}", "db": d, "archived": archived, "blocks": [],
                        "created_time": "2027-01-04T10:20:00.000Z", "last_edited_time": "2027-01-04T10:20:00.000Z", "properties": {
            n: {"type": p["type"], p["type"]: [] if p["type"] in ("title", "rich_text", "multi_select", "people", "relation")
                else None}
            for n, p in props.items()}}
        self.fill(self.rows[r], {field: {props[field]["type"]: [{"text": {"content": code}}]}})
        return r

    def fill(self, row, given):
        props = self.dbs[row["db"]]["source"]["properties"]
        for name, v in given.items():
            kind = props[name]["type"]
            if set(v) != {kind}:
                raise ValueError(f"{name} is {kind}, given {v}")
            if kind in ("select", "status") and v[kind]:
                offered = props[name][kind]["options"]
                if v[kind]["name"] not in [o["name"] for o in offered]:
                    if kind == "status":        # a page write adds an option to a select, never to a status field
                        raise ValueError(f"{v[kind]['name']} is no option of {name}")
                    offered.append(dict(v[kind]))
            if kind == "title":     # the address of a page carries its title
                row["url"] = f"https://www.notion.com/x/{v[kind][0]['text']['content']}-{row['id']}"
            if kind in ("title", "rich_text"):
                if any(len(t["text"]["content"]) > 2000 for t in v[kind]):
                    raise ValueError("a text over 2000 characters")
                v = {kind: [{**t, "plain_text": t["text"]["content"]} for t in v[kind]]}
            row["properties"][name] = {"type": kind, **v}

    def code(self, row, field="Code"):
        p = self.rows[row]["properties"][field]
        return "".join(t["plain_text"] for t in p[p["type"]])

    def answer(self, method, path, query, body):
        parts = path.strip("/").split("/")[1:]
        if method == "GET" and parts[0] == "blocks":
            if parts[1] in self.rows:
                return {"results": self.rows[parts[1]]["blocks"][:int(query["page_size"][0])], "has_more": False, "next_cursor": None}
            return self.page_of(self.blocks, query.get("start_cursor", [None])[0])
        if method == "POST" and parts == ["databases"]:
            return self.dbs[self.add_db(body["title"][0]["text"]["content"], body["initial_data_source"]["properties"])]
        if method == "GET" and parts[0] == "databases":
            return {k: v for k, v in self.dbs[parts[1]].items() if k != "source"}
        if method == "GET" and parts == ["views"]:
            mine = [{"object": "view", "id": i} for i, v in self.views.items() if v["db"] == query["database_id"][0]]
            return self.page_of(mine, query.get("start_cursor", [None])[0])
        if method == "POST" and parts == ["views"]:
            v = self.add_view(body["database_id"], body["name"], body["configuration"],
                              body.get("position") == {"type": "start"})
            return self.views[v]
        if parts[0] == "views":
            v = self.views[parts[1]]
            if method == "PATCH":
                v["name"] = body.get("name", v["name"])
                v["configuration"] = self.listed(v, body["configuration"])
            return v
        if parts[0] == "data_sources":
            db = next(d for d in self.dbs.values() if d["source"]["id"] == parts[1])
            if parts[2:] == ["query"]:
                return self.query(db, query, body)
            if method == "PATCH":
                if any("title" in spec for spec in body["properties"].values()):
                    raise ValueError("a data source has one title field")
                db["source"]["properties"].update(self.props(body["properties"]))
            return db["source"]
        if method == "POST" and parts == ["pages"]:
            db = next(d for d in self.dbs.values() if d["source"]["id"] == body["parent"]["data_source_id"])
            title = next(n for n, p in db["source"]["properties"].items() if p["type"] == "title")
            row = self.rows[self.add_row(db["id"], "", field=title)]
            self.fill(row, body["properties"])
            return row
        if method == "GET" and parts[0] == "pages":
            return self.rows[parts[1]]
        if method == "PATCH" and parts[0] == "pages":
            self.fill(self.rows[parts[1]], body["properties"])
            return self.rows[parts[1]]
        raise KeyError(path)

    def query(self, db, query, body):
        if db["id"] in self.trashed:
            raise KeyError("the tasks of a trashed tracker")
        rows = {i: r for i, r in self.rows.items() if r["db"] == db["id"] and (body.get("archive_status") == "all" or not r["archived"])}
        if "filter" in body:
            f = body["filter"]
            (kind, cond), = ((k, v) for k, v in f.items() if k != "property")
            if db["source"]["properties"][f["property"]]["type"] != kind:
                raise ValueError("the filter is of another type than its field")
            rows = {i: r for i, r in rows.items() if self.code(i, f["property"]).lower().startswith(cond["starts_with"].lower())}
        asked = query.get("filter_properties")
        if set(asked or []) - set(db["source"]["properties"]):
            raise ValueError("a field is asked for that the data source does not have")
        rows = [{**r, "properties": {n: p for n, p in r["properties"].items() if (n in asked if asked else p["type"] == "title")}}
                for r in rows.values()]
        return {**self.page_of(rows, body.get("start_cursor")), "request_status": {"type": "complete"}}

    @staticmethod
    def page_of(items, cursor):
        at = int(cursor or 0)
        more = at + 2 < len(items)
        return {"results": items[at:at + 2], "has_more": more, "next_cursor": str(at + 2) if more else None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def handle_any(self):
        s, u = self.server, urllib.parse.urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        s.requests.append((self.command, self.path))
        status, headers, out = 200, {}, None
        if self.headers.get("Authorization") != f"Bearer {TOKEN}" or self.headers.get("Notion-Version") != "2026-12-01":
            status, out = 401, {"message": "bad token or version"}
        for key, fn in list(s.on.items()):
            if f"{self.command} {u.path}".startswith(key) and out is None:
                planted = fn()
                if planted is not None:
                    status, out, headers = planted
        if out is None:
            try:
                out = s.answer(self.command, u.path, urllib.parse.parse_qs(u.query), json.loads(raw) if raw else None)
            except (KeyError, IndexError, StopIteration) as e:
                status, out = 404, {"message": f"no such object {e}"}
            except ValueError as e:
                status, out = 400, {"message": str(e)}
        data = json.dumps(out).encode()
        self.send_response(status)
        for k, v in {"Content-Length": str(len(data)), **headers}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PATCH = do_DELETE = handle_any


def once(fn):
    """fn, the first time only."""
    left = [fn]
    return lambda: left.pop()() if left else None


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="task-tracker-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        _testkit.make_install(self.root, {**_testkit.MINIMAL, "skills": _testkit.MINIMAL["skills"]
                                          + ["notion-workspace", "task-tracker"]})
        self.file = self.root / ".claude/skills/task-tracker/config.json"
        self.cfg = _testkit.read_json(_testkit.FIXTURE_INSTALL / ".claude/skills/task-tracker/config.json")
        self.save()
        self.server = Notion()
        t = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        t.start()
        self.addCleanup(t.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        old = {k: os.environ.get(k) for k in ("FLEET_CONTEXT_ROOT", "FLEET_HOST_CONFIG", "FLEET_TRANSPORTS_DIR")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in old.items()])
        os.environ.update(FLEET_CONTEXT_ROOT=str(self.root), FLEET_HOST_CONFIG=str(_testkit.FIXTURE_HOST),
                          FLEET_TRANSPORTS_DIR=str(_testkit.FIXTURE_TRANSPORTS))
        was = tt.API, tt._token, tt._sleep
        self.addCleanup(lambda: (setattr(tt, "API", was[0]), setattr(tt, "_token", was[1]), setattr(tt, "_sleep", was[2])))
        self.slept = []
        tt.API, tt._token, tt._sleep = f"http://127.0.0.1:{self.server.server_port}", TOKEN, self.slept.append

    def save(self):
        _testkit.write_json(self.file, self.cfg)

    def run_it(self, *argv, code=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = tt.main(list(argv))
            except SystemExit as e:
                got = e.code
        self.assertEqual(got, code, out.getvalue() + err.getvalue())
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue())
        return out.getvalue() if code == 0 else err.getvalue()

    def check(self, *argv):
        """(exit code, line) of installation/check, run in this process so that it meets the fake."""
        out, was = io.StringIO(), sys.argv
        sys.argv = [CHECK, *argv]
        try:
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as e:
                runpy.run_path(CHECK, run_name="__main__")
        finally:
            sys.argv = was
        self.assertEqual(out.getvalue().count("\n"), 1, out.getvalue())
        return e.exception.code, out.getvalue().strip()

    def made(self):
        """A tracker made by setup, with its ids in config.json. Returns the database id."""
        out = self.run_it("setup", "--parent", PAGE, "--apply")
        self.cfg.update(json.loads(out.split("config.json takes:")[1]))
        self.save()
        self.server.requests.clear()
        return self.cfg["notion"]["database_id"]


class Setup(Case):
    def test_a_dry_run_names_everything_and_writes_nothing(self):
        out = self.run_it("setup", "--parent", f"https://www.notion.com/x/Home-{PAGE}?v=1")
        for name in [n for n in self.cfg["fields"].values() if n != "@body"] + ["Overview"]:
            self.assertIn(repr(name), out)
        self.assertIn("NOTHING WAS WRITTEN", out)
        self.assertTrue(self.server.requests)
        self.assertEqual(self.server.writes, [])

    def test_apply_makes_every_field_and_an_overview_of_exactly_four_columns(self):
        db = self.server.dbs[self.made()]
        kinds = {n: p["type"] for n, p in db["source"]["properties"].items()}
        self.assertEqual(kinds, {n: tt.FIELDS[f][1] for f, n in self.cfg["fields"].items() if n != "@body"})
        for f in tt.LEVELLED:
            self.assertEqual(tt.options(db["source"]["properties"][self.cfg["fields"][f]]), ["low", "medium", "high"])
        self.assertEqual(tt.options(db["source"]["properties"]["Status"]), ["to do", "merged", "released"])
        view, = self.server.views.values()      # the default view became the overview; no second one
        by_id = {p["id"]: n for n, p in db["source"]["properties"].items()}
        for listed in (view["configuration"]["properties"], self.server.sent):
            listed = {by_id[c["property_id"]]: c["visible"] for c in listed}
            self.assertEqual([n for n, v in listed.items() if v], FOUR)
            self.assertEqual(set(listed), set(kinds), "every other field is hidden by name, in the request too")
        self.assertEqual((view["name"], view["id"]), ("Overview", self.cfg["notion"]["overview_view_id"]))
        self.assertEqual(self.check("--online")[0], 0)

    def test_a_second_run_finds_it_and_changes_nothing(self):
        for i in range(3):      # so that the page's list and the views are more than one page long
            self.server.add_db(f"Another {i}", {"Name": {"title": {}}})
        db = self.made()
        before = copy.deepcopy((self.server.dbs, self.server.views))
        for where in (("--parent", PAGE), ("--database", db)):
            self.assertIn("nothing to change", self.run_it("setup", *where, "--apply"))
        self.assertEqual(self.server.writes, [])
        self.assertEqual((self.server.dbs, self.server.views), before)

    def test_an_existing_database_gains_only_what_is_missing(self):
        self.cfg["fields"]["short_description"] = "Name"
        self.save()
        db = self.server.add_db("Ours", {"Name": {"title": {}}, "Owner": {"select": {"options": [{"name": "Ada"}]}},
                                         "Effort": {"select": {"options": [{"name": n} for n in ("High", "Low", "Medium")]}}})
        old_props = copy.deepcopy(self.server.dbs[db]["source"]["properties"])
        old_views = copy.deepcopy(self.server.views)
        out = self.run_it("setup", "--database", db)
        self.assertEqual(self.server.writes, [])
        self.assertNotIn("'Owner' (", out)
        self.assertIn("'Code' (rich_text)", out)
        self.run_it("setup", "--database", db, "--apply")
        props = self.server.dbs[db]["source"]["properties"]
        self.assertEqual({n: props[n] for n in old_props}, old_props)
        self.assertEqual({i: self.server.views[i] for i in old_views}, old_views)
        self.assertEqual(set(props) - set(old_props), {n for n in self.cfg["fields"].values() if n not in ("@body", *old_props)})
        self.assertEqual([v["name"] for v in self.server.views.values()], ["Overview", "Default view"])
        self.server.requests.clear()
        out = self.run_it("setup", "--database", db, "--apply")
        self.assertIn("nothing to change", out)
        self.assertEqual(self.server.writes, [])
        # Tasks are filed and numbered there too, where the code is not the title Notion always returns.
        self.cfg.update(json.loads(out.split("config.json takes:")[1]))
        self.save()
        self.assertEqual(self.check("--online")[0], 0)
        for want in ("7F1 ", "7F2 "):
            self.assertTrue(self.run_it(*New.ARGS).startswith(want))
        self.assertEqual(self.server.code(list(self.server.rows)[-1], "Name"), "Dark mode")

    def test_the_statistics_fields_are_added_with_their_description_and_nobody_types_them(self):
        db = self.made()
        self.assertFalse(set(MEASURED.values()) & set(self.server.dbs[db]["source"]["properties"]), "the control: no block")
        self.cfg["statistics_fields"] = dict(MEASURED)
        self.save()
        self.assertTrue(self.run_it(*New.ARGS), "a task is filed before the fields are there")
        self.server.requests.clear()
        self.assertIn("the tracker has no field 'Plan review hours'", self.check("--online")[1])
        self.assertIn("'Tests by phase' (rich_text)", self.run_it("setup", "--database", db))
        self.assertEqual(self.server.writes, [])
        self.run_it("setup", "--database", db, "--apply")
        props = self.server.dbs[db]["source"]["properties"]
        self.assertEqual({f: props[n]["type"] for f, n in MEASURED.items()}, {f: k for f, (k, _) in tt.STATISTICS.items()})
        self.assertEqual({f for f, n in MEASURED.items() if props[n]["description"]}, {f for f in MEASURED if f.endswith("hours")} | {
            "steps_in_order", "lines_of_code_changed", "tokens_used"})
        self.assertIn("added up over everyone", props["Implementation hours"]["description"])
        self.assertEqual(self.check("--online")[0], 0)
        self.assertIn("nobody types it", self.run_it(*New.ARGS, "code_review_hours=3", code=2))

    def test_a_long_text_is_split_where_a_reader_would(self):
        for text, first in (("a line\n" * 200, "a line\n" * 142), ("one step 5m - " * 100, "one step 5m - " * 71), ("word " * 300, "word " * 200),
                            ("x" * 1001, "x" * 1000), ("x" * 1000, "x" * 1000), ("", None)):
            with self.subTest(text[:12]):
                got = [p["text"]["content"] for p in tt.value({"type": "rich_text"}, None, text)["rich_text"]]
                self.assertEqual("".join(got), text)
                self.assertEqual(got[0] if got else None, first)

    def test_a_statistics_field_of_the_wrong_type_or_name_is_a_finding(self):
        self.cfg["statistics_fields"] = {**MEASURED, "plan_review_rounds": "Effort"}
        self.save()
        self.assertIn("two fields are both called 'Effort'", self.run_it("setup", "--parent", PAGE, code=2))
        self.cfg["statistics_fields"] = dict(MEASURED)
        self.save()
        db = self.server.add_db("Ours", {"Code": {"title": {}}, "Plan review hours": {"rich_text": {}}})
        self.assertIn("is a rich_text field, not number", self.run_it("setup", "--database", db, "--apply", code=1))
        self.assertEqual(self.server.writes, [])
        del self.cfg["statistics_fields"]["tests_by_phase"]
        self.save()
        self.assertIn("statistics_fields.tests_by_phase is missing", self.run_it("setup", "--database", db, code=2))

    STEPS = ("Backlog", "In progress", "On hold", "In testing", "Ready", "Live", "Old")

    def test_a_tracker_with_steps_of_its_own_is_mapped_and_not_changed(self):
        for kind in ("status", "select"):
            with self.subTest(kind):
                self.cfg.pop("status_options", None)
                self.save()
                db = self.server.add_db("Ours", {"Code": {"title": {}}, "Status": {kind: {"options": [
                    {"name": n} for n in self.STEPS]}}})
                was = copy.deepcopy(self.server.dbs[db]["source"]["properties"]["Status"])
                self.server.requests.clear()
                err = self.run_it("setup", "--database", db, "--apply", code=1)     # the control: no map
                self.assertIn("has no option 'to do', 'merged', 'released'", err)
                self.assertIn("offers 'Backlog', 'In progress', ", err)
                self.cfg["status_options"] = {"to do": ["In progress", "backlog", "On hold"], "merged": ["Ready", "In testing"],
                                              "released": ["Live"]}
                self.save()
                self.assertIn("offers 'Old', which stand for none", self.run_it("setup", "--database", db, "--apply", code=1))
                self.assertEqual(self.server.writes, [])
                self.cfg["status_options"]["released"].append("Old")
                self.save()
                out = self.run_it("setup", "--database", db, "--apply")
                self.cfg.update(json.loads(out.split("config.json takes:")[1]))
                self.save()
                self.assertEqual(self.check("--online")[0], 0)
                self.run_it(*New.ARGS)
                row = list(self.server.rows.values())[-1]["properties"]["Status"]
                self.assertEqual((row["type"], row[kind]), (kind, {"name": "In progress"}), "the first one named")
                self.assertEqual(self.server.dbs[db]["source"]["properties"]["Status"], was)

    def test_a_title_field_nobody_fills_is_a_finding(self):
        db = self.server.add_db("Ours", {"Name": {"title": {}}})
        self.assertIn("'Name' is the title of every row", self.run_it("setup", "--database", db, "--apply", code=1))
        self.assertEqual(self.server.writes, [])

    def test_a_field_of_the_wrong_type_stops_it_before_it_writes(self):
        for name, spec, says in (("Owner", {"people": {}}, "without an account"),
                                 ("Merged at", {"rich_text": {}}, "is a text field, not date"),
                                 ("Impact", {"select": {"options": [{"name": "low"}]}}, "offers ['low'], not low, medium, high")):
            with self.subTest(name):
                db = self.server.add_db("Ours", {"Code": {"title": {}}, name: spec})
                self.assertIn(says, self.run_it("setup", "--database", db, "--apply", code=1))
                self.assertEqual(self.server.writes, [])

    def test_somebody_elses_overview_is_not_changed(self):
        db = self.made()
        view = self.cfg["notion"]["overview_view_id"]
        self.server.views[view]["configuration"]["properties"].reverse()
        self.cfg["notion"]["overview_view_id"] = self.server.id()
        self.save()
        said = self.run_it("setup", "--database", db, "--apply", code=1)
        self.assertIn("is not the four columns: put its id, " + view, said)
        self.server.views[view]["configuration"]["properties"].reverse()
        self.cfg["statistics_fields"] = MEASURED        # now only fields are missing, and that is what it says
        self.save()
        said = self.run_it("setup", "--database", db, "--apply", code=1)
        self.assertIn("so that the added fields are hidden in it: put its id, " + view, said)
        self.assertNotIn("is not the four columns", said)
        self.assertEqual(self.server.writes, [])
        self.server.views[view]["configuration"]["properties"].reverse()
        self.cfg["notion"]["overview_view_id"] = view       # the control: once it is named, it is repaired
        self.save()
        self.run_it("setup", "--database", db, "--apply")
        self.assertEqual(self.check("--online")[0], 0)

    def test_two_databases_of_the_title_are_not_guessed_between(self):
        for _ in range(2):
            self.server.add_db("Task tracker", {"Name": {"title": {}}})
        self.assertIn("--database", self.run_it("setup", "--parent", PAGE, "--apply", code=1))
        self.assertEqual(self.server.writes, [])

    def test_a_write_notion_does_not_show_is_a_finding(self):
        self.server.on["PATCH /v1/views"] = lambda: (200, {"id": next(iter(self.server.views))}, {})
        self.assertIn("does not show it as written", self.run_it("setup", "--parent", PAGE, "--apply", code=1))

    def test_an_install_without_the_optional_fields_gets_none(self):
        del self.cfg["fields"]["request_link"], self.cfg["fields"]["request_wording"]
        self.save()
        props = self.server.dbs[self.made()]["source"]["properties"]
        self.assertFalse({"Request link", "Request wording"} & set(props))
        self.assertEqual(self.check("--online")[0], 0)


class Codes(Case):
    def next(self, *argv):
        return self.run_it("next", *argv).strip()

    def test_the_number_counts_every_task_of_the_release_and_type(self):
        db = self.made()
        self.assertEqual(self.next("--version", "2.7", "--type", "F"), "7F1")
        for c in ("7F1", "7F2", "7F9", "7F3", "7B40", "17F80", "7F", "7F10x", "MF6", "8F50"):
            self.server.add_row(db, c)
        self.assertEqual(self.next("--version", "2.7", "--type", "F"), "7F10")
        self.assertEqual(self.next("--version", "3.7.2", "--type", "F"), "7F10", "the code holds the minor number only")
        self.assertEqual(self.next("--version", "2.7", "--type", "R"), "7R1")
        self.server.add_row(db, "7F30", archived=True)
        self.assertEqual(self.next("--version", "2.7", "--type", "F"), "7F31", "an archived task keeps its number")
        self.server.add_row(db, "7f33")
        self.assertEqual(self.next("--version", "2.7", "--type", "F"), "7F34", "a code typed in small letters is taken")
        self.server.add_row(db, "XB4")
        self.assertEqual(self.next("--no-release", "--type", "B"), "XB5")
        self.assertEqual(self.server.writes, [])

    def test_a_list_cut_short_is_no_verdict(self):
        db = self.made()
        for n in range(1, 6):
            self.server.add_row(db, f"7F{n}")
        for r, says in (({"results": [], "has_more": False, "request_status": {"type": "incomplete"}}, "cut the list short"),
                        ({"results": [], "has_more": True, "next_cursor": None}, "no cursor")):
            self.server.on["POST /v1/data_sources"] = lambda r=r: (200, r, {})
            self.assertIn(says, self.run_it("next", "--version", "2.7", "--type", "F", code=3))

    def test_what_is_no_version_or_type_is_refused(self):
        self.made()
        for argv in (("--version", "seven", "--type", "F"), ("--version", "2.7", "--type", "X"), ("--type", "F"),
                     ("--version", "2.7", "--no-release", "--type", "F")):
            self.run_it("next", *argv, code=2)
        self.assertEqual(self.server.requests, [])


class New(Case):
    ARGS = ("new", "--version", "2.7", "--type", "F", "short_description=Dark mode")

    def test_it_files_the_task_and_prints_its_code_and_link(self):
        db = self.made()
        self.server.add_row(db, "7F1")
        out = self.run_it(*self.ARGS, "requested_by=Ada, by phone", "impact=HIGH",
                          "request_link=https://example.com/m/1", "request_wording=" + "make it dark, a=b " * 200)
        row = list(self.server.rows)[-1]
        self.assertEqual(out.strip(), f"7F2 {self.server.rows[row]['url']}")
        p = self.server.rows[row]["properties"]
        self.assertEqual(self.server.code(row), "7F2")
        self.assertEqual(p["Target version"]["select"], {"name": "2.7"})
        self.assertEqual(p["Impact"]["select"], {"name": "high"})
        self.assertEqual(p["Status"]["select"], {"name": "to do"})
        self.assertIsNone(p["Merged at"]["date"])
        self.assertEqual(p["Request link"]["url"], "https://example.com/m/1")
        self.assertEqual(self.server.code(row, "Requested by"), "Ada, by phone")
        self.assertEqual(self.server.code(row, "Request wording"), ("make it dark, a=b " * 200).strip())
        self.assertIsNone(p["Owner"]["select"], "what was not given stays empty")
        self.assertEqual(self.server.code(row, "Approved by"), "")
        self.assertEqual(len(self.server.writes), 1)

    def test_a_task_of_no_release_has_no_version(self):
        self.made()
        self.assertTrue(self.run_it("new", "--no-release", "--type", "B", "short_description=x").startswith("XB1 "))
        self.assertIsNone(list(self.server.rows.values())[-1]["properties"]["Target version"]["select"])

    def test_a_code_somebody_else_took_meanwhile_moves_our_task_and_not_theirs(self):
        db = self.made()
        rival = []
        self.server.on["POST /v1/pages"] = once(lambda: rival.append(self.server.add_row(db, "7F1")))
        out = self.run_it(*self.ARGS)
        ours = list(self.server.rows)[-1]
        self.assertEqual(out.strip(), f"7F2 https://www.notion.com/x/7F2-{ours}", "the link is the new code's")
        self.assertEqual((self.server.code(rival[0]), self.server.code(ours)), ("7F1", "7F2"))
        self.assertEqual(len(self.slept), 1, "it waits before it reads the numbers again")

    def test_a_code_that_never_becomes_its_own_is_never_printed(self):
        db = self.made()

        def shadow():
            for r in list(self.server.rows):
                if self.server.rows[r]["url"] and not any(
                        self.server.code(o) == self.server.code(r) for o in self.server.rows if o != r):
                    self.server.add_row(db, self.server.code(r))

        self.server.on["POST /v1/data_sources"] = shadow
        err = self.run_it(*self.ARGS, code=1)
        self.assertIn("could not be read back as the only one", err)
        self.assertIn("https://www.notion.com/x/", err)

    def test_a_task_the_list_does_not_show_yet_is_read_again(self):
        self.made()
        reads = []

        def lag():
            if self.server.rows:
                reads.append(1)
                return (200, {"results": [], "has_more": False}, {}) if len(reads) < 3 else None

        self.server.on["POST /v1/data_sources"] = lag
        self.assertTrue(self.run_it(*self.ARGS).startswith("7F1 "))
        self.assertEqual((len(reads), len(self.server.writes)), (3, 1))

    def test_a_write_without_an_answer_is_unknown_and_not_repeated(self):
        self.made()
        for status in (500, 503, 504):
            self.server.requests.clear()
            self.server.on["POST /v1/pages"] = lambda s=status: (s, {"message": f"busy {TOKEN}"}, {})
            err = self.run_it(*self.ARGS, code=3)
            self.assertIn("UNKNOWN", err)
            self.assertIn("7F1", err)
            self.assertEqual(len(self.server.writes), 1)
        self.server.on["POST /v1/pages"] = lambda: (400, {"message": "no"}, {})      # the control: a plain refusal
        self.assertNotIn("UNKNOWN", self.run_it(*self.ARGS, code=3))

    def test_a_filed_task_whose_check_fails_is_named(self):
        self.made()
        self.server.on["POST /v1/data_sources"] = lambda: (503, {}, {}) if self.server.rows else None
        err = self.run_it(*self.ARGS, code=3)
        self.assertIn("the task is filed at https://www.notion.com/x/", err)

    def test_a_busy_notion_is_asked_again_after_the_time_it_names(self):
        self.made()
        self.server.on["POST /v1/pages"] = once(lambda: (429, {"message": "slow"}, {"Retry-After": "7"}))
        self.assertTrue(self.run_it(*self.ARGS).startswith("7F1 "))
        self.assertEqual(self.slept, [7])
        self.assertEqual(len(self.server.rows), 1)

    def test_what_cannot_be_written_is_refused_before_anything_is(self):
        self.made()
        for bad, says in (("impact=huge", "low, medium, high"), ("status=merged", "no field to give"),
                          ("merged_at=2030-01-31", "not merged"), ("merged_to=main", "not merged"), ("owner=", "FIELD=VALUE"),
                          ("owner=Ada, Ben", "no comma"), ("description=x", "body"), ("code=7F1", "no field to give"),
                          ("target_version=2.8", "no field to give"), ("colour=red", "no field to give"),
                          ("short_description=again", "given twice")):
            with self.subTest(bad):
                self.assertIn(says, self.run_it(*self.ARGS, bad, code=2))
        self.assertIn("short_description", self.run_it(*self.ARGS[:5], code=2))
        self.assertEqual(self.server.writes, [])

    def test_the_token_goes_nowhere_else(self):
        self.made()
        self.server.on["GET /v1/databases"] = lambda: (302, {}, {"Location": f"{tt.API}/elsewhere"})
        self.assertIn("302", self.run_it(*self.ARGS, code=3))
        self.assertNotIn("/elsewhere", [p for _, p in self.server.requests])

    def test_the_token_is_the_one_notion_workspace_resolves(self):
        ctx = self.root / ".claude/skills/notion-workspace"
        cfg = _testkit.read_json(_testkit.FIXTURE_INSTALL / ".claude/skills/notion-workspace/config.json")
        cfg["token"]["path"] = str(self.root / "token")
        _testkit.write_json(ctx / "config.json", cfg)
        db, tt._token = self.made(), None
        self.assertIn("no Notion token", self.run_it(*self.ARGS, code=3))
        (self.root / "token").write_text(TOKEN + "\n")
        self.run_it(*self.ARGS)
        self.assertEqual(self.server.code(list(self.server.rows)[-1]), "7F1", db)


class Check(Case):
    def red(self, says, *argv):
        code, line = self.check(*argv)
        self.assertEqual((code, says in line), (1, True), line)
        return line

    def test_offline_it_judges_config_json_and_says_the_tracker_was_not_read(self):
        code, line = self.check()
        self.assertEqual((code, "NOT read" in line), (0, True), line)
        self.assertEqual(self.server.requests, [])
        self.file.unlink()
        self.assertEqual(self.check()[0], 2)

    def test_the_example_copied_and_not_filled_in_is_refused(self):
        self.cfg = _testkit.read_json(HERE / "config.example.json")
        self.save()
        line = self.red("still the example's")
        for key in ("notion.database_id", "notion.overview_view_id", "tracker.url"):
            self.assertIn(key, line)
        self.cfg["tracker"]["kind"] = "other"
        self.save()
        self.red("other.fields_command is still")

    def test_each_optional_field_may_be_left_out_alone(self):
        whole = copy.deepcopy(self.cfg)
        for leave in ({"request_link"}, {"request_wording"}, {"request_link", "request_wording"}):
            self.cfg = copy.deepcopy(whole)
            for f in leave:
                del self.cfg["fields"][f]
            self.save()
            self.assertEqual(self.check()[0], 0, leave)
        self.cfg = copy.deepcopy(whole)
        self.cfg["fields"]["request_link"] = None
        self.save()
        self.assertEqual(self.check()[0], 0)
        for f in set(tt.FIELDS) - set(tt.OPTIONAL):     # the control: every other one is required
            self.cfg = copy.deepcopy(whole)
            del self.cfg["fields"][f]
            self.save()
            self.red(f"fields.{f} is missing")

    def test_what_config_json_contradicts_is_named(self):
        whole = copy.deepcopy(self.cfg)
        for where, key, v, says in (("fields", "owner", "@body", "can only show a field"),
                                    ("fields", "effort", "Impact", "two fields are both called 'Impact'"),
                                    ("fields", "owner", None, "fields.owner names no field"),
                                    ("fields", "colour", "Colour", "fields.colour is no key"),
                                    ("code", "no_release_prefix", "m1", "capital letters"),
                                    ("tracker", "kind", "paper", "not \"notion\" or \"other\""),
                                    ("tracker", "kind", "other", "there is no `other` object"),
                                    (None, "status_options", {"to do": ["A"], "merged": ["B"]}, "status_options.released is missing"),
                                    (None, "status_options", {"to do": ["A"], "merged": [], "released": ["C"]}, "a list of"),
                                    (None, "status_options", {"to do": ["A", "B"], "merged": ["b"], "released": ["C"]}, "names 'b' twice"),
                                    ("tracker", "url", "the wiki", "not a web address")):
            with self.subTest(says):
                self.cfg = copy.deepcopy(whole)
                (self.cfg[where] if where else self.cfg)[key] = v
                self.save()
                self.red(says)
        self.cfg = whole
        self.save()
        self.assertEqual(self.check()[0], 0)
        _testkit.make_install(self.root)
        self.red("do not list notion-workspace")

    def test_online_every_planted_fault_is_named(self):
        db = self.made()
        props = self.server.dbs[db]["source"]["properties"]
        view = self.server.views[self.cfg["notion"]["overview_view_id"]]
        self.assertEqual(self.check("--online")[0], 0)
        whole = copy.deepcopy((props, view))
        cols = view["configuration"]["properties"]
        for says, plant in (
                ("no field 'Approved by'", lambda: props.pop("Approved by")),
                ("'Merged at' (merged_at) is a link field, not date",
                 lambda: props["Merged at"].update(type="url")),
                ("is a people field", lambda: props["Requested by"].update(type="people")),
                ("not low, medium, high", lambda: props["Effort"]["select"]["options"].append({"name": "huge"})),
                ("no option 'released'", lambda: props["Status"]["select"]["options"].pop()),
                ("offers 'parked', which stand for none of to do, merged, released",
                 lambda: props["Status"]["select"]["options"].append({"name": "parked"})),
                ("'Status' (status) is a text field, not choice or status", lambda: props["Status"].update(type="rich_text")),
                ("the overview shows ['Code', 'Short description', 'Target version', 'Owner', ",
                 lambda: cols[-1].update(visible=True)),
                ("the overview shows ['Short description', 'Code'", lambda: cols.insert(0, cols.pop(1))),
                ("the overview shows []", lambda: view.update(configuration=None)),
                ("view of another database", lambda: view.update(data_source_id="x"))):
            with self.subTest(says):
                plant()
                self.assertIn("NOT CURRENT", self.red(says, "--online"))
                props.clear(), view.clear()
                again = copy.deepcopy(whole)
                props.update(again[0]), view.update(again[1])
                cols = view["configuration"]["properties"]
        self.assertEqual(self.check("--online")[0], 0)

    def test_what_could_not_be_read_is_never_a_pass(self):
        self.made()
        view = self.server.views[self.cfg["notion"]["overview_view_id"]]
        hidden = view["configuration"]["properties"].pop()
        self.red("NO VERDICT: every field is right, and Notion does not say whether the overview hides", "--online")
        view["configuration"]["properties"].append({"property_id": hidden["property_id"]})      # listed, and not said
        self.red("whether the overview hides", "--online")
        view["configuration"]["properties"][-1] = hidden
        self.assertEqual(self.check("--online")[0], 0)
        for status in (401, 403, 404, 500):
            self.server.on["GET /v1/data_sources"] = lambda s=status: (s, {"message": "no"}, {})
            self.assertIn(f"answered {status}", self.red("NO VERDICT", "--online"))
        self.server.on["GET /v1/data_sources"] = lambda: (200, {"nothing": "known"}, {})
        self.red("NO VERDICT: installation/check crashed", "--online")
        self.server.on.clear()
        tt.API = "http://127.0.0.1:9"
        self.red("NO VERDICT: no answer from Notion", "--online")

    def test_a_tracker_in_the_trash_is_never_a_pass(self):
        db = self.made()
        self.server.trashed.add(db)
        self.assertIn("in the trash", self.red("NO VERDICT: Notion answered 404 to POST /v1/data_sources", "--online"))
        self.run_it("setup", "--database", db, "--apply", code=3)
        self.run_it(*New.ARGS, code=3)
        self.server.trashed.clear()
        self.server.dbs[db]["in_trash"] = True
        self.red("the database is in Notion's trash", "--online")
        self.assertEqual(self.server.writes, [])

    def test_another_tracker_is_read_by_its_own_command(self):
        def tracker(doc, code=0):
            self.cfg["other"] = {"fields_command": [sys.executable, "-c",
                                                    f"import sys; print({json.dumps(json.dumps(doc))}); sys.exit({code})"]}
            self.save()

        del self.cfg["notion"]
        self.cfg["tracker"]["kind"] = "other"
        names = {f: n for f, n in self.cfg["fields"].items() if n != "@body"}
        doc = {"fields": {n: {"kind": tt.FIELDS[f][0][0]} for f, n in names.items()}, "overview": FOUR}
        for f in tt.LEVELLED:
            doc["fields"][names[f]]["options"] = ["High", "Low", "Medium"]
        doc["fields"]["Status"]["options"] = ["To do", "Merged", "Released"]
        tracker(doc)
        self.assertEqual(self.check("--online")[0], 0)
        tracker({**doc, "fields": {**doc["fields"], "Status": {"kind": "status", "options": ["To do", "Merged"]}}})
        self.red("'Status' (status) has no option 'released'", "--online")
        tracker({**doc, "overview": FOUR[:3]})
        self.red("NOT CURRENT", "--online")
        tracker({**doc, "overview": None})
        self.red("NO VERDICT: every field is right, and the tracker does not say what the overview shows", "--online")
        tracker({"fields": {n: v for n, v in doc["fields"].items() if n != "Owner"}, "overview": None})
        self.red("NOT CURRENT (version 1): the tracker has no field 'Owner'", "--online")
        for bad in ([], {"fields": {}}, {"fields": {"Code": "text"}, "overview": None}):
            tracker(bad)
            self.red("NO VERDICT: other.fields_command did not print", "--online")
        tracker(doc, code=1)
        self.red("NO VERDICT: other.fields_command exited 1", "--online")
        self.cfg["other"]["fields_command"] = None
        self.save()
        self.assertEqual(self.check()[0], 0)
        self.red("NO VERDICT: other.fields_command is null", "--online")
        self.assertIn("not Notion", self.run_it("next", "--version", "2.7", "--type", "F", code=2))
        self.assertEqual(self.server.requests, [])


class Texts(unittest.TestCase):
    """The two tables a person reads hold the fields and kinds the script holds."""

    def test_the_skill_and_the_guide_name_every_field(self):
        skill = (HERE / "SKILL.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| `(\w+)`( \(optional\))? \|", skill, re.M)
        self.assertEqual([r[0] for r in rows], list(tt.FIELDS))
        self.assertEqual(tuple(r[0] for r in rows if r[1]), tt.OPTIONAL)
        guide = {}
        for fields, kinds in re.findall(r"^\| (`\w+`(?:, `\w+`)*) \| (`.*) \|$",
                                        (HERE / "installation/INSTRUCTION.md").read_text(encoding="utf-8"), re.M):
            for f in re.findall(r"`(\w+)`", fields):
                guide[f] = set(re.findall(r"`(\w+)`", kinds)) - {"status_options"}
        self.assertEqual(guide, {f: set(k) for f, (k, _) in tt.FIELDS.items()})


if __name__ == "__main__":
    unittest.main()
