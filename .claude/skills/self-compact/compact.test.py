#!/usr/bin/env python3
"""Regression guard for compact.py: target resolution, the refusals, the exact argv,
the plan (the message, then the wake line), the dry run, the pane reading, the sender's
verified sends against a simulated session, and the detach itself.

Offline. No tmux server is contacted - every tmux call in resolution goes through an
injected `run` stub, and the sender runs against FakeSession (section 8), a model of a
Claude Code pane on a fake clock, so this exercises the decisions rather than tmux. The
one case that spawns a real process (section 9) runs a python callable, not tmux, for
the same reason: what is under test there is the double fork, not key delivery.

Section 3 carries a REGRESSION PIN against a guard that was here and was wrong: nothing
in resolution may be gated on an environment variable. Its reasoning is beside the case.

⚠️ THREE CONTROLS HOLD THIS FILE UP. None is decorative, and removing any of them
leaves a suite that passes while measuring nothing:

  1. THE HEALTHY-PATH CASES (sections 1, 7 and 8). Most of this file asserts that
     something is REFUSED, NOT READY or FAILED. A `resolve()` that raised Refusal
     unconditionally, a View that never found a box, or a sender that never typed
     would turn every one of those green at once. Section 1 resolves (once with the
     wake line ON, which the wake-line refusals lean on), section 7 opens with an empty
     box read as ready, and section 8 opens with an idle session that receives both
     sends. If one of them fails, no negative result in its section carries any
     information. Every wake-line refusal also asserts that it names `--wake-message`,
     so a refusal of the MAIN message cannot stand in for it.
  2. THE ARGV AND PLAN EQUALITY (sections 5 and 6). It compares the whole value, not a
     membership or a substring. `--` is what stops tmux parsing a message that begins
     with a dash as flags (measured on tmux 3.6: `send-keys -l "-bar"` dies `unknown
     flag -b` and types nothing), and an `in`-style assertion cannot see it removed.
     The same whole-value equality covers the plan - both sends, their order and their
     waits - because the wake line is the only thing that starts a turn after the
     compaction, and a plan that silently lost it would still contain `/compact`.
  3. THE BLIND SENDER (section 8). `blind()` is a sender that does not read the pane:
     wait, type, Enter. Each NEGATIVE CONTROL runs it on the same FakeSession fixture
     as the verified sender and asserts that it FAILS there - it types into a running
     turn, leaves the wake line in the input box, and submits the next /compact as
     plain text behind it. Without them a fixture could be too kind to tell the two
     senders apart.

Run: python3 <skill dir>/compact.test.py   (exits nonzero on any failure)
"""
import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import time

_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "compact.py")
_spec = importlib.util.spec_from_file_location("compact_mod", _SCRIPT)
c = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(c)

_failures = []


def check(name, cond, detail=""):
    if cond:
        print("ok   %s" % name)
    else:
        print("FAIL %s%s" % (name, ("  [%s]" % detail) if detail else ""))
        _failures.append(name)


def fake_tmux(sessions=("claude-agent", ), current="claude-agent:0", answer_rc=0):
    """A tmux stand-in. Records the argv it is handed, answers the three calls
    resolve() makes: display-message, list-sessions, has-session."""
    calls = []

    def run(argv):
        calls.append(argv)
        if "display-message" in argv:
            return (answer_rc, current if answer_rc == 0 else "", "" if answer_rc == 0
                    else "no server running")
        if "list-sessions" in argv:
            return (0, "\n".join(sessions), "")
        if "has-session" in argv:
            want = argv[argv.index("-t") + 1]
            return (0, "", "") if want in sessions else (1, "", "can't find session: %s" % want)
        raise AssertionError("unexpected tmux call: %r" % (argv, ))

    run.calls = calls
    return run


def refusal(**kw):
    """Call resolve() with defaults filled in; return the Refusal text, or None."""
    kw.setdefault("message", "/compact")
    kw.setdefault("delay", 3.0)
    kw.setdefault("env", {})
    kw.setdefault("uid", 1000)
    kw.setdefault("run", fake_tmux())
    try:
        c.resolve(**kw)
        return None
    except c.Refusal as e:
        return str(e)


def resolved(**kw):
    kw.setdefault("message", "/compact")
    kw.setdefault("delay", 3.0)
    kw.setdefault("env", {})
    kw.setdefault("uid", 1000)
    kw.setdefault("run", fake_tmux())
    return c.resolve(**kw)


SOCK = "/run/claude-tmux-agent/tmux-1000/default"
INSIDE = {"TMUX": "%s,1533747,0" % SOCK}

# --- 1. CONTROL: the healthy path resolves ------------------------------------------
# Read the banner at the top of this file before touching this section.
r = resolved(env=INSIDE)
check("CONTROL: a session inside tmux resolves its own socket and pane",
      r == {"socket": SOCK, "target": "claude-agent:0", "own": "claude-agent:0"}, repr(r))
