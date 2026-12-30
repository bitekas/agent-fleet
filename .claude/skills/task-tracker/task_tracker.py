#!/usr/bin/env python3
"""The install's task tracker, where it is a Notion database. Python 3 standard library plus fleetlib.

    task_tracker.py setup (--parent PAGE | --database DB) [--title T] [--apply]
    task_tracker.py next  (--version 2.7 | --no-release) --type F|B|R
    task_tracker.py new   (--version 2.7 | --no-release) --type F|B|R short_description=TEXT [FIELD=VALUE ...]

`setup` makes the database, or completes one that is there; without --apply it
only prints what it would do. `next` prints the next free code and writes nothing.
`new` files a task and prints its code and link. PAGE and DB are an id or a Notion
address. SKILL.md says what every field means; config.json says what the tracker
calls it. installation/check uses config_findings() and online_findings().

What holds it up:

  * SETUP ONLY ADDS. It creates fields that are missing and never changes, renames
    or deletes one that is there, nor its options: a field of the wrong type, or a
    status whose options config.json does not name, is a finding, and then nothing at
    all is written. A view is changed only when this run created its
    database, or config.json names it as the overview.
  * AFTER --apply THE PLAN IS MADE AGAIN from what Notion now returns, and must be
    empty. That is what makes a second run change nothing, and it is measured on
    every run rather than promised here.
  * THE NUMBER IS READ OVER EVERY PAGE of the query, archived tasks included, and an
    answer Notion marks incomplete is no verdict. A maximum over part of the
    tasks is a number somebody already has.
  * `new` HANDS OUT A CODE ONLY AFTER READING IT BACK AS THE ONLY ONE. Notion has no
    unique text field, so two agents can write the same number. An agent that
    finds another task under its code always moves its OWN task, and never argues
    that it was first: the other one may already have given the code to somebody.
    It waits a random moment before it reads the numbers again, or two agents that
    met once would meet at every next number.
  * A WRITE THAT WAS SENT AND NOT ANSWERED IS "UNKNOWN", never "failed": a retry of
    a write that landed files the task twice.
  * THE TOKEN IS THE ONE /notion-workspace RESOLVES. It goes into the request header
    only: no redirect is followed with it, and it is removed from every error text.

Exit codes: 0 done; 1 a finding, which the line names; 2 refused, nothing written;
3 no verdict or an environment fault, the line saying what may have been written.

Notion's API as documented at developers.notion.com for version 2026-12-01, read
2026-12-23: databases, data sources, views, pages, query, request limits. Where a line
says "measured", the API itself answered so on that day.
"""

import argparse
import http.client
import json
import os
import random
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(os.path.realpath(__file__)).parent
FLEET = HERE.parents[2]
sys.path.insert(0, str(FLEET / "lib"))
from fleetlib import DRIFT, EnvironmentFault, FleetError, Refused, configkeys, manifest, paths  # noqa: E402

SKILL = "task-tracker"
API = "https://api.notion.com"      # the tests point this at a local server
API_VERSION = "2026-12-01"
TRIES = 4                           # of a request Notion says it did not take (429, 529)
ROUNDS = 8                          # reads of a new code before giving up

LEVELS = ("low", "medium", "high")
STATUSES = ("to do", "merged", "released")
WHO = ("text", "choice", "choices")
# field -> (the kinds of tracker field that can hold it, the Notion type setup creates)
FIELDS = {
    "code": (("text",), "title"),
    "short_description": (("text",), "rich_text"),
    "description": (("text",), "rich_text"),
    "requested_by": (WHO, "rich_text"),
    "approved_by": (WHO, "rich_text"),
    "owner": (WHO, "select"),
    "acceptance_tester": (WHO, "rich_text"),
    "status": (("choice", "status"), "select"),     # "status": the tracker's own workflow state
    "merged_at": (("date",), "date"),
    "merged_to": (("text", "choice"), "rich_text"),
    "target_version": (("text", "choice"), "select"),
    "complexity": (("choice",), "select"),
    "effort": (("choice",), "select"),
    "impact": (("choice",), "select"),
    "request_link": (("link", "text"), "url"),
    "request_wording": (("text",), "rich_text"),
}
# The fields /process-statistics fills, where an install has it: field -> (the Notion type, its description in Notion).
CLOCK = ("Hours on the clock, with nights, queues and breaks, added up over everyone who worked on it. Do not add this "
         "column up over tickets: a shared test or review counts on each.")
