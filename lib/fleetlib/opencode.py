"""The opencode harness's one client: an agent's private opencode server, the
opencode paths inside an agent home, and the pinned opencode binary.

Standard library only; from fleetlib it imports `paths` and `services` alone.

  paths(home)            OpencodePaths: every opencode path in an agent home. No
                         caller builds one itself.
  pinned_version(fleet)  the version systemd/opencode/package.json pins.
  SYSTEMS                the systems the harness runs on; binary() and the
                         listener check both read it.
  binary(fleet)          the pinned binary for this host, or EnvironmentFault.
  read_password(home)    the server password, as every reader takes it.
  own_uid()              the uid every listener on the server's port must have.
  listener_uids(port)    the uids of the sockets that could take a connection to
                         127.0.0.1:<port>, from the kernel's socket tables.
  Client                 HTTP Basic requests to one server (user `opencode`),
                         with one typed wrapper per endpoint the harness uses.
  Unreachable, ApiError  the two ways a call fails.

ERRORS. Client.call() raises Unreachable when no answer came (connection
refused or reset, a timeout, an answer cut off) and when the listener check
below refuses the port, and ApiError(status, body) for
any status from 400 up. An answer that is not what the API documents (a 3xx,
a 2xx whose body is not JSON, a 2xx without its `data` member) is also
ApiError, with its status: no opencode server of the pinned version gives one,
so it means something else answers on that port. Both are FleetErrors with exit
code 3, and neither is an EnvironmentFault, so a caller that turns a missing
binary into its own exit does not swallow a call failure with it. The session
bridge retries on Unreachable and on a 5xx and drops a line on a 4xx (design
3.3), so the split between the two classes is part of the contract.

LOAD-BEARING PROPERTIES - each is here because removing it opens a hole, and
opencode.test.py runs each named check against a mutant without it (its
ControlTest):

  * THE PASSWORD LEAVES THIS PROCESS ONLY IN THE Authorization HEADER. The
    header is built here, never by a child process: on an argv (curl -u) any
    user on the host reads it from /proc. No exception text and no repr() of a
    Client carries the password or its base64 form: each message is redacted
    before the exception is built, and a body the server echoed is redacted
    before it is parsed. Control S.

  * THE PASSWORD GOES ONLY TO A LISTENER OF THIS PROCESS'S OWN UID. Any local
    user can listen on a free port above ip_unprivileged_port_start (1024 on a
    stock kernel), so while an agent's server is down a listener of another uid
    on its port would receive the Authorization header from the supervisor's
    start, every watchdog poll and opencode-facts, and the password opens
    POST /api/shell as the agents user. So before the header is added to any
    request, _refusal() requires base_url to be http://127.0.0.1:<port>, reads
    /proc/net/tcp and /proc/net/tcp6 (listener_uids: a missing tcp6 means a
    kernel without IPv6 and so no IPv6 listener; any other table that cannot be
    read or parsed refuses), and requires at least one
    socket in LISTEN that can take a connection to 127.0.0.1:<port>, every one
    of them of own_uid(). Anything else is Unreachable, naming the port and the
    cause, and no request is made. It runs on every request and caches nothing:
    the server restarts under a long-lived Client. A listener of the caller's
    own uid is accepted, because every process of that uid can read the
    password file itself. On a system outside SYSTEMS no check exists, so every
    request is refused unless FLEET_OPENCODE_TEST_UNCHECKED_LISTENER=1, the test
    suites' seam (tests/run-all.sh exports it on every system but Linux);
    inside SYSTEMS that variable is never read. Two residuals are accepted
    (design 3.2): the check and the connect are two steps, so a server that
    dies between them, with a squatter that binds in that gap, is not covered;
    and a foreign `::` socket bound with IPV6_V6ONLY beside a live server reads
    as a squatter and is refused, which stops the Client and leaks nothing.
    Control Q.

  * NO PROXY. urllib's default opener sends a request through http_proxy,
    HTTP_PROXY or all_proxy when the environment sets one, and 127.0.0.1 is not
    exempt unless no_proxy says so. Through a proxy the Basic header, and so the
    password, would reach whoever runs the proxy. The opener is built with an
    empty ProxyHandler. Control P.

  * NO REDIRECT IS FOLLOWED. urllib's default redirect handler re-sends a
    request's headers, the Authorization header included, to the Location a 3xx
    names, which may be any host. A 3xx is ApiError here. Control R.

  * A LOCATION IS SELECTED WITH location[directory], NEVER directory=.
    GET /api/permission/request, GET /api/form, GET /api/model/default and
    GET /api/agent/{id} take the location as an openapi deepObject. Measured on
    2.5.1 (2026-12-17): `?directory=<d>` is ignored and the server answers for
    its own working directory, while `?location[directory]=<d>` answers for <d>.
    The supervisor starts the server in the directory its session lives in, so
    the ignored form would list the right asks there and nowhere else, with
    nothing to show it. Control L.

  * A REJECT THAT FINDS THE ASK ALREADY SETTLED RETURNS False. Measured on
    2.5.1: a permission replied to a second time answers 404
    PermissionNotFoundError, and a form cancelled a second time answers 409
    FormAlreadySettledError. Both mean another hand answered first; raising
    would fail the stall watchdog's poll over a race it lost. Control F (the
    form's 409).

  * A REFUSED CONNECTION IS Unreachable, NEVER ApiError. The bridge retries an
    Unreachable and drops a 4xx: a refused port read as a 4xx would drop every
    line posted while the server restarts. Control U.
"""

