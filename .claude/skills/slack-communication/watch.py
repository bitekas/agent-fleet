#!/usr/bin/env python3
"""Slack multi-channel watcher - the poller behind the agent's live Slack inbox.

Polls Slack with the configured bot token and prints ONE LINE per new
DELIVERABLE message (top-level or thread reply): every message from anyone but
this bot itself that carries no subtype, plus thread replies also sent to the
channel (`thread_broadcast`, one line each, as a reply in its thread).
Designed to run under a Claude Code
persistent Monitor: each printed line is injected into the agent's session as a
wake-up event, which is how Slack messages reach the agent near-real-time
(~POLL_SECS latency; longer for a reply whose thread parent is off the poll's
page - SKILL.md) without any public endpoint. Mechanics (IDs, token, posting
recipes, this script's contract): SKILL.md beside this file. Policy (who may
request what, triage): the owning agent's charter, which the install's
CONTEXT.md for this skill names.

Socket Mode (opt-in, `socket.app_token_path`):
  Slack pushes each event over a WebSocket and the same line prints in about a
  second; a reaction prints a line of its own. The poll keeps running, slower,
  as the safety net for what a reconnect loses, and the two paths deliver each
  message once (`_prune_pushed`). Without the key nothing of it runs and the
  watcher is the poller described here. What it delivers, why the poll stays,
  the connection's lines and the one-connection-per-token guard: SKILL.md,
  "Socket Mode", the one statement of it.

Channel autodiscovery (no hardcoded channel list):
  The watcher polls EVERY channel the bot is a member of - PUBLIC and PRIVATE
  alike - discovered at runtime via `users.conversations`
  (`types=public_channel,private_channel`, one call returns both) and
  re-discovered every ~60s inside the poll loop - so `/invite`-ing the bot to a
  new channel (public or private) subscribes it WITHOUT a restart, and `/kick`
  unsubscribes it. **`/invite` (by a workspace human) is the subscription
  mechanism** - the bot has no `channels:join` scope and cannot add itself.
  Private channels emit identically to public ones (`SLACK #<name> ...`). No
  channel is privileged: discovery owns the watched set outright, there is no
  seeded home/default channel. On a discovery failure the watcher keeps polling
  the last known channel set (and never crashes). The one edge that follows: if
  the very FIRST discovery of a process fails or returns empty, the watched set
  is empty for that cycle and the watcher polls NOTHING, self-healing on the next
  ~60s rediscovery. Last-seen cursors are per-conversation files on disk (see
  State below), so whatever arrived during the gap is emitted by the first poll
  that does see the channel, back as far as THE WINDOW BOUND below allows.
  If the combined-types call ever loses the private scope (groups:read) it
  degrades to public-only with one logged line, re-probing combined types each
  rediscovery.

Direct messages (DMs to the bot):
  If the bot install has the `im:read` + `im:history` scopes, the same
  `users.conversations` discovery (a second call with `types=im`) picks up every
  open IM conversation with the bot, and DM messages emit as `SLACK DM ...` lines
  (unmistakably not a channel). If the scopes are absent (reinstall pending),
  the `types=im` probe returns `missing_scope`: the watcher logs ONE stderr line,
  falls back to channels-only, and re-probes on the normal ~60s rediscovery
  cadence - so DMs light up automatically once the scopes are granted, with no
  restart. (Private CHANNELS are covered by the combined channel-discovery call
  above - this fallback note is about IM/DMs only.)

Threads off the page, the catch-up, the sweep, the revival scan and THE WINDOW BOUND:
  How a reply is read when its parent has more newer top-level posts above it
  than the poll's 50-message page holds, or is older than the window, how a
  poll catches up after downtime, what all of it costs per poll, and what is
  still not read: SKILL.md, "Threads off the page, and the sweep". That
  section is the one statement of it.

Retiring a conversation Slack says is gone:
  A per-conversation poll failure is caught so one bad conversation cannot kill
  the whole watch - but a PERMANENT failure then repeats every POLL_SECS forever.
  (Real instance: a DM that stays in `users.conversations` discovery while
  `conversations.history` on it answers `channel_not_found` for a bot token.) So
  when a poll fails with such an error (`GONE_CONVERSATION_ERRORS`), that
  conversation is RETIRED for the rest of the process: ONE
  `WATCH-INFO retired ... (<id>): Slack says <reason>` line, and no further polls
  or lines for it. Every other exception keeps the per-poll `WATCH-ERROR` -
  deliberately, because a fault that can end needs repetition to show it has not
  ended. A retirement survives rediscovery while the conversation is still
  discovered; if it drops out of discovery and later returns, it is probed once
  more. Retirement is process-scoped, so a restart re-probes everything.
  ⚠️ The membership test for that set is NOT "is this error permanent?" but "is
  this an error DISCOVERY WILL NOT NOTICE?" - a kicked bot (`not_in_channel`) and
  an archived channel (`is_archived`) both leave the watched set at the next
  ~60s rediscovery on their own, so retiring them would buy ~12 suppressed lines
  and risk retiring a LIVE conversation forever on a transient. The set and that
  argument are at `GONE_CONVERSATION_ERRORS` below; read it before adding a code.
  ⚠️ The cost of a retirement: that conversation is watched by NOTHING until the
  watcher restarts, its one line is the only notice, and its cursor stops
  advancing - so if it is ever un-retired by leaving and re-entering discovery,
  the backlog it resumes from is subject to THE WINDOW BOUND (SKILL.md) like
  any other gap.

Usage (from any directory; <skill dir> is the directory holding this file):
  SLACK_WATCH_CONFIG=<config> python3 <skill dir>/watch.py          # poll loop (the service)
  SLACK_WATCH_CONFIG=<config> python3 <skill dir>/watch.py --once   # one poll, one full sweep, one revival step
                                                  # (smoke test; ⚠️ writes the cursors - SKILL.md)

Is it armed?  pgrep -af "[s]lack-communication/watch.py"     (macOS: pgrep -fl)

State (last-seen ts per thread) lives in one file PER CHANNEL,
<state.dir>/<state.prefix>-<channel_id>.json, so a re-armed monitor in a new
session does NOT replay old messages. A channel seen for the first time (no state
file yet) is baselined by looking for the bot's OWN channel_join marker in a
short recent window (RECENT_JOIN_WINDOW_SECS): if the bot was just invited, the
cursor is set to the join ts and deliverable messages posted after the join are
emitted
- so a message sent between the invite and the first discovery poll is NOT
swallowed. If no recent join is found (returning session, months-old membership),
the cursor baselines to "now" and nothing historical is emitted (replay guard).
A first-seen DM has no channel_join marker to key off, so it baselines instead to
"now" minus a short window (DM_BASELINE_WINDOW_SECS) - enough that the opening
message that made the DM discoverable isn't swallowed by discovery lag, bounded
so months-old DM history is never replayed.
The baseline applied at first sight is stored alongside the cursor and is from
then on the floor under EVERY cursor in that conversation: no message, top-level
or thread reply, with a ts earlier than it is ever emitted, while a reply posted after it is emitted even when its
thread's parent is older than the baseline. Pre-existing cursor files carry no
stored baseline and are never given one - they fall back to the channel cursor
already on disk, so nothing old is replayed on upgrade. Every cursor file also
carries `sweep_floor_ts` (SKILL.md, the sweep floor), and while a revival cycle
is in progress `revival_ts`, its position (SKILL.md, the revival scan). The
bot's own messages and join/system subtypes are skipped; a `thread_broadcast` is
not (Who gets delivered).
Requires only stdlib + the token file; no MCP, no Slack SDK. Socket Mode alone
also needs the `websockets` package (its sync client), imported only when an app
token is configured; without it the watcher says so once and polls.

Who gets delivered:
  Everyone but this bot. A message from another user is delivered whether that
  user is a human or a bot - every post an agent makes through
  `chat.postMessage` carries `bot_id`, and nothing in this file reads that field
  to decide delivery. A bot's line is marked ` [bot]` so a reader can tell an
  agent from a colleague, derived from the message itself and from no config.
  A message carrying a subtype is an event and is dropped, except
  `thread_broadcast`: a thread reply also sent to the channel is correspondence,
  delivered once, from history, as a `reply in thread <thread_ts>` line
  (`is_deliverable`, `_read_thread`).
  ⚠️ CHANNEL MEMBERSHIP IS THE ONLY CONTROL OVER WHAT REACHES THE SESSION. The
  watcher polls every conversation the bot belongs to, so a bot that is a member
  of a channel a machine feed writes to receives that feed, message for message,
  waking the session on each one. `/invite` subscribes and `/kick` unsubscribes;
  there is no per-sender filter to fall back on. Delivery is not authorization
  either: whether a sender may ASK this agent for anything is the agent's
  charter's call, the same for a bot's UID as for a human's.

Configuration: NOTHING workspace-, deployment- or person-specific is hardcoded
here - workspace/bot IDs, the token path, the owning CLAUDE_CONFIG_DIR, the state
prefix, the poll tunables and the known-user labels all live
in the config SLACK_WATCH_CONFIG names - the ONLY way this script is configured
(the transport's watcher contract), so it is required and an unset variable is
a WATCH-CONFIG exit. Required keys are fatal when absent (naming the key); only
poll.*, socket.* and slack.* default. Run against a different workspace by pointing
SLACK_WATCH_CONFIG at another copy - no code change. Give it its own
state.prefix so the two watchers' cursors and locks stay independent.
"""
import datetime
import fcntl
import http.client
import json
import logging
import math
import os
import queue
import re
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

# --- configuration -------------------------------------------------------
# NOTHING workspace-, deployment- or person-specific is hardcoded in this file.
# It all lives in the config SLACK_WATCH_CONFIG names, and the variable is
# REQUIRED: this directory holds the mechanism only, so there is no config beside
# this script to fall back on, and a guessed path would read some other watcher's
# config. Every service that runs the watcher sets the variable.
CONFIG_FILE = os.environ.get("SLACK_WATCH_CONFIG")
_REQUIRED = object()


def _load_config(path: str | None) -> dict:
    if path is None:
        sys.exit("WATCH-CONFIG SLACK_WATCH_CONFIG is not set: point it at this watcher's config "
                 "(the install's own is `fleet where slack-communication config.json`)")
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        sys.exit(f"WATCH-CONFIG missing config file: {path}")
    except json.JSONDecodeError as e:
        sys.exit(f"WATCH-CONFIG {path}: not valid JSON - {e}")


CONFIG = _load_config(CONFIG_FILE)


def cfg(dotted: str, default=_REQUIRED):
    """Read a dotted key out of CONFIG.

    A missing REQUIRED key exits loudly naming the key, rather than defaulting.
    Silently defaulting an identity value is how a watcher ends up polling the
    wrong workspace, or answering to an owner that is not the one configured -
    failures that look like "Slack is quiet" rather than like a broken config.
    """
    node = CONFIG
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            if default is _REQUIRED:
                sys.exit(f"WATCH-CONFIG {CONFIG_FILE}: missing required key '{dotted}'")
            return default
        node = node[part]
    return node


def _strip_comments(d: dict) -> dict:
    """Drop the _comment keys config.json uses for documentation (JSON has no
    comment syntax), so they can never be mistaken for data."""
    return {k: v for k, v in d.items() if not k.startswith("_")}


API_BASE = cfg("slack.api_base", default="https://slack.com/api").rstrip("/")
# The workspace this config is FOR. Checked against the token's own team at
# startup (see main) - a config and a token that disagree is a misconfiguration,
# never something to poll through.
TEAM_ID = cfg("workspace.team_id")
WORKSPACE_DOMAIN = cfg("workspace.domain")
BOT_USER = cfg("bot.user_id")
# Display labels only. AUTHORIZATION lives in the agent charter named by the
# config's owner and is enforced per raw UID - every emit line carries the raw
# ID, so an unlabelled sender is still authorized correctly.
KNOWN_USERS = _strip_comments(cfg("known_users", default={}))
# Only this CLAUDE_CONFIG_DIR may run the watcher (enforced in main()).
OWNER_CONFIG_DIR = cfg("owner.claude_config_dir")

POLL_SECS = float(os.environ.get("SLACK_WATCH_POLL_SECS", cfg("poll.poll_secs", default=5)))
# Re-discover channel membership on this cadence (one extra API call).
REDISCOVER_EVERY = max(1, round(float(cfg("poll.rediscover_secs", default=60)) / POLL_SECS))
# On first sight of a channel, look this far back for the bot's own channel_join
# marker. If found, the bot was just invited and messages posted between the
# invite and this first poll are replayed (ts > join). Longer than the rediscovery
# cadence with generous slack; short enough that a returning session with
# months-old membership finds no join and safely baselines to "now".
RECENT_JOIN_WINDOW_SECS = float(
    os.environ.get("SLACK_WATCH_JOIN_WINDOW_SECS", cfg("poll.recent_join_window_secs", default=600))
)
# First sight of a DM: an IM carries NO channel_join marker, so the invite-race
# heuristic above can't apply. A DM only becomes discoverable once its opening
# message is sent, and discovery lags that by up to the rediscovery cadence.
# So baseline a first-seen DM to "now" minus this window and emit deliverable
# messages inside it - the opening message (and anything in the discovery gap) is surfaced,
# while months-old DM history is never replayed. The default 90s = the ~60s
# rediscovery cadence + 30s margin for poll jitter / clock skew.
DM_BASELINE_WINDOW_SECS = float(
    os.environ.get("SLACK_WATCH_DM_WINDOW_SECS", cfg("poll.dm_baseline_window_secs", default=90))
)
# The window, the sweep cadence and the sweep budget: what each governs, and the
# arithmetic the budget's default is sized by, is SKILL.md's "Threads off the
# page, and the sweep" - the one statement of it.
# ⚠️ WINDOW_SECS is a constant, not a config key: it is a delivery promise, and two
# watchers keeping different promises would be one fleet with two contracts.
WINDOW_SECS = 7 * 24 * 3600
SWEEP_SECS = float(os.environ.get("SLACK_WATCH_SWEEP_SECS", cfg("poll.sweep_secs", default=300)))
SWEEP_EVERY = max(1, round(SWEEP_SECS / POLL_SECS))
SWEEP_BUDGET = int(os.environ.get("SLACK_WATCH_SWEEP_BUDGET", cfg("poll.sweep_budget", default=3)))
# The revival scan (SKILL.md, the same section): history older than the window, back
# to REVIVAL_HORIZON_SECS, at most REVIVAL_PAGES history pages per completed sweep.
# ⚠️ REVIVAL_HORIZON_SECS is a constant for WINDOW_SECS's reason: it is a delivery
# promise. REVIVAL_PAGES is a constant too, though it is a cost: every call the scan
# makes comes out of poll.sweep_budget and its cadence is poll.sweep_secs, the two
# keys that already size the sweep, so a third key would size the same calls twice.
REVIVAL_HORIZON_SECS = 90 * 24 * 3600
REVIVAL_PAGES = 1
# At most one budget-saturation WATCH-INFO line this often (`_note_saturation`).
SATURATION_NOTE_SECS = 3600
# A line delivered this long after its message was posted says so (`emit`).
LATE_SECS = 3600
# The most top-level lines one catch-up delivers per conversation: the newest ones.
CATCHUP_LINES = 200
# The most history calls one catch-up makes when Socket Mode already delivered
# part of the backlog (`_catch_up`): a runaway bound. The cursor trails by one
# safety-net interval, so a page or two in practice.
CATCHUP_PAGES = 10

