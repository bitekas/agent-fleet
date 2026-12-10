#!/usr/bin/env python3
"""compact - type a command into the agent's OWN session from a process that outlives the turn.

An agent cannot type `/compact` into its own prompt from inside a turn: the turn is
the thing that is running. The only actor that can drive that prompt is one that is
still alive after the turn ends. This script spawns it: a fully detached sender that
waits at least `--delay` seconds, then waits until the session is idle with an empty
input line, types the message, presses Enter, and reads the pane back to confirm the
input line emptied - pressing Enter again, up to three times, when it did not.

THE SECOND SEND, AND WHY THE SESSION NEEDS IT

The same sender then waits for the compaction to finish - the pane shows a new
`Compacted` line and the session is idle again - or for `--wake-delay` seconds after the
message at the latest, and types a second line, the wake line (`--wake-message`), with
the same idle gate and the same read-back. A compaction's output is a local command
record, not a user turn: once it finishes, the session sits idle at its prompt and no
turn runs, so without the wake line "the first turn after the compaction", where the
agent re-reads its charter and re-arms its watchers, waits for whatever types next.
The wake line is ordinary text, so it starts an ordinary turn. `--no-wake` drops it.

NOTHING IS TYPED BLIND

Every send is gated on a read of the pane (SKILL.md section 4): no keys go into a
session that is taking a turn, or whose input line holds text, and every Enter is
followed by a read that proves the input line emptied. A send that cannot be
confirmed within its bound types nothing more and fails LOUDLY: one line in the
sender log (`--log`, printed at spawn) and a `display-message` on the pane. The sender
is detached, so its exit status reaches nobody; the log is the one place its outcome
is kept, and every run ends there with `OK` or `FAILED`.

WHAT "DETACHED" HAS TO MEAN HERE, AND WHAT IT DELIBERATELY DOES NOT

Ending a turn signals the turn's children, so the sender must not be one of them. It
is double-forked, `setsid`-ed into its own session and process group, has its stdio
pointed at /dev/null and ignores SIGHUP; the parent reports its pid and exits at once.
That breaks the process TREE, which is the only boundary that matters here.

It does NOT break the cgroup, and it must not try to. An agent session runs as a
systemd service with `KillMode=control-group`, so a service restart kills everything
the session spawned regardless of `setsid`. Escaping that cgroup would be pointless
AND wrong: the tmux session this sender types into is inside the same cgroup, so a
restart takes the target away too. A sender that survived it would type into nothing, or worse, into
whatever reclaimed the pane. Surviving the TURN is the requirement; surviving the
SERVICE is not.

NO CREDENTIALS ARE INVOLVED, AND NONE ARE ACCEPTED

The caller's own environment is the credential. `$TMUX` names the socket the caller is
already connected to and `$TMUX_PANE` identifies its pane, so `display-message` answers
"which session am I in" without anything being passed in. `$TMUX_TMPDIR` is the
fallback for a caller outside tmux. There is no key, token or path to hand over, and
this script never reads one.

Usage (<skill dir> is the directory holding this file):
  <skill dir>/compact.py                   # /compact once idle, then the wake line once compacted
  <skill dir>/compact.py --no-wake         # /compact only
  <skill dir>/compact.py --dry-run         # print what would be sent, spawn nothing
  <skill dir>/compact.py --message ping --delay 3
  <skill dir>/compact.py --wake-message "<the install's own wake text>"
  <skill dir>/compact.py --socket <path> --target <session>:<window> --message ping

Exit codes: 0 sender spawned (or dry run printed), 2 refused with one line saying why.
"""
import argparse
import datetime
import functools
import os
import re
import signal
import subprocess
import sys
import time

DEFAULT_MESSAGE = "/compact"
DEFAULT_DELAY = 3.0
# The wake line names the re-arm first because it is the one whose absence is silent: a
# session whose monitors are not armed looks idle, not broken. Which monitors those are
# is the install's business, so the default defers to the charter, and an install with
# its own wording passes it with --wake-message (its CONTEXT.md carries the text).
DEFAULT_WAKE_MESSAGE = (
    "Compaction done. First: re-arm the monitors your charter names. "
    "Then re-read your charter and the agent rules, pick up what you were holding, "
    "and stand by.")