STATISTICS = {
    "engineer_models": ("multi_select", None),
    "engineer_reasoning_effort": ("multi_select", None),
    "plan_writing_hours": ("number", CLOCK),
    "plan_review_hours": ("number", CLOCK),
    "plan_review_rounds": ("number", None),
    "implementation_hours": ("number", CLOCK),
    "code_review_hours": ("number", CLOCK),
    "code_review_rounds": ("number", None),
    "test_queue_hours": ("number", CLOCK),
    "test_running_hours": ("number", CLOCK),
    "tests_by_phase": ("rich_text", None),
    "steps_in_order": ("rich_text", "Every measured step in the order it happened, with how long it took. In brackets is what ran "
                                    "beside a step; 'not measured' is time that no step covers. Times are UTC."),
    "lines_of_code_changed": ("number", "Lines of source code added plus lines removed, without tests, documents and generated files. It is the "
                                        "difference from the first step to the last, not the sum of the steps. The notes have the parts."),
    "tokens_used": ("number", "All tokens of the engineers, the experts, the security reviewers and their helpers from the first step to the last: new input, "
                              "written to the cache, read from the cache, and output. The notes have the parts."),
    "waiting_for_people_hours": ("number", CLOCK),
    "waiting_for_people_working_hours": ("number", CLOCK),
    "measurement_notes": ("rich_text", None),
}
MAY_SHRINK = ("lines_of_code_changed", "tokens_used")
LEVELLED = ("complexity", "effort", "impact")
OPTIONAL = ("request_link", "request_wording")
OVERVIEW = ("code", "short_description", "target_version", "owner")
BODY = "@body"
KINDS = {"title": "text", "rich_text": "text", "select": "choice", "multi_select": "choices",
         "date": "date", "url": "link"}
VIEW = "Overview"


class Finding(FleetError):
    """Something is there and is not as it should be (exit 1)."""
    exit_code = DRIFT


# ---------------------------------------------------------------- config.json

def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Refused(f"{path} cannot be read ({type(e).__name__}: {e})") from None


def config_file():
    return paths.skill_context(SKILL) / "config.json"


def config():
    path = config_file()
    if not path.exists():
        raise Refused(f"no {path}: the task tracker is not installed here (installation/INSTRUCTION.md)")
    return read_json(path)


def mapped(cfg):
    """{field: the tracker's name for it}, without the optional ones the install leaves out."""
    return {f: n for f, n in cfg["fields"].items() if not f.startswith("_") and n is not None}


def statistics_names(cfg):
    """{statistics field: the tracker's name for it}; empty where the install does not measure."""
    return {f: n for f, n in (cfg.get("statistics_fields") or {}).items() if not f.startswith("_")}


def steps(cfg):
    """{each of STATUSES: the tracker's options that stand for it, the one to write first}."""
    return {s: (cfg.get("status_options") or {}).get(s) or [s] for s in STATUSES}