r = resolved(env=INSIDE, wake_message=c.DEFAULT_WAKE_MESSAGE,
             wake_delay=c.DEFAULT_WAKE_DELAY)
check("CONTROL: the same resolution with the default wake line ON",
      r == {"socket": SOCK, "target": "claude-agent:0", "own": "claude-agent:0"}, repr(r))

# --- 2. Socket resolution, most explicit source first --------------------------------
check("socket comes from $TMUX's first field, not the whole variable",
      c.socket_path(INSIDE, 1000) == SOCK)
check("socket falls back to $TMUX_TMPDIR/tmux-<uid>/default",
      c.socket_path({"TMUX_TMPDIR": "/run/claude-tmux-agent"}, 1000) == SOCK)
check("the uid is the CALLER's, not a hardcoded 1000",
      c.socket_path({"TMUX_TMPDIR": "/run/d"}, 501) == "/run/d/tmux-501/default")
check("--socket beats every environment source",
      c.socket_path(INSIDE, 1000, socket="/tmp/x/s") == "/tmp/x/s")
check("--tmpdir beats $TMUX",
      c.socket_path(INSIDE, 1000, tmpdir="/tmp/d") == "/tmp/d/tmux-1000/default")
check("nothing to resolve from returns None rather than guessing",
      c.socket_path({}, 1000) is None)

r = resolved(env={"TMUX_TMPDIR": "/run/claude-tmux-agent"})
check("resolution from $TMUX_TMPDIR alone reaches the single live session",
      r["socket"] == SOCK and r["target"] == "claude-agent:0", repr(r))

r = resolved(env=INSIDE, socket="/tmp/ctest/s", target="probe:0",
             run=fake_tmux(sessions=("probe", ), current="probe:0"))
check("explicit --socket + --target address another server",
      r == {"socket": "/tmp/ctest/s", "target": "probe:0", "own": "probe:0"}, repr(r))

r = resolved(env=INSIDE, target="claude-agent:1")
check("a --target in the caller's OWN session is accepted",
      r["target"] == "claude-agent:1", repr(r))

# --- 3. Refusals ---------------------------------------------------------------------
m = refusal(env={})
check("no $TMUX, no $TMUX_TMPDIR, no override: refuses",
      m is not None and "cannot resolve a tmux socket" in m, repr(m))

m = refusal(env=INSIDE, target="claude-other:0",
            run=fake_tmux(sessions=("claude-agent", "claude-other")))
check("a --target in ANOTHER session is refused (this types into its own pane only)",
      m is not None and "is not this session" in m, repr(m))

m = refusal(env=INSIDE, message="")
check("an empty message is refused", m is not None and "nothing to send" in m, repr(m))

m = refusal(env=INSIDE, message="ping\nrm -rf /")
check("a message carrying a newline is refused (it would submit early and send the rest)",
      m is not None and "newline" in m, repr(m))

m = refusal(env=INSIDE, delay=-1)
check("a negative delay is refused", m is not None and "negative" in m, repr(m))

m = refusal(env=INSIDE, wake_message="", wake_delay=90.0)
check("an empty wake message is refused, naming --wake-message",
      m is not None and "--wake-message" in m and "nothing to send" in m, repr(m))

m = refusal(env=INSIDE, wake_message="post-compaction\nrm -rf /", wake_delay=90.0)
check("a wake message carrying a newline is refused, naming --wake-message",
      m is not None and "--wake-message" in m and "newline" in m, repr(m))

m = refusal(env=INSIDE, wake_message="wake\r", wake_delay=90.0)
check("a wake message carrying a carriage return is refused",
      m is not None and "--wake-message" in m and "newline" in m, repr(m))

m = refusal(env=INSIDE, wake_message="wake", wake_delay=-1)
check("a negative wake delay is refused",
      m is not None and "--wake-delay is negative" in m, repr(m))

m = refusal(env=INSIDE, wake_message=None, wake_delay=-1)
check("with no wake line (--no-wake) the wake delay is not checked", m is None, repr(m))

m = refusal(env=INSIDE, run=fake_tmux(answer_rc=1))
check("a socket no server answers on is refused, carrying tmux's own error",
      m is not None and "no tmux server answered" in m and "no server running" in m, repr(m))

m = refusal(env=INSIDE, target="claude-agent:0",
            run=fake_tmux(sessions=("someone-else", ), current="claude-agent:0"))
check("a target whose session the server cannot find is refused",
      m is not None and "is not on" in m, repr(m))

m = refusal(env={"TMUX_TMPDIR": "/run/claude-tmux-agent"},
            run=fake_tmux(sessions=("a", "b"), current="a:0"))
