#!/usr/bin/env python3
"""Regression guard for the Slack watcher.

Pins `initial_baseline()` - the pure decision the watcher makes on FIRST sight of
a channel - plus channel/DM discovery (public + PRIVATE + im), the emit format,
threads off the page and the sweep, retirement, the read retry and the config
surface. The first-sight case it opens with: a baseline taken blindly at "now"
swallows every message posted between the `/invite` and the first ~60s
discovery poll - the bot joins at ts 1784577731, a human posts at 1784577739,
the watcher baselines at ~1784577770 and never emits it.

Pure and offline - no network, no token, no live posting. The fixtures keep the
SHAPE of recorded conversations.history payloads (keys, nesting, which keys are
absent) with synthetic ids, names and text.

The config is forced to config.example.json BEFORE watch.py is imported (below),
so this runs in a tree that holds no config.json - the fleet repository's own -
and never against the caller's live config.
Run: python3 watch.test.py  (from any directory; exits nonzero on any failure).
"""
import contextlib
import http.client
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import urllib.request

# The guard runs against the EXAMPLE config, never the caller's and never an
# install's. Forced, not defaulted: an ambient SLACK_WATCH_CONFIG (every agent that
# arms a watcher exports one) would silently re-point BOT_USER and KNOWN_USERS at a
# live workspace, and the whole in-process half of this file would then measure
# that workspace instead. Without a value watch.py refuses to start, because the
# variable is its only configuration channel (section 11c-ii). The subprocess
# config cases below pass their own fixture explicitly, so they are unaffected.
os.environ["SLACK_WATCH_CONFIG"] = os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "config.example.json")
# ⚠️ And never with Socket Mode on from the caller's environment. An ambient
# SLACK_WATCH_APP_TOKEN_PATH would switch it on in the module imported below,
# and every case that drives main() would then open a REAL connection to Slack
# with a real app token. Popped here, before the import and before any
# subprocess inherits the environment; the Socket Mode cases (section 19) set
# what they need explicitly.
for _var in ("SLACK_WATCH_APP_TOKEN_PATH", "SLACK_WATCH_SOCKET_POLL_SECS"):
    os.environ.pop(_var, None)

# watch.py's signatures use PEP-604 unions (`str | None`) and it carries no
# `from __future__ import annotations`, so they are evaluated at def time: on
# python3 < 3.10 the import below dies with
# `TypeError: unsupported operand type(s) for |` at whichever def comes first.
# Said here because this test runs on whatever python3 the machine running it
# has - CI pins one, a contributor's or a host's machine need not - and a
# version failure that surfaces as a TypeError inside an import reads as a
# broken watcher rather than a runner that is too old. Refuse by name instead.
if sys.version_info < (3, 10):
    sys.exit(
        f"watch.test.py: needs python3 >= 3.10 (watch.py uses PEP-604 unions in "
        f"its signatures); this interpreter is {sys.version.split()[0]}"
    )

_SCRIPT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "watch.py")
_spec = importlib.util.spec_from_file_location("slack_watch", _SCRIPT)
w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w)

# Sections below replace w.emit with capture stubs. Section 14 asserts the REAL
# emit line, so keep a handle on it here, before the first stub is installed.
_REAL_EMIT = w.emit

# Same reason, for `api`: sections above replace `w.api` wholesale with fixture
# stubs, so by the time section 16 runs, `w.api` is somebody else's fake and a
# section that calls it measures the fake. Measured: without this handle every
# check in 16 reported against `_bot_poll_api`, the regime control catching it
# at 0 requests issued. Keep the real function here, before the first stub.
_REAL_API = w.api
# And for start_socket_mode, which _drive_main always replaces: section 19 drives the real one.
_REAL_START = w.start_socket_mode

BOT = w.BOT_USER
# The synthetic people of these fixtures, labelled the way an install's
# known_users labels its own: the emit-line checks read these names back.
w.KNOWN_USERS = {**w.KNOWN_USERS, "U0ADA": "Ada", "U0GRACE": "Grace"}
JOIN_TS = "1784577731.070209"
HUMAN_MSG_TS = "1784577739.450929"

# A recorded first-sight payload's shape: the bot's own channel_join, then a human's message.
REAL_INVITE_WINDOW = [
    {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join",
     "text": f"<@{BOT}> has joined the channel"},
    {"ts": HUMAN_MSG_TS, "user": "U0ADA", "subtype": None,
     "text": "hey, are you around?"},
]

_failures = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"[{status}] {name}" + (f" - {detail}" if detail else ""))
    if not cond:
        _failures.append(name)


# 1. JOIN BRANCH (real data): the just-invited bot replays messages after its join.
baseline, emitted = w.initial_baseline(list(REAL_INVITE_WINDOW), now=1784577770.0)
check("join-in-window replays the human message",
      [(m["user"], m["text"]) for m in emitted] == [("U0ADA", "hey, are you around?")],
      f"emitted={[m['text'] for m in emitted]}")
check("join-in-window baselines cursor to the newest replayed msg",
      baseline == HUMAN_MSG_TS, f"baseline={baseline}")

# 1b. TEETH - a baseline-to-now that emits nothing swallows it.
check("join-branch emits >=1 (a baseline-to-now emits 0: the bug this pins)",
      len(emitted) >= 1, f"emitted {len(emitted)}")

# 2. NO-JOIN BRANCH: no recent join (returning session / old membership) → baseline
#    to now, replay nothing. An empty window is what the `oldest` API filter yields
#    when the join is older than RECENT_JOIN_WINDOW_SECS.
baseline2, emitted2 = w.initial_baseline([], now=1784577770.0)
check("no-join baselines to now", baseline2 == "1784577770.000000", f"baseline={baseline2}")
check("no-join replays nothing", emitted2 == [], f"emitted={emitted2}")

# 2b. No-join even when history exists but contains no BOT channel_join (e.g. only
#     someone else's join + their chatter): must NOT replay, must baseline to now.
other = [
    {"ts": "1784577700.0", "user": "U0ADA", "subtype": "channel_join",
     "text": "ada has joined"},
    {"ts": "1784577705.0", "user": "U0ADA", "subtype": None, "text": "old chatter"},
]
b_other, e_other = w.initial_baseline(other, now=1784577770.0)
check("someone-else's-join is not the bot's join → baseline to now",
      b_other == "1784577770.000000" and e_other == [], f"baseline={b_other} emitted={e_other}")

# 3. TEETH - a human message posted BEFORE the join must not be replayed (only ts>join).
pre_and_post = [
    {"ts": "1784577720.0", "user": "U0ADA", "subtype": None, "text": "before join"},
    {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"},
    {"ts": HUMAN_MSG_TS, "user": "U0ADA", "subtype": None, "text": "after join"},
]
_, e_pre = w.initial_baseline(pre_and_post, now=1784577770.0)
check("pre-join message is NOT replayed; post-join IS",
      [m["text"] for m in e_pre] == ["after join"], f"emitted={[m['text'] for m in e_pre]}")

# 4. The bot's own post-join messages and user-less app posts are filtered
#    (is_deliverable; the full delivery rule is section 14).
noisy = [
    {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"},
    {"ts": "1784577740.0", "user": BOT, "subtype": None, "text": "the bot's own reply"},
    {"ts": "1784577741.0", "bot_id": "B123", "subtype": None, "text": "some app"},
    {"ts": "1784577742.0", "user": "U0ADA", "subtype": None, "text": "real human"},
]
b_noisy, e_noisy = w.initial_baseline(noisy, now=1784577770.0)
check("bot/app messages filtered, only the human replayed",
      [m["text"] for m in e_noisy] == ["real human"], f"emitted={[m['text'] for m in e_noisy]}")
check("cursor advances past the newest message even when bot msgs are newest",
      b_noisy == "1784577742.0", f"baseline={b_noisy}")

# 5. Rejoin: a later channel_join wins, so only messages after the LATEST join replay.
rejoin = [
    {"ts": "1784577731.0", "user": BOT, "subtype": "channel_join", "text": "join1"},
    {"ts": "1784577735.0", "user": "U0ADA", "subtype": None, "text": "between joins"},
    {"ts": "1784577740.0", "user": BOT, "subtype": "channel_join", "text": "join2"},
    {"ts": "1784577745.0", "user": "U0ADA", "subtype": None, "text": "after latest join"},
]
_, e_re = w.initial_baseline(rejoin, now=1784577770.0)
check("latest channel_join wins (rejoin replays only the newest slice)",
      [m["text"] for m in e_re] == ["after latest join"], f"emitted={[m['text'] for m in e_re]}")

# 6. Join found but no human message after it → baseline to the join ts (not now),
#    so the next normal poll picks up from immediately after the join.
just_join = [{"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"}]
b_j, e_j = w.initial_baseline(just_join, now=1784577770.0)
check("join with no later human msg baselines to the join ts",
      b_j == JOIN_TS and e_j == [], f"baseline={b_j} emitted={e_j}")

# === DMs: discovery merge, missing-scope grace, first-sight window, line format ===
# All pure/offline - stubbed api() and captured stdout/stderr, no network.

_DM_CHANNELS = {"channels": [
    {"id": "D111", "user": "U0GRACE", "is_im": True},   # Grace
    {"id": "D222", "user": "U0ADA", "is_im": True},   # Ada
]}

# 10. DM discovery: a types=im users.conversations result → {dm_id: partner_uid}.
def _dm_api(method, **params):
    check("DM discovery queries users.conversations with types=im",
          method == "users.conversations" and params.get("types") == "im",
          f"method={method} params={params}")
    return _DM_CHANNELS
w.api = _dm_api
_warn = {}
_dms = w.discover_dms(_warn)
check("DM discovery maps id → partner uid",
      _dms == {"D111": "U0GRACE", "D222": "U0ADA"}, f"dms={_dms}")

# 11. missing_scope grace: probe fails → log ONCE, return {} (channels-only), and
#     a later successful re-probe recovers DMs with no restart (re-arms the latch).
_scope = {"granted": False}
def _scope_api(method, **params):
    if not _scope["granted"]:
        raise RuntimeError("users.conversations: missing_scope")
    return _DM_CHANNELS
w.api = _scope_api
_warn2 = {}
_errbuf = io.StringIO()
with contextlib.redirect_stderr(_errbuf):
    _r1 = w.discover_dms(_warn2)   # first miss → logs one line
    _r2 = w.discover_dms(_warn2)   # second miss → silent (latched, no per-poll spam)
_loglines = [ln for ln in _errbuf.getvalue().splitlines() if ln.strip()]
check("missing_scope returns empty DM set (fall back to channels-only)",
      _r1 == {} and _r2 == {}, f"r1={_r1} r2={_r2}")
check("missing_scope logs exactly ONE line across repeated probes (no spam)",
      len(_loglines) == 1, f"lines={_loglines}")
check("missing_scope line names the im scopes",
      bool(_loglines) and "im:read" in _loglines[0], f"line={_loglines[0] if _loglines else None}")
_scope["granted"] = True  # an admin reinstalls with im scopes
_r3 = w.discover_dms(_warn2)
check("re-probe after reinstall recovers DMs automatically (no restart)",
      _r3 == {"D111": "U0GRACE", "D222": "U0ADA"}, f"r3={_r3}")
check("successful re-probe re-arms the one-shot warn latch",
      _warn2.get("logged") is False, f"warn={_warn2}")

# 12. First-seen DM baseline window (now - DM_BASELINE_WINDOW_SECS): a message
#     inside the window is replayed, pre-window history is NOT (bounded, no
#     months-old replay), and the bot's own DM messages are filtered.
WIN = "1784577680.000000"
dm_hist = [
    {"ts": "1784577600.0", "user": "U0GRACE", "subtype": None, "text": "pre-window (older)"},
    {"ts": "1784577700.0", "user": "U0GRACE", "subtype": None, "text": "opening msg (in window)"},
]
b_dm, e_dm = w.dm_initial_baseline(dm_hist, WIN)
check("DM first-sight replays only the in-window message (older history dropped)",
      [m["text"] for m in e_dm] == ["opening msg (in window)"], f"emitted={[m['text'] for m in e_dm]}")
check("DM first-sight baselines cursor to the newest replayed msg",
      b_dm == "1784577700.0", f"baseline={b_dm}")
b_empty, e_empty = w.dm_initial_baseline(
    [{"ts": "1784577600.0", "user": "U0GRACE", "subtype": None, "text": "old"}], WIN)
check("DM first-sight with only pre-window history replays nothing, baselines to window edge",
      e_empty == [] and b_empty == WIN, f"baseline={b_empty} emitted={e_empty}")
_, e_botdm = w.dm_initial_baseline(
    [{"ts": "1784577700.0", "user": BOT, "subtype": None, "text": "the bot's own dm reply"}], WIN)
check("DM first-sight filters the bot's own messages (is_deliverable)", e_botdm == [], f"emitted={e_botdm}")

# 13. DM line format: `SLACK DM ... Name (UID): text` - no #channel, thread marker kept.
#     The messages are fresh: one posted an hour or more before it is emitted
#     carries a late marker in its text (13b), which is not what this pins.
_F0, _F1 = f"{time.time() - 2:.6f}", f"{time.time() - 1:.6f}"
_outbuf = io.StringIO()
with contextlib.redirect_stdout(_outbuf):
    w.emit({"ts": _F0, "user": "U0GRACE", "text": "hey there"},
           "U0GRACE", is_dm=True)
    w.emit({"ts": _F1, "user": "U0GRACE", "text": "in a thread"},
           "U0GRACE", parent_ts=_F0, is_dm=True)
_dmlines = _outbuf.getvalue().splitlines()
check("DM top-level line format",
      _dmlines[0] == f"SLACK DM message [ts {_F0}] Grace (U0GRACE): hey there",
      f"line={_dmlines[0]!r}")
check("DM thread-reply line keeps the thread marker",
      _dmlines[1] == f"SLACK DM reply in thread {_F0} [ts {_F1}] Grace (U0GRACE): in a thread",
      f"line={_dmlines[1]!r}")
_chbuf = io.StringIO()
with contextlib.redirect_stdout(_chbuf):
    w.emit({"ts": _F1, "user": "U0GRACE", "text": "x"}, "random")  # is_dm defaults False
check("channel emit still renders #name, never 'DM' (no regression)",
      _chbuf.getvalue().strip() == f"SLACK #random message [ts {_F1}] Grace (U0GRACE): x",
      f"line={_chbuf.getvalue().strip()!r}")

# === PRIVATE CHANNELS: discovery merge, coexistence, join-replay, emit format ===
# The bot has groups:read (verified 2026-07-21), so ONE users.conversations call
# with types=public_channel,private_channel returns both. A private channel is
# polled and emitted exactly like a public one (is_dm=False) - it still has a name.
# All pure/offline - stubbed api() + captured output, no network, no live posting.

_MIXED_CHANNELS = {"channels": [
    {"id": "C_PUB", "name": "random", "is_channel": True, "is_private": False},
    {"id": "G_PRIV", "name": "private-team", "is_channel": True, "is_private": True},
]}

# P1. Combined discovery: types=public_channel,private_channel returns BOTH, and a
#     private channel is merged into the watched set exactly like a public one.
_saved_emit = w.emit  # restore after the poll_channel integration below
def _mixed_api(method, **params):
    check("channel discovery requests public AND private types",
          method == "users.conversations"
          and params.get("types") == "public_channel,private_channel",
          f"method={method} types={params.get('types')}")
    return _MIXED_CHANNELS
w.api = _mixed_api
_chwarn = {}
_chans = w.discover_channels(_chwarn)
check("private channel is discovered and watched alongside the public one",
      _chans == {"C_PUB": "random", "G_PRIV": "private-team"}, f"channels={_chans}")
check("full (private-included) probe re-arms the one-shot warn latch",
      _chwarn.get("logged") is False, f"warn={_chwarn}")

# P2. Coexistence: public + private (discover_channels) and im (discover_dms) are
#     disjoint sets keyed by distinct ids - nothing collides.
def _im_api(method, **params):
    return _DM_CHANNELS  # types=im path (reused from the DM section)
w.api = _im_api
_ims = w.discover_dms({})
_all_ids = set(_chans) | set(_ims)
check("public + private + im all coexist as disjoint id sets",
      _all_ids == {"C_PUB", "G_PRIV", "D111", "D222"} and len(_all_ids) == 4,
      f"chans={set(_chans)} ims={set(_ims)}")

# P3. Combined-types missing_scope grace: if the private scope is ever lost, the
#     combined call fails → degrade to public-only, log ONCE (no per-cycle spam),
#     never lose the public channels, and re-arm only on a full-scope recovery.
_priv_scope = {"granted": False}
_PUBLIC_ONLY = {"channels": [{"id": "C_PUB", "name": "random", "is_private": False}]}
def _priv_scope_api(method, **params):
    if "private_channel" in params.get("types", "") and not _priv_scope["granted"]:
        raise RuntimeError("users.conversations: missing_scope")
    return _MIXED_CHANNELS if _priv_scope["granted"] else _PUBLIC_ONLY
w.api = _priv_scope_api
_pwarn = {}
_perr = io.StringIO()
with contextlib.redirect_stderr(_perr):
    _pc1 = w.discover_channels(_pwarn)   # combined fails → fall back to public-only, log once
    _pc2 = w.discover_channels(_pwarn)   # still missing → silent (latched)
_plines = [ln for ln in _perr.getvalue().splitlines() if ln.strip()]
check("missing private scope degrades to public-only (public channels NOT lost)",
      _pc1 == {"C_PUB": "random"} and _pc2 == {"C_PUB": "random"}, f"pc1={_pc1} pc2={_pc2}")
check("missing private scope logs exactly ONE line across repeated probes (no spam)",
      len(_plines) == 1, f"lines={_plines}")
check("missing private scope line names groups:read",
      bool(_plines) and "groups:read" in _plines[0], f"line={_plines[0] if _plines else None}")
_priv_scope["granted"] = True  # scope restored
_pc3 = w.discover_channels(_pwarn)
check("re-probe after scope restored recovers private channels (no restart)",
      _pc3 == {"C_PUB": "random", "G_PRIV": "private-team"}, f"pc3={_pc3}")
check("recovered full probe re-arms the one-shot warn latch",
      _pwarn.get("logged") is False, f"warn={_pwarn}")

# 13b. A LATE LINE SAYS SO, in its text and nowhere else. A message emitted
#     LATE_SECS or more after it was posted - a reply the revival scan finds, a
#     catch-up after downtime - starts its text with `[late: posted <age> ago] `;
#     everything before the text (`SLACK `, the conversation, `reply in thread`,
#     `[ts ...]`, `Name (UID): `) is byte-identical to the same message emitted
#     fresh, because claims, the follower's filter and helpers parse exactly that.
#     NEGATIVE CONTROL: a message 59 minutes old carries no marker, so a marker
#     applied to every line reds. The 500-character cap covers the marker. The
#     follower's own default filter, read from transport.json, still delivers a
#     late line.
def _emit_line(ts, text, parent=None):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        w.emit({"ts": ts, "user": "U0GRACE", "text": text}, "random", parent_ts=parent)
    return buf.getvalue().strip()


_L6 = f"{time.time() - 6 * 86400 - 600:.6f}"
_L3 = f"{time.time() - 3 * 3600 - 60:.6f}"
_L59 = f"{time.time() - 59 * 60:.6f}"
_late6 = _emit_line(_L6, "is the pool free?", parent=_F0)
_late3 = _emit_line(_L3, "ping")
_fresh59 = _emit_line(_L59, "ping")
check("13b. a reply delivered six days after it was posted starts its text with the late marker",
      _late6 == f"SLACK #random reply in thread {_F0} [ts {_L6}] Grace (U0GRACE): "
                f"[late: posted 6d ago] is the pool free?", f"line={_late6!r}")
check("13b. ...in hours under a day",
      _late3 == f"SLACK #random message [ts {_L3}] Grace (U0GRACE): [late: posted 3h ago] ping",
      f"line={_late3!r}")
check("13b. NEGATIVE CONTROL: a message 59 minutes old carries no marker",
      _fresh59 == f"SLACK #random message [ts {_L59}] Grace (U0GRACE): ping", f"line={_fresh59!r}")
check("13b. everything before the text is byte-identical to the same message emitted fresh",
      _late3.split(": [late: ")[0] == _fresh59.replace(_L59, _L3).split(": ping")[0],
      f"late={_late3!r} fresh={_fresh59!r}")
_late_long = _emit_line(_L6, "x" * 600)
check("13b. the 500-character text cap covers the marker",
      _late_long.startswith(f"SLACK #random message [ts {_L6}] Grace (U0GRACE): [late: posted 6d ago] x")
      and len(_late_long.split("Grace (U0GRACE): ", 1)[1]) == 500, f"text length="
      f"{len(_late_long.split('Grace (U0GRACE): ', 1)[1])}")
# 13b-ii. THE BOUNDARIES, EXACT, on a fixed clock: 3599.9 s is unmarked, 3600 s
#      (LATE_SECS) is marked `1h`, 86399.9 s is `23h`, 86400 s is `1d`. A
#      boundary moved by one second - `>` for `>=`, LATE_SECS 3599 or 3601 -
#      reds one of these; nothing above can see it, because every age there is
#      minutes away from a boundary. The clock is an integer and every age a
#      whole or tenth second, so each ts round-trips its six decimals exactly.
_T13 = 1795000000.0
_real_time_13 = w.time
w.time = type("_FixedClock", (), {"time": staticmethod(lambda: _T13)})
try:
    _b = {age: _emit_line(f"{_T13 - age:.6f}", "x") for age in (3599.9, 3600, 86399.9, 86400)}
finally:
    w.time = _real_time_13
_bm = {age: (ln.split("Grace (U0GRACE): ")[1]) for age, ln in _b.items()}
check("13b. a message 3599.9 s old is not marked", _bm[3599.9] == "x", f"text={_bm[3599.9]!r}")
check("13b. at exactly LATE_SECS (3600 s) it is marked 1h",
      _bm[3600] == "[late: posted 1h ago] x" and getattr(w, "LATE_SECS", None) == 3600,
      f"text={_bm[3600]!r} LATE_SECS={getattr(w, 'LATE_SECS', None)}")
check("13b. at 86399.9 s it is 23h, and at exactly one day (86400 s) 1d",
      _bm[86399.9] == "[late: posted 23h ago] x" and _bm[86400] == "[late: posted 1d ago] x",
      f"texts={_bm[86399.9]!r} {_bm[86400]!r}")

with open(os.path.join(os.path.dirname(_SCRIPT), "transport.json")) as _tf13:
    import re as _re13
    _follow13 = _re13.compile(json.load(_tf13)["watch"]["follow_include"])
check("13b. the follower's default filter still delivers a late line",
      bool(_follow13.search(_late6)) and bool(_follow13.search(_late3)), f"filter={_follow13.pattern!r}")

# P4. Emit format: a private channel renders `SLACK #<name> ...`, identical to a
#     public channel - never 'DM', no special private prefix (is_dm=False).
_pbuf = io.StringIO()
with contextlib.redirect_stdout(_pbuf):
    _saved_emit({"ts": _F1, "user": "U0GRACE", "text": "hi in private"},
                "private-team")  # is_dm defaults False
check("private channel emit renders #name (same format as public, never 'DM')",
      _pbuf.getvalue().strip()
      == f"SLACK #private-team message [ts {_F1}] Grace (U0GRACE): hi in private",
      f"line={_pbuf.getvalue().strip()!r}")

# P5. First-sight invite-race join-replay flows through UNCHANGED for a private
#     channel: poll_channel(is_dm=False) on a freshly-invited private channel
#     replays the human message posted after the bot's channel_join marker.
_priv_emitted = []
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _priv_emitted.append((channel_name, msg["text"], is_dm))
def _priv_join_hist(method, **params):
    return {"messages": [
        {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"},
        {"ts": HUMAN_MSG_TS, "user": "U0ADA", "subtype": None, "text": "hello (in private)"},
    ]}
w.api = _priv_join_hist
st_priv = {}
w.poll_channel("G_PRIV", "private-team", st_priv)  # is_dm defaults False (a channel)
check("private-channel first-sight replays the post-join message (as a channel, not DM)",
      _priv_emitted == [("private-team", "hello (in private)", False)], f"emitted={_priv_emitted}")
check("private-channel first-sight writes {channel_ts, baseline_ts, threads} state",
      st_priv.get("channel_ts") == HUMAN_MSG_TS and st_priv.get("baseline_ts") == JOIN_TS
      and st_priv.get("threads") == {}, f"state={st_priv}")
w.emit = _saved_emit  # restore the real emit for any following real-emit checks

# --- Integration: poll_channel first-sight driven through a stubbed api() ---
# These pin the parts initial_baseline can't reach: the clean-retry-on-failure
# state invariant, that a non-empty state skips the first-sight window fetch, and
# that pagination recovers the join when a busy window pushes it off page 1.
_emitted = []
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _emitted.append((channel_name, msg["text"]))

# 7. First-sight API failure: exception propagates and state stays EMPTY (no
#    half-mutation), so the next poll cleanly retries first-sight.
def _boom(method, **params):
    raise RuntimeError("transient API failure")
w.api = _boom
st = {}
try:
    w.poll_channel("C1", "general", st)
    check("first-sight API failure propagates (caught by main loop)", False, "no exception")
except RuntimeError:
    check("first-sight API failure propagates (caught by main loop)", True)
check("failed first-sight leaves state empty for a clean retry", st == {}, f"state={st}")

# ...and the retry then replays the swallowed message and writes full state.
_emitted.clear()
def _hist_join(method, **params):
    return {"messages": [
        {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"},
        {"ts": HUMAN_MSG_TS, "user": "U0ADA", "subtype": None, "text": "hey, are you around?"},
    ]}
w.api = _hist_join
w.poll_channel("C1", "general", st)
check("retry after failure replays the swallowed message",
      _emitted == [("general", "hey, are you around?")], f"emitted={_emitted}")
check("retry writes {channel_ts, baseline_ts, threads} state",
      st.get("channel_ts") == HUMAN_MSG_TS and st.get("baseline_ts") == JOIN_TS
      and st.get("threads") == {}, f"state={st}")

# 8. Non-empty (existing) state must SKIP first-sight - no `oldest` window fetch,
#    normal poll path only. Guards against re-triggering replay on upgrade.
_calls = []
def _record(method, **params):
    _calls.append(params)
    return {"messages": [
        {"ts": "1784577800.0", "user": "U0ADA", "subtype": None, "text": "new normal msg"},
    ]}
w.api = _record
_emitted.clear()
st2 = {"channel_ts": "1784577750.0", "threads": {}}
w.poll_channel("C1", "general", st2)
check("non-empty state skips first-sight (never issues an 'oldest' window fetch)",
      all("oldest" not in c for c in _calls), f"calls={_calls}")
check("normal path still emits messages newer than the cursor",
      _emitted == [("general", "new normal msg")], f"emitted={_emitted}")

# 9. Busy invite window: >1 page of post-join traffic pushes the join marker onto
#    page 2. Pagination must recover it (without it, page 1 has no join → baseline
#    to now → the target after the join is never fetched → swallowed again).
_pages = [
    {"messages": [{"ts": f"1784577900.{i:03d}", "user": "U0ADA",
                   "subtype": None, "text": f"busy {i}"} for i in range(200)],
     "response_metadata": {"next_cursor": "PAGE2"}},
    {"messages": [
        {"ts": JOIN_TS, "user": BOT, "subtype": "channel_join", "text": "joined"},
        {"ts": HUMAN_MSG_TS, "user": "U0ADA", "subtype": None, "text": "the target msg"},
    ]},
]
def _paged(method, **params):
    return _pages[1] if params.get("cursor") == "PAGE2" else _pages[0]
w.api = _paged
_emitted.clear()
st3 = {}
w.poll_channel("C1", "general", st3)
check("busy window: pagination recovers the join on page 2 → target replayed",
      ("general", "the target msg") in _emitted, f"emitted count={len(_emitted)}")

# 10i. DM first-sight through poll_channel(is_dm=True): the first-sight fetch uses
#      the `oldest` window, only the in-window message emits (recorded with the DM's
#      partner uid as channel_name), and {channel_ts, baseline_ts, threads} state
#      is written - the DM's baseline_ts is the window floor, not the newest
#      message emitted, so a reply posted inside the window still surfaces.
_now = w.time.time()
def _dm_first_sight(method, **params):
    check("DM first-sight fetch uses the 'oldest' window filter",
          method == "conversations.history" and "oldest" in params, f"method={method} params={params}")
    return {"messages": [
        {"ts": f"{_now - 1000:.6f}", "user": "U0GRACE", "subtype": None, "text": "old dm"},
        {"ts": f"{_now - 10:.6f}", "user": "U0GRACE", "subtype": None, "text": "fresh dm"},
    ]}
w.api = _dm_first_sight
_emitted.clear()
st_dm = {}
w.poll_channel("D111", "U0GRACE", st_dm, is_dm=True)
check("DM poll first-sight emits only the in-window message (tagged with partner uid)",
      _emitted == [("U0GRACE", "fresh dm")], f"emitted={_emitted}")
check("DM poll first-sight writes {channel_ts, baseline_ts, threads} state",
      st_dm.get("channel_ts") == f"{_now - 10:.6f}"
      and abs(float(st_dm.get("baseline_ts", 0)) - (_now - w.DM_BASELINE_WINDOW_SECS)) < 1
      and st_dm.get("threads") == {}, f"state={st_dm}")

# 10j. DM first-sight clean-retry: an API failure propagates and leaves state EMPTY
#      (no half-mutation), so the next poll cleanly retries - same invariant as channels.
w.api = _boom
st_dm2 = {}
try:
    w.poll_channel("D111", "U0GRACE", st_dm2, is_dm=True)
    check("DM first-sight API failure propagates (caught by main loop)", False, "no exception")
except RuntimeError:
    check("DM first-sight API failure propagates (caught by main loop)", True)
check("failed DM first-sight leaves state empty for a clean retry", st_dm2 == {}, f"state={st_dm2}")

# === 10t. THREAD REPLIES OBEY THE FIRST-SIGHT BASELINE ==========================
# The invariant: NO message - top-level or thread reply - with a ts earlier than
# the channel's first-sight baseline is ever emitted; a reply posted AFTER the
# baseline is emitted even when its parent is older than the baseline (the
# invite-race case the baseline exists for).
#
# The bug this pins: a first sight that baselines channel_ts to the bot's own join
# ts but seeds threads={}, while the normal poll defaults a cursorless thread to its
# PARENT ts, makes the next poll replay every reply of every thread among the last
# 50 top-level messages as if live (measured 2026-09-02: ~100 replies going back
# three weeks, 45 minutes after the invite).
#
# What makes these checks have teeth: the stubbed conversations.replies returns
# BOTH replies regardless of the `oldest` it is handed, so the suppression can
# only come from the watcher's own cursor arithmetic and never from the stub
# pretending Slack filtered. The `oldest` a real Slack call would receive is
# asserted separately, so the two halves cannot cover for each other.
_thread_emitted = []
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _thread_emitted.append(
    (msg["text"], parent_ts))

_J = "3000.000000"          # the bot's own channel_join - the first-sight baseline
_OLD_PARENT = "1000.000000"  # a thread started three weeks before the invite
_REPLY_BEFORE = "1500.000000"
_REPLY_AFTER = "3500.000000"
_replies_oldest = []


def _thread_api(method, **params):
    if method == "conversations.history" and "oldest" in params:
        # First-sight window: the bot's join, nothing else in the window.
        return {"messages": [{"ts": _J, "user": BOT, "subtype": "channel_join",
                              "text": "joined"}]}
    if method == "conversations.history":
        # Normal poll: the last 50 top-level messages reach back PAST the window.
        return {"messages": [{"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "three-week-old thread parent",
                              "reply_count": 2, "latest_reply": _REPLY_AFTER}]}
    if method == "conversations.replies":
        _replies_oldest.append(params.get("oldest"))
        return {"messages": [
            {"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": _REPLY_BEFORE, "user": "U0ADA", "subtype": None, "text": "reply before J"},
            {"ts": _REPLY_AFTER, "user": "U0ADA", "subtype": None, "text": "reply after J"},
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _thread_api
st_thr = {}
w.poll_channel("C_THR", "builds", st_thr)          # first sight: baseline only
check("first sight persists the baseline it applied as baseline_ts",
      st_thr.get("baseline_ts") == _J, f"state={st_thr}")
_thread_emitted.clear()
w.poll_channel("C_THR", "builds", st_thr)          # the next normal poll
check("old thread: replies BEFORE the first-sight baseline are never emitted",
      ("reply before J", _OLD_PARENT) not in _thread_emitted, f"emitted={_thread_emitted}")
check("old thread: the reply AFTER the baseline IS emitted (the invite-race case)",
      _thread_emitted == [("reply after J", _OLD_PARENT)], f"emitted={_thread_emitted}")
check("a cursorless thread is fetched from the baseline, not from its parent ts",
      _replies_oldest == [_J], f"oldest={_replies_oldest}")

# REGIME CONTROL - this test must exercise a thread whose parent is OLDER than the
# baseline, which is the only case the bug had. A fixture that drifted to a
# post-baseline parent would still go green while measuring nothing: max(parent,
# baseline) equals the parent there, i.e. exactly the unfixed behaviour.
check("REGIME CONTROL: the fixture's parent really is older than the baseline",
      float(_OLD_PARENT) < float(_J) < float(_REPLY_AFTER),
      f"parent={_OLD_PARENT} baseline={_J}")

# A thread whose parent is NEWER than the baseline is untouched: every reply of it
# is emitted, because max(parent, baseline) is the parent ts there.
_NEW_PARENT = "3200.000000"
_replies_oldest.clear()
_thread_emitted.clear()


def _new_thread_api(method, **params):
    if method == "conversations.history":
        return {"messages": [{"ts": _NEW_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "thread started after the invite",
                              "reply_count": 1, "latest_reply": "3600.000000"}]}
    if method == "conversations.replies":
        _replies_oldest.append(params.get("oldest"))
        return {"messages": [
            {"ts": _NEW_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": "3600.000000", "user": "U0ADA", "subtype": None, "text": "reply in a new thread"},
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _new_thread_api
st_new = {"channel_ts": _J, "baseline_ts": _J, "threads": {}}
w.poll_channel("C_THR", "builds", st_new)
check("a thread STARTED after the baseline still emits its parent and all replies",
      _thread_emitted == [("thread started after the invite", None),
                          ("reply in a new thread", _NEW_PARENT)]
      and _replies_oldest == [_NEW_PARENT], f"emitted={_thread_emitted} oldest={_replies_oldest}")

# 10u. PRE-EXISTING state files carry no baseline_ts and are never migrated: the
#      floor falls back to the channel cursor already on disk. Live cursors keep
#      working - a reply posted from now on has a ts later than any past cursor,
#      so nothing arriving after the upgrade can be suppressed - while history
#      older than that cursor stays unemitted, which is strictly less replay than
#      the unfixed code produced from the same file.
_replies_oldest.clear()
_thread_emitted.clear()
_LEGACY_CURSOR = "3000.000000"
_LEGACY_LATEST = "3900.000000"


def _legacy_api(method, **params):
    if method == "conversations.history":
        return {"messages": [{"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "old parent", "reply_count": 2,
                              "latest_reply": _LEGACY_LATEST}]}
    if method == "conversations.replies":
        _replies_oldest.append(params.get("oldest"))
        return {"messages": [
            {"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": _REPLY_BEFORE, "user": "U0ADA", "subtype": None, "text": "legacy old reply"},
            {"ts": _LEGACY_LATEST, "user": "U0ADA", "subtype": None, "text": "legacy new reply"},
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _legacy_api
st_legacy = {"channel_ts": _LEGACY_CURSOR, "threads": {}}   # no baseline_ts: pre-existing file
w.poll_channel("C_THR", "builds", st_legacy)
check("pre-existing state (no baseline_ts): history older than its cursor is not replayed",
      ("legacy old reply", _OLD_PARENT) not in _thread_emitted, f"emitted={_thread_emitted}")
check("pre-existing state (no baseline_ts): a reply newer than its cursor still emits",
      _thread_emitted == [("legacy new reply", _OLD_PARENT)], f"emitted={_thread_emitted}")
check("pre-existing state is not migrated - no baseline_ts is written into it",
      "baseline_ts" not in st_legacy, f"state={st_legacy}")

w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _emitted.append(
    (channel_name, msg["text"]))   # restore the section's emit stub

# 10v. THE BASELINE IS NOT THE CURSOR - the check that makes the mechanism
#      undeletable. Every fixture above has channel_ts == baseline_ts, so all of
#      them stay green if `baseline_ts` is dropped and `channel_ts` used as the
#      floor. This one separates them: first sight emits a top-level message
#      posted AFTER the join, which advances channel_ts past a thread reply that
#      still has to surface.
#
#      MUTATION CONTROLS - both were run and both go RED on this check alone:
#        A1  floor = state["channel_ts"]                 (drop the new field's use)
#        A2  state["baseline_ts"] = baseline             (store the cursor, not the floor)
#      Delete this check and the whole argument for a second stored ts becomes
#      unfalsifiable, which is how a load-bearing field gets "simplified" away.
_J2 = "3000.000000"        # the bot's own join = the baseline
_MID_REPLY = "3200.000000"  # a reply in an OLD thread, after the join
_TOP_AFTER = "3400.000000"  # a top-level message after the join: first sight emits it
_thread_emitted.clear()
_replies_oldest.clear()
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _thread_emitted.append(
    (msg["text"], parent_ts))


def _race_api(method, **params):
    if method == "conversations.history" and "oldest" in params:
        return {"messages": [
            {"ts": _J2, "user": BOT, "subtype": "channel_join", "text": "joined"},
            {"ts": _TOP_AFTER, "user": "U0ADA", "subtype": None, "text": "top-level after the join"},
        ]}
    if method == "conversations.history":
        return {"messages": [
            {"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None, "text": "old parent",
             "reply_count": 2, "latest_reply": _MID_REPLY},
            {"ts": _TOP_AFTER, "user": "U0ADA", "subtype": None, "text": "top-level after the join"},
        ]}
    if method == "conversations.replies":
        _replies_oldest.append(params.get("oldest"))
        return {"messages": [
            {"ts": _OLD_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": _REPLY_BEFORE, "user": "U0ADA", "subtype": None, "text": "reply before J"},
            {"ts": _MID_REPLY, "user": "U0ADA", "subtype": None, "text": "reply between join and cursor"},
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _race_api
st_race = {}
w.poll_channel("C_RACE", "builds", st_race)
check("the stored baseline is the JOIN, not the cursor first sight advanced to",
      st_race.get("baseline_ts") == _J2 and st_race.get("channel_ts") == _TOP_AFTER,
      f"state={st_race}")
_thread_emitted.clear()
w.poll_channel("C_RACE", "builds", st_race)
check("a reply between the join and the first-sight cursor still surfaces",
      _thread_emitted == [("reply between join and cursor", _OLD_PARENT)],
      f"emitted={_thread_emitted}")
check("REGIME CONTROL: the fixture really does put the cursor ahead of the baseline",
      float(_J2) < float(_MID_REPLY) < float(_TOP_AFTER),
      f"baseline={_J2} reply={_MID_REPLY} cursor={_TOP_AFTER}")

# 10w. A DM's floor bounds its THREAD replies too. This bot's DMs are assistant-
#      threaded (SKILL.md, "Assistant DMs"), so a human's message arrives as a
#      thread reply under a bot-authored parent that is far older than the
#      window: the reply inside the window - the one that made the DM
#      discoverable - must surface, and DM history older than it must not.
_dm_now = w.time.time()
_DM_PARENT = f"{_dm_now - 3000:.6f}"
_DM_OLD_REPLY = f"{_dm_now - 1000:.6f}"
_DM_NEW_REPLY = f"{_dm_now - 10:.6f}"
_thread_emitted.clear()


def _dm_thread_api(method, **params):
    if method == "conversations.history" and "oldest" in params:
        return {"messages": []}   # the parent predates the window
    if method == "conversations.history":
        return {"messages": [{"ts": _DM_PARENT, "user": "U0GRACE", "subtype": None,
                              "text": "assistant thread parent", "reply_count": 2,
                              "latest_reply": _DM_NEW_REPLY}]}
    if method == "conversations.replies":
        return {"messages": [
            {"ts": _DM_PARENT, "user": "U0GRACE", "subtype": None, "text": "parent"},
            {"ts": _DM_OLD_REPLY, "user": "U0GRACE", "subtype": None, "text": "dm reply before the window"},
            {"ts": _DM_NEW_REPLY, "user": "U0GRACE", "subtype": None, "text": "dm reply inside the window"},
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _dm_thread_api
st_dmt = {}
w.poll_channel("D999", "U0GRACE", st_dmt, is_dm=True)   # first sight: window floor only
_thread_emitted.clear()
w.poll_channel("D999", "U0GRACE", st_dmt, is_dm=True)
check("DM thread: the reply inside the window surfaces (assistant-threaded DMs)",
      ("dm reply inside the window", _DM_PARENT) in _thread_emitted, f"emitted={_thread_emitted}")
check("DM thread: history older than the window is not replayed",
      _thread_emitted == [("dm reply inside the window", _DM_PARENT)], f"emitted={_thread_emitted}")

# 10x. A THREAD'S CURSOR IS THE NEWEST REPLY THE POLL READ, not the parent's
#      `latest_reply`. The two calls of one poll are not one snapshot:
#      `conversations.history` reports `latest_reply` first, and the
#      `conversations.replies` call made after it can already hold newer replies
#      of the same burst. Those are emitted in this poll, so a cursor written
#      from `latest_reply` sits BEHIND them and the next poll emits them again -
#      every reply of a burst that lands within the gap between the two calls is
#      delivered twice.
#
#      Teeth: the replies stub IGNORES `oldest` and returns the whole thread
#      every time, so the second poll's silence can only come from the stored
#      cursor and never from the stub pretending Slack filtered (same rule as
#      10t). The regime control proves the fixture is the race and not an
#      ordinary poll: a fixture whose replies call returns nothing newer than
#      `latest_reply` stays green on the unfixed code while measuring nothing.
_BX_PARENT = "5000.000000"
_BX_R1 = "5001.100000"     # already seen: the stored thread cursor
_BX_R2 = "5002.200000"     # history's latest_reply at poll 1
_BX_R3 = "5002.900000"     # landed between the history call and the replies call
_bx_latest = [_BX_R2]      # what history reports as latest_reply, per poll
_bx_calls = []             # (method, what it handed back) in call order


def _burst_api(method, **params):
    if method == "conversations.history":
        _bx_calls.append((method, _bx_latest[0]))
        return {"messages": [{"ts": _BX_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "burst parent", "reply_count": 3,
                              "latest_reply": _bx_latest[0]}]}
    if method == "conversations.replies":
        msgs = [
            {"ts": _BX_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": _BX_R1, "user": "U0ADA", "subtype": None, "text": "r1"},
            {"ts": _BX_R2, "user": "U0ADA", "subtype": None, "text": "r2"},
            {"ts": _BX_R3, "user": "U0ADA", "subtype": None, "text": "r3"},
        ]
        _bx_calls.append((method, max((m["ts"] for m in msgs), key=float)))
        return {"messages": msgs}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _burst_api
_thread_emitted.clear()
st_bx = {"channel_ts": _BX_PARENT, "baseline_ts": "4000.000000",
         "threads": {_BX_PARENT: _BX_R1}}
w.poll_channel("C_BX", "alerts", st_bx)       # poll 1: history says r2, replies holds r3
# Read after poll 1, not poll 2: by then history reports r3 too, so the cursor
# equals r3 on the unfixed code as well and the check would measure nothing.
_bx_cursor_after_poll1 = st_bx["threads"][_BX_PARENT]
_bx_latest[0] = _BX_R3                        # poll 2: history has caught up to r3
w.poll_channel("C_BX", "alerts", st_bx)
# Measured from what the stub HANDED OUT in poll 1, not from the constants: a
# fixture edited so history already reports r3 at poll 1 keeps every constant
# ordered and turns the burst checks green on the unfixed code - this reds it.
_bx_poll1 = _bx_calls[:2]
check("REGIME CONTROL: in poll 1 the replies call returned a reply newer than history's latest_reply",
      [m for m, _v in _bx_poll1] == ["conversations.history", "conversations.replies"]
      and float(_bx_poll1[0][1]) < float(_bx_poll1[1][1]), f"poll 1 calls={_bx_poll1}")
check("a reply burst is emitted exactly once across two consecutive polls",
      _thread_emitted == [("r2", _BX_PARENT), ("r3", _BX_PARENT)], f"emitted={_thread_emitted}")
check("the thread cursor is the newest reply READ, not history's latest_reply",
      _bx_cursor_after_poll1 == _BX_R3, f"cursor after poll 1={_bx_cursor_after_poll1}")
check("a caught-up thread costs no replies call on the next poll",
      [m for m, _v in _bx_calls].count("conversations.replies") == 1, f"calls={_bx_calls}")

# 10x-ii. A FULL PAGE: the cursor stops at the newest reply READ, never at
#      `latest_reply`, which names replies past the page that nobody read.
#      `conversations.replies` returns the earliest messages after `oldest`
#      first (Slack's own method reference), so a `has_more` page holds the
#      OLDEST unread replies, and the rest are still unread when the call
#      returns. A cursor at the newest one read lets the next poll fetch the
#      rest; a cursor at `latest_reply` drops them for good. This stub honours
#      `oldest` and pages two at a time, because paging is the subject here.
#      Mutation it reds: `max(latest_reply, newest read)` with no page test.
_PG_PARENT = "6000.000000"
_PG_REPLIES = [f"600{i}.000000" for i in range(1, 6)]   # five unread replies
_PG_LIMIT = 2


def _paged_replies_api(method, **params):
    if method == "conversations.history":
        return {"messages": [{"ts": _PG_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "busy parent", "reply_count": 5,
                              "latest_reply": _PG_REPLIES[-1]}]}
    if method == "conversations.replies":
        unread = [t for t in _PG_REPLIES if float(t) > float(params["oldest"])]
        page = unread[:_PG_LIMIT]
        return {"messages": [{"ts": _PG_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "parent"}]
                + [{"ts": t, "user": "U0ADA", "subtype": None, "text": t} for t in page],
                "has_more": len(unread) > _PG_LIMIT}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _paged_replies_api
_thread_emitted.clear()
st_pg = {"channel_ts": _PG_PARENT, "baseline_ts": "4000.000000", "threads": {}}
w.poll_channel("C_PG", "alerts", st_pg)
check("full replies page: the cursor is the newest reply read, not latest_reply",
      st_pg["threads"][_PG_PARENT] == _PG_REPLIES[_PG_LIMIT - 1], f"threads={st_pg['threads']}")
for _ in range(3):
    w.poll_channel("C_PG", "alerts", st_pg)
check("full replies page: later polls deliver the rest, each reply exactly once",
      [t for t, _p in _thread_emitted] == _PG_REPLIES, f"emitted={_thread_emitted}")

# 10x-iii. A `latest_reply` the replies call does not return (the reply was
#      deleted between the calls, or history is ahead of replies) on a page that
#      is NOT full: the cursor still advances to `latest_reply`. Stopping at the
#      newest reply read here would leave `latest_reply > cursor` for good, and
#      every 5s poll would spend a `conversations.replies` call on that thread
#      for the life of the cursor file - a rate-limit leak that ends in a deaf
#      watcher. Mutation it reds: "newest reply read" with no `latest_reply` term.
_ST_PARENT = "7000.000000"
_ST_GONE = "7002.000000"    # history's latest_reply; replies no longer returns it
_st_calls = []


def _stale_latest_api(method, **params):
    _st_calls.append(method)
    if method == "conversations.history":
        return {"messages": [{"ts": _ST_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "parent", "reply_count": 1, "latest_reply": _ST_GONE}]}
    if method == "conversations.replies":
        return {"messages": [
            {"ts": _ST_PARENT, "user": "U0ADA", "subtype": None, "text": "parent"},
            {"ts": "7001.000000", "user": "U0ADA", "subtype": None, "text": "kept"},
        ], "has_more": False}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _stale_latest_api
_thread_emitted.clear()
st_st = {"channel_ts": _ST_PARENT, "baseline_ts": "4000.000000", "threads": {}}
w.poll_channel("C_ST", "alerts", st_st)
w.poll_channel("C_ST", "alerts", st_st)
check("a latest_reply the replies call omits still advances the cursor (no refetch loop)",
      st_st["threads"][_ST_PARENT] == _ST_GONE
      and _st_calls.count("conversations.replies") == 1
      and _thread_emitted == [("kept", _ST_PARENT)],
      f"threads={st_st['threads']} calls={_st_calls} emitted={_thread_emitted}")

# 10x-iv. A FAILED replies call advances nothing: the exception reaches main()'s
#      per-conversation guard with this thread's cursor where it was, so the
#      next poll re-reads the same replies.
def _replies_boom_api(method, **params):
    if method == "conversations.history":
        return {"messages": [{"ts": _BX_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "parent", "reply_count": 3, "latest_reply": _BX_R3}]}
    raise w.SlackApiError("conversations.replies", "ratelimited")


w.api = _replies_boom_api
st_boom = {"channel_ts": _BX_PARENT, "baseline_ts": "4000.000000",
           "threads": {_BX_PARENT: _BX_R1}}
try:
    w.poll_channel("C_BOOM", "alerts", st_boom)
    _boom_raised = False
except w.SlackApiError:
    _boom_raised = True
check("a failed replies call propagates and leaves the thread cursor unmoved",
      _boom_raised and st_boom["threads"] == {_BX_PARENT: _BX_R1}, f"state={st_boom}")

# 10x-v. A `has_more` page that read NOTHING past the cursor. Slack documents
#      that a page may come back shorter than `limit` before the end, so a page
#      holding only the parent with `has_more` set is a shape the API permits.
#      Stopping at "the newest reply read" there leaves the cursor where it was,
#      `latest_reply` stays ahead of it, and every 5s poll re-issues the same
#      call for good, with no line - so that page falls through to the
#      `latest_reply` rule instead. Mutation it reds: dropping
#      `newest_read != seen` from the `has_more` branch.
_EP_PARENT = "8000.000000"
_EP_LATEST = "8003.000000"
_ep_calls = []


def _empty_has_more_api(method, **params):
    _ep_calls.append(method)
    if method == "conversations.history":
        return {"messages": [{"ts": _EP_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "parent", "reply_count": 3, "latest_reply": _EP_LATEST}]}
    if method == "conversations.replies":
        return {"messages": [{"ts": _EP_PARENT, "user": "U0ADA", "subtype": None,
                              "text": "parent"}], "has_more": True}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _empty_has_more_api
st_ep = {"channel_ts": _EP_PARENT, "baseline_ts": "4000.000000", "threads": {}}
for _ in range(3):
    w.poll_channel("C_EP", "alerts", st_ep)
check("a has_more page with nothing past the cursor does not refetch every poll",
      st_ep["threads"].get(_EP_PARENT) == _EP_LATEST
      and _ep_calls.count("conversations.replies") == 1,
      f"threads={st_ep['threads']} calls={_ep_calls}")

w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _emitted.append(
    (channel_name, msg["text"]))   # restore the section's emit stub

# === 10y. OFF-PAGE THREADS, THE SWEEP, THE PAGED POLL ===========================
# The normal poll reads the newest 50 top-level messages, and a thread reply is
# visible only through its parent's `latest_reply`. A thread whose parent has
# more than 50 newer top-level posts above it is therefore invisible to the
# poll, however recent its replies: a human's `yes` in a thread with 52 newer
# posts above its parent is never delivered by the poll at all. These cases pin
# the three mechanisms that close it -
# the SWEEP (every `SWEEP_SECS`, history paged from the poll's page edge back to
# the window start, and a replies call only where `latest_reply` moved past the
# thread's cursor), the PAGED POLL (history paged back to the channel cursor,
# never further than the window), and the SWEEP FLOOR (`sweep_floor_ts`: no
# off-page read reaches below the moment this file was first polled by a
# watcher that sweeps, so the backlog the one-page poll already dropped is not
# replayed when the sweep arrives).
#
# The fake below is a conversation as Slack serves it: history newest-first,
# bounded by `latest`/`oldest` (exclusive unless `inclusive=true`) and paged by
# `next_cursor` - except that a call bounded by `oldest` ALONE returns the
# `limit` OLDEST messages after it (still listed newest-first, `has_more` set
# when newer ones remain), which is what Slack does (measured 2026-11-04)
# and what first sight's window read meets. Every parent carries the
# `reply_count`/`latest_reply` its replies imply. Its replies call IGNORES
# `oldest` unless a case asks otherwise, for the 10t reason: suppression must
# come from the watcher's cursor arithmetic, never from the fake pretending
# Slack filtered.
_YN = time.time()
_DAY = 86400.0
_WINDOW = 7 * _DAY          # the window the ruling sets; w.WINDOW_SECS is its one spelling
_HUMAN = "U0ADA"


def _ago(secs):
    return f"{_YN - secs:.6f}"


def _msg(ts, text, user=_HUMAN):
    return {"ts": ts, "user": user, "subtype": None, "text": text}


class _FakeSlack:
    def __init__(self, top, threads=None, honour_oldest=False, fail=None):
        self.top = list(top)
        self.threads = {p: list(r) for p, r in (threads or {}).items()}
        self.honour_oldest = honour_oldest
        self.fail = dict(fail or {})   # method -> exception factory, raised ONCE
        self.calls = []                # (method, params, what it handed back)

    def _with_thread(self, m):
        reps = self.threads.get(m["ts"])
        if not reps:
            return dict(m)
        return dict(m, reply_count=len(reps),
                    latest_reply=max((r["ts"] for r in reps), key=float))

    def __call__(self, method, **params):
        if method in self.fail:
            self.calls.append((method, dict(params), "RAISED"))
            raise self.fail.pop(method)()
        if method == "conversations.history":
            inc = params.get("inclusive") == "true"
            lat, old = params.get("latest"), params.get("oldest")

            def inside(ts):
                f = float(ts)
                if lat is not None and (f > float(lat) or (f == float(lat) and not inc)):
                    return False
                if old is not None and (f < float(old) or (f == float(old) and not inc)):
                    return False
                return True
            msgs = [self._with_thread(m) for m in
                    sorted(self.top, key=lambda m: -float(m["ts"])) if inside(m["ts"])]
            start, limit = int(params.get("cursor") or 0), int(params.get("limit", 100))
            if old is not None and lat is None:
                asc = msgs[::-1]                       # the oldest after `oldest` first
                page = asc[start:start + limit][::-1]  # ...listed newest-first
            else:
                page = msgs[start:start + limit]
            out = {"messages": page, "has_more": start + limit < len(msgs)}
            if out["has_more"]:
                out["response_metadata"] = {"next_cursor": str(start + limit)}
            self.calls.append((method, dict(params), [m["ts"] for m in page]))
            return out
        if method == "conversations.replies":
            parent = next(m for m in self.top if m["ts"] == params["ts"])
            reps = sorted(self.threads.get(params["ts"], []), key=lambda r: float(r["ts"]))
            if self.honour_oldest:
                reps = [r for r in reps if float(r["ts"]) > float(params["oldest"])]
            self.calls.append((method, dict(params), [r["text"] for r in reps]))
            return {"messages": [self._with_thread(parent)] + reps, "has_more": False}
        raise AssertionError(f"unexpected api call {method} {params}")

    def n(self, method, **match):
        return sum(1 for m, p, _ in self.calls
                   if m == method and all(p.get(k) == v for k, v in match.items()))


_off_emitted = []
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _off_emitted.append(
    (msg["text"], parent_ts))


def _sweep(fake, cid, state, edge, is_dm=False):
    """Run a whole sweep from `edge` against `fake` with no budget, or do nothing
    where the module has none - so an unswept tree REDS these checks instead of
    crashing the file."""
    w.api = fake
    pos = w.new_sweep(edge) if hasattr(w, "new_sweep") else None
    if pos is not None:
        w.sweep_channel(cid, "general", state, pos, is_dm=is_dm)


def _poll(fake, cid, state, is_dm=False):
    w.api = fake
    return w.poll_channel(cid, "general", state, is_dm=is_dm)


def _revive(fake, cid, state, edge, budget=None, is_dm=False):
    """Run ONE revival step (10z) from `edge` against `fake`, or do nothing where
    the module has no revival scan - so a tree without one REDS these checks
    instead of crashing the file. Returns the step's result, None where there
    is no scan."""
    w.api = fake
    if not hasattr(w, "new_revival"):
        return None
    pos = w.new_revival(edge)
    if pos is None:
        return True
    return w.revive_channel(cid, "general", state, pos, is_dm=is_dm, budget=budget)


def _revive_cycle(fake, cid, state, edge, is_dm=False):
    """Revival steps with no budget until the scan reaches its horizon and
    clears its position: one whole cycle. Bounded, so a scan that never
    finishes reds its checks instead of hanging the file."""
    for _ in range(50):
        _revive(fake, cid, state, edge, is_dm=is_dm)
        if not hasattr(w, "new_revival") or "revival_ts" not in state:
            return


# 60 top-level posts in the last hour: the newest-50 page holds none older.
_CHATTER = [_msg(_ago(600 + 50 * i), f"chatter {i}") for i in range(60)]
_NEWEST = max((m["ts"] for m in _CHATTER), key=float)

# 10y-i. A TRACKED thread whose parent is OFF the page: its new reply is read by
#      the sweep from the thread's own cursor. Regime control: the poll alone
#      delivers nothing and its page really did not hold the parent.
_P = _ago(2 * _DAY)
_P_R1 = _ago(1.5 * _DAY)    # already read: the stored thread cursor
_P_YES = _ago(60)           # the reply the one-page poll could never see
_fk = _FakeSlack(_CHATTER + [_msg(_P, "thread parent, two days old")],
                 {_P: [_msg(_P_R1, "earlier reply"), _msg(_P_YES, "yes")]})
_st_a = {"channel_ts": _NEWEST, "baseline_ts": _ago(6 * _DAY),
         "sweep_floor_ts": _ago(_DAY), "threads": {_P: _P_R1}}
_off_emitted.clear()
_edge_a = _poll(_fk, "C_OFF", _st_a)
_page_a = _fk.calls[0][2]
check("REGIME CONTROL: the poll's own page does not hold the off-page parent, and the poll alone delivers nothing",
      _P not in _page_a and len(_page_a) == 50 and _off_emitted == [],
      f"page holds parent={_P in _page_a} size={len(_page_a)} emitted={_off_emitted}")
_sweep(_fk, "C_OFF", _st_a, _edge_a)
check("10y-i. an off-page TRACKED thread's new reply is delivered by the sweep",
      _off_emitted == [("yes", _P)], f"emitted={_off_emitted}")
check("10y-i. the off-page thread's cursor advances to the reply it read",
      _st_a["threads"].get(_P) == _P_YES, f"threads={_st_a['threads']}")
_n_rep = _fk.n("conversations.replies")
_off_emitted.clear()
_sweep(_fk, "C_OFF", _st_a, _poll(_fk, "C_OFF", _st_a))
check("10y-i. a caught-up off-page thread costs no replies call and emits nothing on the next sweep",
      _fk.n("conversations.replies") == _n_rep and _off_emitted == [],
      f"replies calls {_n_rep}->{_fk.n('conversations.replies')} emitted={_off_emitted}")

# 10y-ii. The gap per-thread tracking alone cannot see: a thread whose FIRST
#      reply comes after its parent left the page - here the bot answers an old
#      post and then a human answers the bot. It is in no `threads` entry, so only
#      the parent's `latest_reply`, read by the sweep, can find it. The bot's own
#      reply advances the cursor and is not delivered. A second untracked thread
#      whose replies all predate the sweep floor costs no call and emits nothing.
_Q = _ago(3 * _DAY)
_Q_BOT = _ago(300)
_Q_HUMAN = _ago(120)
_R = _ago(4 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_Q, "old post"), _msg(_R, "older post")],
                 {_Q: [_msg(_Q_BOT, "bot answers an old post", user=BOT),
                       _msg(_Q_HUMAN, "human answers the bot")],
                  _R: [_msg(_ago(2 * _DAY), "reply from before the sweep floor")]})
_st_b = {"channel_ts": _NEWEST, "baseline_ts": _ago(6 * _DAY),
         "sweep_floor_ts": _ago(_DAY), "threads": {}}
_off_emitted.clear()
_sweep(_fk, "C_GAP", _st_b, _poll(_fk, "C_GAP", _st_b))
check("10y-ii. the first reply after the parent left the page is delivered; the bot's own is not",
      _off_emitted == [("human answers the bot", _Q)], f"emitted={_off_emitted}")
check("10y-ii. that thread is tracked from the newest reply read",
      _st_b["threads"].get(_Q) == _Q_HUMAN, f"threads={_st_b['threads']}")
check("10y-ii. an untracked off-page thread with nothing past the sweep floor costs no replies call",
      _fk.n("conversations.replies", ts=_R) == 0 and _R not in _st_b["threads"],
      f"calls for R={_fk.n('conversations.replies', ts=_R)} threads={_st_b['threads']}")

# 10y-iii. NO REPLAY of the backlog the one-page poll already dropped. The shape
#      is the measured one: a tracked thread whose cursor stopped when its parent
#      left the page, with replies after that cursor and before the sweep floor.
#      Those replies are not delivered by the sweep - not on its first pass (no
#      call at all: `latest_reply` is below the floor) and not on a later pass
#      that a NEW reply triggers, although the fake hands the backlog back in
#      that call. The `oldest` the call carries is asserted separately, so the
#      cursor arithmetic and the request cannot cover for each other.
_T = _ago(2 * _DAY)
_T_CURSOR = _ago(1.9 * _DAY)
_T_FLOOR = _ago(_DAY)
_backlog = [_msg(_ago(1.8 * _DAY), "backlog one"), _msg(_ago(1.5 * _DAY), "backlog two")]
_fk = _FakeSlack(_CHATTER + [_msg(_T, "stuck thread")], {_T: list(_backlog)})
_st_c = {"channel_ts": _NEWEST, "baseline_ts": _ago(6 * _DAY),
         "sweep_floor_ts": _T_FLOOR, "threads": {_T: _T_CURSOR}}
_off_emitted.clear()
_sweep(_fk, "C_STUCK", _st_c, _poll(_fk, "C_STUCK", _st_c))
check("10y-iii. the dropped backlog below the sweep floor costs no call, emits nothing, and leaves the cursor alone",
      _fk.n("conversations.replies") == 0 and _off_emitted == []
      and _st_c["threads"][_T] == _T_CURSOR,
      f"replies calls={_fk.n('conversations.replies')} emitted={_off_emitted} threads={_st_c['threads']}")
_fk.threads[_T].append(_msg(_ago(30), "new after the upgrade"))
_sweep(_fk, "C_STUCK", _st_c, _poll(_fk, "C_STUCK", _st_c))
_rep_calls = [(p, got) for m, p, got in _fk.calls if m == "conversations.replies"]
check("10y-iii. REGIME CONTROL: the replies call handed the backlog back, so its suppression is the watcher's",
      len(_rep_calls) == 1 and "backlog one" in _rep_calls[0][1], f"replies calls={_rep_calls}")
check("10y-iii. a new reply is delivered and the backlog is not",
      _off_emitted == [("new after the upgrade", _T)], f"emitted={_off_emitted}")
check("10y-iii. the off-page read starts at the sweep floor, not at the stale cursor",
      len(_rep_calls) == 1 and _rep_calls[0][0].get("oldest") == _T_FLOOR,
      f"oldest={[p.get('oldest') for p, _ in _rep_calls]} floor={_T_FLOOR}")

# 10y-iv. A LEGACY state file (neither `baseline_ts` nor `sweep_floor_ts`) gets
#      its sweep floor from its first poll - "now" - so the upgrade replays
#      nothing; `baseline_ts` is still never written into it (10u's invariant).
_fk = _FakeSlack(_CHATTER + [_msg(_T, "stuck thread")], {_T: list(_backlog)})
_st_l = {"channel_ts": _NEWEST, "threads": {_T: _T_CURSOR}}
_off_emitted.clear()
_sweep(_fk, "C_LEG", _st_l, _poll(_fk, "C_LEG", _st_l))
check("10y-iv. a legacy file's first poll writes sweep_floor_ts = now",
      float(_st_l.get("sweep_floor_ts") or 0) >= _YN, f"state={_st_l}")
check("10y-iv. a legacy file replays no backlog on upgrade and gains no baseline_ts",
      _off_emitted == [] and "baseline_ts" not in _st_l, f"emitted={_off_emitted} state={_st_l}")

# 10y-v. THE WINDOW, AND THE REVIVAL SCAN BEYOND IT. A tracked thread whose
#      parent is older than the window and whose newest reply read is older
#      than it too is invisible to the 7-day passes: neither history read lists
#      its parent and the old-parent pass skips a cursor that old. The revival
#      scan (10z) reads the history older than the window, back to the
#      horizon, and reads such a thread when its parent's `latest_reply` moved
#      past the thread's cursor - so its new reply IS delivered, once. One whose
#      parent is older than the window but whose newest reply read is inside it
#      costs exactly one replies call per sweep (the old-parent pass), and the
#      revival scan adds no second call for it. The sweep's history read stops
#      at the window start.
#      NEGATIVE CONTROL, and the reason the revival's delivery means anything:
#      the 7-day passes alone make NO call for the revived thread and deliver
#      nothing from it - measured before the revival step runs.
_O1, _O2, _O3 = _ago(10 * _DAY), _ago(10 * _DAY - 1), _ago(10 * _DAY - 2)
_fk = _FakeSlack(_CHATTER + [_msg(_O1, "ancient parent, quiet thread"),
                             _msg(_O2, "ancient parent, live thread"),
                             _msg(_O3, "ancient parent, nothing new")],
                 {_O1: [_msg(_ago(8 * _DAY), "o1 old"), _msg(_ago(60), "o1 revived")],
                  _O2: [_msg(_ago(3 * _DAY), "o2 recent"), _msg(_ago(60), "o2 new")],
                  _O3: [_msg(_ago(3 * _DAY), "o3 recent")]})
_st_d = {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {_O1: _ago(8 * _DAY), _O2: _ago(3 * _DAY), _O3: _ago(3 * _DAY)}}
_off_emitted.clear()
_edge_d = _poll(_fk, "C_WIN", _st_d)
_sweep(_fk, "C_WIN", _st_d, _edge_d)
_n_sweep_d = len(_fk.calls)
_o1_by_sweep = (_fk.n("conversations.replies", ts=_O1), list(_off_emitted))
_revive_cycle(_fk, "C_WIN", _st_d, _edge_d)
check("10y-v. NEGATIVE CONTROL: the 7-day passes alone make no call for the revived thread and deliver nothing from it",
      _o1_by_sweep[0] == 0 and ("o1 revived", _O1) not in _o1_by_sweep[1],
      f"calls={_o1_by_sweep[0]} emitted by the sweep={_o1_by_sweep[1]}")
check("10y-v. a thread whose parent AND newest read reply are older than the window is read by the revival "
      "scan: its new reply is delivered once, its old one not",
      _fk.n("conversations.replies", ts=_O1) == 1 and _off_emitted.count(("o1 revived", _O1)) == 1
      and ("o1 old", _O1) not in _off_emitted,
      f"calls={_fk.n('conversations.replies', ts=_O1)} emitted={_off_emitted}")
check("10y-v. an old parent with a reply read inside the window costs one call and delivers its new reply",
      _fk.n("conversations.replies", ts=_O2) == 1 and _off_emitted.count(("o2 new", _O2)) == 1
      and sorted(_off_emitted) == sorted([("o1 revived", _O1), ("o2 new", _O2)]),
      f"calls={_fk.n('conversations.replies', ts=_O2)} emitted={_off_emitted}")
check("10y-v. a read that finds nothing new leaves the cursor where it was, not at the floor it started from",
      _fk.n("conversations.replies", ts=_O3) == 1 and _st_d["threads"][_O3] == _ago(3 * _DAY),
      f"calls={_fk.n('conversations.replies', ts=_O3)} cursor={_st_d['threads'][_O3]}")
_sweep_hist = [p for m, p, _ in _fk.calls[:_n_sweep_d] if m == "conversations.history" and "latest" in p]
check("10y-v. the sweep's history read stops at the 7-day window start",
      len(_sweep_hist) >= 1
      and all(abs(float(p["oldest"]) - (_YN - _WINDOW)) < 60 for p in _sweep_hist),
      f"sweep history calls={_sweep_hist}")

# 10y-vi. THE CATCH-UP. After downtime, 120 new top-level messages arrived; the
#      poll reads forward from the channel cursor and delivers every one, once,
#      in order. One page of 50 would have dropped 70 of them for good. The
#      catch-up keeps messages from the cursor ON (`>= start`), the cursor's own
#      message included, so that message's thread is read by the catch-up itself
#      - delivered once, never repeating the message - and the same cycle's
#      sweep, which starts below the cursor, adds nothing.
_old5 = [_msg(_ago(5 * _DAY + i), f"seen {i}") for i in range(5)]
_new120 = [_msg(_ago(7200 - 50 * i), f"downtime {i:03d}") for i in range(120)]
_AT_CURSOR = _old5[0]["ts"]   # the newest message the poll had read: the channel cursor itself
_fk = _FakeSlack(_old5 + _new120, {_AT_CURSOR: [_msg(_ago(3000), "reply under the cursor's own message")]})
_st_e = {"channel_ts": max((m["ts"] for m in _old5), key=float),
         "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(30 * _DAY), "threads": {}}
check("REGIME CONTROL: the message at the old cursor is the one the fixture threads",
      _AT_CURSOR == _st_e["channel_ts"])
_off_emitted.clear()
_st_e_edge = _poll(_fk, "C_DOWN", _st_e)
check("10y-vi. every top-level message since the cursor is delivered once, in order",
      [t for t, p in _off_emitted if p is None] == [f"downtime {i:03d}" for i in range(120)],
      f"emitted {len(_off_emitted)}: first={_off_emitted[:1]} last={_off_emitted[-1:]}")
check("10y-vi. the channel cursor ends at the newest message",
      _st_e["channel_ts"] == _new120[-1]["ts"], f"channel_ts={_st_e['channel_ts']}")
check("10y-vi. the catch-up stops at the cursor: one page of 50 plus one chunk",
      _fk.n("conversations.history") == 2, f"history calls={_fk.n('conversations.history')}")
_sweep(_fk, "C_DOWN", _st_e, _st_e_edge)
check("10y-vi. the cursor message's thread is read by the catch-up (>= start), once; the sweep adds nothing",
      [x for x in _off_emitted if x[1] is not None] == [("reply under the cursor's own message", _AT_CURSOR)]
      and _off_emitted.count(("seen 0", None)) == 0, f"emitted={[x for x in _off_emitted if x[1]]}")

# 10y-vii. THE CAP. A cursor older than the window pages back no further than the
#      window start; what lies between the two is not read, and ONE WATCH-INFO
#      line says so - the next poll says nothing more.
_pre = [_msg(_ago(8 * _DAY + 60 * i), f"pre-window {i}") for i in range(5)]
_in80 = [_msg(_ago(6 * _DAY - 600 * i), f"in-window {i:02d}") for i in range(80)]
_fk = _FakeSlack(_pre + _in80)
_st_f = {"channel_ts": _ago(9 * _DAY), "baseline_ts": _ago(30 * _DAY),
         "sweep_floor_ts": _ago(30 * _DAY), "threads": {}}
check("10y-vii. REGIME CONTROL: posts really exist between the cursor and the window start",
      all(float(_st_f["channel_ts"]) < float(m["ts"]) < _YN - _WINDOW for m in _pre))
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_CAP", _st_f)
_cap1 = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-INFO")]
check("10y-vii. a cursor past the window delivers the in-window messages and none older",
      [t for t, _p in _off_emitted] == [f"in-window {i:02d}" for i in range(80)],
      f"emitted {len(_off_emitted)}: {_off_emitted[:2]}")
check("10y-vii. the cap is announced by ONE WATCH-INFO line naming the conversation",
      len(_cap1) == 1 and "C_CAP" in _cap1[0], f"info={_cap1}")
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_CAP", _st_f)
check("10y-vii. the next poll says nothing more",
      "WATCH-INFO" not in _buf.getvalue(), f"stderr={_buf.getvalue()!r}")

# 10y-viii. STEADY STATE costs what the one-page poll cost. A caught-up busy
#      conversation (410 top-level posts in the window) is ONE history call per
#      poll and no replies call; its sweep pages the 360 posts below the page
#      edge (exclusive: the edge is on the page) back to the window start in
#      ceil(360/200) = 2 calls, where a
#      sweep that ignored the edge and re-read the page would need 3 - the count
#      is chosen so the two differ. A quiet conversation whose page reaches its
#      start costs the sweep NOTHING.
_busy = [_msg(_ago(6 * _DAY - 1260 * i), f"busy {i}") for i in range(410)]
_fk = _FakeSlack(_busy)
_st_g = {"channel_ts": max((m["ts"] for m in _busy), key=float),
         "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY), "threads": {}}
_off_emitted.clear()
_edge_g = _poll(_fk, "C_BUSY", _st_g)
check("10y-viii. a caught-up poll is one history call of 50 and no replies call",
      _fk.calls and [(m, p.get("limit")) for m, p, _ in _fk.calls] == [("conversations.history", 50)],
      f"calls={[(m, p) for m, p, _ in _fk.calls]}")
_n0 = len(_fk.calls)
_sweep(_fk, "C_BUSY", _st_g, _edge_g)
check("10y-viii. the sweep of 360 off-page posts is two history pages from the page edge, no replies call",
      [m for m, _p, _ in _fk.calls[_n0:]] == ["conversations.history"] * 2
      and _fk.calls[_n0][1].get("latest") == _edge_g,
      f"edge={_edge_g} sweep calls={[(m, p) for m, p, _ in _fk.calls[_n0:]]}")
_fk = _FakeSlack([_msg(_ago(3600 * i), f"dm {i}") for i in range(10)])
_st_q = {"channel_ts": _ago(0), "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {}}
_edge_q = _poll(_fk, "D_QUIET", _st_q, is_dm=True)
_n0 = len(_fk.calls)
_sweep(_fk, "D_QUIET", _st_q, _edge_q, is_dm=True)
check("10y-viii. a conversation whose page reaches its start costs the sweep no call",
      _n0 == 1 and len(_fk.calls) == _n0, f"poll calls={_n0} sweep calls={len(_fk.calls) - _n0}")

# 10y-ix. A FAILED CALL MID-POLL DOES NOT RE-SEND. Delivery is decided against
#      `channel_ts`, so it has to advance with every top-level message the poll
#      delivers, not once at the end: main() keeps the same state dict after a
#      failed poll, and a cursor that only moved at the end leaves every message
#      delivered before the failure to be delivered again. The pre-existing form
#      of the watcher did exactly that whenever a replies call raised.
_A, _PP, _PR = _ago(200), _ago(100), _ago(50)
_fk = _FakeSlack([_msg(_ago(400), "old"), _msg(_A, "new top-level"), _msg(_PP, "new parent")],
                 {_PP: [_msg(_PR, "reply")]},
                 fail={"conversations.replies": lambda: w.SlackApiError("conversations.replies",
                                                                        "ratelimited")})
_st_h = {"channel_ts": _ago(300), "baseline_ts": _ago(_DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {}}
_off_emitted.clear()
try:
    _poll(_fk, "C_MID", _st_h)
    _mid_raised = False
except w.SlackApiError:
    _mid_raised = True
_poll(_fk, "C_MID", _st_h)                    # same dict, exactly as main() keeps it
check("10y-ix. REGIME CONTROL: the first poll really failed mid-way",
      _mid_raised and _fk.n("conversations.replies") == 2, f"raised={_mid_raised} calls={_fk.calls}")
check("10y-ix. a poll that fails mid-way does not re-send what it already delivered",
      _off_emitted == [("new top-level", None), ("new parent", None), ("reply", _PP)],
      f"emitted={_off_emitted}")

# 10y-x. A RATE-LIMITED SWEEP stops at its first refused call and raises it
#      unchanged (main() turns it into one `WATCH-ERROR sweep` line, section 17):
#      no retry of an `ok:false` answer and no further pages, so a sweep adds no
#      pressure to a bucket that is already refusing.
_fk = _FakeSlack(_busy, fail={"conversations.history": lambda: w.SlackApiError(
    "conversations.history", "ratelimited")})
_st_r = dict(_st_g, threads={})
try:
    _sweep(_fk, "C_RL", _st_r, _edge_g)
    _rl_exc = None
except Exception as e:  # noqa: BLE001 - the check reads which exception
    _rl_exc = e
check("10y-x. a rate-limited sweep raises the SlackApiError after ONE call",
      isinstance(_rl_exc, w.SlackApiError) and _rl_exc.code == "ratelimited"
      and len(_fk.calls) == 1, f"exc={_rl_exc!r} calls={len(_fk.calls)}")

# 10y-xi. ROLLBACK SAFETY: the state file gains ONE key and changes no other.
#      The previous watcher loads the dict and rewrites all of it, so an unknown
#      key survives a rollback; a renamed or reshaped one would not. Every value
#      stays a ts string and `threads` stays parent ts -> cursor ts. The state is
#      born here from first sight, so the shape measured is the one this code
#      writes, not one a fixture wrote for it. At first sight the sweep floor is
#      the first-sight baseline itself.
_fk = _FakeSlack(_CHATTER + [_msg(_P, "thread parent, two days old")],
                 {_P: [_msg(_P_R1, "earlier reply"), _msg(_P_YES, "yes")]})
_st_x = {}
_poll(_fk, "C_NEW", _st_x)                    # first sight
_sweep(_fk, "C_NEW", _st_x, _poll(_fk, "C_NEW", _st_x))
_st_x = json.loads(json.dumps(_st_x))
check("10y-xi. first sight sets the sweep floor to the first-sight baseline",
      _st_x.get("sweep_floor_ts") is not None
      and _st_x.get("sweep_floor_ts") == _st_x.get("baseline_ts"), f"state={_st_x}")
check("10y-xi. the state file is the old shape plus sweep_floor_ts, and nothing else",
      set(_st_x) == {"channel_ts", "baseline_ts", "threads", "sweep_floor_ts"}
      and all(isinstance(_st_x[k], str) for k in ("channel_ts", "baseline_ts", "sweep_floor_ts"))
      and all(isinstance(k, str) and isinstance(v, str) for k, v in _st_x["threads"].items()),
      f"state={_st_x}")


# 10y-iv-b. The file shape MOST cursor files have when sweeping begins: a
#      first-sight baseline but no sweep floor. Its first poll sets the floor to
#      "now", NOT to the baseline - the baseline is days or weeks old, and a
#      floor there would deliver the whole dropped backlog on the first sweep.
_fk = _FakeSlack(_CHATTER + [_msg(_T, "stuck thread")], {_T: list(_backlog)})
_st_bb = {"channel_ts": _NEWEST, "baseline_ts": _ago(6 * _DAY), "threads": {_T: _T_CURSOR}}
_off_emitted.clear()
_sweep(_fk, "C_BB", _st_bb, _poll(_fk, "C_BB", _st_bb))
check("10y-iv-b. a file with a baseline and no sweep floor gets the floor at now, not at its baseline",
      float(_st_bb.get("sweep_floor_ts") or 0) >= _YN, f"state={_st_bb}")
check("10y-iv-b. ...and replays no backlog",
      _off_emitted == [], f"emitted={_off_emitted}")


def _calls_by_poll(fake, n0):
    """History calls the fake served since index n0."""
    return [p for m, p, _ in fake.calls[n0:] if m == "conversations.history"]


# 10y-xii. THE CATCH-UP CAP. 650 top-level messages arrived while the watcher was
#      down. The catch-up delivers the NEWEST 200 - recency is what a returning
#      agent needs - in order, once, for TWO history calls (the page and the
#      newest-201 call): nothing is counted. ONE WATCH-INFO line names the
#      conversation, the range from the cursor to the oldest delivered message
#      in ISO UTC, says thread replies there were skipped too, and names the
#      fetch recipe - no count. The sweep floor rises to the oldest delivered
#      message: a reply under a skipped parent posted before it is not
#      delivered, one posted after it is. The cursor ends at the newest message,
#      so the next poll is steady state: one call, no line, nothing repeated.
import datetime as _dt


def _iso_utc(ts):
    return _dt.datetime.fromtimestamp(float(ts), _dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _calls_by_poll(fake, n0):
    """History calls the fake served since index n0."""
    return [p for m, p, _ in fake.calls[n0:] if m == "conversations.history"]


_old3 = [_msg(_ago(3 * _DAY + i), f"seen {i}") for i in range(3)]
_new650 = [_msg(_ago(20000 - 20 * i), f"backlog {i:03d}") for i in range(650)]
_SK = _new650[100]["ts"]                  # a skipped parent
_KEPT_OLDEST = _new650[450]["ts"]         # the oldest message the cap delivers
_SK_OLD = _ago(20000 - 20 * 300)          # a reply under _SK, before the oldest delivered
_fk = _FakeSlack(_old3 + _new650, {_SK: [_msg(_SK_OLD, "skipped-thread reply before the cap"),
                                         _msg(_ago(30), "skipped-thread reply after the cap")]})
_cursor_k = max((m["ts"] for m in _old3), key=float)
_st_k = {"channel_ts": _cursor_k, "baseline_ts": _ago(30 * _DAY),
         "sweep_floor_ts": _ago(30 * _DAY), "threads": {}}
check("10y-xii. REGIME CONTROL: one reply lies before the oldest delivered message and one after, both past the old floor",
      float(_st_k["sweep_floor_ts"]) < float(_SK_OLD) < float(_KEPT_OLDEST) < _YN - 30)
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _cap_edge1 = _poll(_fk, "C_CATCH", _st_k)
_cap_info = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
_cap_calls1 = _fk.n("conversations.history")
check("10y-xii. a 650-post backlog delivers exactly the NEWEST 200, in order, once",
      [t for t, p in _off_emitted if p is None] == [f"backlog {i:03d}" for i in range(450, 650)],
      f"emitted {len(_off_emitted)}: first={_off_emitted[:1]} last={_off_emitted[-1:]}")
check("10y-xii. ONE WATCH-INFO line: the conversation, cursor-to-oldest-delivered in ISO UTC, thread replies, the recipe, no count",
      len(_cap_info) == 1 and _cap_info[0].startswith("WATCH-INFO") and "C_CATCH" in _cap_info[0]
      and f"from {_iso_utc(_cursor_k)} to before {_iso_utc(_KEPT_OLDEST)}" in _cap_info[0]
      and "thread replies" in _cap_info[0] and "Fetch a message / thread" in _cap_info[0]
      and "450" not in _cap_info[0], f"lines={_cap_info}")
check("10y-xii. the catch-up costs exactly two history calls: the page and the newest-201 call",
      _cap_calls1 == 2, f"history calls={_cap_calls1}")
check("10y-xii. the sweep floor rises to the oldest delivered message",
      _st_k["sweep_floor_ts"] == _KEPT_OLDEST, f"floor={_st_k['sweep_floor_ts']} oldest kept={_KEPT_OLDEST}")
_off_emitted.clear()
_sweep(_fk, "C_CATCH", _st_k, _cap_edge1)       # the same cycle's sweep, from the catch-up's edge
check("10y-xii. under a skipped parent the sweep delivers the reply after the cap, once, and not the one before it",
      _off_emitted == [("skipped-thread reply after the cap", _SK)], f"edge={_cap_edge1} emitted={_off_emitted}")
_off_emitted.clear()
_n0 = len(_fk.calls)
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_CATCH", _st_k)
check("10y-xii. the cursor ends past the skipped range: the next poll is one call, silent, and repeats nothing",
      _st_k["channel_ts"] == _new650[-1]["ts"] and len(_calls_by_poll(_fk, _n0)) == 1
      and _off_emitted == [] and "WATCH-" not in _buf.getvalue(),
      f"cursor={_st_k['channel_ts']} calls={len(_calls_by_poll(_fk, _n0))} emitted={_off_emitted[:2]}")

# 10y-xii-d. A 6400-POST OUTAGE costs the catch-up poll exactly TWO history calls
#      and prints one line: nothing is counted, so the cost does not grow with
#      the backlog (a count would be 33 calls in one poll, outside the budget).
_new6400 = [_msg(_ago(90000 - 10 * i), f"big {i:04d}") for i in range(6400)]
_fk = _FakeSlack(_old3 + _new6400)
_st_big = {"channel_ts": _cursor_k, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
           "threads": {}}
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_BIG", _st_big)
check("10y-xii-d. a 6400-post backlog: exactly two history calls, one line, the newest 200 delivered",
      _fk.n("conversations.history") == 2
      and len([ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]) == 1
      and [t for t, p in _off_emitted if p is None] == [f"big {i:04d}" for i in range(6200, 6400)],
      f"calls={_fk.n('conversations.history')} emitted={len(_off_emitted)} stderr={_buf.getvalue()[:160]!r}")

# 10y-xii-e. EXACTLY 200 after the cursor is no skip: all of them delivered, no
#      line, and the sweep floor where it was. (The newest-201 call's extra
#      message is the cursor's own, not a skipped one.)
_new200 = [_msg(_ago(9000 - 10 * i), f"two {i:03d}") for i in range(200)]
_fk = _FakeSlack(_old3 + _new200)
_st_200 = {"channel_ts": _cursor_k, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
           "threads": {}}
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_200", _st_200)
check("10y-xii-e. a backlog of exactly 200 is delivered whole, with no line and the floor unmoved",
      [t for t, p in _off_emitted if p is None] == [f"two {i:03d}" for i in range(200)]
      and "WATCH-" not in _buf.getvalue() and _st_200["sweep_floor_ts"] == _ago(30 * _DAY),
      f"emitted={len(_off_emitted)} stderr={_buf.getvalue()[:160]!r} floor={_st_200['sweep_floor_ts']}")

# 10y-xii-f. THE FLOOR IS NEVER LOWERED: a sweep floor already above the oldest
#      delivered message stays where it was.
_fk = _FakeSlack(_old3 + _new650)
_st_hi = {"channel_ts": _cursor_k, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(10),
          "threads": {}}
with contextlib.redirect_stderr(io.StringIO()):
    _poll(_fk, "C_HIFLOOR", _st_hi)
check("10y-xii-f. a catch-up never lowers the sweep floor",
      _st_hi["sweep_floor_ts"] == _ago(10), f"floor={_st_hi['sweep_floor_ts']}")


class _RefuseNth(_FakeSlack):
    """Raises a rate-limit answer on the Nth history call it is asked for."""
    def __init__(self, *a, refuse_at, **k):
        super().__init__(*a, **k)
        self.refuse_at, self.n_hist = refuse_at, 0

    def __call__(self, method, **params):
        if method == "conversations.history":
            self.n_hist += 1
            if self.n_hist == self.refuse_at:
                self.calls.append((method, dict(params), "RAISED"))
                raise w.SlackApiError("conversations.history", "ratelimited")
        return super().__call__(method, **params)


# 10y-xii-b. A REFUSED newest-200 call delivers nothing, prints no line and moves
#      no cursor; the next poll does the whole catch-up.
_fk = _RefuseNth(_old3 + _new650, refuse_at=2)
_st_k2 = dict(_st_k, channel_ts=max((m["ts"] for m in _old3), key=float), threads={})
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    try:
        _poll(_fk, "C_REFUSED", _st_k2)
        _ref_raised = False
    except w.SlackApiError:
        _ref_raised = True
    _ref_lines1 = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
    _ref_cursor = _st_k2["channel_ts"]
    try:
        _poll(_fk, "C_REFUSED", _st_k2)
        _ref2_exc = None
    except Exception as e:  # noqa: BLE001 - a raise is the failure being measured
        _ref2_exc = e
check("10y-xii-b. a refused catch-up delivers nothing, prints nothing and leaves the cursor",
      _ref_raised and _ref_lines1 == [] and _ref_cursor == max((m["ts"] for m in _old3), key=float),
      f"raised={_ref_raised} lines={_ref_lines1} cursor={_ref_cursor}")
check("10y-xii-b. the next poll does the catch-up: the newest 200 and one line",
      _ref2_exc is None
      and [t for t, p in _off_emitted if p is None] == [f"backlog {i:03d}" for i in range(450, 650)]
      and len([ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]) == 1,
      f"emitted={len(_off_emitted)}")

# 10y-xiii-b. THE CAPPED CATCH-UP DELIVERS ONLY WHAT IT SAYS IT READ. A quiet
#      channel whose newest-50 page reaches back past the window, and a cursor
#      older than the window (a bot re-invited weeks later): the messages from
#      before the window start are not delivered - the WATCH-INFO line says they
#      were not read - even though the poll's own page holds them.
_q_pre = [_msg(_ago(8 * _DAY + 600 * i), f"pre-window {i:02d}") for i in range(40)]
_q_in = [_msg(_ago(6 * _DAY - 3600 * i), f"in-window {i:02d}") for i in range(20)]
_fk = _FakeSlack(_q_pre + _q_in)
_st_q2 = {"channel_ts": _ago(20 * _DAY), "baseline_ts": _ago(30 * _DAY),
          "sweep_floor_ts": _ago(30 * _DAY), "threads": {}}
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _poll(_fk, "C_QUIET", _st_q2)
_q_page = _fk.calls[0][2]
check("10y-xiii-b. REGIME CONTROL: the poll's own page holds messages from before the window start",
      sum(1 for t in _q_page if float(t) < _YN - _WINDOW) >= 20, f"page={len(_q_page)}")
check("10y-xiii-b. a capped catch-up delivers the in-window messages and none of the page's older ones",
      [t for t, _p in _off_emitted] == [f"in-window {i:02d}" for i in range(20)],
      f"emitted={[t for t, _p in _off_emitted][:3]}... ({len(_off_emitted)})")


def _try_sweep(fake, cid, state, edge=None, pos=None, **kw):
    """sweep_channel from `pos` (or a new sweep from `edge`), with keyword
    arguments a module may not take yet: a tree without them REDS the check
    instead of crashing the file. Returns (result, exception)."""
    w.api = fake
    try:
        if pos is None:
            pos = w.new_sweep(edge)
            if pos is None:
                return True, None
        return w.sweep_channel(cid, "general", state, pos, **kw), None
    except Exception as e:  # noqa: BLE001
        return None, e


# 10y-xiv. A SWEEP IS RESUMABLE. Given a budget of one call, it stops after one
#      history page and says so, recording where; handed that position back
#      with budget for the rest, it continues from there and reads what it had
#      not yet read, once. The thread fixture sits on the SECOND sweep page, so
#      it is read only after the resume - and its replies call is paid for from
#      the same budget as the page.
_deep = _ago(5.9 * _DAY)
_busy2 = [_msg(_ago(6 * _DAY - 1260 * i), f"busy {i}") for i in range(410)] + [_msg(_deep, "deep parent")]
_fk = _FakeSlack(_busy2, {_deep: [_msg(_ago(90), "deep reply")]})
_st_s = {"channel_ts": max((m["ts"] for m in _busy2), key=float), "baseline_ts": _ago(30 * _DAY),
         "sweep_floor_ts": _ago(_DAY), "threads": {}}
_edge_s = _poll(_fk, "C_RESUME", _st_s)
_pos = w.new_sweep(_edge_s) if hasattr(w, "new_sweep") else None
_off_emitted.clear()
_n0 = len(_fk.calls)
_r1, _e1 = _try_sweep(_fk, "C_RESUME", _st_s, _edge_s, pos=_pos, budget={"left": 1})
_calls1 = len(_calls_by_poll(_fk, _n0))
_emit1 = list(_off_emitted)
_n0 = len(_fk.calls)
_b2 = {"left": 2}
_r2, _e2 = _try_sweep(_fk, "C_RESUME", _st_s, _edge_s, pos=_pos, budget=_b2)
check("10y-xiv. a sweep given one call stops after one history page and reports itself unfinished",
      _e1 is None and _r1 is False and _calls1 == 1 and _emit1 == [],
      f"result={_r1} exc={_e1!r} calls={_calls1} emitted={_emit1}")
check("10y-xiv. handed its position back with two calls it reads page two and the deep thread, once",
      _e2 is None and _r2 is True and len(_calls_by_poll(_fk, _n0)) == 1
      and _fk.n("conversations.replies") == 1 and _b2["left"] == 0
      and _off_emitted == [("deep reply", _deep)],
      f"result={_r2} exc={_e2!r} hist={len(_calls_by_poll(_fk, _n0))} "
      f"replies={_fk.n('conversations.replies')} left={_b2} emitted={_off_emitted}")


class _ThreadFails(_FakeSlack):
    """The replies call for `bad` answers `code`; every other call is served."""
    def __init__(self, *a, bad, code, **k):
        super().__init__(*a, **k)
        self.bad, self.code = bad, code

    def __call__(self, method, **params):
        if method == "conversations.replies" and params.get("ts") == self.bad:
            self.calls.append((method, dict(params), "RAISED"))
            raise w.SlackApiError("conversations.replies", self.code)
        return super().__call__(method, **params)


# 10y-xv. ONE GONE THREAD DOES NOT STOP THE SWEEP. Two tracked threads with
#      parents older than the window; the first one's replies call answers
#      `thread_not_found` (its parent was deleted). The second one's reply is
#      still delivered, and the gone thread KEEPS its cursor with ONE line across
#      two sweeps: the revival scan lists parents that old, so a forgotten
#      thread would be read again from the window edge (10z-f). It costs one call
#      per sweep while its cursor is inside the window. A rate-limit answer is
#      different: it is about the bucket, so it stops the sweep.
_B1, _B2 = _ago(10 * _DAY), _ago(10 * _DAY - 1)
_tf_top = _CHATTER + [_msg(_B1, "deleted-parent thread"), _msg(_B2, "live old thread")]
_tf_thr = {_B1: [_msg(_ago(2 * _DAY), "b1")], _B2: [_msg(_ago(3 * _DAY), "b2 old"), _msg(_ago(60), "b2 new")]}
_fk = _ThreadFails(_tf_top, _tf_thr, bad=_B1, code="thread_not_found")
_st_t = {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {_B1: _ago(3 * _DAY), _B2: _ago(3 * _DAY)}}
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _r_t1, _e_t1 = _try_sweep(_fk, "C_TF", _st_t, _poll(_fk, "C_TF", _st_t))
    _r_t2, _e_t2 = _try_sweep(_fk, "C_TF", _st_t, _poll(_fk, "C_TF", _st_t))
_tf_lines = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
check("10y-xv. a gone thread does not stop the sweep: the next thread's reply is delivered once",
      _e_t1 is None and _e_t2 is None and _off_emitted == [("b2 new", _B2)],
      f"exc={_e_t1!r}/{_e_t2!r} emitted={_off_emitted}")
check("10y-xv. the gone thread keeps its cursor, called once a sweep, with ONE line naming it across two sweeps",
      _st_t["threads"].get(_B1) == _ago(3 * _DAY) and _fk.n("conversations.replies", ts=_B1) == 2
      and len(_tf_lines) == 1 and _B1 in _tf_lines[0] and "thread_not_found" in _tf_lines[0],
      f"threads={sorted(_st_t['threads'])} calls={_fk.n('conversations.replies', ts=_B1)} "
      f"lines={_tf_lines}")
_fk = _ThreadFails(_tf_top, _tf_thr, bad=_B1, code="ratelimited")
_st_t2 = dict(_st_t, threads={_B1: _ago(3 * _DAY), _B2: _ago(3 * _DAY)})
_off_emitted.clear()
_r_t3, _e_t3 = _try_sweep(_fk, "C_TF2", _st_t2, _poll(_fk, "C_TF2", _st_t2))
check("10y-xv. a rate-limit answer on a thread stops the sweep (it is about the bucket, not the thread)",
      isinstance(_e_t3, w.SlackApiError) and _e_t3.code == "ratelimited" and _off_emitted == [],
      f"exc={_e_t3!r} emitted={_off_emitted}")


class _ThreadRaises(_FakeSlack):
    """The replies call for `bad` raises whatever `make()` builds, `times` times."""
    def __init__(self, *a, bad, make, times=10**9, **k):
        super().__init__(*a, **k)
        self.bad, self.make, self.times = bad, make, times

    def __call__(self, method, **params):
        if method == "conversations.replies" and params.get("ts") == self.bad and self.times:
            self.times -= 1
            self.calls.append((method, dict(params), "RAISED"))
            raise self.make()
        return super().__call__(method, **params)


# HTTP 429 - the form Slack's rate limit actually takes, raised by urlopen before
# any body is read - and a service-wide Slack code both stop the sweep too:
# neither is about the one thread.
for _label, _make in (("an HTTP 429", lambda: urllib.error.HTTPError(
                           "https://slack.com/api/conversations.replies", 429, "Too Many Requests",
                           {}, None)),
                      ("internal_error", lambda: w.SlackApiError("conversations.replies",
                                                                 "internal_error"))):
    _fk = _ThreadRaises(_tf_top, _tf_thr, bad=_B1, make=_make)
    _st_t4 = dict(_st_t, threads={_B1: _ago(3 * _DAY), _B2: _ago(3 * _DAY)})
    _off_emitted.clear()
    _r_t4, _e_t4 = _try_sweep(_fk, "C_TF4", _st_t4, _poll(_fk, "C_TF4", _st_t4))
    check(f"10y-xv. {_label} on one thread stops the sweep instead of being skipped",
          _e_t4 is not None and _off_emitted == [], f"exc={_e_t4!r} emitted={_off_emitted}")

# 10y-xv-b. THE OLD-PARENT STEP RESUMES after the last thread it finished: a
#      rate limit on the second of three such threads, then the same position
#      handed back - the first thread is not called again.
_B3 = _ago(10 * _DAY - 2)
_fk = _ThreadRaises(_tf_top + [_msg(_B3, "third old thread")],
                    {_B1: [_msg(_ago(60), "b1 new")], _B2: [_msg(_ago(50), "b2 new")],
                     _B3: [_msg(_ago(40), "b3 new")]},
                    bad=_B2, times=1, make=lambda: w.SlackApiError("conversations.replies", "ratelimited"))
_st_t5 = {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {_B1: _ago(3 * _DAY), _B2: _ago(3 * _DAY), _B3: _ago(3 * _DAY)}}
_edge_t5 = _poll(_fk, "C_TF5", _st_t5)
_pos5 = w.new_sweep(_edge_t5) if hasattr(w, "new_sweep") else None
_off_emitted.clear()
_r5a, _e5a = _try_sweep(_fk, "C_TF5", _st_t5, _edge_t5, pos=_pos5)
_r5b, _e5b = _try_sweep(_fk, "C_TF5", _st_t5, _edge_t5, pos=_pos5)
check("10y-xv-b. a resumed old-parent step does not call the threads it already finished",
      isinstance(_e5a, w.SlackApiError) and _e5b is None
      and _fk.n("conversations.replies", ts=_B1) == 1
      and _off_emitted == [("b1 new", _B1), ("b2 new", _B2), ("b3 new", _B3)],
      f"exc={_e5a!r}/{_e5b!r} b1 calls={_fk.n('conversations.replies', ts=_B1)} emitted={_off_emitted}")

# 10y-xv-c. A HISTORY-PASS THREAD THAT ANSWERS thread_not_found KEEPS ITS CURSOR.
#      Its parent is still listed, so every sweep reaches it again: forgetting
#      it would repeat the line every sweep, and on an answer that turned out
#      transient would read it again from the floor and re-send replies already
#      delivered. So it is reported once per process and its cursor kept; the
#      sweep goes on to the next thread. (The old-parent pass keeps it the same
#      way - 10y-xv - because the revival scan lists parents that old.)
_HT, _HU = _ago(2 * _DAY), _ago(2 * _DAY - 1)
_HR1 = _ago(1.5 * _DAY)                    # already delivered: the stored cursor
_ht_top = _CHATTER + [_msg(_HT, "listed parent, thread answers not found"), _msg(_HU, "listed parent, live")]
_ht_thr = {_HT: [_msg(_HR1, "already delivered"), _msg(_ago(60), "ht new")],
           _HU: [_msg(_ago(50), "hu new")]}
_ht_state = lambda: {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(3 * _DAY),
                     "threads": {_HT: _HR1}}
check("10y-xv-c. REGIME CONTROL: the floor sits below the delivered reply, so a forgotten cursor would re-send it",
      float(_ht_state()["sweep_floor_ts"]) < float(_HR1))
_fk = _ThreadRaises(_ht_top, _ht_thr, bad=_HT,
                    make=lambda: w.SlackApiError("conversations.replies", "thread_not_found"))
_st_h1 = _ht_state()
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _rh1, _eh1 = _try_sweep(_fk, "C_HT1", _st_h1, _poll(_fk, "C_HT1", _st_h1))
    _rh2, _eh2 = _try_sweep(_fk, "C_HT1", _st_h1, _poll(_fk, "C_HT1", _st_h1))
_ht_lines = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
check("10y-xv-c. a listed parent's thread answering not-found keeps its cursor and is reported ONCE in two sweeps",
      _eh1 is None and _eh2 is None and _st_h1["threads"].get(_HT) == _HR1
      and len(_ht_lines) == 1 and _HT in _ht_lines[0],
      f"exc={_eh1!r}/{_eh2!r} cursor={_st_h1['threads'].get(_HT)} lines={_ht_lines}")
check("10y-xv-c. ...and the sweep goes on to the next thread",
      _off_emitted == [("hu new", _HU)], f"emitted={_off_emitted}")
_fk = _ThreadRaises(_ht_top, _ht_thr, bad=_HT, times=1,
                    make=lambda: w.SlackApiError("conversations.replies", "thread_not_found"))
_st_h2 = _ht_state()
_off_emitted.clear()
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    _try_sweep(_fk, "C_HT2", _st_h2, _poll(_fk, "C_HT2", _st_h2))
    _rh3, _eh3 = _try_sweep(_fk, "C_HT2", _st_h2, _poll(_fk, "C_HT2", _st_h2))
check("10y-xv-c. a not-found answer that turns out transient re-sends nothing: only the new reply arrives",
      _eh3 is None and _off_emitted.count(("ht new", _HT)) == 1
      and ("already delivered", _HT) not in _off_emitted,
      f"exc={_eh3!r} emitted={[e for e in _off_emitted if e[1] == _HT]}")


# 10y-xvi. A CURSOR PAST THE WINDOW WITH NOTHING INSIDE IT. A cursor older than
#      the window, 60 top-level posts after it, none in the last 7 days: the
#      catch-up finds nothing to deliver, says so ONCE, and moves the cursor to
#      the page's newest message, so every later poll is one call and silent.
#      Left where it was, every poll would repeat the catch-up AND its WATCH-INFO
#      line - a non-429 line per poll, the flood that stops the follower.
_old60 = [_msg(_ago(10 * _DAY - 3600 * i), f"old {i:02d}") for i in range(60)]
_fk = _FakeSlack(_old60)
_st_w = {"channel_ts": _ago(20 * _DAY), "baseline_ts": _ago(30 * _DAY),
         "sweep_floor_ts": _ago(30 * _DAY), "threads": {}}
check("10y-xvi. REGIME CONTROL: every post is newer than the cursor and older than the window start",
      all(float(_st_w["channel_ts"]) < float(m["ts"]) < _YN - _WINDOW for m in _old60))
_off_emitted.clear()
_w_info, _w_calls = [], []
for _ in range(5):
    _n0 = len(_fk.calls)
    _buf = io.StringIO()
    with contextlib.redirect_stderr(_buf):
        _poll(_fk, "C_EMPTYWIN", _st_w)
    _w_info += [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-INFO")]
    _w_calls.append(len(_calls_by_poll(_fk, _n0)))
check("10y-xvi. an empty window is announced ONCE in five polls, and nothing older is delivered",
      len(_w_info) == 1 and _off_emitted == [], f"info={_w_info} emitted={_off_emitted[:2]}")
check("10y-xvi. ...the cursor moves to the page's newest message, so every later poll is ONE call",
      _st_w["channel_ts"] == max((m["ts"] for m in _old60), key=float) and _w_calls == [2, 1, 1, 1, 1],
      f"cursor={_st_w['channel_ts']} calls per poll={_w_calls}")

# 10y-xviii. A PARENT WHOSE REPLIES CALL FAILED IS READ BY THE NEXT CATCH-UP. The
#      catch-up delivers parent P and moves the cursor to it, then P's replies
#      call fails. The next catch-up keeps messages from the cursor ON (its own
#      message included), so P's thread is read then - P itself is not delivered
#      again. From after the cursor, nothing would read that thread until the
#      sweep, whose floor here sits above P's reply.
_pb = [_msg(_ago(7200 - 50 * i), f"pb {i:03d}") for i in range(120)]
_P = _pb[50]["ts"]
_fk = _ThreadRaises(_old3 + _pb, {_P: [_msg(_ago(3000), "p reply")]}, bad=_P, times=1,
                    make=lambda: w.SlackApiError("conversations.replies", "ratelimited"))
_st_p = {"channel_ts": max((m["ts"] for m in _old3), key=float), "baseline_ts": _ago(30 * _DAY),
         "sweep_floor_ts": _ago(10), "threads": {}}
check("10y-xviii. REGIME CONTROL: the sweep floor sits above P's reply, so the sweep cannot deliver it",
      float(_st_p["sweep_floor_ts"]) > _YN - 3000)
_off_emitted.clear()
try:
    _poll(_fk, "C_PFAIL", _st_p)
    _p_raised = False
except w.SlackApiError:
    _p_raised = True
_p_cursor = _st_p["channel_ts"]
try:
    _poll(_fk, "C_PFAIL", _st_p)
    _p2_exc = None
except Exception as e:  # noqa: BLE001 - a raise is the failure being measured
    _p2_exc = e
check("10y-xviii. REGIME CONTROL: the first poll failed at P's replies call with the cursor on P",
      _p_raised and _p_cursor == _P, f"raised={_p_raised} cursor={_p_cursor} P={_P}")
check("10y-xviii. the next catch-up reads P's thread: its reply is delivered once and P is not repeated",
      _p2_exc is None and _off_emitted.count(("p reply", _P)) == 1
      and [t for t, p in _off_emitted if p is None] == [f"pb {i:03d}" for i in range(120)],
      f"exc={_p2_exc!r} replies={[e for e in _off_emitted if e[1]]} top={len(_off_emitted)}")

# 10y-xix. ONE BUDGET PER POLL BOUNDS EVERY SWEEP CALL - history pages AND replies
#      calls. 80 tracked threads with parents older than the window each cost a
#      replies call; with three calls a poll the sweep makes at most three per
#      poll, resumes after the last thread it finished, and reads each thread
#      exactly once. Two sweeps handed the same budget share it: together they
#      make no more calls than it holds.
_many = [_ago(10 * _DAY - i) for i in range(80)]
_fk = _FakeSlack(_CHATTER + [_msg(t, f"old parent {i}") for i, t in enumerate(_many)],
                 {t: [_msg(_ago(60 + i), f"r{i:02d}")] for i, t in enumerate(_many)})
_st_m = {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {t: _ago(3 * _DAY) for t in _many}}
_edge_m = _poll(_fk, "C_MANY", _st_m)
_pos_m = w.new_sweep(_edge_m) if hasattr(w, "new_sweep") else None
_off_emitted.clear()
_m_calls, _m_done, _m_exc = [], False, None
for _ in range(40):
    _n0 = len(_fk.calls)
    _m_done, _m_exc = _try_sweep(_fk, "C_MANY", _st_m, pos=_pos_m, budget={"left": 3})
    _m_calls.append(len(_fk.calls) - _n0)
    if _m_done or _m_exc:
        break
check("10y-xix. a three-call budget holds every poll's sweep to three calls, pages and replies alike",
      _m_exc is None and _m_done is True and max(_m_calls) <= 3 and sum(_m_calls) == 81,
      f"exc={_m_exc!r} done={_m_done} calls per poll={_m_calls}")
check("10y-xix. ...and the resumed sweep reads each of the 80 threads exactly once",
      all(_fk.n("conversations.replies", ts=t) == 1 for t in _many)
      and sorted(x for x, _p in _off_emitted) == [f"r{i:02d}" for i in range(80)],
      f"emitted={len(_off_emitted)}")
_fk = _FakeSlack(_CHATTER + [_msg(t, "p") for t in _many],
                 {t: [_msg(_ago(60), "r")] for t in _many})
_shared = {"left": 3}
_n0 = len(_fk.calls)
for _cid in ("C_SH1", "C_SH2"):
    _st_sh = {"channel_ts": _NEWEST, "baseline_ts": _ago(30 * _DAY), "sweep_floor_ts": _ago(_DAY),
              "threads": {t: _ago(3 * _DAY) for t in _many}}
    _try_sweep(_fk, _cid, _st_sh, _poll(_fk, _cid, _st_sh), budget=_shared)
_sh_sweep_calls = [m for m, p, _ in _fk.calls[_n0:] if m == "conversations.replies"
                   or (m == "conversations.history" and "latest" in p)]
check("10y-xix. two sweeps handed one budget make no more calls together than it holds",
      len(_sh_sweep_calls) == 3 and _shared["left"] == 0,
      f"sweep calls={len(_sh_sweep_calls)} left={_shared}")

# === 10z. THE REVIVAL SCAN: THREADS WHOSE PARENT IS OLDER THAN THE WINDOW ======
# The 7-day passes cannot see a thread whose parent is off the page and older
# than the window unless a reply in it was read inside the window: no history
# read they make lists a parent that old. A reply there - a colleague answering
# a three-week-old post, the bot's own answer to one, a human answering the bot -
# reached no watcher at all (measured: three replies in one such thread, one
# tagging the bot, reached none of six). The revival scan pages history from the
# window edge back to the horizon, one page per step, and reads a thread through
# the same `_read_thread` every other path uses when its parent's `latest_reply`
# moved past where the thread would be read from. Its position is a ts in the
# state FILE, so it resumes across sweeps and restarts. Main()'s wiring - the
# budget it may spend and the order it spends it in - is section 17n/17o.
#
# Where a revived thread is read FROM is the load-bearing rule: never below the
# window edge, tracked (10z-b) or not (10z-a), and never below the thread's
# cursor or the sweep floor either. An unread reply older than the window is
# dropped by design - the first cycle after a rollout, or any cycle longer than
# the window, must not replay weeks of a dark thread into a session.
_HORIZON = 90 * _DAY        # the horizon the ruling sets; w.REVIVAL_HORIZON_SECS is its one spelling
check("10z. the revival horizon is 90 days, written once as REVIVAL_HORIZON_SECS",
      getattr(w, "REVIVAL_HORIZON_SECS", None) == _HORIZON,
      f"REVIVAL_HORIZON_SECS={getattr(w, 'REVIVAL_HORIZON_SECS', None)}")


def _replies_for(fake, parent, since=0):
    """(params, what it handed back) of each replies call for `parent` since index `since`."""
    return [(p, got) for m, p, got in fake.calls[since:] if m == "conversations.replies" and p["ts"] == parent]


def _revival_history(fake, since):
    """The history calls served since index `since` - the revival's pages, when
    `since` is taken after the poll and the sweep."""
    return [p for m, p, _ in fake.calls[since:] if m == "conversations.history"]


# 10z-a. AN UNTRACKED REVIVED THREAD - one nobody involved the bot in - IS
#      DELIVERED, read from the WINDOW EDGE: the replies newer than the window
#      start arrive, the older ones do not. The sweep floor sits far below the
#      window edge here, so the edge, not the floor, is what suppresses.
#      NEGATIVE CONTROL: the 7-day passes alone make no call for it. REGIME
#      CONTROL: the replies call hands the pre-edge reply back (the fake ignores
#      `oldest`), so its suppression is the watcher's arithmetic, and the
#      `oldest` the call carries is asserted separately.
_U = _ago(30 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_U, "untracked old post")],
                 {_U: [_msg(_ago(20 * _DAY), "u before the window edge"),
                       _msg(_ago(2 * _DAY), "u inside the window"),
                       _msg(_ago(60), "u new")]})
_st_u = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(40 * _DAY),
         "threads": {}}
check("10z-a. REGIME CONTROL: the floor is below the pre-edge reply, which is older than the window start",
      float(_st_u["sweep_floor_ts"]) < float(_ago(20 * _DAY)) < _YN - _WINDOW)
_off_emitted.clear()
_edge_u = _poll(_fk, "C_REV_U", _st_u)
_sweep(_fk, "C_REV_U", _st_u, _edge_u)
_u_by_sweep = (len(_replies_for(_fk, _U)), list(_off_emitted))
_n0 = len(_fk.calls)
_revive_cycle(_fk, "C_REV_U", _st_u, _edge_u)
_u_calls = _replies_for(_fk, _U, _n0)
check("10z-a. NEGATIVE CONTROL: the 7-day passes do not read an untracked thread whose parent is older than the window",
      _u_by_sweep == (0, []), f"replies calls={_u_by_sweep[0]} emitted={_u_by_sweep[1]}")
check("10z-a. REGIME CONTROL: the revival's replies call handed back the reply from before the window edge",
      len(_u_calls) == 1 and "u before the window edge" in _u_calls[0][1], f"replies calls={_u_calls}")
check("10z-a. an UNTRACKED revived thread is delivered: only its replies after the window edge, once each",
      _off_emitted == [("u inside the window", _U), ("u new", _U)], f"emitted={_off_emitted}")
check("10z-a. ...read from the window edge: the replies call's oldest is the window start",
      len(_u_calls) == 1 and abs(float(_u_calls[0][0]["oldest"]) - (_YN - _WINDOW)) < 60,
      f"oldest={[p.get('oldest') for p, _ in _u_calls]} window start={_YN - _WINDOW:.6f}")
check("10z-a. ...and the thread is tracked from the newest reply read",
      _st_u["threads"].get(_U) == _ago(60), f"threads={_st_u['threads']}")

# 10z-b. A TRACKED REVIVED THREAD EMITS ONLY THE REPLIES NEWER THAN THE WINDOW
#      EDGE. Its cursor is 20 days old, and replies after it sit on both sides
#      of the window edge: the ones 15 and 10 days old were never delivered and
#      are dropped by design - a rollout must not replay weeks of a dark thread
#      into a session - and only the ones after the edge arrive. The cursor ends
#      at the newest reply, past the dropped ones, so a second cycle emits
#      nothing. REGIME CONTROL: floor < cursor < the dropped replies < window
#      start, and the replies call handed the dropped ones back (the fake
#      ignores `oldest`), so their suppression is the watcher's; the `oldest`
#      the call carries is the window edge, asserted on its own.
_T2 = _ago(40 * _DAY)
_T2_CUR = _ago(20 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_T2, "tracked old post")],
                 {_T2: [_msg(_ago(30 * _DAY), "t before the cursor"), _msg(_T2_CUR, "t at the cursor"),
                        _msg(_ago(15 * _DAY), "t dropped, 15 days old"),
                        _msg(_ago(10 * _DAY), "t dropped, 10 days old"),
                        _msg(_ago(2 * _DAY), "t inside the window"), _msg(_ago(60), "t new")]})
_st_t2 = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(50 * _DAY),
          "threads": {_T2: _T2_CUR}}
check("10z-b. REGIME CONTROL: floor < cursor < the dropped replies < window start",
      float(_st_t2["sweep_floor_ts"]) < float(_T2_CUR) < float(_ago(15 * _DAY)) < float(_ago(10 * _DAY))
      < _YN - _WINDOW)
_off_emitted.clear()
_edge_t2 = _poll(_fk, "C_REV_T", _st_t2)
_sweep(_fk, "C_REV_T", _st_t2, _edge_t2)
_t2_by_sweep = (len(_replies_for(_fk, _T2)), list(_off_emitted))
_n0 = len(_fk.calls)
_revive_cycle(_fk, "C_REV_T", _st_t2, _edge_t2)
_t2_calls = _replies_for(_fk, _T2, _n0)
_t2_first = list(_off_emitted)
_n1 = len(_fk.calls)
_revive_cycle(_fk, "C_REV_T", _st_t2, _edge_t2)
check("10z-b. NEGATIVE CONTROL: the 7-day passes do not read a tracked thread whose cursor is older than the window",
      _t2_by_sweep == (0, []), f"replies calls={_t2_by_sweep[0]} emitted={_t2_by_sweep[1]}")
check("10z-b. REGIME CONTROL: the revival's replies call handed back the replies older than the window edge",
      len(_t2_calls) == 1 and {"t dropped, 15 days old", "t dropped, 10 days old"} <= set(_t2_calls[0][1]),
      f"replies calls={_t2_calls}")
check("10z-b. a tracked dark thread emits only its replies newer than the window edge, once each",
      _t2_first == [("t inside the window", _T2), ("t new", _T2)], f"emitted={_t2_first}")
check("10z-b. ...read from the window edge, not the old cursor: the replies call's oldest is the window start",
      len(_t2_calls) == 1 and abs(float(_t2_calls[0][0]["oldest"]) - (_YN - _WINDOW)) < 60,
      f"oldest={[p.get('oldest') for p, _ in _t2_calls]} window start={_YN - _WINDOW:.6f}")
check("10z-b. ...its cursor ends at the newest reply, past the dropped ones",
      _st_t2["threads"].get(_T2) == _ago(60), f"cursor={_st_t2['threads'].get(_T2)}")
check("10z-b. ...and a second cycle emits nothing and reads nothing",
      _off_emitted == _t2_first and len(_replies_for(_fk, _T2, _n1)) == 0,
      f"emitted={_off_emitted} replies calls in cycle two={len(_replies_for(_fk, _T2, _n1))}")

# 10z-c. THE HORIZON. A parent older than 90 days is not scanned: its new reply
#      costs no call and prints nothing, and every revival page is bounded by
#      the horizon. NEGATIVE CONTROL: a parent at 80 days in the same
#      conversation, with a new reply, IS delivered - the scan ran and reached
#      past it, so the 100-day parent's silence is the horizon's.
_H100, _H80 = _ago(100 * _DAY), _ago(80 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_H100, "parent past the horizon"), _msg(_H80, "parent inside the horizon")],
                 {_H100: [_msg(_ago(95 * _DAY), "h100 read"), _msg(_ago(60), "h100 new")],
                  _H80: [_msg(_ago(75 * _DAY), "h80 read"), _msg(_ago(60), "h80 new")]})
_st_h = {"channel_ts": _NEWEST, "baseline_ts": _ago(200 * _DAY), "sweep_floor_ts": _ago(120 * _DAY),
         "threads": {_H100: _ago(95 * _DAY), _H80: _ago(75 * _DAY)}}
_off_emitted.clear()
_edge_h = _poll(_fk, "C_REV_H", _st_h)
_sweep(_fk, "C_REV_H", _st_h, _edge_h)
_n0 = len(_fk.calls)
_revive_cycle(_fk, "C_REV_H", _st_h, _edge_h)
_h_pages = _revival_history(_fk, _n0)
check("10z-c. NEGATIVE CONTROL: the scan ran and delivered the 80-day parent's new reply",
      _off_emitted.count(("h80 new", _H80)) == 1, f"emitted={_off_emitted}")
check("10z-c. a parent older than the 90-day horizon is not scanned: no call, no line",
      len(_replies_for(_fk, _H100)) == 0 and ("h100 new", _H100) not in _off_emitted,
      f"calls={len(_replies_for(_fk, _H100))} emitted={_off_emitted}")
check("10z-c. every revival page is bounded below by the horizon",
      _h_pages and all(abs(float(p.get("oldest", 0)) - (_YN - _HORIZON)) < 60 for p in _h_pages),
      f"revival history calls={_h_pages}")

# 10z-d. THE SCAN RESUMES FROM ITS SAVED POSITION AFTER A RESTART, and the
#      position is in the state FILE: written through the real save_state, read
#      back raw, then loaded by the real load_state into a process with nothing
#      in memory. 450 top-level posts between 10 and 83 days old are three pages
#      of 200; the revived thread sits on page two. A step given one call reads
#      page one and records its oldest ts. NEGATIVE CONTROL: that step did not
#      read the page-two thread. After the restart the first page read starts
#      below the saved position and the thread's reply arrives once. Reaching
#      the horizon clears the position, and the next step starts again at the
#      window edge.
_deep_rs = [_msg(_ago(10 * _DAY + 14000 * i), f"old {i:03d}") for i in range(450)]
_RS_P = _deep_rs[300]["ts"]
_fk = _FakeSlack(_CHATTER + _deep_rs, {_RS_P: [_msg(_ago(60), "deep reply on page two")]})
_st_rs = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {}}
check("10z-d. REGIME CONTROL: the fixture is three revival pages, every post inside the horizon",
      len(_deep_rs) == 450 and float(_deep_rs[-1]["ts"]) > _YN - _HORIZON)
_edge_rs = _poll(_fk, "C_REV_RS", _st_rs)
_sweep(_fk, "C_REV_RS", _st_rs, _edge_rs)
_off_emitted.clear()
_n0 = len(_fk.calls)
_rs_budget = {"left": 1}
_revive(_fk, "C_REV_RS", _st_rs, _edge_rs, budget=_rs_budget)
_rs_step1 = (len(_fk.calls) - _n0, list(_off_emitted), len(_replies_for(_fk, _RS_P)))
_rs_raw, _st_rs2 = None, None
with tempfile.TemporaryDirectory() as _rsd:
    _rs_cache = w.CACHE_DIR
    w.CACHE_DIR = _rsd
    try:
        w.save_state("C_REV_RS", _st_rs)
        with open(w.state_file("C_REV_RS")) as _f:
            _rs_raw = json.load(_f)
        _st_rs2 = w.load_state("C_REV_RS")      # the restarted process: nothing in memory
    finally:
        w.CACHE_DIR = _rs_cache
check("10z-d. a step given one call makes exactly one call: page one",
      _rs_step1[0] == 1 and _rs_budget["left"] == 0, f"calls={_rs_step1[0]} budget={_rs_budget}")
check("10z-d. the position after page one is its oldest ts, written in the state FILE",
      (_rs_raw or {}).get("revival_ts") == _deep_rs[199]["ts"],
      f"file revival_ts={(_rs_raw or {}).get('revival_ts')} page one oldest={_deep_rs[199]['ts']}")
check("10z-d. NEGATIVE CONTROL: the first step did not reach the page-two thread",
      _rs_step1[1] == [] and _rs_step1[2] == 0, f"emitted={_rs_step1[1]} replies calls={_rs_step1[2]}")
_n1 = len(_fk.calls)
_revive(_fk, "C_REV_RS", _st_rs2, _edge_rs)
_rs_resumed = _revival_history(_fk, _n1)
check("10z-d. after the restart the scan resumes below the saved position",
      bool(_rs_resumed) and _rs_resumed[0].get("latest") == _deep_rs[199]["ts"],
      f"first page after restart={_rs_resumed[:1]}")
for _ in range(10):
    if "revival_ts" not in (_st_rs2 or {}):
        break
    _revive(_fk, "C_REV_RS", _st_rs2, _edge_rs)
check("10z-d. ...and the page-two thread's reply is delivered, once",
      _off_emitted == [("deep reply on page two", _RS_P)], f"emitted={_off_emitted}")
_rs_cleared = hasattr(w, "new_revival") and "revival_ts" not in (_st_rs2 or {})
_n2 = len(_fk.calls)
_revive(_fk, "C_REV_RS", _st_rs2, _edge_rs)
_rs_wrapped = _revival_history(_fk, _n2)
check("10z-d. reaching the horizon clears the position, and the next step starts again at the window edge",
      _rs_cleared and bool(_rs_wrapped)
      and abs(float(_rs_wrapped[0].get("latest", 0)) - (time.time() - _WINDOW)) < 600,
      f"next step's first page={_rs_wrapped[:1]}")

# 10z-d-ii. THE POSITION NEVER RUNS AHEAD OF THE WORK. A step given one call
#      reads a page that lists a revived thread and has no call left to read
#      it: the position must stay where it was, so a restart - a process with
#      nothing in memory - re-reads that page and reads the thread. A position
#      written as soon as the page was read would put the thread above it, and
#      nothing would read it until the next cycle. REGIME CONTROL: the first
#      step really did read the page and stop before the thread.
_fk = _FakeSlack(_CHATTER + _deep_rs, {_deep_rs[100]["ts"]: [_msg(_ago(60), "reply on page one")]})
_st_pa = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {}}
_edge_pa = _poll(_fk, "C_REV_PA", _st_pa)
_sweep(_fk, "C_REV_PA", _st_pa, _edge_pa)
_off_emitted.clear()
_n0 = len(_fk.calls)
_pa_r = _revive(_fk, "C_REV_PA", _st_pa, _edge_pa, budget={"left": 1})
_pa_first = (_pa_r, len(_revival_history(_fk, _n0)), len(_replies_for(_fk, _deep_rs[100]["ts"])))
_st_pa2 = json.loads(json.dumps(_st_pa))      # the restart: the state as the file holds it
_revive(_fk, "C_REV_PA", _st_pa2, _edge_pa)
check("10z-d-ii. REGIME CONTROL: the one-call step read the page and stopped before the thread on it",
      _pa_first == (False, 1, 0), f"(result, pages, thread calls)={_pa_first}")
check("10z-d-ii. a page whose threads are not all read leaves the position where it was",
      "revival_ts" not in _st_pa, f"state revival_ts={_st_pa.get('revival_ts')}")
check("10z-d-ii. ...so after a restart the thread on that page is read, once",
      _off_emitted == [("reply on page one", _deep_rs[100]["ts"])], f"emitted={_off_emitted}")

# 10z-e. A STATE FILE WRITTEN BY TODAY'S CODE LOADS AND WORKS, WITH NO MIGRATION.
#      The file is born from first sight, a poll and a sweep - the code paths
#      this change leaves alone - written to disk and loaded back. REGIME
#      CONTROL: it is exactly the shape that code writes, with no revival key.
#      The revival then starts at the window edge, delivers the reply posted
#      after the file's sweep floor, and replays nothing below it. The oldest
#      shape (no baseline_ts, no sweep_floor_ts) loads too, gains its floor at
#      "now" from its first poll, and replays nothing.
_E = _ago(20 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_E, "old post, revived after the upgrade")],
                 {_E: [_msg(_ago(19 * _DAY), "e old reply"), _msg(_ago(60), "e reply before the upgrade")]})
_st_e0 = {}
_poll(_fk, "C_REV_UPG", _st_e0)                                 # first sight
_sweep(_fk, "C_REV_UPG", _st_e0, _poll(_fk, "C_REV_UPG", _st_e0))
with tempfile.TemporaryDirectory() as _upd:
    _up_cache = w.CACHE_DIR
    w.CACHE_DIR = _upd
    try:
        w.save_state("C_REV_UPG", _st_e0)
        with open(w.state_file("C_REV_UPG")) as _f:
            _up_raw = json.load(_f)
        _st_e1 = w.load_state("C_REV_UPG")
    finally:
        w.CACHE_DIR = _up_cache
check("10z-e. REGIME CONTROL: the file is exactly the shape today's code writes, with no revival key",
      set(_up_raw) == {"channel_ts", "baseline_ts", "sweep_floor_ts", "threads"}, f"file={_up_raw}")
_fk.threads[_E].append(_msg(f"{time.time() + 1:.6f}", "e reply after the upgrade"))
_off_emitted.clear()
_edge_e = _poll(_fk, "C_REV_UPG", _st_e1)
_sweep(_fk, "C_REV_UPG", _st_e1, _edge_e)
_n0 = len(_fk.calls)
_revive_cycle(_fk, "C_REV_UPG", _st_e1, _edge_e)
_e_pages = _revival_history(_fk, _n0)
check("10z-e. a file with no revival key starts the scan at the window edge",
      bool(_e_pages) and abs(float(_e_pages[0].get("latest", 0)) - (time.time() - _WINDOW)) < 600,
      f"first revival page={_e_pages[:1]}")
check("10z-e. ...delivers the reply posted after the upgrade, once, and replays nothing below the file's floor",
      _off_emitted == [("e reply after the upgrade", _E)], f"emitted={_off_emitted}")
check("10z-e. ...and keeps every key of the old shape, each value still a ts string",
      {"channel_ts", "baseline_ts", "sweep_floor_ts", "threads"} <= set(_st_e1)
      and set(_st_e1) <= {"channel_ts", "baseline_ts", "sweep_floor_ts", "threads", "revival_ts"}
      and all(isinstance(v, str) for k, v in _st_e1.items() if k != "threads"),
      f"state={_st_e1}")
_fk = _FakeSlack(_CHATTER + [_msg(_E, "old post, legacy file")],
                 {_E: [_msg(_ago(60), "legacy reply before the upgrade")]})
_st_leg = {"channel_ts": _NEWEST, "threads": {}}
_off_emitted.clear()
_edge_leg = _poll(_fk, "C_REV_LEG", _st_leg)
_sweep(_fk, "C_REV_LEG", _st_leg, _edge_leg)
_fk.threads[_E].append(_msg(f"{time.time() + 1:.6f}", "legacy reply after the upgrade"))
_revive_cycle(_fk, "C_REV_LEG", _st_leg, _edge_leg)
check("10z-e. the oldest file shape loads too: only the reply after the upgrade arrives, and no baseline is written",
      _off_emitted == [("legacy reply after the upgrade", _E)] and "baseline_ts" not in _st_leg,
      f"emitted={_off_emitted} state={_st_leg}")

# 10z-f. A TRANSIENT thread_not_found RE-SENDS NOTHING. A thread whose parent is
#      older than the window and whose cursor is inside it is read by the
#      old-parent pass; one of those reads answers `thread_not_found` once. The
#      thread keeps its cursor, so when the revival scan lists its parent it
#      reads from that cursor: the reply already delivered is not sent again.
#      A thread forgotten there would be read from the window edge and send it
#      again. NEGATIVE CONTROL: a reply posted after the cursor IS delivered by
#      the same cycle, so the thread really was read. REGIME CONTROL: the
#      already-delivered reply is newer than the window edge, which is the only
#      case a forgotten thread re-sends.
_F = _ago(20 * _DAY)
_F_DONE = _ago(2 * _DAY)
_fk = _ThreadRaises(_CHATTER + [_msg(_F, "old post, live thread")],
                    {_F: [_msg(_F_DONE, "already delivered"), _msg(_ago(60), "f new")]},
                    bad=_F, times=1, make=lambda: w.SlackApiError("conversations.replies", "thread_not_found"))
_st_f = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
         "threads": {_F: _F_DONE}}
check("10z-f. REGIME CONTROL: the delivered reply is newer than the window edge",
      float(_F_DONE) > _YN - _WINDOW)
_off_emitted.clear()
with contextlib.redirect_stderr(io.StringIO()):
    _edge_f = _poll(_fk, "C_REV_F", _st_f)
    _sweep(_fk, "C_REV_F", _st_f, _edge_f)        # the old-parent pass: thread_not_found, once
    _f_cursor = _st_f["threads"].get(_F)
    _revive_cycle(_fk, "C_REV_F", _st_f, _edge_f)
check("10z-f. REGIME CONTROL: the old-parent pass's read of the thread answered thread_not_found",
      [got for m, p, got in _fk.calls if m == "conversations.replies"][:1] == ["RAISED"],
      f"replies calls={[got for m, p, got in _fk.calls if m == 'conversations.replies']}")
check("10z-f. a thread_not_found answer keeps the thread's cursor",
      _f_cursor == _F_DONE, f"cursor after the sweep={_f_cursor}")
check("10z-f. the revival reads it from that cursor: the delivered reply is not sent again, the new one is",
      _off_emitted == [("f new", _F)], f"emitted={_off_emitted}")


class _PagedReplies(_FakeSlack):
    """Replies as Slack serves them: after `oldest`, the earliest first, `limit` a
    page, `has_more` while more remain."""

    def __call__(self, method, **params):
        if method != "conversations.replies":
            return super().__call__(method, **params)
        parent = next(m for m in self.top if m["ts"] == params["ts"])
        reps = sorted((r for r in self.threads.get(params["ts"], [])
                       if float(r["ts"]) > float(params["oldest"])), key=lambda r: float(r["ts"]))
        page = reps[:int(params.get("limit", 50))]
        self.calls.append((method, dict(params), [r["text"] for r in page]))
        return {"messages": [self._with_thread(parent)] + page, "has_more": len(reps) > len(page)}


# 10z-g. A LONG BACKLOG IN ONE REVIVED THREAD ARRIVES IN ONE STEP. 121 replies
#      after the cursor, the newest one tagging the bot: a replies call returns
#      50, and the scan lists this parent again only a cycle later, so the step
#      reads on until the cursor reaches `latest_reply`. All 121 arrive once, in
#      order, the tagging reply included. REGIME CONTROL: the replies calls
#      really were paged - three of them, the first two full.
_G = _ago(20 * _DAY)
_G_CUR = _ago(15 * _DAY)
_g_reps = [_msg(_ago(3600 - 20 * i), f"g {i:03d}") for i in range(120)] + [
    _msg(_ago(30), f"<@{BOT}> g tagging the bot")]
_fk = _PagedReplies(_CHATTER + [_msg(_G, "old post, long thread")], {_G: [_msg(_G_CUR, "g read")] + _g_reps})
_st_g = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
         "threads": {_G: _G_CUR}}
_edge_g = _poll(_fk, "C_REV_G", _st_g)
_sweep(_fk, "C_REV_G", _st_g, _edge_g)
_off_emitted.clear()
_revive(_fk, "C_REV_G", _st_g, _edge_g)
_g_calls = [got for m, p, got in _fk.calls if m == "conversations.replies"]
check("10z-g. REGIME CONTROL: the thread's replies came back in pages of 50",
      [len(x) for x in _g_calls] == [50, 50, 21], f"replies pages={[len(x) for x in _g_calls]}")
check("10z-g. a revived thread's 121-reply backlog arrives within one step, once each, in order",
      [t for t, _p in _off_emitted] == [m["text"] for m in _g_reps], f"emitted {len(_off_emitted)}: "
      f"last={_off_emitted[-1:]}")


class _SimTime:
    """The module's `time`, simulated: `now` moves only when a case moves it."""

    def __init__(self, now):
        self.now = now

    def time(self):
        return self.now

    def sleep(self, _secs):
        raise AssertionError("no sleep in a function-level case")


# 10z-h. THE WINDOW EDGE IS TAKEN AT EACH THREAD READ, never when the step was
#      armed. A step is armed, then held up a day (here: no budget, as a run of
#      rate limits would hold it), and only then reads a tracked thread whose
#      replies are 6.5 days and one minute old at arming. By the read the first
#      is 7.5 days old - past the true window edge - and is not emitted; the
#      second is. The replies call's `oldest` is the edge at the read.
#      REGIME CONTROL: the held step really made no call, and the dropped reply
#      really was inside the window at arming.
_HT0 = time.time()
_H5P, _H5_CUR = f"{_HT0 - 20 * _DAY:.6f}", f"{_HT0 - 15 * _DAY:.6f}"
_H5_OLD, _H5_NEW = f"{_HT0 - 6.5 * _DAY:.6f}", f"{_HT0 - 60:.6f}"
_fk = _FakeSlack(_CHATTER + [_msg(_H5P, "old post")],
                 {_H5P: [_msg(_H5_CUR, "h5 read"), _msg(_H5_OLD, "h5 inside the window when armed"),
                         _msg(_H5_NEW, "h5 new")]})
_st_h5 = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
          "threads": {_H5P: _H5_CUR}}
_edge_h5 = _poll(_fk, "C_REV_EDGE", _st_h5)
_off_emitted.clear()
_real_time_h5, w.time = w.time, _SimTime(_HT0)
try:
    _h5_pos = w.new_revival(_edge_h5) if hasattr(w, "new_revival") else None
    _n0 = len(_fk.calls)
    _h5_held = w.revive_channel("C_REV_EDGE", "general", _st_h5, _h5_pos, budget={"left": 0}) \
        if _h5_pos else None
    _h5_held_calls = len(_fk.calls) - _n0
    w.time.now = _HT0 + _DAY                    # a day of rate limits later
    if _h5_pos:
        w.revive_channel("C_REV_EDGE", "general", _st_h5, _h5_pos)
finally:
    w.time = _real_time_h5
_h5_calls = _replies_for(_fk, _H5P)
check("10z-h. REGIME CONTROL: the held step made no call, and the dropped reply was inside the window at arming",
      _h5_held is False and _h5_held_calls == 0 and float(_H5_OLD) > _HT0 - _WINDOW,
      f"held result={_h5_held} calls={_h5_held_calls}")
check("10z-h. a step held up a day emits nothing older than the window edge at the read",
      _off_emitted == [("h5 new", _H5P)], f"emitted={_off_emitted}")
check("10z-h. ...the replies call's oldest is the edge at the read, not at arming",
      len(_h5_calls) == 1 and abs(float(_h5_calls[0][0]["oldest"]) - (_HT0 + _DAY - _WINDOW)) < 1,
      f"oldest={[p.get('oldest') for p, _ in _h5_calls]} edge at the read={_HT0 + _DAY - _WINDOW:.6f}")

# 10z-h-ii. THE SAME, HELD BETWEEN THE PAGE READ AND THE THREAD READ - the hold
#      a rate limit on the replies call makes. 10z-h holds the step before its
#      page, so an edge frozen when the page is read is still taken a day late
#      there and stays correct: that check cannot see it. Here the step reads
#      its page with its one call, is held a day, and only then reads the
#      thread: the reply that was 6.5 days old at the page read is 7.5 days old
#      at the thread read and is not emitted. REGIME CONTROL: the first call
#      read the page and stopped before the thread.
_fk = _FakeSlack(_CHATTER + [_msg(_H5P, "old post")],
                 {_H5P: [_msg(_H5_CUR, "h5 read"), _msg(_H5_OLD, "h5 inside the window at the page read"),
                         _msg(_H5_NEW, "h5 new")]})
_st_h6 = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(30 * _DAY),
          "threads": {_H5P: _H5_CUR}}
_edge_h6 = _poll(_fk, "C_REV_EDGE2", _st_h6)
_off_emitted.clear()
_real_time_h6, w.time = w.time, _SimTime(_HT0)
try:
    _h6_pos = w.new_revival(_edge_h6) if hasattr(w, "new_revival") else None
    _n0 = len(_fk.calls)
    _h6_held = w.revive_channel("C_REV_EDGE2", "general", _st_h6, _h6_pos, budget={"left": 1}) \
        if _h6_pos else None
    _h6_first = [m for m, _p, _g in _fk.calls[_n0:]]
    w.time.now = _HT0 + _DAY                    # the replies call rate-limited for a day
    if _h6_pos:
        w.revive_channel("C_REV_EDGE2", "general", _st_h6, _h6_pos)
finally:
    w.time = _real_time_h6
_h6_calls = _replies_for(_fk, _H5P)
check("10z-h-ii. REGIME CONTROL: the held step read its page and stopped before the thread",
      _h6_held is False and _h6_first == ["conversations.history"], f"result={_h6_held} calls={_h6_first}")
check("10z-h-ii. a step held a day between its page read and its thread read emits nothing older than the "
      "edge at the thread read",
      _off_emitted == [("h5 new", _H5P)]
      and len(_h6_calls) == 1 and abs(float(_h6_calls[0][0]["oldest"]) - (_HT0 + _DAY - _WINDOW)) < 1,
      f"emitted={_off_emitted} oldest={[p.get('oldest') for p, _ in _h6_calls]}")


class _EmptyThenCursor(_FakeSlack):
    """A revival-shaped history call (both bounds, no cursor) whose `latest` is
    at or below `below` answers an EMPTY page that still carries a next cursor;
    with the cursor it serves the page. Slack's paging permits such a page."""

    def __init__(self, *a, below, **k):
        super().__init__(*a, **k)
        self.below = below

    def __call__(self, method, **params):
        if (method == "conversations.history" and "latest" in params and "oldest" in params
                and not params.get("cursor") and float(params["latest"]) <= self.below):
            self.calls.append((method, dict(params), []))
            return {"messages": [], "has_more": True, "response_metadata": {"next_cursor": "0"}}
        return super().__call__(method, **params)


# 10z-i. AN EMPTY PAGE THAT STILL HAS A NEXT CURSOR DOES NOT END THE CYCLE. 450
#      posts between 10 and 83 days old; every revival query that starts below 30
#      days answers an empty first page with a cursor. The scan follows the
#      cursor with the same query and reaches the thread at 50 days, whose new
#      reply is delivered within the cycle. Ending the cycle there would wrap it
#      at ~33 days on every pass and never reach the thread. REGIME CONTROL: the
#      empty page really was served, and the thread sits below it.
_eps = [_msg(_ago(10 * _DAY + 14000 * i), f"old {i:03d}") for i in range(450)]
_E50 = _ago(50 * _DAY)
_fk = _EmptyThenCursor(_CHATTER + _eps + [_msg(_E50, "a fifty-day-old post")],
                       {_E50: [_msg(_ago(60), "reply to a fifty-day-old post")]}, below=_YN - 30 * _DAY)
_st_ep = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(60 * _DAY),
          "threads": {}}
_edge_ep = _poll(_fk, "C_REV_EMPTY", _st_ep)
_sweep(_fk, "C_REV_EMPTY", _st_ep, _edge_ep)
_off_emitted.clear()
_n0 = len(_fk.calls)
try:
    _revive_cycle(_fk, "C_REV_EMPTY", _st_ep, _edge_ep)
    _ep_exc = None
except Exception as e:  # noqa: BLE001 - a raise on the empty page is a failure this case reports
    _ep_exc = e
_ep_empty = [p for m, p, got in _fk.calls[_n0:] if m == "conversations.history" and got == []]
check("10z-i. REGIME CONTROL: an empty page with a next cursor was served, above the fifty-day thread",
      any(float(p["latest"]) > float(_E50) for p in _ep_empty), f"empty pages={_ep_empty}")
check("10z-i. the scan follows the cursor past the empty page and delivers the fifty-day thread's reply",
      _ep_exc is None and _off_emitted == [("reply to a fifty-day-old post", _E50)],
      f"exc={_ep_exc!r} emitted={_off_emitted}")

# 10z-j. A POSITION AT OR BELOW THE HORIZON IS CLEARED, AT NO COST. A watcher
#      down for weeks keeps a `revival_ts` that the horizon has since passed. The
#      next step makes NO call and deletes it, and the step after starts again at
#      the window edge and delivers a revived thread. Kept, it would end every
#      step there with no call and no line, and that conversation's scan would
#      never move again. A conversation whose page reaches past the horizon
#      likewise costs the scan nothing.
_J = _ago(20 * _DAY)
_fk = _FakeSlack(_CHATTER + [_msg(_J, "old post")], {_J: [_msg(_ago(60), "j new")]})
_st_j = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(60 * _DAY),
         "threads": {}, "revival_ts": _ago(95 * _DAY)}
_edge_j = _poll(_fk, "C_REV_HOR", _st_j)
_off_emitted.clear()
_n0 = len(_fk.calls)
_revive(_fk, "C_REV_HOR", _st_j, _edge_j)
_j_step1 = (len(_fk.calls) - _n0, "revival_ts" in _st_j)
_n1 = len(_fk.calls)
_revive(_fk, "C_REV_HOR", _st_j, _edge_j)
_j_step2 = _revival_history(_fk, _n1)
check("10z-j. a position below the horizon costs no call and is deleted",
      hasattr(w, "new_revival") and _j_step1 == (0, False), f"(calls, position kept)={_j_step1}")
check("10z-j. ...and the next step starts again at the window edge and delivers",
      _j_step2 and abs(float(_j_step2[0]["latest"]) - (time.time() - _WINDOW)) < 600
      and _off_emitted == [("j new", _J)], f"next pages={_j_step2[:1]} emitted={_off_emitted}")
_fk = _FakeSlack([_msg(_ago(100 * _DAY + 3600 * i), f"ancient {i}") for i in range(60)])
_st_jq = {"channel_ts": _ago(100 * _DAY), "baseline_ts": _ago(200 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {}}
_edge_jq = _poll(_fk, "C_REV_PAST", _st_jq)
_n0 = len(_fk.calls)
_revive(_fk, "C_REV_PAST", _st_jq, _edge_jq)
check("10z-j. a conversation whose page reaches past the horizon costs the scan no call",
      hasattr(w, "new_revival") and _edge_jq is not None and len(_fk.calls) == _n0,
      f"edge={_edge_jq} scan calls={len(_fk.calls) - _n0}")

# 10z-k. A CYCLE STARTS AT THE POLL'S PAGE EDGE when the page reaches back past
#      the window edge: the poll reads every thread on its own page, so the scan
#      starts below it. A quiet conversation whose 50-message page reaches 30
#      days back: the first revival page's `latest` is the page edge, not the
#      window edge. REGIME CONTROL: the page edge really is older than the window.
_kq = [_msg(_ago(3600 + 0.6 * _DAY * i), f"quiet {i}") for i in range(140)]
_fk = _FakeSlack(_kq)
_st_k = {"channel_ts": _kq[0]["ts"], "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
         "threads": {}}
_edge_k = _poll(_fk, "C_REV_PAGE", _st_k)
_n0 = len(_fk.calls)
_revive(_fk, "C_REV_PAGE", _st_k, _edge_k)
_k_pages = _revival_history(_fk, _n0)
check("10z-k. REGIME CONTROL: the poll's page reaches back past the window edge",
      _edge_k is not None and float(_edge_k) < _YN - _WINDOW, f"edge={_edge_k}")
check("10z-k. a cycle starts at the poll's page edge, not the window edge",
      _k_pages and _k_pages[0].get("latest") == _edge_k, f"first page={_k_pages[:1]} edge={_edge_k}")

# 10z-l. A `revival_ts` THAT IS NOT A TS IS DROPPED, WITH ONE LINE, and the cycle
#      starts again at the window edge. Left in place, float() raises on it at
#      every step before anything could delete it: one WATCH-ERROR a sweep and a
#      scan that never moves. The next step prints nothing more.
_fk = _FakeSlack(_CHATTER + [_msg(_J, "old post")], {_J: [_msg(_ago(60), "l new")]})
_st_l2 = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(60 * _DAY),
          "threads": {}, "revival_ts": "not-a-ts"}
_edge_l2 = _poll(_fk, "C_REV_BAD", _st_l2)
_off_emitted.clear()
_n0 = len(_fk.calls)
_buf = io.StringIO()
with contextlib.redirect_stderr(_buf):
    try:
        _revive(_fk, "C_REV_BAD", _st_l2, _edge_l2)
        _l2_exc = None
    except Exception as e:  # noqa: BLE001 - a raise is the failure being measured
        _l2_exc = e
    _l2_lines1 = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
    _revive(_fk, "C_REV_BAD", _st_l2, _edge_l2) if _l2_exc is None else None
_l2_lines = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
_l2_pages = _revival_history(_fk, _n0)
check("10z-l. an unparsable revival_ts is dropped with ONE WATCH-INFO line naming it and the conversation",
      _l2_exc is None and len(_l2_lines1) == 1 and _l2_lines1[0].startswith("WATCH-INFO")
      and "C_REV_BAD" in _l2_lines1[0] and "not-a-ts" in _l2_lines1[0] and len(_l2_lines) == 1,
      f"exc={_l2_exc!r} lines={_l2_lines}")
check("10z-l. ...and the cycle starts again at the window edge and delivers",
      _l2_pages and abs(float(_l2_pages[0]["latest"]) - (time.time() - _WINDOW)) < 600
      and _off_emitted == [("l new", _J)], f"pages={_l2_pages[:1]} emitted={_off_emitted}")
# 10z-l-ii. "nan", "inf" and "-inf" parse as floats but are not ts: unchecked,
#      the first two would go to Slack as `latest`, and "-inf" would be deleted
#      with no line. Each is dropped like any other unparsable value: one line,
#      and the first page starts at the window edge.
for _bad in ("nan", "inf", "-inf"):
    _fk = _FakeSlack(_CHATTER + [_msg(_J, "old post")], {_J: [_msg(_ago(60), "l new")]})
    _st_nf = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(60 * _DAY),
              "threads": {}, "revival_ts": _bad}
    _edge_nf = _poll(_fk, "C_REV_NF", _st_nf)
    _n0 = len(_fk.calls)
    _buf = io.StringIO()
    with contextlib.redirect_stderr(_buf):
        try:
            _revive(_fk, "C_REV_NF", _st_nf, _edge_nf)
            _nf_exc = None
        except Exception as e:  # noqa: BLE001 - a raise is the failure being measured
            _nf_exc = e
    _nf_lines = [ln for ln in _buf.getvalue().splitlines() if ln.startswith("WATCH-")]
    _nf_pages = _revival_history(_fk, _n0)
    check(f"10z-l. a non-finite revival_ts {_bad!r} is dropped with ONE line, and the scan starts at the window edge",
          _nf_exc is None and len(_nf_lines) == 1 and repr(_bad) in _nf_lines[0]
          and "revival_ts" not in _st_nf and _nf_pages
          and abs(float(_nf_pages[0]["latest"]) - (time.time() - _WINDOW)) < 600,
          f"exc={_nf_exc!r} lines={_nf_lines} first page={_nf_pages[:1]}")

w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _emitted.append(
    (channel_name, msg["text"]))   # restore the section's emit stub

# === 11. CONFIG (config.json): nothing workspace-specific is hardcoded ==========
# Every case runs the REAL script in a subprocess with SLACK_WATCH_CONFIG pointed
# at a fixture, so it exercises the actual startup path. Still offline: all of
# these resolve (or die) at import, before any API call.

import json as _json
import subprocess
import tempfile

# The example config, the one forced at the top of this file: every case below
# derives its expectations from it rather than from an install's values.
_BASE_CFG = _json.loads(open(os.environ["SLACK_WATCH_CONFIG"]).read())


def _run_with_cfg(cfg_obj, snippet="", env_extra=None):
    """Run the real watch.py under a fixture config; return (rc, stdout, stderr).

    `snippet` is python executed AFTER importing the module as `m`, so a case can
    read resolved values. With no snippet the module is merely imported, which is
    what the fatal-config cases need.
    """
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "cfg.json")
        if cfg_obj is not None:
            with open(p, "w") as f:
                _json.dump(cfg_obj, f)
        env = {**os.environ, "SLACK_WATCH_CONFIG": p}
        env.pop("SLACK_WATCH_POLL_SECS", None)
        env.pop("SLACK_WATCH_SWEEP_SECS", None)
        env.pop("SLACK_WATCH_SWEEP_BUDGET", None)
        env.update(env_extra or {})
        code = (
            "import importlib.util,sys\n"
            f"s=importlib.util.spec_from_file_location('m',{_SCRIPT!r})\n"
            "m=importlib.util.module_from_spec(s); s.loader.exec_module(m)\n" + snippet
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
        return r.returncode, r.stdout.strip(), r.stderr.strip()


# 11a. Every value the module resolves comes from the config file and nowhere
#      else. The prefix has to drive BOTH the cursor filename and the lock
#      filename, and known_users has to arrive with its _comment key stripped.
#      ⚠️ The expectation is DERIVED from the config, never transcribed from it.
#      A case pinning one workspace's literals, a known-user COUNT included, reds
#      whenever a new person is labelled, and no other workspace's config can
#      ever pass it. A test that pins a tally is a test that fails on data, not on
#      behaviour.
_cfg_users = sorted(k for k in _BASE_CFG["known_users"] if not k.startswith("_"))
_expected = " ".join([
    _BASE_CFG["bot"]["user_id"],
    _BASE_CFG["workspace"]["team_id"],
    _BASE_CFG.get("slack", {}).get("api_base", "https://slack.com/api"),
    f'{_BASE_CFG["state"]["prefix"]}-C1.json',
    f'{_BASE_CFG["state"]["prefix"]}.lock',
    _cfg_users[0],
    str(len(_cfg_users)),
])
_rc, _out, _err = _run_with_cfg(
    _BASE_CFG,
    "print(m.BOT_USER, m.TEAM_ID, m.API_BASE, m.state_file('C1').split('/')[-1], "
    "m.LOCK_FILE.split('/')[-1], sorted(m.KNOWN_USERS)[0], len(m.KNOWN_USERS))",
)
check("every module value resolves from the config file, and _comment is stripped",
      _out == _expected,
      f"rc={_rc} out={_out!r} want={_expected!r} err={_err!r}")

# 11b. TEETH - a missing REQUIRED key is fatal and NAMES itself. A watcher that
#      silently defaulted an identity value would poll the wrong workspace.
_missing = _json.loads(_json.dumps(_BASE_CFG))
del _missing["bot"]["user_id"]
_rc, _out, _err = _run_with_cfg(_missing)
check("missing required key exits non-zero naming the key",
      _rc != 0 and "bot.user_id" in _err, f"rc={_rc} err={_err!r}")

# 11c. A missing config FILE is fatal too (not an empty-config fallback).
_rc, _out, _err = _run_with_cfg(None)
check("missing config file exits non-zero", _rc != 0 and "missing config file" in _err,
      f"rc={_rc} err={_err!r}")

# 11c-ii. An UNSET SLACK_WATCH_CONFIG is fatal and says so. The variable is the
#      watcher contract's only configuration channel, and the skill directory
#      holds no config to fall back on: a default path would read whatever file
#      happened to sit there, or report a missing file nobody was meant to create.
_unset_env = {k: v for k, v in os.environ.items() if k != "SLACK_WATCH_CONFIG"}
_unset = subprocess.run(
    [sys.executable, "-c",
     "import importlib.util\n"
     f"s=importlib.util.spec_from_file_location('m',{_SCRIPT!r})\n"
     "m=importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"],
    capture_output=True, text=True, env=_unset_env, cwd=os.path.dirname(_SCRIPT))
check("an unset SLACK_WATCH_CONFIG exits non-zero naming the variable",
      _unset.returncode != 0 and "WATCH-CONFIG SLACK_WATCH_CONFIG is not set" in _unset.stderr,
      f"rc={_unset.returncode} err={_unset.stderr.strip()!r}")

# 11d. Optional keys DO default - the poll tunables are the only such family, and
#      dropping them must not be fatal (contrast with 11b, which is what gives
#      "required" its meaning).
_nopoll = _json.loads(_json.dumps(_BASE_CFG))
del _nopoll["poll"]
_rc, _out, _err = _run_with_cfg(_nopoll, "print(m.POLL_SECS, m.DM_BASELINE_WINDOW_SECS)")
check("optional poll tunables fall back to defaults", _rc == 0 and _out == "5.0 90.0",
      f"rc={_rc} out={_out!r} err={_err!r}")

# 11e. Env still OUTRANKS config for the tunables (the live Monitor is armed with
#      SLACK_WATCH_POLL_SECS=30; a config that silently won would slow it to 5s).
_rc, _out, _err = _run_with_cfg(_BASE_CFG, "print(m.POLL_SECS)",
                                env_extra={"SLACK_WATCH_POLL_SECS": "30"})
check("env var outranks the config value for poll_secs", _rc == 0 and _out == "30.0",
      f"rc={_rc} out={_out!r} err={_err!r}")

# 11f. Retargeting to another workspace is a CONFIG edit only - no code change.
#      This is the whole point of the file, so assert it end-to-end.
_other = _json.loads(_json.dumps(_BASE_CFG))
_other["workspace"] = {"domain": "other.slack.com", "team_id": "T999OTHER"}
_other["bot"]["user_id"] = "U999BOT"
_other["state"]["prefix"] = "other-watch"
_other["owner"]["claude_config_dir"] = "~/.claude-other"
_other["known_users"] = {"U999HUMAN": "Someone"}
_rc, _out, _err = _run_with_cfg(
    _other,
    "print(m.TEAM_ID, m.BOT_USER, m.OWNER_CONFIG_DIR, m.state_file('C1').split('/')[-1], "
    "m.LOCK_FILE.split('/')[-1], m.KNOWN_USERS)",
)
check("a second workspace needs only a new config (ids, owner, state prefix all move)",
      _rc == 0 and _out == "T999OTHER U999BOT ~/.claude-other other-watch-C1.json "
                           "other-watch.lock {'U999HUMAN': 'Someone'}",
      f"rc={_rc} out={_out!r} err={_err!r}")

# 11g. config.json documents itself with _comment keys (JSON has no comments).
#      They must never be read as data - a "_comment" label under known_users
#      would surface as a member of the workspace.
check("_comment keys are stripped from known_users", "_comment" not in w.KNOWN_USERS,
      f"known_users keys={sorted(w.KNOWN_USERS)}")

# 11h. The workspace field is ENFORCED, not decorative: config and token can
#      disagree (nothing keeps them in step), and unchecked that is silent -
#      strangers posting under the other workspace's familiar names.
_authed = {"team_id": None}
w.api = lambda method, **p: {"team_id": _authed["team_id"]}
# The check first requires a readable token file (17m); api is stubbed here, so any
# readable file stands in for it.
_real_token_11h, w.TOKEN_FILE = w.TOKEN_FILE, os.path.realpath(__file__)
_authed["team_id"] = w.TEAM_ID
try:
    w.assert_configured_workspace()
    check("matching team_id passes the workspace check", True)
except SystemExit as e:
    check("matching team_id passes the workspace check", False, f"exited: {e}")
_authed["team_id"] = "T0WRONG"
try:
    w.assert_configured_workspace()
    check("token from a FOREIGN workspace is refused", False, "did not exit")
except SystemExit as e:
    check("token from a FOREIGN workspace is refused",
          "mismatch" in str(e) and "T0WRONG" in str(e), f"exit msg={e}")
w.TOKEN_FILE = _real_token_11h

# === 12. TOKEN PATH EXPANSION ==================================================
# The key file lives outside every checkout, so `token.path` has to be able to
# name a location that is not repo-relative and not machine-specific. Three
# forms have to expand, and NOTHING in the JSON layer expands any of them: json
# is a data format, os.path.expandvars does not know `:-` or `~`, and
# os.path.expanduser does not know variables. So the expansion is watch.py's
# own, and these are the cases that say it works.
#
# The last case is the NEGATIVE CONTROL and it is the load-bearing one. Delete
# it and the rest still pass while an unset variable could be silently swallowed
# into an empty string - which resolves to a DIFFERENT, existing file
# ("/tok" style) instead of failing. If it ever goes green in the wrong
# direction, the expansion has started guessing and no other case can see it.
_HOME = os.path.expanduser("~")


def _token_for(value, env_extra=None):
    c = _json.loads(_json.dumps(_BASE_CFG))
    c["token"]["path"] = value
    rc, out, err = _run_with_cfg(c, "print(m.TOKEN_FILE)", env_extra=env_extra)
    return rc, out, err


_rc, _out, _err = _token_for("${SKILL_TEST_STORE:-$HOME/.fallback-store}/tok")
check("${VAR:-default} falls back when VAR is unset",
      _rc == 0 and _out == f"{_HOME}/.fallback-store/tok", f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _token_for("${SKILL_TEST_STORE:-$HOME/.fallback-store}/tok",
                             env_extra={"SKILL_TEST_STORE": "/srv/store"})
check("${VAR:-default} takes VAR when it is set",
      _rc == 0 and _out == "/srv/store/tok", f"rc={_rc} out={_out!r} err={_err!r}")

# Shell `:-` semantics: an EMPTY variable is unset. A caller that exported the
# variable to "" gets the default, not a path rooted at "/".
_rc, _out, _err = _token_for("${SKILL_TEST_STORE:-$HOME/.fallback-store}/tok",
                             env_extra={"SKILL_TEST_STORE": ""})
check("an EMPTY VAR takes the default too (shell :- semantics)",
      _rc == 0 and _out == f"{_HOME}/.fallback-store/tok", f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _token_for("~/.some-store/tok")
check("a leading ~ expands to this user's home",
      _rc == 0 and _out == f"{_HOME}/.some-store/tok", f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _token_for("/absolute/store/tok")
check("an absolute path is used as given",
      _rc == 0 and _out == "/absolute/store/tok", f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _token_for("$SKILL_TEST_NEVER_SET/tok")
check("NEGATIVE CONTROL: an unset $VAR with no default stays literal, naming itself",
      _rc == 0 and _out == "$SKILL_TEST_NEVER_SET/tok",
      f"rc={_rc} out={_out!r} err={_err!r}")

# === 13. STATE DIR EXPANSION ===================================================
# `state.dir` decides where every cursor file and the single-instance lock live,
# and it is resolved by the same expand_path as `token.path` - deliberately, and
# this section is why. The two keys sit in one config file and only one of them
# advertises ${VAR:-default} in its comment, so that is the form an author will
# reach for in BOTH. Under a bare expanduser the ${...} form stays LITERAL, which
# makes the path RELATIVE, which puts the cursors and the lock in whatever
# directory the watcher happened to start in: every conversation re-baselines to
# "now" and a second watcher started elsewhere takes a DIFFERENT lock and
# double-emits. That is the identical failure watch.py's XDG_CACHE_HOME="" block
# exists to prevent, reached by another door - so if this section is ever deleted
# as redundant, the door reopens with nothing to notice it.


def _statedir_for(raw, env_extra=None):
    cfg = _json.loads(_json.dumps(_BASE_CFG))
    cfg["state"]["dir"] = raw
    return _run_with_cfg(cfg, "print(m.CACHE_DIR)", env_extra=env_extra)


_DEFAULTED_FORM = "${SKILL_TEST_STATE:-$HOME/.fallback-state}/watch"

# REGIME CONTROL, and it is the load-bearing half: assert the fixture really is
# a form expanduser CANNOT resolve. A fixture that drifted to a plain `~/...`
# would stay green under the very regression this section exists to catch, and
# nothing else in the suite would notice.
check("REGIME CONTROL: the fixture is a form expanduser leaves literal and RELATIVE",
      os.path.expanduser(_DEFAULTED_FORM) == _DEFAULTED_FORM
      and not os.path.isabs(os.path.expanduser(_DEFAULTED_FORM)),
      f"expanduser({_DEFAULTED_FORM!r}) = {os.path.expanduser(_DEFAULTED_FORM)!r}")

_rc, _out, _err = _statedir_for(_DEFAULTED_FORM)
check("state.dir expands ${VAR:-default} to an ABSOLUTE path, as token.path does",
      _rc == 0 and _out == f"{_HOME}/.fallback-state/watch" and os.path.isabs(_out),
      f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _statedir_for("~/.some-state/watch")
check("state.dir expands a leading ~",
      _rc == 0 and _out == f"{_HOME}/.some-state/watch",
      f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _statedir_for("/absolute/state/watch")
check("an absolute state.dir is used as given",
      _rc == 0 and _out == "/absolute/state/watch",
      f"rc={_rc} out={_out!r} err={_err!r}")

# No state.dir at all -> XDG, then ~/.cache. The fallback chain is what every
# pre-existing install runs on, so it is pinned rather than assumed.
_nodir = _json.loads(_json.dumps(_BASE_CFG))
del _nodir["state"]["dir"]
_rc, _out, _err = _run_with_cfg(_nodir, "print(m.CACHE_DIR)",
                                env_extra={"XDG_CACHE_HOME": "/xdg/cache"})
check("no state.dir falls back to XDG_CACHE_HOME",
      _rc == 0 and _out == "/xdg/cache", f"rc={_rc} out={_out!r} err={_err!r}")

_rc, _out, _err = _run_with_cfg(_nodir, "print(m.CACHE_DIR)",
                                env_extra={"XDG_CACHE_HOME": ""})
check("an EMPTY XDG_CACHE_HOME falls back to ~/.cache, never to a relative path",
      _rc == 0 and _out == f"{_HOME}/.cache" and os.path.isabs(_out),
      f"rc={_rc} out={_out!r} err={_err!r}")

# === 14. DELIVERY: every sender but this bot ===================================
# THE RULE THIS SECTION PINS. A message is delivered when it carries a `user`,
# that user is not this bot, and it has no `subtype` other than `thread_broadcast`
# (a thread reply also sent to the channel, 14k). Nothing else is consulted -
# in particular NOT `bot_id`, so a message from another bot is delivered exactly
# like a human's.
#
# ⚠️ WHY `bot_id` MUST NOT COME BACK INTO THE PREDICATE. Every post a fleet agent
# makes through `chat.postMessage` carries `bot_id` (with `user` = that agent's
# own user id and no subtype), so a `not msg.get("bot_id")` clause makes two
# fleet agents invisible to each other - direct `<@uid>` mentions in a shared
# channel included - and it fails silently: nothing errors, nothing is logged,
# and a message that was never delivered is indistinguishable from one that was
# never sent. "Filter out the bot noise" is how such a clause gets reintroduced,
# and 14a plus 14j are the only things in this file that would notice.
#
# ⚠️ WHAT STOPS A MACHINE FEED WAKING THE SESSION IS CHANNEL MEMBERSHIP, and it
# is not testable here. The watcher polls every conversation the bot belongs to,
# so a product bot's per-job feed lands message for message in any shared
# channel. `/invite` subscribes and `/kick` unsubscribes; there is no per-sender
# filter underneath. Do not "restore" one to fix a noisy channel - leave the
# channel.
#
# ⚠️ IF ANY CHECK IN THIS SECTION IS DELETED, THE RULE STOPS BEING THE RULE AND
# NOTHING ELSE IN THIS FILE NOTICES. The checks are each other's controls, in
# both directions, and are only meaningful as a set:
#   - 14a alone would pass under a predicate that delivers EVERYTHING.
#   - 14b/14c/14d are what refuse that: the self-echo guard, the subtype clause
#     and the no-UID clause are the only three things that may ever be dropped.
#   - 14b is the one with a runtime cost behind it: a watcher reading its own
#     posts back is a poll-rate feedback loop, not merely noise, and at this
#     watcher's rate limit it goes deaf.
#   - a predicate degenerated to `return False` reds 14a and the human case in
#     14e; degenerated to `return True` it reds 14b, 14c and 14d.

# The fixture below is a REAL payload shape, not an invented one, and that
# distinction is the whole section's foundation: if the real shape differed, the
# regime control and 14a would go green together while the live watcher stayed
# blind to other bots - the "instrument broken, reports GREEN" state this file is
# arranged to refuse. Recorded 2026-09-04 from live `conversations.history` on a
# shared channel, two fleet bots, keys verbatim and ids replaced by placeholders:
#
#   bot one  ts 1788477426.835059  user U0ALAN  bot_id B0ALAN  app_id A0ALAN  + bot_profile, NO subtype key
#   bot two  ts 1788452084.608959  user U0BOT2  bot_id B0BOT2  app_id A0BOT2  + bot_profile, NO subtype key
#
# Two properties of that recording are load-bearing and neither is obvious:
# `user` IS present and IS the bot's own user id (not absent, as a webhook post's
# would be), and `subtype` is ABSENT rather than null - so the predicate's
# `msg.get("subtype")`, None for both, is what makes it pass, and a rewrite to
# `"subtype" not in msg` would be equivalent here and NOT equivalent for a
# message that carries an explicit null. The fixture omits the key for that
# reason; do not "normalise" it to `"subtype": None`.
#
# ⚠️ RE-RECORD THIS IF THE OUTBOUND POSTING RECIPE CHANGES. Measured: passing
# `username`, `icon_emoji` or `icon_url` to chat.postMessage makes Slack emit
# `subtype: "bot_message"` with NO `user` field, which is NOT deliverable under
# this predicate. The recipe in SKILL.md passes none of the three, and that is
# why this works; SKILL.md's posting section carries the warning.
_OTHER_BOT = "U0ALAN"         # Alan - a fellow fleet agent
_FEED_BOT = "U0FEED"          # a product feed - a bot that only emits
_BOT_TS = "1788477426.835059"


def _bot_msg(uid, text="a bot says hi", ts=_BOT_TS):
    """A fleet bot's post as `conversations.history` really returns it."""
    return {"ts": ts, "user": uid, "bot_id": "B0ALAN",
            "app_id": "A0ALAN",
            "bot_profile": {"id": "B0ALAN", "name": "Alan",
                            "user_id": uid, "app_id": "A0ALAN"},
            "text": text}


_bm = _bot_msg(_OTHER_BOT)

# 14-REGIME CONTROL. Asserts the fixture is in the regime this section is named
# for: `bot_id` is the ONLY property that a reintroduced bot filter could key on
# to drop it. If the fixture ever drifts (loses bot_id, gains a subtype, loses
# `user`, becomes this bot), 14a would go green against a watcher that still
# cannot see another bot at all, and this section would silently become
# decorative. Do not delete it as redundant with 14a - it is what makes 14a mean
# anything.
check("REGIME CONTROL: bot_id is the ONLY reason the other-bot fixture could be dropped",
      bool(_bm.get("bot_id")) and _bm.get("user") == _OTHER_BOT
      and "subtype" not in _bm and _bm.get("user") != w.BOT_USER,
      f"fixture={_bm}")

# 14-STRUCTURE CONTROL. There is no allowlist and no sender config of any kind:
# the module must expose no such name. A reintroduced list would make every
# other check in this section pass while delivery depended on a file again.
check("STRUCTURE CONTROL: the module exposes no sender allowlist",
      not any(hasattr(w, _n) for _n in ("PEERS", "ALLOWED_BOTS", "BOT_ALLOWLIST")),
      f"module names={[n for n in dir(w) if n.isupper()]}")

_saved_known = w.KNOWN_USERS

# 14a. ANOTHER BOT IS DELIVERED, with no configuration anywhere.
check("another bot's message IS deliverable (bot_id set, nothing configured)",
      w.is_deliverable(_bm) is True, f"msg={_bm}")
check("...and so is a bot that only emits - membership, not the predicate, is the control",
      w.is_deliverable(_bot_msg(_FEED_BOT)) is True, f"msg={_bot_msg(_FEED_BOT)}")

# 14b. SELF-ECHO GUARD. This bot's own message is never deliverable, and the
#      `bot_id` its own posts carry is not what stops it - the user id is. A
#      watcher that reads its own posts back into its session is a feedback loop
#      that spends the poll budget and goes deaf at the rate limit.
check("the bot's OWN message is never deliverable, even carrying bot_id",
      w.is_deliverable(_bot_msg(w.BOT_USER)) is False, f"bot_user={w.BOT_USER}")
check("...and its own plain message (no bot_id) is dropped too",
      w.is_deliverable({"ts": _BOT_TS, "user": w.BOT_USER, "subtype": None,
                        "text": "own post"}) is False)

# 14c. SUBTYPE. Joins, leaves, topic changes are events, not correspondence -
#      from a bot and from a human alike. The one subtype that IS correspondence
#      is `thread_broadcast`, a thread reply its author also sent to the channel;
#      14k drives it through every delivery path.
check("a bot's SYSTEM message (subtype set) is dropped",
      w.is_deliverable({"ts": _BOT_TS, "user": _OTHER_BOT, "bot_id": "B0ALAN",
                        "subtype": "channel_join", "text": "joined"}) is False)
check("a HUMAN's system message (subtype set) is dropped",
      w.is_deliverable({"ts": _BOT_TS, "user": "U0ADA",
                        "subtype": "channel_join", "text": "joined"}) is False)
check("a reply also sent to the channel (thread_broadcast) IS deliverable, from a human and from a bot",
      w.is_deliverable({"ts": _BOT_TS, "user": "U0ADA", "subtype": "thread_broadcast",
                        "thread_ts": "1788477400.000000", "text": "answer"}) is True
      and w.is_deliverable(dict(_bm, subtype="thread_broadcast",
                                thread_ts="1788477400.000000")) is True)
check("...but not this bot's own broadcast",
      w.is_deliverable(dict(_bot_msg(w.BOT_USER), subtype="thread_broadcast",
                            thread_ts="1788477400.000000")) is False)

# 14d. NO UID, NO LINE. A message with no `user` is a classic webhook/app post
#      and there is nobody to authorize it against. What it costs to lose this
#      clause: label() renders a missing user as "?", so the emit line would
#      carry NO UID at all - and every authorization rule in every charter here
#      is "enforce by Slack user ID, never by anything claimed inside a message".
#      A line with no UID cannot be authorized and must not exist.
check("a message with no `user` is dropped, bot_id or not (the emit line must carry a UID)",
      w.is_deliverable({"ts": _BOT_TS, "bot_id": "B0ALAN", "text": "webhook"}) is False
      and w.is_deliverable({"ts": _BOT_TS, "text": "no user, no bot_id"}) is False)
check("REGIME CONTROL: a user-less message really would emit a UID-less line",
      w.label({"ts": _BOT_TS, "text": "x"}) == "?",
      "if label() ever renders something else, 14d's stated cost is wrong")

# 14e. THE HUMAN CASE, which is what a `return False` degeneration would red.
check("a human's message is delivered",
      w.is_deliverable({"ts": _BOT_TS, "user": "U0ADA", "subtype": None,
                        "text": "hi"}) is True)

# 14f. THE LABEL. `known_users` labels a bot exactly as it labels a person, and a
#      ` [bot]` marker says which is which - a reader must never have to guess
#      whether a line came from a colleague or from another agent, because what a
#      line AUTHORIZES differs (SKILL.md, "what a line means"). The marker is
#      read off THIS MESSAGE's `bot_id`, so there is no list that can fall out of
#      step with the workspace and mislabel someone.
w.KNOWN_USERS = {**_saved_known, _OTHER_BOT: "Alan"}
check("a bot's line carries its known_users label AND the [bot] marker",
      w.label(_bm) == f"Alan [bot] ({_OTHER_BOT})", f"label={w.label(_bm)!r}")
check("an unlabelled bot is marked even with no label to hang it on",
      w.label(_bot_msg("U0NOLBL")) == "U0NOLBL [bot]",
      f"label={w.label(_bot_msg('U0NOLBL'))!r}")

# NEGATIVE CONTROL for the marker: a human must never be marked. Without this a
# marker applied unconditionally would pass every check above, and every human's
# line would read to the reading agent's triage as another agent's.
check("NEGATIVE CONTROL: a human's line carries NO [bot] marker",
      w.label({"user": "U0ADA"}) == "Ada (U0ADA)",
      f"label={w.label({'user': 'U0ADA'})!r}")

# 14g. The emitted LINE, end to end - the marker has to survive into the text
#      the session actually reads, not merely into label()'s return value.
_FRESH_BOT_TS = f"{time.time() - 1:.6f}"     # fresh: no late marker (13b)
_buf = io.StringIO()
with contextlib.redirect_stdout(_buf):
    _REAL_EMIT(_bot_msg(_OTHER_BOT, ts=_FRESH_BOT_TS), "ops")
check("the emit line marks a bot inline",
      _buf.getvalue().strip()
      == f"SLACK #ops message [ts {_FRESH_BOT_TS}] Alan [bot] ({_OTHER_BOT}): a bot says hi",
      f"line={_buf.getvalue().strip()!r}")


# 14j. THE FOUR DELIVERY PATHS, driven end to end through a stubbed api().
# ⚠️ THIS IS NOT REDUNDANT WITH 14a, AND DELETING IT REOPENS THE BUG. Everything
# above tests is_deliverable() and label() as pure functions. The predicate has
# FOUR call sites - initial_baseline (channel first sight), dm_initial_baseline
# (DM first sight), and poll_channel's top-level and thread-reply loops - and
# MEASURED on this commit: each one can be individually narrowed back to
# humans-only (`and is_deliverable(m) and not m.get("bot_id")`) with the other
# 100+ checks still passing, because no fixture anywhere else in this file
# contains a bot message that carries a `user`. The thread-reply site is the
# likeliest one to be re-narrowed by a future edit - it is where "why am I seeing
# bot noise in threads" would get patched - and it is the one that carries
# another agent's ANSWER to something this agent said.
w.KNOWN_USERS = {**_saved_known, _OTHER_BOT: "Alan"}
_bot_emitted = []
w.emit = lambda msg, channel_name, parent_ts=None, is_dm=False: _bot_emitted.append(
    (msg["text"], parent_ts))

# 14j-1. initial_baseline: the invite race, with bots in the window.
_pj = "1788477400.000000"
_win = [
    {"ts": _pj, "user": w.BOT_USER, "subtype": "channel_join", "text": "joined"},
    _bot_msg(_OTHER_BOT, "a bot, after the join", ts="1788477410.000000"),
    {"ts": "1788477420.000000", "user": "U0ADA", "text": "a human"},
    {"ts": "1788477425.000000", "user": w.BOT_USER, "text": "my own post"},
]
_b, _e = w.initial_baseline(list(_win), now=1788477430.0)
check("initial_baseline replays another BOT's post-join message, not this bot's own",
      [m["text"] for m in _e] == ["a bot, after the join", "a human"],
      f"emitted={[m['text'] for m in _e]}")

# 14j-2. dm_initial_baseline: same, on the DM first-sight window.
_b2, _e2 = w.dm_initial_baseline(list(_win[1:]), "1788477405.000000")
check("dm_initial_baseline replays another BOT's message, not this bot's own",
      [m["text"] for m in _e2] == ["a bot, after the join", "a human"],
      f"emitted={[m['text'] for m in _e2]}")

# 14j-3. poll_channel, both loops: a bot top-level message AND a bot reply inside
# a thread, with this bot's own post alongside in both places.
_PARENT = "1788477500.000000"


def _bot_poll_api(method, **params):
    if method == "conversations.history" and "oldest" in params:
        return {"messages": [{"ts": _pj, "user": w.BOT_USER, "subtype": "channel_join",
                              "text": "joined"}]}
    if method == "conversations.history":
        return {"messages": [
            _bot_msg(_OTHER_BOT, "bot top-level", ts="1788477510.000000"),
            _bot_msg(w.BOT_USER, "own top-level", ts="1788477511.000000"),
            {"ts": _PARENT, "user": "U0ADA", "text": "human parent",
             "reply_count": 2, "latest_reply": "1788477530.000000"},
        ]}
    if method == "conversations.replies":
        return {"messages": [
            {"ts": _PARENT, "user": "U0ADA", "text": "human parent"},
            _bot_msg(_OTHER_BOT, "bot reply in thread", ts="1788477520.000000"),
            _bot_msg(w.BOT_USER, "own reply in thread", ts="1788477530.000000"),
        ]}
    raise AssertionError(f"unexpected api call {method} {params}")


w.api = _bot_poll_api
_st_bot = {}
w.poll_channel("C_BOT", "ops", _st_bot)          # first sight: baseline only
_bot_emitted.clear()
w.poll_channel("C_BOT", "ops", _st_bot)          # the normal poll
check("poll_channel TOP-LEVEL loop delivers another bot and drops this bot's own",
      ("bot top-level", None) in _bot_emitted
      and ("own top-level", None) not in _bot_emitted, f"emitted={_bot_emitted}")
check("poll_channel THREAD-REPLY loop delivers another bot's reply and drops this bot's own",
      ("bot reply in thread", _PARENT) in _bot_emitted
      and ("own reply in thread", _PARENT) not in _bot_emitted, f"emitted={_bot_emitted}")
check("this bot's two messages are the ONLY things dropped (the human still lands)",
      sorted(t for t, _ in _bot_emitted)
      == ["bot reply in thread", "bot top-level", "human parent"],
      f"emitted={_bot_emitted}")


# 14k. A REPLY ALSO SENT TO THE CHANNEL. "Also send to #channel" (the API's
#      `reply_broadcast`) gives a thread reply `subtype: "thread_broadcast"` and
#      keeps its `user`, `bot_id` (from a bot), `thread_ts` and `text`; Slack then
#      lists it TWICE - `conversations.history` at top level at its own ts, and
#      `conversations.replies` in its thread. It is correspondence, so it is
#      delivered, and ONCE: the history path emits it as a `reply in thread
#      <thread_ts>` line, the same line a reply read in its thread gets (so a
#      claim key and an in-thread answer work unchanged), and the replies path
#      skips it while moving the thread's cursor past it. History is the path
#      that sees it even when its parent is off the page.
#      Teeth: the fakes hand the broadcast back on BOTH paths and their replies
#      call ignores `oldest` (the 10t rule), so one line can only come from the
#      watcher; the lines are the REAL emit's, read off stdout. Mutations that
#      red it: delivering it in the replies path too (two lines, 14k-a),
#      delivering it only there (no line while the parent is off the page,
#      14k-b), and dropping the subtype exception (no line anywhere).
_emit_before_14k = w.emit
w.KNOWN_USERS = {**_saved_known, _OTHER_BOT: "Alan"}
_BN = time.time()


def _bago(secs):
    return f"{_BN - secs:.6f}"


def _broadcast(ts, thread_ts, text, user=_HUMAN, **extra):
    """A thread reply sent with "also send to channel", in the shape both
    `conversations.history` and `conversations.replies` return it: the
    `thread_broadcast` subtype, its own `ts`, its thread's `thread_ts` and a
    `root` copy of the parent. No `reply_count`: that is the parent's."""
    return {"ts": ts, "thread_ts": thread_ts, "user": user, "subtype": "thread_broadcast",
            "text": text, "root": {"ts": thread_ts, "thread_ts": thread_ts}, **extra}


def _run_real(fn):
    """Run `fn` with the REAL emit: (its result, the SLACK lines it printed)."""
    buf = io.StringIO()
    w.emit = _REAL_EMIT
    try:
        with contextlib.redirect_stdout(buf):
            out = fn()
    finally:
        w.emit = _emit_before_14k
    return out, buf.getvalue().splitlines()


def _for(ts, lines):
    return [ln for ln in lines if f"[ts {ts}]" in ln]


def _replies_got(fake, parent_ts):
    """What each replies call for `parent_ts` handed back (texts), in call order."""
    return [got for m, p, got in fake.calls if m == "conversations.replies" and p["ts"] == parent_ts]


# 14k-a. Parent ON the page: history and replies both return the broadcast.
_KP, _KR1, _KB, _KR2 = _bago(600), _bago(500), _bago(400), _bago(100)
_kfk = _FakeSlack([_msg(_KP, "parent on the page"),
                   _broadcast(_KB, _KP, "answer, also sent to the channel")],
                  {_KP: [_msg(_KR1, "plain reply"),
                         _broadcast(_KB, _KP, "answer, also sent to the channel")]})
_kst = {"channel_ts": _bago(700), "baseline_ts": _bago(800), "sweep_floor_ts": _bago(800),
        "threads": {}}
_, _ka = _run_real(lambda: _poll(_kfk, "C_BCAST", _kst))
_KB_LINE = f"SLACK #general reply in thread {_KP} [ts {_KB}] Ada (U0ADA): answer, also sent to the channel"
check("14k-a REGIME CONTROL: history listed the parent AND the broadcast, and the replies call handed "
      "the broadcast back too",
      {_KP, _KB} <= set(_kfk.calls[0][2])
      and "answer, also sent to the channel" in (_replies_got(_kfk, _KP) or [[]])[0],
      f"history={_kfk.calls[0][2]} replies={_replies_got(_kfk, _KP)}")
check("14k-a. a broadcast both paths return is delivered exactly once, as a reply in its thread",
      _for(_KB, _ka) == [_KB_LINE], f"lines={_ka}")
check("14k-a. NEGATIVE CONTROL: the parent and the plain reply each arrive once, so the poll is live",
      len(_for(_KP, _ka)) == 1 and _for(_KR1, _ka) == [
          f"SLACK #general reply in thread {_KP} [ts {_KR1}] Ada (U0ADA): plain reply"],
      f"lines={_ka}")
check("14k-a. the replies path still moves the thread's cursor past the broadcast it skipped",
      _kst["threads"].get(_KP) == _KB, f"threads={_kst['threads']}")

# 14k-c. A LATER POLL DOES NOT DELIVER IT AGAIN, though both cursors move: a new
#      plain reply makes the next poll call replies, which hands the broadcast
#      back once more, and history still lists it.
_kfk.threads[_KP].append(_msg(_KR2, "a later plain reply"))
_n_calls = len(_kfk.calls)
_, _kc = _run_real(lambda: _sweep(_kfk, "C_BCAST", _kst, _poll(_kfk, "C_BCAST", _kst)))
_kc_hist = [got for m, p, got in _kfk.calls[_n_calls:] if m == "conversations.history"]
_kc_reps = [got for m, p, got in _kfk.calls[_n_calls:] if m == "conversations.replies"]
check("14k-c REGIME CONTROL: the next poll's history lists the broadcast again and its replies call "
      "hands it back again",
      _kc_hist and _KB in _kc_hist[0] and _kc_reps
      and "answer, also sent to the channel" in _kc_reps[0],
      f"history={_kc_hist} replies={_kc_reps}")
check("14k-c. across both polls the broadcast is delivered exactly once",
      _for(_KB, _ka + _kc) == [_KB_LINE], f"poll 1={_ka} poll 2={_kc}")
check("14k-c. NEGATIVE CONTROL: the later plain reply is delivered by that same poll",
      len(_for(_KR2, _kc)) == 1 and _kst["threads"].get(_KP) == _KR2,
      f"lines={_kc} threads={_kst['threads']}")

# 14k-b. Parent OFF the page: 60 newer posts above it, so only history returns
#      the broadcast to the poll. The sweep then reads that thread, whose replies
#      call hands it back, and must not deliver it a second time.
_KQ, _KQB = _bago(2 * _DAY), _bago(30)
_kchat = [_msg(_bago(600 + 50 * i), f"chatter {i}") for i in range(60)]
_kfk2 = _FakeSlack(_kchat + [_msg(_KQ, "an old post"),
                             _broadcast(_KQB, _KQ, "answer to an old post, also sent")],
                   {_KQ: [_broadcast(_KQB, _KQ, "answer to an old post, also sent")]})
_kst2 = {"channel_ts": max((m["ts"] for m in _kchat), key=float), "baseline_ts": _bago(6 * _DAY),
         "sweep_floor_ts": _bago(_DAY), "threads": {}}
_kedge, _kb_poll = _run_real(lambda: _poll(_kfk2, "C_BOFF", _kst2))
_KQB_LINE = (f"SLACK #general reply in thread {_KQ} [ts {_KQB}] Ada (U0ADA): "
             f"answer to an old post, also sent")
check("14k-b REGIME CONTROL: the parent is not on the poll's page and the poll made no replies call",
      _KQ not in _kfk2.calls[0][2] and _KQB in _kfk2.calls[0][2]
      and _kfk2.n("conversations.replies") == 0,
      f"page={_kfk2.calls[0][2]} replies calls={_kfk2.n('conversations.replies')}")
check("14k-b. a broadcast whose parent is OFF the page is delivered by the poll, once, as a reply in its thread",
      _for(_KQB, _kb_poll) == [_KQB_LINE], f"lines={_kb_poll}")
_, _kb_sweep = _run_real(lambda: _sweep(_kfk2, "C_BOFF", _kst2, _kedge))
check("14k-b REGIME CONTROL: the sweep read that thread and its replies call handed the broadcast back",
      any("answer to an old post, also sent" in got for got in _replies_got(_kfk2, _KQ)),
      f"replies={_replies_got(_kfk2, _KQ)}")
check("14k-b. the sweep does not deliver it again, and moves the thread's cursor past it",
      _for(_KQB, _kb_poll + _kb_sweep) == [_KQB_LINE] and _kst2["threads"].get(_KQ) == _KQB,
      f"sweep lines={_kb_sweep} threads={_kst2['threads']}")

# 14k-d. EVERY OTHER SUBTYPE IS STILL AN EVENT: a join, a topic change and a
#      `bot_message`, at top level and as a thread reply. Each carries a `user`
#      that is not this bot, so the subtype is the only reason to drop it (a real
#      `bot_message` usually has no `user` at all, which 14d covers).
_KS = _bago(900)
_ksubs = [
    {"ts": _bago(890), "user": _HUMAN, "subtype": "channel_join",
     "text": "<@U0ADA> has joined the channel"},
    {"ts": _bago(880), "user": _HUMAN, "subtype": "channel_topic", "topic": "a new topic",
     "text": "set the channel topic: a new topic"},
    {"ts": _bago(870), "user": _FEED_BOT, "bot_id": "B0FEED", "subtype": "bot_message",
     "text": "a feed post"},
]
_ksub_reply = {"ts": _bago(860), "user": _FEED_BOT, "bot_id": "B0FEED", "subtype": "bot_message",
               "text": "a feed reply in a thread"}
_kfk3 = _FakeSlack([_msg(_KS, "a human post")] + _ksubs, {_KS: [_ksub_reply]})
_kst3 = {"channel_ts": _bago(1000), "baseline_ts": _bago(1000), "sweep_floor_ts": _bago(1000),
         "threads": {}}
_, _kd = _run_real(lambda: _poll(_kfk3, "C_BSUB", _kst3))
check("14k-d REGIME CONTROL: each subtyped fixture is deliverable with its subtype removed, and the "
      "replies call handed the subtyped reply back",
      all(w.is_deliverable({k: v for k, v in m.items() if k != "subtype"})
          for m in _ksubs + [_ksub_reply])
      and _replies_got(_kfk3, _KS) == [["a feed reply in a thread"]],
      f"replies={_replies_got(_kfk3, _KS)}")
check("14k-d. a join, a topic change and a bot_message are not delivered, at top level or in a thread",
      not any(_for(m["ts"], _kd) for m in _ksubs + [_ksub_reply]), f"lines={_kd}")
check("14k-d. NEGATIVE CONTROL: the human post beside them is delivered",
      len(_for(_KS, _kd)) == 1, f"lines={_kd}")

# 14k-e. THIS BOT'S OWN BROADCAST stays dropped; another agent's broadcast in
#      the same thread, the same shape but for who sent it, is delivered once.
_KO = _bago(1100)
_kown = _broadcast(_bago(1090), _KO, "my own answer, also sent", user=BOT, bot_id="B0SELF")
_kother = _broadcast(_bago(1080), _KO, "another agent's answer, also sent", user=_OTHER_BOT,
                     bot_id="B0ALAN")
_kfk4 = _FakeSlack([_msg(_KO, "a question"), _kown, _kother], {_KO: [_kown, _kother]})
_kst4 = {"channel_ts": _bago(1200), "baseline_ts": _bago(1200), "sweep_floor_ts": _bago(1200),
         "threads": {}}
_, _ke = _run_real(lambda: _poll(_kfk4, "C_BOWN", _kst4))
check("14k-e REGIME CONTROL: the two broadcasts differ only in sender, ts and text",
      {k for k in _kown if _kown[k] != _kother.get(k)} == {"ts", "user", "bot_id", "text"}
      and _kown["user"] == w.BOT_USER, f"own={_kown} other={_kother}")
check("14k-e. this bot's own broadcast is not delivered, from history or from its thread",
      _for(_kown["ts"], _ke) == [], f"lines={_ke}")
check("14k-e. NEGATIVE CONTROL: another agent's broadcast is delivered once, marked [bot], as a reply",
      _for(_kother["ts"], _ke) == [
          f"SLACK #general reply in thread {_KO} [ts {_kother['ts']}] Alan [bot] ({_OTHER_BOT}): "
          f"another agent's answer, also sent"], f"lines={_ke}")

# 14k-f. A DM: the same two paths with is_dm, so the line reads `SLACK DM`.
_KDM_P, _KDM_B = _bago(600), _bago(400)
_kfk5 = _FakeSlack([_msg(_KDM_P, "how can I help?", user=BOT),
                    _broadcast(_KDM_B, _KDM_P, "a DM reply, also sent", user="U0GRACE")],
                   {_KDM_P: [_broadcast(_KDM_B, _KDM_P, "a DM reply, also sent", user="U0GRACE")]})
_kst5 = {"channel_ts": _bago(700), "baseline_ts": _bago(800), "sweep_floor_ts": _bago(800),
         "threads": {}}
_, _kf = _run_real(lambda: _poll(_kfk5, "D_BCAST", _kst5, is_dm=True))
check("14k-f REGIME CONTROL: the DM's replies call handed the broadcast back",
      _replies_got(_kfk5, _KDM_P) == [["a DM reply, also sent"]], f"replies={_replies_got(_kfk5, _KDM_P)}")
check("14k-f. a DM broadcast is delivered exactly once, as a reply in its thread",
      _for(_KDM_B, _kf) == [f"SLACK DM reply in thread {_KDM_P} [ts {_KDM_B}] Grace (U0GRACE): "
                            f"a DM reply, also sent"], f"lines={_kf}")

# 14k-g. FIRST SIGHT, both kinds - `initial_baseline` and `dm_initial_baseline`
#      emit their window themselves, so each is its own delivery path. The
#      broadcast is in the first-sight window; the next poll's replies call
#      hands it back, and it must not arrive twice. A broadcast posted BEFORE the
#      baseline (the join; the DM window's start) is handed to both paths and
#      must not arrive at all: the baseline is the floor under every cursor.
_KJP, _KJB0, _KJ, _KJB = _bago(5000), _bago(400), _bago(300), _bago(200)
_kj_old = _broadcast(_KJB0, _KJP, "answered before the invite, also sent")
_kj_new = _broadcast(_KJB, _KJP, "answered after the invite, also sent")
_kfk6 = _FakeSlack([_msg(_KJP, "an old question"), _kj_old,
                    {"ts": _KJ, "user": BOT, "subtype": "channel_join", "text": "joined"},
                    _kj_new],
                   {_KJP: [_kj_old, _kj_new]})
_kst6 = {}
_, _kg1 = _run_real(lambda: _poll(_kfk6, "C_BFIRST", _kst6))
_, _kg2 = _run_real(lambda: _poll(_kfk6, "C_BFIRST", _kst6))
check("14k-g REGIME CONTROL: channel first sight baselined to the bot's own join, its window read "
      "and the next poll's page listed both broadcasts, and the replies call handed both back",
      _kst6.get("baseline_ts") == _KJ
      and all({_KJB0, _KJB} <= set(got) for m, p, got in _kfk6.calls if m == "conversations.history")
      and _replies_got(_kfk6, _KJP) == [["answered before the invite, also sent",
                                         "answered after the invite, also sent"]],
      f"state={_kst6} calls={_kfk6.calls}")
check("14k-g. a broadcast in a channel's first-sight window is delivered once, as a reply in its thread",
      _for(_KJB, _kg1 + _kg2) == [f"SLACK #general reply in thread {_KJP} [ts {_KJB}] Ada (U0ADA): "
                                  f"answered after the invite, also sent"],
      f"first sight={_kg1} next poll={_kg2}")
check("14k-g. a broadcast posted before the channel's baseline is never delivered",
      _for(_KJB0, _kg1 + _kg2) == [], f"first sight={_kg1} next poll={_kg2}")
_KDP, _KDB0, _KDB = _bago(2 * _DAY), _bago(200), _bago(10)
_kd_old = _broadcast(_KDB0, _KDP, "a DM before the window, also sent", user="U0GRACE")
_kd_new = _broadcast(_KDB, _KDP, "a first DM, also sent", user="U0GRACE")
_kfk7 = _FakeSlack([_msg(_KDP, "how can I help?", user=BOT), _kd_old, _kd_new],
                   {_KDP: [_kd_old, _kd_new]})
_kst7 = {}
_, _kg3 = _run_real(lambda: _poll(_kfk7, "D_BFIRST", _kst7, is_dm=True))
_, _kg4 = _run_real(lambda: _poll(_kfk7, "D_BFIRST", _kst7, is_dm=True))
check("14k-g REGIME CONTROL: the DM's next poll listed both broadcasts, read the assistant thread, and "
      "its replies call handed both back",
      {_KDB0, _KDB} <= set(_kfk7.calls[-2][2]) and _kfk7.calls[-2][0] == "conversations.history"
      and _replies_got(_kfk7, _KDP) == [["a DM before the window, also sent", "a first DM, also sent"]],
      f"calls={_kfk7.calls}")
check("14k-g. a broadcast in a DM's first-sight window is delivered once, as a reply in its thread",
      _for(_KDB, _kg3 + _kg4) == [f"SLACK DM reply in thread {_KDP} [ts {_KDB}] Grace (U0GRACE): "
                                  f"a first DM, also sent"],
      f"first sight={_kg3} next poll={_kg4}")
check("14k-g. a broadcast posted before the DM's baseline window is never delivered",
      _for(_KDB0, _kg3 + _kg4) == [], f"first sight={_kg3} next poll={_kg4}")

w.KNOWN_USERS = _saved_known
# ⚠️ `w.emit` and `w.api` are left as STUBS here. Section 14 is the last
# in-process section; a future section 15 that expects the real ones must
# restore them (`_REAL_EMIT`, captured before the first stub) or it will
# silently measure nothing.

# 14h. NO SENDER KEY IN THE CONFIG SURFACE, proved through the real startup path.
#      A config carrying a stale allowlist key must START and IGNORE it, never
#      resurrect a filter: an operator upgrading from a config that had one gets
#      the new behaviour, not a half-applied old one, and the key is inert rather
#      than fatal so the upgrade needs no coordinated edit.
_stale = _json.loads(_json.dumps(_BASE_CFG))
_stale["peers"] = ["U0ALAN"]
_rc, _out, _err = _run_with_cfg(
    _stale,
    "print(m.is_deliverable("
    "{'ts':'1.0','user':'U0OTHER','bot_id':'B1','subtype':None,'text':'x'}), "
    "hasattr(m,'PEERS'))",
)
check("a config carrying a stale sender allowlist starts, ignores it, and delivers",
      _rc == 0 and _out == "True False", f"rc={_rc} out={_out!r} err={_err!r}")

# 14i. config.example.json is the file an adopter copies, so a sender-filter key
#      reappearing there would teach the wrong model to everyone who installs the
#      skill next - and it would do so without a single line of code changing.
_example = _json.loads(open(os.path.join(os.path.dirname(_SCRIPT),
                                         "config.example.json")).read())
check("config.example.json carries no sender-allowlist key",
      not any(k in _example for k in ("peers", "allowed_bots", "bot_allowlist")),
      f"keys={sorted(_example)}")

# 15. RETIRING A CONVERSATION SLACK SAYS IS GONE.
#     The bug: main()'s per-conversation guard exists so ONE bad conversation
#     cannot kill the whole watch - but a PERMANENT failure then reprints every
#     POLL_SECS forever. Observed: a DM that stays in `users.conversations`
#     discovery while `conversations.history` on it answers `channel_not_found`
#     for a bot token, ~720 WATCH-ERROR lines an hour at the default 5s poll,
#     each one a Monitor wake-up, until Monitor's rate limiter stops the monitor
#     outright - after which the watcher is alive, silent, and looks healthy.
#     ⚠️ These cases are the ONLY thing standing between that guard and the
#     opposite defect: retiring a conversation that was merely having a bad
#     minute, which is permanent silence on a LIVE conversation with one line of
#     notice. 15d is that direction and must never be "simplified" into 15c -
#     they look like the same test and measure opposite failures.
class _StopLoop(Exception):
    pass


class _Clock:
    """Bounds main()'s otherwise endless while-loop, offline.

    main() has exactly one exit (`--once`), and `--once` polls ONCE - which
    cannot measure "one line across N polls", the whole property at issue here.
    So the loop is bounded at its only sleep: sleep number N raises, unwinding
    main() after exactly N completed polls. `time()` is frozen rather than
    delegated so nothing in this section can depend on the wall clock.
    """

    def __init__(self, polls, step=0.0):
        self.limit = polls
        self.polls = 0
        self.step = step     # seconds the clock moves per poll; 0 keeps it frozen

    def sleep(self, _secs):
        self.polls += 1
        if self.polls >= self.limit:
            raise _StopLoop

    def time(self):
        return 1784577770.0 + self.polls * self.step

    def monotonic(self):
        return self.time()


_ABSENT = object()


def _drive_main(polls, channels, dms, fail=None, rediscover_every=None, sweeps=None,
                sweep_every=None, sweep_fail=None, saves=None, once=False,
                sweep_unfinished=None, sweep_pages=None, empty_states=None, sweep_greedy=None,
                revive_log=None, sock=None, poll_log=None, clock_step=0.0):
    """Run main()'s REAL loop `polls` times with stubbed I/O.

    `channels`/`dms` are a dict, or a callable taking the 0-based discovery-cycle
    index (so a conversation can vanish from discovery and come back, and so a
    discovery call can raise). `fail` maps a conversation id to an exception
    factory, called on every poll of it.

    The sweep is stubbed too: `sweeps`, when given, collects (conversation id,
    0-based poll index) per sweep reached; `sweep_fail` maps a conversation id
    to an exception factory raised by every sweep of it; `sweep_every` sets
    SWEEP_EVERY; `sweep_unfinished` maps a conversation id to how many of its
    sweeps report "not complete yet" before one completes; `sweep_pages`, when
    given, collects the page budget each sweep was handed; `saves`, when given,
    collects one conversation id per save_state call; `empty_states` names the
    conversations whose loaded state is empty (never polled successfully).
    `once=True` runs main() as `--once` (one iteration, no sleep), which is the
    smoke-test path. `sweep_greedy`, when given, makes every sweep take the
    whole budget it is handed and never finish, collecting (conversation id,
    poll index, calls it found left). `revive_log`, when given, makes every
    revival step report itself unfinished and collects (conversation id, poll
    index, the position object it was handed). `sock` is what
    `start_socket_mode` returns - None, the plain poller, unless a Socket Mode
    case hands in a fake (or a callable, which stands in for the function
    itself): stubbed always, so no case here can open a real one. `poll_log`,
    when given, collects (conversation id, 0-based poll index) per poll reached.

    Returns (stderr lines, {conversation id: times poll_channel was reached}).
    ⚠️ The second element is not diagnostics, it is the POSITIVE EVIDENCE that
    the subject was reached: a quiet stderr is equally consistent with "retired
    correctly" and "the loop never ran", and without a reached-count every check
    below would pass just as well against a harness that does nothing at all.
    """
    fail = fail or {}
    sweep_fail = sweep_fail or {}
    sweep_unfinished = dict(sweep_unfinished or {})
    polled: dict[str, int] = {}
    calls = {"chan": 0, "dm": 0}

    def _disc_chan(*_a, **_k):
        n = calls["chan"]
        calls["chan"] += 1          # before the call: a raising stub must advance too
        return dict(channels(n)) if callable(channels) else dict(channels)

    def _disc_dm(*_a, **_k):
        n = calls["dm"]
        calls["dm"] += 1
        return dict(dms(n)) if callable(dms) else dict(dms)

    def _poll(cid, _cname, _state, is_dm=False):
        polled[cid] = polled.get(cid, 0) + 1
        if poll_log is not None:
            poll_log.append((cid, w.time.polls))
        if cid in fail:
            raise fail[cid]()
        return "1.0"   # an edge: something is off this conversation's page

    def _sweep(cid, _cname, _state, pos, is_dm=False, budget=None):
        if sweeps is not None:
            sweeps.append((cid, w.time.polls))
        if sweep_pages is not None:
            sweep_pages.append((w.time.polls, budget))
        if sweep_greedy is not None:
            sweep_greedy.append((cid, w.time.polls, budget["left"] if budget else None))
            if budget:
                budget["left"] = 0
            return False
        if cid in sweep_fail:
            exc = sweep_fail[cid]()
            if exc is not None:      # a factory may decline, to fail only some sweeps
                raise exc
        left = sweep_unfinished.get(cid, 0)
        if left:
            sweep_unfinished[cid] = left - 1
            return False
        return True

    def _save(cid, _st):
        if saves is not None:
            saves.append(cid)

    names = ("discover_channels", "discover_dms", "poll_channel", "load_state",
             "save_state", "assert_configured_workspace", "acquire_singleton_lock",
             "time", "REDISCOVER_EVERY", "sweep_channel", "SWEEP_EVERY", "revive_channel",
             "start_socket_mode")
    # _ABSENT, not a bare getattr: a module without a sweep must still be
    # drivable, so that tree REDS the sweep checks instead of crashing the file.
    saved = {n: getattr(w, n, _ABSENT) for n in names}
    argv = sys.argv
    buf = io.StringIO()
    try:
        w.discover_channels = _disc_chan
        w.discover_dms = _disc_dm
        w.poll_channel = _poll
        w.load_state = lambda cid: ({} if cid in (empty_states or ()) else
                                    {"channel_ts": "1.0", "baseline_ts": "1.0", "threads": {}})
        w.save_state = _save
        w.sweep_channel = _sweep
        # The revival step a completed sweep arms is inert here unless a case
        # records it: these cases measure the sweep's own scheduling. Its wiring
        # is 17n to 17t.
        def _revive(cid, _cname, _state, pos, is_dm=False, budget=None):
            if revive_log is None:
                return True
            revive_log.append((cid, w.time.polls, pos))
            return False
        w.revive_channel = _revive
        w.assert_configured_workspace = lambda: None
        w.acquire_singleton_lock = lambda: None
        w.start_socket_mode = sock if callable(sock) else (lambda: (sock, None))
        w.time = _Clock(polls, clock_step)
        if rediscover_every is not None:
            w.REDISCOVER_EVERY = rediscover_every
        if sweep_every is not None:
            w.SWEEP_EVERY = sweep_every
        # NOT --once unless asked: --once polls once, and most cases here need N
        # polls (see _Clock).
        sys.argv = ["watch.py", "--once"] if once else ["watch.py"]
        with contextlib.redirect_stderr(buf):
            try:
                w.main()
            except _StopLoop:
                pass
    finally:
        for n, v in saved.items():
            if v is _ABSENT:
                if hasattr(w, n):
                    delattr(w, n)
            else:
                setattr(w, n, v)
        sys.argv = argv
    return [ln for ln in buf.getvalue().splitlines() if ln.strip()], polled


def _src(fn):
    """The source text of `fn`. Raises rather than returning "" if it cannot be
    read: a structural check that silently sees an empty string passes every
    `in` test it is given and reports a green it never measured."""
    import inspect
    text = inspect.getsource(fn)
    if not text.strip():
        raise RuntimeError(f"_src({fn.__name__}) came back empty - cannot measure")
    return text


def _info(lines):
    return [ln for ln in lines if ln.startswith("WATCH-INFO")]


def _error(lines):
    return [ln for ln in lines if ln.startswith("WATCH-ERROR")]


# 15a. THE PREDICATE, on its own. It reads `SlackApiError.code` - the code as
#      Slack sent it - and compares it EXACTLY. A substring test would retire a
#      conversation on any code that merely CONTAINS one of these.
for _code in sorted(w.GONE_CONVERSATION_ERRORS):
    check(f"predicate recognises {_code}",
          w.gone_conversation_reason(w.SlackApiError("conversations.history", _code)) == _code)
check("predicate ignores a code that only CONTAINS a gone code (exact match, not substring)",
      w.gone_conversation_reason(
          w.SlackApiError("conversations.history", "channel_not_found_variant")) is None)
check("predicate ignores a non-Slack exception (urllib/socket faults are transient)",
      w.gone_conversation_reason(TimeoutError("timed out")) is None)
check("predicate ignores a plain RuntimeError carrying no Slack error code",
      w.gone_conversation_reason(RuntimeError("conversations.history: channel_not_found")) is None)

# 15a-ii. ⚠️ THE CODE COMES OFF THE EXCEPTION, NOT OUT OF ITS MESSAGE - and this
#      is the check that keeps it that way. Recovering the code with
#      `str(exc).rsplit(":", 1)[-1]` is correct only while the message is exactly
#      "<method>: <code>". Appending ONE detail to that message breaks such a
#      parse silently in BOTH directions (a real gone-code stops matching
#      and the flood returns; an unrelated tail starts matching and a LIVE
#      conversation is retired) with nothing going red. So: an error whose MESSAGE
#      ends in a gone code but whose `.code` is something else must NOT retire,
#      and one whose message is decorated but whose `.code` is right MUST.
_decoy = w.SlackApiError("conversations.history", "ratelimited")
_decoy.args = ("conversations.history: ratelimited (retry after 30s): channel_not_found",)
check("a message ending in a gone code does not retire when .code says otherwise",
      w.gone_conversation_reason(_decoy) is None, f"str={_decoy}")
_decorated = w.SlackApiError("conversations.history", "channel_not_found")
_decorated.args = (f"{_decorated} (team T0ABC, req 12:34)",)
check("a DECORATED message still retires, because .code is untouched",
      w.gone_conversation_reason(_decorated) == "channel_not_found", f"str={_decorated}")
check("SlackApiError keeps api()'s exact historical message, so WATCH-ERROR text is unchanged",
      str(w.SlackApiError("conversations.history", "ratelimited"))
      == "conversations.history: ratelimited")
check("SlackApiError is a RuntimeError, so every existing `except RuntimeError` still catches it",
      issubclass(w.SlackApiError, RuntimeError))

# 15b. STRUCTURE CONTROL. Retirement means silence for the rest of the process,
#      so the set must exclude everything that recovers by itself and everything a
#      human fixes - the operator only learns about those by SEEING them repeat.
#      A future edit that widens the set has to delete these checks to do it.
for _never in ("ratelimited", "service_unavailable", "internal_error", "fatal_error",
               "missing_scope", "token_revoked", "account_inactive", "invalid_auth",
               "request_timeout"):
    check(f"{_never} is NOT a retiring error (transient or install-scoped)",
          _never not in w.GONE_CONVERSATION_ERRORS)

# 15b-ii. ⚠️ THE TWO CODES THAT READ AS PERMANENT AND STILL MUST NOT BE MEMBERS,
#      because DISCOVERY ALREADY CLEARS THEM. This is the check most likely to be
#      "corrected" by someone who reads `not_in_channel` and `is_archived` as
#      obviously gone-shaped - they were both in this set's first draft. They are
#      out because `users.conversations` lists only conversations the bot BELONGS
#      to, and both discovery calls pass `exclude_archived=true`, so either
#      condition drops the conversation from the watched set at the next
#      rediscovery on its own. Retiring them buys only the lines in between
#      (60s/5s = 12 polls at the defaults - a normal transient, not a flood) and
#      risks the far worse direction: a transient one - a freshly /invite-d
#      channel whose membership reaches `users.conversations` before the read path
#      agrees - would retire a LIVE channel on its first ever poll, permanently,
#      since the bot IS a member so it never leaves discovery to be un-retired.
#      15e-ii measures that this cannot happen. Deleting either half leaves the
#      other measuring nothing.
for _self_healing in ("not_in_channel", "is_archived"):
    check(f"{_self_healing} is NOT a retiring error (the next rediscovery drops it anyway)",
          _self_healing not in w.GONE_CONVERSATION_ERRORS)
check("discovery is what clears those two: membership-scoped AND exclude_archived",
      "users.conversations" in _src(w.discover_channels)
      and 'exclude_archived": "true"' in _src(w.discover_channels)
      and 'exclude_archived": "true"' in _src(w.discover_dms),
      "the 15b-ii argument rests on discovery being membership-scoped and archive-excluding; "
      "if that changed, re-derive the set rather than deleting this check")

# 15c. THE BUG, on the DM branch: one dead DM, four polls, ONE line - and the
#      healthy DM beside it keeps being polled every single poll.
_dead_lines, _dead_polled = _drive_main(
    polls=4, channels={},
    dms={"D0DEAD": "USLACKBOT", "D111": "U0ADA"},
    fail={"D0DEAD": lambda: w.SlackApiError("conversations.history", "channel_not_found")},
)
check("dead DM: exactly ONE WATCH-INFO across 4 polls",
      len(_info(_dead_lines)) == 1, f"info={_info(_dead_lines)}")
check("dead DM: the line carries the conversation id and the reason",
      bool(_info(_dead_lines))
      and "D0DEAD" in _info(_dead_lines)[0]
      and "channel_not_found" in _info(_dead_lines)[0],
      f"line={_info(_dead_lines)[0] if _info(_dead_lines) else None}")
check("dead DM: ZERO WATCH-ERROR lines (a watcher that never retires it emits one per poll → 4)",
      _error(_dead_lines) == [], f"errors={_error(_dead_lines)}")
check("dead DM: polled exactly once, then never again (retired, not just quiet)",
      _dead_polled.get("D0DEAD") == 1, f"polled={_dead_polled}")
check("dead DM does not stop the OTHER DMs - the live one polled every poll",
      _dead_polled.get("D111") == 4, f"polled={_dead_polled}")

# 15d. ⚠️ THE OPPOSITE FAILURE, and the reason 15c cannot be trusted alone: a
#      TRANSIENT error must still print every poll. Repetition IS the signal that
#      a fault which can end has not ended; retiring here would drop a live
#      conversation for the rest of the process behind a single line.
_flaky_lines, _flaky_polled = _drive_main(
    polls=4, channels={}, dms={"D111": "U0ADA"},
    fail={"D111": lambda: w.SlackApiError("conversations.history", "ratelimited")},
)
check("transient Slack error: WATCH-ERROR on EVERY poll (4 of them)",
      len(_error(_flaky_lines)) == 4, f"errors={_error(_flaky_lines)}")
check("transient Slack error: never retired - no WATCH-INFO",
      _info(_flaky_lines) == [], f"info={_info(_flaky_lines)}")
check("transient Slack error: the conversation keeps being polled",
      _flaky_polled.get("D111") == 4, f"polled={_flaky_polled}")
_to_lines, _to_polled = _drive_main(
    polls=3, channels={}, dms={"D111": "U0ADA"},
    fail={"D111": lambda: TimeoutError("timed out")},
)
check("non-Slack exception (timeout): WATCH-ERROR every poll, never retired",
      len(_error(_to_lines)) == 3 and _info(_to_lines) == [] and _to_polled.get("D111") == 3,
      f"errors={len(_error(_to_lines))} info={_info(_to_lines)} polled={_to_polled}")

# 15e. THE CHANNEL BRANCH, same property, same code: a channel that discovery
#      keeps returning while `conversations.history` says it does not exist.
_ch_lines, _ch_polled = _drive_main(
    polls=4, channels={"C0FEED": "feed", "C1": "general"}, dms={},
    fail={"C0FEED": lambda: w.SlackApiError("conversations.history", "channel_not_found")},
)
check("dead channel: exactly ONE WATCH-INFO across 4 polls, zero WATCH-ERROR",
      len(_info(_ch_lines)) == 1 and _error(_ch_lines) == [],
      f"info={_info(_ch_lines)} errors={_error(_ch_lines)}")
check("dead channel: the line names the channel AND its id",
      bool(_info(_ch_lines)) and "#feed" in _info(_ch_lines)[0]
      and "C0FEED" in _info(_ch_lines)[0] and "channel_not_found" in _info(_ch_lines)[0],
      f"line={_info(_ch_lines)[0] if _info(_ch_lines) else None}")
check("dead channel: polled once then retired; the live channel keeps polling",
      _ch_polled.get("C0FEED") == 1 and _ch_polled.get("C1") == 4, f"polled={_ch_polled}")

# 15e-ii. ⚠️ THE INVITE RACE, and the reason 15e cannot be trusted alone. A
#      channel the bot really is in, answering `not_in_channel` on its very first
#      poll because `users.conversations` saw the fresh membership before the read
#      path did, must NOT be retired: it is LIVE, the operator just invited it,
#      and it can never be un-retired because a member never leaves discovery. So
#      it keeps WATCH-ERRORing and self-heals the moment the read path catches up.
#      This is the opposite-direction control for 15e and must never be
#      "simplified" into it - they look like the same test on the same branch and
#      measure opposite failures. `is_archived` is checked the same way.
for _code in ("not_in_channel", "is_archived"):
    _race_lines, _race_polled = _drive_main(
        polls=3, channels={"C0FEED": "feed"}, dms={},
        fail={"C0FEED": lambda c=_code: w.SlackApiError("conversations.history", c)},
    )
    check(f"{_code} on a channel still in discovery: NEVER retired, polled every poll",
          len(_error(_race_lines)) == 3 and _info(_race_lines) == []
          and _race_polled.get("C0FEED") == 3,
          f"errors={len(_error(_race_lines))} info={_info(_race_lines)} polled={_race_polled}")

# 15f. REDISCOVERY DOES NOT RE-ADD IT. Without this the ~60s cycle would put the
#      conversation back and the flood resumes at one line per rediscovery -
#      slower than the original bug and just as endless. rediscover_every=1 puts
#      a full discovery between every poll, which is the regime that would break.
_re_lines, _re_polled = _drive_main(
    polls=4, channels={}, dms={"D0DEAD": "USLACKBOT"},
    fail={"D0DEAD": lambda: w.SlackApiError("conversations.history", "channel_not_found")},
    rediscover_every=1,
)
check("a rediscovery that still returns the retired DM does NOT re-add it",
      len(_info(_re_lines)) == 1 and _re_polled.get("D0DEAD") == 1,
      f"info={_info(_re_lines)} polled={_re_polled}")

# 15g. LEAVING DISCOVERY AND COMING BACK IS the one thing that clears it - a
#      conversation that dropped out of the watched set entirely and returned is
#      a new conversation as far as this process knows, and earns one fresh probe.
def _flapping_dms(n):
    # cycle 1: gone from discovery (this is what clears the retirement)
    return {"D111": "U0ADA"} if n == 1 else {"D0DEAD": "USLACKBOT",
                                                   "D111": "U0ADA"}
_flap_lines, _flap_polled = _drive_main(
    polls=4, channels={}, dms=_flapping_dms,
    fail={"D0DEAD": lambda: w.SlackApiError("conversations.history", "channel_not_found")},
    rediscover_every=1,
)
check("gone-from-discovery then back: probed once more (exactly 2 probes, 2 lines)",
      _flap_polled.get("D0DEAD") == 2 and len(_info(_flap_lines)) == 2,
      f"info={_info(_flap_lines)} polled={_flap_polled}")

# 15h. A FAILING DISCOVERY MUST NOT UN-RETIRE ANYTHING. Discovery failure keeps
#      the last known set on purpose; pruning against this cycle's raw result
#      instead of the effective set would read that as "everything disappeared",
#      clear every retirement, and re-flood on the next poll.
def _chan_then_broken(n):
    if n >= 1:
        raise w.SlackApiError("users.conversations", "ratelimited")
    return {"C0FEED": "feed", "C1": "general"}
_brk_lines, _brk_polled = _drive_main(
    polls=4, channels=_chan_then_broken, dms={},
    fail={"C0FEED": lambda: w.SlackApiError("conversations.history", "channel_not_found")},
    rediscover_every=1,
)
check("a transient DISCOVERY failure does not un-retire (still one line, one probe)",
      len(_info(_brk_lines)) == 1 and _brk_polled.get("C0FEED") == 1,
      f"info={_info(_brk_lines)} polled={_brk_polled}")
check("...and the discovery failure itself still WATCH-ERRORs every cycle",
      len([ln for ln in _error(_brk_lines) if "discovery" in ln]) == 3,
      f"errors={_error(_brk_lines)}")

# === 16. api() RETRIES A CUT READ INSTEAD OF LOSING THE POLL ===================
# THE BUG THIS SECTION PINS. A large `conversations.history` body (a DM full of
# image messages, ~264 KB) can be cut mid-body by the far side closing the
# connection cleanly. `resp.read()` then raises
# `http.client.IncompleteRead(66316 bytes read, 197309 more expected)` - the cut
# lands at the client's ~64 KiB TCP receive window, so it is a property of the
# LINK, not of the body, and it recurs at the same offset across unrelated
# response sizes. Recorded live on a DM (D0BIG), twice in a freshly
# started process, while a direct fetch of the same URL from another process
# returned the whole 263,621-byte body in ~1.3 s.
#
# ⚠️ WHY THIS IS A FAKE RESPONSE AND NOT A LIVE CALL. The fault is a link-level
# event that cannot be provoked from a healthy link - 16 live large-body calls
# during the investigation all returned whole. A live test of this path would be
# green on every machine and could never fail for the reason its name claims, so
# the only honest instrument is a response object that raises on command. That
# also keeps this file offline and token-free like every section above it.
#
# ⚠️ IF THIS SECTION IS DELETED, the retry can be "simplified" back out of
# `api()` with nothing anywhere going red: the watcher would still work on a
# healthy link, and the regression would only appear as WATCH-ERROR lines on a
# degraded one, months later, read as a network problem rather than a code one.
_ok_body = json.dumps({"ok": True, "messages": [{"ts": "1.0", "user": "U1"}]}).encode()
_err_body = json.dumps({"ok": False, "error": "ratelimited"}).encode()


class _FakeResp:
    """One HTTP response. `read()` raises whatever `outcome` says, once."""

    def __init__(self, outcome):
        self._outcome = outcome

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if isinstance(self._outcome, BaseException):
            raise self._outcome
        return self._outcome


def _drive_api(outcomes, method="conversations.history"):
    """Run the REAL api() against a scripted sequence of response outcomes.

    Returns (result, exception, attempts, sleeps). Drives `_REAL_API`, NOT
    `w.api` - which sections above have long since replaced with their own
    fixture stubs. Patches only what api() reaches for (urlopen, the token
    path, the backoff sleep) and restores each, so no other section can
    inherit the stub.
    """
    calls = {"n": 0}
    sleeps = []

    def _fake_urlopen(req, timeout=None):
        i = calls["n"]
        calls["n"] += 1
        # Exhausting the script is a HARNESS fault, not a subject failure: it
        # means api() issued more requests than this case scripted.
        if i >= len(outcomes):
            raise AssertionError(
                f"api() issued {i + 1} requests; only {len(outcomes)} scripted")
        return _FakeResp(outcomes[i])

    _real_urlopen, _real_token, _real_sleep = (
        urllib.request.urlopen, w.TOKEN_FILE, time.sleep)
    _tok = tempfile.NamedTemporaryFile("w", suffix=".token", delete=False)
    _tok.write("fixture-token-not-real\n")
    _tok.close()
    urllib.request.urlopen = _fake_urlopen
    w.TOKEN_FILE = _tok.name
    time.sleep = lambda s: sleeps.append(s)
    try:
        return _REAL_API(method), None, calls["n"], sleeps
    except BaseException as e:  # noqa: BLE001 - the case under test IS the raise
        return None, e, calls["n"], sleeps
    finally:
        urllib.request.urlopen = _real_urlopen
        w.TOKEN_FILE = _real_token
        time.sleep = _real_sleep
        os.unlink(_tok.name)


# 16-REGIME CONTROL. ⚠️ Asserts the harness actually reaches api()'s read path
# before any check below is allowed to mean anything. Without it, a typo'd
# patch target, a token file api() could not open, or a signature change would
# make every case below raise or short-circuit identically to the failures they
# claim to detect - i.e. the section would be measuring its own plumbing and
# reporting the comfortable answer. A clean body must parse, in EXACTLY one
# request, with no sleep.
_ctl_res, _ctl_exc, _ctl_n, _ctl_sleeps = _drive_api([_ok_body])
check("16-CONTROL: a whole body parses through the real api(), one request, no backoff",
      _ctl_exc is None and _ctl_res == json.loads(_ok_body)
      and _ctl_n == 1 and _ctl_sleeps == [],
      f"exc={_ctl_exc!r} n={_ctl_n} sleeps={_ctl_sleeps}")

# 16-CONSTANT CONTROL. ⚠️ 16b below asserts "attempts == w._READ_ATTEMPTS" so
# that raising the budget does not red it. That form is vacuously true if the
# budget is 1 - which is a watcher with NO retry, the exact regression this
# section exists to catch. Pin the budget as a retry budget, here, once.
# ⚠️ `getattr`, not `w._READ_ATTEMPTS`: on a watch.py with the retry removed the
# attribute is gone, and an AttributeError here would ABORT the section - the
# third outcome, "never actually ran", wearing the costume of a crash rather
# than reporting the failure each remaining check was written to report.
_BUDGET = getattr(w, "_READ_ATTEMPTS", None)
check("16-CONTROL: the read budget is a RETRY budget (>= 2 attempts)",
      isinstance(_BUDGET, int) and _BUDGET >= 2,
      f"_READ_ATTEMPTS={_BUDGET!r}")

# 16a. THE BUG. Two cut reads then a whole one: api() returns the parsed body.
#      On the unfixed code this raises the first IncompleteRead straight out of
#      api(), the caller's poll is lost, and main() prints one WATCH-ERROR.
_cut = lambda: http.client.IncompleteRead(b"x" * 66316, 197309)
_res, _exc, _n, _sl = _drive_api([_cut(), _cut(), _ok_body])
check("16a. two IncompleteReads then success: api() returns the body",
      _exc is None and _res == json.loads(_ok_body),
      f"exc={_exc!r} res={_res!r}")
check("16a. ...having issued exactly 3 requests, with a backoff between them",
      _n == 3 and len(_sl) == 2 and all(x > 0 for x in _sl) and _sl[1] > _sl[0],
      f"n={_n} sleeps={_sl}")

# 16a-ii. THE OTHER TWO RETRYABLE CLASSES, each on its own. A reset and a read
#         that outran the timeout are the same event seen differently by the
#         kernel; a retry set that covers only IncompleteRead would still lose
#         those polls, and 16a alone cannot see that.
for _name, _err in (("ConnectionResetError", ConnectionResetError(104, "reset")),
                    ("TimeoutError (socket.timeout)", TimeoutError("timed out"))):
    _r, _e, _nn, _ = _drive_api([_err, _ok_body])
    check(f"16a-ii. {_name} is retried too",
          _e is None and _r == json.loads(_ok_body) and _nn == 2,
          f"exc={_e!r} n={_nn}")

# 16b. TEETH - A PERSISTENT FAULT STILL REACHES THE OPERATOR. The retry must
#      give up and re-raise the ORIGINAL exception class, so main()'s
#      per-conversation WATCH-ERROR guard fires. A version
#      that swallowed the error (returned {} or an empty message list) would
#      leave the watcher ALIVE AND SILENT - a broken read indistinguishable
#      from a quiet conversation, which is the worst state this watcher has.
_res_b, _exc_b, _n_b, _ = _drive_api([_cut() for _ in range(_BUDGET or 1)])
check("16b. a persistent cut read still raises IncompleteRead (WATCH-ERROR fires)",
      isinstance(_exc_b, http.client.IncompleteRead) and _res_b is None,
      f"exc={_exc_b!r} res={_res_b!r}")
check("16b. ...after exactly the read budget, not forever",
      _n_b == _BUDGET, f"n={_n_b} budget={_BUDGET}")

# 16c. A SLACK-LEVEL ERROR IS AN ANSWER, NOT A FAILED READ, and must NOT be
#      retried. Re-issuing `ok:false` would triple the request rate on exactly
#      the condition where that is worst (`ratelimited`), and would triple the
#      probe counts section 15's retirement guard is built on. The whole
#      scripted sequence is ONE response, so a retry here raises the harness's
#      own AssertionError rather than passing quietly.
_res_c, _exc_c, _n_c, _ = _drive_api([_err_body])
check("16c. ok:false raises SlackApiError on the FIRST request, no retry",
      isinstance(_exc_c, w.SlackApiError) and _exc_c.code == "ratelimited" and _n_c == 1,
      f"exc={_exc_c!r} n={_n_c}")

# 16d. THE PARTIAL BODY IS NEVER USED. `IncompleteRead.partial` holds the bytes
#      that did arrive: at the measured cut that is 66,316 bytes of a 263,621
#      byte body, i.e. a message list with a quarter of the messages and no
#      closing brace. The tempting "salvage what arrived" version of this fix
#      would hand that to json.loads - and on the day it happened to parse it
#      would deliver a TRUNCATED history, advance the cursor past what it never
#      saw, and lose the rest permanently with nothing logged. That is strictly
#      worse than a WATCH-ERROR.
#      ⚠️ This case is measured with a partial that is VALID JSON on its own,
#      because a partial of invalid JSON (16a's) would raise on any salvage
#      attempt and so cannot tell a salvaging api() from a correct one.
_partial_ok = json.dumps({"ok": True, "messages": [{"ts": "0.1", "user": "PARTIAL"}]}).encode()
_res_d, _exc_d, _n_d, _ = _drive_api([http.client.IncompleteRead(_partial_ok, 197309),
                                      _ok_body])
check("16d. a cut read whose partial parses is still discarded and re-issued",
      _exc_d is None and _res_d == json.loads(_ok_body) and _n_d == 2,
      f"exc={_exc_d!r} res={_res_d!r} n={_n_d}")


# === 17. THE SWEEP IN main(): CADENCE, STAGGER, ISOLATION, CONFIG ================
# The sweep is what reads threads whose parent is off the poll's page, so a
# sweep that never runs leaves the watcher exactly as deaf as the one-page poll
# was - and nothing in the poll's own output would say so. These cases drive
# main()'s REAL loop (section 15's driver) with the sweep recorded, so each
# verdict carries positive evidence that the sweep was reached.
import re as _re
import urllib.error

_S_CHANS = {"C_S1": "one", "C_S2": "two", "C_S3": "three", "C_S4": "four"}
_S_DMS = {"D_S5": "U0GRACE"}

# 17a. CADENCE AND STAGGER. Every conversation is swept once per SWEEP_EVERY
#      polls - and not all on the same poll, because the sweep is the one burst
#      of extra history pages the watcher makes, and a burst that lands for
#      every conversation at once is the shape that meets the rate limit.
_sw = []
_lines, _polled = _drive_main(6, _S_CHANS, _S_DMS, sweeps=_sw, sweep_every=3)
_per = {cid: sum(1 for c, _p in _sw if c == cid) for cid in [*_S_CHANS, *_S_DMS]}
check("17a. POSITIVE EVIDENCE: the loop polled every conversation six times",
      _polled == {cid: 6 for cid in [*_S_CHANS, *_S_DMS]}, f"polled={_polled}")
check("17a. every conversation, DMs included, is swept once per SWEEP_EVERY polls",
      _per == {cid: 2 for cid in _per}, f"sweeps per conversation={_per} log={_sw}")
# The PHASE (poll index mod SWEEP_EVERY), not the poll index: without a
# stagger every conversation still sweeps on polls 0 and 3, which is two
# distinct polls and one phase - the burst this check exists to catch.
check("17a. the sweeps are staggered across phases, not all on one poll",
      len({p % 3 for _c, p in _sw}) > 1, f"sweep (conversation, poll)={sorted(_sw)}")

# 17b. `--once` (the smoke test) sweeps EVERY conversation, whatever its phase,
#      so a one-shot run exercises the sweep instead of skipping it by luck.
_sw = []
_lines, _polled = _drive_main(1, _S_CHANS, _S_DMS, sweeps=_sw, sweep_every=1000, once=True)
check("17b. --once sweeps every conversation exactly once",
      sorted(c for c, _p in _sw) == sorted([*_S_CHANS, *_S_DMS]), f"sweeps={_sw}")

# 17c. A SWEEP THAT FAILS IS ISOLATED. It costs one `WATCH-ERROR sweep ...` line
#      per failed sweep, never the conversation's poll, never a retirement - a
#      sweep error is not evidence the conversation is gone, because the poll of
#      that same conversation answered a moment earlier - and the state is saved
#      after it, so any cursor the sweep advanced before failing is kept.
_429 = lambda: urllib.error.HTTPError("https://slack.com/api/conversations.history", 429,
                                      "Too Many Requests", {}, None)
_gone = lambda: w.SlackApiError("conversations.history", "channel_not_found")
_sw, _saves = [], []
try:
    _lines, _polled = _drive_main(3, {"C_RL": "busy"}, {"D_GONE": "U0GRACE"}, sweeps=_sw,
                                  sweep_every=1, sweep_fail={"C_RL": _429, "D_GONE": _gone},
                                  saves=_saves)
    _escaped = None
except Exception as e:  # noqa: BLE001 - an escape IS the failure being measured
    _lines, _polled, _escaped = [], {}, e
check("17c. a sweep error never escapes main() (it would end the watcher)",
      _escaped is None, f"escaped={_escaped!r}")
_sweep_err = [ln for ln in _error(_lines) if ln.startswith("WATCH-ERROR sweep")]
check("17c. POSITIVE EVIDENCE: both conversations were swept on every poll",
      sorted(_sw) == sorted([(c, p) for c in ("C_RL", "D_GONE") for p in range(3)]),
      f"sweeps={_sw}")
check("17c. each failed sweep is ONE `WATCH-ERROR sweep` line naming the conversation",
      len(_sweep_err) == 6
      and sum("#busy" in ln for ln in _sweep_err) == 3
      and sum("DM D_GONE" in ln for ln in _sweep_err) == 3, f"lines={_lines}")
check("17c. a failed sweep never retires the conversation and never stops its poll",
      not _info(_lines) and _polled == {"C_RL": 3, "D_GONE": 3},
      f"info={_info(_lines)} polled={_polled}")
check("17c. the state is saved after every sweep, failed or not (one save per poll + one per sweep)",
      len(_saves) == 12, f"saves={len(_saves)}")

# 17d. THE FOLLOWER STILL DROPS A 429, and still passes every other sweep error.
#      The follower's filter is the default in transport.json (`watch.follow_include`),
#      read from there rather than copied here: a copy would keep passing after the
#      real filter changed.
_inc_err = "not a non-empty string"
try:
    with open(os.path.join(os.path.dirname(_SCRIPT), "transport.json")) as _tf:
        _inc = _json.load(_tf)["watch"]["follow_include"]
except (OSError, ValueError, KeyError, TypeError) as _te:
    _inc = None
    _inc_err = f"{type(_te).__name__}: {_te}"
if not isinstance(_inc, str) or not _inc:
    check("17d. the follower's default filter is readable from transport.json", False,
          f"watch.follow_include unreadable ({_inc_err}: {_inc!r}) - "
          f"cannot measure, NO VERDICT on 17d")
else:
    _flt = _re.compile(_inc)
    _l429 = [ln for ln in _sweep_err if "429" in ln]
    _lgone = [ln for ln in _sweep_err if "channel_not_found" in ln]
    check("17d. a 429 sweep line is dropped by the follower, like a per-conversation 429",
          _l429 and not any(_flt.search(ln) for ln in _l429), f"429 lines={_l429}")
    check("17d. a non-429 sweep error still reaches the session",
          _lgone and all(_flt.search(ln) for ln in _lgone), f"lines={_lgone}")

# 17e. A FAILED POLL SKIPS THAT CONVERSATION'S SWEEP for the cycle: the sweep
#      reads from the edge the poll's page reached, and a poll that raised
#      reached nothing.
_sw = []
_lines, _polled = _drive_main(2, {"C_OK": "ok", "C_BAD": "bad"}, {}, sweeps=_sw,
                              sweep_every=1, fail={"C_BAD": lambda: TimeoutError("timed out")})
check("17e. a conversation whose poll failed is not swept in that cycle; the others are",
      _polled == {"C_OK": 2, "C_BAD": 2} and sorted(_sw) == [("C_OK", 0), ("C_OK", 1)],
      f"polled={_polled} sweeps={_sw}")

# 17f. THE CADENCE IS ONE CONFIG VALUE: `poll.sweep_secs`, default 300, with
#      SLACK_WATCH_SWEEP_SECS outranking it like every other poll tunable, and
#      SWEEP_EVERY derived from it and the poll interval.
#      The fixture value differs from the default, so "read from the config" and
#      "fell back to the default" cannot both pass this check.
_swcfg = _json.loads(_json.dumps(_BASE_CFG))
_swcfg.setdefault("poll", {}).update(poll_secs=5, sweep_secs=150)
_rc, _out, _err = _run_with_cfg(_swcfg, "print(m.SWEEP_SECS, m.SWEEP_EVERY)")
check("17f. poll.sweep_secs is read from the config and SWEEP_EVERY derived from it",
      _rc == 0 and _out == "150.0 30", f"rc={_rc} out={_out!r} err={_err[-300:]!r}")
_rc, _out, _err = _run_with_cfg(_swcfg, "print(m.SWEEP_SECS)",
                                env_extra={"SLACK_WATCH_SWEEP_SECS": "120"})
check("17f. SLACK_WATCH_SWEEP_SECS outranks the config", _rc == 0 and _out == "120.0",
      f"rc={_rc} out={_out!r} err={_err[-300:]!r}")
_rc, _out, _err = _run_with_cfg(_nopoll, "print(m.SWEEP_SECS, m.SWEEP_EVERY)")
check("17f. with no poll block the sweep defaults to 300 s (60 polls at the 5 s default)",
      _rc == 0 and _out == "300.0 60", f"rc={_rc} out={_out!r} err={_err[-300:]!r}")

# 17g. THE WINDOW HAS ONE SPELLING. Seven days is a rule the poll's cap, the
#      sweep's history read and the tracked-thread test all apply; a second
#      spelling of it is a second rule waiting to disagree with the first.
_wsrc = open(_SCRIPT).read()
_spellings = _re.findall(r"604800|7\s*\*\s*24\s*\*\s*3600|7\s*\*\s*86400|7\s*\*\s*24\s*\*\s*60\s*\*\s*60",
                         _wsrc)
check("17g. the 7-day window is written exactly once, as WINDOW_SECS",
      getattr(w, "WINDOW_SECS", None) == 7 * 86400 and len(_spellings) == 1,
      f"WINDOW_SECS={getattr(w, 'WINDOW_SECS', None)} spellings={_spellings}")


# 17h. A SWEEP IN PROGRESS CONTINUES ON THE NEXT POLL, due or not, and the next
#      sweep starts only at a due poll after it completes. In the loop every
#      sweep of one poll is handed the SAME budget, fresh each poll at
#      SWEEP_BUDGET calls - one budget for all conversations, so sweeps in
#      progress together cannot stack; under --once none, so the smoke test
#      sweeps to completion.
import zlib as _zlib
_rc_id = "C_RES"
_p0 = (-_zlib.crc32(_rc_id.encode())) % 4      # the first poll this id is due at, SWEEP_EVERY=4
_sw, _pg = [], []
_lines, _polled = _drive_main(_p0 + 6, {_rc_id: "res"}, {}, sweeps=_sw, sweep_every=4,
                              sweep_unfinished={_rc_id: 2}, sweep_pages=_pg)
check("17h. an unfinished sweep continues on the following polls; the next starts at its due poll",
      [p for _c, p in _sw] == [_p0, _p0 + 1, _p0 + 2, _p0 + 4],
      f"first due poll={_p0} sweep polls={[p for _c, p in _sw]}")
_pg = []
_drive_main(3, {"C_B1": "one", "C_B2": "two"}, {"D_B3": "U0GRACE"}, sweeps=[], sweep_every=1,
            sweep_pages=_pg)
_by_poll = {}
for _poll_i, _b in _pg:
    _by_poll.setdefault(_poll_i, []).append(_b)
_want_left = getattr(w, "SWEEP_BUDGET", "<no SWEEP_BUDGET>")
check("17h. every sweep of one poll shares ONE budget, fresh each poll at SWEEP_BUDGET calls",
      sorted(_by_poll) == [0, 1, 2]
      and all(len(v) == 3 and all(b is v[0] for b in v) and isinstance(v[0], dict)
              and v[0].get("left") == _want_left for v in _by_poll.values())
      and len({id(v[0]) for v in _by_poll.values()}) == 3,
      f"budgets by poll={_by_poll}")
_pg = []
_drive_main(1, {_rc_id: "res"}, {}, sweeps=[], sweep_every=1000, once=True, sweep_pages=_pg)
check("17h. --once hands the sweep no budget, so it runs to completion",
      [b for _i, b in _pg] == [None], f"budgets={_pg}")

# 17h-b. A FAILED SWEEP RESUMES ON THE NEXT POLL ONLY AFTER A RATE LIMIT. A
#      rate limit clears by itself and its line is filtered, so the position is
#      kept; any other failure drops it and waits for the next due poll -
#      resuming every poll after a fault that does not clear would be a non-429
#      line every poll, the flood that stops the follower's Monitor.
def _fail_first(make):
    n = {"k": 0}

    def factory():
        n["k"] += 1
        return make() if n["k"] == 1 else None
    return factory


for _label, _make, _want in (
        ("a rate limit", lambda: urllib.error.HTTPError(
            "https://slack.com/api/conversations.history", 429, "Too Many Requests", {}, None),
         [_p0, _p0 + 1, _p0 + 4]),
        ("any other failure", lambda: w.SlackApiError("conversations.history", "invalid_cursor"),
         [_p0, _p0 + 4])):
    _sw = []
    try:
        _drive_main(_p0 + 6, {_rc_id: "res"}, {}, sweeps=_sw, sweep_every=4,
                    sweep_fail={_rc_id: _fail_first(_make)})
        _hb_exc = None
    except Exception as e:  # noqa: BLE001 - an escape from main() is the failure being measured
        _hb_exc = e
    check(f"17h-b. after {_label} the sweep "
          + ("resumes on the next poll" if len(_want) == 3 else "waits for its next due poll"),
          _hb_exc is None and [p for _c, p in _sw] == _want,
          f"exc={_hb_exc!r} first due poll={_p0} sweep polls={[p for _c, p in _sw]}")

# 17h-c. A SWEEP IN PROGRESS IS FORGOTTEN WHEN ITS CONVERSATION LEAVES
#      DISCOVERY: when the conversation comes back it is a new conversation as
#      far as the process knows, and its next sweep starts at its next due poll.
_pr_id = next(f"C_PR{i}" for i in range(1000) if _zlib.crc32(f"C_PR{i}".encode()) % 7 == 0)
# The middle discovery is NOT empty: an empty one keeps the last known set
# (main() treats it as a failed discovery), which would never remove anything.
_sw = []
_lines, _polled = _drive_main(6, lambda n: {"C_OTHER": "other"} if n == 1 else {_pr_id: "pr"}, {},
                              sweeps=_sw, sweep_every=7, sweep_unfinished={_pr_id: 10 ** 6},
                              rediscover_every=2)
check("17h-c. POSITIVE EVIDENCE: the conversation left discovery for two polls and came back",
      _polled.get(_pr_id) == 4 and _polled.get("C_OTHER") == 2, f"polled={_polled}")
check("17h-c. a sweep in progress does not continue after its conversation left discovery and returned",
      [p for c, p in _sw if c == _pr_id] == [0, 1], f"sweep polls={[(c, p) for c, p in _sw]}")

# 17l. A SATURATED BUDGET STILL REACHES EVERY CONVERSATION. The budget is taken
#      first-come, so five conversations whose sweeps never finish and take the
#      whole budget whenever they get any are the worst case: in a fixed order
#      the first would take it every poll and the rest would never sweep. The
#      order rotates every poll, so within five polls every one gets calls.
_greedy = []
_drive_main(5, {"C_G1": "g1", "C_G2": "g2", "C_G3": "g3", "C_G4": "g4"}, {"D_G5": "U0GRACE"},
            sweep_every=1, sweep_greedy=_greedy)
check("17l. POSITIVE EVIDENCE: all five conversations reached the sweep on all five polls",
      len(_greedy) == 25, f"sweep calls={len(_greedy)}")
check("17l. with the budget saturated, every conversation's sweep gets calls within five polls",
      {c for c, _p, left in _greedy if left} == {"C_G1", "C_G2", "C_G3", "C_G4", "D_G5"},
      f"conversations that got calls={sorted({c for c, _p, left in _greedy if left})}")

# 17i. A POLL THAT RAISES STILL SAVES. The cursors move message by message, so
#      a failed poll's state records what it delivered; unsaved, a restart
#      before the next good poll would deliver all of it again. A state that is
#      still EMPTY - a first sight that failed before deciding anything - is
#      not saved, so a conversation never polled successfully leaves no file.
_saves = []
_lines, _polled = _drive_main(2, {"C_OK2": "ok", "C_BAD2": "bad", "C_NEW2": "new"}, {},
                              fail={"C_BAD2": lambda: TimeoutError("timed out"),
                                    "C_NEW2": lambda: TimeoutError("timed out")},
                              saves=_saves, sweep_every=1000, empty_states={"C_NEW2"})
check("17i. POSITIVE EVIDENCE: all three conversations were polled twice",
      _polled == {"C_OK2": 2, "C_BAD2": 2, "C_NEW2": 2}, f"polled={_polled}")
check("17i. a poll that raised still saved its state, once per poll",
      _saves.count("C_BAD2") == 2, f"saves={_saves}")
check("17i. a failed first sight leaves no cursor file",
      _saves.count("C_NEW2") == 0, f"saves={_saves}")

# 17j. A SIGTERM MID-POLL SAVES THE STATE AND THEN DIES BY THE SIGNAL. SIGTERM's
#      default action ends the process without running any `finally`, so the
#      cursors a poll in flight had advanced - its lines already printed - would
#      be lost and printed again after the restart. And the process must still
#      end BY the signal, never with exit 0: the service restarts a watcher that
#      died by a signal and treats exit 0 as a deliberate stop (the WATCH-GUARD
#      refusals), so an exit 0 would leave it down after an ad-hoc kill.
#      Measured on a REAL process with a REAL signal through the real entry point
#      `run()`: a poll that blocks, a SIGTERM while it does, then the exit status
#      and whether save_state ran.
#      ⚠️ NEGATIVE CONTROL first: the same run with the handler suppressed must die
#      by the signal WITHOUT saving - "saved" is the one thing that separates the
#      two runs. If the control saves, or the poll was never reached, the
#      instrument is not measuring the handler: NO VERDICT.
#      ⚠️ The poll's "started" marker is a DIRECTORY (os.makedirs, idempotent for
#      a watcher that polls again), never a file written through open(). The
#      parent signals the moment the marker EXISTS, and open(p, 'w').write(..)
#      makes the file exist at open() but writes it later, in the file object's
#      finalizer, whose flush runs pending signal handlers. A SIGTERM landing
#      there raises Terminated INSIDE a finalizer, where CPython prints
#      "Exception ignored while finalizing file" and drops it: the child sleeps
#      on, the parent's wait times out, and the check reds as (reached, rc,
#      saved) = (True, 'timeout', False) with the watcher behaving correctly.
#      The window is microseconds wide, so only a child descheduled inside it -
#      a loaded runner - hits it. Making a directory is one system call and
#      leaves no object to finalize: once the marker exists, nothing between it
#      and the blocking sleep can swallow the signal. Measured on CPython 3.14
#      with an LD_PRELOAD shim holding every write() to a path ending in
#      /started for 2 s: the file-marker form reds 3 of 3 with exactly that
#      message, this form passes 3 of 3.
import signal as _signal


def _sigterm_run(install_handler):
    with tempfile.TemporaryDirectory() as d:
        cfg_path = os.path.join(d, "cfg.json")
        with open(cfg_path, "w") as f:
            _json.dump(_BASE_CFG, f)
        started, saved = os.path.join(d, "started"), os.path.join(d, "saved")
        suppress = "" if install_handler else \
            "m.signal = types.SimpleNamespace(signal=lambda *a: None, SIGTERM=15)\n"
        code = (
            "import importlib.util, os, sys, time, types\n"
            f"s = importlib.util.spec_from_file_location('m', {_SCRIPT!r})\n"
            "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
            "m.assert_configured_workspace = lambda: None\n"
            "m.acquire_singleton_lock = lambda: None\n"
            "m.discover_channels = lambda *a, **k: {'C1': 'one'}\n"
            "m.discover_dms = lambda *a, **k: {}\n"
            "m.load_state = lambda cid: {'channel_ts': '1.0', 'baseline_ts': '1.0', "
            "'sweep_floor_ts': '1.0', 'threads': {}}\n"
            f"m.save_state = lambda cid, st: open({saved!r}, 'w').write('saved')\n"
            "def _blocking_poll(*a, **k):\n"
            f"    os.makedirs({started!r}, exist_ok=True)\n"
            "    time.sleep(60)\n"
            "m.poll_channel = _blocking_poll\n"
            + suppress +
            "sys.argv = ['watch.py']\n"
            "m.run()\n"
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("SLACK_WATCH_")}
        env["SLACK_WATCH_CONFIG"] = cfg_path
        proc = subprocess.Popen([sys.executable, "-c", code], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 20
        while not os.path.exists(started) and proc.poll() is None and time.time() < deadline:
            time.sleep(0.05)
        reached = os.path.exists(started)
        if reached:
            proc.send_signal(_signal.SIGTERM)
        try:
            rc = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = "timeout"
        return reached, rc, os.path.exists(saved), (proc.stderr.read() or "")[-300:]


_ctl = _sigterm_run(install_handler=False)
if not (_ctl[0] and _ctl[1] == -_signal.SIGTERM and not _ctl[2]):
    check("17j. a SIGTERM mid-poll saves the state, then the process dies by SIGTERM", False,
          f"NO VERDICT - the negative control did not die unsaved by the signal "
          f"(reached, rc, saved, stderr)={_ctl}")
else:
    _run = _sigterm_run(install_handler=True)
    check("17j. a SIGTERM mid-poll saves the state, then the process dies by SIGTERM",
          _run[0] and _run[1] == -_signal.SIGTERM and _run[2],
          f"(reached, rc, saved, stderr)={_run} control={_ctl}")

# 17j-b. The WATCH-GUARD refusal still EXITS 0 through the same entry point: it
#      is how a watcher that does not own the surface stops for good, and the
#      SIGTERM path must not have swallowed it.
with tempfile.TemporaryDirectory() as _gd:
    _gcfg = os.path.join(_gd, "cfg.json")
    with open(_gcfg, "w") as _f:
        _json.dump(_BASE_CFG, _f)
    _genv = {k: v for k, v in os.environ.items() if not k.startswith("SLACK_WATCH_")}
    _genv.update(SLACK_WATCH_CONFIG=_gcfg, CLAUDE_CONFIG_DIR=os.path.join(_gd, "not-the-owner"))
    _g = subprocess.run([sys.executable, "-c",
                         "import importlib.util, sys\n"
                         f"s = importlib.util.spec_from_file_location('m', {_SCRIPT!r})\n"
                         "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
                         "sys.argv = ['watch.py']\nm.run()\n"],
                        env=_genv, capture_output=True, text=True, timeout=30)
check("17j-b. a WATCH-GUARD refusal through run() still exits 0",
      _g.returncode == 0 and "WATCH-GUARD" in _g.stderr, f"rc={_g.returncode} stderr={_g.stderr[-200:]!r}")
check("17j-b. the script's own entry is run(), so a real start takes the SIGTERM path",
      open(_SCRIPT).read().rstrip().endswith('if __name__ == "__main__":\n    run()'),
      "the __main__ block must call run()")

# 17k. THE SWEEP BUDGET IS ONE CONFIG VALUE: `poll.sweep_budget`, default 3, with
#      SLACK_WATCH_SWEEP_BUDGET outranking it like every other poll tunable.
_bcfg = _json.loads(_json.dumps(_BASE_CFG))
_bcfg.setdefault("poll", {})["sweep_budget"] = 7
_rc, _out, _err = _run_with_cfg(_bcfg, "print(m.SWEEP_BUDGET)")
check("17k. poll.sweep_budget is read from the config", _rc == 0 and _out == "7",
      f"rc={_rc} out={_out!r} err={_err[-300:]!r}")
_rc, _out, _err = _run_with_cfg(_bcfg, "print(m.SWEEP_BUDGET)",
                                env_extra={"SLACK_WATCH_SWEEP_BUDGET": "5"})
check("17k. SLACK_WATCH_SWEEP_BUDGET outranks the config", _rc == 0 and _out == "5",
      f"rc={_rc} out={_out!r} err={_err[-300:]!r}")
_rc, _out, _err = _run_with_cfg(_nopoll, "print(m.SWEEP_BUDGET)")
check("17k. with no poll block the sweep budget defaults to 3", _rc == 0 and _out == "3",
      f"rc={_rc} out={_out!r} err={_err[-300:]!r}")

# 17m. A TOKEN FILE THAT CANNOT BE READ IS A CONFIG PROBLEM, NOT A CRASH. Both forms
#      (`--once`, and the daemon form a unit runs) must stop with ONE `WATCH-CONFIG`
#      line naming `token.path` and the path, before any Slack call, never with the
#      traceback the first api() call's open() raises. Under the unit a traceback is
#      a crash loop whose only line is `FileNotFoundError`; the example's own token
#      path holds `<agents-root>`/`<agent>`, which nothing substitutes, so this is the
#      first thing a literal copy of the example hits. The exit is the other
#      WATCH-CONFIG exits' (1, never 0 or 2): the unit keeps restarting it, so a token
#      written later is picked up with nothing else to do.
with tempfile.TemporaryDirectory() as _td:
    _tcfg = _json.loads(_json.dumps(_BASE_CFG))
    _tcfg["token"]["path"] = os.path.join(_td, "no-such-dir", "slack-bot.key")
    _tcfg["owner"]["claude_config_dir"] = os.path.join(_td, "owner")
    _tcfg["state"]["dir"] = os.path.join(_td, "state")
    with open(os.path.join(_td, "cfg.json"), "w") as _f:
        _json.dump(_tcfg, _f)
    _tenv = {**os.environ, "SLACK_WATCH_CONFIG": os.path.join(_td, "cfg.json"),
             "CLAUDE_CONFIG_DIR": os.path.join(_td, "owner")}
    for _argv in (["--once"], []):
        _form = "--once" if _argv else "the daemon form"
        _t = subprocess.run([sys.executable, _SCRIPT, *_argv], env=_tenv, capture_output=True,
                            text=True, timeout=30)
        _lines = _t.stderr.strip().splitlines()
        check(f"17m. {_form}: a missing token file exits with one WATCH-CONFIG line naming token.path and the path",
              len(_lines) == 1 and _lines[0].startswith("WATCH-CONFIG ") and "token.path" in _lines[0]
              and _tcfg["token"]["path"] in _lines[0] and _t.stdout == "",
              f"rc={_t.returncode} stderr={_t.stderr[-400:]!r}")
        check(f"17m. {_form}: ...with the other WATCH-CONFIG exits' status, so the unit retries it",
              _t.returncode == 1, f"rc={_t.returncode}")
    # Regime control: the daemon form above reached the token check, i.e. it passed
    # the owner guard and took the lock - so the line is not the guard's.
    check("17m. control: the daemon-form run held the owner's lock (it got past the guard)",
          os.path.exists(os.path.join(_td, "state", f"{_tcfg['state']['prefix']}.lock")),
          f"state dir={sorted(os.listdir(_td))}")
    # 17m-ii. THE OWNER GUARD AND THE LOCK ARE THE DAEMON FORM'S. `--once` is the
    #      smoke test that runs beside a live watcher, so it checks neither, and
    #      SKILL.md (Ownership) and INSTRUCTION ("After installing") say so. Under a
    #      config dir that is not the owner's, the daemon form refuses with
    #      WATCH-GUARD (exit 0) while `--once` goes on to the token check.
    _oenv = {**_tenv, "CLAUDE_CONFIG_DIR": os.path.join(_td, "not-the-owner")}
    _d = subprocess.run([sys.executable, _SCRIPT], env=_oenv, capture_output=True, text=True, timeout=30)
    _o = subprocess.run([sys.executable, _SCRIPT, "--once"], env=_oenv, capture_output=True, text=True,
                        timeout=30)
    check("17m-ii. a non-owner's daemon form exits 0 with WATCH-GUARD",
          _d.returncode == 0 and _d.stderr.startswith("WATCH-GUARD not the owning agent"),
          f"rc={_d.returncode} stderr={_d.stderr[-300:]!r}")
    check("17m-ii. a non-owner's --once is not guarded: it reaches the token check",
          _o.returncode == 1 and _o.stderr.startswith("WATCH-CONFIG ") and "WATCH-GUARD" not in _o.stderr,
          f"rc={_o.returncode} stderr={_o.stderr[-300:]!r}")


# === 17n/17o. THE REVIVAL SCAN IN main(): DELIVERY AND THE BUDGET ===============
# These drive main()'s REAL loop with the REAL poll_channel, sweep_channel and
# revive_channel against fakes - only discovery, the state files, the lock and
# the clock's sleep are stubbed - so a revival that exists but is never reached
# from main(), or is reached in the wrong order, reds here and nowhere else.
class _LiveClock(_Clock):
    """_Clock's bounded sleep with the REAL time: the 10y/10z fixtures are relative to now."""

    def time(self):
        return time.time()


class _SimClock(_Clock):
    """_Clock's bounded sleep with a SIMULATED time that starts at `now` and moves
    `step` seconds per poll, so a run can span hours or days of watcher time."""

    def __init__(self, polls, now, step):
        super().__init__(polls)
        self.now, self.step = now, step

    def time(self):
        return self.now

    def sleep(self, _secs):
        self.now += self.step
        super().sleep(_secs)


def _drive_live(polls, convs, sweep_every=1, once=False, revival=True, clock=None, emit=None):
    """Run main() `polls` times. `convs` maps a conversation id to (name, fake,
    state); each state is that conversation's file, loaded once and kept, as
    main() keeps it. Every Slack call is logged as (poll index, phase, id,
    method, params), the phase being "sweep" inside sweep_channel, "revival"
    inside revive_channel and "poll" otherwise. `revival=False` replaces
    revive_channel by a step that makes no call: the control run.
    `clock` replaces the real time (`_SimClock`); its sleep ends the run.
    `emit` replaces the REAL emit, which prints the SLACK lines.
    Returns (SLACK lines from the REAL emit, stderr lines, the call log)."""
    log, phase, clock = [], {"now": "poll"}, clock or _LiveClock(polls)

    def _api(method, **params):
        cid = params.get("channel")
        log.append((clock.polls, phase["now"], cid, method, dict(params)))
        return convs[cid][1](method, **params)

    def _tagged(fn, name):
        def run(*a, **k):
            phase["now"] = name
            try:
                return fn(*a, **k)
            finally:
                phase["now"] = "poll"
        return run

    names = ("discover_channels", "discover_dms", "load_state", "save_state",
             "assert_configured_workspace", "acquire_singleton_lock", "time", "SWEEP_EVERY",
             "api", "emit", "sweep_channel", "revive_channel")
    saved = {n: getattr(w, n, _ABSENT) for n in names}
    argv = sys.argv
    out, err = io.StringIO(), io.StringIO()
    try:
        w.discover_channels = lambda *_a, **_k: {cid: c[0] for cid, c in convs.items()}
        w.discover_dms = lambda *_a, **_k: {}
        w.load_state = lambda cid: convs[cid][2]
        w.save_state = lambda cid, st: None
        w.assert_configured_workspace = lambda: None
        w.acquire_singleton_lock = lambda: None
        w.time = clock
        w.SWEEP_EVERY = sweep_every
        w.api = _api
        w.emit = emit or _REAL_EMIT
        w.sweep_channel = _tagged(saved["sweep_channel"], "sweep")
        if saved["revive_channel"] is not _ABSENT:
            w.revive_channel = _tagged(saved["revive_channel"] if revival else (lambda *_a, **_k: True),
                                       "revival")
        sys.argv = ["watch.py", "--once"] if once else ["watch.py"]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                w.main()
            except _StopLoop:
                pass
    finally:
        for n, v in saved.items():
            if v is _ABSENT:
                if hasattr(w, n):
                    delattr(w, n)
            else:
                setattr(w, n, v)
        sys.argv = argv
    return out.getvalue().splitlines(), err.getvalue().splitlines(), log


# 17n. THE MEASURED CASE, END TO END. A post from three weeks ago, off the page
#      (60 newer posts above it), its thread last read two days after it. Then
#      three replies from a colleague - one tagging this bot - and this bot's
#      own answer among them. The daemon form, at the default budget, over
#      three polls: each of the three replies is delivered exactly once, as a
#      reply in its thread; the bot's own answer and the replies read long ago
#      are not. `--once` delivers the same three.
#      REGIME CONTROL, the bug's own shape: the poll's page does not hold the
#      parent, and on the first poll the poll and the 7-day sweep make no
#      replies call for that thread - the revival is what reads it.
_VP, _V_READ = _ago(24 * _DAY), _ago(22 * _DAY)
_V_NEW = [(_ago(900), "first new reply"), (_ago(600), f"<@{BOT}> second new reply, tagging the bot"),
          (_ago(300), "third new reply")]


def _v_conv():
    reps = [_msg(_ago(23 * _DAY), "already delivered"), _msg(_V_READ, "the last reply read"),
            _msg(_V_NEW[0][0], _V_NEW[0][1]), _msg(_V_NEW[1][0], _V_NEW[1][1]),
            _msg(_ago(500), "the bot answers in the thread", user=BOT), _msg(_V_NEW[2][0], _V_NEW[2][1])]
    fk = _FakeSlack(_CHATTER + [_msg(_VP, "a post from three weeks ago")], {_VP: reps})
    st = {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY), "sweep_floor_ts": _ago(10 * _DAY),
          "threads": {_VP: _V_READ}}
    return {"C_DEV": ("dev-team", fk, st)}


_V_LINES = [f"SLACK #dev-team reply in thread {_VP} [ts {ts}] Ada (U0ADA): {text}" for ts, text in _V_NEW]
_vconvs = _v_conv()
_vout, _verr, _vlog = _drive_live(3, _vconvs)
_v_page = [p for i, ph, c, m, p in _vlog if i == 0 and ph == "poll" and m == "conversations.history"]
_v_pages_held = _vconvs["C_DEV"][1].calls[0][2] if _vconvs["C_DEV"][1].calls else []
_v_first_replies = [(i, ph) for i, ph, c, m, p in _vlog if m == "conversations.replies" and p.get("ts") == _VP]
check("17n. REGIME CONTROL: the page does not hold the parent, and the first read of its thread is the revival's",
      _v_page and _VP not in _v_pages_held and _v_first_replies[:1] == [(0, "revival")],
      f"parent on page={_VP in _v_pages_held} replies calls (poll, phase)={_v_first_replies}")
_v_slack = [ln for ln in _vout if f"reply in thread {_VP}" in ln]
check("17n. the three new replies in a revived three-week-old thread are delivered, once each, in order",
      _v_slack == _V_LINES, f"lines={_v_slack}")
check("17n. ...and not the bot's own answer, nor the replies read long ago, and no error line",
      not any(t in ln for ln in _vout for t in ("the bot answers", "already delivered", "the last reply read"))
      and not [ln for ln in _verr if ln.startswith("WATCH-ERROR")], f"stdout={_vout} stderr={_verr}")
_vout1, _verr1, _ = _drive_live(1, _v_conv(), once=True)
check("17n. --once (the smoke test) delivers the same three lines",
      [ln for ln in _vout1 if f"reply in thread {_VP}" in ln] == _V_LINES, f"lines={_vout1} stderr={_verr1}")

# 17o. THE REVIVAL TAKES ONLY WHAT THE POLLS' SWEEPS LEFT. Two conversations
#      share the default budget for twelve polls, each due to sweep every fourth
#      (so no step waits a whole sweep period and ages - that is 17r):
#      "busy" has five tracked old-parent threads with cursors inside the window,
#      so every sweep of it costs six calls; "archive" has 450 posts between 10
#      and 83 days old, three revival pages and no threads, so its revival
#      changes no cursor any later sweep reads. The same run with the revival
#      replaced by a step that makes no call is the CONTROL: the sweeps' calls,
#      poll by poll, must be identical with and without it - the revival took
#      nothing a sweep would have used. Per poll, sweeps and revival together
#      stay within the budget, and no sweep call follows a revival call. Every
#      poll still reads each conversation's page. POSITIVE EVIDENCE: the
#      revival did make calls in the run, so "took nothing" is not "never ran".
def _o_convs():
    a_old = [_msg(_ago(10 * _DAY + 14000 * i), f"archive {i:03d}") for i in range(450)]
    fa = _FakeSlack(_CHATTER + a_old)
    sa = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {}}
    b_old = [_ago(10 * _DAY - i) for i in range(5)]
    fb = _FakeSlack(_CHATTER + [_msg(t, f"busy parent {i}") for i, t in enumerate(b_old)],
                    {t: [_msg(_ago(3 * _DAY), f"busy reply {i}")] for i, t in enumerate(b_old)})
    sb = {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
          "threads": {t: _ago(3 * _DAY) for t in b_old}}
    return {"C_ARCH": ("archive", fa, sa), "C_BUSY2": ("busy", fb, sb)}


def _by_poll(log, phases):
    out = {}
    for i, ph, c, m, p in log:
        if ph in phases:
            out.setdefault(i, []).append((ph, c, m, p.get("ts")))
    return out


_, _oerr, _olog = _drive_live(12, _o_convs(), sweep_every=4)
_, _cerr, _clog = _drive_live(12, _o_convs(), sweep_every=4, revival=False)
_o_sweeps = {i: [x[1:] for x in v] for i, v in _by_poll(_olog, {"sweep"}).items()}
_c_sweeps = {i: [x[1:] for x in v] for i, v in _by_poll(_clog, {"sweep"}).items()}
_o_both = _by_poll(_olog, {"sweep", "revival"})
_o_rev_calls = sum(1 for _i, ph, *_ in _olog if ph == "revival")
_o_budget = getattr(w, "SWEEP_BUDGET", 3)
check("17o. POSITIVE EVIDENCE: the revival made calls in the run, and the sweeps made calls in both runs",
      _o_rev_calls >= 1 and _o_sweeps and _c_sweeps,
      f"revival calls={_o_rev_calls} sweep polls={sorted(_o_sweeps)}/{sorted(_c_sweeps)}")
check("17o. the sweeps' calls, poll by poll, are identical with and without the revival",
      _o_sweeps == _c_sweeps, f"with={_o_sweeps} without={_c_sweeps}")
check("17o. per poll, sweeps and revival together stay within the one budget",
      all(len(v) <= _o_budget for v in _o_both.values()), f"calls per poll={ {i: len(v) for i, v in _o_both.items()} }")
check("17o. per poll, no sweep call follows a revival call",
      all([ph for ph, *_ in v] == sorted((ph for ph, *_ in v), key=lambda ph: ph == "revival")
          for v in _o_both.values()), f"phases per poll={ {i: [x[0] for x in v] for i, v in _o_both.items()} }")
_o_pages = [(i, c) for i, ph, c, m, p in _olog if ph == "poll" and p.get("limit") == 50]
check("17o. every poll still read each conversation's page",
      sorted(_o_pages) == sorted((i, c) for i in range(12) for c in ("C_ARCH", "C_BUSY2")),
      f"page calls={sorted(_o_pages)}")
check("17o. ...and neither run printed an error line",
      not [ln for ln in _oerr + _cerr if ln.startswith("WATCH-ERROR")], f"stderr={_oerr + _cerr}")


def _revival_pages(log):
    """(poll, latest) of every revival history call in a _drive_live log."""
    return [(i, p.get("latest")) for i, ph, c, m, p in log if ph == "revival" and m == "conversations.history"]


# 17p. main() WALKS THE SCAN ONE PAGE PER SWEEP, AND WRAPS. One conversation, 450
#      posts between 10 and 83 days old (three pages), a sweep due every poll and
#      budget left after it. Each completed sweep arms a step, and each step
#      reads exactly ONE page (REVIVAL_PAGES), below the last: the window edge,
#      then page one's oldest, then page two's, then - the horizon reached - the
#      window edge again. A main() that armed one step per process, or a step
#      that read on past its page, reds this. POSITIVE EVIDENCE: the sweep did
#      leave budget every poll (it is one call), so a missing page is the scan's.
_p_old = [_msg(_ago(10 * _DAY + 14000 * i), f"archive {i:03d}") for i in range(450)]
_pconv = {"C_WALK": ("archive", _FakeSlack(_CHATTER + _p_old),
                     {"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY), "sweep_floor_ts": _ago(_DAY),
                      "threads": {}})}
_, _perr, _plog = _drive_live(4, _pconv)
_p_sweep_calls = {i: sum(1 for j, ph, *_ in _plog if j == i and ph == "sweep") for i in range(4)}
_pp = _revival_pages(_plog)
check("17p. POSITIVE EVIDENCE: every poll's sweep made one call, leaving budget for the scan",
      _p_sweep_calls == {i: 1 for i in range(4)}, f"sweep calls per poll={_p_sweep_calls}")
check("17p. one revival page per poll, each below the last, wrapping to the window edge after the horizon",
      [i for i, _l in _pp] == [0, 1, 2, 3]
      and _pp[1][1] == _p_old[199]["ts"] and _pp[2][1] == _p_old[399]["ts"]
      and all(abs(float(_pp[k][1]) - (time.time() - _WINDOW)) < 600 for k in (0, 3)),
      f"revival pages (poll, latest)={_pp}")

# 17q. A REVIVAL STEP'S ERRORS FOLLOW THE SWEEP'S POLICY. Its first page is
#      refused. After a RATE LIMIT the step keeps its position and continues on
#      the next poll - no sweep is due then - and reads the revived thread on
#      it; after ANY OTHER error it is dropped and the next due sweep arms a new
#      one. Either way the error is one `WATCH-ERROR sweep` line, and the 429 one
#      carries `429` for the follower's filter. POSITIVE EVIDENCE: the refused
#      call was the revival's own first page.
class _RevivalRefused(_FakeSlack):
    """Refuses, once, the first history call that reaches past the window."""

    def __init__(self, *a, make, **k):
        super().__init__(*a, **k)
        self.make = make

    def __call__(self, method, **params):
        if (self.make and method == "conversations.history" and "latest" in params
                and float(params.get("oldest", 0)) < time.time() - 30 * _DAY):
            make, self.make = self.make, None
            self.calls.append((method, dict(params), "RAISED"))
            raise make()
        return super().__call__(method, **params)


_q_id = next(f"C_RQ{i}" for i in range(1000) if _zlib.crc32(f"C_RQ{i}".encode()) % 4 == 0)
_QP = _ago(20 * _DAY)
# Sweeps are due at polls 0 and 4. Kept after a 429, the step reads its page on
# poll 1; dropped after anything else, the next one is armed by poll 4's sweep.
for _label, _make, _want, _kept in (
        ("a rate limit", lambda: urllib.error.HTTPError(
            "https://slack.com/api/conversations.history", 429, "Too Many Requests", {}, None),
         [0, 1, 4], True),
        ("any other failure", lambda: w.SlackApiError("conversations.history", "internal_error"),
         [0, 4], False)):
    _qfk = _RevivalRefused(_CHATTER + [_msg(_QP, "old post")],
                           {_QP: [_msg(_ago(15 * _DAY), "q read"), _msg(_ago(60), "q new")]}, make=_make)
    _qconv = {_q_id: ("revive", _qfk, {"channel_ts": _NEWEST, "baseline_ts": _ago(60 * _DAY),
                                       "sweep_floor_ts": _ago(30 * _DAY), "threads": {_QP: _ago(15 * _DAY)}})}
    _qout, _qerr, _qlog = _drive_live(6, _qconv, sweep_every=4)
    _qpages = _revival_pages(_qlog)
    _qraised = [p for m, p, got in _qfk.calls if got == "RAISED"]
    _qlines = [ln for ln in _qerr if ln.startswith("WATCH-ERROR sweep")]
    check(f"17q. POSITIVE EVIDENCE ({_label}): the refused call was the revival's first page, on poll 0",
          len(_qraised) == 1 and _qpages[:1] and _qpages[0][0] == 0
          and _qpages[0][1] == _qraised[0].get("latest"), f"refused={_qraised} revival pages={_qpages}")
    check(f"17q. after {_label} the revival step "
          + ("keeps its position and continues on the next poll" if _kept else "waits for the next due sweep"),
          [i for i, _l in _qpages] == _want and len([ln for ln in _qout if "q new" in ln]) == 1,
          f"revival pages (poll, latest)={_qpages} lines={_qout}")
    check(f"17q. ...{_label} is one WATCH-ERROR sweep line" + (", carrying 429" if _kept else ""),
          len(_qlines) == 1 and ("429" in _qlines[0]) == _kept, f"stderr={_qerr}")


import bisect as _bisect


class _BigFake:
    """A large conversation served fast - bisect over a presorted list, not a
    sort per call - with _FakeSlack's semantics for what the loop asks: history
    newest-first under `latest`/`oldest` (both exclusive) paged by
    `next_cursor`; replies after `oldest`, the earliest first, `limit` a page.
    A reply is visible from its own ts on the clock, so replies can arrive
    during a run. Records (poll index, method, params) per call."""

    def __init__(self, clock, top, threads):
        self.clock = clock
        self.asc = sorted(top, key=float)
        self.keys = [float(t) for t in self.asc]
        self.threads = {p: sorted(r, key=float) for p, r in threads.items()}
        self.calls = []

    def _replies(self, ts):
        now = self.clock.time()
        return [r for r in self.threads.get(ts, ()) if float(r) <= now]

    def _msg(self, ts):
        m = {"ts": ts, "user": _HUMAN, "text": f"post {ts}"}
        reps = self._replies(ts)
        if reps:
            m.update(reply_count=len(reps), latest_reply=reps[-1])
        return m

    def __call__(self, method, **p):
        self.calls.append((self.clock.polls, method, dict(p)))
        if method == "conversations.history":
            if p.get("oldest") is not None and p.get("latest") is None:
                raise AssertionError("a call bounded by oldest alone is not modelled here")
            hi = _bisect.bisect_left(self.keys, float(p["latest"])) if p.get("latest") else len(self.keys)
            lo = _bisect.bisect_right(self.keys, float(p["oldest"])) if p.get("oldest") else 0
            seg = self.asc[lo:hi][::-1]
            start, limit = int(p.get("cursor") or 0), int(p.get("limit", 100))
            page, more = seg[start:start + limit], start + limit < len(seg)
            out = {"messages": [self._msg(t) for t in page], "has_more": more}
            if more:
                out["response_metadata"] = {"next_cursor": str(start + limit)}
            return out
        if method == "conversations.replies":
            reps = [r for r in self._replies(p["ts"]) if float(r) > float(p["oldest"])]
            page = reps[:int(p.get("limit", 50))]
            return {"messages": [self._msg(p["ts"])]
                    + [{"ts": r, "user": _HUMAN, "text": f"reply {r}"} for r in page],
                    "has_more": len(reps) > len(page)}
        raise AssertionError(f"unexpected api call {method} {p}")


# 17r. THE SCAN NEVER STARVES ITSELF FOR GOOD. Every thread the scan revives gets
#      a cursor inside the window, and the old-parent pass then spends a call on
#      it every sweep; with enough of them the sweeps take the whole budget every
#      poll. One conversation, N threads more than 9 days old each with one fresh
#      reply, 1,000 other posts back to 89 days, the default budget, the real
#      loop on a simulated clock. N=200 at a 5 s poll (a sweep every 60 polls) and
#      N=40 at a 30 s poll (every 10). A step the sweeps left without a call for a
#      sweep period runs FIRST: every reply is delivered, once, while inside the
#      window; the scan keeps moving to the end of the run; the per-poll ceiling
#      is unchanged; and the sweeps keep running, delayed, not starved.
#      REGIME CONTROL: the sweeps alone really did saturate the budget - the
#      saturation WATCH-INFO line was printed - which is the regime in which a
#      scan that only spent their leftover stopped (at 179 of 200 and 29 of 40),
#      and that line is rate-limited to one an hour of watcher time.
def _starve_run(n, poll_secs, polls):
    now = time.time()
    clock = _SimClock(polls, now, poll_secs)
    chatter = [f"{now - 60 - 30 * i:.6f}" for i in range(60)]
    filler = [f"{now - 8 * _DAY - i * (81 * _DAY / 1000):.6f}" for i in range(1000)]
    parents = [f"{now - 9 * _DAY - i * 20000 - 7:.6f}" for i in range(n)]
    fake = _BigFake(clock, chatter + filler + parents,
                    {p: [f"{now - 5000 + i:.6f}"] for i, p in enumerate(parents)})
    state = {"channel_ts": chatter[0], "baseline_ts": f"{now - 100 * _DAY:.6f}",
             "sweep_floor_ts": f"{now - 60 * _DAY:.6f}", "threads": {}}
    out, err, log = _drive_live(polls, {"C_STARVE": ("starve", fake, state)},
                                sweep_every=max(1, round(300 / poll_secs)), clock=clock)
    return now, parents, fake, out, err, log


for _n, _ps in ((200, 5), (40, 30)):
    _polls = 6000
    _now, _parents, _sfk, _sout, _serr, _slog = _starve_run(_n, _ps, _polls)
    _sgot = [ln.split("reply in thread ")[1].split(" ")[0] for ln in _sout if "reply in thread" in ln]
    _rev = [i for i, ph, c, m, p in _slog if ph == "revival" and m == "conversations.history"]
    _swp = [i for i, ph, *_ in _slog if ph == "sweep"]
    _per = {}
    for i, ph, *_ in _slog:
        if ph in ("sweep", "revival"):
            _per[i] = _per.get(i, 0) + 1
    _notes = [ln for ln in _serr if ln.startswith("WATCH-INFO sweeps found the whole budget")]
    _hours = _polls * _ps / 3600
    _tag = f"N={_n} at a {_ps} s poll"
    check(f"17r. REGIME CONTROL ({_tag}): the sweeps saturated the budget, announced at most once an hour",
          1 <= len(_notes) <= int(_hours) + 1, f"notes={len(_notes)} over {_hours:.1f} h: {_notes[:1]}")
    _sages = [ln.split("[late: posted ")[1].split(" ago]")[0] for ln in _sout if "[late: posted " in ln]
    check(f"17r. {_tag}: every reply is delivered, once each, while inside the window",
          sorted(_sgot) == sorted(_parents) and len(_sgot) == len(set(_sgot))
          and len(_sages) == len(_sgot) and all(a.endswith("h") or int(a[:-1]) < 7 for a in _sages),
          f"delivered {len(set(_sgot))}/{_n} lines={len(_sgot)} ages={sorted(set(_sages))}")
    check(f"17r. {_tag}: the scan keeps moving to the end of the run, and the sweeps keep running",
          bool(_rev) and max(_rev) >= _polls * 3 // 4 and bool(_swp) and max(_swp) >= _polls * 3 // 4,
          f"last revival call at poll {max(_rev) if _rev else None}, last sweep call at "
          f"{max(_swp) if _swp else None} of {_polls}")
    check(f"17r. {_tag}: sweeps and revival together never exceed the per-poll budget",
          max(_per.values()) <= getattr(w, "SWEEP_BUDGET", 3), f"max per poll={max(_per.values())}")
    check(f"17r. {_tag}: no error line", not [ln for ln in _serr if ln.startswith("WATCH-ERROR")],
          f"stderr={[ln for ln in _serr if ln.startswith('WATCH-ERROR')][:2]}")

# 17s. THE FIRST CYCLE AFTER ROLLOUT DELIVERS UP TO SEVEN DAYS OF MISSED REPLIES,
#      and is meant to: those are the replies the scan exists for. The state file
#      has the shape the watcher before the scan writes - no `revival_ts`, a
#      thread cursor 20 days old, the sweep floor it already has, 60 days back -
#      and a dark 30-day thread holds replies 8 days, 6 days, 3 days and one
#      hour old. The first cycle delivers the 6-day, 3-day and 1-hour ones, each
#      marked late, and not the 8-day one. REGIME CONTROL: the file round-trips
#      JSON with exactly the old keys.
_SP = _ago(30 * _DAY)
_s_reps = [(_ago(8 * _DAY), "eight days"), (_ago(6 * _DAY), "six days"), (_ago(3 * _DAY), "three days"),
           (_ago(3600 + 60), "one hour")]
_s_file = json.loads(json.dumps({"channel_ts": _NEWEST, "baseline_ts": _ago(120 * _DAY),
                                 "sweep_floor_ts": _ago(60 * _DAY), "threads": {_SP: _ago(20 * _DAY)}}))
check("17s. REGIME CONTROL: the state file has the old shape, no revival_ts",
      set(_s_file) == {"channel_ts", "baseline_ts", "sweep_floor_ts", "threads"})
_sfk2 = _FakeSlack(_CHATTER + [_msg(_SP, "a post from a month ago")],
                   {_SP: [_msg(_ago(20 * _DAY), "read long ago")] + [_msg(t, x) for t, x in _s_reps]})
_s2out, _s2err, _ = _drive_live(2, {"C_ROLL": ("rollout", _sfk2, _s_file)})
_s2 = [ln for ln in _s2out if f"reply in thread {_SP}" in ln]
check("17s. the first cycle delivers the 6-day, 3-day and 1-hour replies, each marked late, and not the 8-day one",
      [ln.split("Ada (U0ADA): ")[1] for ln in _s2]
      == ["[late: posted 6d ago] six days", "[late: posted 3d ago] three days", "[late: posted 1h ago] one hour"],
      f"lines={_s2} stderr={_s2err}")

# 17t. AN ARMED STEP IS NEVER REPLACED BY A LATER SWEEP. Sweeps complete every
#      poll; the revival step never finishes. Every poll hands the step the SAME
#      position: a re-armed one would drop its pending threads, re-read its page,
#      and reset the polls it has waited, so the aging (17r) would never fire.
#      POSITIVE EVIDENCE: the step ran on every poll.
_tlog = []
_drive_main(4, {"C_ARM": "arm"}, {}, sweeps=[], sweep_every=1, revive_log=_tlog)
check("17t. POSITIVE EVIDENCE: the revival step ran on every poll",
      [i for _c, i, _p in _tlog] == [0, 1, 2, 3], f"steps={[(c, i) for c, i, _p in _tlog]}")
check("17t. every poll hands the armed step the same position",
      len({id(p) for _c, _i, p in _tlog}) == 1, f"positions={len({id(p) for _c, _i, p in _tlog})}")


# === 17u-17x. THE PACING, THE REVIVAL'S COUPLING, THE TOP SPENDERS, LONG SWEEPS ==
# The measured shape: a bot feed of about 2,000 top-level messages a week - ten
# history pages of 200 that its sweep re-reads to learn which parents'
# `latest_reply` moved - beside smaller conversations, a 30 s poll and the
# default budget of 3: 30 budgeted calls a sweep period. The fixture, 23
# conversations, each shape a real one:
#   the feed  2,000 posts inside the window and 450 between 10 and 83 days old;
#             40 replies arrive during the run under parents off its page.
#   mid       500 posts in the last three days: three history pages a sweep, and
#             a revival step that reads one (empty) page.
#   read-NN   (12) a page reaching past the horizon and one quiet tracked thread
#             under an older parent: one replies call a sweep, no revival call.
#   costly-NN (6) a page reaching past the window, not the horizon: no sweep call,
#             one revival page a completed sweep.
#   free-NN   (3) a page reaching past the horizon: nothing to read.
# Demand a period with every sweep read whole every period: 10 + 1 (the feed) +
# 3 + 1 (mid) + 12 + 6 = 33 of 30. Paced - at most 3 history pages a sweep period
# in the poll's regular steps - the feed's capped steps take 3 + 0.25 + 4 + 12 + 6 =
# 25.25 a period, and its sweep reads past the cap with what each poll leaves. The
# real loop on a simulated clock, 240 polls (two hours of watcher time); the
# CONTROL run lifts the page cap.
import random as _random
import types as _types

_PZ_READ = [f"C_SR{k:02d}" for k in range(12)]
_PZ_COSTLY = [f"C_SC{k:02d}" for k in range(6)]
_PZ_FREE = [f"C_SF{k:02d}" for k in range(3)]
_PZ_SMALL = _PZ_READ + _PZ_COSTLY + _PZ_FREE
_PZ_POLLS = 240
_PZ_EVERY = 10   # SWEEP_EVERY at a 30 s poll and the default 300 s sweep
_PZ_BOUND = (-(-10 // 3) + 1) * 300   # the feed's ceil(N / budget) periods, plus one for the polls it needs
_PZ_HEAD = "WATCH-INFO sweeps found the whole budget"


def _pz_convs(clock, bursts=(), only=None, big=0, feed_replies=40, span=_PZ_POLLS * 30, busy=False, big2=0):
    """The fixture at `clock`'s now: (convs, the feed's replies as (parent, reply
    ts)). `bursts` lands 45 replies at each given time under mid's off-page
    parents; `only` keeps those conversations; `big` adds C_BIG, a window of that
    many history pages; `feed_replies` arrive in the feed over the first `span`
    seconds less half an hour; `busy` makes every small conversation one whose
    sweep reads a history page and whose revival step reads one."""
    now, rnd = clock.now, _random.Random(17)
    floors = {"baseline_ts": f"{now - 120 * _DAY:.6f}", "sweep_floor_ts": f"{now - 60 * _DAY:.6f}"}
    feed = [f"{now - 60 - i * (6.5 * _DAY / 2000):.6f}" for i in range(2000)]
    old = [f"{now - 10 * _DAY - i * 14000:.6f}" for i in range(450)]
    sched, threads = [], {}
    for _ in range(feed_replies):
        p, t = rnd.choice(feed[60:1900]), f"{now + rnd.uniform(60, span - 1800):.6f}"
        threads.setdefault(p, []).append(t)
        sched.append((p, t))
    convs = {"C_FEED": ("bot-feed", _BigFake(clock, feed + old, threads),
                        {"channel_ts": feed[0], **floors, "threads": {}})}
    mid = [f"{now - 60 - i * (3 * _DAY / 500):.6f}" for i in range(500)]
    mid_threads = {}
    for at in bursts:
        for p in rnd.sample(mid[60:], 45):
            mid_threads.setdefault(p, []).append(f"{at + rnd.uniform(0, 60):.6f}")
    convs["C_MID"] = ("mid", _BigFake(clock, mid, mid_threads), {"channel_ts": mid[0], **floors, "threads": {}})
    recent = [f"{now - 60 - 30 * i:.6f}" for i in range(49)]
    parent, reply = f"{now - 120 * _DAY:.6f}", f"{now - 2 * _DAY:.6f}"
    for k, cid in enumerate(_PZ_SMALL):
        if busy:
            name, top, thr, st = f"busy-{k:02d}", [f"{now - 90 - i * (3 * _DAY / 60) - k:.6f}" for i in range(60)], \
                {}, {}
        elif cid in _PZ_READ:
            name, top, thr, st = f"read-{k:02d}", recent + [f"{now - 100 * _DAY:.6f}", parent], {parent: [reply]}, \
                {parent: reply}
        elif cid in _PZ_COSTLY:
            name, top, thr, st = f"costly-{k:02d}", recent + [f"{now - 10 * _DAY - i * 2 * _DAY:.6f}" for i in range(21)], \
                {}, {}
        else:
            name, top, thr, st = f"free-{k:02d}", recent + [f"{now - 100 * _DAY:.6f}", f"{now - 110 * _DAY:.6f}"], {}, {}
        convs[cid] = (name, _BigFake(clock, top, thr), {"channel_ts": recent[0], **floors, "threads": st})
    for cid, name, pages in (("C_BIG", "big", big), ("C_BIG2", "big-2", big2)):
        if pages:
            posts = [f"{now - 60 - i * (6.5 * _DAY / (pages * 200 + 50)):.6f}" for i in range(pages * 200 + 50)]
            convs[cid] = (name, _BigFake(clock, posts, {}), {"channel_ts": posts[0], **floors, "threads": {}})
    if only is not None:
        convs = {c: v for c, v in convs.items() if c in only}
    return convs, sched


def _pz_run(polls, pacing=True, once=False, note_secs=None, bursts=(), only=None, big=0, wrap=None,
            feed_replies=40, busy=False, poll=30, big2=0, no_room=False):
    """Run the fixture through main() at the default budget of 3. `pacing=False`
    lifts the page cap (every position's page count is set out of its reach before
    each step); `note_secs` replaces SATURATION_NOTE_SECS; `wrap` maps a
    conversation id to a function wrapping its fake. Returns a namespace: starts
    and completions as (poll, id), one (poll, streak, sweeps in progress) per poll
    from the saturation check, the polls a saturation line was printed on, emits as
    (clock time, conversation name, ts, thread), stderr lines, the call log, the
    feed's scheduled replies, and every sweep step as (poll, id, capped or not,
    the history pages it read). A sweep START is a position not seen before.
    `poll` is the poll interval, SWEEP_EVERY following it at the 300 s sweep.
    `no_room` turns off the poll's last pass past the cap (`_capped` answers no),
    standing in for a budget no poll leaves room in."""
    clock = _SimClock(polls, time.time(), poll)
    convs, sched = _pz_convs(clock, [clock.now + b for b in bursts], only, big, feed_replies, polls * poll, busy,
                             big2)
    for cid, fn in (wrap or {}).items():
        convs[cid] = (convs[cid][0], fn(convs[cid][1], clock), convs[cid][2])
    r = _types.SimpleNamespace(starts=[], done=[], checks=[], noted=[], emits=[], sched=sched, steps=[],
                               names={cid: v[0] for cid, v in convs.items()}, every=round(300 / poll))
    held = {}
    real = {n: getattr(w, n, _ABSENT) for n in ("sweep_channel", "_note_saturation", "SWEEP_BUDGET",
                                                 "SATURATION_NOTE_SECS", "_capped")}

    def sweep(cid, name, state, pos, **k):
        if id(pos) not in held:
            held[id(pos)] = pos   # kept, so no later position can reuse the id
            r.starts.append((clock.polls, cid))
        if not pacing:
            pos["period_pages"] = -10 ** 9
        before = pos.get("pages", 0)
        try:
            done = real["sweep_channel"](cid, name, state, pos, **k)
        finally:
            r.steps.append((clock.polls, cid, k.get("cap", True), pos.get("pages", 0) - before))
        if done:
            r.done.append((clock.polls, cid))
        return done

    def note(saturated, budget, sweeps):
        before = saturated["noted"]
        real["_note_saturation"](saturated, budget, sweeps)
        r.checks.append((clock.polls, saturated["polls"], len(sweeps)))
        if saturated["noted"] != before:
            r.noted.append(clock.polls)

    def emit(msg, channel_name, parent_ts=None, is_dm=False):
        r.emits.append((clock.time(), channel_name, msg["ts"], parent_ts))
    try:
        w.sweep_channel, w._note_saturation, w.SWEEP_BUDGET = sweep, note, 3
        if note_secs is not None:
            w.SATURATION_NOTE_SECS = note_secs
        if no_room:
            w._capped = lambda _pos: False
        _out, r.err, r.log = _drive_live(polls, convs, sweep_every=r.every, once=once, clock=clock, emit=emit)
    finally:
        for n, v in real.items():
            if v is _ABSENT:
                if hasattr(w, n):
                    delattr(w, n)
            else:
                setattr(w, n, v)
    r.streak = [st for _i, st, _n in r.checks]
    return r


def _pz_due(cid, polls, every=_PZ_EVERY):
    """The polls `cid` is due on (sweep_due) at SWEEP_EVERY = `every`."""
    return [p for p in range(polls) if (p + _zlib.crc32(cid.encode())) % every == 0]


def _pz_misses(run, cids):
    """{conversation: its sweep start polls} for each of `cids` that did not start
    a sweep on every one of its due polls."""
    got = {c: [p for p, s in run.starts if s == c] for c in cids}
    return {c: v for c, v in got.items() if v != _pz_due(c, _PZ_POLLS)}


def _pz_pages(run, cid, phase="sweep"):
    """{poll: the history pages `cid` read in `phase` on it}."""
    out = {}
    for i, ph, c, m, p in run.log:
        if ph == phase and c == cid and m == "conversations.history":
            out[i] = out.get(i, 0) + 1
    return out


def _pz_by_period(pages, cid):
    """{sweep period, from `cid`'s first due poll: pages}."""
    d0, out = _pz_due(cid, _PZ_POLLS)[0], {}
    for i, n in pages.items():
        out[(i - d0) // _PZ_EVERY] = out.get((i - d0) // _PZ_EVERY, 0) + n
    return out


def _pz_errors(*runs):
    return [ln for run in runs for ln in run.err if ln.startswith("WATCH-ERROR")]


_PZ = _pz_run(_PZ_POLLS)
_PZC = _pz_run(_PZ_POLLS, pacing=False)
_PZO = _pz_run(1, once=True)
_pz_feed = [p for p, c in _PZ.starts if c == "C_FEED"]
_pz_feed_due = _pz_due("C_FEED", _PZ_POLLS)
_pz_pp = _pz_by_period(_pz_pages(_PZ, "C_FEED"), "C_FEED")
_pzc_pp = _pz_by_period(_pz_pages(_PZC, "C_FEED"), "C_FEED")

# 17u. THE PACING. A sweep's regular steps read at most SWEEP_BUDGET history pages
#      in a sweep period of its conversation, and the sweep waits in progress for
#      the next due poll, or reads past the cap with what a poll leaves (17y); its
#      next sweep starts at the first due poll after it completes. The feed's
#      capped steps read three pages a period - no burst - while a
#      window of up to three pages sweeps whole on every due poll, every small
#      conversation keeps its sweep every period, the budget is never saturated,
#      and every off-page reply in the feed arrives within ceil(10 / 3) periods
#      plus one. REGIME CONTROLS: with the cap lifted the same fixture keeps the
#      budget saturated for longer than four periods, prints the saturation line,
#      reads the feed's ten pages in a period and makes small conversations miss
#      due polls - the reported shape; --once still reads the feed's whole window,
#      ten pages, in its one poll, so the feed really is N = 10; and the costly
#      conversations' revival steps do cost calls, the others' none.
check("17u. REGIME CONTROL: uncapped, the budget stays saturated for longer than four sweep periods, "
      "the saturation line is printed, the feed reads ten pages in a period, small conversations miss due polls",
      max(_PZC.streak, default=0) >= 4 * _PZ_EVERY and any(ln.startswith(_PZ_HEAD) for ln in _PZC.err)
      and max(_pzc_pp.values(), default=0) == 10 and _pz_misses(_PZC, _PZ_SMALL),
      f"longest saturated stretch={max(_PZC.streak, default=None)} polls, lines={len(_PZC.noted)}, "
      f"feed pages per period={_pzc_pp}, small conversations that missed a due poll={len(_pz_misses(_PZC, _PZ_SMALL))}")
_pzo_pages = sum(_pz_pages(_PZO, "C_FEED").values())
check("17u. REGIME CONTROL: --once sweeps every conversation once, the feed's whole window in ten pages",
      _pzo_pages == 10 and sorted(c for _p, c in _PZO.starts) == sorted(["C_FEED", "C_MID", *_PZ_SMALL]),
      f"feed pages={_pzo_pages} starts={len(_PZO.starts)}")
_pz_rev = {c: sum(_pz_pages(_PZ, c, "revival").values()) for c in _PZ_SMALL}
check("17u. REGIME CONTROL: every costly conversation's revival steps cost a call, no other small one's",
      all(_pz_rev[c] >= _PZ_POLLS // _PZ_EVERY - 2 for c in _PZ_COSTLY)
      and not any(_pz_rev[c] for c in _PZ_READ + _PZ_FREE), f"revival pages={_pz_rev}")
_pz_cp = {}
for _i, _c, _capped_step, _n in _PZ.steps:
    if _c == "C_FEED" and _capped_step and _n:
        _pz_cp[(_i - _pz_feed_due[0]) // _PZ_EVERY] = _pz_cp.get((_i - _pz_feed_due[0]) // _PZ_EVERY, 0) + _n
check("17u. paced, the feed's capped steps read at most three history pages in any sweep period",
      _pz_cp and max(_pz_cp.values()) <= 3, f"capped pages per period={_pz_cp}, all pages per period={_pz_pp}")
_pz_whole = [sum(n for i, n in _pz_pages(_PZ, "C_FEED").items() if a <= i < b) for a, b in zip(_pz_feed, _pz_feed[1:])]
check("17u. paced, the feed's sweeps start on its due polls, the first on the first, each reading its ten pages",
      set(_pz_feed) <= set(_pz_feed_due) and _pz_feed[:1] == _pz_feed_due[:1] and len(_pz_feed) >= 5
      and _pz_whole and set(_pz_whole) == {10},
      f"feed sweeps at {_pz_feed}, due polls {_pz_feed_due}, pages between starts={_pz_whole}")
_pz_mid = _pz_by_period(_pz_pages(_PZ, "C_MID"), "C_MID")
check("17u. paced, the three-page conversation starts a sweep on every due poll and reads its window whole in it",
      not _pz_misses(_PZ, ["C_MID"]) and set(_pz_mid.values()) == {3}
      and len(_pz_mid) >= _PZ_POLLS // _PZ_EVERY - 1, f"mid's pages per period={_pz_mid}")
check("17u. paced, every small conversation starts a sweep on every one of its due polls",
      not _pz_misses(_PZ, _PZ_SMALL), f"missed={_pz_misses(_PZ, _PZ_SMALL)}")
check("17u. paced, the saturation line is never printed: no saturated stretch reaches a sweep period",
      not [ln for ln in _PZ.err if ln.startswith(_PZ_HEAD)] and _PZ.streak and max(_PZ.streak) < _PZ_EVERY,
      f"longest={max(_PZ.streak, default=None)} polls (uncapped {max(_PZC.streak, default=None)}), "
      f"lines={[ln for ln in _PZ.err if ln.startswith(_PZ_HEAD)][:1]}")
_pz_got = {}
for _t, _nm, _ts, _par in _PZ.emits:
    _pz_got.setdefault(_ts, []).append(_t)
_pz_late = [(t, round((_pz_got[t][0] - float(t)) / 60, 1) if t in _pz_got else None) for _p, t in _PZ.sched]
check("17u. paced, every off-page reply in the feed is delivered, once, within ceil(10 / 3) + 1 sweep periods",
      all(t in _pz_got and len(_pz_got[t]) == 1 and _pz_got[t][0] - float(t) <= _PZ_BOUND for _p, t in _PZ.sched),
      f"bound {_PZ_BOUND / 60:g} min; worst {max((d for _t, d in _pz_late if d is not None), default=None)} min; "
      f"undelivered {sum(1 for _t, d in _pz_late if d is None)} of {len(_PZ.sched)}")
check("17u. ...and no error line in any run", not _pz_errors(_PZ, _PZC, _PZO), f"stderr={_pz_errors(_PZ, _PZC, _PZO)[:2]}")

# 17u-ii. THE CAP IN sweep_channel ON ITS OWN. A window of ten pages, a thread on
#      the third: handed calls to spare, a step reads three pages and that
#      thread, then reports itself unfinished with the rest of the budget
#      untouched; again in the same period it makes no call; once main() opens a
#      new period (a due poll zeroes `period_pages`) it reads three more. Replies
#      calls are not capped. A page call refused for rate is not a page read: the
#      period still reads three. With no budget (`--once`) one step reads the
#      whole window and completes.
_pz_top = [_msg(_ago(60 + i * (6.5 * _DAY / 2000)), f"feed {i}") for i in range(2000)]
_pz_par = _pz_top[460]["ts"]                       # on the sweep's third page
_pz_fk = _FakeSlack(_pz_top, {_pz_par: [_msg(_ago(30), "a reply on page three")]})
_pz_st = {"channel_ts": _pz_top[0]["ts"], "baseline_ts": _ago(120 * _DAY),
          "sweep_floor_ts": _ago(60 * _DAY), "threads": {}}
_pz_b0 = w.SWEEP_BUDGET
_pz_steps = []
try:
    w.SWEEP_BUDGET = 3
    with contextlib.redirect_stdout(io.StringIO()):
        _pz_edge = _poll(_pz_fk, "C_CAP", _pz_st)
        _pz_pos = w.new_sweep(_pz_edge)
        for _step in ("first", "same period", "new period", "refused", "after the refusal"):
            if _step in ("new period", "refused"):
                _pz_pos["period_pages"] = 0
            if _step == "refused":
                _pz_fk.fail["conversations.history"] = lambda: urllib.error.HTTPError(
                    "https://slack.com/api/conversations.history", 429, "Too Many Requests", {}, None)
            _pz_n0, _pz_bud = len(_pz_fk.calls), {"left": 10}
            _pz_r, _pz_e = _try_sweep(_pz_fk, "C_CAP", _pz_st, pos=_pz_pos, budget=_pz_bud)
            _pz_steps.append((_pz_r, type(_pz_e).__name__ if _pz_e else None,
                              [m for m, _p, _g in _pz_fk.calls[_pz_n0:]], _pz_bud["left"]))
        _pz_n0 = len(_pz_fk.calls)
        _pz_once = _try_sweep(_pz_fk, "C_CAP2", dict(_pz_st, threads={}), _pz_edge, budget=None)
        _pz_once_pages = sum(1 for m, _p, _g in _pz_fk.calls[_pz_n0:] if m == "conversations.history")
finally:
    w.SWEEP_BUDGET = _pz_b0
_H, _R = "conversations.history", "conversations.replies"
check("17u-ii. a step reads three pages and the thread on the third, then stops with budget to spare",
      _pz_steps[0][:2] == (False, None) and _pz_steps[0][2] == [_H, _H, _H, _R] and _pz_steps[0][3] == 6,
      f"(result, exc, calls, left)={_pz_steps[0]}")
check("17u-ii. ...again in the same period it makes no call",
      _pz_steps[1][:2] == (False, None) and _pz_steps[1][2] == [] and _pz_steps[1][3] == 10,
      f"(result, exc, calls, left)={_pz_steps[1]}")
check("17u-ii. ...and a new period reads three more pages",
      _pz_steps[2][:2] == (False, None) and _pz_steps[2][2] == [_H, _H, _H], f"(result, exc, calls, left)={_pz_steps[2]}")
check("17u-ii. a page call refused for rate is not counted: that period still reads three pages",
      _pz_steps[3][1] == "HTTPError" and _pz_steps[3][2] == [_H] and _pz_steps[4][2] == [_H, _H, _H],
      f"refused step={_pz_steps[3]}, the step after={_pz_steps[4]}")
check("17u-ii. with no budget (--once) one step reads the whole window, ten pages, and completes",
      _pz_once == (True, None) and _pz_once_pages == 10, f"result={_pz_once} pages={_pz_once_pages}")


# 17u-iii. A DUE POLL OPENS THE NEW PERIOD BEFORE ANYTHING ELSE. The feed alone and
#      quiet, so the budget is its own, and no room for the last pass (17y) - the
#      capped regime: each period's three pages are read on the due poll itself. The poll call of its second due poll fails: the new period is
#      open all the same, so its pages are read on the next poll instead of a
#      whole period later. A reset placed after the sweep's step, or after the
#      poll, reds this.
class _PollFails:
    """Fails the poll's own history call (no `latest`) on poll `at`."""

    def __init__(self, fake, clock, at):
        self.fake, self.clock, self.at = fake, clock, at

    def __call__(self, method, **p):
        if self.clock.polls == self.at and method == _H and "latest" not in p:
            raise TimeoutError("timed out")
        return self.fake(method, **p)


_pz_d = _pz_due("C_FEED", _PZ_POLLS)
_PZA = _pz_run(_pz_d[0] + 4 * _PZ_EVERY, only={"C_FEED"}, feed_replies=0, no_room=True,
               wrap={"C_FEED": lambda fk, clock: _PollFails(fk, clock, _pz_d[1])})
_pza = _pz_pages(_PZA, "C_FEED")
check("17u-iii. POSITIVE EVIDENCE: the second due poll's poll call failed, once",
      len(_pz_errors(_PZA)) == 1 and "TimeoutError" in _pz_errors(_PZA)[0], f"errors={_pz_errors(_PZA)}")
check("17u-iii. each period's pages are read on its due poll; after the failed poll, on the next one",
      _pza == {_pz_d[0]: 3, _pz_d[1] + 1: 3, _pz_d[2]: 3, _pz_d[3]: 1},
      f"pages by poll={_pza}, due polls={_pz_d[:4]}")

# 17v. THE REVIVAL STEP COMES WITH A COMPLETED SWEEP. A completed sweep arms one
#      step when none is armed or in progress, so the scan's demand follows the
#      sweeps' and slows with them when they fall behind, never running ahead of
#      them through the aging. The paced feed's scan reads one page per completed
#      sweep - its cycle stretches by the sweep's span - and moves: each page
#      below the last, a new cycle every three pages. A main() that arms a step on
#      every due poll reds this.
_rk_pages = [float(p["latest"]) for i, ph, c, m, p in _PZ.log
             if ph == "revival" and c == "C_FEED" and m == "conversations.history"]
_rk_done = [p for p, c in _PZ.done if c == "C_FEED"]
check("17v. paced, the feed's revival reads one page per completed sweep",
      len(_rk_done) >= 5 and len(_rk_done) - 1 <= len(_rk_pages) <= len(_rk_done),
      f"revival pages={len(_rk_pages)}, completed feed sweeps={len(_rk_done)} at {_rk_done}, "
      f"due polls={len(_pz_feed_due)}")
check("17v. ...and the scan advances: each page below the last, a new cycle every three pages",
      len(_rk_pages) >= 4
      and all((b > a) == (k % 3 == 0) for k, (a, b) in enumerate(zip(_rk_pages, _rk_pages[1:]), 1)),
      f"page `latest` values={[f'{t:.0f}' for t in _rk_pages]}")

# 17v-ii. OVERLOADED, THE SCAN SLOWS WITH THE SWEEPS. Every small conversation is
#      one whose sweep reads a history page and whose revival step reads one - 21
#      of them beside the feed, 42 calls a period before the feed's, of 30 - for
#      six hours, 100 replies arriving under the feed's off-page parents. With
#      the revival step armed by a completed sweep, every reply arrives, once,
#      within an hour. A main() that arms a step on every due poll lets the scan
#      run ahead of the sweeps through the aging, and most of them never arrive.
_RK = _pz_run(720, busy=True, feed_replies=100)
_rk_got = {}
for _t, _nm, _ts, _par in _RK.emits:
    _rk_got.setdefault(_ts, []).append(_t)
_rk_late = sorted((_rk_got[t][0] - float(t)) / 60 for _p, t in _RK.sched if t in _rk_got)
check("17v-ii. REGIME CONTROL: overloaded, the budget is saturated for most of the run",
      sum(1 for st in _RK.streak if st) > 720 // 2, f"saturated polls={sum(1 for st in _RK.streak if st)} of 720")
check("17v-ii. overloaded, every off-page reply in the feed arrives, once, within an hour",
      len(_rk_late) == len(_RK.sched) == 100 and all(len(_rk_got[t]) == 1 for _p, t in _RK.sched)
      and _rk_late[-1] <= 60, f"delivered {len(_rk_late)} of {len(_RK.sched)}, worst {_rk_late[-1] if _rk_late else None:.1f} min")

# 17w. THE SATURATION LINE NAMES THE TOP SPENDERS. Its wording up to `; top: `
#      is unchanged - follower filters and people read it - and it then lists the
#      three conversations with the most budgeted calls in the polls it names,
#      most first, each split into history pages, replies reads and revival
#      pages. From the uncapped run: the feed is first, with exactly the history
#      pages its sweeps read in that streak. EXACT: on every line of
#      the uncapped run with a line every ten minutes, and of a paced run where two
#      bursts of 45 replies in mid's threads saturate the budget, the list is the
#      one counted off the call log over exactly the streak - from the start of its
#      first poll to the line. REGIME CONTROL: each other place to start the count
#      again - at the note of the healthy poll before the streak (its leftover
#      revival calls leak in), never, also at each line, only on a poll with no
#      sweep in progress - gives a different list on some line. A DM is named as
#      `_where` names it.
_SP_LINE = _re.compile(
    r"WATCH-INFO sweeps found the whole budget \(3 calls a poll\) spent on each of the last \d+ "
    r"polls, \d+ still in progress - off-page replies arrive late \(SKILL\.md, the budget\); top: (.+)$")
_SP_ENTRY = _re.compile(r"(#[\w-]+|DM \w+) (\d+) \((\d+) pages?, (\d+) reads?, (\d+) revival\)")


def _sp_top(line):
    """[(name, total, pages, reads, revival)] off a saturation line, or None when
    it does not have the shape - every entry, nothing between them but `, `."""
    m = _SP_LINE.match(line)
    if not m:
        return None
    found = list(_SP_ENTRY.finditer(m.group(1)))
    if ", ".join(e.group(0) for e in found) != m.group(1):
        return None
    return [(e.group(1), *map(int, e.groups()[1:])) for e in found]


def _sp_split(run):
    """Each poll's budgeted calls, split at its saturation check: {poll: (before,
    after)}, each a list of (conversation, kind). The check runs after every poll
    and sweep of the poll, so the calls after the last poll- or sweep-phase call
    are the revival steps that spend the leftover."""
    by = {}
    for i, ph, c, m, p in run.log:
        by.setdefault(i, []).append((ph, c, m))
    out = {}
    for i, calls in by.items():
        cut = max(k for k, (ph, _c, _m) in enumerate(calls) if ph in ("poll", "sweep")) + 1
        out[i] = tuple([(f"#{run.names[c]}", "read" if m == _R else {"sweep": "page", "revival": "revival"}[ph])
                        for ph, c, m in part if ph != "poll"] for part in (calls[:cut], calls[cut:]))
    return out


def _sp_count(split, first, last, skip_before_first=True):
    """The top three off the calls from `first` to the check of poll `last`. With
    `skip_before_first` False, the leftover calls of poll `first` - 1 count too."""
    spent = {}
    calls = [] if skip_before_first else split.get(first - 1, ([], []))[1]
    for i in range(first, last + 1):
        before, after = split.get(i, ([], []))
        calls = calls + before + (after if i < last else [])
    for key in calls:
        spent[key] = spent.get(key, 0) + 1
    return [(where, sum(v for (wh, _k), v in spent.items() if wh == where),
             *(spent.get((where, k), 0) for k in ("page", "read", "revival")))
            for where in sorted({wh for wh, _k in spent}, key=lambda wh: (
                -sum(v for (x, _k), v in spent.items() if x == wh), wh))][:3]


def _sp_check(run):
    """[(poll, the line's list, the streak's, (alternatives))] for each line."""
    split, out, prev = _sp_split(run), [], None
    lines = [ln for ln in run.err if ln.startswith(_PZ_HEAD)]
    for n, ln in zip(run.noted, lines):
        s = n - run.streak[n] + 1
        quiet = max((i for i, st, sw in run.checks if i < s and st == 0 and sw == 0), default=-1)
        want = _sp_count(split, s, n)
        alts = (_sp_count(split, s, n, skip_before_first=False), _sp_count(split, 0, n),
                _sp_count(split, prev + 1, n, skip_before_first=False) if prev is not None and prev >= s else want,
                _sp_count(split, quiet + 1, n))
        out.append((n, _sp_top(ln), want, alts))
        prev = n
    return out


_SPN = _pz_run(_PZ_POLLS, pacing=False, note_secs=600)
_SPB = _pz_run(_PZ_POLLS, note_secs=600, bursts=(2400, 5400))
_sp_lines = [ln for ln in _PZC.err if ln.startswith(_PZ_HEAD)]
_sp_tops = [_sp_top(ln) for ln in _sp_lines + [ln for r in (_SPN, _SPB) for ln in r.err if ln.startswith(_PZ_HEAD)]]
check("17w. POSITIVE EVIDENCE: the uncapped run printed two saturation lines, an hour apart; the bursts saturated "
      "the paced run twice",
      len(_sp_lines) == 2 and len(_PZC.noted) == 2 and len(_SPB.noted) >= 2,
      f"uncapped lines at polls {_PZC.noted}; paced with bursts at {_SPB.noted}")
check("17w. each keeps its wording and ends with up to three conversations, most calls first, the split adding up",
      _sp_tops and all(t is not None and 1 <= len(t) <= 3 and all(e[1] == sum(e[2:]) for e in t)
                       and [e[1] for e in t] == sorted((e[1] for e in t), reverse=True) for t in _sp_tops),
      f"lines={_sp_lines[:1]}")
_sp_first = (_sp_tops[0] or [None])[0] if _sp_tops else None
check("17w. uncapped, the feed is first, with every history page its sweeps read in the streak",
      _sp_first is not None and _sp_first[0] == "#bot-feed"
      and _sp_first[2] == sum(n for i, n in _pz_pages(_PZC, "C_FEED").items()
                              if _PZC.noted[0] - _PZC.streak[_PZC.noted[0]] < i <= _PZC.noted[0]),
      f"first entry={_sp_first}")
_sp_all = [x for r in (_PZC, _SPN, _SPB) for x in _sp_check(r)]
check("17w. EXACT: every line's list is the one counted over exactly its streak",
      len(_sp_all) >= 6 and all(got is not None and [tuple(e) for e in got] == [tuple(e) for e in want]
                                for _n, got, want, _a in _sp_all),
      f"(poll, line, counted)={[(n, g, wt) for n, g, wt, _a in _sp_all if g != wt][:2]}")
check("17w. REGIME CONTROL: counting from the healthy poll's note, from the start, from the previous line, or "
      "from the last poll with no sweep in progress gives a different list on some line",
      all(any(a[k] != want for _n, _g, want, a in _sp_all) for k in range(4)),
      f"differing lines per alternative={[sum(a[k] != want for _n, _g, want, a in _sp_all) for k in range(4)]}")
if isinstance(_inc, str) and _inc:
    check("17w. the follower's default filter still passes the line",
          _sp_lines and all(_re.compile(_inc).search(ln) for ln in _sp_lines), f"lines={_sp_lines}")
_sp_fk = _FakeSlack(_busy2, {_deep: [_msg(_ago(90), "deep reply")]})
_sp_st = {"channel_ts": max((m["ts"] for m in _busy2), key=float), "baseline_ts": _ago(30 * _DAY),
          "sweep_floor_ts": _ago(_DAY), "threads": {}}
_sp_spent = {}
with contextlib.redirect_stdout(io.StringIO()):
    _sp_edge = _poll(_sp_fk, "D_SPEND", _sp_st, is_dm=True)
    _sp_n0 = len(_sp_fk.calls)
    _sp_r, _sp_e = _try_sweep(_sp_fk, "D_SPEND", _sp_st, _sp_edge, budget={"left": 10, "spent": _sp_spent},
                              is_dm=True)
_sp_hist = sum(1 for m, _p, _got in _sp_fk.calls[_sp_n0:] if m == "conversations.history")
check("17w. a DM's calls are counted under `DM <id>`, as _where names it, pages and reads apart",
      _sp_e is None and _sp_r is True and _sp_hist >= 2
      and _sp_spent == {("DM D_SPEND", "page"): _sp_hist, ("DM D_SPEND", "read"): 1},
      f"result={_sp_r} exc={_sp_e!r} history pages={_sp_hist} spent={_sp_spent}")

# 17x. A LONG SWEEP SAYS SO. A sweep that completes having spanned periods enough
#      that its conversation's off-page replies waited an hour (LATE_SECS) or
#      more prints ONE `WATCH-INFO sweep <conversation> took <n> periods for <p>
#      history pages - its off-page replies waited up to <m> minutes` line, at
#      most once per SATURATION_NOTE_SECS per conversation. With no room for the
#      last pass (17y), the capped regime, a 35-page window
#      beside the feed: twelve periods, 60 minutes - one line; the feed's four
#      periods, 20 minutes - none. Two of its sweeps complete in the run: with the
#      interval longer than the time between them, one line; shorter, two. A
#      one-period sweep says nothing, however long the period (the plain cadence).
_LS_HEAD = "WATCH-INFO sweep #big took "
_LS = {secs: _pz_run(27 * _PZ_EVERY, note_secs=secs, only={"C_FEED", "C_BIG"}, big=35, no_room=True)
       for secs in (7200, 1800)}
_ls_lines = {secs: [ln for ln in r.err if ln.startswith("WATCH-INFO sweep ")] for secs, r in _LS.items()}
_ls_done = [p for p, c in _LS[7200].done if c == "C_BIG"]
_ls_want = ("WATCH-INFO sweep #big took 12 periods for 35 history pages - its off-page replies waited up to "
            "60 minutes (SKILL.md, the pacing)")
check("17x. POSITIVE EVIDENCE: two sweeps of the 35-page window completed, twelve periods apart",
      len(_ls_done) == 2 and _ls_done[1] - _ls_done[0] == 12 * _PZ_EVERY, f"completed at polls {_ls_done}")
check("17x. one line for the 35-page window, none for the feed's four-period sweeps",
      _ls_lines[7200] == [_ls_want], f"lines={_ls_lines[7200]}")
check("17x. ...one per SATURATION_NOTE_SECS per conversation: an interval shorter than the gap prints both",
      _ls_lines[1800] == [_ls_want, _ls_want], f"lines={_ls_lines[1800]}")
if isinstance(_inc, str) and _inc:
    check("17x. the follower's default filter passes it",
          _ls_lines[7200] and all(_re.compile(_inc).search(ln) for ln in _ls_lines[7200]), f"lines={_ls_lines[7200]}")
_ls_fn = getattr(w, "_note_long_sweep", None)
_ls_unit = []
if _ls_fn:
    _ls_secs = w.SWEEP_SECS
    try:
        w.SWEEP_SECS = 3600
        for _periods in (1, 2):
            _ls_buf = io.StringIO()
            with contextlib.redirect_stderr(_ls_buf):
                _ls_fn({}, "C_ONE", "one", False, {"periods": _periods, "pages": 3})
            _ls_unit.append(_ls_buf.getvalue().strip())
    finally:
        w.SWEEP_SECS = _ls_secs
check("17x. a one-period sweep says nothing even when the period is an hour; two periods do",
      len(_ls_unit) == 2 and _ls_unit[0] == "" and _ls_unit[1].startswith("WATCH-INFO sweep #one took 2 periods"),
      f"lines={_ls_unit}")
check("17x. ...and no error line", not _pz_errors(*_LS.values(), _SPN, _SPB),
      f"stderr={_pz_errors(*_LS.values(), _SPN, _SPB)[:2]}")

# 17y. THE CAP BITES ONLY UNDER CONTENTION. Each poll ends with one more pass,
#      after the polls, the sweeps, the saturation check and the revival steps:
#      whatever budget is still left goes, in the poll's rotated order, to the
#      sweeps the cap stopped this period, which read past it. It spends only
#      budget that would otherwise sit idle.
#      (a) IDLE BUDGET: the feed beside five small conversations whose sweeps and
#      revival steps each read a page, at a 30 s and a 5 s poll - no saturation -
#      delivers every off-page reply in the feed within one and a half sweep
#      periods, as an uncapped sweep would (the cap alone held them four).
#      (b) the 17u fixture keeps every result 17u pins; (c) 17v-ii still delivers
#      everything within the hour.
#      (d) THE PASS COMES LAST: the feed beside two 30-page windows and two small
#      conversations on a budget with room. The two big sweeps are capped and in
#      progress all along and would take every idle call: the saturation line is
#      never printed (the pass runs after the check), the feed's revival step
#      reads one page per completed sweep and never has to age (the pass runs
#      after the revival steps), and the two big windows share what the polls
#      leave - neither reads past the cap on twice as many polls as the other (the
#      pass takes the poll's rotated order; a fixed order gives the first one all).
#      (e) ONLY CAPPED SWEEPS: a sweep whose page call is refused for rate is not
#      capped, and the pass does not call it again in that poll.
_IB = {poll: _pz_run(n, poll=poll, busy=True, only={"C_FEED", *_PZ_SMALL[:5]})
       for poll, n in ((30, 240), (5, 720))}
for _poll, _run in _IB.items():
    _ib_got = {}
    for _t, _nm, _ts, _par in _run.emits:
        _ib_got.setdefault(_ts, []).append(_t)
    _ib_late = sorted((_ib_got[t][0] - float(t)) / 60 for _p, t in _run.sched if t in _ib_got)
    check(f"17y. REGIME CONTROL ({_poll} s poll): the budget has room - no saturation line",
          not [ln for ln in _run.err if ln.startswith(_PZ_HEAD)] and max(_run.streak, default=0) < _run.every,
          f"longest saturated stretch={max(_run.streak, default=None)} polls")
    check(f"17y. idle budget, {_poll} s poll: every off-page reply in the feed arrives, once, within 1.5 sweep "
          f"periods",
          len(_ib_late) == len(_run.sched) == 40 and all(len(_ib_got[t]) == 1 for _p, t in _run.sched)
          and _ib_late[-1] <= 1.5 * 300 / 60,
          f"delivered {len(_ib_late)} of {len(_run.sched)}, worst {_ib_late[-1] if _ib_late else None:.1f} min")
check("17y. ...and no error line", not _pz_errors(*_IB.values()), f"stderr={_pz_errors(*_IB.values())[:2]}")


def _pz_aged(run, cid):
    """The polls on which `cid`'s revival step ran before any poll: aged."""
    first, out = {}, set()
    for k, (i, ph, c, m, p) in enumerate(run.log):
        if ph == "poll":
            first.setdefault(i, k)
    for k, (i, ph, c, m, p) in enumerate(run.log):
        if ph == "revival" and c == cid and k < first.get(i, 10 ** 9):
            out.add(i)
    return sorted(out)


_ID = _pz_run(_PZ_POLLS, busy=True, big=30, big2=30, only={"C_FEED", "C_BIG", "C_BIG2", *_PZ_SMALL[:2]})
_id_past = {c: [i for i, cid, capped, n in _ID.steps if cid == c and not capped and n] for c in ("C_BIG", "C_BIG2")}
_id_done = {c: [p for p, cid in _ID.done if cid == c] for c in ("C_BIG", "C_BIG2", "C_FEED")}
check("17y. POSITIVE EVIDENCE: both big windows read past the cap, each on a sixth of the polls or more",
      all(len(v) >= _PZ_POLLS // 6 for v in _id_past.values()),
      f"polls each read past the cap on={ {c: len(v) for c, v in _id_past.items()} }")
check("17y. the pass comes after the saturation check: no saturation line",
      not [ln for ln in _ID.err if ln.startswith(_PZ_HEAD)] and max(_ID.streak, default=0) < _PZ_EVERY,
      f"longest saturated stretch={max(_ID.streak, default=None)} polls")
check("17y. the pass comes after the revival steps: the feed's step reads one page per completed sweep, never aged",
      not _pz_aged(_ID, "C_FEED") and len(_id_done["C_FEED"]) >= 5
      and len(_id_done["C_FEED"]) - 1 <= sum(_pz_pages(_ID, "C_FEED", "revival").values()) <= len(_id_done["C_FEED"]),
      f"aged on polls {_pz_aged(_ID, 'C_FEED')}, revival pages="
      f"{sum(_pz_pages(_ID, 'C_FEED', 'revival').values())}, completed feed sweeps={len(_id_done['C_FEED'])}")
_id_n = sorted(len(v) for v in _id_past.values())
check("17y. the pass takes the poll's rotated order: the two big windows share what the polls leave",
      _id_n[0] and _id_n[1] <= 2 * _id_n[0], f"polls each read past the cap on={ {c: len(v) for c, v in _id_past.items()} }")
check("17y. ...and no error line", not _pz_errors(_ID), f"stderr={_pz_errors(_ID)[:2]}")


# 17y (f). THE CEILING. However the passes share it, a poll makes at most one call
#      per conversation (its page) plus SWEEP_BUDGET: the regular sweeps, the
#      revival steps and the last pass all spend from the poll's one budget. That
#      ceiling is what keeps a watcher under Slack's rate limit (SKILL.md, the
#      bound). Pinned on every run of 17u and 17y; REGIME CONTROL: on some polls of
#      17y (d) all three spend in the same poll. A last pass handed a budget of its
#      own reds this. And the pass goes on, in the poll's order, while budget is
#      left: on some poll of 17y (d) it serves both capped windows - one that
#      stopped after its first capped sweep never would.
def _pz_polls(run):
    """{poll: (calls, budgeted calls, whether regular sweeps, revival steps and the
    last pass all spent in it)}. Regular sweeps run beside the polls; after the
    last poll call come the revival steps, then the last pass."""
    by, out = {}, {}
    for i, ph, c, m, p in run.log:
        by.setdefault(i, []).append(ph)
    for i, phases in by.items():
        cut = max(k for k, ph in enumerate(phases) if ph == "poll") + 1
        rev = [k for k, ph in enumerate(phases[cut:]) if ph == "revival"]
        last = [k for k, ph in enumerate(phases[cut:]) if ph == "sweep"]
        out[i] = (len(phases), sum(ph != "poll" for ph in phases),
                  "sweep" in phases[:cut] and bool(rev) and bool(last) and max(rev) < min(last))
    return out


_cl_runs = {"17u": _PZ, "17y idle 30 s": _IB[30], "17y idle 5 s": _IB[5], "17y (d)": _ID}
_cl = {k: _pz_polls(r) for k, r in _cl_runs.items()}
check("17y. REGIME CONTROL: on some polls the regular sweeps, the revival steps and the last pass all spend",
      sum(v[2] for v in _cl["17y (d)"].values()) >= 1,
      f"polls with all three={sorted(i for i, v in _cl['17y (d)'].items() if v[2])}")
check("17y. the ceiling: every poll makes at most a call per conversation plus SWEEP_BUDGET, every pass included",
      all(max(v[0] for v in _cl[k].values()) <= len(r.names) + 3 and max(v[1] for v in _cl[k].values()) <= 3
          for k, r in _cl_runs.items()),
      f"(conversations, most calls, most budgeted calls in a poll)="
      f"{ {k: (len(r.names), max(v[0] for v in _cl[k].values()), max(v[1] for v in _cl[k].values())) for k, r in _cl_runs.items()} }")
_cl_both = {}
for _i, _c, _capped_step, _n in _ID.steps:
    if not _capped_step and _c in ("C_BIG", "C_BIG2"):
        _cl_both.setdefault(_i, set()).add(_c)
check("17y. the last pass goes on in the poll's order while budget is left: some poll serves both capped windows",
      any(len(v) == 2 for v in _cl_both.values()), f"polls={sorted(i for i, v in _cl_both.items() if len(v) == 2)}")


class _PageRefused:
    """Refuses for rate, once, the `n`th history page of a sweep (`latest` and an
    `oldest` inside the last eight days)."""

    def __init__(self, fake, clock, n):
        self.fake, self.clock, self.n, self.seen, self.at = fake, clock, n, 0, None

    def __call__(self, method, **p):
        if method == _H and "latest" in p and float(p.get("oldest", 0)) > self.clock.time() - 8 * _DAY:
            self.seen += 1
            if self.seen == self.n:
                self.at = self.clock.polls
                raise urllib.error.HTTPError("https://slack.com/api/conversations.history", 429,
                                             "Too Many Requests", {}, None)
        return self.fake(method, **p)


_iq_wrap = {}
_IQ = _pz_run(4 * _PZ_EVERY, only={"C_FEED"}, feed_replies=0,
              wrap={"C_FEED": lambda fk, clock: _iq_wrap.setdefault("w", _PageRefused(fk, clock, 2))})
_iq_at = _iq_wrap["w"].at
_iq_calls = [m for i, ph, c, m, p in _IQ.log if i == _iq_at and ph == "sweep"]
check("17y. POSITIVE EVIDENCE: the feed's second sweep page was refused for rate, mid-period",
      _iq_at is not None and len([ln for ln in _IQ.err if "429" in ln]) == 1, f"refused on poll {_iq_at}: {_IQ.err}")
check("17y. a sweep refused for rate is not capped: the pass does not call it again in that poll",
      _iq_calls == [_H, _H], f"sweep calls on poll {_iq_at}={_iq_calls}")


# === 18. NO APP TOKEN: THE WATCHER IS THE POLLER IT WAS, BYTE FOR BYTE ========
# Socket Mode is opt-in, and with no app token configured nothing about the
# watcher may change - not a line, not a call, not a cursor file. A statement
# of that is worth nothing, so it is measured: main()'s REAL loop - real
# discovery, first sight, poll, thread reads, cursor files on disk - is driven
# through a scripted workspace on a clock only its own sleeps advance, and its
# whole transcript (stdout, stderr, every Slack call with its parameters, every
# sleep, every cursor file) is compared with `_NT_GOLDEN`, the transcript the
# plain poller produces for the same scenario.
# The scenario covers what the poll decides: the invite-race replay, the DM
# window, a thread read on the page, a broadcast, a private channel, another
# bot's [bot] line, an edited message, and the drops - a join, a webhook post,
# this bot's own reply in a channel and in a DM.
# ⚠️ The golden is a RECORDING, so a deliberate change to the poll path
# re-records it (`print(_json.dumps(_nt_transcript(w), indent=1))`), and the
# commit that does so says why; an unexplained diff here is a regression.
# It reads the example config's poll values (poll_secs 5, the 600 s join and
# 90 s DM windows), which are in its calls.
class _NtStop(Exception):
    pass


def _nt_transcript(m, polls=6):
    T0 = 1784577770.0
    BOT = m.BOT_USER

    def t(x):
        return f"{T0 + x:.6f}"

    P, DP = t(-40), t(-60)
    msgs = {
        "C1": [
            {"ts": t(-100), "user": BOT, "subtype": "channel_join", "text": "joined"},
            {"ts": t(-50), "user": "U0ADA", "text": "hello before the first poll"},
            {"ts": P, "user": "U0GRACE", "text": "thread parent"},
            {"ts": t(2), "user": "U0ADA", "text": "first reply", "thread_ts": P},
            {"ts": t(3), "user": "U0GRACE", "subtype": "channel_join", "text": "joined"},
            {"ts": t(7), "user": BOT, "bot_id": "B0SELF", "text": "own reply", "thread_ts": P},
            {"ts": t(8), "user": "U0GRACE", "subtype": "thread_broadcast", "text": "also sent",
             "thread_ts": P},
            {"ts": t(12), "user": "U0HOP", "bot_id": "B0HOP", "text": "agent reply",
             "thread_ts": P},
            {"ts": t(13), "user": "U0ADA", "text": "fixed   typo", "edited": {"user": "U0ADA"}},
            {"ts": t(14), "subtype": "bot_message", "bot_id": "B0HOOK", "text": "webhook"},
            {"ts": t(21), "user": "U0ADA", "text": "late in the run"},
        ],
        "G1": [
            {"ts": t(-30), "user": "U0ADA", "text": "before first sight"},
            {"ts": t(6), "user": "U0GRACE", "text": "private hi"},
        ],
        "D1": [
            {"ts": t(-200), "user": "U0ADA", "text": "ancient"},
            {"ts": DP, "user": "U0ADA", "text": "dm opener"},
            {"ts": t(9), "user": "U0ADA", "text": "dm reply", "thread_ts": DP},
            {"ts": t(16), "user": BOT, "bot_id": "B0SELF", "text": "bot answers", "thread_ts": DP},
        ],
    }
    clock = {"now": T0, "sleeps": []}
    calls = []

    def visible(cid):
        return [x for x in msgs[cid] if float(x["ts"]) <= clock["now"]]

    def top(x):
        return "thread_ts" not in x or x["thread_ts"] == x["ts"] or x.get("subtype") == "thread_broadcast"

    def with_thread(cid, x):
        x = dict(x)
        reps = [r for r in visible(cid) if r.get("thread_ts") == x["ts"] and r["ts"] != x["ts"]]
        if reps:
            x["thread_ts"] = x["ts"]
            x["reply_count"] = len(reps)
            x["latest_reply"] = max((r["ts"] for r in reps), key=float)
        return x

    def api(method, **p):
        calls.append(" ".join([method] + [f"{k}={p[k]}" for k in sorted(p)]))
        if method == "users.conversations":
            if p["types"] == "im":
                return {"ok": True, "channels": [{"id": "D1", "user": "U0ADA"}]}
            return {"ok": True, "channels": [{"id": "C1", "name": "general"},
                                             {"id": "G1", "name": "secret"}]}
        if method == "conversations.history":
            cid = p["channel"]
            got = [with_thread(cid, x) for x in visible(cid) if top(x)]
            if "oldest" in p:
                got = [x for x in got if float(x["ts"]) > float(p["oldest"])]
            if "latest" in p:
                got = [x for x in got if float(x["ts"]) < float(p["latest"])]
            got.sort(key=lambda x: float(x["ts"]), reverse="latest" in p or "oldest" not in p)
            lim = int(p.get("limit", 100))
            return {"ok": True, "messages": got[:lim], "has_more": len(got) > lim}
        if method == "conversations.replies":
            cid, parent = p["channel"], p["ts"]
            head = [with_thread(cid, x) for x in visible(cid) if x["ts"] == parent]
            reps = [x for x in visible(cid) if x.get("thread_ts") == parent and x["ts"] != parent
                    and float(x["ts"]) > float(p.get("oldest", 0))]
            return {"ok": True, "messages": head + sorted(reps, key=lambda x: float(x["ts"])),
                    "has_more": False}
        raise RuntimeError(f"unscripted call {method}")

    class Clock:
        def time(self):
            return clock["now"]

        def monotonic(self):
            return clock["now"]

        def sleep(self, s):
            clock["sleeps"].append(s)
            clock["now"] += s
            if len(clock["sleeps"]) >= polls:
                raise _NtStop

    names = ("api", "time", "CACHE_DIR", "assert_configured_workspace", "acquire_singleton_lock",
             "KNOWN_USERS")
    saved = {n: getattr(m, n) for n in names}
    argv = sys.argv
    out, err = io.StringIO(), io.StringIO()
    with tempfile.TemporaryDirectory() as d:
        try:
            m.api, m.time, m.CACHE_DIR = api, Clock(), d
            m.assert_configured_workspace = lambda: None
            m.acquire_singleton_lock = lambda: None
            m.KNOWN_USERS = {**m.KNOWN_USERS, "U0ADA": "Ada", "U0GRACE": "Grace", "U0HOP": "Hopper"}
            sys.argv = ["watch.py"]
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    m.main()
                except _NtStop:
                    pass
        finally:
            for n, v in saved.items():
                setattr(m, n, v)
            sys.argv = argv
        state = {}
        for name in sorted(os.listdir(d)):
            with open(os.path.join(d, name)) as f:
                state[name] = f.read()
    return {"stdout": out.getvalue().splitlines(), "stderr": err.getvalue().splitlines(),
            "calls": calls, "sleeps": clock["sleeps"], "state": state}


_NT_GOLDEN = {
    "stdout": [
        "SLACK #general message [ts 1784577720.000000] Ada (U0ADA): hello before the first poll",
        "SLACK #general message [ts 1784577730.000000] Grace (U0GRACE): thread parent",
        "SLACK DM message [ts 1784577710.000000] Ada (U0ADA): dm opener",
        "SLACK #general reply in thread 1784577730.000000 [ts 1784577772.000000] Ada (U0ADA): first reply",
        "SLACK DM reply in thread 1784577710.000000 [ts 1784577779.000000] Ada (U0ADA): dm reply",
        "SLACK #general reply in thread 1784577730.000000 [ts 1784577778.000000] Grace (U0GRACE): also sent",
        "SLACK #secret message [ts 1784577776.000000] Grace (U0GRACE): private hi",
        "SLACK #general reply in thread 1784577730.000000 [ts 1784577782.000000] Hopper [bot] (U0HOP): agent reply",
        "SLACK #general message [ts 1784577783.000000] Ada (U0ADA): fixed typo",
        "SLACK #general message [ts 1784577791.000000] Ada (U0ADA): late in the run",
    ],
    "stderr": [],
    "calls": [
        "users.conversations exclude_archived=true limit=200 types=public_channel,private_channel",
        "users.conversations exclude_archived=true limit=200 types=im",
        "conversations.history channel=C1 limit=200 oldest=1784577170.000000",
        "conversations.history channel=G1 limit=200 oldest=1784577170.000000",
        "conversations.history channel=D1 limit=200 oldest=1784577680.000000",
        "conversations.history channel=G1 limit=50",
        "conversations.history channel=D1 limit=50",
        "conversations.history channel=C1 limit=50",
        "conversations.replies channel=C1 limit=50 oldest=1784577730.000000 ts=1784577730.000000",
        "conversations.history channel=D1 limit=50",
        "conversations.replies channel=D1 limit=50 oldest=1784577710.000000 ts=1784577710.000000",
        "conversations.history channel=C1 limit=50",
        "conversations.replies channel=C1 limit=50 oldest=1784577772.000000 ts=1784577730.000000",
        "conversations.history channel=G1 limit=50",
        "conversations.history channel=C1 limit=50",
        "conversations.replies channel=C1 limit=50 oldest=1784577778.000000 ts=1784577730.000000",
        "conversations.history channel=G1 limit=50",
        "conversations.history channel=D1 limit=50",
        "conversations.history channel=G1 limit=50",
        "conversations.history channel=D1 limit=50",
        "conversations.replies channel=D1 limit=50 oldest=1784577779.000000 ts=1784577710.000000",
        "conversations.history channel=C1 limit=50",
        "conversations.history channel=D1 limit=50",
        "conversations.history channel=C1 limit=50",
        "conversations.history channel=G1 limit=50",
    ],
    "sleeps": [5.0] * 6,
    "state": {
        "acme-slack-watch-C1.json": '{"channel_ts": "1784577791.000000", "baseline_ts": "1784577670.000000", '
                                    '"sweep_floor_ts": "1784577670.000000", "threads": '
                                    '{"1784577730.000000": "1784577782.000000"}}',
        "acme-slack-watch-D1.json": '{"channel_ts": "1784577710.000000", "baseline_ts": "1784577680.000000", '
                                    '"sweep_floor_ts": "1784577680.000000", "threads": '
                                    '{"1784577710.000000": "1784577786.000000"}}',
        "acme-slack-watch-G1.json": '{"channel_ts": "1784577776.000000", "baseline_ts": "1784577770.000000", '
                                    '"sweep_floor_ts": "1784577770.000000", "threads": {}}',
    },
}

# 18-REGIME CONTROL. The comparison means "no token, no change" only while the
# module under test HAS no token: an ambient one would measure the socket path.
# And the scenario must reach the poll at all - lines delivered prove it did.
# ⚠️ Under the REAL emit: sections above leave `w.emit` a capture stub, and a
# transcript taken through a stub has no lines - which this control caught.
_saved_emit, w.emit = w.emit, _REAL_EMIT
try:
    _nt = _nt_transcript(w)
finally:
    w.emit = _saved_emit
if w.APP_TOKEN_FILE is not None or len(_nt["stdout"]) < 5:
    check("18. with no app token the transcript is the plain poller's", False,
          f"NO VERDICT - app token {w.APP_TOKEN_FILE!r}, {len(_nt['stdout'])} line(s) delivered")
else:
    for _part in ("stdout", "stderr", "calls", "sleeps", "state"):
        check(f"18. with no app token the {_part} is the plain poller's, byte for byte",
              _nt[_part] == _NT_GOLDEN[_part],
              f"got {_json.dumps(_nt[_part], indent=1)}")
check("18b. with no app token there is no Socket Mode to start", w.start_socket_mode() == (None, None),
      f"APP_TOKEN_FILE={w.APP_TOKEN_FILE!r}")


# === 19. SOCKET MODE ===========================================================
# Offline: a scripted connection stands in for the WebSocket (`_FakeWS`), the
# socket loop runs on THIS thread (`_sm_run`), and no case reads a token or
# opens a socket. SKILL.md, "Socket Mode", is what these pin.
import queue as _queue

_SM_T0 = 1784577770.0
_SM_CLOCK = type("_SMFixed", (), {"time": staticmethod(lambda: _SM_T0 + 60),
                                  "monotonic": staticmethod(lambda: _SM_T0 + 60)})


def _smts(x):
    return f"{_SM_T0 + x:.6f}"


class _SMClock:
    """The socket loop's monotonic clock: each recv() moves it `step` seconds,
    each backoff wait by the wait."""

    def __init__(self, step=0.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        return self.now


class _LogQueue(_queue.Queue):
    """The socket thread's hand-over queue, logging each put into the same log
    as the acks, so their ORDER is measurable."""

    def __init__(self, log):
        super().__init__()
        self.log = log

    def put(self, item, *a, **k):
        self.log.append(("put", item[0], item[2] if item[0] == "event" else item[1]))
        super().put(item, *a, **k)


class _FakeWS:
    """A scripted Socket Mode connection: recv() hands out its frames in order,
    then raises `end` (by default a reset: the connection dropped)."""

    def __init__(self, frames, end=None):
        self.frames, self.end = list(frames), end
        self.clock, self.log, self.acks, self.closed = None, [], [], False

    def recv(self):
        if self.clock is not None:
            self.clock.now += self.clock.step
        if not self.frames:
            raise self.end if self.end is not None else ConnectionResetError("the peer went away")
        f = self.frames.pop(0)
        return f if isinstance(f, str) else _json.dumps(f)

    def send(self, data):
        eid = _json.loads(data)["envelope_id"]
        self.acks.append(eid)
        self.log.append(("ack", eid))

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


_SM_URL = "wss://wss-primary.slack.com/link/?ticket=t-SECRET-TICKET&app_id=A0EXAMPLE"


def _sm_run(conns, step=0.0, open_fail=None):
    """Run SocketMode.run() on this thread over scripted connections. `conns`
    items are a _FakeWS, or an exception the connect raises; `open_fail` maps an
    attempt number (1-based) to an exception `apps.connections.open` raises.
    Once the script is spent, the next connect stops the loop. Returns (sock,
    log of acks and puts, items handed over, backoff waits, open attempts)."""
    log, waits, opened, script, held = [], [], [], list(conns), {}
    clock = _SMClock(step)

    def open_url():
        opened.append(1)
        if open_fail and len(opened) in open_fail:
            raise open_fail[len(opened)]
        return _SM_URL

    def connect(url):
        if not script:
            held["sock"].stop()
            raise _StopLoop
        c = script.pop(0)
        if isinstance(c, BaseException):
            raise c
        c.clock, c.log = clock, log
        return c

    def wait(secs):
        waits.append(secs)
        clock.now += secs

    sock = w.SocketMode(open_url, connect, events=_LogQueue(log), wait=wait, clock=clock)
    held["sock"] = sock
    sock.run()
    items = []
    while True:
        try:
            items.append(sock.events.get_nowait())
        except _queue.Empty:
            break
    return sock, log, items, waits, len(opened)


def _env(eid, event, kind="events_api"):
    return {"envelope_id": eid, "type": kind, "accepts_response_payload": False, "retry_attempt": 0,
            "payload": {"type": "event_callback", "event_id": f"Ev{eid}", "event": event}}


_HELLO = {"type": "hello", "num_connections": 1, "debug_info": {"host": "applink-test"},
          "connection_info": {"app_id": "A0EXAMPLE"}}


def _disconnect(reason):
    return {"type": "disconnect", "reason": reason, "debug_info": {"host": "applink-test"}}


def _lines(items, kind="line"):
    return [i[1] for i in items if i[0] == kind]


_SM_MSG = {"type": "message", "channel": "C1", "channel_type": "channel", "user": "U0ADA",
           "text": "hi there", "ts": _smts(1), "event_ts": _smts(1), "client_msg_id": "x"}
_SM_REACT = {"type": "reaction_added", "user": "U0ADA", "reaction": "white_check_mark",
             "item_user": w.BOT_USER, "item": {"type": "message", "channel": "C1", "ts": _smts(1)},
             "event_ts": _smts(2)}
# The follower's own default filter, read from the transport descriptor: what a
# line must match to reach a session at all.
import re as _re

_FOLLOW = _re.compile(_json.load(open(os.path.join(os.path.dirname(_SCRIPT), "transport.json")))
                      ["watch"]["follow_include"])
_SM_MENTION = {**_SM_MSG, "type": "app_mention"}
_SM_UNKNOWN = {"type": "channel_rename", "channel": {"id": "C1", "name": "renamed", "created": 1}}

# 19a. EVERY ENVELOPE IS ACKED, AT ONCE, BEFORE ANYTHING ELSE IS DONE WITH IT.
#      Slack re-sends an envelope it got no ack for within 3 s, so the ack is the
#      first thing done with each one, whatever its type - a message, a
#      reaction, an app_mention, a slash command, an interactive payload, an
#      event type nobody subscribed this watcher to. The order is measured in
#      one log: the ack of an event precedes its hand-over. A hello and a
#      disconnect carry no envelope id and are not acked.
_a_ws = _FakeWS([_HELLO, _env("e1", _SM_MSG), _env("e2", _SM_REACT), _env("e3", _SM_MENTION),
                 {"envelope_id": "e4", "type": "slash_commands", "payload": {"command": "/x"}},
                 {"envelope_id": "e5", "type": "interactive", "payload": {"type": "block_actions"}},
                 _env("e6", _SM_UNKNOWN), _disconnect("refresh_requested")])
_a_sock, _a_log, _a_items, _a_waits, _a_opened = _sm_run([_a_ws], step=20.0)
check("19a. POSITIVE EVIDENCE: the scripted connection was read to its disconnect",
      _a_opened == 2 and not _a_ws.frames and _a_ws.closed, f"opened={_a_opened} left={_a_ws.frames}")
check("19a. every envelope that carries an id is acked, whatever its type",
      _a_ws.acks == ["e1", "e2", "e3", "e4", "e5", "e6"], f"acks={_a_ws.acks}")
def _at(entry):
    return _a_log.index(entry) if entry in _a_log else None


_a_order = [(_at(("ack", e)), _at(("put", "event", f"Ev{e}"))) for e in ("e1", "e2", "e3", "e6")]
check("19a. each event is acked BEFORE it is handed to the poll loop",
      all(a is not None and p is not None and a < p for a, p in _a_order),
      f"(ack index, hand-over index)={_a_order} log={_a_log}")

# 19b. A DISCONNECT, OR A DROP, OPENS A FRESH CONNECTION. Slack refreshes
#      connections (`refresh_requested`), warns before closing one, and a
#      network drops them: each ends in a NEW `apps.connections.open`, the old
#      connection closed. One that had stayed up is replaced at once, with no
#      backoff and no line - a refresh is routine. Both connections' events
#      arrive.
#      ⚠️ The frame scripted AFTER the disconnect is what makes this measure the
#      disconnect: without it, the scripted connection would drop right there
#      and a watcher that IGNORED `disconnect` would reconnect on the drop and
#      pass. It must never be read.
_b1 = _FakeWS([_HELLO, _env("b1", {**_SM_MSG, "ts": _smts(3)}), _disconnect("refresh_requested"),
               _env("b1-after", {**_SM_MSG, "ts": _smts(5)})])
_b2 = _FakeWS([_HELLO, _env("b2", {**_SM_MSG, "ts": _smts(4)}), _disconnect("refresh_requested")])
_b_sock, _b_log, _b_items, _b_waits, _b_opened = _sm_run([_b1, _b2], step=40.0)
check("19b. a disconnect opens a fresh connection: apps.connections.open again, the old one closed",
      _b_opened == 3 and _b1.closed and _b_sock.hellos == 2, f"opened={_b_opened} closed={_b1.closed}")
check("19b. the disconnect itself ends the connection: the frame after it is never read",
      len(_b1.frames) == 1 and "b1-after" not in _b1.acks, f"unread={_b1.frames} acks={_b1.acks}")
check("19b. the events of both connections are handed over",
      [i[2] for i in _b_items if i[0] == "event"] == ["Evb1", "Evb2"], f"items={_b_items}")
check("19b. a connection that stayed up is replaced at once - no backoff",
      _b_waits == [], f"waits={_b_waits}")
check("19b. a routine refresh prints no error, and 'connected' once",
      [ln for ln in _lines(_b_items) if "WATCH-ERROR" in ln] == []
      and len([ln for ln in _lines(_b_items) if ln.startswith("WATCH-INFO socket connected")]) == 1,
      f"lines={_lines(_b_items)}")
# 19b-ii. A DROP OF A CONNECTION THAT HAD STAYED UP reconnects at once, and is
#      said as ONE throttled, redacted WATCH-ERROR line - at most one per
#      SOCKET_NOTE_SECS, so two drops inside the hour print one - never as a
#      traceback, and in a shape the follower takes for an error, not a crash.
_b3 = _sm_run([_FakeWS([_HELLO], end=ConnectionResetError(f"reset by {_SM_URL}")),
               _FakeWS([_HELLO], end=ConnectionResetError("reset again"))], step=61.0)
_b3_err = [ln for ln in _lines(_b3[2]) if ln.startswith("WATCH-ERROR")]
check("19b-ii. two drops of stable connections within the hour: one WATCH-ERROR, redacted, no backoff",
      len(_b3_err) == 1 and "socket dropped, reconnecting now" in _b3_err[0] and "wss://" not in _b3_err[0]
      and not _re.search(r"\d", _b3_err[0])
      and "Traceback" not in _b3_err[0] and _FOLLOW.search(_b3_err[0]) and _b3[3] == [],
      f"errors={_b3_err} waits={_b3[3]}")

# 19c. AN OUTAGE BACKS OFF AND SAYS SO ONCE, WITH NO SECRET IN THE LINE. A
#      refused open, a drop before the hello, a connection that dies within a
#      minute: 1, 2, 4 s apart, and ONE `WATCH-INFO socket down - polling every
#      <n>s` line for the outage, not one per attempt (each line wakes the
#      session), passing the follower's default filter. The error's text carried
#      the app token and the connection URL with its ticket: neither is printed.
_SECRET_ERR = ConnectionError(f"refused by {_SM_URL} for xapp-1-A0EXAMPLE-1-deadbeefcafe")
_c_sock, _c_log, _c_items, _c_waits, _c_opened = _sm_run(
    [_FakeWS([]), _FakeWS([_HELLO])], step=5.0, open_fail={1: _SECRET_ERR})
_c_down = [ln for ln in _lines(_c_items) if ln.startswith("WATCH-INFO socket down")]
check("19c. POSITIVE EVIDENCE: three failed attempts, then the stop",
      _c_opened == 4, f"opened={_c_opened}")
check("19c. failed attempts back off 1, 2, 4 seconds", _c_waits == [1, 2, 4], f"waits={_c_waits}")
check("19c. ONE 'socket down' line for the outage, naming the poll cadence and the cause, that the "
      "follower passes; no error line inside the hour",
      len(_c_down) == 1 and f"polling every {w.POLL_SECS:g}s" in _c_down[0] and "ConnectionError" in _c_down[0]
      and _FOLLOW.search(_c_down[0]) and not [ln for ln in _lines(_c_items) if ln.startswith("WATCH-ERROR")],
      f"lines={_lines(_c_items)}")
_c_all = " ".join(_lines(_c_items))
check("19c. the line carries neither the app token nor the URL's ticket",
      "xapp-" not in _c_all and "SECRET" not in _c_all and "wss://" not in _c_all and _c_down,
      f"lines={_lines(_c_items)}")
# 19c-ii. An outage that lasts says so again once SOCKET_NOTE_SECS has passed -
#      an hour apart, not an attempt apart - as `WATCH-ERROR socket still down`.
# The cause carries digits - an errno and a port holding 429 - which the
#      follower's (?!.*429) would drop with the line: they must not reach it.
_c2_cause = lambda: ConnectionResetError("[Errno 104] reset by peer on port 4290")
_c2 = _sm_run([_FakeWS([], end=_c2_cause()), _FakeWS([], end=_c2_cause()), _FakeWS([], end=_c2_cause())],
              step=w.SOCKET_NOTE_SECS + 1)
_c2l = _lines(_c2[2])
check("19c-ii. an outage prints 'socket down' once, then 'still down' once per SOCKET_NOTE_SECS",
      len([ln for ln in _c2l if ln.startswith("WATCH-INFO socket down")]) == 1
      and len([ln for ln in _c2l if ln.startswith("WATCH-ERROR socket still down")]) == 2
      and all(not _re.search(r"\d", ln) and _FOLLOW.search(ln) for ln in _c2l if ln.startswith("WATCH-ERROR")),
      f"lines={_c2l}")
# 19c-iii. Back after an outage: ONE `socket back up` line, which the follower passes.
_c3 = _sm_run([_FakeWS([_HELLO, _disconnect("refresh_requested")]), _FakeWS([]), _FakeWS([_HELLO])],
              step=61.0)
_c3_back = [ln for ln in _lines(_c3[2]) if ln.startswith("WATCH-INFO socket back up")]
check("19c-iii. a socket back after an outage says 'socket back up' once",
      len(_c3_back) == 1 and _FOLLOW.search(_c3_back[0])
      and len([ln for ln in _lines(_c3[2]) if ln.startswith("WATCH-INFO socket down")]) == 1,
      f"lines={_lines(_c3[2])}")
# 19c-iv. A FLAPPING CONNECTION IS ONE OUTAGE. Up for a while, then a failure,
#      then three connections that each say hello and drop within seconds: ONE
#      'socket down' and ONE 'socket back up' for the lot. A hello is not
#      recovery - only a connection that stays up SOCKET_STABLE_SECS ends the
#      outage - or each flap would print two lines, each a wake-up.
_steady = [_HELLO] + [{"type": "keepalive-test"}] * 13 + [_disconnect("refresh_requested")]
_c4 = _sm_run([_FakeWS(_steady), _FakeWS([]), _FakeWS([_HELLO]), _FakeWS([_HELLO]), _FakeWS([_HELLO])],
              step=5.0)
_c4_lines = _lines(_c4[2])
check("19c-iv. a flapping connection prints one 'socket down' and one 'socket back up', not one per flap",
      len([ln for ln in _c4_lines if ln.startswith("WATCH-INFO socket down")]) == 1
      and len([ln for ln in _c4_lines if ln.startswith("WATCH-INFO socket back up")]) == 1
      and not [ln for ln in _c4_lines if ln.startswith("WATCH-ERROR")]
      and _c4[0].hellos == 4, f"hellos={_c4[0].hellos} lines={_c4_lines}")
# 19c-v. A RATE-LIMITED OPEN WAITS AS LONG AS SLACK SAYS, AND IS SEEN. Slack
#      answers a too-frequent apps.connections.open with HTTP 429 and a
#      Retry-After: the next attempt waits that long, not the 1 s backoff, and
#      the 'socket down' line says it in words - the follower drops any
#      WATCH-ERROR carrying `429`, and this line must reach the session.
#      CONTROL: the line, had it the status code, would still pass as WATCH-INFO;
#      the check is that it does not lean on that.
_RL = urllib.error.HTTPError("https://slack.com/api/apps.connections.open", 429, "Too Many Requests",
                             {"Retry-After": "30"}, None)
_c5 = _sm_run([_FakeWS([_HELLO])], step=1.0, open_fail={1: _RL})
_c5_down = [ln for ln in _lines(_c5[2]) if ln.startswith("WATCH-INFO socket down")]
check("19c-v. a 429 with Retry-After: 30 waits 30 s, and its 'socket down' line, free of '429', "
      "reaches the session", _c5[3][:1] == [30] and len(_c5_down) == 1 and "429" not in _c5_down[0]
      and "rate-limited" in _c5_down[0] and _FOLLOW.search(_c5_down[0]), f"waits={_c5[3]} lines={_lines(_c5[2])}")
# 19c-vi. THE FIRST CONNECTION AFTER A FAILED START reads 'socket connected':
#      there was no up for it to be 'back up' from (19c-v's run: an open refused
#      at boot, then the first hello).
check("19c-vi. after a failed first attempt, the first hello says 'socket connected', not 'back up'",
      any(ln.startswith("WATCH-INFO socket connected") for ln in _lines(_c5[2]))
      and not any("back up" in ln for ln in _lines(_c5[2])), f"lines={_lines(_c5[2])}")

# 19d. A SECOND CONNECTION ON THE SAME APP TOKEN IS SAID OUT LOUD. Slack gives
#      each event to ONE of an app's connections, so a second holder silently
#      takes part of this agent's events. Its hello says how many are open.
#      NEGATIVE CONTROL: one connection prints nothing.
_d2 = _sm_run([_FakeWS([{**_HELLO, "num_connections": 2}])], step=1.0)
_d1 = _sm_run([_FakeWS([_HELLO])], step=1.0)
check("19d. a hello reporting 2 connections prints a WATCH-ERROR naming them",
      any(ln.startswith("WATCH-ERROR") and "2 open Socket Mode connections" in ln for ln in _lines(_d2[2])),
      f"lines={_lines(_d2[2])}")
check("19d. NEGATIVE CONTROL: a hello reporting 1 connection prints no such line",
      not any("open Socket Mode connections" in ln for ln in _lines(_d1[2])), f"lines={_lines(_d1[2])}")


@contextlib.contextmanager
def _patched(**attrs):
    saved = {k: getattr(w, k, _ABSENT) for k in attrs}
    try:
        for k, v in attrs.items():
            setattr(w, k, v)
        yield
    finally:
        for k, v in saved.items():
            if v is _ABSENT:
                delattr(w, k)
            else:
                setattr(w, k, v)


def _sm_state():
    return {"channel_ts": _smts(0), "baseline_ts": _smts(0), "sweep_floor_ts": _smts(0), "threads": {}}


_SM_CH, _SM_DM = {"C1": "general"}, {"D1": "U0ADA"}


def _sm_deliver(events, states, api=None, channels=None, dms=None, retired=None):
    """Hand `events` to handle_socket_item as the socket thread would; return
    (stdout lines, stderr lines). Cursor files go to a scratch CACHE_DIR."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        for ev in events:
            item = ev if isinstance(ev, tuple) else ("event", ev, None)
            w.handle_socket_item(item, _SM_CH if channels is None else channels,
                                 _SM_DM if dms is None else dms, retired or set(), states)
    return out.getvalue().splitlines(), err.getvalue().splitlines()


def _sm_poll(cid, state, history, replies=(), is_dm=False):
    """One real poll_channel against a fixed page; its stdout lines."""
    def api(method, **p):
        if method == "conversations.history":
            return {"ok": True, "messages": sorted(history, key=lambda m: -float(m["ts"])), "has_more": False}
        if method == "conversations.replies":
            return {"ok": True, "messages": list(replies), "has_more": False}
        raise RuntimeError(method)
    out = io.StringIO()
    with _patched(api=api), contextlib.redirect_stdout(out):
        w.poll_channel(cid, "general" if not is_dm else _SM_DM[cid], state, is_dm=is_dm)
    return out.getvalue().splitlines()


# Under the REAL emit, for the reason section 18 gives. The cursor files the
# cases write go to a TemporaryDirectory that the block's end removes, so a run
# leaves nothing in the caller's TMPDIR.
with tempfile.TemporaryDirectory() as _sm_tmp, \
        _patched(time=_SM_CLOCK, CACHE_DIR=_sm_tmp, emit=_REAL_EMIT,
                 KNOWN_USERS={**w.KNOWN_USERS, "U0HOP": "Hopper"}):
    # 19e. AN EVENT PRINTS THE LINE THE POLL PRINTS, BYTE FOR BYTE. Each message
    #      is delivered once through the poll (a real poll_channel over a page
    #      holding it) and once as an event, each on a fresh cursor, and the two
    #      lines compared: a top-level post, another bot's post, a thread reply,
    #      a broadcast, a DM reply.
    _P = _smts(1)
    _parent = {"ts": _P, "user": "U0GRACE", "text": "parent", "thread_ts": _P, "reply_count": 1,
               "latest_reply": _smts(2)}
    _cases = [
        ("a top-level post", "C1", {"ts": _smts(2), "user": "U0ADA", "text": "hello   there\nfriend"}, [], False),
        ("another bot's post", "C1", {"ts": _smts(2), "user": "U0HOP", "bot_id": "B0HOP",
                                      "text": "agent here"}, [], False),
        ("a thread reply", "C1", {"ts": _smts(2), "user": "U0ADA", "text": "a reply", "thread_ts": _P},
         [_parent], False),
        ("a broadcast", "C1", {"ts": _smts(2), "user": "U0ADA", "text": "also sent",
                               "subtype": "thread_broadcast", "thread_ts": _P}, [], False),
        ("a DM reply", "D1", {"ts": _smts(2), "user": "U0ADA", "text": "dm reply", "thread_ts": _P},
         [_parent], True),
    ]
    for _name, _cid, _m, _page, _dm in _cases:
        # A reply's parent sits AT the channel cursor, so the poll prints the
        # reply alone - the line under comparison - and not its parent too.
        _is_reply = "thread_ts" in _m and _m.get("subtype") is None
        _fresh = {**_sm_state(), "channel_ts": _P} if _is_reply else _sm_state()
        _poll_lines = _sm_poll(_cid, dict(_fresh, threads={}), _page if _is_reply else [_m],
                               replies=[_parent, _m] if _is_reply else (), is_dm=_dm)
        _ev = {**_m, "type": "message", "channel": _cid, "event_ts": _m["ts"],
               "channel_type": "im" if _dm else "channel"}
        _ev_lines, _ev_err = _sm_deliver([_ev], {_cid: dict(_fresh, threads={})})
        check(f"19e. {_name}: the event's line is the poll's line, byte for byte",
              len(_poll_lines) == 1 and _ev_lines == _poll_lines and not _ev_err,
              f"poll={_poll_lines} event={_ev_lines} err={_ev_err}")

    # 19f. EVENT AND POLL DELIVER A MESSAGE ONCE, ACROSS A RESTART. M2 arrives as
    #      an event; M1, posted before it, never does (the reconnect gap). The
    #      cursor file is then read back from DISK into a fresh process's state,
    #      and the poll reads a page holding both: it delivers M1 and not M2.
    #      ⚠️ M1 is the teeth for "an event never moves a cursor": had the event
    #      advanced the channel cursor to M2, the poll would skip M1 for good.
    _M1 = {"ts": _smts(2), "user": "U0ADA", "text": "lost in the gap"}
    _M2 = {"ts": _smts(3), "user": "U0ADA", "text": "pushed"}
    _st = {"C1": _sm_state()}
    _f1, _ = _sm_deliver([{**_M2, "type": "message", "channel": "C1"},
                          {**_M2, "type": "message", "channel": "C1"}], _st)
    _disk = w.load_state("C1")
    check("19f. the event is delivered once, though Slack sent it twice",
          len(_f1) == 1 and "pushed" in _f1[0], f"lines={_f1}")
    check("19f. the delivery is on disk, keyed by its ts, and the cursor did NOT move",
          _disk.get("pushed") == {_M2["ts"]: None} and _disk["channel_ts"] == _smts(0), f"disk={_disk}")
    _f2 = _sm_poll("C1", _disk, [_M1, _M2])
    check("19f. after a restart the poll delivers the message the gap lost, and not the pushed one",
          len(_f2) == 1 and "lost in the gap" in _f2[0], f"poll lines={_f2}")
    check("19f. the poll's cursor passes the pushed message, which leaves the record (key and all)",
          _disk["channel_ts"] == _M2["ts"] and "pushed" not in _disk, f"state={_disk}")
    _f3, _ = _sm_deliver([{**_M1, "type": "message", "channel": "C1"},
                          {**_M2, "type": "message", "channel": "C1"}], {"C1": _disk})
    check("19f. an event for a message the poll already passed prints nothing", _f3 == [], f"lines={_f3}")
    # A reply: the event first, then the poll's thread read.
    _R = {"ts": _smts(5), "user": "U0ADA", "text": "pushed reply", "thread_ts": _P}
    _rs = {"C1": {**_sm_state(), "channel_ts": _P}}
    _r1, _ = _sm_deliver([{**_R, "type": "message", "channel": "C1"}], _rs)
    _r2 = _sm_poll("C1", _rs["C1"], [{**_parent, "latest_reply": _R["ts"]}], replies=[_parent, _R])
    check("19f. a reply pushed by an event is not delivered again by the poll's thread read",
          len(_r1) == 1 and "reply in thread" in _r1[0] and _r2 == []
          and _rs["C1"]["threads"].get(_P) == _R["ts"] and "pushed" not in _rs["C1"],
          f"event={_r1} poll={_r2} state={_rs['C1']}")

    # 19e-ii. AN UPLOAD - A FILE, A VOICE CLIP - IS DELIVERED BY ITS EVENT, NOT
    #      MINUTES LATER BY THE POLL. Slack's `message` event for an upload carries
    #      `subtype: file_share` and `files`; conversations.history lists the same
    #      message with no subtype. The event has the shape of Slack's event
    #      reference (docs.slack.dev/reference/events/message/file_share: text,
    #      files, user, upload, display_as_bot, ts, channel, event_ts,
    #      channel_type); the history message is the same upload as the poll reads
    #      it. 19e cannot see this: it builds its events FROM history messages.
    #      The event's line must be the poll's line, and the poll after it prints
    #      nothing.
    #      REGIME CONTROL: the poll's own rule refuses the raw event and takes the
    #      history form - otherwise the shapes do not differ where the bug did,
    #      and this measures nothing: NO VERDICT.
    _FILE = {"id": "F0UPLOAD1", "created": 1784577830, "timestamp": 1784577830, "name": "audio_message.webm",
             "title": "audio_message.webm", "mimetype": "audio/webm", "filetype": "webm", "pretty_type": "WebM",
             "user": "U0ADA", "editable": False, "size": 51234, "mode": "hosted", "is_external": False,
             "subtype": "slack_audio", "url_private": "https://files.slack.com/files-pri/X-F0UPLOAD1/audio_message.webm"}
    _UP_TS = _smts(60)
    _up_event = {"type": "message", "subtype": "file_share", "text": "", "files": [_FILE], "upload": True,
                 "user": "U0ADA", "display_as_bot": False, "ts": _UP_TS, "channel": "C1",
                 "event_ts": _UP_TS, "channel_type": "channel"}
    _up_hist = {"type": "message", "text": "", "files": [_FILE], "upload": True, "user": "U0ADA",
                "display_as_bot": False, "ts": _UP_TS}
    if w.is_deliverable(_up_event) or not w.is_deliverable(_up_hist):
        check("19e-ii. an upload's event prints the poll's line for it", False,
              "NO VERDICT - the poll's rule does not tell the event shape from the history shape")
    else:
        _up_poll = _sm_poll("C1", _sm_state(), [_up_hist])
        _ups = {"C1": _sm_state()}
        _up_ev, _up_err = _sm_deliver([_up_event], _ups)
        _up_after = _sm_poll("C1", _ups["C1"], [_up_hist])
        check("19e-ii. an upload's event (subtype file_share) prints the poll's line for it, at once",
              len(_up_poll) == 1 and _up_ev == _up_poll and not _up_err,
              f"poll={_up_poll} event={_up_ev} err={_up_err}")
        check("19e-ii. ...and the poll that reads the upload after it prints nothing",
              _up_after == [] and _ups["C1"]["channel_ts"] == _UP_TS, f"after={_up_after}")

    # 19f-ii. A BUSY CHANNEL'S SAFETY-NET POLL OWES NOTHING SOCKET MODE DELIVERED.
    #      260 top-level messages since the channel cursor, all delivered by their
    #      events. The poll's 50-message page does not reach the cursor, so it
    #      catches up - and must neither print a line nor announce that 200 were
    #      delivered and the rest were not: both halves would be false. It reads
    #      older pages to the cursor (two calls of 201), moves the cursor to the
    #      newest and empties `pushed`. With 5 of the 260 never pushed (lost in a
    #      reconnect gap), those 5 print, and nothing is announced.
    #      CONTROL: the same backlog with nothing pushed DOES announce, and prints
    #      200 lines - the scenario reaches the skip path the fix is about.
    def _busy_api(msgs, calls):
        newest_first = sorted(msgs, key=lambda m: -float(m["ts"]))

        def api(method, **p):
            calls.append(p)
            if method != "conversations.history":
                raise RuntimeError(method)
            at, lim = int(p.get("cursor") or 0), int(p["limit"])
            nxt = str(at + lim) if at + lim < len(newest_first) else ""
            return {"ok": True, "messages": newest_first[at:at + lim], "has_more": bool(nxt),
                    "response_metadata": {"next_cursor": nxt}}
        return api

    _busy = [{"ts": _smts(i), "user": "U0ADA", "text": f"busy {i}"} for i in range(1, 261)]

    _SOCKET_ON = "/configured/slack-app.key"   # Socket Mode configured: only its truth is read here

    def _busy_run(pushed_ts, msgs=None, socket=True):
        st = {**_sm_state(), "pushed": {t: None for t in pushed_ts}} if pushed_ts else _sm_state()
        calls, out, err = [], io.StringIO(), io.StringIO()
        with _patched(api=_busy_api(msgs or _busy, calls), APP_TOKEN_FILE=_SOCKET_ON if socket else None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            w.poll_channel("C1", "general", st)
        return out.getvalue().splitlines(), err.getvalue().splitlines(), st, calls

    _bc = _busy_run(None, socket=False)
    _bp = _busy_run([m["ts"] for m in _busy])
    _gap = {_smts(i) for i in (10, 70, 130, 190, 250)}
    _bg = _busy_run([m["ts"] for m in _busy if m["ts"] not in _gap])
    check("19f-ii. CONTROL: with nothing pushed the same backlog announces a skip and prints 200 lines",
          len(_bc[0]) == 200 and any("catch-up delivered the newest" in ln for ln in _bc[1]),
          f"lines={len(_bc[0])} err={_bc[1]}")
    check("19f-ii. all 260 pushed: no line, no false notice, cursor at the newest, pushed emptied",
          _bp[0] == [] and _bp[1] == [] and _bp[2]["channel_ts"] == _smts(260) and "pushed" not in _bp[2]
          and len(_bp[3]) == 3, f"lines={_bp[0][:3]} err={_bp[1]} calls={len(_bp[3])} state_keys={list(_bp[2])}")
    # 19f-iii. WHAT NEITHER PATH PRINTS IS OWED BY NOBODY. The review's mix: 205
    #      webhook posts (no user: the poll drops them, no event prints them) and
    #      40 human posts, all 40 pushed, in one window since the cursor.
    #      Counted as owed, the webhooks filled the cap: nothing printed, then
    #      "delivered the newest 240 ... were not delivered", and the sweep floor
    #      rose over them, where it could hide a reply a gap lost. Counted as the
    #      poll would print them: no line, no notice, the floor where it was.
    _mix = [({"ts": _smts(i), "user": "U0ADA", "text": f"human {i}"} if i % 6 == 0 else
             {"ts": _smts(i), "subtype": "bot_message", "bot_id": "B0HOOK", "text": f"hook {i}"})
            for i in range(1, 246)]
    _humans = [m["ts"] for m in _mix if m.get("user")]
    _mix_calls, _mout, _merr = [], io.StringIO(), io.StringIO()
    _mst = {**_sm_state(), "pushed": {t: None for t in _humans}}
    with _patched(api=_busy_api(_mix, _mix_calls), APP_TOKEN_FILE=_SOCKET_ON), contextlib.redirect_stdout(_mout), \
            contextlib.redirect_stderr(_merr):
        w.poll_channel("C1", "general", _mst)
    check("19f-iii. POSITIVE EVIDENCE: 40 pushed human posts among 205 webhook posts, past the page",
          len(_humans) == 40 and len(_mix) - len(_humans) == 205 and len(_mix_calls) >= 2,
          f"humans={len(_humans)} calls={len(_mix_calls)}")
    check("19f-iii. webhook posts are owed by nobody: no line, no notice, the sweep floor unmoved",
          _mout.getvalue() == "" and _merr.getvalue() == "" and _mst["sweep_floor_ts"] == _smts(0)
          and _mst["channel_ts"] == _smts(245) and "pushed" not in _mst,
          f"out={_mout.getvalue()[:200]!r} err={_merr.getvalue()!r} floor={_mst['sweep_floor_ts']}")
    check("19f-ii. 255 pushed and 5 lost in a gap: the 5 print, and nothing is announced",
          sorted(ln.rsplit(": ", 1)[1] for ln in _bg[0]) == sorted(f"busy {i}" for i in (10, 70, 130, 190, 250))
          and _bg[1] == [], f"lines={_bg[0]} err={_bg[1]}")

    # 19f-iv. A WEBHOOK FEED, WITH NOTHING PUSHED. 260 posts neither path prints
    #      since the cursor, so `pushed` stays EMPTY: what the catch-up owes is
    #      keyed on Socket Mode being configured, never on `pushed` holding
    #      anything. With the socket configured: no line, no notice, the sweep
    #      floor unmoved, the cursor at the newest.
    #      CONTROL: the same feed with no app token is today's poller, unchanged:
    #      one call, and the notice it has always printed.
    _feed = [{"ts": _smts(i), "subtype": "bot_message", "bot_id": "B0FEED", "text": f"feed {i}"}
             for i in range(1, 261)]
    _fs = _busy_run(None, msgs=_feed)
    _fc = _busy_run(None, msgs=_feed, socket=False)
    check("19f-iv. CONTROL: with no app token the webhook feed takes one call and announces, as today",
          len(_fc[3]) == 2 and any("catch-up delivered the newest" in ln for ln in _fc[1]),
          f"calls={len(_fc[3])} err={_fc[1]}")
    check("19f-iv. with the socket configured and nothing pushed, the feed owes nothing: no line, no "
          "notice, the floor unmoved",
          _fs[0] == [] and _fs[1] == [] and _fs[2]["sweep_floor_ts"] == _smts(0)
          and _fs[2]["channel_ts"] == _smts(260), f"out={_fs[0][:2]} err={_fs[1]} floor={_fs[2]['sweep_floor_ts']}")

    # 19g. WHAT THE POLL DROPS, AN EVENT DROPS. An edit, a delete, a join, this
    #      bot's own post, a webhook post with no user; a message in an MPIM (no
    #      discovery lists one), a channel not discovered yet, a retired one; a
    #      conversation whose first sight has not happened (the poll's first
    #      sight delivers its opening messages). None prints a line or records
    #      anything. NEGATIVE CONTROL: a plain message on the same state does.
    _BOT = w.BOT_USER
    _drop = [
        {"type": "message", "subtype": "message_changed", "channel": "C1", "ts": _smts(7),
         "message": {"user": "U0ADA", "text": "edited", "ts": _smts(2)}},
        {"type": "message", "subtype": "message_deleted", "channel": "C1", "ts": _smts(8),
         "deleted_ts": _smts(2), "previous_message": {"user": "U0ADA", "ts": _smts(2)}},
        {"type": "message", "subtype": "channel_join", "channel": "C1", "user": "U0GRACE", "ts": _smts(9)},
        {"type": "message", "channel": "C1", "user": _BOT, "bot_id": "B0SELF", "ts": _smts(10), "text": "me"},
        {"type": "message", "subtype": "bot_message", "channel": "C1", "bot_id": "B0HOOK", "ts": _smts(11)},
        {"type": "message", "channel": "G0MPIM", "channel_type": "mpim", "user": "U0ADA", "ts": _smts(12),
         "text": "group dm"},
        {"type": "message", "channel": "C0NEW", "user": "U0ADA", "ts": _smts(13), "text": "new channel"},
        {"type": "message", "channel": "C0RET", "user": "U0ADA", "ts": _smts(14), "text": "retired"},
        {"type": "message", "channel": "C0FRESH", "user": "U0ADA", "ts": _smts(15), "text": "no first sight"},
    ]
    _gs = {"C1": _sm_state(), "C0RET": _sm_state(), "C0FRESH": {}}
    _g, _g_err = _sm_deliver(_drop, _gs, channels={"C1": "general", "C0RET": "ret", "C0FRESH": "fresh"},
                             retired={"C0RET"})
    check("19g. edits, deletes, joins, own posts, webhooks, MPIMs, undiscovered, retired and "
          "first-sight-pending conversations print nothing",
          _g == [] and _g_err == [] and "pushed" not in _gs["C1"] and _gs["C0FRESH"] == {},
          f"lines={_g} err={_g_err} state={_gs}")
    _gc, _ = _sm_deliver([{"type": "message", "channel": "C1", "user": "U0ADA", "ts": _smts(16),
                           "text": "control"}], _gs)
    check("19g. NEGATIVE CONTROL: a plain message on the same state is delivered", len(_gc) == 1, f"{_gc}")

    # 19h. REACTIONS: EVERY ONE ADDED, BY ANYONE, EXCEPT THIS AGENT'S OWN - ONE
    #      LINE EACH, PUSH ONLY. Added by a person on this bot's message and on
    #      another person's; added by another bot (its [bot] marker from
    #      users.info, asked once per user), on this bot's reply and on a
    #      person's reply, each naming its thread because this process saw the
    #      reply's event; in a DM. A REMOVAL prints only from this bot's own
    #      message. Nothing for: this agent's own reaction, on its own message or
    #      anyone's; a removal from someone else's message; a reaction on a
    #      file; a re-sent reaction (same event_id).
    #      ⚠️ Each rule has its pair here, differing in the one field the rule
    #      reads: the same person's reaction on this bot's message and on
    #      another's (`item_user`), the agent's and another bot's (`user`), a
    #      removal and an addition on the same message (`type`).
    _users = []

    def _users_api(method, **p):
        _users.append(p.get("user"))
        if method == "users.info":
            return {"ok": True, "user": {"id": p["user"], "is_bot": p["user"] == "U0HOP"}}
        raise RuntimeError(method)

    def _react(kind, uid, cid, ts, eid=None, owner=None):
        return ("event", {"type": kind, "user": uid, "reaction": "white_check_mark",
                          "item_user": owner or _BOT,
                          "item": {"type": "message", "channel": cid, "ts": ts}, "event_ts": _smts(30)}, eid)

    _OWN, _GR, _S2, _S3 = _smts(20), _smts(21), _smts(2), _smts(3)
    # Fresh process memories: the cases above delivered replies whose threads
    # this process now remembers, as a real one would.
    with _patched(api=_users_api, _THREAD_OF={}, _REACTIONS_SEEN={}, _IS_BOT={}):
        _h_all, _h_err = _sm_deliver([
            {"type": "message", "channel": "C1", "user": _BOT, "bot_id": "B0SELF", "ts": _OWN,
             "thread_ts": _P, "text": "the bot's own reply"},
            {"type": "message", "channel": "C1", "user": "U0GRACE", "ts": _GR, "thread_ts": _P,
             "text": "a person's reply"},
            _react("reaction_added", "U0ADA", "C1", _S2, "Ev1"),
            _react("reaction_removed", "U0ADA", "C1", _S2, "Ev2"),
            _react("reaction_added", "U0HOP", "C1", _OWN, "Ev3"),
            _react("reaction_added", "U0HOP", "D1", _S2, "Ev4"),
            _react("reaction_added", _BOT, "C1", _S2, "Ev5"),
            _react("reaction_added", "U0ADA", "C1", _S2, "Ev1"),
            ("event", {"type": "reaction_added", "user": "U0ADA", "reaction": "eyes", "item_user": _BOT,
                       "item": {"type": "file", "file": "F0EXAMPLE"}, "event_ts": _smts(31)}, "Ev6"),
            _react("reaction_added", "U0ADA", "C1", _S3, "Ev9", owner="U0GRACE"),
            _react("reaction_added", _BOT, "C1", _S3, "Ev10", owner="U0GRACE"),
            _react("reaction_removed", "U0ADA", "C1", _S3, "Ev11", owner="U0GRACE"),
            _react("reaction_added", "U0HOP", "C1", _GR, "Ev12", owner="U0GRACE"),
        ], {"C1": _sm_state()})
    _h = [ln for ln in _h_all if " reaction :" in ln]
    _rl = "SLACK #general reaction :white_check_mark:"
    check("19h. a person's reaction on this bot's message: added and removed, one line each",
          f"{_rl} added by Ada (U0ADA) on [ts {_S2}]" in _h
          and f"{_rl} removed by Ada (U0ADA) on [ts {_S2}]" in _h, f"lines={_h}")
    check("19h. a person's reaction ADDED on another person's message prints",
          f"{_rl} added by Ada (U0ADA) on [ts {_S3}]" in _h, f"lines={_h}")
    check("19h. a bot's reaction prints, marked [bot], naming the thread of the bot's reply and of a "
          "person's reply this process saw",
          f"{_rl} added by Hopper [bot] (U0HOP) on reply in thread {_P} [ts {_OWN}]" in _h
          and f"{_rl} added by Hopper [bot] (U0HOP) on reply in thread {_P} [ts {_GR}]" in _h, f"lines={_h}")
    check("19h. a reaction in a DM reads `SLACK DM reaction ...`",
          f"SLACK DM reaction :white_check_mark: added by Hopper [bot] (U0HOP) on [ts {_S2}]" in _h,
          f"lines={_h}")
    check("19h. this agent's own reaction prints nothing, on its own message or another's",
          not any(_BOT in ln for ln in _h), f"lines={_h}")
    check("19h. a reaction REMOVED from another person's message prints nothing",
          f"{_rl} removed by Ada (U0ADA) on [ts {_S3}]" not in _h, f"lines={_h}")
    check("19h. six lines in all: the re-sent one and the one on a file print nothing; users.info is "
          "asked once per user", len(_h) == 6 and not _h_err and sorted(_users) == ["U0ADA", "U0HOP"],
          f"lines={_h} err={_h_err} users.info={_users}")
    check("19h. every reaction line starts `SLACK `, so the follower's default filter passes it",
          all(ln.startswith("SLACK ") for ln in _h) and _h, f"lines={_h}")

    # 19h-ii. users.info failing costs the marker, not the line: the line prints
    #      unmarked, and ONE WATCH-INFO says why, not one per reaction.
    def _no_users(method, **p):
        raise w.SlackApiError(method, "missing_scope")

    with _patched(api=_no_users, _IS_BOT={}, _BOT_LOOKUP_NOTED=set()):
        _h2, _h2_err = _sm_deliver([_react("reaction_added", "U0GRACE", "C1", _smts(2), "Ev7"),
                                    _react("reaction_added", "U0GRACE", "C1", _smts(2), "Ev8")],
                                   {"C1": _sm_state()})
    check("19h-ii. a failed users.info prints the line unmarked, and says so once",
          len(_h2) == 2 and "Grace (U0GRACE)" in _h2[0] and "[bot]" not in _h2[0]
          and len(_h2_err) == 1 and "missing_scope" in _h2_err[0], f"lines={_h2} err={_h2_err}")

    # 19i. THE ENVELOPES OF 19a, END TO END: everything was acked; the message
    #      and the reaction print a line each, and the app_mention (a repeat of
    #      the message) and the unknown event type print nothing.
    with _patched(api=_users_api, _THREAD_OF={}, _REACTIONS_SEEN={}, _IS_BOT={}):
        _i, _i_err = _sm_deliver(_a_items, {"C1": _sm_state()})
    check("19i. of the acked envelopes, the message and the reaction print one line each; "
          "the app_mention and the unknown type print nothing; the socket's own line goes to stderr",
          [ln.split(" ")[2] for ln in _i] == ["message", "reaction"]
          and [ln.split(" - ")[0] for ln in _i_err] == ["WATCH-INFO socket connected"],
          f"lines={_i} err={_i_err}")
    # 19i-ii. ⚠️ AND ON THEIR OWN. Above, the app_mention follows its message, so
    #      a watcher that took it FOR a message would be saved by the dedupe and
    #      still pass. Alone - an app_mention whose message event never came, and
    #      an unknown type shaped exactly like a message - neither prints.
    #      NEGATIVE CONTROL: the same fields as type `message` do print.
    _shape = {"channel": "C1", "user": "U0ADA", "ts": _smts(50), "text": "shaped like a message"}
    with _patched(_THREAD_OF={}):
        _i2, _i2_err = _sm_deliver([{**_shape, "type": "app_mention"},
                                    {**_shape, "type": "something_new"}], {"C1": _sm_state()})
        _i2c, _ = _sm_deliver([{**_shape, "type": "message"}], {"C1": _sm_state()})
    check("19i-ii. a lone app_mention and an unknown message-shaped type print nothing",
          _i2 == [] and _i2_err == [] and len(_i2c) == 1, f"lines={_i2} err={_i2_err} control={_i2c}")

    # 19j. ONE EVENT'S FAILURE COSTS NO OTHER. A cursor file holding a value that
    #      is not a ts raises inside the delivery: one WATCH-ERROR line, and the
    #      next event is delivered.
    _j, _j_err = _sm_deliver([{"type": "message", "channel": "C1", "user": "U0ADA", "ts": _smts(40), "text": "a"},
                              {"type": "message", "channel": "D1", "user": "U0ADA", "ts": _smts(41), "text": "b"}],
                             {"C1": {**_sm_state(), "baseline_ts": "not-a-ts"}, "D1": _sm_state()})
    check("19j. a delivery that raises is one WATCH-ERROR line, and the next event still arrives",
          len(_j) == 1 and "DM" in _j[0] and len(_j_err) == 1 and _j_err[0].startswith("WATCH-ERROR socket event"),
          f"lines={_j} err={_j_err}")


# 19k. THE SAFETY NET, in main()'s REAL loop. With the socket up the history
#      poll reads a conversation every SOCKET_POLL_EVERY polls; on EVERY poll
#      while the socket is down; on the first poll after a new hello (the
#      reconnect gap); and a conversation whose first sight is pending on every
#      poll. Events queued by the socket are delivered during the wait.
#      CONTROL: with no socket every conversation is read on every poll.
class _FakeSock:
    """What main() reads of a SocketMode: `live`, `hellos` and `events`, per
    poll. Its queue's wait counts a poll on the _Clock, as a sleep does."""

    def __init__(self, down=(), hellos=None, items=None):
        self.down, self.hello_at, self.items = set(down), dict(hellos or {0: 1}), dict(items or {})
        self.events = self

    @property
    def live(self):
        return w.time.polls not in self.down

    @property
    def hellos(self):
        return max(v for k, v in self.hello_at.items() if k <= w.time.polls)

    def get_nowait(self):
        if self.items.get(w.time.polls):
            return self.items[w.time.polls].pop(0)
        raise _queue.Empty

    def get(self, timeout=None):
        if self.items.get(w.time.polls):
            return self.items[w.time.polls].pop(0)
        w.time.sleep(timeout)
        raise _queue.Empty


def _ticks(log, cid):
    return [p for c, p in log if c == cid]


_k_log, _k_out = [], io.StringIO()
_k_sock = _FakeSock(down={4}, hellos={0: 1, 5: 2}, items={1: [
    ("event", {"type": "message", "channel": "C1", "user": "U0ADA", "ts": "1784577771.000001",
               "text": "pushed between polls"}, "Ev1"),
    ("line", "WATCH-INFO socket connected - test")]})
with _patched(SOCKET_POLL_EVERY=3, emit=_REAL_EMIT), contextlib.redirect_stdout(_k_out):
    _k_err, _ = _drive_main(7, {"C1": "one", "C3": "fresh"}, {}, sock=_k_sock, poll_log=_k_log,
                            empty_states=("C3",))
_kc_log = []
with _patched(SOCKET_POLL_EVERY=3):
    _drive_main(7, {"C1": "one"}, {}, poll_log=_kc_log)
check("19k. CONTROL: with no socket a conversation is read on every poll",
      _ticks(_kc_log, "C1") == [0, 1, 2, 3, 4, 5, 6], f"ticks={_ticks(_kc_log, 'C1')}")
check("19k. with the socket up: every 3rd poll, every poll it is down, the poll after a new hello",
      _ticks(_k_log, "C1") == [0, 3, 4, 5, 6], f"ticks={_ticks(_k_log, 'C1')}")
check("19k. a conversation whose first sight is pending is read on every poll",
      _ticks(_k_log, "C3") == [0, 1, 2, 3, 4, 5, 6], f"ticks={_ticks(_k_log, 'C3')}")
check("19k. an event queued between polls is delivered, and the socket's line printed",
      _k_out.getvalue().splitlines() == ["SLACK #one message [ts 1784577771.000001] Ada (U0ADA): "
                                         "pushed between polls"]
      and "WATCH-INFO socket connected - test" in _k_err, f"out={_k_out.getvalue()!r} err={_k_err}")

# 19k-ii. SWEEPS KEEP THEIR OWN SCHEDULE. With the socket up, only the history
#      PAGE waits for a safety-net poll: a reply in a thread whose parent is off
#      the page still needs its conversation's sweep, every SWEEP_EVERY polls at
#      its phase, from the edge the last page read reached. So with a socket the
#      sweeps run on exactly the polls they run on without one, and spend the
#      budget exactly as without one, saturation notices included - while the
#      pages are read only every SOCKET_POLL_EVERY polls (the positive evidence
#      that the socket path ran). Tied to the safety net, the sweeps of a
#      simulated day gave 23 budget-saturation notices against 0 without.
_k2_ids = {"C1": "one", "C2": "two", "C3": "three"}
_k2_sweeps, _k2_ctl, _k2_polls = [], [], []
with _patched(SOCKET_POLL_EVERY=5):
    _drive_main(20, _k2_ids, {}, sock=_FakeSock(), sweeps=_k2_sweeps, sweep_every=4, poll_log=_k2_polls)
    _drive_main(20, _k2_ids, {}, sweeps=_k2_ctl, sweep_every=4)
check("19k-ii. POSITIVE EVIDENCE: with the socket up the pages are read on the safety-net polls only",
      sorted(set(_ticks(_k2_polls, "C1"))) == [0, 5, 10, 15], f"C1 page reads={_ticks(_k2_polls, 'C1')}")
check("19k-ii. with the socket up, every sweep runs on the poll it runs on without one",
      _k2_sweeps == _k2_ctl and len(_k2_ctl) >= 12, f"socket={_k2_sweeps} control={_k2_ctl}")
_k2_g1, _k2_g0 = [], []
with _patched(SOCKET_POLL_EVERY=5):
    _k2_e1, _ = _drive_main(20, _k2_ids, {}, sock=_FakeSock(), sweep_greedy=_k2_g1, sweep_every=4)
    _k2_e0, _ = _drive_main(20, _k2_ids, {}, sweep_greedy=_k2_g0, sweep_every=4)
check("19k-ii. under contention the sweeps spend the budget, and say so, exactly as without a socket",
      _k2_g1 == _k2_g0 and _k2_g0
      and [ln for ln in _k2_e1 if "budget" in ln] == [ln for ln in _k2_e0 if "budget" in ln],
      f"socket={_k2_g1[:6]} control={_k2_g0[:6]} notices={[ln for ln in _k2_e1 if 'budget' in ln]}")

# 19l. `--once` NEVER OPENS A SOCKET. It is the smoke test that runs beside the
#      live watcher, and a second connection on the app token would take part of
#      its events. The daemon form, the CONTROL, does ask for one.
_l_calls = []


def _l_start():
    _l_calls.append(1)
    return None, None


_drive_main(1, {"C1": "one"}, {}, once=True, sock=_l_start)
_l_once = len(_l_calls)
_drive_main(1, {"C1": "one"}, {}, sock=_l_start)
check("19l. --once never starts Socket Mode; the daemon form does",
      _l_once == 0 and len(_l_calls) == 1, f"once={_l_once} daemon={len(_l_calls) - _l_once}")

# 19m. ONE CONNECTION PER APP TOKEN, ON THIS MACHINE. start_socket_mode takes
#      an exclusive flock on the token file: while another process holds it,
#      it opens nothing, says so, and the watcher polls. Free, it takes the lock
#      and holds it. The token's text appears in no line.
#      And an app token file that cannot be read is a WATCH-CONFIG stop naming
#      the key, as an unreadable bot token is.
import fcntl as _fcntl

with tempfile.TemporaryDirectory() as _md:
    _tok = os.path.join(_md, "slack-app.key")
    with open(_tok, "w") as _f:
        _f.write("xapp-1-A0EXAMPLE-0-not-a-real-token")
    _holder = os.open(_tok, os.O_RDONLY)
    _fcntl.flock(_holder, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
    _m_err = io.StringIO()
    with _patched(APP_TOKEN_FILE=_tok), contextlib.redirect_stderr(_m_err):
        _m_held = w.start_socket_mode()
    _fcntl.flock(_holder, _fcntl.LOCK_UN)
    check("19m. while another process holds the app token's lock, no socket opens and one line says so",
          _m_held == (None, None) and "another process holds a Socket Mode connection" in _m_err.getvalue(),
          f"returned={_m_held!r} err={_m_err.getvalue()!r}")
    # ⚠️ The `websockets` package is NOT a dependency of these cases: a stand-in
    # module, at a version and with a `connect` of the case's choosing, is put
    # where the watcher imports it from, so the lock and the dependency rule are
    # measured on any runner and nothing connects. Section 19q drives the real
    # library.
    import types as _types

    @contextlib.contextmanager
    def _ws_installed(client, version):
        mods = ("websockets", "websockets.sync", "websockets.sync.client")
        saved_mods = {k: sys.modules.get(k, _ABSENT) for k in mods}
        top = _types.ModuleType("websockets")
        top.__version__ = version
        sys.modules.update({"websockets": top, "websockets.sync": _types.ModuleType("websockets.sync"),
                            "websockets.sync.client": client})
        try:
            yield
        finally:
            for k, v in saved_mods.items():
                if v is _ABSENT:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v

    def _with_websockets(client, version="15.0.1"):
        """(what start_socket_mode returned, the WATCH-CONFIG text if it exited)."""
        _orig_start, w.SocketMode.start = w.SocketMode.start, lambda self: _started.append(self)
        try:
            with _ws_installed(client, version), _patched(APP_TOKEN_FILE=_tok), \
                    contextlib.redirect_stderr(_m_err):
                return w.start_socket_mode(), None
        except SystemExit as e:
            return (None, None), str(e)
        finally:
            w.SocketMode.start = _orig_start

    def _locked_elsewhere():
        try:
            _fcntl.flock(_holder, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        except OSError:
            return True
        _fcntl.flock(_holder, _fcntl.LOCK_UN)
        return False

    def _ok_connect(uri, *, open_timeout=10, ping_interval=20, ping_timeout=20, close_timeout=10,
                    logger=None, **kwargs):
        raise AssertionError("connect must not be reached")

    def _old_connect(uri, **kwargs):     # a client without the keepalive arguments, as 12 and 13
        raise AssertionError("connect must not be reached")

    _started = []
    _stand_in, _old_in = _types.ModuleType("websockets.sync.client"), _types.ModuleType("websockets.sync.client")
    _stand_in.connect, _old_in.connect = _ok_connect, _old_connect
    (_m_sock, _m_off), _ = _with_websockets(_stand_in)
    _m_locked = _locked_elsewhere()
    check("19m. a free token: Socket Mode starts and holds the lock against a second holder",
          _m_sock is not None and _m_off is None and _started == [_m_sock] and _m_locked,
          f"sock={_m_sock!r} locked={_m_locked}")
    if _m_sock is not None:
        os.close(_m_sock.lock_fd)
    _started.clear()
    # THE DEPENDENCY NEVER STOPS THE WATCHER. Missing, older than 15, or a 15
    # whose `connect` lacks the arguments the watcher passes: Socket Mode OFF
    # with a short, digit-free reason, no exit, nothing started or locked, and
    # one WATCH-INFO line naming the fix in apt's form beside pip's.
    for _case, _client, _ver in (("missing", None, "15.0.1"), ("13.1", _old_in, "13.1"),
                                 ("15 whose connect lacks the keepalive arguments", _old_in, "15.0.1")):
        _mark = len(_m_err.getvalue())
        (_s, _off), _ex = _with_websockets(_client, version=_ver)
        _said = _m_err.getvalue()[_mark:]
        check(f"19m. websockets {_case}: Socket Mode off with its reason, no stop, nothing started or "
              f"locked, the fix named (apt and pip)",
              _ex is None and _s is None and _off and not _re.search(r"\d", _off) and not _started
              and not _locked_elsewhere() and "python3-websockets" in _said and "requirements.txt" in _said,
              f"exit={_ex!r} off={_off!r} said={_said!r}")
    (_s16, _off16), _ex16 = _with_websockets(_stand_in, version="16.0")
    check("19m. websockets 16, whose connect takes the watcher's arguments, is accepted",
          _s16 is not None and _off16 is None and _ex16 is None, f"sock={_s16!r} off={_off16!r} exit={_ex16!r}")
    if _s16 is not None:
        os.close(_s16.lock_fd)
    _started.clear()

    # 19m-ii. ...IN main()'s REAL LOOP. With the package missing the daemon form
    #      reads every conversation on EVERY poll (the cadence without Socket
    #      Mode), says why Socket Mode is off in a WATCH-ERROR once an hour - a
    #      line with no digit in it, so the follower's `(?!.*429)` cannot drop it -
    #      and never exits: six polls three hours apart end by the harness's own
    #      stop, not a SystemExit. `--once` prints the same line, so the smoke
    #      test shows it.
    _m2_log, _m2_exit = [], None
    try:
        with _ws_installed(None, "15.0.1"), _patched(APP_TOKEN_FILE=_tok):
            _m2_err, _ = _drive_main(6, {"C1": "one"}, {}, sock=_REAL_START, poll_log=_m2_log,
                                     clock_step=1800.0)
            _m2_once, _ = _drive_main(1, {"C1": "one"}, {}, once=True, sock=_REAL_START)
    except SystemExit as e:
        _m2_err, _m2_once, _m2_exit = [], [], str(e)
    _m2_off = [ln for ln in _m2_err if ln.startswith("WATCH-ERROR socket off")]
    check("19m-ii. websockets missing: main() never exits, and reads the page on every poll",
          _m2_exit is None and _ticks(_m2_log, "C1") == [0, 1, 2, 3, 4, 5], f"exit={_m2_exit!r} reads={_m2_log}")
    check("19m-ii. ...and says why once an hour, in a digit-free line the follower passes",
          len(_m2_off) == 3 and all(_FOLLOW.search(ln) and not _re.search(r"\d", ln) for ln in _m2_off),
          f"lines={_m2_off}")
    check("19m-ii. --once shows the same line", any(ln.startswith("WATCH-ERROR socket off") for ln in _m2_once),
          f"once={_m2_once}")
    os.close(_holder)
    check("19m. the app token's text appears in no line", "not-a-real-token" not in _m_err.getvalue())
# An unreadable app token IS a broken config: WATCH-CONFIG - after a WATCH-ERROR
# line the follower passes, so the restart loop it causes is seen, not silent.
_rc, _out, _err = _run_with_cfg({**_BASE_CFG, "socket": {"app_token_path": "/nonexistent/slack-app.key"}},
                                "m.start_socket_mode()")
_m3 = [ln for ln in _err.splitlines() if ln.startswith("WATCH-ERROR config")]
check("19m. an unreadable app token file stops with WATCH-CONFIG, after a line the follower passes",
      _rc != 0 and "WATCH-CONFIG" in _err and "socket.app_token_path /nonexistent/slack-app.key" in _err
      and len(_m3) == 1 and _FOLLOW.search(_m3[0]), f"rc={_rc} err={_err[-400:]!r}")

# 19n. THE CONFIG SURFACE. `socket.app_token_path` switches Socket Mode on and
#      is expanded like token.path; SLACK_WATCH_APP_TOKEN_PATH outranks it, and
#      set EMPTY turns it off. `socket.poll_secs` (default 300) sets the safety
#      net, rounded to whole polls; SLACK_WATCH_SOCKET_POLL_SECS outranks it.
#      The example config, copied by every adopter, leaves it off.
_q = "print(m.APP_TOKEN_FILE, m.SOCKET_POLL_EVERY)"
_on = {**_BASE_CFG, "socket": {"app_token_path": "~/k/slack-app.key", "poll_secs": 31}}
_cases_n = [
    ("the example config leaves Socket Mode off; the safety net defaults to 300 s",
     _BASE_CFG, {}, f"None {round(300 / w.POLL_SECS)}"),
    ("socket.app_token_path turns it on, expanded; socket.poll_secs rounds to whole polls",
     _on, {}, f"{os.path.expanduser('~/k/slack-app.key')} {round(31 / w.POLL_SECS)}"),
    ("SLACK_WATCH_APP_TOKEN_PATH outranks the config", _on,
     {"SLACK_WATCH_APP_TOKEN_PATH": "/elsewhere/app.key"}, f"/elsewhere/app.key {round(31 / w.POLL_SECS)}"),
    ("SLACK_WATCH_APP_TOKEN_PATH set empty turns Socket Mode off", _on,
     {"SLACK_WATCH_APP_TOKEN_PATH": ""}, f"None {round(31 / w.POLL_SECS)}"),
    ("SLACK_WATCH_SOCKET_POLL_SECS outranks socket.poll_secs", _on,
     {"SLACK_WATCH_SOCKET_POLL_SECS": "50"}, f"{os.path.expanduser('~/k/slack-app.key')} {round(50 / w.POLL_SECS)}"),
]
for _name, _cfg_n, _env_n, _want in _cases_n:
    _rc, _out, _err = _run_with_cfg(_cfg_n, _q, env_extra=_env_n)
    check(f"19n. {_name}", _rc == 0 and _out == _want, f"rc={_rc} out={_out!r} want={_want!r} err={_err[-200:]!r}")
check("19n. the example config carries the socket block an adopter fills in",
      "app_token_path" in _BASE_CFG.get("socket", {}) and "poll_secs" in _BASE_CFG.get("socket", {}),
      f"socket={_BASE_CFG.get('socket')}")

# 19o. NO SECRET SURVIVES _redact: an app, bot or user token, and a wss:// URL.
_o = w._redact("open failed: xapp-1-A0X-1-abc xoxb-1-2-def xoxp-9-ghi at wss://wss-primary.slack.com/link/?ticket=t")
check("19o. _redact removes every token shape and the socket URL",
      not any(s in _o for s in ("xapp-", "xoxb-", "xoxp-", "wss://", "ticket")) and _o.startswith("open failed"),
      f"redacted={_o!r}")

# 19p. A DEAD CONNECTION IS NO TRACEBACK. websockets logs a dead connection
#      ("keepalive ping failed") with its traceback, and with no handler set up
#      Python's last-resort handler prints that to stderr, where the follower's
#      filter passes `Traceback` as a crash. The connection's logger has a
#      handler that writes nowhere and does not propagate: the same error
#      logged through it prints nothing.
#      NEGATIVE CONTROL: through a logger with no handler of its own - what
#      websockets uses unless told otherwise - it DOES print a Traceback, so
#      this capture can see one.
import logging as _logging
import threading as _threading


def _log_error_through(logger):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        try:
            raise ConnectionResetError("keepalive")
        except ConnectionResetError:
            logger.error("keepalive ping failed", exc_info=True)
    return err.getvalue()


_p_ctl = _log_error_through(_logging.getLogger("watch-test.websockets-default"))
if "Traceback" not in _p_ctl:
    check("19p. the connection's logger prints no traceback", False,
          f"NO VERDICT - the negative control printed no Traceback either: {_p_ctl!r}")
else:
    check("19p. the connection's logger prints no traceback, where websockets' default one does",
          _log_error_through(w._WS_LOGGER) == "", f"printed={_log_error_through(w._WS_LOGGER)!r}")

# 19q. THE REAL LIBRARY, against a local WebSocket server (no Slack): every case
#      above drives a scripted connection, and none of them can see websockets
#      itself - a version whose `connect` refuses this watcher's arguments, or a
#      logger that prints a traceback on a drop. Here `_socket_connect`, the
#      factory the watcher uses, connects for real: the server says hello, sends
#      one envelope, reads the ack, then drops the TCP connection without a
#      close frame. The ack must arrive, the event must be handed over, the drop
#      must come out as one `WATCH-INFO socket down` line, and stderr must stay
#      empty. Proxy variables are cleared for the run, so it measures the
#      library and not the network. websockets is this test's dependency
#      (installation/requirements.txt); without it there is NO VERDICT.
if w.websockets_problem() is not None:
    check("19q. a real connection: ack, hand-over, the drop as one line, nothing on stderr", False,
          f"NO VERDICT - {w.websockets_problem()} (install installation/requirements.txt)")
else:
    import websockets.sync.server as _wss

    _q_quiet = _logging.getLogger("watch-test.ws-server")
    _q_quiet.addHandler(_logging.NullHandler())
    _q_quiet.propagate = False
    _q_acks = []

    def _q_handler(conn):
        conn.send(_json.dumps(_HELLO))
        conn.send(_json.dumps(_env("live1", {**_SM_MSG, "ts": _smts(70)})))
        _q_acks.append(_json.loads(conn.recv(timeout=10)))
        conn.socket.close()          # a drop: no close frame

    _q_proxy = {k: os.environ.pop(k) for k in list(os.environ) if k.lower().endswith("_proxy")}
    _q_err, _q_opened = io.StringIO(), []
    try:
        with _wss.serve(_q_handler, "127.0.0.1", 0, logger=_q_quiet) as _q_server:
            _q_port = _q_server.socket.getsockname()[1]
            _threading.Thread(target=_q_server.serve_forever, daemon=True).start()

            def _q_open():
                _q_opened.append(1)
                if len(_q_opened) > 1:
                    _q_sock.stop()
                    raise _StopLoop
                return f"ws://127.0.0.1:{_q_port}/link"

            _q_conns = []

            def _q_connect(url):
                _q_conns.append(w._socket_connect(url))
                return _q_conns[-1]

            _q_sock = w.SocketMode(_q_open, _q_connect)
            with contextlib.redirect_stderr(_q_err):
                _q_sock.run()
            _q_server.shutdown()
    finally:
        os.environ.update(_q_proxy)
    _q_items = []
    while True:
        try:
            _q_items.append(_q_sock.events.get_nowait())
        except _queue.Empty:
            break
    _q_down = [ln for ln in _lines(_q_items) if ln.startswith("WATCH-INFO socket down")]
    check("19q. POSITIVE EVIDENCE: the real connection said hello and was opened again after the drop",
          _q_sock.hellos == 1 and len(_q_opened) == 2, f"hellos={_q_sock.hellos} opened={len(_q_opened)}")
    check("19q. the real library carries the ack, and the event is handed over",
          _q_acks == [{"envelope_id": "live1"}] and [i[2] for i in _q_items if i[0] == "event"] == ["Evlive1"],
          f"acks={_q_acks} items={_q_items}")
    check("19q. the drop comes out as one 'socket down' line, and nothing reaches stderr",
          len(_q_down) == 1 and _q_err.getvalue() == "", f"lines={_lines(_q_items)} stderr={_q_err.getvalue()!r}")
    # ⚠️ A quiet stderr above can be luck: this drop need not make the library
    # log. What 19p proved of the logger holds for a dead connection only if the
    # real connection logs THROUGH it, so that is asserted on the connection.
    check("19q. the real connection logs through the watcher's silent logger (19p), not websockets' own",
          len(_q_conns) == 1 and getattr(_q_conns[0].logger, "logger", None) is w._WS_LOGGER,
          f"logger={getattr(_q_conns[0].logger, 'logger', None) if _q_conns else None!r}")

# 19r. THE INSTALL CHECK SEES WHAT WOULD STOP THE WATCHER. With
#      socket.app_token_path set, installation/check's socket leg refuses an
#      app token file that is missing, unreadable, empty or not mode 600, and a
#      websockets the watcher refuses - each a state the watcher meets with
#      WATCH-CONFIG and its unit with a restart loop. Unset, it has nothing to
#      say. The leg is driven with a stand-in for the watcher module, so the
#      websockets verdict is the case's and not this machine's.
#      CONTROL: a readable, non-empty, mode-600 file with websockets fine passes.
import importlib.machinery as _im
import types as _types2

_r_chk = _im.SourceFileLoader("slack_install_check",
                              os.path.join(os.path.dirname(_SCRIPT), "installation", "check")).load_module()


def _r_leg(path, problem=None):
    return _r_chk.socket_problem(_types2.SimpleNamespace(
        APP_TOKEN_FILE=path, websockets_problem=lambda: problem, WEBSOCKETS_MIN=w.WEBSOCKETS_MIN))


with tempfile.TemporaryDirectory() as _rd:
    _rt = os.path.join(_rd, "slack-app.key")
    with open(_rt, "w") as _f:
        _f.write("app-level token stand-in")
    os.chmod(_rt, 0o600)
    _r_ok = _r_leg(_rt)
    _r_ws = _r_leg(_rt, "websockets 13.1 is installed for python3, and Socket Mode is tested on 15.x")
    os.chmod(_rt, 0o644)
    _r_644 = _r_leg(_rt)
    os.chmod(_rt, 0o000)
    _r_000 = _r_leg(_rt) if os.geteuid() != 0 else "root reads anything"
    os.chmod(_rt, 0o600)
    with open(_rt, "w"):
        pass
    _r_empty = _r_leg(_rt)
    _r_missing = _r_leg(os.path.join(_rd, "absent.key"))
check("19r. CONTROL: a readable mode-600 app token and a supported websockets pass; no token path, too",
      _r_ok is None and _r_leg(None) is None, f"ok={_r_ok!r}")
check("19r. an unsupported websockets is NOT INSTALLED, naming it", _r_ws and "websockets 13.1" in _r_ws,
      f"{_r_ws!r}")
check("19r. a token file of mode 644 is refused, with the chmod", _r_644 and "mode 644" in _r_644
      and "chmod 0600" in _r_644, f"{_r_644!r}")
check("19r. an unreadable token file is refused as unreadable, not as missing",
      _r_000 and "cannot be read" in _r_000, f"{_r_000!r}")
check("19r. an empty token file and a missing one are refused, each as itself",
      _r_empty and "empty" in _r_empty and _r_missing and "no app-level token file" in _r_missing,
      f"empty={_r_empty!r} missing={_r_missing!r}")

# 19r-ii. ...FOR EVERY AGENT, ON ITS OWN CONFIG, UNDER ITS UNIT'S PYTHON. A unit
#      runs its watcher on `<root>/<agent>/config/slack-watch.json`, which is
#      where adding-an-agent writes socket.app_token_path - never on the
#      install's config.json. So the check runs itself once per agent, in its
#      --socket-only mode, with that agent's config, the unit's env file and the
#      units' python. Four agents: one whose token is mode 644, one with no
#      socket block, one ready, and one whose env file turns Socket Mode off
#      over a token path that does not exist. Then the SAME root under a python
#      that cannot import websockets (`python3 -S`): the ready agent fails there
#      - the verdict is the unit's python's, not the check's.
with tempfile.TemporaryDirectory() as _ra:
    _r_bot = os.path.join(_ra, "bot.key")
    with open(_r_bot, "w") as _f:
        _f.write("bot token stand-in")

    def _r_agent(name, socket=None, mode=0o600, env=None):
        home = os.path.join(_ra, "agents", name, "config")
        os.makedirs(home)
        cfg_r = {**_BASE_CFG, "token": {"path": _r_bot}}
        if socket is not None:
            tok = os.path.join(_ra, f"{name}-app.key")
            if socket:
                with open(tok, "w") as f:
                    f.write("app token stand-in")
                os.chmod(tok, mode)
            cfg_r["socket"] = {"app_token_path": tok}
        with open(os.path.join(home, "slack-watch.json"), "w") as f:
            _json.dump(cfg_r, f)
        if env:
            with open(os.path.join(home, "slack-watch.env"), "w") as f:
                f.write(env)

    _r_agent("ana", socket=True, mode=0o644)
    _r_agent("bo")
    _r_agent("cy", socket=True)
    _r_agent("dee", socket=False, env="# Socket Mode off for now\nSLACK_WATCH_APP_TOKEN_PATH=\n")
    _r_args = (os.path.join(_ra, "agents"), "config/slack-watch.json", "config/slack-watch.env")
    _r_here = _r_chk.agent_socket_problems(_r_args[0], [sys.executable], *_r_args[1:])
    _r_bare = _r_chk.agent_socket_problems(_r_args[0], [sys.executable, "-S"], *_r_args[1:])
check("19r-ii. per agent: the mode-644 token is found, and nothing else under a python with websockets",
      len(_r_here) == 1 and _r_here[0].startswith("ana: ") and "mode 644" in _r_here[0]
      if w.websockets_problem() is None else False,
      f"problems={_r_here} websockets here: {w.websockets_problem()!r}")
check("19r-ii. per agent, under a python without websockets: the ready agent fails too, on websockets",
      [p.split(":")[0] for p in _r_bare] == ["ana", "cy"] and "websockets" in _r_bare[1]
      and "python3-websockets" in _r_bare[1], f"problems={_r_bare}")
check("19r-ii. a missing agents root is no agents, not a failure",
      _r_chk.agent_socket_problems(os.path.join(_ra, "nowhere"), [sys.executable], *_r_args[1:]) == [])

print()
if _failures:
    print(f"FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
    sys.exit(1)
print("ALL CHECKS PASSED")
