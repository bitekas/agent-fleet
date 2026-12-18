"""Tests for fleetlib.opencode: the client against a loopback stub server built
on http.server, the paths table, the pin, the binary, and Client.for_agent.

No opencode runs here and no request leaves 127.0.0.1. The stub records every
request (method, path, query, headers, JSON body) and answers from a function
each test sets. The answers' shapes are the ones the pinned opencode 2.5.1 gave
(measured 2026-12-17, the module docstring); the stub that filters asks by
location answers the way that server does, so a client sending `?directory=`
gets the server's own directory's (empty) list, as it would from the real one.

Exit 0 every test passed; 1 a test failed; 3 NO VERDICT: nothing failed, but a
negative control below was not built, its plumbing did not pass unmutated, or
its mutant passed, so a green it guards is unproven and no pass is claimed.

NEGATIVE CONTROLS (ControlTest). Each property opencode.py's docstring calls
load-bearing, and each behaviour plan T1's acceptance names, has a check here
that is run a second time against a MUTANT of opencode.py breaking exactly
that; the mutant run must fail, and with the marker named, so it fails for that
reason and not on its own plumbing (one ControlTest test per CONTROLS row):

  S  exception texts not redacted              test_no_error_text_or_repr_carries_the_password
  P  the environment's proxy honoured          test_no_proxy_is_used
  R  a 3xx followed                            test_no_redirect_is_followed
  L  asks filtered with ?directory=            test_pending_asks_merges_both_lists_at_the_location
  F  a form's 409 already-settled raised       test_reject_cancels_a_form
  K  a permission's 404 raised                 test_reject_replies_to_a_permission
  U  a refused port read as ApiError           test_a_refused_port_is_unreachable
  A  the Basic user is not `opencode`          test_the_authorization_header_is_basic_opencode
  N  a 204 answered as {} instead of None      test_a_204_returns_none
  C  an ApiError without the answer's status   test_a_404_raises_api_error_with_its_status_and_body
  E  ensure_session without the model          test_ensure_session_sends_the_model_ref_it_was_given
  D  the answer returned, not its data         test_session_model_agent_and_default_model
  J  set_session_model's body not {"model"}    test_session_model_agent_and_default_model
  B  a prompt sent a description               test_post_and_compact_bodies
  O  messages without order=desc               test_sessions_active_messages_inbox
  T  a path off design 3.2's table             test_paths_equal_the_design_table
  PM the password file's mode not checked      test_read_password_refuses_a_mode_that_grants_the_group_or_others_a_bit
  V  pin entries that disagree accepted        test_entries_that_disagree_are_a_fault
  M  aarch64 mapped to x64                     test_the_machine_type_picks_the_platform_package
  Y  a non-Linux system accepted               test_any_other_system_is_linux_only
  X  a missing binary not named missing        test_a_missing_or_unexecutable_binary_names_the_path_and_fleet_upgrade
  W  the own shell's port not taken from env   test_in_the_agents_own_shell_both_come_from_the_environment
  Z  another agent's environment trusted       test_anywhere_else_the_port_comes_from_the_session_unit
  Q  the listener check gone from _request     test_a_foreign_uid_listener_gets_no_request
  QW 0.0.0.0 not counted as taking 127.0.0.1   test_a_foreign_uid_listener_gets_no_request
  Q6 the tcp6 table not read                   test_a_foreign_uid_listener_gets_no_request
  QM one own listener excusing a foreign one   test_own_and_foreign_together_is_refused
  QN no listener let through                   test_no_listener_is_refused
  QS an entry not in LISTEN counted            test_a_foreign_established_entry_is_ignored
  QP a listener on another port counted        test_a_foreign_listener_on_another_port_is_ignored
  QA a listener on any address counted         test_a_foreign_listener_on_another_address_is_ignored
  QX a malformed line skipped                  test_malformed_text_is_refused
  QR an unreadable table read as empty         test_an_unreadable_file_is_refused
  QE a missing tcp table read as empty         test_a_missing_tcp6_table_means_no_ipv6_listener
  QI a missing tcp6 table refused              test_a_missing_tcp6_table_means_no_ipv6_listener
  QH a host other than 127.0.0.1 let through   test_a_host_other_than_127_0_0_1_is_refused
  QC the check made once and kept              test_the_check_runs_on_every_request
  QY binary() not reading SYSTEMS              test_admitting_a_system_forces_its_check
  QO outside SYSTEMS sent with no seam         test_outside_the_systems_binary_refuses_and_a_request_is_refused
  QV the seam read inside SYSTEMS              test_inside_the_systems_the_variable_is_never_read
  QT the seam ignored outside SYSTEMS          test_outside_the_systems_the_variable_sends_unchecked
  QL the check gone, against the live kernel   test_live_a_foreign_uid_listener_gets_no_request     (Linux)
  QK ::ffff:0.0.0.0 not counted, live          test_live_the_kernel_prints_the_five_forms           (Linux)

and test_the_leak_check_can_fail is plan T1's own control for S: a test-only
subclass that puts the password into its error must fail the same check.

THE LISTENER CHECK is tested from synthetic socket tables (ListenerTest,
OtherSystemsTest: table() points the reader at text written here and pins the
system to Linux), so those tests and their controls run on every system; and
against the running kernel (LiveTest, Linux only, skipped inside this file so
the rest still runs on macOS), where the uid the check requires is replaced,
because a listener of a second uid needs privilege.

Deleting a control turns its check back into one nobody showed can fail.
"""

import ast
import base64
import functools
import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))

from fleetlib import EnvironmentFault, FleetError, Refused, opencode  # noqa: E402
from fleetlib._testkit import REPO, IsolatedTest, write_json  # noqa: E402
from fleetlib.opencode import ApiError, Ask, Client, Unreachable  # noqa: E402

HERE = Path(os.path.realpath(__file__)).parent
INCONCLUSIVE = []
# The reader the table() fixtures wrap, taken before any test replaces it. A
# getattr: LiveTest's RED runs this file against the module as it was before the
# listener check, which has no such function.
LISTENER_UIDS = getattr(opencode, "listener_uids", None)
LINUX = platform.system() == "Linux"
SEAMS = ("FLEET_SERVICE_BACKEND", "FLEET_SYSTEMCTL", "AGENT_DAEMONS_SYSTEMCTL", "FLEET_LAUNCHCTL",
         "FLEET_OPENCODE_PORT", "http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy",
         "ALL_PROXY", "no_proxy", "NO_PROXY")
PW = "pw-FAKE-" + os.urandom(8).hex()
TOKEN = base64.b64encode(f"opencode:{PW}".encode()).decode()
A = "ada"
REF = {"providerID": "openai", "id": "gpt-example-1", "variant": "high"}
OWN = os.getuid()
FOREIGN = OWN + 1
LISTEN, ESTABLISHED, TIME_WAIT = "0A", "01", "06"
# The kernel's socket-table headers and the local-address forms it prints, written
# out by hand as it printed them on an x86_64 host (2026-12-18): fixtures built from
# opencode.py's own sets would agree with any change to them. LiveTest checks the
# five forms that take a connection to 127.0.0.1 against the running kernel.
TCP_HEADER = ("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  "
              "timeout inode")
TCP6_HEADER = ("  sl  local_address                         remote_address                        st "
               "tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode")
FORMS = {"127.0.0.1": "0100007F", "0.0.0.0": "00000000", "127.0.0.2": "0200007F",
         "::": "00000000000000000000000000000000", "::ffff:127.0.0.1": "0000000000000000FFFF00000100007F",
         "::ffff:0.0.0.0": "0000000000000000FFFF000000000000", "::1": "00000000000000000000000001000000"}
TAKES_LOOPBACK = ("127.0.0.1", "0.0.0.0", "::", "::ffff:127.0.0.1", "::ffff:0.0.0.0")


def table_row(n, address, port, state, uid):
    """One row as the kernel prints it: slot, ADDRESS:PORT, remote, state, queues,
    timer, retransmits, uid, timeout, inode and the rest."""
    form = FORMS[address]
    return (f"{n:4d}: {form}:{port:04X} {'0' * len(form)}:0000 {state} 00000000:00000000 00:00000000 "
            f"00000000 {uid:5d}        0 {70000 + n} 1 0000000000000000 100 0 0 10 0")


def tables(rows):
    """(tcp text, tcp6 text) holding `rows`, (address, port, state, uid) each, in
    the table its address belongs to."""
    v4 = [r for r in rows if len(FORMS[r[0]]) == 8]
    v6 = [r for r in rows if len(FORMS[r[0]]) == 32]
    return ("\n".join([TCP_HEADER] + [table_row(n, *r) for n, r in enumerate(v4)]) + "\n",
            "\n".join([TCP6_HEADER] + [table_row(n, *r) for n, r in enumerate(v6)]) + "\n")