def config_findings(cfg, ids=True):
    """What is wrong in config.json by itself. `ids=False` leaves out the tracker's own
    address and ids, which `setup` is run to learn."""
    example = read_json(HERE / "config.example.json")
    if not isinstance(cfg, dict):
        return ["it is not a JSON object"]
    missing, unknown = configkeys.compare(example, cfg)
    loose = {f"fields.{f}" for f in OPTIONAL}   # each may be left out without the other
    found = [f"{k} is missing" for k in missing if k not in loose] + [f"{k} is no key of this skill" for k in unknown]
    if found:
        return found
    kind = cfg["tracker"]["kind"]
    if kind not in ("notion", "other"):
        return [f"tracker.kind is {kind!r}, not \"notion\" or \"other\""]
    if kind not in cfg:
        found.append(f"tracker.kind is {kind!r} and there is no `{kind}` object")
    elif kind == "other":
        cmd = cfg["other"]["fields_command"]
        if cmd is not None and not (isinstance(cmd, list) and cmd and all(isinstance(a, str) and a for a in cmd)):
            found.append("other.fields_command is neither null nor a list of a program and its arguments")
        elif cmd == example["other"]["fields_command"]:
            found.append("other.fields_command is still the example's")
    elif ids:
        found += [f"notion.{k} is still the example's" for k in ("database_id", "overview_view_id")
                  if cfg["notion"][k] == example["notion"][k]]
    if ids and not re.match(r"https?://\S+$", str(cfg["tracker"]["url"])):
        found.append("tracker.url is not a web address")
    elif ids and cfg["tracker"]["url"] == example["tracker"]["url"]:
        found.append("tracker.url is still the example's")
    if not re.fullmatch(r"[A-Z]{1,3}", str(cfg["code"]["no_release_prefix"])):
        found.append("code.no_release_prefix is not one to three capital letters")
    lists = [v for s, v in cfg.get("status_options", {}).items() if not s.startswith("_")]
    if not all(isinstance(v, list) and v and all(isinstance(o, str) and o.strip() for o in v) for v in lists):
        found.append("status_options does not give each status a list of the tracker's option names")
    else:
        every = [o.lower() for v in lists for o in v]
        found += [f"status_options names {o!r} twice" for o in sorted({o for o in every if every.count(o) > 1})]
    names = {f: n for f, n in cfg["fields"].items() if not f.startswith("_")}
    for f, n in names.items():
        if n is None and f in OPTIONAL:
            continue
        if not isinstance(n, str) or not n.strip():
            found.append(f"fields.{f} names no field of the tracker")
        elif n == BODY and f in OVERVIEW:
            found.append(f"fields.{f} is {BODY}, and the overview can only show a field")
    measured = statistics_names(cfg)
    found += [f"statistics_fields.{f} names no field of the tracker" for f, n in measured.items()
              if not isinstance(n, str) or not n.strip() or n == BODY]
    if measured and kind != "notion":
        found.append("statistics_fields is only for a Notion tracker: /process-statistics writes to no other")
    used = [n for n in [*names.values(), *measured.values()] if n not in (None, BODY)]
    found += [f"two fields are both called {n!r}" for n in sorted({str(n) for n in used if used.count(n) > 1})]
    if kind == "notion" and "notion-workspace" not in manifest.load(paths.install_root())["skills"]:
        found.append("tracker.kind is \"notion\" and the install's skills do not list notion-workspace, "
                     "whose token is the one used")
    return found


def checked(ids=True):
    """config.json of a Notion tracker, or the reason no command here can work with it."""
    cfg = config()
    found = config_findings(cfg, ids)
    if found:
        raise Refused(f"{config_file()}: " + "; ".join(found))
    if cfg["tracker"]["kind"] != "notion":
        raise Refused("this tracker is not Notion, so no command here writes to it: use its own skill or tool "
                      "(SKILL.md section 5; to set it up, installation/INSTRUCTION.md)")
    return cfg