# ${NAME:-default}, expanded before $NAME and before ~. Kept as its own function
# because NO SINGLE stdlib call does all three: os.path.expandvars knows nothing
# about `:-` or `~`, and os.path.expanduser knows nothing about variables. A
# config naming a secrets store as ${SOME_SECRETS_DIR:-$HOME/.some-secrets} is
# unusable unless all three layers run, in this order.
_DEFAULTED = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):-([^{}]*)\}")
_MAX_EXPANSIONS = 10


def expand_path(raw: str) -> str:
    """Expand ${VAR:-default}, then $VAR / ${VAR}, then a leading ~.

    `or`, not a dict default, implements shell `:-` semantics: an EMPTY variable
    takes the default too, which is what a caller that exported the variable to
    the empty string means.

    An unset variable with NO default is left as the literal `$NAME` by
    expandvars, so the path simply does not exist and every caller reports the
    unexpanded text - which names the variable nobody set. That is the intended
    failure: substituting a guess would silently read the wrong file.
    """
    # BOUNDED, not `while it changes`. The loop repeats only to reach a nested
    # ${A:-${B:-c}}, which is at most a handful of levels; an env var whose own
    # value re-introduces the pattern would otherwise grow the string forever
    # and this function would never return. A hang is the worst failure
    # available here - a watcher that never starts and a check that never
    # answers both look like "still working" - so the loop stops and the
    # remaining text is left literal, which fails loudly instead.
    for _ in range(_MAX_EXPANSIONS):
        prev = raw
        raw = _DEFAULTED.sub(
            lambda m: os.environ.get(m.group(1)) or m.group(2), raw)
        if raw == prev:
            break
    return os.path.expanduser(os.path.expandvars(raw))


# The key file lives OUTSIDE any checkout, so this script anchors nothing to a
# checkout root and needs no worktree special case: every worktree, every clone and
# every cwd resolve the same file. `token.path` carries the whole location.
TOKEN_FILE = expand_path(cfg("token.path"))
# Where the cursors and the lock live. config's state.dir wins; without it they
# fall back to the XDG cache directory.
#
# ⚠️ `or`, NOT os.environ.get's default argument: the default fires only when the
# variable is ABSENT, while the XDG spec says an EMPTY value means unset too. Set
# XDG_CACHE_HOME="" and .get returns "", os.path.join("", name) yields a RELATIVE
# path, and every cursor and the lock land in whatever the working directory
# happens to be - so the watcher re-baselines every conversation to "now" and a
# second watcher started from a different directory takes a different lock and
# runs concurrently, double-emitting. That is the exact failure state.prefix
# exists to prevent, reached without touching the prefix.
_STATE_DIR = cfg("state.dir", "") or os.environ.get("XDG_CACHE_HOME") or "~/.cache"
# expand_path, NOT expanduser: `state.dir` sits in the same config file as
# `token.path`, whose comment advertises ${VAR:-default}, so that is the form an
# author will reach for here too. Under expanduser alone it stays literal, which
# makes it RELATIVE - and a relative CACHE_DIR is precisely the disaster the
# block above describes, reached by a different door.
CACHE_DIR = expand_path(_STATE_DIR)
# ⚠️ config's state.prefix is LIVE ON-DISK STATE, not a name - see its _comment in
# config.example.json before changing it. Two workspaces get two prefixes, which is what
# keeps their cursors and their single-instance locks independent.
STATE_PREFIX = cfg("state.prefix")
# Single-instance lock is channel-independent (one watcher covers all channels).
LOCK_FILE = os.path.join(CACHE_DIR, f"{STATE_PREFIX}.lock")


def state_file(channel_id: str) -> str:
    return os.path.join(CACHE_DIR, f"{STATE_PREFIX}-{channel_id}.json")


# --- Socket Mode (opt-in) --------------------------------------------------
# What it delivers, what the operator enables in the Slack app, and why the poll
# stays: SKILL.md, "Socket Mode" - the one statement of it. Off unless
# `socket.app_token_path` names the app-level (`xapp-`) token's file; the env
# override wins, and set EMPTY it turns Socket Mode off without a config edit.
# Off, nothing below runs and the watcher is the poller it has always been.
# ⚠️ The token is read by api() for one call and is never printed: the URL that
# call returns carries a ticket, so it is never printed either (`_redact`).
_APP_TOKEN_PATH = os.environ.get("SLACK_WATCH_APP_TOKEN_PATH",
                                 cfg("socket.app_token_path", default="")) or ""
APP_TOKEN_FILE = expand_path(_APP_TOKEN_PATH) if _APP_TOKEN_PATH else None
# While the socket is up, every conversation's history is still read once every
# SOCKET_POLL_EVERY polls - the safety net for an event lost in a reconnect gap.
# Rounded to whole polls, so the rest of the loop keeps counting in polls.
SOCKET_POLL_SECS = float(os.environ.get("SLACK_WATCH_SOCKET_POLL_SECS",
                                        cfg("socket.poll_secs", default=300)))
SOCKET_POLL_EVERY = max(1, round(SOCKET_POLL_SECS / POLL_SECS))


class SlackApiError(RuntimeError):
    """A Slack call that answered `{"ok": false, "error": "<code>"}`.

    Carries the error CODE as an attribute so a caller can branch on it without
    parsing it back out of the message. It subclasses RuntimeError and keeps the
    exact `"<method>: <code>"` message the watcher has always printed, so every
    existing `except RuntimeError` and every WATCH-ERROR line is unchanged.

    ⚠️ `.code` exists so `gone_conversation_reason()` never has to re-derive the
    code from `str(exc)`. That parse (an `rsplit(":", 1)` on the message) is
    correct only for as long as the message stays exactly two colon-separated
    fields - and it fails SILENTLY IN BOTH DIRECTIONS the moment it does not: a
    real gone-code stops matching and the flood returns, or an unrelated message
    tail starts matching and a LIVE conversation is retired. Nothing reds;
    appending one detail to the message below is all it takes. If you
    add fields to this message, `.code` is why you do not have to think about it.
    """

    def __init__(self, method: str, code: str):
        super().__init__(f"{method}: {code}")
        self.method = method
        self.code = code


# How many times a single Slack call may be ISSUED before its read failure is
# allowed out. 3 = the first try plus two retries.
#
# ⚠️ WHAT THIS IS FOR, AND WHAT BREAKS IF THE RETRY IS REMOVED. A large
# `conversations.history` body (a DM full of image messages is ~260 KB) can be
# cut mid-body by the far side closing the connection cleanly, which surfaces as
# `http.client.IncompleteRead(<n> bytes read, <m> more expected)` where n+m is
# the Content-Length. Measured: the cut lands at ~66,316 bytes = the client's
# ~64 KiB TCP receive window, i.e. it is the amount of data in flight and NOT a
# property of the body, which is why the same offset recurs across unrelated
# response sizes. It is a link-level event, so it is NOT reproducible on demand
# from a healthy link - `watch.test.py` §16 is the only repeatable measurement
# of this code path and the reason it is written against a fake response object
# rather than the network.
# Without the retry every hit costs one per-poll WATCH-ERROR line and that
# conversation's poll: `poll_channel()` raises before `save_state()`, so no
# message is lost, but delivery waits a full POLL_SECS and the operator reads a
# real error for a condition that clears on the next request (measured: a
# direct re-fetch of the same URL returns the whole body in ~1.3 s).
#
# ⚠️ WHY THE RETRY WRAPS ONLY THE READ. The `ok:false` check is deliberately
# OUTSIDE the loop. A Slack-level error is an ANSWER, not a failed read -
# re-issuing it would triple the request rate on exactly the conditions
# (`ratelimited`) where that is worst, and would triple the probe count that
# section 15's retirement guard counts. `watch.test.py` §16c pins that.
#
# ⚠️ WHY THE LAST ERROR IS RE-RAISED UNCHANGED. A persistent fault must still
# reach the per-conversation WATCH-ERROR guard in `main()` as its original
# exception class. Swallowing it here - returning `{}`, or an empty message list
# - would make a broken read indistinguishable from a quiet conversation, which
# is the ALIVE AND SILENT state described below and the worst one the watcher
# has. `watch.test.py` §16b pins that.
_READ_ATTEMPTS = 3
# The read failures that are worth re-issuing: a clean peer FIN mid-body, a
# reset, and a read that outran the timeout. `socket.timeout` is an alias of
# `TimeoutError` on python >= 3.10, which watch.test.py already requires.
_RETRYABLE_READ_ERRORS = (http.client.IncompleteRead, ConnectionResetError, TimeoutError)


