#!/usr/bin/env python3
"""The web server of the statistics page. It runs in the container that database_container.py makes, and only reads.

    dashboard.py serve --folder FOLDER --socket FILE

FOLDER holds statistics.sqlite3, the newest hourly backup, settings.json, and, where an install has them, its own logo and font in
look/. All of it comes from the host and is read only here. The server answers on one socket file and on nothing else.

HOW A REQUEST COMES IN, AND WHAT IS BELIEVED
  device -> Tailscale on the host -> a socket file on the host -> the container -> here. Tailscale says who asks: it writes the name
  and the address itself and throws away what the browser wrote there. The socket on the host stands in a folder that only our user can
  enter, so nobody else can write these two lines.
  * WHO MAY OPEN IT stands in the settings, each person with the addresses of his devices. A name alone is not enough, and nobody named
    means that nobody gets in. Each of the two has to come exactly once, and an address is compared as an address.
  * A REQUEST THAT ANOTHER WEBSITE CAUSED gets nothing, except for opening the page itself.
  * EVERY VALUE IS CHECKED BEFORE ANYTHING IS READ. An agent, a version or a ticket that is not there is refused.
  * THE LOG holds the time, the address without its parameters, the number of the answer and the reason of a refusal. No names, no
    codes, no texts: whoever reads the log of a server should not learn who looked at what.

WHAT IT MUST NOT BE ABLE TO DO is kept by its service and not by this file: no network, no writing, no way to the database server. One
part is looked at here, because it fails without a word: some containers ignore `PrivateNetwork`. So the server tries to open a
connection when it starts, and does not serve when it can.

A NEW FILE IS READ BESIDE THE OLD NUMBERS, which go on answering until the new ones are complete. Nothing is stored.
"""
import argparse
import contextlib
import gzip
import hashlib
import html
import http.server
import ipaddress
import json
import os
import re
import socket
import socketserver
import sys
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

HERE = Path(os.path.realpath(__file__)).parent
sys.path.insert(0, str(HERE))
import dashboard_numbers  # noqa: E402
import process_statistics as ps  # noqa: E402
import store  # noqa: E402

NUMBERS, SETTINGS, LOOK = "statistics.sqlite3", "settings.json", "look"
AT_ONCE = 4             # requests that are answered at the same time; the others wait
LOOK_SECONDS = 30       # between two looks for a new file
SLOW_SECONDS = 15       # a browser that says or takes nothing for so long is let go
MOST_POINTS = 9000      # of one machine: 30 days with a look every 5 minutes, and some
NAME, ADDRESS = "Tailscale-User-Login", "X-Forwarded-For"
PAGES = {"/": ("page.html", "text/html; charset=utf-8"), "/page.css": ("page.css", "text/css; charset=utf-8"),
         "/page.js": ("page.js", "text/javascript; charset=utf-8")}
# Which page this is. The page knows it from its own first line, and every answer says it: a tab from before an upgrade sees that the answers aren't for it any more.
MARK = hashlib.sha256(b"".join((HERE / "dashboard" / name).read_bytes() for name, _ in PAGES.values())).hexdigest()[:12]
KINDS_OF_LOOK = {".svg": "image/svg+xml", ".woff2": "font/woff2", ".css": "text/css; charset=utf-8"}
RULES = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; require-trusted-types-for 'script'; trusted-types page")
ALWAYS = (("Content-Security-Policy", RULES), ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
          ("Cache-Control", "no-store"), ("Cross-Origin-Opener-Policy", "same-origin"), ("Cross-Origin-Resource-Policy", "same-origin"),
          ("Permissions-Policy", "camera=(), geolocation=(), microphone=()"))
FILTERS = ("agent", "version", "ticket")
# The parameters of each address: those that have to be there, and those that may.
ASKED = {"/start": ((), ()), "/numbers": (("from", "to"), FILTERS), "/behind": (("number", "from", "to"), ("part", *FILTERS)), "/ticket": (("code",), ()),
         "/machines": (("from", "to"), ("points",)), "/health": ((), ())}


class Refused(Exception):
    """An answer that is no numbers: its number, and a reason that names nobody."""

    def __init__(self, status, why, body=None):
        super().__init__(why)
        self.status, self.why, self.body = status, why, body


def network_is_there():
    """Whether this process could open a connection to anywhere."""
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.socket(family, socket.SOCK_STREAM).close()
            return True
        except OSError:
            continue
    return False