# ------------------------------------------------------------------ Notion's API

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the token on to wherever a redirect points."""

    def redirect_request(self, *a):
        return None


_open = urllib.request.build_opener(_NoRedirect).open
_sleep = time.sleep
_token = None


def token():
    global _token
    if _token is None:
        check = FLEET / ".claude/skills/notion-workspace/installation/check"
        p = subprocess.run([sys.executable, str(check), "--token-path"], capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            raise EnvironmentFault("no Notion token: " + (p.stderr or p.stdout).strip())
        try:
            text = Path(p.stdout.strip()).read_text(encoding="utf-8").strip()
        except (OSError, ValueError) as e:
            raise EnvironmentFault(f"the Notion token file cannot be read ({type(e).__name__})") from None
        if not re.fullmatch(r"[\x21-\x7e]+", text):
            raise EnvironmentFault("the Notion token file does not hold one token")
        _token = text
    return _token


def call(method, path, body=None):
    """One request. Raises EnvironmentFault, saying when a write may have landed."""
    writes = method != "GET" and not path.split("?")[0].endswith("/query")
    unknown = " It is UNKNOWN whether this was written: look before trying again." if writes else ""
    data = None if body is None else json.dumps(body).encode()
    for left in range(TRIES, 0, -1):
        req = urllib.request.Request(API + path, data=data, method=method, headers={
            "Authorization": f"Bearer {token()}", "Notion-Version": API_VERSION, "Content-Type": "application/json"})
        try:
            with _open(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            with e:
                try:
                    said = json.load(e).get("message", "")
                except (ValueError, AttributeError, OSError):
                    said = ""
            if e.code in (429, 529) and left > 1:   # not taken, so asking again writes nothing twice
                wait = e.headers.get("Retry-After") or ""
                _sleep(min(int(wait), 60) if wait.isdigit() else 5)
                continue
            why = {401: " (the token is refused)",
                   403: " (the integration lacks a capability: it reads, inserts and updates content)",
                   404: " (it does not exist, is in the trash, or is not shared with the integration)"}.get(e.code, "")
            said = str(said).replace(token(), "[token]")[:300]
            fault = EnvironmentFault(f"Notion answered {e.code} to {method} {path.split('?')[0]}{why}: {said}"
                                     + (unknown if e.code >= 500 and e.code != 529 else ""))
            fault.status = e.code
            raise fault from None
        except (OSError, http.client.HTTPException, ValueError) as e:
            never_sent = isinstance(getattr(e, "reason", None), (ConnectionRefusedError, socket.gaierror))
            raise EnvironmentFault(f"no answer from Notion to {method} {path.split('?')[0]} ({type(e).__name__})."
                                   + ("" if never_sent else unknown)) from None


def pages(method, path, body=None):
    """Every result of a paginated call. One page short is a fault, never a shorter list."""
    out, cursor = [], None
    while True:
        if method == "GET":
            here = path + (("&" if "?" in path else "?") + "start_cursor=" + urllib.parse.quote(cursor) if cursor else "")
            r = call("GET", here)
        else:
            r = call(method, path, {**body, **({"start_cursor": cursor} if cursor else {})})
        out += r["results"]
        if (r.get("request_status") or {}).get("type") == "incomplete":
            raise EnvironmentFault("Notion cut the list short (request_status incomplete), so it proves nothing")
        if not r.get("has_more"):
            return out
        cursor = r.get("next_cursor")
        if not cursor:
            raise EnvironmentFault("Notion says there is more and gives no cursor, so the list proves nothing")


def an_id(text):
    """The id in a Notion id or address (its last 32 hexadecimal digits before any `?`)."""
    m = re.search(r"([0-9a-f]{32})/?$", re.split(r"[?#]", text)[0].replace("-", "").lower())
    if not m:
        raise Refused(f"{text!r} holds no Notion id")
    h = m.group(1)
    return "-".join((h[:8], h[8:12], h[12:16], h[16:20], h[20:]))


def database(db_id):
    """(the database, its one data source). A data source's `properties` is the schema.

    It reads one task too. A tracker whose page is in Notion's trash still answers for its
    fields and its views, with `in_trash` false, and only its tasks are gone (measured
    2026-12-23): without this read, that tracker passes installation/check --online."""
    db = call("GET", f"/v1/databases/{db_id}")
    if db.get("in_trash"):
        raise Finding("the database is in Notion's trash")
    sources = db.get("data_sources") or []
    if len(sources) != 1:
        raise Finding(f"the database holds {len(sources)} data sources, and a task tracker is exactly one")
    call("POST", f"/v1/data_sources/{sources[0]['id']}/query", {"page_size": 1})
    return db, call("GET", f"/v1/data_sources/{sources[0]['id']}")


def options(prop):
    return [o["name"] for o in (prop.get(prop["type"]) or {}).get("options") or []]


def seen(source):
    """The live fields, in the shape a tracker's own fields_command prints."""
    return {n: {"kind": KINDS.get(p["type"], p["type"]), "options": options(p)}
            for n, p in source["properties"].items()}


def columns(view, source):
    """(names the view shows, in order; names it says nothing about)."""
    props = source["properties"]
    by_id = {**{n: n for n in props}, **{urllib.parse.unquote(p["id"]): n for n, p in props.items()}}
    shown, said = [], set()
    for c in (view.get("configuration") or {}).get("properties") or []:
        name = by_id.get(urllib.parse.unquote(c["property_id"]))
        if name is None or not isinstance(c.get("visible"), bool):
            continue
        said.add(name)
        if c["visible"]:
            shown.append(name)
    return shown, [n for n in props if n not in said]


# ---------------------------------------------------------------- is it as it should be