def _services_test():
    """services.test.py loaded as a module, for its fake systemctl (one fake for
    both files: a second copy would drift from the first)."""
    spec = importlib.util.spec_from_file_location("fleetlib_services_test", HERE / "services.test.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FAKE_SYSTEMCTL = _services_test().FAKE_SYSTEMCTL


class Stub:
    """A loopback HTTP server: records every request in `requests` and answers
    with `answer(method, path, query) -> (status, body, headers)`. A status of
    None closes the connection without an answer; a body that is a str is sent
    as it is, anything else as JSON."""

    def __init__(self, answer=None):
        self.requests = []
        self.answer = answer or (lambda m, p, q: (200, {"data": None}, {}))
        stub = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def handle_any(self):
                parts = urllib.parse.urlsplit(self.path)
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
                stub.requests.append({"method": self.command, "path": parts.path, "query": query,
                                      "headers": dict(self.headers.items()),
                                      "body": json.loads(raw) if raw else None})
                status, body, headers = stub.answer(self.command, parts.path, query)
                if status is None:
                    self.close_connection = True
                    return
                data = b"" if body is None else (body if isinstance(body, str) else json.dumps(body)).encode()
                try:
                    self.send_response(status)
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    if data:
                        self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    if data:
                        self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    self.close_connection = True     # the client gave up first (the timeout test)

            do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def free_port():
    """A port nothing listens on: bound, then released."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def error_texts(exc):
    """Every text an exception shows: str, repr, args, and a body attribute."""
    return [str(exc), repr(exc), repr(exc.args), json.dumps(getattr(exc, "body", None), default=str)]


class OpencodeTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        for k in SEAMS:
            os.environ.pop(k, None)

    def stub(self, answer=None):
        s = Stub(answer)
        self.addCleanup(s.close)
        return s

    def client(self, stub, **kw):
        return Client(stub.url, PW, **kw)

    def table(self, *rows, tcp=None, tcp6=None):
        """The listener check reads synthetic tables from here on, on a system the
        test pins to Linux: `rows` is (address, port, state, uid) each; `tcp` and
        `tcp6` replace a table's text whole. A second call rewrites the files."""
        t4, t6 = tables(rows)
        self._tcp = self._tcp if hasattr(self, "_tcp") else (self.tmp / "proc-net-tcp", self.tmp / "proc-net-tcp6")
        self._tcp[0].write_text(t4 if tcp is None else tcp)
        self._tcp[1].write_text(t6 if tcp6 is None else tcp6)
        if not hasattr(self, "_table_patched"):
            self._table_patched = True
            self.enterContext(mock.patch.object(opencode, "listener_uids", functools.partial(
                LISTENER_UIDS, tcp=str(self._tcp[0]), tcp6=str(self._tcp[1]))))
            self.enterContext(mock.patch.object(opencode.platform, "system", return_value="Linux"))

    def assertNoSecret(self, texts):
        found = [(t[:120], name) for t in texts for name, s in (("password", PW), ("its base64", TOKEN)) if s in t]
        self.assertEqual(found, [], "an exception text or repr carries the password")


# ===================================================================== the request path

class CallTest(OpencodeTest):
    def test_the_authorization_header_is_basic_opencode(self):
        s = self.stub(lambda m, p, q: (200, {"version": "2.5.1"}, {}))
        self.assertEqual(self.client(s).info(), {"version": "2.5.1"})
        want = "Basic " + base64.b64encode(f"opencode:{PW}".encode()).decode()
        self.assertEqual(s.requests[0]["headers"].get("Authorization"), want,
                         "the header is Basic base64(opencode:<password>)")
        self.assertEqual((s.requests[0]["method"], s.requests[0]["path"]), ("GET", "/api/info"))

    def test_a_204_returns_none(self):
        s = self.stub(lambda m, p, q: (204, None, {}))
        self.assertIsNone(self.client(s).call("POST", "/api/x", {"a": 1}), "a 204 is None")
        self.assertEqual(s.requests[0]["body"], {"a": 1})
        self.assertEqual(s.requests[0]["headers"].get("Content-Type"), "application/json")

    def test_a_404_raises_api_error_with_its_status_and_body(self):
        body = {"_tag": "SessionNotFoundError", "message": "Session not found: ses_x"}
        s = self.stub(lambda m, p, q: (404, body, {}))
        with self.assertRaises(ApiError) as cm:
            self.client(s).get_session("ses_x")
        self.assertEqual((cm.exception.status, cm.exception.body), (404, body), "the ApiError carries the answer's status")
        self.assertIn("GET /api/session/ses_x answered 404", str(cm.exception))
        self.assertIsInstance(cm.exception, FleetError)
        self.assertNotIsInstance(cm.exception, EnvironmentFault, "a call failure is not a missing binary")
        self.assertEqual(cm.exception.exit_code, 3)

    def test_a_5xx_and_a_non_json_2xx_are_api_errors(self):
        s = self.stub(lambda m, p, q: (503, {"_tag": "ServiceUnavailableError"}, {}))
        with self.assertRaises(ApiError) as cm:
            self.client(s).default_model()
        self.assertEqual(cm.exception.status, 503)
        s2 = self.stub(lambda m, p, q: (200, "<html>not opencode</html>", {}))
        with self.assertRaises(ApiError) as cm:
            self.client(s2).info()
        self.assertEqual(cm.exception.status, 200)
        self.assertIn("not JSON", str(cm.exception))
        s3 = self.stub(lambda m, p, q: (200, {"nodata": 1}, {}))
        with self.assertRaises(ApiError) as cm:
            self.client(s3).get_session("ses_x")
        self.assertIn("no data member", str(cm.exception))

    def test_a_refused_port_is_unreachable(self):
        port = free_port()
        # The table claims a listener of this uid, so the listener check passes and
        # the connect itself is refused: the path control U mutates.
        self.table(("127.0.0.1", port, LISTEN, OWN))
        try:
            Client(f"http://127.0.0.1:{port}", PW).info()
            err = None
        except Exception as exc:     # any class: the assertion below names the one it must be
            err = exc
        self.assertIsInstance(err, Unreachable, f"a refused connection is Unreachable, not {err!r}")
        self.assertIn("unreachable", str(err))
        self.assertEqual(err.exit_code, 3)

    def test_a_timeout_and_a_reset_are_unreachable(self):
        s = self.stub(lambda m, p, q: (time.sleep(1.5), (200, {}, {}))[1])
        t0 = time.monotonic()
        with self.assertRaises(Unreachable) as cm:
            self.client(s, timeout=0.3).info()
        self.assertLess(time.monotonic() - t0, 1.4, "the client's timeout ended the wait")
        self.assertIn("timed out", str(cm.exception))
        s2 = self.stub(lambda m, p, q: (None, None, {}))
        with self.assertRaises(Unreachable):
            self.client(s2).info()

    def test_no_proxy_is_used(self):
        target = self.stub(lambda m, p, q: (200, {"version": "direct"}, {}))
        proxy = self.stub(lambda m, p, q: (200, {"version": "via the proxy"}, {}))
        for k in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
            os.environ[k] = proxy.url
        got = self.client(target).info()
        self.assertEqual(proxy.requests, [], "the proxy received the request and its Authorization header")
        self.assertEqual(got, {"version": "direct"})

    def test_no_redirect_is_followed(self):
        elsewhere = self.stub(lambda m, p, q: (200, {"version": "elsewhere"}, {}))
        s = self.stub(lambda m, p, q: (302, None, {"Location": elsewhere.url + "/api/info"}))
        try:
            self.client(s).info()
            followed = True
        except ApiError as exc:
            followed = False
            self.assertEqual(exc.status, 302)
        self.assertFalse(followed or elsewhere.requests, "the client followed the redirect with its header")

    def test_no_error_text_or_repr_carries_the_password(self):
        echo = {"_tag": "InvalidRequestError", "message": f"bad header opencode:{PW} / Basic {TOKEN}"}
        s = self.stub(lambda m, p, q: (400, echo, {}))
        c = self.client(s)
        self.assertNoSecret([repr(c), str(c)])
        with self.assertRaises(ApiError) as cm:
            c.info()
        self.assertEqual(cm.exception.status, 400)
        self.assertNoSecret(error_texts(cm.exception))
        self.assertIn(opencode.REDACTED, cm.exception.body["message"], "control: the echo reached the client")
        s2 = self.stub(lambda m, p, q: (200, f"not json {PW}", {}))
        with self.assertRaises(ApiError) as cm:
            self.client(s2).info()
        self.assertNoSecret(error_texts(cm.exception))
        # Any text that reaches an Unreachable is redacted too: here the base URL.
        with self.assertRaises(Unreachable) as cm:
            Client(f"http://127.0.0.1:{free_port()}/{PW}", PW).info()
        self.assertIn(opencode.REDACTED, str(cm.exception), "control: the URL reached the message")
        self.assertNoSecret(error_texts(cm.exception))

    def test_the_leak_check_can_fail(self):
        # Plan T1 acceptance 2's control: a client that puts the password into
        # its error must fail the same check the real client passes.
        class LeakyClient(Client):
            def call(self, method, path, body=None, query=None):
                raise ApiError(500, {"message": f"pw={self._secrets[0]}"}, request=f"{method} {path}")

        with self.assertRaises(ApiError) as cm:
            LeakyClient("http://127.0.0.1:9", PW).info()
        with self.assertRaises(AssertionError) as fail:
            self.assertNoSecret(error_texts(cm.exception))
        self.assertIn("carries the password", str(fail.exception))

    def test_a_bad_base_url_or_an_empty_password_is_refused(self):
        self.assertFleetError(Refused, Client, "127.0.0.1:4000", PW, exit_code=2)
        self.assertFleetError(Refused, Client, "http://127.0.0.1:4000", "", exit_code=2)

    def test_path_segments_are_quoted(self):
        s = self.stub(lambda m, p, q: (200, {"data": {}}, {}))
        self.client(s).get_session("ses_x/../../api/info")
        self.assertEqual(s.requests[0]["path"], "/api/session/ses_x%2F..%2F..%2Fapi%2Finfo")


# ===================================================================== the wrappers

class WrapperTest(OpencodeTest):
    def test_ensure_session_sends_the_model_ref_it_was_given(self):
        s = self.stub(lambda m, p, q: (200, {"data": {"id": "ses_fleet_ada_20261216T093000"}}, {}))
        c = self.client(s)
        got = c.ensure_session("ses_fleet_ada_20261216T093000", A, Path("/srv/ada/product"), "Ada", REF)
        self.assertEqual(got, {"id": "ses_fleet_ada_20261216T093000"})
        r = s.requests[0]
        self.assertEqual((r["method"], r["path"]), ("POST", "/api/session"))
        self.assertEqual(r["body"], {"id": "ses_fleet_ada_20261216T093000", "title": "Ada", "agent": A,
                                     "model": REF, "location": {"directory": "/srv/ada/product"}},
                         "the body is design 3.2's, the model as given")
        no_variant = {"providerID": "openai", "id": "gpt-example-1"}
        c.ensure_session("ses_y", A, "/srv/ada/product", "Ada", no_variant)
        self.assertEqual(s.requests[1]["body"]["model"], no_variant, "no variant is sent when the ref has none")

    def test_session_model_agent_and_default_model(self):
        answers = {"/api/session/ses_x": {"data": {"id": "ses_x", "model": REF}},
                   f"/api/agent/{A}": {"location": {"directory": "/d"}, "data": {"id": A, "model": REF}},
                   "/api/model/default": {"location": {"directory": "/d"}, "data": {"providerID": "openai", "id": "m"}}}
        s = self.stub(lambda m, p, q: (204, None, {}) if p.endswith("/model") and m == "POST" else (200, answers[p], {}))
        c = self.client(s)
        self.assertEqual(c.get_session("ses_x"), {"id": "ses_x", "model": REF}, "the data object is returned")
        self.assertEqual(c.agent_info(A), {"id": A, "model": REF})
        self.assertEqual(c.default_model(), {"providerID": "openai", "id": "m"})
        self.assertIsNone(c.set_session_model("ses_x", REF))
        self.assertEqual([(r["method"], r["path"], r["query"], r["body"]) for r in s.requests],
                         [("GET", "/api/session/ses_x", {}, None), ("GET", f"/api/agent/{A}", {}, None),
                          ("GET", "/api/model/default", {}, None),
                          ("POST", "/api/session/ses_x/model", {}, {"model": REF})],
                         "each wrapper's request is design 3.2's")
        c.agent_info(A, directory="/srv/ada/product")
        c.default_model(directory="/srv/ada/product")
        for r in s.requests[-2:]:
            self.assertEqual(r["query"], {"location[directory]": ["/srv/ada/product"]}, r["path"])

    def test_default_model_may_be_null(self):
        s = self.stub(lambda m, p, q: (200, {"location": {"directory": "/d"}, "data": None}, {}))
        self.assertIsNone(self.client(s).default_model())

    def test_sessions_active_messages_inbox(self):
        answers = {"/api/session": {"data": [{"id": "ses_a"}], "cursor": {"next": None}},
                   "/api/session/active": {"data": {"ses_a": {"type": "running"}, "ses_b": {"type": "running"}}},
                   "/api/session/ses_a/message": {"data": [{"id": "msg_2"}, {"id": "msg_1"}], "cursor": {}},
                   "/api/session/ses_a/inbox": {"data": [{"id": "msg_3"}]}}
        s = self.stub(lambda m, p, q: (200, answers[p], {}))
        c = self.client(s)
        self.assertEqual(c.sessions(), [{"id": "ses_a"}])
        self.assertEqual(c.active(), {"ses_a", "ses_b"})
        self.assertEqual(c.messages("ses_a"), [{"id": "msg_2"}, {"id": "msg_1"}])
        self.assertEqual(s.requests[-1]["query"], {"limit": ["50"], "order": ["desc"]}, "newest first is asked for")
        c.messages("ses_a", limit=200)
        self.assertEqual(s.requests[-1]["query"]["limit"], ["200"])
        self.assertEqual(c.inbox("ses_a"), [{"id": "msg_3"}])

    def test_post_and_compact_bodies(self):
        s = self.stub(lambda m, p, q: (200, {"data": {"id": "msg_x"}}, {}))
        c = self.client(s)
        meta = {"fleet": {"job": "sched", "born": 1765877400, "gen": 0, "offset": 120}}
        self.assertEqual(c.post("ses_a", "synthetic", "msg_s", "a line", "sched", meta, resume=False), {"id": "msg_x"})
        c.post("ses_a", "prompt", "msg_b", "BOOT", description="boot")
        c.compact("ses_a", "msg_c")
        c.compact("ses_a", "msg_d", delivery="steer")
        got = [(r["path"], r["body"]) for r in s.requests]
        self.assertEqual(got, [
            ("/api/session/ses_a/synthetic", {"id": "msg_s", "text": "a line", "description": "sched",
                                              "metadata": meta, "delivery": "steer", "resume": False}),
            ("/api/session/ses_a/prompt", {"id": "msg_b", "text": "BOOT", "delivery": "steer", "resume": True}),
            ("/api/session/ses_a/compact", {"id": "msg_c", "delivery": "queue"}),
            ("/api/session/ses_a/compact", {"id": "msg_d", "delivery": "steer"})],
            "each body is design 3.2's, and a prompt carries no description")
        self.assertFleetError(Refused, c.post, "ses_a", "shell", "msg_e", "x", exit_code=2)

    def test_pending_asks_merges_both_lists_at_the_location(self):
        here, server_cwd = "/srv/ada/product", "/srv/elsewhere"
        perms = [{"id": "per_1", "sessionID": "ses_a", "action": "read", "resources": ["x.env"]}]
        forms = [{"id": "frm_1", "sessionID": "ses_sub", "title": "t", "fields": [{"key": "k", "type": "boolean"}]}]

        def answer(m, p, q):
            # As 2.5.1 answers: only location[directory] selects a location;
            # without it the server answers for its own working directory.
            where = q.get("location[directory]", [server_cwd])[0]
            data = {"/api/permission/request": perms, "/api/form": forms}[p] if where == here else []
            return 200, {"location": {"directory": where}, "data": data}, {}

        s = self.stub(answer)
        got = self.client(s).pending_asks(here)
        self.assertEqual([(r["path"], r["query"]) for r in s.requests],
                         [("/api/permission/request", {"location[directory]": [here]}),
                          ("/api/form", {"location[directory]": [here]})],
                         "the asks are filtered with location[directory], never directory=")
        self.assertEqual(got, [Ask("permission", "ses_a", "per_1"), Ask("form", "ses_sub", "frm_1")])
        self.assertEqual((got[0].kind, got[0].session_id, got[0].id), ("permission", "ses_a", "per_1"))
        self.assertEqual(self.client(s).pending_asks("/srv/other"), [])

    def test_reject_replies_to_a_permission(self):
        state = {"status": 204}
        s = self.stub(lambda m, p, q: (state["status"], None if state["status"] == 204 else
                                       {"_tag": "PermissionNotFoundError", "message": "Permission request not found"}, {}))
        c = self.client(s)
        ask = Ask("permission", "ses_a", "per_1")
        self.assertIs(c.reject(ask, "Refused: unattended."), True)
        r = s.requests[0]
        self.assertEqual((r["method"], r["path"], r["body"]),
                         ("POST", "/api/session/ses_a/permission/per_1/reply",
                          {"decision": "reject", "message": "Refused: unattended."}))
        state["status"] = 404
        self.assertIs(c.reject(ask, "again"), False, "a 404 means the ask was already answered")
        state["status"] = 500
        with self.assertRaises(ApiError):
            c.reject(ask, "x")

    def test_reject_cancels_a_form(self):
        state = {"status": 204, "tag": None}
        s = self.stub(lambda m, p, q: (state["status"], None if state["status"] == 204 else
                                       {"_tag": state["tag"], "message": "m"}, {}))
        c = self.client(s)
        ask = Ask("form", "ses_sub", "frm_1")
        self.assertIs(c.reject(ask, "Refused: unattended."), True)
        r = s.requests[0]
        self.assertEqual((r["method"], r["path"], r["query"], r["body"]),
                         ("DELETE", "/api/session/ses_sub/form/frm_1", {"message": ["Refused: unattended."]}, None))
        state.update(status=404, tag="FormNotFoundError")
        self.assertIs(c.reject(ask, "x"), False)
        state.update(status=409, tag="FormAlreadySettledError")
        self.assertIs(c.reject(ask, "x"), False, "a 409 FormAlreadySettledError means the form was already settled")
        state.update(status=409, tag="ConflictError")
        with self.assertRaises(ApiError, msg="another 409 is an error"):
            c.reject(ask, "x")
        self.assertFleetError(Refused, c.reject, Ask("question", "ses_a", "q_1"), "x", exit_code=2)

    def test_no_wrapper_reaches_an_experimental_endpoint(self):
        s = self.stub(lambda m, p, q: (200, {"data": {} if not p.endswith(("request", "form")) else []}, {}))
        c = self.client(s)
        c.info(), c.ensure_session("ses_a", A, "/d", "t", REF), c.get_session("ses_a")
        c.set_session_model("ses_a", REF), c.agent_info(A), c.default_model(), c.sessions(), c.active()
        c.post("ses_a", "synthetic", "msg_a", "x"), c.compact("ses_a", "msg_b"), c.messages("ses_a")
        c.inbox("ses_a"), c.pending_asks("/d"), c.reject(Ask("form", "ses_a", "f"), "m")
        self.assertEqual(len(s.requests), 15, "control: every wrapper made its request")
        self.assertEqual([r["path"] for r in s.requests if r["path"].startswith("/api/experimental/")], [])
        self.assertNotIn("/api/experimental", (HERE / "opencode.py").read_text())

    def test_the_module_imports_the_standard_library_and_paths_and_services_only(self):
        # Plan T1 traps: standard library only, and never a child process (a
        # curl would put the password on an argv).
        tree = ast.parse((HERE / "opencode.py").read_text())
        absolute, relative = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                absolute.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    relative.update(a.name for a in node.names if node.module is None)
                    relative.add(node.module or ".")
                else:
                    absolute.add(node.module.split(".")[0])
        self.assertEqual(sorted(absolute - set(sys.stdlib_module_names)), [])
        self.assertNotIn("subprocess", absolute)
        self.assertLessEqual({m for m in relative if m not in (".", "FAULT", "EnvironmentFault", "FleetError",
                                                               "Refused")}, {"paths", "services"})
        self.assertIn("services", relative, "control: the relative imports were read")


# ===================================================================== the listener check

class ListenerTest(OpencodeTest):
    """The check from synthetic socket tables (plan T1a acceptance 1): a real
    stub of this uid listens on the port, so a request the check lets through is
    recorded, and the tables say who listens there."""

    def sent(self, stub, why):
        """The request goes through, and the stub records it."""
        n = len(stub.requests)
        try:
            self.client(stub).info()
        except Unreachable as exc:
            self.fail(f"{why}: refused ({exc})")
        self.assertEqual(len(stub.requests), n + 1, f"{why}: the stub recorded the request")

    def refused(self, stub, why, *words):
        """Unreachable, naming `words` and that no request was made, and the stub
        records nothing."""
        n = len(stub.requests)
        try:
            self.client(stub).info()
            err = None
        except Unreachable as exc:
            err = exc
        self.assertEqual(len(stub.requests), n, f"{why}: the request was made")
        self.assertIsNotNone(err, f"{why}: no Unreachable")
        for w in ("no request was made",) + words:
            self.assertIn(w, str(err), why)
        return err

    def test_own_uid_listeners_are_allowed(self):
        s = self.stub()
        for address in TAKES_LOOPBACK:
            self.table((address, s.port, LISTEN, OWN))
            self.sent(s, f"a listener of this uid on {address} is allowed")

    def test_a_foreign_uid_listener_gets_no_request(self):
        s = self.stub()
        for address in TAKES_LOOPBACK:
            with self.subTest(address=address):
                self.table((address, s.port, LISTEN, FOREIGN))
                self.refused(s, f"a listener of another uid on {address} received the request",
                             f"127.0.0.1:{s.port}", f"uid {FOREIGN}", f"uid is {OWN}")

    def test_a_caller_of_another_uid_root_included_is_refused(self):
        # Every caller runs as the agents user; any other caller, root included,
        # finds the agents uid's server foreign, and both uids are named.
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, 4242))
        for caller in (0, 4243):
            with mock.patch.object(opencode, "own_uid", return_value=caller):
                self.refused(s, f"a caller of uid {caller} sent to the agents uid's listener",
                             "uid 4242", f"uid is {caller}")

    def test_no_listener_is_refused(self):
        s = self.stub()
        self.table(("127.0.0.1", s.port + 1 if s.port < 65535 else s.port - 1, LISTEN, OWN),
                   ("127.0.0.1", s.port, TIME_WAIT, OWN))
        self.refused(s, "no listener: the request went out anyway", f"no listener on 127.0.0.1:{s.port}")
        self.table()
        self.refused(s, "no listener: the request went out anyway", f"no listener on 127.0.0.1:{s.port}")

    def test_own_and_foreign_together_is_refused(self):
        # One listener of this uid does not vouch for the others: every one must be.
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, OWN), ("::", s.port, LISTEN, FOREIGN))
        err = self.refused(s, "own and foreign together: the own listener excused the foreign one",
                           f"uid {FOREIGN}", f"uid is {OWN}")
        self.assertNotIn(f"uid {OWN},", str(err), "only the foreign uid is named as a listener's")

    def test_a_foreign_established_entry_is_ignored(self):
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, OWN), ("127.0.0.1", s.port, ESTABLISHED, FOREIGN),
                   ("0.0.0.0", s.port, TIME_WAIT, 0))
        self.sent(s, "an entry not in LISTEN is not a listener")

    def test_a_foreign_listener_on_another_port_is_ignored(self):
        s = self.stub()
        other = s.port + 1 if s.port < 65535 else s.port - 1
        self.table(("127.0.0.1", s.port, LISTEN, OWN), ("127.0.0.1", other, LISTEN, FOREIGN),
                   ("::", other, LISTEN, FOREIGN))
        self.sent(s, "a listener on another port is not one of this port's")

    def test_a_foreign_listener_on_another_address_is_ignored(self):
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, OWN), ("127.0.0.2", s.port, LISTEN, FOREIGN),
                   ("::1", s.port, LISTEN, FOREIGN))
        self.sent(s, "a listener on 127.0.0.2 or ::1 cannot take a connection to 127.0.0.1")

    def test_malformed_text_is_refused(self):
        # Each table also holds a good row of this uid's listener, so a parser that
        # skipped the bad line would let the request through.
        s = self.stub()
        good = table_row(0, "127.0.0.1", s.port, LISTEN, OWN)
        bad_rows = {
            "a uid that is not a number": table_row(1, "127.0.0.1", s.port, LISTEN, FOREIGN).replace(
                f" {FOREIGN:5d} ", "   uid "),
            "a short row": f"   1: 0100007F:{s.port:04X} 00000000:0000 0A",
            "an address of the wrong width": table_row(1, "::", s.port, LISTEN, FOREIGN),
            "an address that is not hex": table_row(1, "127.0.0.1", s.port, LISTEN, FOREIGN).replace(
                "0100007F", "0100007G"),
            "a port of 5 digits": table_row(1, "127.0.0.1", s.port, LISTEN, FOREIGN).replace(
                f":{s.port:04X} ", f":0{s.port:04X} "),
            "a slot without its colon": table_row(1, "127.0.0.1", s.port, LISTEN, FOREIGN).replace("   1:", "   1"),
            "a blank line": "",
        }
        for name, bad in bad_rows.items():
            with self.subTest(name):
                self.table(tcp=f"{TCP_HEADER}\n{good}\n{bad}\n")
                self.refused(s, f"malformed ({name}): the table was read in part", "does not parse",
                             "proc-net-tcp line 3")
        for name, text in (("no header", f"{good}\n"), ("an empty file", ""), ("not ascii", f"{TCP_HEADER}\n{good}\né\n")):
            with self.subTest(name):
                self.table(tcp=text)
                self.refused(s, f"malformed ({name}): the table was read in part", "proc-net-tcp")

    def test_an_unreadable_file_is_refused(self):
        # A directory, and a file this uid may not read: OSErrors other than a
        # missing file, refused for either table (a missing tcp6 is the next test's).
        s = self.stub()
        for i, name in enumerate(("tcp", "tcp6")):
            with self.subTest(name):
                self.table(("127.0.0.1", s.port, LISTEN, OWN), ("::", s.port, LISTEN, OWN))
                self._tcp[i].unlink()
                self._tcp[i].mkdir()
                self.refused(s, f"an unreadable {name} table read as empty", "cannot read the kernel's socket table",
                             str(self._tcp[i]))
                self._tcp[i].rmdir()
                if os.geteuid() != 0:            # root reads a mode-000 file
                    self.table(("127.0.0.1", s.port, LISTEN, OWN), ("::", s.port, LISTEN, OWN))
                    self._tcp[i].chmod(0)
                    self.refused(s, f"an unreadable {name} table read as empty",
                                 "cannot read the kernel's socket table", str(self._tcp[i]))
                    self._tcp[i].chmod(0o644)

    def test_a_missing_tcp6_table_means_no_ipv6_listener(self):
        # The kernel makes tcp6 whenever IPv6 is present; a host without IPv6 has
        # no tcp6 and no IPv6 listener. A missing tcp is not that: it refuses.
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, OWN))
        self._tcp[1].unlink()
        self.sent(s, "a missing tcp6 table refused a host without IPv6")
        self.table(("127.0.0.1", s.port, LISTEN, FOREIGN))
        self._tcp[1].unlink()
        self.refused(s, "a missing tcp6 table excused a foreign tcp listener", f"uid {FOREIGN}")
        self.table()
        self._tcp[1].unlink()
        self.refused(s, "a missing tcp6 table excused no listener", f"no listener on 127.0.0.1:{s.port}")
        self.table(("::", s.port, LISTEN, OWN))
        self._tcp[0].unlink()
        self.refused(s, "a missing tcp table read as empty", "cannot read the kernel's socket table",
                     str(self._tcp[0]))

    def test_a_host_other_than_127_0_0_1_is_refused(self):
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, OWN))
        for url in (f"http://localhost:{s.port}", f"http://127.0.0.2:{s.port}", f"https://127.0.0.1:{s.port}",
                    f"http://user@127.0.0.1:{s.port}", f"http://127.0.0.1:0{s.port}", "http://127.0.0.1",
                    f"http://[::1]:{s.port}"):
            with self.subTest(url):
                n = len(s.requests)
                with self.assertRaises(Unreachable, msg=f"another host ({url}) was sent the request") as cm:
                    Client(url, PW).info()
                self.assertIn("no request was made", str(cm.exception), f"another host ({url}) was sent the request")
                self.assertIn("http://127.0.0.1:<port> only", str(cm.exception))
                self.assertEqual(len(s.requests), n, f"another host ({url}) was sent the request")
        self.sent(s, "control: the stub's own http://127.0.0.1:<port> goes through")

    def test_the_check_runs_on_every_request(self):
        # The server restarts under a long-lived Client: one passed check is not
        # carried to the next request.
        s = self.stub()
        c = self.client(s)
        self.table(("127.0.0.1", s.port, LISTEN, OWN))
        c.info()
        self.table(("127.0.0.1", s.port, LISTEN, FOREIGN))
        with self.assertRaises(Unreachable, msg="the check was cached from the first request"):
            c.info()
        self.assertEqual(len(s.requests), 1, "the check was cached from the first request")

    def test_the_parser_reads_a_kernel_shaped_table(self):
        tcp, tcp6 = tables([("127.0.0.1", 47800, LISTEN, OWN), ("127.0.0.1", 47800, ESTABLISHED, 0),
                            ("0.0.0.0", 22, LISTEN, 0), ("127.0.0.1", 47801, LISTEN, FOREIGN),
                            ("::", 47800, LISTEN, FOREIGN), ("::1", 47800, LISTEN, 7)])
        p4, p6 = self.tmp / "tcp", self.tmp / "tcp6"
        p4.write_text(tcp)
        p6.write_text(tcp6)
        self.assertEqual(opencode.listener_uids(47800, tcp=str(p4), tcp6=str(p6)), [OWN, FOREIGN])
        self.assertEqual(opencode.listener_uids(22, tcp=str(p4), tcp6=str(p6)), [0])
        self.assertEqual(opencode.listener_uids(47802, tcp=str(p4), tcp6=str(p6)), [])