def one_address(text):
    """An address as an address: the same one in two spellings is the same, and one of version 4 inside version 6 is that of version 4.
    One with a zone (fe80::1%any text) is none here: Tailscale never writes one, and the text after it would be somebody's own words."""
    try:
        found = ipaddress.ip_address(text)
    except ValueError:
        return None
    return None if getattr(found, "scope_id", None) else getattr(found, "ipv4_mapped", None) or found


class Folder:
    """The numbers and the settings, always the newest that could be read."""

    def __init__(self, folder):
        self.folder, self.numbers, self.state, self.lock = Path(folder), None, "loading", threading.Lock()
        self.seen, self.settings_seen, self.settings, self.read_at = None, None, None, None

    def mark(self, name):
        try:
            s = os.stat(self.folder / name)
            return s.st_ino, s.st_mtime_ns, s.st_size
        except OSError:
            return None

    def now_settings(self):
        """Looked at with every request, so whoever is taken off the list is out at once. Settings that can't be read let nobody in."""
        mark = self.mark(SETTINGS)
        with self.lock:
            if mark != self.settings_seen:
                try:
                    settings = json.loads((self.folder / SETTINGS).read_text(encoding="utf-8"))
                    self.settings = settings if isinstance(settings, dict) and isinstance(settings.get("may_open"), dict) else None
                except (OSError, ValueError):
                    self.settings = None
                self.settings_seen = mark
            return self.settings

    def open(self):
        db = store.open_to_read({"kind": "sqlite", "file": str(self.folder / NUMBERS)})
        db.database.execute("PRAGMA temp_store=MEMORY")     # it has no folder to sort in
        return db

    def look(self):
        """Read a new file, or the same one with new settings."""
        settings, mark = self.now_settings(), (self.mark(NUMBERS), self.settings_seen)
        if mark == self.seen:
            return False
        if mark[0] is None or settings is None:
            self.state = "loading" if self.numbers else "empty"
            return False
        try:
            db = self.open()
            try:
                numbers = dashboard_numbers.Numbers(db, settings)
            finally:
                db.close()
        except dashboard_numbers.NoNumbers:
            self.seen, self.state = mark, "empty"
            return False
        except Exception as e:      # whatever is wrong with this file, the old numbers go on, and the next file is tried
            self.seen, self.state = mark, "failed"
            log(f"the new file could not be read: {type(e).__name__}")
            return False
        self.numbers, self.seen, self.state, self.read_at = numbers, mark, "there", datetime.now(UTC).strftime(ps.STAMP)
        log("a new file is read")
        for why in numbers.not_worked_out:
            log(f"a ticket in progress could not be worked out: {why}")
        for why in numbers.not_drawn:
            log(f"a finished ticket or an errand could not be worked out: {why}")
        return True

    def keep_looking(self, stop):
        while not stop.is_set():
            self.look()
            stop.wait(LOOK_SECONDS)