def field_findings(cfg, live):
    """(fields the tracker lacks, what is wrong with those it has). `live` as seen() gives it."""
    absent, wrong = [], []
    for f, name in mapped(cfg).items():
        if name == BODY:
            continue
        have = live.get(name)
        if have is None:
            absent.append(f)
        elif have["kind"] not in FIELDS[f][0]:
            wrong.append(f"{name!r} ({f}) is a {have['kind']} field, not {' or '.join(FIELDS[f][0])}"
                         + (", and it cannot hold the plain name of somebody without an account"
                            if have["kind"] in ("people", "created_by", "last_edited_by") else ""))
        elif f in LEVELLED and sorted(o.lower() for o in have.get("options") or []) != sorted(LEVELS):
            wrong.append(f"{name!r} ({f}) offers {have.get('options') or 'nothing'}, not {', '.join(LEVELS)}")
        elif f == "status":
            offered, named = have.get("options") or [], [o for v in steps(cfg).values() for o in v]
            lacks = [o for o in named if o.lower() not in [x.lower() for x in offered]]
            loose = [o for o in offered if o.lower() not in [x.lower() for x in named]]
            if lacks:
                wrong.append(f"{name!r} (status) has no option {', '.join(map(repr, lacks))}")
            if loose:
                wrong.append(f"{name!r} (status) offers {', '.join(map(repr, loose))}, which stand for none of "
                             f"{', '.join(STATUSES)}: name each in status_options")
    return absent, wrong


def notion_findings(cfg, source):
    """field_findings, and the one thing only Notion has: a title field that every row carries."""
    absent, wrong = field_findings(cfg, seen(source))
    title = next(n for n, p in source["properties"].items() if p["type"] == "title")
    if title not in [mapped(cfg)[f] for f in OVERVIEW]:
        wrong.append(f"{title!r} is the title of every row and is none of the four fields the overview shows, so each "
                     "task would stay untitled: map one of them to it in config.json, such as short_description")
    return absent, wrong


def statistics_findings(cfg, source):
    """field_findings for the statistics fields. Apart from it, because `new` files a task without them."""
    absent, wrong = [], []
    for f, name in statistics_names(cfg).items():
        have = source["properties"].get(name)
        if have is None:
            absent.append(f)
        elif have["type"] != STATISTICS[f][0]:
            wrong.append(f"{name!r} ({f}) is a {have['type']} field, not {STATISTICS[f][0]}")
    return absent, wrong


def overview_findings(cfg, shown):
    want = [mapped(cfg)[f] for f in OVERVIEW]
    return [] if shown == want else [f"the overview shows {shown}, not {want}"]


def online_findings(cfg):
    """What is wrong in the live tracker. Raises EnvironmentFault when it cannot be told."""
    if cfg["tracker"]["kind"] == "notion":
        _, source = database(cfg["notion"]["database_id"])
        absent, wrong = (a + b for a, b in zip(notion_findings(cfg, source), statistics_findings(cfg, source)))
        view = call("GET", f"/v1/views/{cfg['notion']['overview_view_id']}")
        if view.get("data_source_id") != source["id"]:
            raise Finding("notion.overview_view_id is a view of another database")
        shown, unsaid = columns(view, source)
    else:
        (live, shown), unsaid = other_tracker(cfg), []
        absent, wrong = field_findings(cfg, live)
    found = [f"the tracker has no field {({**mapped(cfg), **statistics_names(cfg)})[f]!r} ({f})" for f in absent] + wrong
    if shown is not None:
        found += overview_findings(cfg, shown)
    if not found and unsaid:    # a field added since the view was last written; writing it again lists every field
        raise EnvironmentFault(f"every field is right, and Notion does not say whether the overview hides {unsaid}: "
                               "run `task_tracker.py setup` with --apply again, which hides what is not one of the four")
    if not found and shown is None:
        raise EnvironmentFault("every field is right, and the tracker does not say what the overview shows: "
                               "a person opens it and compares it with SKILL.md section 4")
    return found


def other_tracker(cfg):
    """(fields, overview columns or None) as other.fields_command prints them."""
    cmd = cfg["other"]["fields_command"]
    if cmd is None:
        raise EnvironmentFault("other.fields_command is null, so nothing here can read this tracker: a person opens it "
                               "and compares its fields with installation/INSTRUCTION.md section 3")
    try:
        p = subprocess.run(cmd, cwd=paths.install_root(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=120)
        doc = json.loads(p.stdout) if p.returncode == 0 else None
        if doc is None:
            raise EnvironmentFault(f"other.fields_command exited {p.returncode}: {p.stderr.strip()[-300:]}")
        live, shown = doc["fields"], doc["overview"]
        if not all(isinstance(v["kind"], str) and isinstance(v.get("options", []), list) for v in live.values()) \
                or not (shown is None or isinstance(shown, list)):
            raise ValueError("a field or the overview has another shape")
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError, AttributeError) as e:
        raise EnvironmentFault(f"other.fields_command did not print the tracker's fields ({type(e).__name__}: {e}); "
                               "installation/INSTRUCTION.md section 3 gives the shape") from None
    return live, shown