class OtherSystemsTest(OpencodeTest):
    """Plan T1a acceptance 3: SYSTEMS is the one predicate binary() and the check
    read; outside it the Client refuses unless the test suites' seam is set."""

    def on(self, system, unchecked=None):
        env = mock.patch.dict(os.environ)
        self.enterContext(env)
        os.environ.pop(opencode.UNCHECKED, None)
        if unchecked is not None:
            os.environ[opencode.UNCHECKED] = unchecked
        self.enterContext(mock.patch.object(opencode.platform, "system", return_value=system))
        self.enterContext(mock.patch.object(opencode.platform, "machine", return_value="arm64"))

    def no_proc(self):
        def read(*a, **kw):
            raise AssertionError("outside SYSTEMS the /proc reader was called")
        self.enterContext(mock.patch.object(opencode, "listener_uids", read))

    def test_outside_the_systems_binary_refuses_and_a_request_is_refused(self):
        s = self.stub()
        self.on("Darwin")
        self.no_proc()
        err = self.assertFleetError(EnvironmentFault, opencode.binary, self.tmp / "fleet", exit_code=3)
        self.assertIn("the opencode harness runs on Linux only in this release", str(err))
        for value in (None, "0", "yes", "1 "):
            with self.subTest(value=value):
                if value is not None:
                    os.environ[opencode.UNCHECKED] = value
                with self.assertRaises(Unreachable, msg="outside SYSTEMS the request was sent unchecked") as cm:
                    self.client(s).info()
                self.assertIn("the listener check runs on Linux only; this host runs Darwin", str(cm.exception))
                self.assertEqual(s.requests, [], "outside SYSTEMS the request was sent unchecked")

    def test_outside_the_systems_the_variable_sends_unchecked(self):
        s = self.stub()
        self.on("Darwin", unchecked="1")
        self.no_proc()
        try:
            self.client(s).info()
        except Unreachable as exc:
            self.fail(f"the seam did not let the request through: {exc}")
        self.assertEqual(len(s.requests), 1, "the seam did not let the request through")

    def test_inside_the_systems_the_variable_is_never_read(self):
        s = self.stub()
        self.table(("127.0.0.1", s.port, LISTEN, FOREIGN))
        self.on("Linux", unchecked="1")
        with self.assertRaises(Unreachable, msg="inside SYSTEMS the variable let a foreign listener through"):
            self.client(s).info()
        self.assertEqual(s.requests, [], "inside SYSTEMS the variable let a foreign listener through")

    def test_admitting_a_system_forces_its_check(self):
        s = self.stub()
        self.on("Darwin", unchecked="1")
        self.enterContext(mock.patch.object(opencode, "SYSTEMS", frozenset({"Linux", "Darwin"})))
        missing = self.tmp / "no-proc" / "tcp"
        self.enterContext(mock.patch.object(opencode, "listener_uids", functools.partial(
            LISTENER_UIDS, tcp=str(missing), tcp6=str(missing))))
        with self.assertRaises(Unreachable, msg="an admitted system was sent the request unchecked") as cm:
            self.client(s).info()
        self.assertIn(str(missing), str(cm.exception))
        self.assertEqual(s.requests, [], "an admitted system was sent the request unchecked")
        err = self.assertFleetError(EnvironmentFault, opencode.binary, self.tmp / "fleet", exit_code=3)
        self.assertNotIn("Linux only", str(err), "binary() reads SYSTEMS: an admitted system gets past it")
        self.assertIn("is missing", str(err))