def log(line):
    print(f"{datetime.now(UTC):{ps.STAMP}} {line}", flush=True)


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version, timeout = "statistics", "", "HTTP/1.1", SLOW_SECONDS

    def address_string(self):
        return "-"

    def log_message(self, *_):
        """The program's own lines would hold the whole address."""

    def one(self, name):
        """The value of a line that has to come exactly once, or None. Only what HTTP calls a space is taken off its ends."""
        found = self.headers.get_all(name) or []
        return found[0].strip(" \t") or None if len(found) == 1 else None

    # Everything but reading is refused in the same words, and a body is never read: the connection ends instead.
    def do_GET(self):
        self.reply()

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self.reply
        raise AttributeError(name)

    def send_error(self, code, message=None, explain=None):
        """What isn't HTTP at all. The library's own answer would repeat it."""
        log(f"{code} no request that can be read")
        self.close_connection = True
        with contextlib.suppress(OSError):
            self.wfile.write(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")

    def reply(self):
        self.close_connection = True        # a connection that rests would hold one of the few places
        if self.request_version == "HTTP/0.9":      # it has no lines at all, so nobody is named
            return self.send_error(400)
        status, why, known = 200, "", "an unknown address"
        try:
            try:
                parts = urlsplit(self.path)
            except ValueError:
                raise Refused(400, "an address that can't be read") from None
            known = parts.path if parts.path in PAGES or parts.path in ASKED else "/look/..." if parts.path.startswith("/look/") else known
            kind, body = self.answer(parts)
        except Refused as e:
            status, why = e.status, e.why
            kind, body = "application/json", json.dumps({"why": e.why, **(e.body or {})}).encode()
            if known == "/" and status == 403:
                kind, body = "text/html; charset=utf-8", refusal(e.body or {})
        except Exception as e:          # never its text: it may hold what somebody wrote
            status, why, kind, body = 500, type(e).__name__, "application/json", b'{"why": "the server made a mistake"}'
        log(f"{status} {known}{': ' + why if why else ''}")
        packed = len(body) > 1000 and "gzip" in (self.headers.get("Accept-Encoding") or "") and not kind.startswith("font/")
        body = gzip.compress(body, 5) if packed else body
        self.send_response(status)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Connection", "close"), *ALWAYS, *([("Content-Encoding", "gzip")] if packed else [])):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer(self, parts):
        """(kind, body), or Refused. The order matters: who asks comes before whether there is such an address."""
        folder = self.server.folder
        if parts.path == "/health":
            if any(name.lower().startswith(("tailscale-", "x-forwarded-", "forwarded")) for name in self.headers.keys()):
                raise Refused(403, "health is for the host alone")
            self.asked(parts, folder)
            return "application/json", json.dumps(self.health(folder)).encode()
        self.let_in(folder.now_settings(), parts.path)
        if self.command != "GET":
            raise Refused(405, "only reading")
        if parts.path in PAGES or parts.path.startswith("/look/"):
            if parts.query and parts.path != "/":
                raise Refused(400, "a parameter that isn't known")
            return self.page(parts.path, folder)
        asked = self.asked(parts, folder)
        numbers = folder.numbers
        if numbers is None:
            raise Refused(503, "no numbers yet", {"state": folder.state})
        return "application/json", json.dumps({**self.numbers(parts.path, asked, numbers, folder), "page_mark": MARK}, separators=(",", ":")).encode()

    def let_in(self, settings, path):
        name, address = self.one(NAME), self.one(ADDRESS)
        if name is None:
            raise Refused(403, "nobody is named")
        if address is None or one_address(address) is None:
            raise Refused(403, "no address")
        allowed = ((settings or {}).get("may_open") or {}).get(name.lower())
        if not isinstance(allowed, list) or not allowed:
            raise Refused(403, "this person isn't on the list")
        if one_address(address) not in [one_address(a) for a in allowed if isinstance(a, str)]:
            raise Refused(403, "this device isn't on the list", {"address": str(one_address(address))})
        site, opens = self.one("Sec-Fetch-Site"), path == "/" and self.one("Sec-Fetch-Mode") == "navigate" and self.one("Sec-Fetch-Dest") == "document"
        if site != "same-origin" and not opens:
            raise Refused(403, "another website asked")

    def page(self, path, folder):
        name, kind = PAGES.get(path, (None, None))
        file = HERE / "dashboard" / name if name else None
        if file is None:
            name = path.removeprefix("/look/")
            kind = KINDS_OF_LOOK.get(Path(name).suffix) if re.fullmatch(r"[a-z0-9-]+\.[a-z0-9]+", name) else None
            file = folder.folder / LOOK / name
        try:
            if kind is None or file.is_symlink():
                raise FileNotFoundError
            body = file.read_bytes()
            return kind, body.replace(b'<html lang="en">', f'<html lang="en" data-mark="{MARK}">'.encode(), 1) if path == "/" else body
        except OSError:
            if path == "/look/look.css":        # an install without a look of its own
                return kind, b""
            raise Refused(404, "there is no such file") from None

    def asked(self, parts, folder):
        """{parameter: its value, or a list for a filter}, each checked."""
        if parts.path not in ASKED:
            raise Refused(404, "there is no such address")
        must, may = ASKED[parts.path]
        try:
            pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True, max_num_fields=200, errors="strict") if parts.query else []
        except ValueError:
            raise Refused(400, "parameters that can't be read") from None
        found = {}
        for name, value in pairs:
            if name not in must and name not in may:
                raise Refused(400, "a parameter that isn't known")
            if name in FILTERS:
                found.setdefault(name, []).append(value)
            elif name in found:
                raise Refused(400, "a parameter that came twice")
            else:
                found[name] = value
        if any(name not in found for name in must):
            raise Refused(400, "a parameter is missing")
        for name in ("from", "to"):
            if name in found:
                try:
                    if not re.fullmatch(r"\d{4}-\d\d-\d\d", found[name], re.ASCII):
                        raise ValueError
                    found[name] = date.fromisoformat(found[name])
                except ValueError:
                    raise Refused(400, "a day that is none") from None
        if "from" in found and found["from"] > found["to"]:
            raise Refused(400, "the last day is before the first")
        if "points" in found:
            if not re.fullmatch(r"[1-9]\d{1,3}", found["points"], re.ASCII) or int(found["points"]) > MOST_POINTS:
                raise Refused(400, "points that can't be drawn")
        numbers = folder.numbers
        if numbers:
            known = {"agent": numbers.settings["agents"], "version": {t["version"] for t in numbers.tickets.values()}, "ticket": numbers.tickets}
            for name in FILTERS:
                if any(v not in known[name] for v in found.get(name, ())):
                    raise Refused(400, f"a {name} that isn't there")
        return found

    def numbers(self, path, asked, numbers, folder):
        if path == "/start":
            old = time.time() - datetime.fromisoformat(numbers.until).replace(tzinfo=UTC).timestamp()
            return {**numbers.start(), "late": old > dashboard_numbers.LATE_SECONDS}
        if path == "/ticket":
            db = folder.open()
            try:
                found = numbers.ticket(db, asked["code"]) if asked["code"] in numbers.tickets else None
            finally:
                db.close()
            if found is None:
                raise Refused(400, "a ticket that isn't there")
            return found
        first, last = asked["from"], asked["to"]
        if path == "/machines":
            db = folder.open()
            try:
                return numbers.machines(db, first, last, int(asked.get("points", MOST_POINTS)))
            finally:
                db.close()
        chosen = dashboard_numbers.Chosen(*(asked.get(name, ()) for name in FILTERS))
        found = numbers.answer(first, last, chosen) if path == "/numbers" else numbers.behind(asked["number"], asked.get("part"), first, last, chosen)
        if found is None:
            raise Refused(400, "days without any numbers" if path == "/numbers" else "a number that isn't there")
        return {**found, "until": numbers.until}

    def health(self, folder):
        mark, settings = folder.mark(NUMBERS), folder.now_settings()
        return {"state": folder.state, "until": folder.numbers and folder.numbers.until, "read_at": folder.read_at,
                "file_from": mark and datetime.fromtimestamp(mark[1] / 1e9, UTC).strftime(ps.STAMP), "network": network_is_there(),
                "people": len(settings["may_open"]) if settings else None}