# ------------------------------------------------------------------------- setup

def new_property(cfg, field):
    if field in STATISTICS:
        kind, says = STATISTICS[field]
        return {kind: {}, **({"description": says} if says else {})}
    names = LEVELS if field in LEVELLED else [o for v in steps(cfg).values() for o in v] if field == "status" else ()
    return {FIELDS[field][1]: {"options": [{"name": o} for o in names]} if names else {}}


def view_body(cfg, source):
    """The four columns shown, in order, and every other field hidden by name. Notion hides a field
    the request leaves out too (measured 2026-12-23); naming it is the documented way."""
    props, want = source["properties"], [mapped(cfg)[f] for f in OVERVIEW]
    return {"name": VIEW, "configuration": {"type": "table", "properties":
            [{"property_id": props[n]["id"], "visible": True} for n in want]
            + [{"property_id": p["id"], "visible": False} for n, p in props.items() if n not in want]}}


def views(db_id):
    return [call("GET", f"/v1/views/{v['id']}") for v in pages("GET", f"/v1/views?database_id={db_id}&page_size=100")]


def plan(cfg, db_id, ours=None):
    """(fields to add, the overview or None, whether it must be written, findings) for a database that is there."""
    _, source = database(db_id)
    absent, wrong = (a + b for a, b in zip(notion_findings(cfg, source), statistics_findings(cfg, source)))
    ours = ours or cfg.get("notion", {}).get("overview_view_id")
    every = views(db_id)
    view = next((v for v in every if v["id"] == ours), None) or next((v for v in every if v.get("name") == VIEW), None)
    shown, unsaid = columns(view, source) if view else ([], [])
    write = bool(absent or unsaid) or view is None or bool(overview_findings(cfg, shown))
    if write and view and view["id"] != ours:
        why = "is not the four columns" if overview_findings(cfg, shown) else "has to be written again, so that the added fields are hidden in it"
        wrong.append(f"the view {VIEW!r} is there and {why}: put its id, {view['id']}, in "
                     "notion.overview_view_id to let setup change it, or rename it and setup makes its own")
    return absent, view, write, wrong


def find_database(page, title):
    """The database called `title` directly on the page, or None. This is what a second run finds."""
    hits = [b["id"] for b in pages("GET", f"/v1/blocks/{page}/children?page_size=100")
            if b["type"] == "child_database" and b["child_database"]["title"] == title and not b.get("in_trash")]
    if len(hits) > 1:
        raise Finding(f"the page holds {len(hits)} databases called {title!r}: name the one with --database")
    return hits[0] if hits else None


def setup(args):
    cfg = checked(ids=False)
    names = {f: n for f, n in {**mapped(cfg), **statistics_names(cfg)}.items() if n != BODY}
    types = {f: (FIELDS[f][1] if f in FIELDS else STATISTICS[f][0]) for f in names}
    label = lambda f: f"{names[f]!r} ({types[f] if f != 'code' or not db_id else 'rich_text'})"  # noqa: E731
    page = an_id(args.parent) if args.parent else None
    db_id = an_id(args.database) if args.database else find_database(page, args.title)
    ours = None
    if db_id is None:
        print(f"create the database {args.title!r} on the page, with the fields " + ", ".join(map(label, names)))
        print(f"make its table the view {VIEW!r}: " + ", ".join(mapped(cfg)[f] for f in OVERVIEW))
        if not args.apply:
            print("NOTHING WAS WRITTEN. Run it again with --apply to do this.")
            return
        db_id = call("POST", "/v1/databases", {
            "parent": {"type": "page_id", "page_id": page}, "title": [{"text": {"content": args.title}}],
            "initial_data_source": {"properties": {names[f]: new_property(cfg, f) for f in names}}})["id"]
        first = views(db_id)
        ours = first[0]["id"] if len(first) == 1 else None
    absent, view, write, wrong = plan(cfg, db_id, ours)
    if wrong:
        raise Finding("nothing was written to this database: " + "; ".join(wrong)
                      + ". Repair the field in Notion, or map it to another name in config.json")
    if absent and not ours:
        print("add the fields " + ", ".join(map(label, absent)))
    if write and not ours:
        print(f"{'change' if view else 'add'} the view {VIEW!r}: " + ", ".join(mapped(cfg)[f] for f in OVERVIEW))
    if not write:
        print("nothing to change: every field and the overview are there")
    elif not args.apply:
        print("NOTHING WAS WRITTEN. Run it again with --apply to do this.")
        return
    else:
        _, source = database(db_id)
        if absent:
            # A database has one title field and keeps its own, so an added code is plain text.
            call("PATCH", f"/v1/data_sources/{source['id']}", {"properties": {
                names[f]: {"rich_text": {}} if f == "code" else new_property(cfg, f) for f in absent}})
            _, source = database(db_id)
        body = view_body(cfg, source)
        if view:
            view = call("PATCH", f"/v1/views/{view['id']}", body)
        else:
            view = call("POST", "/v1/views", {"database_id": db_id, "data_source_id": source["id"], "type": "table",
                                              "position": {"type": "start"}, **body})
        absent, view, write, wrong = plan(cfg, db_id, view["id"])
        if absent or write or wrong:
            left = [names[f] for f in absent] + wrong + (["the overview"] if write else [])
            raise Finding(f"written, and Notion does not show it as written: {', '.join(left)}. Look at the database")
        print("WRITTEN, and read back")
    db, _ = database(db_id)
    print("config.json takes:")
    print(json.dumps({"tracker": {"kind": "notion", "url": db.get("url")},
                      "notion": {"database_id": db_id, "overview_view_id": view["id"]}}, indent=2))