check("outside tmux with several sessions and no --target: refuses as ambiguous",
      m is not None and "2 sessions" in m, repr(m))

# ⚠️ REGRESSION PIN, NOT A NICETY: no environment variable may gate resolution.
# CLAUDE_CODE_CHILD_SESSION was once read here as a subagent marker. MEASURED
# 2026-09-12 on both sides, it is set to 1 in a SUBAGENT turn and set to 1 in the
# ROOT turn as well (read in the pane-owning session's own shell), so it marks a Bash
# tool call rather than a subagent, and the guard keyed on it refused the one caller
# the script exists to serve. This case fails the moment such a guard comes back. The
# hazard it was aimed at is real and is handled by the RULE in SKILL.md - only the
# session that owns the pane runs this - because no discriminator has been read on
# both sides. Do not re-add one without both readings.
# Caught rather than left to raise: a re-added guard must come back as a NAMED failure,
# not as a traceback that stops the file before the sections below it ever run.
try:
    _marked = resolved(env=dict(INSIDE, CLAUDE_CODE_CHILD_SESSION="1"))
except c.Refusal as _e:
    _marked = {"target": "REFUSED: %s" % _e}
check("no environment marker gates resolution (CLAUDE_CODE_CHILD_SESSION is set in the "
      "ROOT turn too, so a guard on it refuses the pane owner)",
      _marked["target"] == "claude-agent:0", repr(_marked))

# --- 4. The order of the probes ------------------------------------------------------
# Each check performs a real operation rather than a stat: the server is asked a
# question and the session is asked to be found. A path-existence check would be green
# on a socket file left behind by a dead server.
run = fake_tmux()
resolved(env=INSIDE, run=run)
verbs = [a[3] for a in run.calls]
check("resolution probes by ASKING tmux: display-message then has-session",
      verbs == ["display-message", "has-session"], repr(verbs))

# --- 5. CONTROL: the exact argv of one send ------------------------------------------
# Read the banner at the top of this file before touching this section.
text, enter = c.sender_argv(SOCK, "claude-agent:0", "/compact")
check("CONTROL: literal send is exact, with -l and the -- that protects a leading dash",
      text == ["tmux", "-S", SOCK, "send-keys", "-t", "claude-agent:0", "-l", "--",
               "/compact"], repr(text))
check("Enter is a SEPARATE call, and carries no -l (which would type the word)",
      enter == ["tmux", "-S", SOCK, "send-keys", "-t", "claude-agent:0", "Enter"],
      repr(enter))
text_dash, _ = c.sender_argv(SOCK, "claude-agent:0", "-bar")
check("a message beginning with a dash still lands after --, where tmux reads it as text",
      text_dash[-2:] == ["--", "-bar"], repr(text_dash))

T = "claude-agent:0"
LOG = "/state/self-compact/claude-agent.log"


def _plan(steps, timeout=c.DEFAULT_READY_TIMEOUT):
    return {"socket": SOCK, "target": T, "ready_timeout": timeout, "log": LOG,
            "steps": steps}


plan = c.build_plan(SOCK, T, "/compact", 3.0, "wake up", 90.0, log=LOG)
check("CONTROL: two steps, the message then the wake line, each with its own wait",
      plan == _plan([{"name": "message", "text": "/compact", "wait": 3.0},
                     {"name": "wake", "text": "wake up", "wait": 90.0}]), repr(plan))
plan = c.build_plan(SOCK, T, "/compact", 3.0, None, 90.0, log=LOG)
check("no wake message: exactly one step",
      plan == _plan([{"name": "message", "text": "/compact", "wait": 3.0}]), repr(plan))
check("the default log is per tmux session, under $XDG_STATE_HOME",
      c.default_log("claude-agent:0", {"XDG_STATE_HOME": "/x"})
      == "/x/self-compact/claude-agent.log")

# --- 6. The dry run prints and spawns nothing ----------------------------------------
_spawned = []
_real_spawn = c.spawn_detached
c.spawn_detached = lambda job: _spawned.append(job) or 4242
_state = tempfile.mkdtemp(prefix="compact-state-")
os.environ["XDG_STATE_HOME"] = _state
os.environ["TMUX"] = "%s,1,0" % SOCK
os.environ.pop("TMUX_TMPDIR", None)
# Set, not popped: the CLI path must run with the marker present, because that is
# what the pane-owning session's own shell carries.
os.environ["CLAUDE_CODE_CHILD_SESSION"] = "1"
_real_run = c._run
c._run = fake_tmux()
_LOG = os.path.join(_state, "self-compact", "claude-agent.log")


def _plan_of(job):
    """The plan a spawned job carries: main() hands spawn_detached run_plan(plan)."""
    return job.args[0] if job.func is c.run_plan else ("NOT run_plan", job)


buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = c.main(["--dry-run", "--message", "ping", "--delay", "7"])
out = buf.getvalue()
check("--dry-run exits 0", rc == 0, "rc=%r" % rc)
check("--dry-run prints socket, target, message, delay and the log",
      SOCK in out and "claude-agent:0" in out and "ping" in out and "7s" in out
      and _LOG in out, repr(out))
check("--dry-run prints all four commands of the two sends, the wake line second",
      out.count("send-keys") == 4
      and 0 <= out.find("-l -- ping") < out.find("-l -- " + c.DEFAULT_WAKE_MESSAGE)
      and "120s" in out, repr(out))
check("--dry-run spawns nothing and writes no log",
      _spawned == [] and not os.path.exists(_LOG), repr(_spawned))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = c.main(["--dry-run", "--message", "/exit", "--no-wake"])
out = buf.getvalue()
check("--dry-run --no-wake prints one send and no wake line",
      rc == 0 and out.count("send-keys") == 2 and c.DEFAULT_WAKE_MESSAGE not in out
      and "-l -- /exit" in out, repr(out))
check("--dry-run --no-wake spawns nothing either", _spawned == [], repr(_spawned))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = c.main(["--message", "ping", "--delay", "0"])
out = buf.getvalue()
check("a real run spawns the sender and reports its pid", rc == 0 and len(_spawned) == 1
      and "4242" in out, "rc=%r out=%r spawned=%r" % (rc, out, _spawned))
# Three lines: the pid, when the wake line is typed (the caller reads that to know how
# long the session stays without a turn), and the log that holds the outcome.
_out_lines = out.splitlines()
check("a real run prints the pid line, the wake line's timing, then the log path",
      len(_out_lines) == 3 and _out_lines[0].startswith("sender pid 4242: ")
      and _out_lines[1] == "wake line: types %r once compacted, 120s after the message "
      "at the latest" % c.DEFAULT_WAKE_MESSAGE
      and _out_lines[2] == "log: %s (ends in OK or FAILED)" % _LOG, repr(out))
check("a real run creates the log it names, so the sender can write to it",
      os.path.isfile(_LOG), _LOG)
# CONTROL (banner, item 2): the defaults reach the sender. This is the CLI wiring - a
# default changed, or the wake step dropped between parse_args and spawn - which the
# build_plan() equality in section 5 cannot see because it is handed its arguments.
check("CONTROL: by default the sender gets the message, then the default wake line "
      "after the default wake delay",
      _plan_of(_spawned[-1]) == {"socket": SOCK, "target": T,
                                 "ready_timeout": c.DEFAULT_READY_TIMEOUT, "log": _LOG,
                                 "steps": [{"name": "message", "text": "ping", "wait": 0.0},
                                           {"name": "wake", "text": c.DEFAULT_WAKE_MESSAGE,
                                            "wait": c.DEFAULT_WAKE_DELAY}]},
      repr(_plan_of(_spawned[-1])))
check("the wake defaults are the documented ones",
      c.DEFAULT_WAKE_DELAY == 120.0 and c.DEFAULT_WAKE_MESSAGE
      == "Compaction done. First: re-arm the monitors your charter names. "
         "Then re-read your charter and the agent rules, pick up what you were holding, "
         "and stand by.",
      "%r %r" % (c.DEFAULT_WAKE_DELAY, c.DEFAULT_WAKE_MESSAGE))
# The default is GENERIC: it names no install's daemons, transport or units, because an
# install that has them passes its own text with --wake-message. A default that named
# one install's monitors would send every other install's agent looking for watchers it
# does not run, on the one turn that is supposed to restore its working state.
check("the default wake line names no transport or daemon of any one install",
      not any(w in c.DEFAULT_WAKE_MESSAGE.lower()
              for w in ("slack", "discord", "telegram", "scheduler", "daemon", "watcher")),
      c.DEFAULT_WAKE_MESSAGE)
# SKILL.md quotes the default so a reader knows what arrives without opening the script.
# A mirror nothing compares is a second copy that drifts, so it is compared here, with
# whitespace collapsed because the prose wraps inside the quotation.
with open(os.path.join(os.path.dirname(_SCRIPT), "SKILL.md"), encoding="utf-8") as _fh:
    _skill_text = " ".join(_fh.read().split())
check("SKILL.md quotes the default wake line verbatim",
      " ".join(c.DEFAULT_WAKE_MESSAGE.split()) in _skill_text, c.DEFAULT_WAKE_MESSAGE)

# The log is created (main refuses one it cannot write), so it lives in this run's
# own state directory: a fixed path in the shared /tmp that another user's run
# created first is a log this user cannot write.
_XLOG = os.path.join(_state, "x.log")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = c.main(["--message", "ping", "--delay", "0", "--wake-message", "go",
                 "--wake-delay", "5", "--ready-timeout", "60", "--log", _XLOG])