import base64
import dataclasses
import json
import os
import platform
import re
import socket
import stat
import urllib.error
import urllib.parse
import urllib.request
import http.client
from pathlib import Path
from typing import NamedTuple

from . import FAULT, EnvironmentFault, FleetError, Refused
from . import paths as fleet_paths
from . import services

USER = "opencode"
# Relative to the fleet tree: pinned_version() and binary() join it to the
# `fleet` they are given.
PIN_DIR = Path("systemd") / "opencode"
PORT_MIN, PORT_MAX = 1024, 65535
POST_KINDS = ("prompt", "synthetic")
ASK_KINDS = ("permission", "form")
REDACTED = "<redacted>"
# An exact npm version, never a range: the pin is one version.
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")
# platform.machine() -> the arch part of opencode's npm platform package name.
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}
# The systems (platform.system()) the harness runs on. binary() refuses any
# other, and the listener check runs on these and on no other: one set, so the
# two cannot disagree (design 3.2).
SYSTEMS = frozenset({"Linux"})
SYSTEMS_TEXT = " and ".join(sorted(SYSTEMS))
# Outside SYSTEMS the Client refuses every request unless this is "1": the test
# suites' seam for their same-uid stubs, never needed in production, where
# binary() refuses and no server exists. Inside SYSTEMS it is never read.
UNCHECKED = "FLEET_OPENCODE_TEST_UNCHECKED_LISTENER"
LOOPBACK = "127.0.0.1"
PROC_NET_TCP, PROC_NET_TCP6 = "/proc/net/tcp", "/proc/net/tcp6"
LISTEN = "0A"
# The local addresses, as the kernel prints them in field 2 (each 32-bit word in
# host byte order), of a socket that can take a connection to 127.0.0.1:
# 127.0.0.1 and 0.0.0.0 in tcp; ::, ::ffff:127.0.0.1 and ::ffff:0.0.0.0 in tcp6.
# Read from live listeners on x86_64 (2026-12-18), where 127.0.0.2 prints
# 0200007F and ::1 prints 00000000000000000000000001000000, and neither takes
# that connection. ARCH admits little-endian machine types only.
TCP_LOOPBACK = frozenset({"0100007F", "00000000"})
TCP6_LOOPBACK = frozenset({"00000000000000000000000000000000", "0000000000000000FFFF00000100007F",
                           "0000000000000000FFFF000000000000"})
# One row of a socket table, at least ten fields: 1 the slot, 2 ADDRESS:PORT
# (hex, the port 4 digits), 4 the state, 8 the uid; the others are not read.
_ROW = re.compile(r"\s*[0-9]+:\s+(?P<address>[0-9A-Fa-f]+):(?P<port>[0-9A-Fa-f]{4})\s+\S+\s+"
                  r"(?P<state>[0-9A-Fa-f]{2})\s+\S+\s+\S+\s+\S+\s+(?P<uid>[0-9]+)\s+\S+\s+\S+")