def refusal(facts):
    """The page for somebody who isn't let in. Only his own address is in it, which has been read as an address before."""
    line = f"<p>If it should be, pass on the address of this device: <b>{html.escape(facts['address'])}</b></p>" if facts.get("address") else ""
    return ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Not open for you</title>"
            f"<h1>This page isn't open for you on this device.</h1>{line}").encode()


class Server(socketserver.UnixStreamServer):
    """A few requests at the same time and no more: the container has 500 threads for everything together, the database's too."""
    request_queue_size = 32

    def __init__(self, path, folder):
        try:
            os.unlink(path)         # one that was left by a server that was killed
        except FileNotFoundError:
            pass
        old = os.umask(0o177)
        try:
            super().__init__(path, Handler)
        finally:
            os.umask(old)
        self.folder, self.places = folder, threading.BoundedSemaphore(AT_ONCE)

    def process_request(self, request, client_address):
        self.places.acquire()           # the others wait in the socket's own queue, which has an end
        threading.Thread(target=self.work, args=(request, client_address), daemon=True).start()

    def work(self, request, client_address):
        try:
            self.finish_request(request, client_address)
        except OSError:         # the browser went away
            pass
        finally:
            self.shutdown_request(request)
            self.places.release()


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    serve = p.add_subparsers(dest="command", required=True).add_parser("serve", help="answer on a socket file")
    serve.add_argument("--folder", required=True, help="where statistics.sqlite3 and settings.json lie")
    serve.add_argument("--socket", required=True, help="the socket file to answer on")
    args = p.parse_args(argv)
    if network_is_there():
        log("this process could open a connection, so it does not serve: its service has to say RestrictAddressFamilies=AF_UNIX")
        return 3
    folder, stop = Folder(args.folder), threading.Event()
    threading.Thread(target=folder.keep_looking, args=(stop,), daemon=True).start()
    with Server(args.socket, folder) as server:
        log("ready")
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