DEFAULT_WAKE_DELAY = 120.0
# How long one send waits for the session to be ready (idle, input line empty) before
# it gives up and types nothing. A follower line can start a turn that runs for many
# minutes with subagents, so this is generous; it is a bound, not an expectation.
DEFAULT_READY_TIMEOUT = 1800.0
TMUX = "tmux"

POLL = 1.0            # seconds between pane reads
SETTLE = 2            # consecutive ready reads before a send: one read can catch a turn's last frame
TYPE_TIMEOUT = 5.0    # seconds for typed text to appear in the input line
VERIFY_TIMEOUT = 5.0  # seconds for the input line to empty after an Enter
ENTER_ATTEMPTS = 3    # Enters per send before it fails
PAUSE = 0.5           # seconds between the literal text and its Enter, and after a BSpace

RULE = "─" * 5   # the prompt box's top and bottom border: a run of U+2500 at column 0
PROMPT = "❯"     # U+276F, the prompt cursor that starts the input line
NBSP = "\xa0"
BUSY_MARK = "esc to interrupt"
COMPACTED_MARK = "Compacted"


class Refusal(Exception):
    """Refuse to spawn, with one line the caller can act on. Exit code 2."""


class SendFailed(Exception):
    """A send could not be confirmed within its bound. Logged as FAILED."""


