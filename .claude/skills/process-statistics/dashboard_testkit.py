"""What the tests of the statistics page share: the server on invented numbers, a stand-in for Tailscale, and a browser.

THE STAND-IN (Front) is a small server on this machine's own address. It writes the two lines that Tailscale writes, and hands every
request on to the page's socket. So a browser meets the real server, with the real rules, and only the way in is invented.

THE BROWSER is Google Chrome where the machine has it, otherwise the Chromium that agent-fleet's runners keep for the sign-in driver's
tests. It is driven over a pipe with Chrome's own protocol, so no package is needed. A machine without either gives no verdict on the
page: browser_file() raises, and nothing is skipped in silence.

TO LOOK AT THE PAGE with the invented numbers, on this machine alone, until Ctrl-C:

    python3 dashboard_testkit.py [folder with a statistics.sqlite3 and a settings.json of your own]
"""
import base64
import contextlib
import http.client
import http.server
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dashboard  # noqa: E402
import statistics_example as example  # noqa: E402
import store  # noqa: E402

PERSON, DEVICE = "dana@example.com", "192.0.2.7"        # one that the invented settings let in


class ByFile(http.client.HTTPConnection):
    """An HTTP connection to a socket file."""

    def __init__(self, file):
        super().__init__("statistics", timeout=60)
        self.file = str(file)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(60)
        self.sock.connect(self.file)


def ask(file, path, headers=(), method="GET", body=None):
    """(status, headers, body) of one request, with exactly these headers, each as often as it is given."""
    with contextlib.closing(ByFile(file)) as c:
        c.putrequest(method, path, skip_accept_encoding=True)
        for name, value in headers:
            c.putheader(name, value)
        if body is not None:
            c.putheader("Content-Length", str(len(body)))
        with contextlib.suppress(BrokenPipeError):      # the server answers and hangs up without having read the body
            c.endheaders(body)
        r = c.getresponse()
        return r.status, r.headers, r.read()


@contextlib.contextmanager
def served(folder, start=True, program=dashboard):
    """The page's own server in this process, on whatever lies in `folder`. Gives (socket file, Folder)."""
    file, numbers = Path(folder) / "page.sock", program.Folder(folder)
    server = program.Server(str(file), numbers)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    try:
        if start:
            numbers.look()
        yield file, numbers
    finally:
        server.shutdown()
        server.server_close()


def filled(folder, settings=None, change=()):
    """The folder of a page with the invented numbers in it, after these statements of SQL."""
    folder = Path(folder)
    made = Path(tempfile.mkdtemp(dir=folder))
    file = example.make(made)["file"]
    with contextlib.closing(sqlite3.connect(file)) as db:
        for statement in change:
            db.execute(*statement)
        db.commit()
    with contextlib.closing(store.open_to_read({"kind": "sqlite", "file": file})) as db:
        db.backup(folder / dashboard.NUMBERS, 0o644)        # as the hourly backup does it: one file that a folder without the right to write can be read from
    shutil.rmtree(made)
    (folder / dashboard.SETTINGS).write_text(json.dumps(settings or example.SETTINGS))
    return folder


class Front:
    """Stands where Tailscale stands: http://127.0.0.1:<port> in front of a socket file."""

    def __init__(self, file):
        front = self
        self.file, self.person, self.device, self.broken, self.slow, self.seen = file, PERSON, DEVICE, False, 0, []

        class Hand(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                front.seen.append(self.path)
                time.sleep(front.slow)
                keep = [(k, v) for k, v in self.headers.items() if not k.lower().startswith(("tailscale-", "x-forwarded-")) and k.lower() != "connection"]
                api = self.path.partition("?")[0] not in dashboard.PAGES and not self.path.startswith("/look/")
                status, headers, body = (502, {}, b"{}") if front.broken and api else ask(front.file, self.path, [*keep, (dashboard.NAME, front.person), (dashboard.ADDRESS, front.device)])
                self.send_response(status)
                for name, value in headers.items():
                    if name.lower() not in ("connection", "date", "server"):
                        self.send_header(name, value)
                if not headers:
                    self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hand)
        self.address = f"http://127.0.0.1:{self.server.server_port}/"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


def browser_file():
    for name in ("google-chrome", "chromium", "chromium-browser"):
        if shutil.which(name):
            return shutil.which(name)
    homes = [Path(p) for p in (os.environ.get("PLAYWRIGHT_BROWSERS_PATH"), os.environ.get("RUNNER_TOOL_CACHE", "") + "/playwright-browsers", Path.home() / ".cache/ms-playwright",
                               Path.home() / "Library/Caches/ms-playwright") if p]
    kinds = ("chromium-*/chrome-linux*/chrome", "chromium-*/chrome-mac*/*.app/Contents/MacOS/*", "chromium_headless_shell-*/*/headless_shell", "chromium_headless_shell-*/*/chrome-headless-shell")
    found = [f for home in homes for kind in kinds for f in sorted(home.glob(kind))]
    if not found:
        raise RuntimeError("no Chrome and no Chromium on this machine, so nothing can be said about the page")
    return str(found[-1])