def api(method: str, *, token_file: str | None = None, post: bool = False, **params) -> dict:
    """One Slack Web API call with the bot token, or with the token in
    `token_file` (Socket Mode's app-level token). `post` sends the params as a
    form body instead of a query string: `apps.connections.open` is documented as
    a POST. The token travels in the header only, never in the URL or a message."""
    with open(token_file or TOKEN_FILE) as f:
        token = f.read().strip()
    if post:
        url, body_out = f"{API_BASE}/{method}", urllib.parse.urlencode(params).encode()
    else:
        url, body_out = f"{API_BASE}/{method}?" + urllib.parse.urlencode(params), None
    for attempt in range(_READ_ATTEMPTS):
        req = urllib.request.Request(url, data=body_out, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                # Read the body, then parse. `IncompleteRead.partial` is
                # deliberately dropped: a truncated body is truncated JSON.
                body = resp.read()
            break
        except _RETRYABLE_READ_ERRORS:
            if attempt == _READ_ATTEMPTS - 1:
                raise
            time.sleep(0.5 * (attempt + 1))
    data = json.loads(body)
    if not data.get("ok"):
        raise SlackApiError(method, str(data.get("error")))
    return data


# Slack error codes that mean "this conversation is GONE, and DISCOVERY WILL NOT
# NOTICE", as opposed to "this call failed". A conversation that answers one of
# these answers it again on the next poll, and on every poll after that, forever
# - so the per-conversation WATCH-ERROR guard in main(), which exists to keep ONE
# bad conversation from killing the whole watch, turns a permanent condition into
# one line every POLL_SECS. Measured consequence, and the reason this set exists:
# a DM to a deactivated/Slackbot-style user stays in `users.conversations`
# discovery while `conversations.history` on it answers `channel_not_found` for a
# bot token, permanently - ~720 lines an hour at the default 5s poll, each one a
# Monitor wake-up event, until Monitor's own rate limiter stops the monitor
# outright. The watcher is then ALIVE AND SILENT, which is the worst state it
# has: nothing errors, nothing arrives, and the operator's only evidence is an
# absence.
#
# ⚠️ WHAT BREAKS IF THIS SET IS WIDENED. Retirement means this process stops
# polling that conversation and says nothing further about it, until the watcher
# restarts. That is correct ONLY where no retry AND NO REDISCOVERY can clear the
# condition. Everything not named here deliberately keeps the per-poll
# WATCH-ERROR: for a fault that can end, repetition IS the signal that it has not
# ended yet.
#
# ⚠️ THE MEMBERSHIP TEST IS "DOES DISCOVERY ALREADY FIX THIS?", NOT "IS THIS
# ERROR PERMANENT?" - and that is why `not_in_channel` and `is_archived` are NOT
# members, though both READ as permanent and both were in the first draft of this
# set. Discovery is itself the self-healing mechanism for them:
#   not_in_channel - the bot was kicked. `discover_channels` calls
#                    `users.conversations`, which lists only conversations the
#                    caller BELONGS TO, so the next rediscovery drops the channel
#                    from the watched set on its own.
#   is_archived    - both discovery calls pass `exclude_archived=true`, so the
#                    next rediscovery drops it on its own.
# For either, retiring buys only the lines between the event and the next
# rediscovery - at the defaults, 60s/5s = 12 polls, i.e. ~12 WATCH-ERROR lines,
# once, which is a normal transient and not a flood. What it RISKS is the whole
# failure this guard is supposed to prevent, pointed the other way: if such an
# error ever arrives transiently - a freshly `/invite`d channel whose membership
# is visible to `users.conversations` before the read path agrees, so poll #1
# answers `not_in_channel` - the channel is retired on its first ever poll and
# stays retired, because the bot IS a member, so it never leaves discovery and
# the prune in main() never clears it. A live channel then goes dark for the rest
# of the process behind ONE line, and that line is easy to miss precisely because
# it is not a flood. Trading ~12 transient lines for that is a bad trade in both
# directions at once, so the set holds the ONE code where discovery is proven not
# to help: `channel_not_found` on a conversation discovery keeps returning is
# self-contradictory and, measured, permanent. That contradiction IS the
# membership test.
#
# Provenance, against Slack's own reference (fetched 2026-09-12,
# docs.slack.dev/reference/methods/{conversations.history,conversations.replies}):
# `channel_not_found` is documented on BOTH read methods, and is the observed
# case. Also deliberately absent, each a permanent-LOOKING read failure that
# discovery does not clear: `channel_is_limited_access` and
# `method_not_supported_for_channel_type` are documented but have never been
# observed here, and an unobserved permanent condition is better read as a loud
# unknown than silently retired. Transient codes (`ratelimited`,
# `service_unavailable`, `internal_error`) and install-scoped ones
# (`missing_scope`, `token_revoked`, `account_inactive`) are not members for the
# original reason: the first recovers by itself, and the second is fixed by a
# human who has to SEE it repeat.
#
# ⚠️ THERE IS NO DEBOUNCE, AND THAT IS A CHOICE. One poll answering
# `channel_not_found` retires the conversation; requiring N consecutive failures
# would cost one dict and one extra poll of latency, and would additionally
# protect against a single-poll race on THIS code too. It is not here because no
# such race has been observed for `channel_not_found` and the narrowing above
# already removes the two codes whose races are motivated - so a debounce would
# be complexity bought against a hazard nobody has measured. What is forgone:
# if `channel_not_found` ever DOES arrive transiently, this retires on the first
# one. That is the failure to look for if a live conversation ever goes quiet
# with a single WATCH-INFO line and no other explanation.
GONE_CONVERSATION_ERRORS = frozenset({
    "channel_not_found",
})


def gone_conversation_reason(exc: BaseException) -> str | None:
    """The Slack error code, if `exc` says this conversation is gone (see above).

    None for everything else, including every exception that is not a
    `SlackApiError`: only a Slack `{"ok": false}` answer carries an error code at
    all, and a urllib/socket failure is transient by nature. The code is read off
    the exception ATTRIBUTE rather than parsed out of its message - see
    `SlackApiError` for why that distinction is load-bearing - and compared
    EXACTLY, never by substring: a substring test would retire a conversation on
    any code that merely CONTAINS one of these, and the cost of a false
    retirement is permanent silence on a live conversation.
    """
    if not isinstance(exc, SlackApiError):
        return None
    return exc.code if exc.code in GONE_CONVERSATION_ERRORS else None


def discover_channels(warn_state: dict | None = None) -> dict:
    """Return {channel_id: channel_name} for every PUBLIC or PRIVATE channel the
    bot is a member of. `users.conversations` only lists conversations the caller
    belongs to, so membership == subscription - and one call with
    `types=public_channel,private_channel` returns BOTH (the bot has groups:read,
    verified 2026-07-21), so `/invite`-ing the bot to a private channel subscribes
    it exactly like a public one. Private channels emit identically to public ones
    (`SLACK #<name> ...`) - they still have a name. DMs are discovered separately by
    `discover_dms`. Paginated to be safe though the fleet has a handful of channels.

    Defensive missing_scope grace: private channels need groups:read. That scope is
    present today, so the combined-types call succeeds; but if it ever loses the
    private scope, Slack answers `missing_scope`. Rather than lose ALL channels we
    degrade to public-only: log ONE stderr line (latched via `warn_state` so the
    ~60s rediscovery loop doesn't spam it) and retry the call with `public_channel`.
    Combined types is re-probed every rediscovery cycle, so private channels light
    back up automatically if the scope returns. The latch is re-armed only on a
    successful FULL (private-included) probe, so a persistent scope loss logs once,
    not once per cycle (mirrors `discover_dms`)."""
    types = "public_channel,private_channel"
    while True:
        channels: dict[str, str] = {}
        try:
            for page, _next in _pages("users.conversations", "channels",
                                      {"types": types, "exclude_archived": "true"}):
                if warn_state is not None and "private_channel" in types:
                    warn_state["logged"] = False  # full scope worked - re-arm the one-shot warn
                channels.update((c["id"], c.get("name", c["id"])) for c in page)
            return channels
        except RuntimeError as e:
            if "missing_scope" not in str(e) or "private_channel" not in types:
                raise
            if warn_state is not None and not warn_state.get("logged"):
                print("WATCH-INFO groups scope not granted (groups:read) - "
                      "private channels invisible; polling public channels only; "
                      "re-probing combined types each rediscovery",
                      file=sys.stderr, flush=True)
            if warn_state is not None:
                warn_state["logged"] = True
            types = "public_channel"  # fall back and retry from scratch


def discover_dms(warn_state: dict) -> dict:
    """Return {dm_id: partner_uid} for every open IM conversation with the bot.

    DMs are polled via the same `users.conversations` endpoint with `types=im`,
    which requires the `im:read` scope (`im:history` to then read them). If the
    install lacks those scopes (reinstall pending) Slack answers the probe with
    `missing_scope`: we log ONE stderr line (latched via `warn_state` so a
    ~60s-cadence rediscovery loop doesn't spam it), return {} so the caller keeps
    polling channels only, and - because discovery re-runs every cycle - re-probe
    automatically, lighting DMs up the moment the scopes are granted, no restart.
    `warn_state["logged"]` is cleared on a successful probe so a later scope loss
    would log once again. Any non-scope error propagates to the caller's guard."""
    dms: dict[str, str] = {}
    try:
        for page, _next in _pages("users.conversations", "channels",
                                  {"types": "im", "exclude_archived": "true"}):
            warn_state["logged"] = False  # scopes present now - re-arm the one-shot warn
            dms.update((c["id"], c.get("user", c["id"])) for c in page)
    except RuntimeError as e:
        if "missing_scope" not in str(e):
            raise
        if not warn_state.get("logged"):
            print("WATCH-INFO im scopes not granted yet "
                  "(im:read/im:history) - DMs invisible until the bot is "
                  "reinstalled; re-probing each rediscovery",
                  file=sys.stderr, flush=True)
            warn_state["logged"] = True
        return {}
    return dms


# The one subtype that is correspondence rather than an event: a thread reply its
# author also sent to the channel ("also send to #channel", `reply_broadcast`).
THREAD_BROADCAST = "thread_broadcast"


def is_deliverable(msg: dict) -> bool:
    """Should this message be printed into the owning agent's session?

    Named for the decision it makes, not for who sends it: it delivers humans
    AND bots, so a name like `is_human` would be a lie the next reader has to
    discover by reading the body.

    Three conditions, and every message that clears them is delivered - the
    sender being a bot is not one of them, and must not become one:

    - `user` is present. A message with no user id is a classic webhook/app post
      and there is nobody to authorize it against - the emit line's whole job is
      to carry a UID the agent's charter can check.
    - `user` is not this bot. Without it the watcher reads its own posts back
      into its session: not just noise, but a feedback loop that spends the poll
      budget and, at this watcher's rate limit, goes deaf.
    - `subtype` is None or `thread_broadcast`. Joins, leaves, topic changes,
      `bot_message` and the rest are events, not correspondence. A
      `thread_broadcast` is a thread reply whose author also sent it to the
      channel: someone answering in a thread, with `user`, `bot_id` and
      `thread_ts` as any reply carries them - the subtype says only where else
      it is shown, so dropping it drops the answer, silently. Slack lists it
      twice, in history at its own ts and in its thread, and it is delivered
      once, from history (`_read_thread` skips it; `emit` names its thread).

    ⚠️ `bot_id` IS NOT CONSULTED, AND RE-ADDING IT IS A REGRESSION. Every post a
    fleet agent makes through `chat.postMessage` carries `bot_id` with `user`
    set to that agent's own user id, so a `not msg.get("bot_id")` clause here
    makes two fleet agents invisible to each other even when one @-mentions the
    other - a silent one, because nothing fails and there is no line to read.
    "Filter out the bot noise" is how that clause gets reintroduced.

    ⚠️ WHAT REACHES THE SESSION IS DECIDED BY CHANNEL MEMBERSHIP, NOWHERE ELSE.
    A machine feed - a product bot posting one message per completed job - is
    delivered message for message in any channel this bot belongs to. `/invite`
    is the subscription and `/kick` the unsubscription; keeping the bot out of
    such a channel is the whole of the control, and there is no sender filter
    underneath it to catch a mistaken invite.

    A message being DELIVERED says nothing about it being a REQUEST. Whether a
    given sender may ask this agent for anything is the agent's charter's call,
    the same for a bot's UID as for a human's.
    """
    uid = msg.get("user")
    return uid is not None and uid != BOT_USER and msg.get("subtype") in (None, THREAD_BROADCAST)


def label(msg: dict) -> str:
    """The sender part of an emit line: `Name (UID)`, or the bare UID unlabelled.

    A bot is labelled from `known_users` exactly as a person is, and then marked
    ` [bot]`. The marker is not decoration: a line from another agent and a line
    from a colleague authorize different things, and without it the only way to
    tell them apart is to have memorised which UIDs are bots.

    ⚠️ The marker is derived from THIS MESSAGE's `bot_id` and from no config, so
    it cannot disagree with reality: there is no list to fall out of step with
    the workspace, and a sender wrongly recorded somewhere as a bot or a person
    cannot make the line lie. Every real fleet bot's post carries `bot_id`
    (measured 2026-09-04 against live `conversations.history`); a human's never
    does.
    """
    return _label(msg.get("user", "?"), bool(msg.get("bot_id")))


def _label(uid: str, is_bot: bool) -> str:
    """`Name (UID)`, `Name [bot] (UID)`, or the bare UID with its marker: the one
    spelling of a sender, for a message line (`label`) and a reaction line
    (`deliver_reaction`) alike."""
    name = KNOWN_USERS.get(uid)
    marker = " [bot]" if is_bot else ""
    return f"{name}{marker} ({uid})" if name else f"{uid}{marker}"


def _conversation(channel_name: str | None, is_dm: bool) -> str:
    """How a line names its conversation: `DM`, or `#<name>`. A DM has no name,
    and the marker lets a session's triage tell it from a channel post at a glance."""
    return "DM" if is_dm else f"#{channel_name}"


def emit(msg: dict, channel_name: str | None, parent_ts: str | None = None,
         is_dm: bool = False) -> None:
    # A broadcast is read at top level but is a reply, so its line names its
    # thread: a claim keyed on its ts and an answer posted to that thread work
    # exactly as for a reply read in the thread.
    if parent_ts is None and msg.get("subtype") == THREAD_BROADCAST:
        parent_ts = msg.get("thread_ts")
    where = f"reply in thread {parent_ts}" if parent_ts else "message"
    text = " ".join((msg.get("text") or "").split())
    # A message delivered LATE_SECS or more after it was posted says so, at the
    # start of its text, so a session does not read a week-old ask as live - a
    # reply the revival scan finds, a catch-up after downtime. Inside the text and
    # nowhere else: the prefix, `[ts ...]` and `Name (UID): ` are what claims,
    # follower filters and helpers parse (SKILL.md, what a line means), and they
    # stay byte-identical. The 500-character cap covers the marker too.
    age = time.time() - float(msg["ts"])
    if age >= LATE_SECS:
        ago = f"{int(age // 86400)}d" if age >= 86400 else f"{int(age // 3600)}h"
        text = f"[late: posted {ago} ago] {text}"
    text = text[:500]
    print(f"SLACK {_conversation(channel_name, is_dm)} {where} [ts {msg['ts']}] {label(msg)}: {text}",
          flush=True)


def load_state(channel_id: str) -> dict:
    try:
        with open(state_file(channel_id)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(channel_id: str, state: dict) -> None:
    path = state_file(channel_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f)
    os.replace(tmp, path)


# THE DEDUPE BETWEEN SOCKET MODE AND THE POLL. A cursor file's `pushed` maps the
# ts of every message an EVENT delivered to its thread's parent ts (None for a
# top-level message or a broadcast), for as long as the poll's cursors have not
# passed it. Keyed by (conversation, ts): the file is the conversation's, and a
# poll result carries no event id. The poll skips a message whose ts is in it,
# and the event path skips one the cursors have passed or that is already in it
# (`deliver_message_event`), so whichever path reads a message first delivers it
# and the other does not. On disk, so it holds across a restart.
# ⚠️ AN EVENT NEVER MOVES A CURSOR, and that is what keeps the poll a safety
# net. A cursor means "everything at or below this is done"; events arrive with
# gaps (a reconnect) and out of order, so an event that moved one would make
# the poll skip the message the gap swallowed. `pushed` records only what the
# event path itself printed, so it can suppress nothing else.
# An entry goes once its cursor passes it - the channel cursor for a top-level
# entry, its thread's cursor for a reply - or once it is older than the window,
# below which no poll path reads (a reply in a thread the poll never reads, its
# parent past the horizon, would otherwise stay for good). The key goes with its
# last entry, so a file the event path never wrote is byte-identical to today's.
def _prune_pushed(state: dict) -> None:
    pushed = state.get("pushed")
    if pushed is None:
        return
    edge = time.time() - WINDOW_SECS
    threads = state.get("threads") or {}
    for ts, parent in list(pushed.items()):
        cursor = state["channel_ts"] if parent is None else threads.get(parent)
        if float(ts) < edge or (cursor is not None and float(ts) <= float(cursor)):
            del pushed[ts]
    if not pushed:
        del state["pushed"]


def own_join_ts(messages: list) -> str | None:
    """The ts of the bot's OWN most recent `channel_join` in `messages`, or None.

    The most recent one, because a re-invited bot has several: an older join
    would baseline the channel before a period the bot was NOT a member of, and
    everything posted in that period would replay as if live."""
    join_ts = None
    for m in messages:
        if m.get("subtype") == "channel_join" and m.get("user") == BOT_USER:
            ts = m.get("ts")
            if ts is not None and (join_ts is None or float(ts) > float(join_ts)):
                join_ts = ts
    return join_ts


def initial_baseline(messages: list, now: float) -> tuple[str, list]:
    """Decide the initial cursor for a channel seen for the first time.

    `messages` is the recent history slice (any order); `now` is the fallback
    baseline. If the bot's OWN channel_join marker is present, the bot was just
    invited: baseline to the join ts and return the deliverable messages posted
    after it (ascending) so nothing sent between invite and first poll is swallowed.
    Otherwise (no recent join - a returning session / old membership) baseline to
    `now` and emit nothing, preserving the no-replay guard. Pure: no I/O, so the
    decision is unit-testable against recorded API responses."""
    join_ts = own_join_ts(messages)
    if join_ts is None:
        return f"{now:.6f}", []
    to_emit = [
        m for m in sorted(messages, key=lambda m: float(m["ts"]))
        if float(m["ts"]) > float(join_ts) and is_deliverable(m)
    ]
    baseline = to_emit[-1]["ts"] if to_emit else join_ts
    return baseline, to_emit


def dm_initial_baseline(messages: list, window_ts: str) -> tuple[str, list]:
    """Decide the initial cursor for a DM seen for the first time.

    An IM has no channel_join marker, so (unlike `initial_baseline`) there is no
    invite signal to key off. `window_ts` is "now" minus DM_BASELINE_WINDOW_SECS:
    replay the deliverable messages after it (ascending) - the opening message that made
    the DM discoverable, plus anything in the discovery gap - and baseline the
    cursor to the newest replayed message (or `window_ts` if none). The window is
    bounded, so months-old DM history is never replayed. Pure: no I/O, so the
    decision is unit-testable against recorded API responses."""
    to_emit = [
        m for m in sorted(messages, key=lambda m: float(m["ts"]))
        if float(m["ts"]) > float(window_ts) and is_deliverable(m)
    ]
    baseline = to_emit[-1]["ts"] if to_emit else window_ts
    return baseline, to_emit


def _pages(method: str, key: str, params: dict, cursor: str = ""):
    """Yield (items, next_cursor) for each page of a cursor-paginated Web API
    method - `items` is the answer's `key` list - 200 a page, starting at
    `cursor` and following `next_cursor` until Slack says there is no more.
    Nothing is fetched ahead, so a caller that stops iterating resumes later
    from the last cursor it was handed."""
    while True:
        call = {**params, "limit": 200}
        if cursor:
            call["cursor"] = cursor
        data = api(method, **call)
        cursor = (data.get("response_metadata") or {}).get("next_cursor", "")
        yield data.get(key, []), cursor
        if not cursor:
            return


def _recent_window_messages(channel_id: str, oldest: str, max_pages: int = 5) -> list:
    """Paginate conversations.history within the recent window until the bot's own
    channel_join is found or the window is exhausted. A call bounded by `oldest`
    alone returns the oldest messages after it first (measured 2026-11-04), so
    the join usually sits on page 1 - but in a busy window it can sit past the
    first 200 messages, and stopping at page 1 there would resurface the very
    swallow this fix targets, so every page of the window is read until the join
    is found, with a hard page cap as a runaway backstop."""
    messages: list = []
    pages = _pages("conversations.history", "messages", {"channel": channel_id, "oldest": oldest})
    for n, (page, _next) in enumerate(pages):
        messages.extend(page)
        if any(m.get("subtype") == "channel_join" and m.get("user") == BOT_USER for m in page):
            break  # join found - older pages are before the invite, irrelevant
        if n + 1 >= max_pages:
            break
    return messages


def _spend(budget: dict | None, where: str, kind: str) -> bool:
    """Take one call from a sweep budget (`run_sweep`); False, taking nothing,
    when it is spent. None is no budget at all (`--once`). A call taken is
    counted in the budget's `spent`, when it carries one, against `where` (the
    conversation as `_where` names it) and `kind`: "page", a history page of a
    sweep; "read", a replies call; "revival", a history page of the revival
    scan. The saturation line names the top spenders from it."""
    if budget is None:
        return True
    if budget["left"] <= 0:
        return False
    budget["left"] -= 1
    spent = budget.get("spent")
    if spent is not None:
        spent[where, kind] = spent.get((where, kind), 0) + 1
    return True


def _where(conversation_id: str, name: str | None, is_dm: bool, with_id: bool = False) -> str:
    """How a line names a conversation: `DM <id>`, `#<name>`, or `#<name> (<id>)`."""
    if is_dm:
        return f"DM {conversation_id}"
    return f"#{name} ({conversation_id})" if with_id else f"#{name}"


def _read_thread(channel_id: str, channel_name: str | None, state: dict, parent_ts: str,
                 latest_reply: str | None, floor: str, is_dm: bool,
                 off_page: bool = False, budget: dict | None = None,
                 start: str | None = None) -> bool:
    """Emit the unread replies of one thread and advance its cursor. Returns
    False, having made no call, when `budget` is spent.

    Reading starts at the thread's own cursor, or for a thread with none at the
    LATER of its parent ts, `floor` and `start` - which is what makes "nothing
    older than the floor is ever emitted" hold for replies too. On the poll's
    page `floor` is the first-sight baseline and a stored cursor wins outright;
    off it (`off_page`) `floor` is the sweep floor and bounds a stored cursor too
    (SKILL.md, the sweep floor). `start` bounds every read from below, cursor or
    none: the revival scan passes the window edge, so it never emits a reply
    older than the window. An unread reply between a cursor and `start` is
    dropped by design, and the cursor moves past it once the thread is read, so
    nothing reads it later; a cycle longer than the window therefore misses a
    reply rather than delivering it weeks late. `latest_reply` is None
    when the caller has no parent in hand (one older than the window): then the
    call is made anyway and the parent's field is read off the answer.

    ⚠️ The cursor is the newest reply THIS call read, never history's
    `latest_reply` alone: the replies call runs after the history call and can
    hold newer replies of the same burst, which were just emitted - a cursor
    behind them emits them again. With `has_more`, the cursor stops at the newest
    reply read (the call returns the earliest replies after `oldest` first) - as
    long as the page moved it at all: a `has_more` page with nothing past the
    cursor falls through to the `latest_reply` rule, or the thread costs a call
    every poll for good. Without `has_more`, the `latest_reply` term advances
    past a reply history names that the call did not return (deleted, or not yet
    visible), for the same reason. watch.test.py §10x.
    ⚠️ A cursor is only ever written FORWARD of where reading started, so it
    always names a real reply: written back at a floor, a quiet thread would look
    active and stay inside the window longer than its replies do.
    ⚠️ A `thread_broadcast` is never emitted here, though the cursor moves past
    it: history lists it at top level at its own ts, and the poll delivers it
    from there, gated by the channel cursor. History is the path that sees it
    while its parent is off the page or older than the window; emitting it here
    as well would deliver it twice. watch.test.py §14k.
    """
    seen = state["threads"].get(parent_ts) or max(parent_ts, floor, key=float)
    if off_page:
        seen = max(seen, floor, key=float)
    if start is not None:
        seen = max(seen, start, key=float)
    if latest_reply is not None and float(latest_reply) <= float(seen):
        return True
    if not _spend(budget, _where(channel_id, channel_name, is_dm), "read"):
        return False
    replies = api("conversations.replies", channel=channel_id, ts=parent_ts, oldest=seen, limit=50)
    messages = replies.get("messages", [])
    pushed = state.get("pushed") or {}   # delivered by Socket Mode (`_prune_pushed`)
    newest_read = seen
    for r in sorted(messages, key=lambda m: float(m["ts"])):
        if float(r["ts"]) > float(seen) and r["ts"] != parent_ts:
            newest_read = r["ts"]
            if is_deliverable(r) and r.get("subtype") != THREAD_BROADCAST and r["ts"] not in pushed:
                emit(r, channel_name, parent_ts=parent_ts, is_dm=is_dm)
    if latest_reply is None:
        parent = next((m for m in messages if m.get("ts") == parent_ts), {})
        latest_reply = parent.get("latest_reply") or newest_read
    if replies.get("has_more") and newest_read != seen:
        cursor = newest_read
    else:
        cursor = max(latest_reply, newest_read, key=float)
    if float(cursor) > float(seen):
        state["threads"][parent_ts] = cursor
    return True


def _iso(ts: str) -> str:
    return datetime.datetime.fromtimestamp(float(ts), datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _catch_up(channel_id: str, channel_name: str | None, state: dict, start: str,
              is_dm: bool, capped: bool):
    """The catch-up (SKILL.md): the poll's page does not reach the cursor. Returns
    (messages to process, edge for the sweep). It keeps the newest CATCHUP_LINES
    top-level messages from `start` on - `start` itself included, so a parent
    whose replies call failed after the cursor reached it is read again
    (delivery is cursor-gated: nothing repeats).
    ⚠️ It asks for ONE more than it keeps: the extra message, the newest one not
    kept, is what says whether anything after the cursor was skipped. `has_more`
    cannot - an unbounded call sets it whenever older history exists at all, so
    a backlog of exactly CATCHUP_LINES would announce a skip that never happened.
    When something is skipped, ONE WATCH-INFO line says so, before the delivery
    it precedes, and the sweep floor rises to the oldest message kept, so the
    replies under the skipped parents are bounded by the same cap; never lowered.
    Nothing is counted: a count costs a call per 200 skipped, in one poll.
    ⚠️ SOCKET MODE. A message an event already delivered (`pushed`), or one
    neither path prints (`is_deliverable`), is not a line the catch-up owes, so
    the cap counts only the others, and older pages are read while the rest
    fill it and the cursor is not reached yet - at most CATCHUP_PAGES calls.
    Counting every message, a busy channel's safety-net poll would announce,
    falsely, that 200 messages were delivered and the rest were not. Without an
    app token this is the one call above, as it always was."""
    hist = api("conversations.history", channel=channel_id, limit=CATCHUP_LINES + 1)
    got = sorted(hist.get("messages", []), key=lambda m: -float(m["ts"]))
    pushed = state.get("pushed") or {}
    # Keyed on Socket Mode being CONFIGURED, never on `pushed` holding anything:
    # a webhook feed's posts are printed by neither path, so `pushed` stays
    # empty there, and 200 of them in one safety-net window would still announce
    # a skip. Without an app token every line below is the poller's own.
    socket_on = bool(APP_TOKEN_FILE)

    def owes(m: dict) -> bool:
        # With Socket Mode a message is owed only if the poll would print it AND
        # no event did: a webhook post, a join, this bot's own post are owed by
        # nobody, and counted, 205 of them beside 40 pushed posts announced 240
        # "delivered" and the rest not - and raised the sweep floor over a gap.
        # Without it every message counts, as it always has.
        return m["ts"] not in pushed and (not socket_on or is_deliverable(m))

    more, pages = (hist.get("response_metadata") or {}).get("next_cursor"), 1
    while (socket_on and more and got and pages < CATCHUP_PAGES and float(got[-1]["ts"]) > float(start)
           and sum(map(owes, got)) <= CATCHUP_LINES):
        hist = api("conversations.history", channel=channel_id, limit=CATCHUP_LINES + 1, cursor=more)
        got += sorted(hist.get("messages", []), key=lambda m: -float(m["ts"]))
        more, pages = (hist.get("response_metadata") or {}).get("next_cursor"), pages + 1
    cut, owed = len(got), 0       # newest: down to the CATCHUP_LINES-th message the catch-up owes
    for i, m in enumerate(got):
        owed += owes(m)
        if owed > CATCHUP_LINES:
            cut = i
            break
    newest, beyond = got[:cut], got[cut:]
    kept = [m for m in newest if float(m["ts"]) >= float(start)]
    # Pages left unread above the cursor once CATCHUP_PAGES ran out: a skip, said.
    unseen = bool(socket_on and more and got) and cut == len(got) and float(got[-1]["ts"]) > float(start)
    edge, note = start, []
    if kept and ((beyond and float(beyond[0]["ts"]) > float(start)) or unseen):
        edge = kept[-1]["ts"]
        state["sweep_floor_ts"] = max(state["sweep_floor_ts"], edge, key=float)
        note.append(f"delivered the newest {len(kept)} top-level messages; messages and thread "
                    f"replies posted from {_iso(start)} to before {_iso(edge)} were not delivered")
    if capped:
        note.append(f"cursor {_iso(state['channel_ts'])} is older than the "
                    f"{WINDOW_SECS / 86400:g}-day window - top-level messages posted before "
                    f"{_iso(start)} were not read")
    if note:
        print(f"WATCH-INFO {_where(channel_id, channel_name, is_dm, with_id=True)}: catch-up "
              f"{'; '.join(note)} - read them on demand with the slack-communication skill's "
              f"'Fetch a message / thread' recipe", file=sys.stderr, flush=True)
    if got and not kept:
        # ⚠️ Nothing inside the window: the cursor goes to the newest message, so the
        # next poll's page reaches it. Left alone, every poll would repeat this
        # catch-up and its WATCH-INFO line - a per-poll flood. Not to `start`, which
        # moves with the clock.
        state["channel_ts"] = max(state["channel_ts"], got[0]["ts"], key=float)
    return kept, edge


def poll_channel(channel_id: str, channel_name: str | None, state: dict,
                 is_dm: bool = False) -> str | None:
    """One poll of one conversation: emit what is new since its cursors, and
    return the EDGE for the sweep - the ts below which this poll read nothing
    although history continues there. None when nothing is off the page: the
    page reached the conversation's start, or it was first sight."""
    # First ever sight of this conversation. Fetch a short recent window and
    # baseline: for a channel, look for the bot's own join (invite-race replay);
    # for a DM (no join marker) baseline to now - DM_BASELINE_WINDOW_SECS and
    # replay the deliverable messages inside it. Do the API call BEFORE mutating state,
    # so a transient failure leaves state empty for a clean retry.
    # THREAD replies are not in this top-level slice, and first-sight sets
    # threads={}, so `baseline_ts` is what keeps the next normal poll from
    # reaching back past the baseline: it is the FLOOR under every cursor,
    # top-level and thread alike. Without it a cursorless thread defaults to its
    # own parent ts, and since the normal poll's top-level page reaches
    # arbitrarily far back in a quiet conversation, every reply of every visible
    # thread replays as if live. `channel_ts` cannot serve as that floor: it
    # advances to the newest message emitted here, so a reply posted between the
    # join and that message would be swallowed - the invite race, one layer down.
    if not state:
        if is_dm:
            # ⚠️ A DM's floor bounds its THREAD replies too, and this bot's DMs
            # are assistant-threaded, so a human's message IS a thread reply. On
            # a genuine first sight that is what the window is for: the message
            # that made the DM discoverable is inside it. When a DM cursor file
            # is missing for any OTHER reason (the state prefix changed, the
            # cache was wiped), a human reply older than the window is dropped
            # rather than surfaced - the same trade the window already made for
            # top-level DM messages, now applied consistently. The alternative
            # is replaying the whole DM conversation, which in a DM means
            # answering messages that were answered weeks ago.
            floor = f"{time.time() - DM_BASELINE_WINDOW_SECS:.6f}"
            hist = api("conversations.history", channel=channel_id, oldest=floor, limit=200)
            baseline, to_emit = dm_initial_baseline(hist.get("messages", []), floor)
        else:
            now = time.time()
            oldest = f"{now - RECENT_JOIN_WINDOW_SECS:.6f}"
            messages = _recent_window_messages(channel_id, oldest)
            baseline, to_emit = initial_baseline(messages, now)
            # The same decision initial_baseline made, kept as the floor: the
            # bot's own join when it was just invited, otherwise "now".
            floor = own_join_ts(messages) or f"{now:.6f}"
        for msg in to_emit:
            emit(msg, channel_name, is_dm=is_dm)
        state["channel_ts"] = baseline
        state["baseline_ts"] = floor
        state["sweep_floor_ts"] = floor
        state["threads"] = {}
        return None
    if not state.get("sweep_floor_ts"):
        # ⚠️ "Now", never the cursor or the baseline: either would deliver, days
        # late and at once, the off-page replies a watcher that does not sweep
        # left unread (SKILL.md, the sweep floor).
        state["sweep_floor_ts"] = f"{time.time():.6f}"
    edge = None
    hist = api("conversations.history", channel=channel_id, limit=50)
    messages = hist.get("messages", [])
    if hist.get("has_more") and messages:
        edge = min((m["ts"] for m in messages), key=float)
        if float(edge) > float(state["channel_ts"]):
            # The page does not reach the cursor: catch up.
            window_start = time.time() - WINDOW_SECS
            capped = float(state["channel_ts"]) < window_start
            start = f"{window_start:.6f}" if capped else state["channel_ts"]
            messages, edge = _catch_up(channel_id, channel_name, state, start, is_dm, capped)
    # A state file written before `baseline_ts` existed falls back to the cursor
    # already on disk, and is never given one - no replay on upgrade: the
    # fallback can only suppress MORE than a floor-less poll did.
    # `or`, not a dict default, so a hand-edited `"baseline_ts": null` degrades
    # to the cursor instead of raising inside float() - which main() would turn
    # into one WATCH-ERROR per poll, leaving that conversation permanently
    # silent while the watcher looks healthy.
    # ⚠️ Known cost: a legacy file's floor is `channel_ts`, re-read every poll,
    # so it RATCHETS upward with the cursor and a reply older than the cursor in
    # a cursorless thread on the page is skipped. The sweep floor is NOT a
    # drop-in fix: frozen at the upgrade, on the page it would suppress replies
    # the ratchet still delivers (posted before the upgrade, after the cursor).
    floor = state.get("baseline_ts") or state["channel_ts"]
    pushed = state.get("pushed") or {}   # delivered by Socket Mode (`_prune_pushed`)
    for msg in sorted(messages, key=lambda m: float(m["ts"])):
        if float(msg["ts"]) > float(state["channel_ts"]):
            if is_deliverable(msg) and msg["ts"] not in pushed:
                emit(msg, channel_name, is_dm=is_dm)
            # ⚠️ The cursor moves with EVERY message, not once at the end: main()
            # keeps and saves this same dict when a later call in the poll raises,
            # and a cursor that had not moved would deliver everything above this
            # line again. watch.test.py §10y-ix.
            state["channel_ts"] = msg["ts"]
        # Thread with new activity? Fetch only the unseen tail.
        if msg.get("reply_count"):
            _read_thread(channel_id, channel_name, state, msg["ts"],
                         msg.get("latest_reply", "0"), floor, is_dm)
    _prune_pushed(state)
    return edge


def sweep_due(conversation_id: str, poll_count: int) -> bool:
    """Is poll `poll_count` a DUE poll of `conversation_id` - one that starts its
    sweep, or opens a new period of history pages for the one in progress? Once
    every SWEEP_EVERY polls, at a phase derived from the id, so a fleet of
    conversations does not sweep on the same poll. crc32
    rather than hash(): hash() of a str is salted per process, and a phase nobody
    can reproduce cannot be tested."""
    return (poll_count + zlib.crc32(conversation_id.encode())) % SWEEP_EVERY == 0


def new_sweep(edge: str | None) -> dict | None:
    """The position of a sweep starting now at the poll's `edge`, or None when
    nothing is off the page. Process-scoped and never saved: a restarted sweep
    re-reads history pages, never replies, because the thread cursors it advanced
    are on disk. `period_pages` counts the history pages it read in its
    conversation's current sweep period (the pacing, `sweep_channel`); `pages` and
    `periods`, all it read and the periods it spans (`_note_long_sweep`)."""
    if edge is None:
        return None
    return {"edge": edge, "window_start": f"{time.time() - WINDOW_SECS:.6f}",
            "cursor": "", "pages_done": False, "pending": [], "old_after": None,
            "period_pages": 0, "pages": 0, "periods": 1}


# Slack error codes about ONE thread rather than the conversation or the service:
# the sweep goes on past that thread (`_sweep_thread`). Anything else stops it.
THREAD_GONE_ERRORS = frozenset({"thread_not_found"})
# (conversation, parent ts) of threads already reported gone.
_REPORTED_GONE: set = set()


def is_rate_limit(exc: BaseException) -> bool:
    """Is `exc` Slack refusing for rate? Two forms: HTTP 429, which urlopen
    raises as HTTPError before any body is read, and `{"error": "ratelimited"}`."""
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code == 429
    return isinstance(exc, SlackApiError) and exc.code == "ratelimited"


def _sweep_thread(channel_id: str, channel_name: str | None, state: dict, parent_ts: str,
                  latest_reply: str | None, is_dm: bool, budget: dict | None,
                  start: str | None = None) -> bool:
    """One off-page thread read; False when `budget` is spent. A thread Slack
    says is gone (THREAD_GONE_ERRORS) does not stop the sweep, so it cannot hide
    the threads after it; every other error is raised and stops the sweep.
    `start` is `_read_thread`'s: no reply older than it is emitted.
    ⚠️ The thread KEEPS its cursor and is reported once per process, whichever
    pass read it. Its parent is listed again - by the history pass, or, older
    than the window, by the revival scan - and a forgotten thread is read from
    the floor or the window edge: on an answer that turned out transient, that
    re-sends replies already delivered. A thread whose parent really was
    deleted costs the old-parent pass one call per sweep until its cursor
    leaves the window; history lists it no more."""
    try:
        return _read_thread(channel_id, channel_name, state, parent_ts, latest_reply,
                            state["sweep_floor_ts"], is_dm, off_page=True, budget=budget,
                            start=start)
    except SlackApiError as e:
        if e.code not in THREAD_GONE_ERRORS:
            raise
        if (channel_id, parent_ts) not in _REPORTED_GONE:
            _REPORTED_GONE.add((channel_id, parent_ts))
            print(f"WATCH-INFO {_where(channel_id, channel_name, is_dm, with_id=True)}: thread "
                  f"{parent_ts} answers {e.code} - skipped, its cursor kept; not reported again "
                  f"by this process", file=sys.stderr, flush=True)
        return True


def sweep_channel(channel_id: str, channel_name: str | None, state: dict, pos: dict,
                  is_dm: bool = False, budget: dict | None = None, cap: bool = True) -> bool:
    """Advance the sweep at `pos` (from `new_sweep`): True when it is complete,
    False when `budget` ran out first or `cap` stopped it (`_capped`), `pos` then
    holding where to resume.
    What it reads and why: SKILL.md, the sweep. ⚠️ `pos` is updated as each
    thread and page is finished, never ahead of the work, so a sweep that raises
    part-way resumes after the last thing it finished and reads nothing twice."""
    while True:
        while pos["pending"]:
            parent_ts, latest_reply = pos["pending"][0]
            if not _sweep_thread(channel_id, channel_name, state, parent_ts, latest_reply,
                                 is_dm, budget):
                return False
            pos["pending"].pop(0)
        if pos["pages_done"] or float(pos["edge"]) <= float(pos["window_start"]):
            break
        # THE PACING (SKILL.md, the budget): at most SWEEP_BUDGET history pages a
        # sweep period - main() zeroes `period_pages` at each due poll - so under
        # contention a window of N pages takes ceil(N / SWEEP_BUDGET) periods at an
        # even rate, and the sweep waits in progress. main()'s last pass of a poll
        # lifts the cap (`cap`) with what budget is left. Replies calls are not
        # capped: they are activity. Pages read past the cap count in
        # `period_pages` too.
        if cap and budget is not None and pos["period_pages"] >= SWEEP_BUDGET:
            return False
        if not _spend(budget, _where(channel_id, channel_name, is_dm), "page"):
            return False
        page, pos["cursor"] = next(_pages(
            "conversations.history", "messages",
            {"channel": channel_id, "latest": pos["edge"], "oldest": pos["window_start"]},
            pos["cursor"]))
        pos["period_pages"] += 1
        pos["pages"] += 1
        pos["pending"] = [(m["ts"], m.get("latest_reply", "0")) for m in page if m.get("reply_count")]
        pos["pages_done"] = not pos["cursor"]
    reach = min(float(pos["edge"]), float(pos["window_start"]))
    for parent_ts, cursor in sorted(state["threads"].items(), key=lambda kv: float(kv[0])):
        if pos["old_after"] is not None and float(parent_ts) <= float(pos["old_after"]):
            continue
        if float(parent_ts) < reach and float(cursor) >= float(pos["window_start"]):
            if not _sweep_thread(channel_id, channel_name, state, parent_ts, None, is_dm, budget):
                return False
        pos["old_after"] = parent_ts
    return True


def _capped(pos: dict) -> bool:
    """Did the cap stop the sweep at `pos` (`sweep_channel`)? Its period's pages
    read, no thread of its last page left to read, more pages to go. A sweep a
    rate limit or an empty budget stopped is not capped."""
    return pos["period_pages"] >= SWEEP_BUDGET and not pos["pending"] and not pos["pages_done"]


def _past_the_cap(*args, **kwargs) -> bool:
    """`sweep_channel` with the cap lifted: the step of main()'s last pass."""
    return sweep_channel(*args, cap=False, **kwargs)


def new_revival(edge: str | None) -> dict | None:
    """The position of one revival step armed by a sweep that completed from the
    poll's `edge`, or None when nothing is off the page - the page then lists
    every parent, so the poll reads every thread. Process-scoped like a sweep's:
    what a restart needs is on disk - the scan's position (`revival_ts`) and the
    thread cursors the step advanced. A cycle starts at the window edge, or at
    the page edge when the page reaches back past it: the poll reads every
    thread on its own page. `waited` counts the polls the step went without a
    call (main(), the aging)."""
    if edge is None:
        return None
    return {"edge": edge, "pages": REVIVAL_PAGES, "pending": [], "page_end": None,
            "query": None, "cursor": "", "waited": 0}


def _revival_position(channel_id: str, channel_name: str | None, state: dict,
                      is_dm: bool) -> None:
    """Drop a `revival_ts` that is not a ts, with ONE WATCH-INFO line, so the cycle
    starts again at the window edge. Left in place, float() raises on it every step,
    before anything could delete it: one WATCH-ERROR per sweep, and that
    conversation's scan never moves again. "nan", "inf" and "-inf" parse and are
    not ts either: the first two would go to Slack as `latest`."""
    raw = state.get("revival_ts")
    if not raw:
        return
    try:
        ok = math.isfinite(float(raw))
    except (TypeError, ValueError):
        ok = False
    if not ok:
        state.pop("revival_ts", None)
        print(f"WATCH-INFO {_where(channel_id, channel_name, is_dm, with_id=True)}: revival_ts "
              f"{raw!r} is not a ts - dropped; the revival scan starts again at the window edge",
              file=sys.stderr, flush=True)


def revive_channel(channel_id: str, channel_name: str | None, state: dict, pos: dict,
                   is_dm: bool = False, budget: dict | None = None) -> bool:
    """Advance the revival step at `pos` (from `new_revival`): True when it is
    complete, False when `budget` ran out first, `pos` then holding where to
    resume. What it reads and why: SKILL.md, the revival scan.

    One step reads up to REVIVAL_PAGES history pages below the scan position
    (`state["revival_ts"]`, or the cycle's start) and above the horizon, and
    gives every listed parent with replies to `_sweep_thread`, the read every
    off-page thread gets: it makes a call only when the parent's `latest_reply`
    moved past where the thread is read from - the later of its cursor (if
    any), the window edge and the sweep floor. So the scan never emits a reply
    older than the window; an older unread one is dropped by design, and the
    read moves the cursor past it. The window edge is taken at each thread
    read, never when the step was armed: a step held up by rate limits would
    otherwise emit replies older than the edge by the wait.
    ⚠️ Each page is read with `latest` at the oldest ts of the one before, which
    reaches every page only because a call bounded by BOTH `latest` and
    `oldest` returns the newest messages below `latest` first (measured
    2026-11-25: 11,911 messages of one conversation's range came back whole as
    60 such pages). A call bounded by `oldest` alone does the opposite
    (`_recent_window_messages`), so do not drop `latest` from this call.
    ⚠️ An EMPTY page that still carries a next cursor is not the end of the
    range: the same query continues with that cursor. Ending the cycle there
    would wrap it early on every pass and never reach the threads below.
    ⚠️ `revival_ts` is written only once a page's threads are all read, so a
    restart part-way through a page re-reads that one page - its threads
    already read cost no call, their cursors being on disk - and skips nothing.
    ⚠️ At the horizon the step ends and deletes `revival_ts`, so the next step
    starts again at the window edge - a position that is already AT or below
    the horizon included (after downtime the horizon moves past it): kept, it
    would end every step there with no call and no line, and that
    conversation's scan would never move again. Not within the same step: a
    conversation whose whole range is one page would read it twice for nothing."""
    _revival_position(channel_id, channel_name, state, is_dm)
    while True:
        while pos["pending"]:
            parent_ts, latest_reply = pos["pending"][0]
            before = state["threads"].get(parent_ts)
            if not _sweep_thread(channel_id, channel_name, state, parent_ts, latest_reply, is_dm,
                                 budget, start=f"{time.time() - WINDOW_SECS:.6f}"):
                return False
            # ⚠️ A full replies page stops the cursor at the newest reply read, and
            # the scan lists this parent again only a cycle later - so the rest of a
            # long backlog, its newest reply last, is read now. Only while the
            # cursor moves: a cursor never moves back, so this ends.
            after = state["threads"].get(parent_ts)
            if after != before and float(after) < float(latest_reply):
                continue
            pos["pending"].pop(0)
        if pos["page_end"] == "":
            state.pop("revival_ts", None)
            return True
        if pos["page_end"] is not None:
            state["revival_ts"] = pos["page_end"]
            pos["page_end"] = None
        if pos["pages"] <= 0:
            return True
        if not pos["cursor"]:
            now = time.time()
            horizon = f"{now - REVIVAL_HORIZON_SECS:.6f}"
            latest = state.get("revival_ts") or f"{min(float(pos['edge']), now - WINDOW_SECS):.6f}"
            if float(latest) <= float(horizon):
                state.pop("revival_ts", None)
                return True
            pos["query"] = {"channel": channel_id, "latest": latest, "oldest": horizon}
        if not _spend(budget, _where(channel_id, channel_name, is_dm), "revival"):
            return False
        page, more = next(_pages("conversations.history", "messages", pos["query"], pos["cursor"]))
        pos["cursor"] = more if not page else ""
        if pos["cursor"]:
            continue
        pos["pages"] -= 1
        pos["pending"] = [(m["ts"], m.get("latest_reply", "0")) for m in page if m.get("reply_count")]
        pos["page_end"] = min((m["ts"] for m in page), key=float) if more else ""


def run_sweep(conversation_id: str, name: str | None, state: dict, edge: str | None,
              sweeps: dict, budget: dict | None, is_dm: bool = False, step=None) -> dict | None:
    """Start or continue one conversation's sweep, isolated from its poll; its
    position when it completed, None otherwise. `sweeps` holds every position in
    progress; `budget` is this poll's, shared by every conversation. `step` advances a position:
    `sweep_channel` unless given - main() passes `revive_channel` with the
    revival steps' own positions. The error policy is SKILL.md's (the sweep):
    one line, no retirement, and the position kept only after a rate limit."""
    pos = sweeps.get(conversation_id) or new_sweep(edge)
    if pos is None:
        return None
    sweeps[conversation_id] = pos
    done = False
    try:
        try:
            done = (step or sweep_channel)(conversation_id, name, state, pos, is_dm=is_dm,
                                           budget=budget)
        finally:
            save_state(conversation_id, state)
        if done:
            sweeps.pop(conversation_id, None)
    except Exception as e:  # one sweep must not cost the conversation's poll
        if not is_rate_limit(e):
            sweeps.pop(conversation_id, None)
        print(f"WATCH-ERROR sweep {_where(conversation_id, name, is_dm)} {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
    return pos if done else None


def _note_long_sweep(noted: dict, conversation_id: str, name: str | None, is_dm: bool,
                     pos: dict) -> None:
    """ONE WATCH-INFO line when a sweep completed having spanned periods enough
    that its conversation's off-page replies waited LATE_SECS or more - under
    contention THE PACING spreads a window of N pages over ceil(N / SWEEP_BUDGET)
    periods, and each page is read once a sweep - at most once per
    SATURATION_NOTE_SECS per conversation
    (`noted`, main()'s). A sweep of one period is the plain cadence and says nothing."""
    wait = pos["periods"] * SWEEP_SECS
    if pos["periods"] < 2 or wait < LATE_SECS \
            or time.time() - noted.get(conversation_id, float("-inf")) < SATURATION_NOTE_SECS:
        return
    noted[conversation_id] = time.time()
    print(f"WATCH-INFO sweep {_where(conversation_id, name, is_dm)} took {pos['periods']} periods "
          f"for {pos['pages']} history pages - its off-page replies waited up to "
          f"{round(wait / 60)} minutes (SKILL.md, the pacing)", file=sys.stderr, flush=True)


def _top_spenders(spent: dict, n: int = 3) -> str:
    """The `n` conversations with the most calls in `spent` (`_spend`), most
    first, each with its split: `#feed 41 (38 pages, 3 reads, 0 revival)`."""
    by: dict[str, dict] = {}
    for (where, kind), calls in spent.items():
        by.setdefault(where, {"page": 0, "read": 0, "revival": 0})[kind] += calls
    top = sorted(by.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))[:n]
    return ", ".join(
        f"{where} {sum(c.values())} ({c['page']} page{'s' * (c['page'] != 1)}, "
        f"{c['read']} read{'s' * (c['read'] != 1)}, {c['revival']} revival)" for where, c in top)


def _note_saturation(saturated: dict, budget: dict, sweeps: dict) -> None:
    """ONE WATCH-INFO line, at most once per SATURATION_NOTE_SECS, when sweeps still
    in progress found the whole budget spent on every one of the last SWEEP_EVERY
    polls - a full sweep period. It is not an error, and repeating it every poll
    would be the flood that stops the follower. It ends with the three
    conversations that made the most budgeted calls in the polls it names, each
    split by pass (`_top_spenders`), so it says which conversation and which pass
    fills the budget. main() starts the count again at the start of every poll
    that follows one that was not saturated, so it covers exactly the streak the
    line reports - hours of healthy polls before it do not dilute it, and a streak
    longer than SATURATION_NOTE_SECS is counted whole on each of its lines, as
    their `last <n> polls` says."""
    saturated["polls"] = saturated["polls"] + 1 if budget["left"] <= 0 and sweeps else 0
    if saturated["polls"] >= SWEEP_EVERY and time.time() - saturated["noted"] >= SATURATION_NOTE_SECS:
        saturated["noted"] = time.time()
        top = _top_spenders(budget.get("spent") or {})
        print(f"WATCH-INFO sweeps found the whole budget ({SWEEP_BUDGET} calls a poll) spent on each "
              f"of the last {saturated['polls']} polls, {len(sweeps)} still in progress - off-page "
              f"replies arrive late (SKILL.md, the budget)" + (f"; top: {top}" if top else ""),
              file=sys.stderr, flush=True)


# --- Socket Mode: the connection ------------------------------------------
# A connection attempt that fails, or a connection that ends before it has
# stayed up SOCKET_STABLE_SECS, waits 1, 2, 4 ... seconds before the next one,
# at most SOCKET_BACKOFF_MAX. `apps.connections.open` is Tier 1 (about one call
# a minute sustained), so the ceiling sits above a minute. A connection that
# did stay up - Slack refreshes them periodically - is replaced at once.
SOCKET_BACKOFF_MAX = 120
SOCKET_STABLE_SECS = 60
# A socket WATCH-ERROR line - a drop, or an outage still going on - prints at most
# this often: the repetition says a fault has not ended, without one wake-up per
# attempt. The outage's own WATCH-INFO lines are once each (`SocketMode.run`).
SOCKET_NOTE_SECS = 3600
# The secret shapes a socket error's text could carry: a token, or the
# connection URL with its one-use ticket. Replaced before any line is printed.
_SECRET = re.compile(r"\bx(?:app|oxb|oxp|oxa)-[A-Za-z0-9-]+|\bwss?://\S+")
# The oldest websockets major version Socket Mode runs on. Older ones import and
# then never connect: 12.0 rejects `ping_interval`/`ping_timeout` on the sync
# client and 13.1 fails with them, so the watcher would retry for good with the
# install check green. A newer one is accepted while its `connect` still names
# every argument the watcher passes (`_websockets_check`).
WEBSOCKETS_MIN = 15
# What `_socket_connect` passes to websockets' `connect`, besides the URL.
_CONNECT_ARGS = ("open_timeout", "ping_interval", "ping_timeout", "close_timeout", "logger")
# The connection's own logger, with nothing to write to. websockets logs a dead
# connection ("keepalive ping failed") with its traceback, and with no handler
# configured Python's last-resort handler prints it to stderr - where a
# follower passes `Traceback` as a crash and wakes the session for a drop the
# watcher reports itself, once, redacted (`SocketMode.run`). watch.test.py 19p.
_WS_LOGGER = logging.getLogger("slack-watch.websockets")
_WS_LOGGER.addHandler(logging.NullHandler())
_WS_LOGGER.propagate = False


def _redact(text: str) -> str:
    return _SECRET.sub("<redacted>", text)


def open_socket_url() -> str:
    """A fresh Socket Mode URL from `apps.connections.open`, called with the
    app-level token. Never printed: the URL is a credential for one connection."""
    return api("apps.connections.open", token_file=APP_TOKEN_FILE, post=True)["url"]


def _websockets_check() -> tuple[str, str] | None:
    """Why Socket Mode cannot run on this python - (a short reason with no
    digits, the detail) - or None. The `websockets` package missing, older than
    WEBSOCKETS_MIN, or with a `connect` that does not name every argument
    `_socket_connect` passes. Never a stop: the watcher polls without Socket
    Mode and says why (`main`)."""
    try:
        import inspect
        import websockets
        from websockets.sync.client import connect
    except ImportError as e:
        return ("the websockets package is not installed for the watcher's python",
                f"the websockets package is not importable by {sys.executable} ({e})")
    version = str(getattr(websockets, "__version__", "unknown"))
    try:
        named = set(inspect.signature(connect).parameters)
        major = int(version.split(".")[0])
    except (TypeError, ValueError):
        named, major = set(), 0
    if major < WEBSOCKETS_MIN or not set(_CONNECT_ARGS) <= named:
        return ("the installed websockets is too old for Socket Mode",
                f"websockets {version} is installed for {sys.executable}; Socket Mode needs "
                f"{WEBSOCKETS_MIN} or newer, whose client takes {', '.join(_CONNECT_ARGS)}")
    return None


def websockets_problem() -> str | None:
    """`_websockets_check`'s detail, for installation/check: one rule, read by
    the watcher and the check alike."""
    found = _websockets_check()
    return found[1] if found else None


def _socket_connect(url: str):
    """The WebSocket connection Socket Mode reads: websockets' sync client, its
    keepalive pinging every 20 s, and its log sent nowhere (`_WS_LOGGER`). The
    keyword arguments are `_CONNECT_ARGS`."""
    from websockets.sync.client import connect
    return connect(url, open_timeout=10, ping_interval=20, ping_timeout=20, close_timeout=5,
                   logger=_WS_LOGGER)


def _digit_free(text: str) -> str:
    """`text` with every digit run replaced: a socket WATCH-ERROR line goes
    through the follower's `WATCH-ERROR (?!.*429)`, which drops any line holding
    `429` - a minute count, an errno, a port - however unrelated to a rate limit."""
    return re.sub(r"\d+", "#", text)


def _retry_after(error: BaseException | None) -> float | None:
    """The seconds Slack's Retry-After asks for, when `error` is its HTTP 429."""
    if isinstance(error, urllib.error.HTTPError) and error.code == 429:
        try:
            return float(error.headers.get("Retry-After"))
        except (TypeError, ValueError, AttributeError):
            return None
    return None


class SocketMode:
    """The Socket Mode connection, on a thread of its own. It acknowledges each
    envelope the moment it is read and hands every event and every line it has
    to say to the poll loop's thread through `events`, as ("event", event,
    event_id) and ("line", text). It touches no cursor and prints nothing: one
    thread writes the cursor files and stdout, so nothing interleaves.

    `live` is True from Slack's `hello` to the end of that connection, and
    `hellos` counts the hellos; main() reads both to decide when the history
    poll must run in full (`main`, the safety net)."""

    def __init__(self, open_url, connect, events=None, wait=None, clock=time.monotonic):
        self.events = events if events is not None else queue.Queue()
        self.live = False
        self.hellos = 0
        self.lock_fd = None
        self._open_url, self._connect, self._clock = open_url, connect, clock
        self._stop = threading.Event()
        self._wait = wait or self._stop.wait
        self._ws = None
        self._hello_at = None
        # An OUTAGE runs from a failed attempt to the next connection that stays
        # up SOCKET_STABLE_SECS. It prints ONE `WATCH-INFO socket down` line, one
        # `WATCH-ERROR socket still down` each SOCKET_NOTE_SECS it lasts, and at
        # most ONE `WATCH-INFO socket back up`: a hello alone does not end it, or
        # a connection that flaps - hello, drop, hello - would print two lines
        # per flap, each a wake-up.
        self._down_since = None
        self._back_said = False

    def start(self) -> None:
        threading.Thread(target=self.run, name="slack-socket-mode", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def _line(self, text: str) -> None:
        self.events.put(("line", text))

    def run(self) -> None:
        fails, last_note = 0, float("-inf")
        while not self._stop.is_set():
            self._hello_at, error, reason = None, None, None
            try:
                with self._connect(self._open_url()) as ws:
                    self._ws = ws
                    reason = self._serve(ws)
            except Exception as e:   # a refused open, a failed handshake, a dropped socket
                error = e
            finally:
                self._ws = None
                self.live = False
            if self._stop.is_set():
                return
            now = self._clock()
            retry_after = _retry_after(error)
            # The cause, redacted, and with no status digits: a follower drops a
            # WATCH-ERROR carrying `429`, so a rate limit is said in words.
            if retry_after is not None:
                why = f"Slack rate-limited apps.connections.open (retry after {retry_after:g}s)"
            elif error is not None:
                why = f"{type(error).__name__}: {_redact(str(error))}"
            elif self._hello_at is None:
                why = f"Slack ended the connection before its hello ({reason or 'no reason given'})"
            else:
                why = (f"Slack ended the connection after {now - self._hello_at:.0f}s "
                       f"({reason or 'no reason given'})")
            if self._hello_at is not None and now - self._hello_at >= SOCKET_STABLE_SECS:
                # A connection that stayed up is replaced at once, and its end is
                # no outage. A refresh says nothing; a DROP says so, at most once
                # per SOCKET_NOTE_SECS, as a line - never as a traceback (19p).
                fails, self._down_since, self._back_said = 0, None, False
                if error is not None and now - last_note >= SOCKET_NOTE_SECS:
                    self._line(f"WATCH-ERROR socket dropped, reconnecting now: {_digit_free(why)}")
                    last_note = now
                continue
            fails += 1
            delay = max(min(SOCKET_BACKOFF_MAX, 2 ** (fails - 1)), retry_after or 0)
            if self._down_since is None:
                self._down_since, last_note = now, now
                self._line(f"WATCH-INFO socket down - polling every {POLL_SECS:g}s until it is back; "
                           f"cause: {why}; next attempt in {delay:g}s")
            elif now - last_note >= SOCKET_NOTE_SECS:
                self._line(f"WATCH-ERROR socket still down, polling at the normal interval: "
                           f"{_digit_free(why)}")
                last_note = now
            self._wait(delay)

    def _serve(self, ws) -> str | None:
        """Read frames until Slack asks for a new connection, returning the reason
        it gave. A dropped connection raises out of `recv`."""
        while not self._stop.is_set():
            raw = ws.recv()
            try:
                frame = json.loads(raw)
            except ValueError:
                frame = None
            if not isinstance(frame, dict):
                self._line("WATCH-ERROR socket: a frame that is not a JSON object was skipped")
                continue
            # ⚠️ ACK FIRST, BEFORE ANYTHING ELSE IS DONE WITH THE ENVELOPE. Slack
            # wants the ack within 3 s and re-sends an envelope it did not get one
            # for; every envelope that carries an id is acked, whatever its type,
            # so an event this watcher ignores is never re-sent either.
            envelope = frame.get("envelope_id")
            if envelope:
                ws.send(json.dumps({"envelope_id": envelope}))
            kind = frame.get("type")
            if kind == "hello":
                self._hello(frame)
            elif kind == "disconnect":
                return str(frame.get("reason") or "")
            elif kind == "events_api":
                payload = frame.get("payload") or {}
                if isinstance(payload.get("event"), dict):
                    self.events.put(("event", payload["event"], payload.get("event_id")))
        return None

    def _hello(self, frame: dict) -> None:
        self._hello_at = self._clock()
        self.live = True
        self.hellos += 1
        # The process's FIRST connection says "connected", even after a failed
        # start: there was no "up" for it to be back from.
        if self.hellos == 1:
            self._line(f"WATCH-INFO socket connected - Socket Mode delivers messages, and reactions "
                       f"on this bot's messages, as they arrive; the history poll runs every "
                       f"{SOCKET_POLL_EVERY * POLL_SECS:g}s as the safety net")
            self._back_said = self._down_since is not None
        elif self._down_since is not None and not self._back_said:
            self._line(f"WATCH-INFO socket back up after "
                       f"{(self._hello_at - self._down_since) / 60:.0f} min - Socket Mode delivers "
                       f"again; the history poll is back to every {SOCKET_POLL_EVERY * POLL_SECS:g}s")
            self._back_said = True
        # ⚠️ Slack hands each event to ONE of an app's open connections. A second
        # holder of this app token - a copy run against another config - takes
        # part of this agent's traffic and nothing errors, so it is said here,
        # on every hello that shows it. The poll still delivers the messages it
        # took, late; the reactions it took are lost.
        n = frame.get("num_connections")
        if isinstance(n, int) and n > 1:
            self._line(f"WATCH-ERROR socket: Slack reports {n} open Socket Mode connections for this "
                       f"app - each event goes to only one of them, so another process holding this "
                       f"app token takes part of this watcher's events (SKILL.md, Socket Mode)")


def socket_preflight() -> str | None:
    """Can Socket Mode start on this python, with this config? None when it can;
    otherwise the short, digit-free reason it is off - the watcher then polls at
    the normal interval and says so once an hour (`main`). The daemon form runs
    this before it connects, and `--once` runs it too, so the smoke test shows
    what the daemon will do.

    ⚠️ THE DEPENDENCY NEVER STOPS THE WATCHER. A websockets that is missing, or
    too old for the arguments `_socket_connect` passes, turns Socket Mode OFF
    and leaves delivery to the poll: an exit there would be a restart loop that
    delivers nothing, and on a host where websockets is the system package an
    upgrade of it would silence every Socket Mode watcher at its next restart.
    One WATCH-INFO line here gives the detail and the fix.
    A token file that cannot be read IS a broken config, and stops it with
    WATCH-CONFIG as an unreadable token.path does - after a WATCH-ERROR line
    the follower passes, so the restart loop is seen, not silent."""
    try:
        with open(APP_TOKEN_FILE) as f:
            f.read(1)
    except OSError as e:
        print(f"WATCH-ERROR config: socket.app_token_path {APP_TOKEN_FILE} cannot be read "
              f"({e.strerror or type(e).__name__}) - the watcher stops until it can; fix the file, "
              f"or set SLACK_WATCH_APP_TOKEN_PATH= (empty) to run without Socket Mode",
              file=sys.stderr, flush=True)
        sys.exit(f"WATCH-CONFIG {CONFIG_FILE}: socket.app_token_path {APP_TOKEN_FILE} cannot be read "
                 f"({e.strerror or e})")
    found = _websockets_check()
    if not found:
        return None
    print(f"WATCH-INFO socket: Socket Mode is off - {found[1]}; the watcher polls every "
          f"{POLL_SECS:g}s instead. Install websockets {WEBSOCKETS_MIN} or newer for that python "
          f"(Debian/Ubuntu system python: `apt install python3-websockets`; elsewhere: `pip install "
          f"-r <skill>/installation/requirements.txt`), then restart the watcher",
          file=sys.stderr, flush=True)
    return found[0]


def start_socket_mode() -> tuple:
    """(the running SocketMode, None) when an app token is configured and it can
    start; (None, the reason it is off) when its dependency is not there
    (`socket_preflight`); (None, None) with no app token, or when another
    process holds the token - the watcher is then the plain poller.

    ⚠️ ONE CONNECTION PER APP TOKEN. Slack spreads an app's events over all its
    open connections, so a second process connected with the same token takes
    part of the traffic with nothing failing. The daemon form's own lock stops a
    second watcher on the same config; this stops one on a COPY of it: an
    exclusive flock on the token file itself, held for the life of the process.
    Advisory, on a read-only descriptor, so nothing that reads the file is
    affected, and nothing is written beside a secret. A holder found here costs
    this process its socket, not its delivery: it polls as it always has, and
    says so. The lock is on the token file's inode: a token REPLACED by a rename
    is a new inode, and a process started after that locks it beside the old
    holder, so a token is rotated with the watcher stopped (SKILL.md, Socket
    Mode). A refused process does not try again; a restart does. `--once` never
    calls this (main)."""
    if not APP_TOKEN_FILE:
        return None, None
    off = socket_preflight()
    if off:
        return None, off
    fd = os.open(APP_TOKEN_FILE, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        print(f"WATCH-INFO socket: another process holds a Socket Mode connection on the app token "
              f"{APP_TOKEN_FILE} - not opening a second one; polling every {POLL_SECS:g}s",
              file=sys.stderr, flush=True)
        return None, None
    sock = SocketMode(open_socket_url, _socket_connect)
    sock.lock_fd = fd
    sock.start()
    return sock, None


# --- Socket Mode: delivery ---------------------------------------------------
# Process-scoped memories, each bounded at MEMORY_ITEMS, oldest out first.
MEMORY_ITEMS = 5000
# (conversation, ts) -> thread parent ts, for every thread reply of THIS bot's
# that an event showed this process: a reaction line is printed only for a
# reaction on one of the bot's own messages (`deliver_reaction`), and a reaction
# event names only its message's ts, so this is how the line can name the thread.
_THREAD_OF: dict = {}
# Subtypes an EVENT carries where conversations.history lists the same message
# with none: an upload (a file, a voice clip) is `file_share` in the event and a
# plain message in history. The event path drops the subtype before the poll's
# own rule (`is_deliverable`) runs, so it delivers exactly what the poll does -
# kept, the event path would drop an upload and the safety-net poll print it
# minutes late, after the text sent with or after it. watch.test.py 19e-ii.
EVENT_ONLY_SUBTYPES = frozenset({"file_share"})
# event_id of every reaction line printed: Slack re-sends an event whose ack it
# missed, and a reaction has no cursor to stop the repeat.
_REACTIONS_SEEN: dict = {}
# user id -> is a bot (`users.info`), for the reaction line's marker.
_IS_BOT: dict = {}
_BOT_LOOKUP_NOTED: set = set()


def _remember(memory: dict, key, value) -> None:
    memory[key] = value
    if len(memory) > MEMORY_ITEMS:
        del memory[next(iter(memory))]


def _watched(conversation_id: str, channels: dict, dms: dict, retired: set) -> bool:
    """Does the poll watch this conversation? An event anywhere else - an MPIM,
    which no discovery lists, or a channel not discovered yet - prints nothing:
    it has no name for its line, and a conversation's first sight is the poll's,
    which delivers what arrived before it (the invite race, the DM window)."""
    return conversation_id not in retired and (conversation_id in channels or conversation_id in dms)


def deliver_message_event(event: dict, channels: dict, dms: dict, retired: set,
                          states: dict) -> None:
    """Print a `message` event's line - the line the poll prints for that
    message, byte for byte - unless the poll's rules drop the message, the poll
    delivered it already, or an event did. The rules are the poll's own:
    `is_deliverable` (an edit, a delete, a join, this bot's own post: nothing),
    the first-sight floor, the channel cursor for a top-level message and a
    broadcast, the thread's cursor for a reply. Records the delivery in
    `pushed` (`_prune_pushed`) and saves, so the poll does not deliver it again.
    A conversation with no first sight yet is left to the poll's first sight."""
    if event.get("subtype") in EVENT_ONLY_SUBTYPES:
        event = {k: v for k, v in event.items() if k != "subtype"}
    cid, ts = event.get("channel"), event.get("ts")
    if not cid or not ts:
        return
    parent = event.get("thread_ts")
    if parent and parent != ts and event.get("user") == BOT_USER:
        _remember(_THREAD_OF, (cid, ts), parent)
    if not _watched(cid, channels, dms, retired) or not is_deliverable(event):
        return
    state = states.get(cid)
    if state is None:
        state = states[cid] = load_state(cid)
    if not state:
        return
    if parent == ts or event.get("subtype") == THREAD_BROADCAST:
        parent = None   # listed in history at top level, behind the channel cursor
    cursor = state["channel_ts"] if parent is None else (state.get("threads") or {}).get(parent)
    floor = state.get("baseline_ts") or state["channel_ts"]
    if float(ts) <= float(floor) or (cursor is not None and float(ts) <= float(cursor)) \
            or ts in (state.get("pushed") or {}):
        return
    is_dm = cid in dms
    try:
        emit(event, dms.get(cid) if is_dm else channels.get(cid), parent_ts=parent, is_dm=is_dm)
        # After the line, never before: a process killed between the two
        # delivers the message again from the poll, rather than not at all.
        state.setdefault("pushed", {})[ts] = parent
    finally:
        _prune_pushed(state)
        save_state(cid, state)


# The reaction events a line is printed for, and the word the line says.
REACTION_EVENTS = {"reaction_added": "added", "reaction_removed": "removed"}


def _is_bot(uid: str) -> bool:
    """Is this user a bot? A reaction event carries no `bot_id`, so the marker
    comes from `users.info`, asked once per user per process. A failed lookup
    prints the line without the marker and is not cached, so the next reaction
    asks again; ONE WATCH-INFO line per error code says the marker is missing."""
    if uid not in _IS_BOT:
        try:
            _IS_BOT[uid] = bool((api("users.info", user=uid).get("user") or {}).get("is_bot"))
        except Exception as e:
            code = getattr(e, "code", type(e).__name__)
            if code not in _BOT_LOOKUP_NOTED:
                _BOT_LOOKUP_NOTED.add(code)
                print(f"WATCH-INFO users.info failed ({code}) - reaction lines carry no [bot] marker "
                      f"while it does", file=sys.stderr, flush=True)
            return False
    return _IS_BOT[uid]


def deliver_reaction(event: dict, event_id: str | None, channels: dict, dms: dict,
                     retired: set) -> None:
    """Print ONE line for a reaction added to or removed from one of THIS bot's
    own messages:

        SLACK <#name|DM> reaction :<name>: <added|removed> by <sender> on [ts <message ts>]
        SLACK <#name|DM> reaction :<name>: <added|removed> by <sender> on reply in thread <parent ts> [ts <message ts>]

    The conversation and the sender read as on a message line; `[ts ...]` is the
    reacted-to message's. The thread is named when this process saw that
    message's event (`_THREAD_OF`). Push only: no poll reads a reaction, so one
    made while the socket is down is never delivered.
    ⚠️ ONLY ON THE BOT'S OWN MESSAGE (`item_user`), and never the bot's own
    reaction. A reaction on the bot's post is someone answering it - the one an
    agent acts on. Every other reaction is noise to it: each agent's claim
    `eyes` and hourglass sit on a person's request, and delivered, every claim
    in a shared channel would wake every other agent's session. A reaction on a
    file, or in a conversation the poll does not watch, prints nothing either."""
    item = event.get("item") or {}
    cid, ts, uid, name = item.get("channel"), item.get("ts"), event.get("user"), event.get("reaction")
    if item.get("type") != "message" or not (cid and ts and uid and name) or uid == BOT_USER \
            or event.get("item_user") != BOT_USER:
        return
    if not _watched(cid, channels, dms, retired) or (event_id and event_id in _REACTIONS_SEEN):
        return
    is_dm = cid in dms
    thread = _THREAD_OF.get((cid, ts))
    on = f"reply in thread {thread} [ts {ts}]" if thread else f"[ts {ts}]"
    print(f"SLACK {_conversation(channels.get(cid), is_dm)} reaction :{name}: "
          f"{REACTION_EVENTS[event['type']]} by {_label(uid, _is_bot(uid))} on {on}", flush=True)
    if event_id:
        _remember(_REACTIONS_SEEN, event_id, True)


def handle_socket_item(item: tuple, channels: dict, dms: dict, retired: set, states: dict) -> None:
    """One item from the socket thread, on the poll loop's thread: print its
    line, or deliver its event. A message and a reaction are delivered; every
    other event type - `app_mention`, which repeats a message, and anything
    unknown - was acked and prints nothing. One event's failure is one line and
    costs no other event."""
    if item[0] == "line":
        print(item[1], file=sys.stderr, flush=True)
        return
    _, event, event_id = item
    try:
        if event.get("type") == "message":
            deliver_message_event(event, channels, dms, retired, states)
        elif event.get("type") in REACTION_EVENTS:
            deliver_reaction(event, event_id, channels, dms, retired)
    except Exception as e:
        print(f"WATCH-ERROR socket event {event.get('type')} {type(e).__name__}: {_redact(str(e))}",
              file=sys.stderr, flush=True)


def acquire_singleton_lock():
    """Slack-agent-only + single-instance guards (both exit 0 so a Monitor just ends).

    Only the agent whose CLAUDE_CONFIG_DIR matches config's owner.claude_config_dir
    owns the watch: every other agent refuses here, so all services can share the
    same arm-at-session-start rule without double-processing. The flock catches
    everything else (a leftover watcher from a crashed session, a concurrent
    manual run). One lock covers all channels - a single watcher process handles
    every discovered channel. Returns the held lock fd; keep it referenced for
    process lifetime.
    """
    caller_dir = os.environ.get("CLAUDE_CONFIG_DIR", "")
    owner = os.path.realpath(os.path.expanduser(OWNER_CONFIG_DIR))
    if not caller_dir or os.path.realpath(caller_dir) != owner:
        print(
            f"WATCH-GUARD not the owning agent "
            f"(CLAUDE_CONFIG_DIR={caller_dir or '<unset>'}, owner={OWNER_CONFIG_DIR}); not watching",
            file=sys.stderr, flush=True,
        )
        sys.exit(0)
    os.makedirs(CACHE_DIR, exist_ok=True)
    fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("WATCH-GUARD another watcher already holds the lock; not watching", file=sys.stderr, flush=True)
        sys.exit(0)
    return fd


def assert_token_readable() -> None:
    """Stop on a token file that cannot be read, with a WATCH-CONFIG line naming the
    key and the path, before the first Slack call. Left to api(), its open() raises
    a traceback, which under the unit is a crash loop whose only line names no key.
    Called at startup (assert_configured_workspace), never at import:
    installation/check imports this module and words its own remedy per errno."""
    try:
        with open(TOKEN_FILE) as f:
            f.read(1)
    except OSError as e:
        sys.exit(f"WATCH-CONFIG {CONFIG_FILE}: token.path {TOKEN_FILE} cannot be read "
                 f"({e.strerror or e})")


def assert_configured_workspace() -> None:
    """Refuse to poll a workspace the config was not written for.

    The config names a workspace; the token file decides which workspace is
    actually reached. Nothing keeps those in step, and pointing this watcher at
    a second workspace means editing both - so the mismatch is a real mistake,
    not a hypothetical. Left unchecked it is also a SILENT one: the watcher
    happily polls the token's workspace while every ID in the config (bot user,
    known-user labels, the charter's authorization table keyed to them) belongs
    to the other one, which surfaces as strangers posting under familiar names.
    One auth.test call at startup, once per process, after the token file is
    known to be readable.
    """
    assert_token_readable()
    team = api("auth.test").get("team_id")
    if team != TEAM_ID:
        sys.exit(
            f"WATCH-CONFIG workspace mismatch: token belongs to team {team}, but "
            f"{CONFIG_FILE} declares {TEAM_ID} ({WORKSPACE_DOMAIN}). Refusing to poll."
        )


def main() -> None:
    once = "--once" in sys.argv
    # --once = the smoke test, which runs beside the live watcher: it skips the owner
    # guard and the lock both, and SKILL.md (Ownership) says so.
    if not once:
        _lock = acquire_singleton_lock()  # noqa: F841 - held for process lifetime
    # ⚠️ SIGTERM's default action ends the process without running a single
    # `finally`: the cursors a poll or sweep in flight had advanced - their lines
    # already printed - would not be saved, and the restarted watcher would print
    # them again. `Terminated` passes every `except Exception` below and runs the
    # saves on its way out; `run()` then ends the process by the signal.
    signal.signal(signal.SIGTERM, _on_sigterm)
    assert_configured_workspace()
    # Socket Mode, when an app token is configured; None otherwise, and then
    # every line below runs exactly as the plain poller's. `--once` never opens
    # a socket: it is the smoke test that runs beside the live watcher, and a
    # second connection on the same app token would take part of its events -
    # but it runs the same preflight, so it shows what the daemon will do.
    # `socket_off` is why Socket Mode is off when it is configured and cannot
    # run here (`socket_preflight`): the poll runs every POLL_SECS, as without
    # it, and one WATCH-ERROR line an hour says so (`off_noted`).
    if once:
        sock, socket_off = None, (socket_preflight() if APP_TOKEN_FILE else None)
    else:
        sock, socket_off = start_socket_mode()
    off_noted = float("-inf")
    # No seed: discovery owns the channel set outright - the bot is a member of
    # many channels and none is privileged. Until the first discovery returns,
    # the set is empty and nothing is polled; cursors on disk make that a delay,
    # not a loss (see the module docstring).
    channels: dict[str, str] = {}
    dms: dict[str, str] = {}       # {dm_id: partner_uid}; empty until im scopes exist
    dm_warn: dict = {}             # one-shot missing_scope warn latch for discover_dms
    chan_warn: dict = {}           # one-shot missing_scope warn latch for private channels
    states: dict[str, dict] = {}
    # Conversations Slack says are gone/unreadable (GONE_CONVERSATION_ERRORS).
    # Process-scoped on purpose: a restart re-probes every one of them, so a
    # retirement can never outlive the condition that caused it by more than one
    # watcher lifetime, and nothing has to be un-stuck by hand.
    retired: set[str] = set()
    sweeps: dict[str, dict] = {}   # sweeps in progress, {conversation id: position}
    revivals: dict[str, dict] = {}  # revival steps armed or in progress, the same shape
    saturated = {"polls": 0, "noted": float("-inf")}   # the budget-saturation notice
    spent: dict = {}               # budgeted calls of its streak, {(conversation, kind): calls}
    long_noted: dict = {}          # when each conversation's last long-sweep line was printed
    poll_count = 0
    last_edge: dict = {}            # Socket Mode: the edge each conversation's last page read reached
    net_hellos = -1                 # Socket Mode: the socket's hello count at the last full poll

    def pump(secs: float) -> None:
        # Socket Mode: deliver what the socket thread queued, waiting up to `secs`
        # for more. 0 drains what is queued now (between conversations of a poll).
        deadline = time.monotonic() + secs
        while True:
            left = deadline - time.monotonic()
            try:
                item = sock.events.get(timeout=left) if left > 0 else sock.events.get_nowait()
            except queue.Empty:
                return
            handle_socket_item(item, channels, dms, retired, states)

    def sweep_step(cid: str, name: str | None, is_dm: bool, edge: str | None, step=None) -> None:
        # ⚠️ A completed sweep arms ONE revival step, which waits until it has run:
        # the scan's demand follows the sweeps', so when sweeps fall behind the scan
        # slows with them instead of running ahead of them through the aging. Where a
        # sweep spans several periods the cycle stretches by its span. watch.test.py 17v.
        done = run_sweep(cid, name, states[cid], edge, sweeps, budget, is_dm=is_dm, step=step)
        if done:
            _note_long_sweep(long_noted, cid, name, is_dm, done)
            if cid not in revivals and (revival := new_revival(edge)):
                revivals[cid] = revival
    while True:
        if poll_count % REDISCOVER_EVERY == 0:
            try:
                discovered = discover_channels(chan_warn)
                if discovered:  # keep last known set on an empty/failed discovery
                    channels = discovered
            except Exception as e:  # transient API failure must not lose the channel set
                print(f"WATCH-ERROR discovery {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            try:
                # {} on missing_scope (logged once) or a transient failure keeps the
                # last known DM set; re-probed every cycle so DMs light up on reinstall.
                dms = discover_dms(dm_warn)
            except Exception as e:
                print(f"WATCH-ERROR dm-discovery {type(e).__name__}: {e}", file=sys.stderr, flush=True)
            # A retirement survives rediscovery as long as the conversation is
            # STILL in the watched set - otherwise the ~60s cycle would re-add it
            # and the flood would resume at one line per rediscovery. Dropping
            # out of discovery is the one event that clears it: the conversation
            # left the watched set entirely, so a later reappearance is a new
            # conversation as far as this process knows, and gets one fresh probe
            # (and at most one fresh WATCH-INFO). Pruning against the EFFECTIVE
            # sets, not against this cycle's raw results, is what keeps a
            # transient discovery failure - which deliberately keeps the last
            # known set - from un-retiring everything and re-flooding. A sweep
            # or revival step in progress is forgotten the same way.
            retired.intersection_update(channels.keys() | dms.keys())
            for in_progress in (sweeps, revivals, last_edge):
                for gone in in_progress.keys() - (channels.keys() | dms.keys()):
                    del in_progress[gone]
        # ⚠️ THE SAFETY NET. With Socket Mode up, events deliver and the history
        # page of every conversation is read only every SOCKET_POLL_EVERY polls -
        # and on EVERY poll while the socket is down, and on the first poll after
        # each new hello, because a reconnect is where events are lost. A
        # conversation with no first sight is read on any poll: the poll's first
        # sight is what delivers its opening messages. ONLY the page read waits:
        # sweeps, revival steps and the budget keep their own per-poll schedule
        # (watch.test.py 19k-ii), from the edge the conversation's last read
        # reached. Without a socket every poll reads every page, exactly as before.
        if socket_off and time.time() - off_noted >= SOCKET_NOTE_SECS:
            off_noted = time.time()
            # Digit-free, so the follower's `WATCH-ERROR (?!.*429)` cannot drop it.
            print(f"WATCH-ERROR socket off: {socket_off} - polling at the normal interval until it is "
                  f"fixed (SKILL.md, Socket Mode)", file=sys.stderr, flush=True)
        net = (sock is None or not sock.live or poll_count % SOCKET_POLL_EVERY == 0
               or sock.hellos != net_hellos)
        if sock is not None and net:
            net_hellos = sock.hellos
        # ONE budget per poll for every sweep's calls, shared by all conversations,
        # so sweeps in progress together cannot stack (SKILL.md, the sweep's cost).
        # The saturation line counts the calls of the streak it reports: from the
        # start of its first poll, every call of that poll included.
        if not saturated["polls"]:
            spent.clear()
        budget = None if once else {"left": SWEEP_BUDGET, "spent": spent}
        watched = [(c, n, False) for c, n in channels.items()] + [(d, u, True) for d, u in dms.items()]
        # ⚠️ The shared budget is first-come, so the order rotates every poll: in a fixed
        # order a saturated budget would never reach the conversations at the end.
        turn = poll_count % len(watched) if watched else 0
        watched = watched[turn:] + watched[:turn]
        # ⚠️ THE AGING. A thread the scan revives gets a cursor inside the window, and
        # the old-parent pass then spends a call on it every sweep: enough of them and
        # the sweeps take the whole budget every poll, so a step that only spends what
        # they leave would never run again - silently, while the threads it has not
        # reached age past the window edge. A step that went SWEEP_EVERY polls without
        # a call therefore runs FIRST, before any sweep, until its page is done: the
        # sweeps are delayed, never starved for good, and the per-poll ceiling stays
        # where it was. watch.test.py 17r.
        for cid, name, is_dm in watched:
            if cid not in retired and revivals.get(cid, {}).get("waited", 0) >= SWEEP_EVERY:
                run_sweep(cid, name, states[cid], None, revivals, budget, is_dm=is_dm,
                          step=revive_channel)
        polled = []   # the conversations polled this cycle, in this cycle's order, with their edges
        for cid, name, is_dm in watched:
            if sock is not None:
                pump(0)
            if cid in retired:
                continue
            # Its due polls: one every SWEEP_EVERY, at its phase (`sweep_due`). A due poll
            # starts a sweep, or opens a new period of history pages for the one in
            # progress (THE PACING, `sweep_channel`) - before the poll, so a poll
            # that fails does not hold the cap for one more period.
            due = once or sweep_due(cid, poll_count)
            if due and cid in sweeps:
                sweeps[cid]["period_pages"] = 0
                sweeps[cid]["periods"] += 1
            if not net and states.get(cid):
                # Socket Mode between safety-net polls: no page read; the sweep
                # goes on from the edge the last read reached.
                edge = last_edge.get(cid)
                polled.append((cid, name, is_dm, edge))
                if cid in sweeps or due:
                    sweep_step(cid, name, is_dm, edge)
                continue
            try:
                state = states.get(cid)
                if state is None:
                    state = states[cid] = load_state(cid)
                # ⚠️ Saved even when the poll raises: the cursors move message by
                # message, so a failed poll's state records what it delivered, and
                # a restart before the next good poll does not deliver it again.
                # Not while the state is still empty (a first sight that failed),
                # so a conversation never polled successfully leaves no file.
                try:
                    edge = poll_channel(cid, name, state, is_dm=is_dm)
                finally:
                    if state:
                        save_state(cid, state)
            except Exception as e:  # one conversation's failure must not kill the whole watch
                reason = gone_conversation_reason(e)
                if reason:
                    retired.add(cid)
                    print(f"WATCH-INFO retired {_where(cid, name, is_dm, with_id=True)}: Slack says "
                          f"{reason} - not polled again by this process unless it leaves discovery "
                          f"and returns", file=sys.stderr, flush=True)
                else:
                    print(f"WATCH-ERROR {_where(cid, name, is_dm)} {type(e).__name__}: {e}",
                          file=sys.stderr, flush=True)
                continue  # a poll that failed reached no edge: no sweep this cycle
            if sock is not None:
                last_edge[cid] = edge
            polled.append((cid, name, is_dm, edge))
            if cid in sweeps or due:
                sweep_step(cid, name, is_dm, edge)
        # ⚠️ The revival scan spends only what every poll and sweep above LEFT of the
        # budget, so it runs here, after all of them, never beside its own
        # conversation's sweep: there it would take calls first-come from the sweeps
        # of the conversations after it in this poll's order. The order is still this
        # poll's rotated one, so a budget the sweeps leave short reaches every step.
        if budget is not None:
            _note_saturation(saturated, budget, sweeps)
        for cid, name, is_dm, _edge in polled:
            pos = revivals.get(cid)
            if pos is None or pos["waited"] >= SWEEP_EVERY:   # none, or aged: it ran first
                continue
            if budget is not None and budget["left"] <= 0:
                pos["waited"] += 1
                continue
            pos["waited"] = 0
            run_sweep(cid, name, states[cid], None, revivals, budget, is_dm=is_dm,
                      step=revive_channel)
        # ⚠️ THE CAP BITES ONLY UNDER CONTENTION. What every poll, sweep and revival
        # step above left of the budget goes, in this poll's rotated order, to the
        # sweeps the cap stopped (`_capped`): they read past it. Last on purpose: it
        # spends only what would sit idle, so the revival steps' share and their
        # coupling to completed sweeps are untouched, and after the saturation check,
        # so a sweep reading idle budget is never reported as saturation.
        # watch.test.py 17y.
        for cid, name, is_dm, edge in polled:
            if budget is None or budget["left"] <= 0:
                break
            if cid in sweeps and _capped(sweeps[cid]):
                sweep_step(cid, name, is_dm, edge, step=_past_the_cap)
        poll_count += 1
        if once:
            return
        if sock is None:
            time.sleep(POLL_SECS)
        else:
            pump(POLL_SECS)


class Terminated(BaseException):
    """Raised by the SIGTERM handler. A BaseException, so no `except Exception`
    swallows it and every `finally` on its way out runs."""


def _on_sigterm(*_) -> None:
    raise Terminated()


def run() -> None:
    """The entry point. ⚠️ A SIGTERM ends the process BY the signal, after the
    saves, never with exit 0: a supervisor that restarts on a signal death treats
    exit 0 as a deliberate stop - it is how the WATCH-GUARD refusals stop the
    service - so a terminated watcher that exited 0 would stay down after an
    ad-hoc `kill`. The WATCH-GUARD `sys.exit(0)` is a SystemExit, not caught here,
    and still exits 0."""
    try:
        main()
    except Terminated:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTERM)


if __name__ == "__main__":
    run()