def _run(argv):
    """Run a tmux command. Returns (rc, stdout, stderr), all stripped."""
    p = subprocess.run(argv, capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def socket_path(env, uid, socket=None, tmpdir=None):
    """Resolve the tmux socket, most explicit source first.

    `$TMUX` is `<socket>,<pid>,<pane index>`; its first field is the socket the caller
    is already talking to, which is the one answer that cannot be wrong. A socket dir
    (`--tmpdir` or `$TMUX_TMPDIR`) holds `tmux-<uid>/default`, which is where tmux puts
    the default server for that user.
    """
    if socket:
        return socket
    if tmpdir:
        return os.path.join(tmpdir, "tmux-%d" % uid, "default")
    tmux_var = env.get("TMUX", "")
    if tmux_var:
        return tmux_var.split(",")[0]
    env_tmpdir = env.get("TMUX_TMPDIR", "")
    if env_tmpdir:
        return os.path.join(env_tmpdir, "tmux-%d" % uid, "default")
    return None


def _check_text(flag, text):
    """The refusals every typed line obeys, named by the flag that supplied it."""
    if not text:
        raise Refusal("refusing: %s is empty, there is nothing to send" % flag)
    if "\n" in text or "\r" in text:
        raise Refusal(
            "refusing: %s contains a newline, which submits the line early "
            "and sends the remainder as a second prompt" % flag)


def resolve(message, delay, socket=None, tmpdir=None, target=None,
            env=None, uid=None, run=None, wake_message=None, wake_delay=0.0,
            ready_timeout=DEFAULT_READY_TIMEOUT):
    """Resolve socket and target, or raise Refusal. Every check performs a real call.

    `wake_message=None` means no wake line is sent, so it is not checked.

    Nothing here asks whether a path exists. A socket file can be present and belong to
    a dead server, and `os.path.exists` is green on both, so the server is probed by
    asking it a question (`display-message`) and the session by asking it to be found
    (`has-session`). The failure line then carries tmux's own error text.
    """
    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    # Looked up at CALL time, not bound as a default: a default argument freezes the
    # module-level name at def time, and the test's stub then never runs - which the
    # test cannot tell apart from a stub that runs and agrees.
    run = _run if run is None else run

    _check_text("--message", message)
    if delay < 0:
        raise Refusal("refusing: --delay is negative")
    if ready_timeout <= 0:
        raise Refusal("refusing: --ready-timeout must be positive")
    if wake_message is not None:
        _check_text("--wake-message", wake_message)
        if wake_delay < 0:
            raise Refusal("refusing: --wake-delay is negative")

    # ⚠️ THERE IS DELIBERATELY NO SUBAGENT GUARD HERE, AND RE-ADDING ONE ON AN
    # ENVIRONMENT VARIABLE IS A REGRESSION. A subagent inherits its parent's $TMUX, so
    # the session it resolves is the PARENT's pane and compacting from one discards the
    # context of a session that is mid-turn waiting for that subagent to return. That
    # hazard is real; what does not exist is a measured way to detect it from here.
    # MEASURED 2026-09-12, BOTH SIDES, which is the only reading that settles it:
    #   subagent turn   CLAUDE_CODE_CHILD_SESSION=1
    #   root turn       CLAUDE_CODE_CHILD_SESSION=1   (read in the pane-owning session's
    #                                                  own shell, not inferred from it)
    # So the variable marks a Bash tool call, not a subagent, and a guard keyed on it
    # refuses the ONE caller it exists to serve: the session that owns the pane.
    # /proc/<claude pid>/environ is no substitute: it holds the process's EXEC-TIME
    # environment and never the per-tool-call variables the harness injects - a subagent
    # reading it infers a fact about its parent instead of measuring it there.
    # CLAUDE_CODE_SESSION_ID and CLAUDE_CODE_BRIDGE_SESSION_ID are not a substitute: they
    # are different namespaces (a local uuid and the hosted session id), so they differ
    # in the root turn too.
    # The protection is therefore the RULE, stated in SKILL.md and in the agent skill:
    # only the session that owns the pane runs this. A guard whose discriminator has not
    # been read on both sides is worse than no guard, because it is trusted.

    sock = socket_path(env, uid, socket=socket, tmpdir=tmpdir)
    if not sock:
        raise Refusal(
            "refusing: cannot resolve a tmux socket - $TMUX and $TMUX_TMPDIR are both "
            "unset and neither --socket nor --tmpdir was given")

    rc, own, err = run([TMUX, "-S", sock, "display-message", "-p", "#S:#I"])
    if rc != 0 or not own:
        raise Refusal(
            "refusing: no tmux server answered on %s (%s)" % (sock, err or "no output"))
    own_session = own.split(":")[0]

    inside_tmux = bool(env.get("TMUX")) and not socket and not tmpdir
    if target:
        if inside_tmux and target.split(":")[0] != own_session:
            raise Refusal(
                "refusing: --target %s is not this session (%s). This script types into "
                "the caller's own pane and nobody else's." % (target, own))
    elif inside_tmux:
        target = own
    else:
        # Outside tmux there is no $TMUX_PANE to disambiguate, so display-message
        # answered with whichever session the server considers current. That is only
        # trustworthy when there is exactly one.
        rc, out, err = run([TMUX, "-S", sock, "list-sessions", "-F", "#S"])
        if rc != 0:
            raise Refusal("refusing: cannot list sessions on %s (%s)" % (sock, err))
        sessions = [s for s in out.splitlines() if s]
        if len(sessions) != 1:
            raise Refusal(
                "refusing: not running inside tmux and the server on %s has %d sessions "
                "(%s) - pass --target <session>:<window>"
                % (sock, len(sessions), ", ".join(sessions) or "none"))
        target = own

    rc, _, err = run([TMUX, "-S", sock, "has-session", "-t", target.split(":")[0]])
    if rc != 0:
        raise Refusal("refusing: target session %s is not on %s (%s)" % (target, sock, err))

    return {"socket": sock, "target": target, "own": own}


def sender_argv(sock, target, message):
    """The two tmux calls one send makes, in order: the literal text, then Enter.

    ⚠️ `--` is load-bearing, not decoration. Measured on tmux 3.6: without it a message
    beginning with a dash is parsed as flags - `send-keys -l "-bar"` dies with
    `unknown flag -b` and NOTHING is typed, while the caller sees a spawned pid and
    assumes delivery. `-l` keeps tmux from interpreting the text as key names, so
    `/compact` goes in as eight characters rather than as a key sequence.

    Enter is a SEPARATE call: `-l` makes every argument literal, so an `Enter` in the
    same call would type the word.
    """
    return (
        [TMUX, "-S", sock, "send-keys", "-t", target, "-l", "--", message],
        [TMUX, "-S", sock, "send-keys", "-t", target, "Enter"],
    )


# --- Reading the pane ----------------------------------------------------------------
# The input line is read the way /agent-health step 2 reads it, and for the same
# reasons, which are measured there: the line is the PROMPT row DIRECTLY under the
# prompt box's top border (a run of U+2500 at column 0), never "the last PROMPT on
# screen" (the agents panel marks its selected row with the same glyph); it is read
# from `capture-pane -p -e` so the placeholder Claude Code draws in an empty box can be
# told from typed text by its DIM attribute; NBSP reads as a space. A port of that shell
# recipe rather than a call to it, because this skill installs on its own.

_ESCAPE = re.compile(
    r"\x1b\[([0-9;:]*)m"                       # SGR
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?"      # OSC (hyperlinks), BEL or ST terminated
    r"|\x1b\[[0-9;?]*[A-Za-z]"                  # any other CSI
    r"|\x1b[^\[\]]")                            # a lone two-byte escape


def _sgr_dim(params, dim):
    """Fold one SGR's parameters into the dim state. 38/48/58 carry a colour whose
    index can be 2 (`38;5;2`), which is a colour, not dim, so their arguments are
    skipped rather than read as attributes."""
    ps = re.split(r"[;:]", params) if params else ["0"]
    i = 0
    while i < len(ps):
        p = ps[i]
        if p in ("38", "48", "58"):
            if i + 1 < len(ps) and ps[i + 1] == "5":
                i += 3
                continue
            if i + 1 < len(ps) and ps[i + 1] == "2":
                i += 5
                continue
        if p in ("", "0", "22"):
            dim = False
        elif p == "2":
            dim = True
        i += 1
    return dim


def visible(line, drop_dim=False):
    """The text of one captured line with every escape removed, NBSP as a space.
    `drop_dim` also drops the text drawn dim - to the end of the line when the dim
    span is unterminated."""
    out, dim, pos = [], False, 0
    for m in _ESCAPE.finditer(line):
        if not (drop_dim and dim):
            out.append(line[pos:m.start()])
        if m.group(1) is not None or m.group(0) == "\x1b[m":
            dim = _sgr_dim(m.group(1) or "", dim)
        pos = m.end()
    if not (drop_dim and dim):
        out.append(line[pos:])
    return "".join(out).replace(NBSP, " ")


class View:
    """What one capture says about the session.

    box       the prompt box is on the pane (top border, PROMPT row, bottom border)
    rows      the input's rows, dim text dropped, the PROMPT and indentation stripped
    typed     the input line holds text
    newline   the input ends in an empty row: an Enter that became a newline
    busy      a turn is running (`esc to interrupt` beside the box)
    dialog    a numbered selector (`PROMPT 1.`) is on the pane's lower part
    compacted lines on the pane carrying `Compacted`
    """

    def __init__(self, pane):
        raw = pane.split("\n")
        plain = [visible(ln).rstrip() for ln in raw]
        self.box, self.rows, self.busy, self.dialog = False, [], False, False
        self.compacted = sum(1 for ln in plain if COMPACTED_MARK in ln)
        lower = plain[-15:]
        self.dialog = any(re.match(r"\s*%s\s*\d+\.\s" % PROMPT, ln) for ln in lower)
        top = None
        for i in range(len(plain) - 1):
            if plain[i].startswith(RULE) and plain[i + 1].startswith(PROMPT):
                top = i
        bottom = None
        if top is not None:
            for j in range(top + 2, len(plain)):
                if plain[j].startswith(RULE):
                    bottom = j
                    break
        if top is not None and bottom is not None \
                and not re.match(r"%s\s*\d+\.\s" % PROMPT, plain[top + 1]):
            self.box = True
            for k in range(top + 1, bottom):
                row = visible(raw[k], drop_dim=True)
                if k == top + 1:
                    row = row[row.index(PROMPT) + 1:] if PROMPT in row else row
                self.rows.append(row.strip())
            near = plain[max(0, top - 3):top] + plain[bottom + 1:bottom + 4]
            self.busy = any(BUSY_MARK in ln.lower() for ln in near)
        self.typed = any(self.rows)
        self.newline = self.typed and len(self.rows) > 1 and self.rows[-1] == ""

    @property
    def ready(self):
        """Safe to type into: the box is up, no dialog, no turn running, nothing typed."""
        return self.box and not self.dialog and not self.busy and not self.typed

    def holds(self, text):
        """The input line holds exactly `text` (whitespace aside: a long line wraps
        across rows), or the placeholder Claude Code shows for a pasted text."""
        got = re.sub(r"\s+", "", "".join(self.rows))
        return bool(got) and (got == re.sub(r"\s+", "", text)
                              or re.match(r"\[Pastedtext#\d+", got) is not None)


class PaneIO:
    """The sender's four tmux operations and its clock, injectable for the test."""

    def __init__(self, sock, target, run=None, sleep=time.sleep, now=time.monotonic):
        self.sock, self.target = sock, target
        self.run = _run if run is None else run
        self.sleep, self.now = sleep, now

    def capture(self):
        """The pane with its attributes, or None when the pane is gone."""
        rc, out, _ = self.run([TMUX, "-S", self.sock, "capture-pane", "-p", "-e",
                               "-t", self.target])
        return out if rc == 0 else None

    def send_text(self, text):
        return self.run(sender_argv(self.sock, self.target, text)[0])[0] == 0

    def send_key(self, key):
        return self.run([TMUX, "-S", self.sock, "send-keys", "-t", self.target, key])[0] == 0

    def notify(self, msg):
        self.run([TMUX, "-S", self.sock, "display-message", "-t", self.target, msg])


GONE = "gone"


def wait_for(io, pred, timeout, settle=1):
    """Read the pane every POLL seconds until `pred(view)` holds on `settle`
    consecutive reads. Returns (view, last): view is the matching View, GONE when the
    pane disappeared, or None on timeout; last is the last View read."""
    deadline = io.now() + timeout
    run, last = 0, None
    while True:
        pane = io.capture()
        if pane is None:
            return GONE, last
        last = View(pane)
        run = run + 1 if pred(last) else 0
        if run >= settle:
            return last, last
        if io.now() >= deadline:
            return None, last
        io.sleep(POLL)


def deliver(io, text, ready_timeout):
    """One send, verified. Returns "ok" (the input line emptied: submitted, or queued
    behind a turn) or GONE (the session ended after the Enter, which is what `/exit`
    does). Raises SendFailed, having typed nothing more, when it cannot confirm."""
    view, last = wait_for(io, lambda v: v.ready, ready_timeout, settle=SETTLE)
    if view is GONE:
        raise SendFailed("the session is gone; typed nothing")
    if view is None:
        raise SendFailed("the session was not idle with an empty input line within %gs "
                         "(%s); typed nothing" % (ready_timeout, _why(last)))
    if not io.send_text(text):
        raise SendFailed("tmux refused the literal send; typed nothing")
    view, last = wait_for(io, lambda v: v.box and v.holds(text), TYPE_TIMEOUT)
    if view is GONE:
        raise SendFailed("the session is gone after the text was typed")
    if view is None:
        raise SendFailed("the typed text did not appear in the input line (%s); "
                         "Enter not pressed" % _why(last))
    for attempt in range(1, ENTER_ATTEMPTS + 1):
        # Enter only into an idle session: a running turn takes it as a queue or an
        # interrupt depending on the Claude Code build, and neither is a delivery.
        view, last = wait_for(io, lambda v: v.box and not v.busy and not v.dialog
                              and v.holds(text), ready_timeout)
        if view is GONE:
            raise SendFailed("the session is gone with the text unsubmitted")
        if view is None:
            raise SendFailed("before Enter %d the input line did not hold this text in an "
                             "idle session within %gs (%s); pressed nothing"
                             % (attempt, ready_timeout, _why(last)))
        if view.newline:
            # An earlier Enter became a newline in the input (the incident this
            # verification exists for); take it back so the line submits as typed.
            io.send_key("BSpace")
            io.sleep(PAUSE)
        else:
            io.sleep(PAUSE)
        io.send_key("Enter")
        view, last = wait_for(io, lambda v: v.dialog or (v.box and not v.typed)
                              or (v.box and not v.holds(text)), VERIFY_TIMEOUT)
        if view is GONE:
            return GONE
        if view is None and last is not None and not last.box:
            # The box is off the pane (the compaction view, a redraw): wait for it to
            # come back before deciding.
            view, last = wait_for(io, lambda v: v.box or v.dialog, ready_timeout)
            if view is GONE:
                return GONE
            if view is None:
                raise SendFailed("after Enter %d the input box did not come back within "
                                 "%gs" % (attempt, ready_timeout))
        if view is not None and view.dialog:
            raise SendFailed("after Enter %d a dialog is on the pane and takes the keys; "
                             "pressed nothing more" % attempt)
        if view is not None and view.box and not view.typed:
            return "ok"
        if view is not None and view.box and not view.holds(text):
            raise SendFailed("after Enter %d the input line holds text that is not this "
                             "send (%r); pressed nothing more" % (attempt, " ".join(view.rows)))
        # Still holding this text: the Enter did not submit it. Try again.
    raise SendFailed("the text is still in the input line after %d Enters" % ENTER_ATTEMPTS)


def _why(view):
    if view is None:
        return "no read"
    if not view.box:
        return "no input box on the pane"
    if view.dialog:
        return "a dialog is on the pane"
    if view.busy:
        return "a turn is running"
    if view.typed:
        return "the input line holds %r" % " ".join(view.rows)
    return "ready"


def wait_for_compaction(io, baseline, wake_delay, ready_timeout):
    """After the message: wait until the session is ready again AND either the pane
    carries more `Compacted` lines than it did when the message was confirmed, or
    `wake_delay` seconds have passed since then. Returns True, GONE, or raises."""
    start = io.now()
    deadline = start + wake_delay + ready_timeout
    run, last = 0, None
    while True:
        pane = io.capture()
        if pane is None:
            return GONE
        last = View(pane)
        run = run + 1 if last.ready else 0
        done = last.compacted > baseline or io.now() - start >= wake_delay
        if run >= SETTLE and done:
            return True
        if io.now() >= deadline:
            raise SendFailed("the session was not idle with an empty input line within "
                             "%gs of the message (%s); wake line not typed"
                             % (wake_delay + ready_timeout, _why(last)))
        io.sleep(POLL)


def default_log(target, env=None):
    env = os.environ if env is None else env
    base = env.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "self-compact", "%s.log" % target.split(":")[0])