@unittest.skipUnless(LINUX, "the live listener check reads /proc/net/tcp, which only Linux has")
class LiveTest(OpencodeTest):
    """Plan T1a acceptance 2, against the running kernel's own tables. A second
    uid needs privilege, so the uid the check requires is replaced instead: the
    stub then listens as a foreign uid. `create=True`: the RED is this test run
    against the module as it was before the check, which has no own_uid()."""

    def test_live_a_foreign_uid_listener_gets_no_request(self):
        s = self.stub()

        def carrying():
            return sum(r["headers"].get("Authorization") == f"Basic {TOKEN}" for r in s.requests)
        self.client(s).info()
        self.assertEqual(carrying(), 1, "control: the real table shows the stub as this uid's, and it got the password")
        with mock.patch.object(opencode, "own_uid", create=True, return_value=OWN + 1):
            try:
                self.client(s).info()
                err = None
            except Unreachable as exc:
                err = exc
        self.assertEqual(carrying(), 1, "live: a listener of another uid received the password")
        self.assertEqual(len(s.requests), 1, "live: a listener of another uid received a request")
        self.assertIsNotNone(err)
        self.assertIn(f"127.0.0.1:{s.port} has a listener of uid {OWN}, and this process's uid is {OWN + 1}",
                      str(err))

    def test_live_the_kernel_prints_the_five_forms(self):
        # Each address bound for real: the five that take a connection to
        # 127.0.0.1 read as listeners of this uid, the two that do not read as none.
        for address, counted in [(a, True) for a in TAKES_LOOPBACK] + [("127.0.0.2", False), ("::1", False)]:
            with self.subTest(address=address):
                sock = socket.socket(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM)
                self.addCleanup(sock.close)
                sock.bind((address, 0))
                sock.listen(1)
                port = sock.getsockname()[1]
                self.assertEqual(opencode.listener_uids(port), [OWN] if counted else [],
                                 f"the kernel's form of {address} is not read as the module expects")