check("--wake-message, --wake-delay, --ready-timeout and --log reach the sender",
      rc == 0 and _plan_of(_spawned[-1]) == {
          "socket": SOCK, "target": T, "ready_timeout": 60.0, "log": _XLOG,
          "steps": [{"name": "message", "text": "ping", "wait": 0.0},
                    {"name": "wake", "text": "go", "wait": 5.0}]},
      "rc=%r plan=%r" % (rc, _plan_of(_spawned[-1])))

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = c.main(["--message", "/exit", "--delay", "0", "--no-wake"])
check("--no-wake hands the sender the message alone",
      rc == 0 and _plan_of(_spawned[-1])["steps"]
      == [{"name": "message", "text": "/exit", "wait": 0.0}],
      "rc=%r plan=%r" % (rc, _plan_of(_spawned[-1])))
check("--no-wake prints the pid line and the log line, no wake line",
      len(buf.getvalue().splitlines()) == 2 and "wake line" not in buf.getvalue(),
      repr(buf.getvalue()))

_n = len(_spawned)
buf = io.StringIO()
err = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
    rc = c.main(["--wake-message", "a\nb"])
check("a wake-message refusal exits 2, names --wake-message, and spawns nothing",
      rc == 2 and "--wake-message" in err.getvalue() and len(_spawned) == _n,
      "rc=%r err=%r" % (rc, err.getvalue()))

err = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
    rc = c.main(["--ready-timeout", "0"])
check("a zero --ready-timeout is refused", rc == 2 and "--ready-timeout" in err.getvalue()
      and len(_spawned) == _n, "rc=%r err=%r" % (rc, err.getvalue()))

err = io.StringIO()
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
    rc = c.main(["--log", "/proc/self/no-such-dir/x.log"])
check("a sender log that cannot be written is refused before anything is spawned",
      rc == 2 and "cannot write the sender log" in err.getvalue() and len(_spawned) == _n,
      "rc=%r err=%r" % (rc, err.getvalue()))

buf = io.StringIO()
err = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
    rc = c.main(["--message", ""])
check("a refusal exits 2 and says why on stderr",
      rc == 2 and "nothing to send" in err.getvalue(), "rc=%r err=%r" % (rc, err.getvalue()))

c.spawn_detached = _real_spawn
c._run = _real_run
shutil.rmtree(_state, ignore_errors=True)

# --- 7. Reading the pane --------------------------------------------------------------
# The lines below are the shapes `capture-pane -p -e` returns on Claude Code 2.1.33x:
# the box borders carry a colour SGR before the rule, the input line starts with an
# SGR, the cursor glyph and an NBSP.
E = "\x1b"
BORDER = E + "[38;5;228m" + "─" * 60 + E + "[39m"
STATUS = "  " + E + "[38;5;210m⏵⏵ bypass permissions on" + E + "[38;5;246m · 2 monitors"
PANEL = "  " + E + "[1m❯ ●" + E + "[0m " + E + "[1mmain" + E + "[0m"


def pane(*input_rows, above=(), below=(STATUS, ), panel=True):
    rows = [E + "[39m❯\xa0" + input_rows[0]] + ["  " + r for r in input_rows[1:]]
    return "\n".join(["● an earlier message", ""] + list(above) + [BORDER] + rows
                     + [BORDER] + list(below) + ([PANEL] if panel else []))


v = c.View(pane(" "))
check("CONTROL: an empty box is ready, and the agents panel's cursor below it is not "
      "read as the input line", v.box and v.ready and not v.typed, vars(v))
v = c.View(pane(" " + E + "[2mkeep going" + E + "[0m"))
check("the dim placeholder is not typed text", v.box and v.ready, vars(v))
v = c.View(pane(" " + E + "[2mwhat's in flight now?"))
check("an unterminated dim span is dropped to the end of the line", v.ready, vars(v))
v = c.View(pane(" " + E + "[38;5;2mhalf-typed"))
check("a colour whose index is 2 (38;5;2) is a colour, not dim: the text is typed",
      v.typed and v.rows == ["half-typed"], vars(v))
v = c.View(pane(" /compact"))
check("typed text is read, NBSP and cursor stripped", v.typed and v.rows == ["/compact"]
      and v.holds("/compact") and not v.ready, vars(v))
v = c.View(pane(" Compaction done. First: re-arm the monitors your",
                "charter names."))
check("a wrapped line is held whole, whitespace aside",
      v.holds("Compaction done. First: re-arm the monitors your charter names.")
      and not v.newline, vars(v))