def log_line(path, msg):
    """Append one timestamped line to the sender log. Never raises: the sender has no
    one to raise to."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("%s pid %d %s\n" % (
                datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                os.getpid(), msg))
    except OSError:
        pass


def run_plan(plan, io=None, log=None):
    """Everything the detached sender does, in order. Returns True when every send was
    confirmed. Every outcome ends in the log with `OK` or `FAILED`."""
    io = PaneIO(plan["socket"], plan["target"]) if io is None else io
    log = functools.partial(log_line, plan["log"]) if log is None else log
    steps = plan["steps"]
    log("start: %s into %s" % (", ".join("%s %r" % (s["name"], s["text"]) for s in steps),
                               plan["target"]))
    try:
        baseline = 0
        for n, step in enumerate(steps, 1):
            if step["name"] == "wake":
                got = wait_for_compaction(io, baseline, step["wait"], plan["ready_timeout"])
                if got is GONE:
                    raise SendFailed("the session is gone before the wake line")
            else:
                io.sleep(step["wait"])
            outcome = deliver(io, step["text"], plan["ready_timeout"])
            if outcome is GONE:
                log("send %d (%s): delivered, the session ended after it" % (n, step["name"]))
                if n < len(steps):
                    raise SendFailed("the session ended before send %d" % (n + 1))
                break
            log("send %d (%s): delivered %r" % (n, step["name"], step["text"]))
            pane = io.capture()
            baseline = View(pane).compacted if pane is not None else 0
    except SendFailed as e:
        msg = "FAILED send %d (%s): %s" % (n, step["name"], e)
        log(msg)
        io.notify("self-compact: " + msg)
        return False
    log("OK")
    return True


def build_plan(sock, target, message, delay, wake_message=None, wake_delay=0.0,
               ready_timeout=DEFAULT_READY_TIMEOUT, log=None):
    """The sender's plan: where it types, where it logs, and its sends in order.

    The message waits at least `delay` seconds after the spawn; the wake line waits
    for the compaction to finish, or `wake_delay` seconds after the message at the
    latest. `wake_message=None` leaves the wake step out."""
    steps = [{"name": "message", "text": message, "wait": delay}]
    if wake_message is not None:
        steps.append({"name": "wake", "text": wake_message, "wait": wake_delay})
    return {"socket": sock, "target": target, "ready_timeout": ready_timeout,
            "log": log or default_log(target), "steps": steps}


def spawn_detached(job):
    """Double-fork the sender, run `job()` in it, and return its pid, read back
    through a pipe.

    ONE process performs every send in sequence, so the wake line can never overtake
    the message it follows.

    The intermediate child calls setsid() and forks again, so the grandchild is not a
    session leader and can never acquire a controlling terminal. The parent reaps the
    intermediate child immediately, so no zombie is left behind, and learns the
    grandchild's pid through the pipe because it never forked it itself.
    """
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid > 0:
        os.close(write_fd)
        os.waitpid(pid, 0)
        with os.fdopen(read_fd) as r:
            child_pid = r.read().strip()
        return int(child_pid) if child_pid else 0

    # intermediate child
    try:
        os.close(read_fd)
        os.setsid()
        grandchild = os.fork()
        if grandchild > 0:
            os.write(write_fd, str(grandchild).encode())
            os.close(write_fd)
            os._exit(0)

        # grandchild: the sender
        os.close(write_fd)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        devnull = os.open(os.devnull, os.O_RDWR)
        os.dup2(devnull, 0)
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        job()
    except BaseException:
        os._exit(1)
    os._exit(0)


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="compact.py",
        description="Send a command to the agent's own tmux pane from a detached "
                    "process that outlives the current turn.")
    p.add_argument("--message", default=DEFAULT_MESSAGE,
                   help="text to type (default: %s)" % DEFAULT_MESSAGE)
    p.add_argument("--delay", type=float, default=DEFAULT_DELAY,
                   help="seconds to wait before the first pane read (default: %g)"
                        % DEFAULT_DELAY)
    p.add_argument("--wake-message", default=DEFAULT_WAKE_MESSAGE,
                   help="line typed after the message, which starts the first turn "
                        "(default: %s)" % DEFAULT_WAKE_MESSAGE)
    p.add_argument("--wake-delay", type=float, default=DEFAULT_WAKE_DELAY,
                   help="the latest the wake line waits after the message when no new "
                        "'Compacted' line appears (default: %g)" % DEFAULT_WAKE_DELAY)
    p.add_argument("--no-wake", action="store_true",
                   help="send the message only, no wake line")
    p.add_argument("--ready-timeout", type=float, default=DEFAULT_READY_TIMEOUT,
                   help="seconds one send waits for an idle session with an empty input "
                        "line before it fails (default: %g)" % DEFAULT_READY_TIMEOUT)
    p.add_argument("--log", help="sender log (default: $XDG_STATE_HOME or "
                                 "~/.local/state, then self-compact/<session>.log)")
    p.add_argument("--socket", help="tmux socket path (default: from $TMUX)")
    p.add_argument("--tmpdir", help="tmux socket dir (default: from $TMUX_TMPDIR)")
    p.add_argument("--target", help="tmux target <session>:<window> (default: this pane's)")
    p.add_argument("--dry-run", action="store_true",
                   help="print the resolved target and commands, spawn nothing")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    wake_message = None if args.no_wake else args.wake_message
    try:
        r = resolve(args.message, args.delay, socket=args.socket, tmpdir=args.tmpdir,
                    target=args.target, wake_message=wake_message,
                    wake_delay=args.wake_delay, ready_timeout=args.ready_timeout)
    except Refusal as e:
        print(str(e), file=sys.stderr)
        return 2

    plan = build_plan(r["socket"], r["target"], args.message, args.delay,
                      wake_message, args.wake_delay, args.ready_timeout, args.log)
    if args.dry_run:
        print("socket:  %s" % r["socket"])
        print("target:  %s" % r["target"])
        print("message: %s" % args.message)
        print("delay:   %gs" % args.delay)
        if wake_message is None:
            print("wake:    none (--no-wake)")
        else:
            print("wake:    %s" % wake_message)
            print("wake delay: %gs after the message at the latest" % args.wake_delay)
        print("ready timeout: %gs per send" % args.ready_timeout)
        print("log:     %s" % plan["log"])
        for i, step in enumerate(plan["steps"], 1):
            argv_text, argv_enter = sender_argv(r["socket"], r["target"], step["text"])
            when = ("%gs after the spawn" % step["wait"] if i == 1 else
                    "once compacted, %gs after the message at the latest" % step["wait"])
            print("send %d, %s, into an idle session with an empty input line:" % (i, when))
            print("  %s" % " ".join(argv_text))
            print("  %s" % " ".join(argv_enter))
        print("dry run: nothing spawned")
        return 0

    # The log is the sender's only voice, so a log it cannot write is a refusal here,
    # where someone still reads stderr.
    try:
        os.makedirs(os.path.dirname(plan["log"]), exist_ok=True)
        with open(plan["log"], "a", encoding="utf-8"):
            pass
    except OSError as e:
        print("refusing: cannot write the sender log %s (%s)" % (plan["log"], e),
              file=sys.stderr)
        return 2

    pid = spawn_detached(functools.partial(run_plan, plan))
    print("sender pid %d: types %r into %s on %s once idle, %gs after the spawn at the "
          "earliest" % (pid, args.message, r["target"], r["socket"], args.delay))
    if wake_message is not None:
        print("wake line: types %r once compacted, %gs after the message at the latest"
              % (wake_message, args.wake_delay))
    print("log: %s (ends in OK or FAILED)" % plan["log"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