# ===================================================================== paths, pin, binary

# Design 3.2's table, written out by hand: a test that built these from the
# module would agree with any change to it.
TABLE = {
    "credential_file": "{home}/secrets/personal/claude-auth.env",
    "password_file": "{home}/secrets/personal/opencode-password",
    "root": "{home}/state/opencode",
    "session_file": "{home}/state/opencode/session-id",
    "bridge_state": "{home}/state/opencode/bridge.json",
    "supervisor_pid": "{home}/state/opencode/supervisor.pid",
    "lock": "{home}/state/opencode/supervisor.lock",
    "shell_env": "{home}/state/opencode/shell.env",
    "catalog_file": "{home}/state/opencode/catalog.json",
    "xdg_config": "{home}/state/opencode/xdg/config",
    "xdg_data": "{home}/state/opencode/xdg/data",
    "xdg_state": "{home}/state/opencode/xdg/state",
    "xdg_cache": "{home}/state/opencode/xdg/cache",
    "tmp": "{home}/state/opencode/tmp",
    "pty": "{home}/state/opencode/pty",
    "skills": "{home}/state/opencode/skills",
    "config_file": "{home}/state/opencode/xdg/config/opencode/opencode.jsonc",
    "agents_dir": "{home}/state/opencode/xdg/config/opencode/agents",
    "database": "{home}/state/opencode/xdg/data/opencode/opencode.db",
}