# --------------------------------------------------------------------- next and new

def prefix(cfg, args):
    if args.no_release:
        return cfg["code"]["no_release_prefix"] + args.type
    m = re.fullmatch(r"\d+\.(\d+)(\.\d+)*", args.version)
    if not m:
        raise Refused(f"--version {args.version!r} is not a version like 2.7")
    return m.group(1) + args.type


def holders(cfg, source, pre):
    """{number: [the ids of the tasks holding that code]} for one release and type."""
    name = mapped(cfg)["code"]
    kind = source["properties"][name]["type"]
    rows = pages("POST", f"/v1/data_sources/{source['id']}/query?filter_properties={urllib.parse.quote(name)}",
                 {"filter": {"property": name, kind: {"starts_with": pre}}, "page_size": 100, "archive_status": "all"})
    out = {}
    for row in rows:
        if name not in row["properties"]:
            raise EnvironmentFault(f"Notion returned a task without its {name!r}, so the numbers cannot be read")
        text = "".join(t["plain_text"] for t in row["properties"][name][kind]).strip()
        m = re.fullmatch(re.escape(pre) + r"(\d+)", text, re.I)    # one typed by hand as 7f3 is 7F3, taken
        if m:
            out.setdefault(int(m.group(1)), []).append(row["id"])
    return out


def after(held):
    return max(held, default=0) + 1


def pieces(text, most=1000):
    """The text in parts that Notion takes: it refuses more than 2000 characters in one, and may count an emoji twice.
    Cut after a whole line where one ends, else between two entries joined by ' - ', else between two words."""
    out = []
    while len(text) > most:
        cut = next((at + len(mark) for mark in ("\n", " - ", " ") if (at := text.rfind(mark, 0, most)) > 0), most)
        out.append(text[:cut])
        text = text[cut:]
    return out + [text] * bool(text)


def value(prop, field, text):
    """The text, as Notion takes it for a field of this type."""
    kind = prop["type"]
    if kind in ("title", "rich_text"):
        return {kind: [{"text": {"content": p}} for p in pieces(text)]}
    if kind == "multi_select":
        return {kind: [{"name": n.strip()} for n in text.split(",") if n.strip()]}
    if kind in ("select", "status"):
        if field in LEVELLED and text.lower() not in LEVELS:
            raise Refused(f"{field} is {', '.join(LEVELS)}, not {text!r}")
        text = next((o for o in options(prop) if o.lower() == text.lower()), text)
        if "," in text:
            raise Refused(f"{field}: a choice in Notion holds no comma: {text!r}")
        return {kind: {"name": text}}
    return {kind: text}