# ------------------------------------------------------------------ paths

@dataclasses.dataclass(frozen=True)
class OpencodePaths:
    """Every opencode path in one agent home (design 3.2's table)."""
    credential_file: Path
    password_file: Path
    root: Path
    session_file: Path
    bridge_state: Path
    supervisor_pid: Path
    lock: Path
    shell_env: Path
    catalog_file: Path
    xdg_config: Path
    xdg_data: Path
    xdg_state: Path
    xdg_cache: Path
    tmp: Path
    pty: Path
    skills: Path
    config_file: Path
    agents_dir: Path
    database: Path


def paths(home):
    """The opencode paths of the agent home `home`. Pure: nothing is read or made."""
    home = Path(home)
    secrets = home / "secrets" / "personal"
    root = home / "state" / "opencode"
    xdg = root / "xdg"
    return OpencodePaths(
        credential_file=secrets / "claude-auth.env",
        password_file=secrets / "opencode-password",
        root=root,
        session_file=root / "session-id",
        bridge_state=root / "bridge.json",
        supervisor_pid=root / "supervisor.pid",
        lock=root / "supervisor.lock",
        shell_env=root / "shell.env",
        catalog_file=root / "catalog.json",
        xdg_config=xdg / "config",
        xdg_data=xdg / "data",
        xdg_state=xdg / "state",
        xdg_cache=xdg / "cache",
        tmp=root / "tmp",
        pty=root / "pty",
        skills=root / "skills",
        config_file=xdg / "config" / "opencode" / "opencode.jsonc",
        agents_dir=xdg / "config" / "opencode" / "agents",
        database=xdg / "data" / "opencode" / "opencode.db",
    )


def read_password(home):
    """The server password in the agent home's password_file, surrounding
    whitespace stripped. The supervisor generates it and hands it to the server;
    every reader takes it through this function, so a trailing newline can never
    make one reader's password differ from another's. The file must be mode 600:
    one whose mode grants the group or others any bit is refused before a byte
    of it is read, because another uid may already have read the password
    (design 3.2). The mode is taken from the open file, so the file checked is
    the file read, whatever replaces the name in between. EnvironmentFault
    (exit 3) names the file and never its content."""
    pf = paths(home).password_file
    try:
        with open(pf, encoding="utf-8") as f:
            mode = os.fstat(f.fileno()).st_mode
            if mode & 0o077:
                raise EnvironmentFault(f"{pf} has mode {stat.S_IMODE(mode):o}; another uid may have read the "
                                       f"password: delete the file and restart the agent's session unit, which "
                                       f"writes a new one (a chmod 600 would keep the old password in force)")
            text = f.read().strip()
    except FileNotFoundError:
        raise EnvironmentFault(f"{pf} does not exist: the agent's opencode supervisor creates it "
                               f"when the session starts") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise EnvironmentFault(f"{pf} cannot be read ({getattr(exc, 'strerror', None) or type(exc).__name__})"
                               ) from None
    if not text:
        raise EnvironmentFault(f"{pf} is empty")
    return text


# ------------------------------------------------------------------ the pin