class PathsTest(OpencodeTest):
    def test_paths_equal_the_design_table(self):
        home = "/srv/agents/ada"
        p = opencode.paths(home)
        got = {f: str(getattr(p, f)) for f in p.__dataclass_fields__}
        self.assertEqual(got, {k: v.format(home=home) for k, v in TABLE.items()}, "paths() is design 3.2's table")
        self.assertEqual(opencode.paths(Path(home)), p, "a str and a Path home give the same paths")
        with self.assertRaises(Exception, msg="frozen"):
            p.root = Path("/x")

    def test_read_password_strips_and_names_only_the_path(self):
        home = self.tmp / "agents" / A
        pf = opencode.paths(home).password_file
        err = self.assertFleetError(EnvironmentFault, opencode.read_password, home, exit_code=3)
        self.assertIn(str(pf), str(err))
        pf.parent.mkdir(parents=True)
        pf.write_text("  \n")
        # 600 as the supervisor makes it: under the usual umask the file is 644,
        # and the mode refusal would then answer for the emptiness under test.
        pf.chmod(0o600)
        err = self.assertFleetError(EnvironmentFault, opencode.read_password, home, exit_code=3)
        self.assertIn(f"{pf} is empty", str(err))
        pf.write_text(PW + "\n")
        self.assertEqual(opencode.read_password(home), PW)

    def test_read_password_refuses_a_mode_that_grants_the_group_or_others_a_bit(self):
        """Design 3.2: a password another uid may have read is never used. Each
        bit of 0o077 alone is refused, naming the file and the mode and never the
        password; 600 and 400 are read."""
        home = self.tmp / "agents" / A
        pf = opencode.paths(home).password_file
        pf.parent.mkdir(parents=True)
        pf.write_text(PW + "\n")
        for mode in (0o640, 0o620, 0o610, 0o604, 0o602, 0o601, 0o644):
            pf.chmod(mode)
            try:
                opencode.read_password(home)
            except EnvironmentFault as err:
                self.assertEqual(err.exit_code, 3, f"exit code of {err!r}")
                # Design 3.3 step 2: the refusal says what the fault calls for, a new
                # password, because a chmod alone keeps one another uid may have read.
                self.assertEqual(f"{pf} has mode {mode:o}; another uid may have read the password: delete the "
                                 f"file and restart the agent's session unit, which writes a new one (a chmod 600 "
                                 f"would keep the old password in force)", str(err))
                self.assertNotIn(PW, str(err), "the refusal never carries the password")
            else:
                self.fail(f"a password file of mode {mode:o} was read past: a password another uid "
                          f"may have read is used")
        for mode in (0o600, 0o400):
            pf.chmod(mode)
            self.assertEqual(opencode.read_password(home), PW, f"mode {mode:o} is the owner's alone")


class PinTest(OpencodeTest):
    def pin(self, deps):
        fleet = self.tmp / "fleet"
        write_json(fleet / "systemd" / "opencode" / "package.json",
                   {"name": "agent-fleet-opencode", "private": True, **({"optionalDependencies": deps}
                                                                          if deps is not None else {})})
        return fleet

    def test_one_version_for_every_entry(self):
        fleet = self.pin({"@opencode/cli-linux-x64": "2.5.1", "@opencode/cli-linux-arm64": "2.5.1"})
        self.assertEqual(opencode.pinned_version(fleet), "2.5.1")
        self.assertEqual(opencode.pinned_version(str(fleet)), "2.5.1")

    def test_entries_that_disagree_are_a_fault(self):
        fleet = self.pin({"@opencode/cli-linux-x64": "2.5.1", "@opencode/cli-linux-arm64": "2.5.2"})
        err = self.assertFleetError(EnvironmentFault, opencode.pinned_version, fleet, exit_code=3)
        self.assertIn("more than one", str(err))
        self.assertIn("2.5.2", str(err))

    def test_a_range_no_entry_or_no_file_is_a_fault(self):
        for deps in ({"@opencode/cli-linux-x64": "^2.5.1"}, {}, None):
            self.assertFleetError(EnvironmentFault, opencode.pinned_version, self.pin(deps), exit_code=3)
        err = self.assertFleetError(EnvironmentFault, opencode.pinned_version, self.tmp / "nofleet", exit_code=3)
        self.assertIn("package.json", str(err))
        (self.tmp / "fleet" / "systemd" / "opencode" / "package.json").write_text("{not json")
        self.assertFleetError(EnvironmentFault, opencode.pinned_version, self.tmp / "fleet", exit_code=3)


class BinaryTest(OpencodeTest):
    def setUp(self):
        super().setUp()
        self.fleet = self.tmp / "fleet"
        self.bins = {}
        for arch in ("x64", "arm64"):
            b = self.fleet / "systemd" / "opencode" / "node_modules" / "@opencode" / f"cli-linux-{arch}" / "bin" / "opencode"
            b.parent.mkdir(parents=True)
            b.write_text("#!/bin/sh\n")
            b.chmod(0o755)
            self.bins[arch] = b

    def on(self, system, machine):
        return mock.patch.multiple(opencode.platform, system=mock.Mock(return_value=system),
                                   machine=mock.Mock(return_value=machine))

    def test_the_machine_type_picks_the_platform_package(self):
        for machine, arch in (("x86_64", "x64"), ("amd64", "x64"), ("aarch64", "arm64"), ("arm64", "arm64")):
            with self.on("Linux", machine):
                self.assertEqual(opencode.binary(self.fleet), self.bins[arch], f"{machine} picks cli-linux-{arch}")

    def test_any_other_system_is_linux_only(self):
        with self.on("Darwin", "arm64"):
            err = self.assertFleetError(EnvironmentFault, opencode.binary, self.fleet, exit_code=3)
        self.assertIn("the opencode harness runs on Linux only in this release", str(err))

    def test_any_other_machine_type_is_a_fault(self):
        with self.on("Linux", "riscv64"):
            err = self.assertFleetError(EnvironmentFault, opencode.binary, self.fleet, exit_code=3)
        self.assertIn("riscv64", str(err))

    def test_a_missing_or_unexecutable_binary_names_the_path_and_fleet_upgrade(self):
        self.bins["x64"].chmod(0o644)
        with self.on("Linux", "x86_64"):
            err = self.assertFleetError(EnvironmentFault, opencode.binary, self.fleet, exit_code=3)
        self.assertIn(str(self.bins["x64"]), str(err))
        self.assertIn("fleet upgrade", str(err))
        self.bins["x64"].unlink()
        with self.on("Linux", "x86_64"):
            err = self.assertFleetError(EnvironmentFault, opencode.binary, self.fleet, exit_code=3)
        self.assertIn(str(self.bins["x64"]), str(err))
        self.assertIn("fleet upgrade", str(err))
        self.assertIn(f"{self.bins['x64']} is missing", str(err), "a missing binary is named missing")


# ===================================================================== for_agent

