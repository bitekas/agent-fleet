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
  V  pin entries that disagree accepted        test_entries_that_disagree_are_a_fault
  M  aarch64 mapped to x64                     test_the_machine_type_picks_the_platform_package
  Y  a non-Linux system accepted               test_any_other_system_is_linux_only
  X  a missing binary not named missing        test_a_missing_or_unexecutable_binary_names_the_path_and_fleet_upgrade
  W  the own shell's port not taken from env   test_in_the_agents_own_shell_both_come_from_the_environment
  Z  another agent's environment trusted       test_anywhere_else_the_port_comes_from_the_session_unit

and test_the_leak_check_can_fail is plan T1's own control for S: a test-only
subclass that puts the password into its error must fail the same check.

Deleting a control turns its check back into one nobody showed can fail.
"""

import ast
import base64
import importlib.util
import json
import os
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
SEAMS = ("FLEET_SERVICE_BACKEND", "FLEET_SYSTEMCTL", "AGENT_DAEMONS_SYSTEMCTL", "FLEET_LAUNCHCTL",
         "FLEET_OPENCODE_PORT", "http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "all_proxy",
         "ALL_PROXY", "no_proxy", "NO_PROXY")
PW = "pw-FAKE-" + os.urandom(8).hex()
TOKEN = base64.b64encode(f"opencode:{PW}".encode()).decode()
A = "ada"
REF = {"providerID": "openai", "id": "gpt-example-1", "variant": "high"}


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
        self.assertFleetError(EnvironmentFault, opencode.read_password, home, exit_code=3)
        pf.write_text(PW + "\n")
        self.assertEqual(opencode.read_password(home), PW)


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
    "V": ("    if len(versions) != 1:\n", "    if False:\n",
          "PinTest.test_entries_that_disagree_are_a_fault", "EnvironmentFault not raised"),
    "M": ('"aarch64": "arm64"', '"aarch64": "x64"',
          "BinaryTest.test_the_machine_type_picks_the_platform_package", "aarch64 picks cli-linux-arm64"),
    "Y": ('    if system != "Linux":\n', "    if False:\n",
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
}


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