def pinned_version(fleet):
    """The opencode version the fleet tree `fleet` pins: the one version every
    entry of systemd/opencode/package.json's optionalDependencies names.
    EnvironmentFault (exit 3) when the file cannot be read or parsed, has no
    entry, or its entries name different versions or a range."""
    pkg = Path(fleet) / PIN_DIR / "package.json"
    try:
        data = json.loads(pkg.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise EnvironmentFault(f"{pkg} does not exist: this fleet tree pins no opencode") from None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise EnvironmentFault(f"{pkg} cannot be read as JSON: {exc}") from None
    deps = data.get("optionalDependencies") if isinstance(data, dict) else None
    if not isinstance(deps, dict) or not deps:
        raise EnvironmentFault(f"{pkg} has no optionalDependencies: it pins no opencode platform package")
    versions = sorted({str(v) for v in deps.values()})
    if len(versions) != 1:
        raise EnvironmentFault(f"{pkg} pins more than one opencode version: "
                               + ", ".join(f"{k} {v}" for k, v in sorted(deps.items())))
    if not VERSION.fullmatch(versions[0]):
        raise EnvironmentFault(f"{pkg} pins {versions[0]!r}, which is not one exact version")
    return versions[0]


def binary(fleet):
    """The pinned opencode binary for this host:
    `<fleet>/systemd/opencode/node_modules/@opencode/cli-linux-<arch>/bin/opencode`.
    EnvironmentFault (exit 3) on a system outside SYSTEMS, on a machine type with
    no platform package, and when the file is missing or not executable."""
    system = platform.system()
    if system not in SYSTEMS:
        raise EnvironmentFault(f"the opencode harness runs on {SYSTEMS_TEXT} only in this release "
                               f"(this host runs {system})")
    machine = platform.machine()
    arch = ARCH.get(machine.lower())
    if arch is None:
        raise EnvironmentFault(f"the opencode harness has no binary for the machine type {machine!r} "
                               f"(it runs on {', '.join(sorted(ARCH))})")
    path = Path(fleet) / PIN_DIR / "node_modules" / "@opencode" / f"cli-linux-{arch}" / "bin" / "opencode"
    if not path.is_file():
        raise EnvironmentFault(f"the pinned opencode is not installed: {path} is missing "
                               f"(`fleet upgrade` installs it)")
    if not os.access(path, os.X_OK):
        raise EnvironmentFault(f"the pinned opencode at {path} is not executable "
                               f"(`fleet upgrade` reinstalls it)")
    return path


# ------------------------------------------------------------------ the listener check

def own_uid():
    """The uid every listener on the server's port must have: this process's,
    os.getuid(). The check reads it here and nowhere else; the tests replace
    this function, and nothing in production changes what it returns."""
    return os.getuid()


def listener_uids(port, tcp=PROC_NET_TCP, tcp6=PROC_NET_TCP6):
    """The uid of every socket in LISTEN on `port` whose local address can take
    a connection to 127.0.0.1 (TCP_LOOPBACK, TCP6_LOOPBACK), one per socket,
    read from the kernel's socket tables `tcp` and `tcp6`. They list the reading
    process's network namespace, the one its connect() uses. A missing `tcp6`
    is no IPv6 listener: the kernel makes that table whenever IPv6 is present,
    and a host booted with ipv6.disable=1 has neither. OSError when a file
    cannot be read otherwise (a missing `tcp` included); ValueError, naming the
    file and the line, when one does not parse: a table read in part vouches
    for nothing."""
    uids = []
    for path, width, accepting, absent_is_empty in ((tcp, 8, TCP_LOOPBACK, False),
                                                    (tcp6, 32, TCP6_LOOPBACK, True)):
        try:
            with open(path, encoding="ascii") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            if absent_is_empty:
                continue
            raise
        except UnicodeDecodeError as exc:
            raise ValueError(f"{path} is not ASCII text ({exc.reason} at byte {exc.start})") from None
        if not lines or lines[0].split()[:2] != ["sl", "local_address"]:
            raise ValueError(f"{path} is not a socket table: its first line is not the "
                             f"`sl local_address` header")
        for n, line in enumerate(lines[1:], 2):
            row = _ROW.match(line)
            if row is None or len(row["address"]) != width:
                raise ValueError(f"{path} line {n} does not parse: {line.strip()[:120]!r}")
            if row["state"].upper() != LISTEN:
                continue
            if int(row["port"], 16) != port:
                continue
            if row["address"].upper() not in accepting:
                continue
            uids.append(int(row["uid"]))
    return uids


def _refusal(base_url):
    """Why a request to `base_url` may not carry the password, or None when it
    may: the module docstring's listener property (design 3.2)."""
    parts = urllib.parse.urlsplit(base_url)
    try:
        port = parts.port
    except ValueError:
        port = None
    if parts.scheme != "http" or port is None or parts.netloc != f"{LOOPBACK}:{port}":
        return (f"the password is sent to http://{LOOPBACK}:<port> only, the one address the listener "
                f"check vouches for")
    system = platform.system()
    if system not in SYSTEMS:
        if os.environ.get(UNCHECKED) == "1":
            return None
        return f"the listener check runs on {SYSTEMS_TEXT} only; this host runs {system}"
    try:
        uids = listener_uids(port)
    except (OSError, ValueError) as exc:
        return f"the listener check cannot read the kernel's socket table: {exc}"
    if not uids:
        return f"no listener on {LOOPBACK}:{port}"
    own = own_uid()
    foreign = sorted(set(uids) - {own})
    if foreign:
        return (f"{LOOPBACK}:{port} has a listener of uid {', '.join(map(str, foreign))}, and this "
                f"process's uid is {own}")
    return None


# ------------------------------------------------------------------ errors

class Unreachable(FleetError):
    """No answer came from the server: connection refused or reset, a timeout,
    an answer cut off (exit 3)."""

    exit_code = FAULT


class ApiError(FleetError):
    """The server answered with a status from 400 up, or with an answer the API
    does not document (exit 3). `status` is the HTTP status, `body` the parsed
    JSON body or its text, already redacted."""

    exit_code = FAULT

    def __init__(self, status, body, *, request=None):
        self.status = status
        self.body = body
        text = body if isinstance(body, str) else json.dumps(body)
        where = f"{request} " if request else ""
        super().__init__(f"opencode {where}answered {status}: {text[:400]}")


class Ask(NamedTuple):
    """A pending question to a person: a permission request or a form."""
    kind: str        # "permission" or "form"
    session_id: str
    id: str


# ------------------------------------------------------------------ client

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A 3xx is not followed (the module docstring): it surfaces as an HTTPError."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _seg(value):
    """A value as one URL path segment."""
    return urllib.parse.quote(str(value), safe="")


def _location(directory):
    """The query selecting the location `directory` on an endpoint that takes the
    openapi deepObject `location`: {"location[directory]": directory}, or None
    for the server's own working directory. Never `directory=`: the module
    docstring's fourth property."""
    return None if directory is None else {"location[directory]": str(directory)}


class Client:
    """HTTP Basic requests, user `opencode`, to the opencode server at `base_url`."""

    def __init__(self, base_url, password, timeout=30):
        if not isinstance(base_url, str) or not base_url.startswith(("http://", "https://")):
            raise Refused(f"not an http(s) base URL: {base_url!r}")
        if not isinstance(password, str) or not password:
            raise Refused("the opencode password is empty")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        token = base64.b64encode(f"{USER}:{password}".encode()).decode()
        self._authorization = f"Basic {token}"
        self._secrets = (password, token)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def __repr__(self):
        return f"Client({self.base_url!r}, password={REDACTED!r}, timeout={self.timeout!r})"

    @classmethod
    def for_agent(cls, agent):
        """The client for the agent's own server: port from FLEET_OPENCODE_PORT,
        password from read_password(<home>).

        In the agent's own shell (CLAUDE_CONFIG_DIR is `<home>/.claude` with
        <home> named `agent`, and FLEET_OPENCODE_PORT is set) both come from that
        environment. Anywhere else the port comes from the agent's loaded
        session unit (services.session_definition), which must run the opencode
        harness (services.harness), and the home is `<agents_root>/<agent>`
        (host.json), the home the supervisor refuses to start without.
        EnvironmentFault (exit 3) names what is missing; services.harness's
        Refused (exit 2) passes through."""
        if not fleet_paths.AGENT_NAME.fullmatch(agent or ""):
            raise Refused(f"not an agent name: {agent!r}")
        config_dir = os.environ.get("CLAUDE_CONFIG_DIR")
        own_home = Path(os.path.realpath(os.path.expanduser(config_dir))).parent if config_dir else None
        if own_home is not None and own_home.name == agent and os.environ.get("FLEET_OPENCODE_PORT"):
            port = _port(os.environ["FLEET_OPENCODE_PORT"], "the environment")
            home = own_home
        else:
            unit = services.unit("session", agent)
            harness = services.harness(agent)
            if harness != "opencode":
                raise EnvironmentFault(f"{agent} does not run on the opencode harness "
                                       f"({unit} runs {harness}, or is not loaded)")
            d = services.session_definition(agent)
            if d is None:
                raise EnvironmentFault(f"no session unit {unit} is loaded for {agent}")
            port = _port(d["env"].get("FLEET_OPENCODE_PORT"), unit)
            agents_root = fleet_paths.host()["agents_root"]
            home = Path(os.path.realpath(os.path.expanduser(agents_root))) / agent
        return cls(f"http://127.0.0.1:{port}", read_password(home))

    # -- the one request path -----------------------------------------------
    def _redact(self, text):
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return text

    def _request(self, method, path, body=None, query=None):
        """(status, parsed body) of one request; raises as call() documents."""
        url = self.base_url + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        what = f"{method} {path}"
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        # The one place the header is added, so no request passes the check by.
        refusal = _refusal(self.base_url)
        if refusal is not None:
            raise Unreachable(self._redact(f"opencode at {self.base_url} is unreachable ({what}): {refusal}; "
                                           f"no request was made"))
        req.add_header("Authorization", self._authorization)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self._opener.open(req, timeout=self.timeout) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as exc:
            # The error carries the open response: read it, then close it, or a
            # long-running caller leaks one socket per error answer.
            try:
                raw = exc.read()
            except (OSError, http.client.HTTPException):
                raw = b""
            finally:
                exc.close()
            raise ApiError(exc.code, self._parse(raw), request=what) from None
        except urllib.error.URLError as exc:
            raise Unreachable(self._redact(f"opencode at {self.base_url} is unreachable ({what}): "
                                           f"{exc.reason}")) from None
        except (OSError, http.client.HTTPException) as exc:
            # A timeout or reset while the answer is read, or a connection the
            # server closed before answering, is raised by http.client directly.
            reason = "timed out" if isinstance(exc, (socket.timeout, TimeoutError)) else f"{type(exc).__name__}: {exc}"
            raise Unreachable(self._redact(f"opencode at {self.base_url} is unreachable ({what}): {reason}")) from None
        if not raw:
            return status, None
        parsed = self._parse(raw)
        if isinstance(parsed, str):
            raise ApiError(status, parsed, request=f"{what} (not JSON)")
        return status, parsed

    def _parse(self, raw):
        """A body, redacted, as JSON or (when it is not JSON) as text."""
        text = self._redact(raw.decode("utf-8", "replace"))
        try:
            return json.loads(text)
        except ValueError:
            return text

    def call(self, method, path, body=None, query=None):
        """One request: `body` sent as JSON, `query` a dict of query parameters.
        Returns the parsed JSON answer, or None for a 204 or an empty body.
        Raises Unreachable or ApiError (the module docstring)."""
        return self._request(method, path, body, query)[1]

    def _data(self, method, path, body=None, query=None):
        """The `data` member of the answer (None when the server sent null)."""
        status, answer = self._request(method, path, body, query)
        if not isinstance(answer, dict) or "data" not in answer:
            raise ApiError(status, answer, request=f"{method} {path} (no data member)")
        return answer["data"]

    # -- the wrappers: one endpoint each (design 3.2) ---------------------------
    def info(self):
        """GET /api/info: the server's info object (version, pid, urls, ...)."""
        return self.call("GET", "/api/info")

    def ensure_session(self, sid, agent, directory, title, model_ref):
        """POST /api/session. Idempotent: a session with this id is returned
        unchanged (title, agent, model and location are not updated). `model_ref`
        is sent as given ({"providerID", "id"[, "variant"]})."""
        return self._data("POST", "/api/session", {"id": sid, "title": title, "agent": agent,
                                                   "model": model_ref, "location": {"directory": str(directory)}})

    def get_session(self, sid):
        """GET /api/session/{sid}: the session; `model` is its Model.Ref."""
        return self._data("GET", f"/api/session/{_seg(sid)}")

    def set_session_model(self, sid, model_ref):
        """POST /api/session/{sid}/model: applies from the session's next model call on."""
        self.call("POST", f"/api/session/{_seg(sid)}/model", {"model": model_ref})

    def agent_info(self, agent, directory=None):
        """GET /api/agent/{agent}: the agent; `model` is its Model.Ref. With
        `directory`, as resolved at that location (_location); without it, at
        the server's working directory."""
        return self._data("GET", f"/api/agent/{_seg(agent)}", query=_location(directory))

    def default_model(self, directory=None):
        """GET /api/model/default: the resolved default model, or None. With
        `directory`, as resolved at that location (_location)."""
        return self._data("GET", "/api/model/default", query=_location(directory))

    def sessions(self):
        """GET /api/session: the server's first page of sessions (the newest 50)."""
        return self._data("GET", "/api/session")

    def active(self):
        """GET /api/session/active: the ids of the sessions running now."""
        return set(self._data("GET", "/api/session/active") or {})

    def post(self, sid, kind, msg_id, text, description=None, metadata=None, delivery="steer", resume=True):
        """POST /api/session/{sid}/{kind}, `kind` "prompt" or "synthetic": one
        inbox item, idempotent on `msg_id`. Returns the inbox item.

        `description` is sent with a synthetic only: a prompt's body has no such
        field (openapi), and 2.5.1 drops it from a prompt without a word
        (measured 2026-12-17). `metadata` is stored on the message and the model
        does not see it."""
        if kind not in POST_KINDS:
            raise Refused(f"not a post kind: {kind!r} (one of {', '.join(POST_KINDS)})")
        body = {"id": msg_id, "text": text, "delivery": delivery, "resume": resume}
        if description is not None and kind == "synthetic":
            body["description"] = description
        if metadata is not None:
            body["metadata"] = metadata
        return self._data("POST", f"/api/session/{_seg(sid)}/{kind}", body)

    def compact(self, sid, msg_id, delivery="queue"):
        """POST /api/session/{sid}/compact: a compaction item, idempotent on `msg_id`."""
        return self._data("POST", f"/api/session/{_seg(sid)}/compact", {"id": msg_id, "delivery": delivery})

    def messages(self, sid, limit=50):
        """GET /api/session/{sid}/message: the newest `limit` messages, newest
        first (asked for with order=desc, which is also 2.5.1's default)."""
        return self._data("GET", f"/api/session/{_seg(sid)}/message", query={"limit": limit, "order": "desc"})

    def inbox(self, sid):
        """GET /api/session/{sid}/inbox: the items not yet delivered."""
        return self._data("GET", f"/api/session/{_seg(sid)}/inbox")

    def pending_asks(self, directory):
        """Every pending permission request and form at the location
        `directory`, subagent sessions included: GET /api/permission/request
        and GET /api/form, each with location[directory] (the module docstring)."""
        query = _location(directory)
        asks = [Ask("permission", r["sessionID"], r["id"])
                for r in self._data("GET", "/api/permission/request", query=query) or []]
        asks += [Ask("form", f["sessionID"], f["id"]) for f in self._data("GET", "/api/form", query=query) or []]
        return asks

    def reject(self, ask, message):
        """Refuse `ask` with `message`, which its asker (the model) receives: a
        permission is replied to with decision reject, a form is cancelled.
        True when refused here; False when it was already settled (a 404, or a
        form's 409 FormAlreadySettledError: the module docstring)."""
        try:
            if ask.kind == "permission":
                self.call("POST", f"/api/session/{_seg(ask.session_id)}/permission/{_seg(ask.id)}/reply",
                          {"decision": "reject", "message": message})
            elif ask.kind == "form":
                self.call("DELETE", f"/api/session/{_seg(ask.session_id)}/form/{_seg(ask.id)}",
                          query={"message": message})
            else:
                raise Refused(f"not an ask kind: {ask.kind!r} (one of {', '.join(ASK_KINDS)})")
        except ApiError as exc:
            if exc.status == 404:
                return False
            if (ask.kind == "form" and exc.status == 409 and isinstance(exc.body, dict)
                    and exc.body.get("_tag") == "FormAlreadySettledError"):
                return False
            raise
        return True


def _port(text, where):
    """FLEET_OPENCODE_PORT's value as an int, or EnvironmentFault naming `where`."""
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,5}", text) or not PORT_MIN <= int(text) <= PORT_MAX:
        raise EnvironmentFault(f"FLEET_OPENCODE_PORT={text!r} in {where} is not an integer from "
                               f"{PORT_MIN} to {PORT_MAX}")
    return int(text)