class ForAgentTest(OpencodeTest):
    def setUp(self):
        super().setUp()
        self.agents = self.tmp / "agents"
        write_json(self.tmp / "host.json", {"schema": 1, "agents_root": str(self.agents),
                                            "fleet_checkout": str(self.tmp / "fleet"),
                                            "claims_dir": str(self.tmp / "claims")})
        os.environ["FLEET_HOST_CONFIG"] = str(self.tmp / "host.json")
        os.environ["FLEET_SERVICE_BACKEND"] = "systemd"
        self.s = self.stub(lambda m, p, q: (200, {"version": "2.5.1"}, {}))

    def password(self, agent):
        pf = opencode.paths(self.agents / agent).password_file
        pf.parent.mkdir(parents=True, exist_ok=True)
        pf.write_text(PW + "\n")
        pf.chmod(0o600)      # as the supervisor makes it; read_password() refuses any other

    def units(self, env):
        fake = self.tmp / "systemctl"
        fake.write_text(FAKE_SYSTEMCTL)
        fake.chmod(0o755)
        os.environ["FLEET_SYSTEMCTL"] = str(fake)
        state = {f"claude-agent-{A}.service": {"LoadState": "loaded", "Environment": env}} if env is not None else {}
        (self.tmp / "units.json").write_text(json.dumps(state))
        os.environ["FAKE_SYSTEMCTL_STATE"] = str(self.tmp / "units.json")
        os.environ["FAKE_SYSTEMCTL_CALLS"] = str(self.tmp / "calls.log")

    def test_in_the_agents_own_shell_both_come_from_the_environment(self):
        self.password(A)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.agents / A / ".claude")
        os.environ["FLEET_OPENCODE_PORT"] = str(self.s.port)
        os.environ["FLEET_SYSTEMCTL"] = str(self.tmp / "no-systemctl")   # any unit read would fail
        try:
            c = Client.for_agent(A)
        except FleetError as exc:
            self.fail(f"in the agent's own shell nothing reads the unit: {exc}")
        self.assertEqual(c.base_url, f"http://127.0.0.1:{self.s.port}")
        self.assertEqual(c.info(), {"version": "2.5.1"})
        self.assertEqual(self.s.requests[0]["headers"]["Authorization"], f"Basic {TOKEN}",
                         "the password file's trailing newline is not part of the password")

    def test_anywhere_else_the_port_comes_from_the_session_unit(self):
        self.password(A)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.agents / "grace" / ".claude")
        os.environ["FLEET_OPENCODE_PORT"] = "1"      # another agent's environment: never read
        self.units(f"CLAUDE_CONFIG_DIR={self.agents}/{A}/.claude FLEET_AGENT_HARNESS=opencode "
                   f"FLEET_OPENCODE_PORT={self.s.port} FLEET_AGENT_AUTH=api-key")
        try:
            c = Client.for_agent(A)
        except FleetError as exc:
            self.fail(f"another agent's environment is never read: {exc}")
        self.assertEqual(c.info(), {"version": "2.5.1"})
        self.assertEqual(self.s.requests[0]["headers"]["Authorization"], f"Basic {TOKEN}")

    def test_a_claude_code_agent_no_unit_or_a_bad_port_is_a_fault(self):
        self.password(A)
        for env, words in ((f"CLAUDE_CONFIG_DIR={self.agents}/{A}/.claude", "claude-code"),
                           (None, "not loaded"),
                           ("FLEET_AGENT_HARNESS=opencode FLEET_OPENCODE_PORT=80", "FLEET_OPENCODE_PORT='80'"),
                           ("FLEET_AGENT_HARNESS=opencode", "FLEET_OPENCODE_PORT=None")):
            self.units(env)
            err = self.assertFleetError(EnvironmentFault, Client.for_agent, A, exit_code=3)
            self.assertIn(words, str(err))
        self.units("FLEET_AGENT_HARNESS=aider")
        self.assertFleetError(Refused, Client.for_agent, A, exit_code=2)
        self.assertFleetError(Refused, Client.for_agent, "../x", exit_code=2)

    def test_a_missing_password_file_names_it(self):
        self.units(f"FLEET_AGENT_HARNESS=opencode FLEET_OPENCODE_PORT={self.s.port}")
        err = self.assertFleetError(EnvironmentFault, Client.for_agent, A, exit_code=3)
        self.assertIn(str(opencode.paths(self.agents / A).password_file), str(err))


# ===================================================================== negative controls