def given(cfg, args):
    out = {}
    for pair in args.fields:
        f, eq, text = pair.partition("=")
        if not eq or not text.strip():
            raise Refused(f"{pair!r} is not FIELD=VALUE; a value nobody knows yet is left out")
        if f in STATISTICS:
            raise Refused(f"{f} is measured by /process-statistics, and nobody types it")
        givable = [x for x in FIELDS if x not in ("code", "target_version", "status", "merged_at", "merged_to")]
        if f not in givable or f in out:
            raise Refused(f"{f!r} is given twice or is no field to give: the code and the version come from --version "
                          "or --no-release, and a new task is \"to do\" and not merged. The others: " + ", ".join(givable))
        if mapped(cfg).get(f, BODY) == BODY:
            raise Refused(f"{f} is not a field of this tracker: write it in the task's body once it is filed")
        out[f] = text.strip()
    if "short_description" not in out:
        raise Refused("short_description=TEXT is missing")
    if not args.no_release:
        out["target_version"] = args.version
    if mapped(cfg)["status"] != BODY:
        out["status"] = steps(cfg)["to do"][0]
    return out


def tasks(cfg):
    _, source = database(cfg["notion"]["database_id"])
    absent, wrong = notion_findings(cfg, source)
    if absent or wrong:
        raise Finding("the tracker is not as config.json says, and nothing was written: "
                      + "; ".join([f"no field {mapped(cfg)[f]!r}" for f in absent] + wrong))
    return source


def next_code(args):
    cfg = checked()
    pre = prefix(cfg, args)
    print(f"{pre}{after(holders(cfg, tasks(cfg), pre))}")


def new(args):
    cfg = checked()
    pre, values = prefix(cfg, args), given(cfg, args)
    source = tasks(cfg)
    names, props = mapped(cfg), source["properties"]
    code = lambda n: {names["code"]: value(props[names["code"]], "code", f"{pre}{n}")}  # noqa: E731
    body = {names[f]: value(props[names[f]], f, v) for f, v in values.items()}
    n = after(holders(cfg, source, pre))
    try:
        task = call("POST", "/v1/pages", {"parent": {"type": "data_source_id", "data_source_id": source["id"]},
                                          "properties": {**body, **code(n)}})
    except EnvironmentFault as e:
        raise EnvironmentFault(f"{e} (the code it was given is {pre}{n})") from None
    where = task.get("url") or task["id"]
    try:
        for _ in range(ROUNDS):
            here = holders(cfg, source, pre).get(n, [])
            if here == [task["id"]]:
                print(f"{pre}{n} {where}")
                return
            _sleep(random.uniform(0.2, 2))
            if any(i != task["id"] for i in here):
                n = after(holders(cfg, source, pre))
                task = call("PATCH", f"/v1/pages/{task['id']}", {"properties": code(n)})
                where = task.get("url") or where    # Notion writes the title, here the code, into the address
    except EnvironmentFault as e:
        raise EnvironmentFault(f"the task is filed at {where}, and its code is not settled: {e} "
                               "Give nobody its code before you have read it as the only one") from None
    raise Finding(f"the task is filed at {where}, and its code {pre}{n} could not be read back as the only one: "
                  "give it a free one by hand (`next` prints it)")


def main(argv=None):
    ap = argparse.ArgumentParser(description="The install's task tracker, where it is a Notion database.")
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("setup")
    where = s.add_mutually_exclusive_group(required=True)
    where.add_argument("--parent", metavar="PAGE")
    where.add_argument("--database", metavar="DB")
    s.add_argument("--title", default="Task tracker")
    s.add_argument("--apply", action="store_true")
    s.set_defaults(run=setup)
    for name, run in (("next", next_code), ("new", new)):
        s = sub.add_parser(name)
        what = s.add_mutually_exclusive_group(required=True)
        what.add_argument("--version")
        what.add_argument("--no-release", action="store_true")
        s.add_argument("--type", choices=("F", "B", "R"), required=True)
        if name == "new":
            s.add_argument("fields", nargs="*", metavar="FIELD=VALUE")
        s.set_defaults(run=run)
    args = ap.parse_args(argv)
    try:
        args.run(args)
    except FleetError as e:
        print({1: "FINDING", 2: "REFUSED"}.get(e.exit_code, "NO VERDICT") + f": {e}", file=sys.stderr)
        return e.exit_code
    except (LookupError, TypeError, AttributeError, ValueError) as e:   # an answer of a shape nobody documented
        print(f"NO VERDICT: Notion's answer cannot be read ({type(e).__name__}: {e}); if this was a write, look "
              "before trying again: it may have landed", file=sys.stderr)
        return EnvironmentFault.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