class Browser:
    """One tab. Every method waits until the page has done it."""

    def __init__(self, width=1280, height=900, dark=False, phone=False):
        self.home, self.n, self.errors = tempfile.mkdtemp(prefix="page-browser-"), 0, []
        to_it, self.write = os.pipe()
        self.read, from_it = os.pipe()
        self.program = subprocess.Popen(
            ["/bin/bash", "-c", f'exec "$@" 3<&{to_it} 4>&{from_it}', "bash", browser_file(), "--headless=new", "--remote-debugging-pipe", "--no-sandbox", "--disable-gpu",
             "--disable-dev-shm-usage", "--no-first-run", "--disable-background-networking", "--disable-component-update", "--hide-scrollbars", f"--user-data-dir={self.home}", "about:blank"],
            pass_fds=(to_it, from_it), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        os.close(to_it)
        os.close(from_it)
        self.rest, self.session = b"", None
        tab = next(t for t in self.say("Target.getTargets")["targetInfos"] if t["type"] == "page")
        self.session = self.say("Target.attachToTarget", targetId=tab["targetId"], flatten=True)["sessionId"]
        for what in ("Page.enable", "Runtime.enable", "Log.enable", "Network.enable"):
            self.say(what)
        self.say("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=2 if phone else 1, mobile=phone)
        self.say("Emulation.setTouchEmulationEnabled", enabled=phone)
        self.say("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": "dark" if dark else "light"}, {"name": "prefers-reduced-motion", "value": "reduce"}])

    def next(self):
        while b"\0" not in self.rest:
            more = os.read(self.read, 1 << 20)
            if not more:
                raise RuntimeError("the browser has ended")
            self.rest += more
        one, _, self.rest = self.rest.partition(b"\0")
        said = json.loads(one)
        if said.get("method") == "Runtime.exceptionThrown":
            d = said["params"]["exceptionDetails"]
            self.errors.append(d.get("exception", {}).get("description") or d["text"])
        elif said.get("method") == "Runtime.consoleAPICalled" and said["params"]["type"] == "error":
            self.errors.append(str([a.get("description") or a.get("value") for a in said["params"]["args"]]))
        elif said.get("method") == "Log.entryAdded" and said["params"]["entry"]["level"] == "error":
            e = said["params"]["entry"]
            self.errors.append(f"{e['text']} {e.get('url', '')}")
        return said

    def say(self, method, **params):
        self.n += 1
        asked, n = {"id": self.n, "method": method, "params": params}, self.n
        if self.session:
            asked["sessionId"] = self.session
        os.write(self.write, json.dumps(asked).encode() + b"\0")
        while True:
            said = self.next()
            if said.get("id") == n:
                if "error" in said:
                    raise RuntimeError(f"{method}: {said['error']['message']}")
                return said["result"]

    def run(self, script):
        """The value of a piece of JavaScript, waited for."""
        said = self.say("Runtime.evaluate", expression=f"(async()=>{{{script}}})()", awaitPromise=True, returnByValue=True, allowUnsafeEvalBlockedByCSP=False)
        if "exceptionDetails" in said:
            raise AssertionError(said["exceptionDetails"].get("exception", {}).get("description") or said["exceptionDetails"]["text"])
        return said["result"].get("value")

    def until(self, script, seconds=20):
        """Wait until it is true."""
        end = time.monotonic() + seconds
        while not self.run(f"return !!({script})"):
            if time.monotonic() > end:
                raise AssertionError(f"never became true within {seconds} s: {script}; errors: {self.errors}")
            time.sleep(0.05)

    def open(self, address, ready="document.querySelector('.sec')&&!document.querySelector('.wait')"):
        self.say("Page.navigate", url=address)
        self.until(f"location.href==={json.dumps(address)}&&document.readyState==='complete'&&({ready})")

    def click(self, selector):
        self.run(f"const e=document.querySelector({json.dumps(selector)});if(!e)throw new Error('not there: '+{json.dumps(selector)});e.scrollIntoView({{block:'center'}});e.click()")

    def key(self, name, text=None):
        for kind in ("keyDown", "keyUp"):
            self.say("Input.dispatchKeyEvent", type=kind, key=name, code=name, **({"text": text} if text and kind == "keyDown" else {}))

    def text(self, selector="body"):
        return self.run(f"return document.querySelector({json.dumps(selector)}).innerText")

    def picture(self, file, whole=False):
        size = self.say("Page.getLayoutMetrics")["cssContentSize"]
        clip = {"clip": {"x": 0, "y": 0, "width": size["width"], "height": size["height"], "scale": 1}, "captureBeyondViewport": True} if whole else {}
        Path(file).write_bytes(base64.b64decode(self.say("Page.captureScreenshot", format="png", **clip)["data"]))

    def close(self):
        with contextlib.suppress(Exception):
            self.say("Browser.close")
        try:
            self.program.wait(10)
        except subprocess.TimeoutExpired:
            self.program.kill()
            self.program.wait()
        os.close(self.read)
        os.close(self.write)
        shutil.rmtree(self.home, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def main():
    with tempfile.TemporaryDirectory(prefix="statistics-page-") as folder:
        given = Path(sys.argv[1]).resolve() if sys.argv[1:] else filled(folder)
        file = Path(folder) / "page.sock"
        numbers = dashboard.Folder(given)
        server = dashboard.Server(str(file), numbers)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=numbers.keep_looking, args=(threading.Event(),), daemon=True).start()
        with Front(file) as front:
            print(f"The page: {front.address} (as {PERSON} on {DEVICE})\nIts socket: {file}\nWhat it reads: {given}", flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                threading.Event().wait()


if __name__ == "__main__":
    main()