v = c.View(pane(" Compaction done.", ""))
check("an input ending in an empty row is an Enter that became a newline",
      v.holds("Compaction done.") and v.newline, vars(v))
v = c.View(pane(" ", above=[E + "[38;5;174m✻" + E + "[39m Working… (3s · esc to interrupt)", ""]))
check("the spinner's 'esc to interrupt' above the box is a running turn", v.busy
      and not v.ready, vars(v))
v = c.View(pane(" ", below=[STATUS + " · esc to interrupt"]))
check("the status bar's 'esc to interrupt' under the box is a running turn", v.busy, vars(v))
v = c.View("\n".join(["● a message quoting esc to interrupt in prose"] + [""] * 6
                     + [BORDER, E + "[39m❯\xa0 ", BORDER, STATUS]))
check("'esc to interrupt' in the transcript, away from the box, is not a turn",
      v.ready, vars(v))
v = c.View("\n".join(["● a quoted pane in the transcript:", BORDER,
                     E + "[39m❯\xa0/usage", BORDER, ""]) + "\n" + pane(" "))
check("an earlier border-and-prompt pair on screen is not the live box: the LAST one is",
      v.ready, vars(v))
v = c.View("\n".join(["● no box here", E + "]8;id=1;https://x" + E + "\\link" + E + "]8;;" + E + "\\"]))
check("no prompt box on the pane: not ready, nothing typed", not v.box and not v.ready,
      vars(v))
v = c.View("\n".join([" Background work is running", BORDER, "❯ 1. Exit and stop tasks",
                      "  2. Move to background and exit", "  3. Stay", BORDER]))
check("a numbered selector is a dialog, never the input line", v.dialog and not v.box
      and not v.ready, vars(v))
v = c.View(pane(" ", above=[E + "[2mCompacted (ctrl+o to see full summary)" + E + "[22m"]))
check("a Compacted line is counted", v.compacted == 1, vars(v))


# --- 8. The sender against a simulated session ---------------------------------------
# FakeSession is a small model of a Claude Code pane on a fake clock: turns started by
# something else (a follower line) over given intervals, an input box, and what Enter
# does. Its behaviour is the measured one, from the 2026-12-10 transcript this fix
# answers: an Enter in a running turn QUEUES the line (and on newer builds may interrupt
# the turn instead, which is why the sender never presses it then); an Enter that
# lands as a turn ends can become a NEWLINE in the input, which then sits there across
# every later turn and is prepended to whatever is typed next.
WAKE = c.DEFAULT_WAKE_MESSAGE


class FakeSession:
    def __init__(self, turns=(), newline_on=(), ignored_on=(), compaction=30.0,
                 prefill="", exit_dialog=False, clear_at=None):
        self.t = 0.0
        self.turns = list(turns)
        self.newline_on, self.ignored_on = set(newline_on), set(ignored_on)
        self.compaction, self.exit_dialog, self.clear_at = compaction, exit_dialog, clear_at
        self.input = prefill
        self.enters, self.compacted, self.pending = 0, 0, None
        self.gone, self.dialog = False, False
        self.submitted, self.queued, self.keys, self.notices = [], [], [], []

    # the clock
    def now(self):
        return self.t

    def sleep(self, dt):
        self.t += dt
        if self.pending is not None and self.t >= self.pending:
            self.compacted, self.pending = self.compacted + 1, None
        if self.clear_at is not None and self.t >= self.clear_at:
            self.input, self.clear_at = "", None

    def busy(self):
        return any(s <= self.t < e for s, e in self.turns)

    # what the sender sees
    def capture(self):
        if self.gone:
            return None
        lines = ["● an earlier message"]
        lines += [E + "[2mCompacted (ctrl+o to see full summary)" + E + "[22m"] * self.compacted
        if self.busy():
            lines.append("✻ Working… (3s · esc to interrupt)")
        lines.append("")
        if self.dialog:
            return "\n".join(lines + [" Background work is running", BORDER,
                                      "❯ 1. Exit and stop tasks", "  2. Stay", BORDER])
        rows = []
        for logical in self.input.split("\n"):
            rows += [logical[i:i + 50] for i in range(0, len(logical), 50)] or [""]
        first = (E + "[2mkeep going" + E + "[0m") if not self.input else rows[0]
        lines += [BORDER, E + "[39m❯\xa0" + first] + ["  " + r for r in rows[1:]]
        lines += [BORDER, STATUS + (" · esc to interrupt" if self.busy() else ""), PANEL]
        return "\n".join(lines)

    # what the sender does
    def send_text(self, text):
        self.keys.append((self.t, "text", text))
        self.input += text
        return True

    def send_key(self, key):
        self.keys.append((self.t, "key", key))
        if key == "BSpace":
            self.input = self.input[:-1]
        elif key == "Enter":
            self.enters += 1
            if self.enters in self.ignored_on:
                return True
            if self.enters in self.newline_on:
                self.input += "\n"
                return True
            line, self.input = self.input, ""
            if self.busy():
                self.queued.append(line)
                return True
            self.submitted.append(line)
            if line.strip() == "/compact":
                self.turns.append((self.t, self.t + self.compaction))
                self.pending = self.t + self.compaction
            elif line.strip() == "/exit":
                if self.exit_dialog:
                    self.dialog = True
                else:
                    self.gone = True
            else:
                self.turns.append((self.t, self.t + 5.0))
        return True

    def notify(self, msg):
        self.notices.append(msg)

    def keys_while_busy(self):
        """Keys sent while a turn ran. Replays the turn intervals, so a turn the
        sender's own Enter started is not counted against the keys before it."""
        out = []
        for t, kind, what in self.keys:
            if any(s <= t < e and not (s == t) for s, e in self.turns):
                out.append((t, kind, what))
        return out