CONTROLS = {
    # name: (old text, new text, test id, marker its mutant run must print)
    "S": ("        for secret in self._secrets:\n            text = text.replace(secret, REDACTED)\n        return text\n",
          "        return text\n",
          "CallTest.test_no_error_text_or_repr_carries_the_password", "carries the password"),
    "P": ("urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())",
          "urllib.request.build_opener(_NoRedirect())",
          "CallTest.test_no_proxy_is_used", "the proxy received the request"),
    "R": ("urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())",
          "urllib.request.build_opener(urllib.request.ProxyHandler({}))",
          "CallTest.test_no_redirect_is_followed", "followed the redirect"),
    "L": ('    return None if directory is None else {"location[directory]": str(directory)}\n',
          '    return None if directory is None else {"directory": str(directory)}\n',
          "WrapperTest.test_pending_asks_merges_both_lists_at_the_location", "never directory="),
    "F": ('            if (ask.kind == "form" and exc.status == 409',
          '            if (False and exc.status == 409',
          "WrapperTest.test_reject_cancels_a_form", "a 409 FormAlreadySettledError means"),
    "K": ("            if exc.status == 404:\n                return False\n",
          "            if False:\n                return False\n",
          "WrapperTest.test_reject_replies_to_a_permission", "a 404 means the ask was already answered"),
    "U": ("        except urllib.error.URLError as exc:\n            raise Unreachable(",
          "        except urllib.error.URLError as exc:\n            raise ApiError(0, str(exc.reason)) from None\n"
          "            raise Unreachable(",
          "CallTest.test_a_refused_port_is_unreachable", "a refused connection is Unreachable"),
    "A": ('USER = "opencode"\n', 'USER = "admin"\n',
          "CallTest.test_the_authorization_header_is_basic_opencode", "Basic base64(opencode:<password>)"),
    "N": ("        if not raw:\n            return status, None\n",
          "        if not raw:\n            return status, {}\n",
          "CallTest.test_a_204_returns_none", "a 204 is None"),
    "C": ("            raise ApiError(exc.code, self._parse(raw), request=what) from None\n",
          "            raise ApiError(500, self._parse(raw), request=what) from None\n",
          "CallTest.test_a_404_raises_api_error_with_its_status_and_body", "carries the answer's status"),
    "E": ('{"id": sid, "title": title, "agent": agent,\n                                                   '
          '"model": model_ref, "location"',
          '{"id": sid, "title": title, "agent": agent,\n                                                   '
          '"location"',
          "WrapperTest.test_ensure_session_sends_the_model_ref_it_was_given", "the model as given"),
    "D": ('        return answer["data"]\n', "        return answer\n",
          "WrapperTest.test_session_model_agent_and_default_model", "the data object is returned"),
    "J": ('/model", {"model": model_ref})\n', '/model", model_ref)\n',
          "WrapperTest.test_session_model_agent_and_default_model", "each wrapper's request is design 3.2's"),
    "B": ('        if description is not None and kind == "synthetic":\n', "        if description is not None:\n",
          "WrapperTest.test_post_and_compact_bodies", "a prompt carries no description"),
    "O": ('query={"limit": limit, "order": "desc"})', 'query={"limit": limit})',
          "WrapperTest.test_sessions_active_messages_inbox", "newest first is asked for"),
    "T": ('        password_file=secrets / "opencode-password",\n', '        password_file=secrets / "opencode.password",\n',
          "PathsTest.test_paths_equal_the_design_table", "design 3.2's table"),
    "PM": ("            if mode & 0o077:\n", "            if False:\n",
           "PathsTest.test_read_password_refuses_a_mode_that_grants_the_group_or_others_a_bit", "was read past"),
    "V": ("    if len(versions) != 1:\n", "    if False:\n",
          "PinTest.test_entries_that_disagree_are_a_fault", "EnvironmentFault not raised"),
    "M": ('"aarch64": "arm64"', '"aarch64": "x64"',
          "BinaryTest.test_the_machine_type_picks_the_platform_package", "aarch64 picks cli-linux-arm64"),
    "Y": ("    if system not in SYSTEMS:\n        raise EnvironmentFault(", "    if False:\n        raise EnvironmentFault(",
          "BinaryTest.test_any_other_system_is_linux_only", "EnvironmentFault not raised"),
    "X": ("    if not path.is_file():\n", "    if False:\n",
          "BinaryTest.test_a_missing_or_unexecutable_binary_names_the_path_and_fleet_upgrade",
          "a missing binary is named missing"),
    "W": ('        if own_home is not None and own_home.name == agent and os.environ.get("FLEET_OPENCODE_PORT"):\n',
          "        if False:\n",
          "ForAgentTest.test_in_the_agents_own_shell_both_come_from_the_environment", "nothing reads the unit"),
    "Z": ('        if own_home is not None and own_home.name == agent and os.environ.get("FLEET_OPENCODE_PORT"):\n',
          '        if own_home is not None and os.environ.get("FLEET_OPENCODE_PORT"):\n',
          "ForAgentTest.test_anywhere_else_the_port_comes_from_the_session_unit", "another agent's environment is never read"),
    # The listener check (plan T1a), from synthetic tables, so each runs on every system.
    "Q": ("        refusal = _refusal(self.base_url)\n", "        refusal = None\n",
          "ListenerTest.test_a_foreign_uid_listener_gets_no_request",
          "a listener of another uid on 127.0.0.1 received the request"),
    "QW": ('TCP_LOOPBACK = frozenset({"0100007F", "00000000"})', 'TCP_LOOPBACK = frozenset({"0100007F"})',
           "ListenerTest.test_a_foreign_uid_listener_gets_no_request",
           "a listener of another uid on 0.0.0.0 received the request"),
    "Q6": ("(tcp, 8, TCP_LOOPBACK, False),\n                                                    (tcp6, 32, TCP6_LOOPBACK, True))",
           "(tcp, 8, TCP_LOOPBACK, False),)",
           "ListenerTest.test_a_foreign_uid_listener_gets_no_request",
           "a listener of another uid on :: received the request"),
    "QM": ("    foreign = sorted(set(uids) - {own})\n",
           "    foreign = [] if own in uids else sorted(set(uids) - {own})\n",
           "ListenerTest.test_own_and_foreign_together_is_refused", "own and foreign together"),
    "QN": ("    if not uids:\n", "    if False:\n",
           "ListenerTest.test_no_listener_is_refused", "no listener: the request went out anyway"),
    "QS": ('            if row["state"].upper() != LISTEN:\n                continue\n', "",
           "ListenerTest.test_a_foreign_established_entry_is_ignored", "an entry not in LISTEN is not a listener"),
    "QP": ('            if int(row["port"], 16) != port:\n                continue\n', "",
           "ListenerTest.test_a_foreign_listener_on_another_port_is_ignored", "a listener on another port"),
    "QA": ('            if row["address"].upper() not in accepting:\n                continue\n', "",
           "ListenerTest.test_a_foreign_listener_on_another_address_is_ignored",
           "cannot take a connection to 127.0.0.1"),
    "QX": ('                raise ValueError(f"{path} line {n} does not parse: {line.strip()[:120]!r}")\n',
           "                continue\n",
           "ListenerTest.test_malformed_text_is_refused", "the table was read in part"),
    "QR": ("    except (OSError, ValueError) as exc:\n",
           "    except OSError:\n        return None\n    except ValueError as exc:\n",
           "ListenerTest.test_an_unreadable_file_is_refused", "table read as empty"),
    "QE": ("(tcp, 8, TCP_LOOPBACK, False)", "(tcp, 8, TCP_LOOPBACK, True)",
           "ListenerTest.test_a_missing_tcp6_table_means_no_ipv6_listener", "a missing tcp table read as empty"),
    "QI": ("(tcp6, 32, TCP6_LOOPBACK, True)", "(tcp6, 32, TCP6_LOOPBACK, False)",
           "ListenerTest.test_a_missing_tcp6_table_means_no_ipv6_listener",
           "a missing tcp6 table refused a host without IPv6"),
    "QH": ('    if parts.scheme != "http" or port is None or parts.netloc != f"{LOOPBACK}:{port}":\n',
           "    if port is None:\n",
           "ListenerTest.test_a_host_other_than_127_0_0_1_is_refused", "was sent the request"),
    "QC": ("        refusal = _refusal(self.base_url)\n",
           '        refusal = self.__dict__.setdefault("_once", _refusal(self.base_url))\n',
           "ListenerTest.test_the_check_runs_on_every_request", "the check was cached"),
    "QY": ("    if system not in SYSTEMS:\n        raise EnvironmentFault(",
           '    if system != "Linux":\n        raise EnvironmentFault(',
           "OtherSystemsTest.test_admitting_a_system_forces_its_check", "binary() reads SYSTEMS"),
    "QO": ('        return f"the listener check runs on {SYSTEMS_TEXT} only; this host runs {system}"\n',
           "        return None\n",
           "OtherSystemsTest.test_outside_the_systems_binary_refuses_and_a_request_is_refused",
           "outside SYSTEMS the request was sent unchecked"),
    "QV": ('    system = platform.system()\n    if system not in SYSTEMS:\n        if os.environ.get(UNCHECKED) == "1":\n'
           "            return None\n",
           '    system = platform.system()\n    if os.environ.get(UNCHECKED) == "1":\n        return None\n'
           "    if system not in SYSTEMS:\n",
           "OtherSystemsTest.test_inside_the_systems_the_variable_is_never_read",
           "inside SYSTEMS the variable let a foreign listener through"),
    "QT": ('        if os.environ.get(UNCHECKED) == "1":\n', "        if False:\n",
           "OtherSystemsTest.test_outside_the_systems_the_variable_sends_unchecked",
           "the seam did not let the request through"),
}
# LiveTest is skipped on any system but Linux, where its mutant run would pass
# by judging nothing and read as a control that cannot fail: its rows exist on
# Linux only, and the synthetic rows above carry the same properties everywhere.
if LINUX:
    CONTROLS.update({
        "QL": ("        refusal = _refusal(self.base_url)\n", "        refusal = None\n",
               "LiveTest.test_live_a_foreign_uid_listener_gets_no_request",
               "live: a listener of another uid received the password"),
        "QK": ('"0000000000000000FFFF00000100007F",\n                           "0000000000000000FFFF000000000000"})',
               '"0000000000000000FFFF00000100007F"})',
               "LiveTest.test_live_the_kernel_prints_the_five_forms",
               "the kernel's form of ::ffff:0.0.0.0 is not read"),
    })


class ControlTest(unittest.TestCase):
    """Each control: build a copy of lib/fleetlib with the mutation, run its one
    test there, and require that run to fail with its marker. The same test is
    first run in an UNMUTATED copy and must pass there, so a mutant failing on
    the copy's own plumbing is not counted as the control working."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="fleet-opencode-controls-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def copy(self, name, old=None, new=None):
        """A tree <tmp>/<name>/ with lib/fleetlib copied (opencode.py mutated) and
        tests/ linked; None when `old` does not occur exactly once."""
        root = self.tmp / name
        lib = root / "lib" / "fleetlib"
        lib.mkdir(parents=True)
        for p in HERE.glob("*.py"):
            shutil.copy(p, lib / p.name)
        (root / "tests").symlink_to(REPO / "tests")
        if old is not None:
            text = (lib / "opencode.py").read_text()
            if text.count(old) != 1:
                return None
            (lib / "opencode.py").write_text(text.replace(old, new))
        return lib / "opencode.test.py"

    def run_one(self, test_file, test_id):
        env = {k: v for k, v in os.environ.items() if k not in SEAMS}
        return subprocess.run([sys.executable, "-B", str(test_file), test_id], capture_output=True,
                              text=True, env=env, timeout=300)

    def control(self, key):
        old, new, test_id, marker = CONTROLS[key]
        base = self.run_one(self.copy(f"base-{key}"), test_id)
        if base.returncode != 0:
            INCONCLUSIVE.append(f"{key}: {test_id} fails in an unmutated copy (plumbing): {base.stderr[-400:]}")
            return
        if "Ran 1 test" not in base.stderr:
            INCONCLUSIVE.append(f"{key}: the unmutated run did not run {test_id}")
            return
        mutant = self.copy(f"mutant-{key}", old, new)
        if mutant is None:
            INCONCLUSIVE.append(f"{key}: the mutated text no longer occurs exactly once in opencode.py")
            return
        r = self.run_one(mutant, test_id)
        if r.returncode == 0:
            INCONCLUSIVE.append(f"{key}: {test_id} PASSED against its mutant")
        elif marker not in r.stderr + r.stdout:
            INCONCLUSIVE.append(f"{key}: the mutant failed without {marker!r}: {r.stderr[-400:]}")
        else:
            print(f"\n[PASS] CONTROL {key}: {test_id} fails against its mutant with {marker!r}",
                  file=sys.stderr)


# One test per row of CONTROLS, so a row cannot exist without its run.
for _key in CONTROLS:
    setattr(ControlTest, f"test_{_key}", lambda self, k=_key: self.control(k))


if __name__ == "__main__":
    prog = unittest.main(exit=False)
    if not prog.result.wasSuccessful():
        sys.exit(1)
    if INCONCLUSIVE:
        print("NO VERDICT: no test failed, but these negative controls do not show their check can fail:",
              file=sys.stderr)
        for line in INCONCLUSIVE:
            print(f"  {line}", file=sys.stderr)
        sys.exit(3)