def run(session, steps, timeout=600.0):
    lines = []
    ok = c.run_plan(_plan(steps, timeout), io=session, log=lines.append)
    return ok, lines


def blind(session, steps):
    """The sender as it was before this fix: wait, type, Enter, with no read of the
    pane. Kept here as the NEGATIVE CONTROL that proves FakeSession reproduces the
    incident: if the blind sender passed these fixtures, they would test nothing."""
    for step in steps:
        session.sleep(step["wait"])
        session.send_text(step["text"])
        session.send_key("Enter")


MSG = {"name": "message", "text": "/compact", "wait": 3.0}
WAKE_STEP = {"name": "wake", "text": WAKE, "wait": 120.0}

# CONTROL: the healthy path.
s = FakeSession()
ok, lines = run(s, [MSG, WAKE_STEP])
check("CONTROL: an idle session gets /compact, then the wake line once Compacted shows",
      ok and s.submitted == ["/compact", WAKE] and s.input == "" and lines[-1] == "OK",
      "submitted=%r input=%r log=%r" % (s.submitted, s.input, lines))
_wake_at = [t for t, k, w in s.keys if w == WAKE][0]
check("the wake line goes once the compaction finished, not at the fixed wake delay",
      33.0 <= _wake_at < 120.0, "wake typed at t=%.1f" % _wake_at)
check("the healthy path presses no BSpace and one Enter per send",
      [w for _, k, w in s.keys if k == "key"] == ["Enter", "Enter"], repr(s.keys))

# The case the incident was first read as: a turn starts in the --delay gap.
s = FakeSession(turns=[(2.0, 40.0)])
ok, lines = run(s, [MSG, WAKE_STEP])
check("a turn running at the send time: nothing is typed until it ends, then /compact "
      "runs", ok and s.submitted == ["/compact", WAKE] and s.keys[0][0] >= 40.0
      and s.keys_while_busy() == [], "keys=%r" % s.keys)
b = FakeSession(turns=[(2.0, 40.0)])
blind(b, [MSG])
check("NEGATIVE CONTROL: the blind sender types into that running turn",
      b.keys_while_busy() != [], repr(b.keys))

# The incident, replayed: the wake line's Enter becomes a newline.
s = FakeSession(newline_on={2})
ok, lines = run(s, [MSG, WAKE_STEP])
check("an Enter that became a newline is taken back and pressed again: the wake line "
      "submits as typed and the input line ends empty",
      ok and s.submitted == ["/compact", WAKE] and s.input == ""
      and [w for _, k, w in s.keys if k == "key"] == ["Enter", "Enter", "BSpace", "Enter"],
      "submitted=%r input=%r keys=%r" % (s.submitted, s.input, s.keys))
b = FakeSession(newline_on={2})
blind(b, [MSG, WAKE_STEP])
check("NEGATIVE CONTROL: the blind sender leaves the wake line in the input box",
      b.submitted == ["/compact"] and b.input == WAKE + "\n", repr((b.submitted, b.input)))
blind(b, [MSG])
check("NEGATIVE CONTROL: and its next /compact is submitted as plain text behind it, "
      "which is the transcript's 15:58:41 message", b.submitted[-1] == WAKE + "\n/compact",
      repr(b.submitted))
s = FakeSession(prefill=WAKE + "\n")
ok, lines = run(s, [MSG], timeout=30.0)
check("text already in the input line: nothing is typed, and the run FAILS loudly",
      not ok and s.keys == [] and lines[-1].startswith("FAILED send 1 (message)")
      and "the input line holds" in lines[-1] and s.notices
      and s.notices[0].startswith("self-compact: FAILED"),
      "keys=%r log=%r notices=%r" % (s.keys, lines, s.notices))
s = FakeSession(prefill="half a prompt", clear_at=20.0)
ok, lines = run(s, [MSG], timeout=60.0)
check("text that is cleared within the bound is waited out, then the send goes",
      ok and s.submitted == ["/compact"] and s.keys[0][0] >= 20.0, repr(s.keys))

# An Enter that never takes.
s = FakeSession(ignored_on={1, 2, 3, 4})
ok, lines = run(s, [MSG, WAKE_STEP])
check("three Enters that do not submit: FAILED, and the wake line is never typed",
      not ok and [w for _, k, w in s.keys if k == "key"] == ["Enter"] * 3
      and WAKE not in [w for _, k, w in s.keys] and "after 3 Enters" in lines[-1],
      "keys=%r log=%r" % (s.keys, lines))

# A session that never goes idle.
s = FakeSession(turns=[(0.0, 10000.0)])
ok, lines = run(s, [MSG], timeout=60.0)
check("a session busy past the bound: nothing typed, FAILED names the running turn",
      not ok and s.keys == [] and "a turn is running" in lines[-1], repr(lines))

# The wake line waits for idle too, and falls back to the wake delay.
s = FakeSession(compaction=30.0, turns=[(31.0, 200.0)])
ok, lines = run(s, [MSG, WAKE_STEP])
_wake_at = [t for t, k, w in s.keys if w == WAKE]
check("a turn running when the compaction ends: the wake line waits for it",
      ok and _wake_at and _wake_at[0] >= 200.0 and s.keys_while_busy() == [],
      "wake at %r" % _wake_at)
s = FakeSession()
ok, lines = run(s, [{"name": "message", "text": "ping", "wait": 0.0},
                    {"name": "wake", "text": "go", "wait": 20.0}])
_go_at = [t for t, k, w in s.keys if w == "go"]
check("no Compacted line (the message is not /compact): the wake line goes at the wake "
      "delay", ok and _go_at and _go_at[0] >= 20.0 and s.submitted == ["ping", "go"],
      "go at %r submitted=%r" % (_go_at, s.submitted))

# /soft-restart's /exit: the session ending is the success.
s = FakeSession()
ok, lines = run(s, [{"name": "message", "text": "/exit", "wait": 3.0}])
check("/exit --no-wake: the session ending after the Enter is a delivery, logged OK",
      ok and s.submitted == ["/exit"] and lines[-1] == "OK"
      and "session ended" in lines[-2], repr(lines))
s = FakeSession(exit_dialog=True)
ok, lines = run(s, [{"name": "message", "text": "/exit", "wait": 3.0}])
check("/exit met by the exit dialog: FAILED, and no Enter answers the dialog",
      not ok and "dialog" in lines[-1]
      and [w for _, k, w in s.keys if k == "key"] == ["Enter"], repr((lines, s.keys)))

# --- 9. The detach itself, with a real process ---------------------------------------
# tmux is not involved: the job appends a line to a marker file after a short sleep.
# What is under test is that the parent returns IMMEDIATELY, that the sender is in its
# own session (so the signal sent to the turn's process group cannot reach it), and
# that the job really runs there.
tmp = tempfile.mkdtemp(prefix="compact-test-")
marker = os.path.join(tmp, "marker")


def _job():
    # Written aside and renamed into place, so the marker never exists half-written:
    # the poll below stops at the first sight of the file.
    time.sleep(0.6)
    with open(marker + ".part", "w") as fh:
        fh.write("ran %d\n" % os.getpid())
    os.rename(marker + ".part", marker)


pid = c.spawn_detached(_job)
check("spawn_detached returns a plausible pid", pid > 1, "pid=%r" % pid)
check("the parent returns BEFORE the job's delay elapses", not os.path.exists(marker))
# setsid() runs in the INTERMEDIATE child, so the sender is in a new session without
# being its leader - which is the point of the second fork: a non-leader can never
# acquire a controlling terminal. What matters is that neither identifier is shared
# with the caller, because that is what a signal to the turn's process group follows.
check("the sender is outside the caller's session and process group",
      os.getsid(pid) != os.getsid(0) and os.getpgid(pid) != os.getpgid(0),
      "sender sid=%r pgid=%r / caller sid=%r pgid=%r"
      % (os.getsid(pid), os.getpgid(pid), os.getsid(0), os.getpgid(0)))
deadline = time.time() + 20
while time.time() < deadline and not os.path.exists(marker):
    time.sleep(0.2)
got = open(marker).read().split() if os.path.exists(marker) else []
check("the job ran in the detached sender, whose pid the parent reported",
      got == ["ran", str(pid)], repr(got))
shutil.rmtree(tmp, ignore_errors=True)

print()
if _failures:
    print("FAILED: %d check(s): %s" % (len(_failures), ", ".join(_failures)))
    sys.exit(1)
print("ALL CHECKS PASSED")
