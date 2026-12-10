#!/usr/bin/env python3
"""compact_live.test.py - the real compact.py against a real tmux pane.

compact.test.py drives the sender's decisions offline against a model; this drives the
whole path on a private tmux server (its socket under a short /tmp directory, inside
macOS's 104-byte socket limit): `compact.py --socket ... --target ...` spawns its real
detached sender, which reads the pane with `capture-pane -p -e` and types with
`send-keys`. The pane runs a program that draws the shape of a Claude Code prompt box
(a coloured U+2500 border, the U+276F input line with an NBSP and a dim placeholder,
the border again, the status bar) and records, in raw mode, every byte typed into it
and every line Enter submits.

  deliver  CONTROL: an idle box. Both sends are submitted, the message first, and the
           sender log ends in OK. If this fails, nothing below is about the gates.
  busy     the box shows `esc to interrupt` for its first seconds. No byte reaches the
           pane until it clears, then both sends are submitted.
  newline  the pane turns the FIRST Enter into a newline in the input, the way the
           2026-12-10 incident left the wake line in an agent's input box. The sender
           takes it back with BSpace, presses Enter again, and the message is
           submitted exactly as typed.

Exit codes: 0 every case holds; 1 a case failed; 3 NO VERDICT (no tmux, or a pane never
drew its box, so nothing below could be about the sender).
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.realpath(__file__))
COMPACT = os.path.join(HERE, "compact.py")
# A pane program: draw a prompt box, then read every byte typed into it, raw. Enter
# submits the input line (logged as SUBMIT), BSpace deletes, anything else is typed.
# `busy` is a flag file: while it exists the box is drawn with `esc to interrupt`.
PANE = r"""import os, select, sys, time, tty
out, busy_flag, mode = sys.argv[1], sys.argv[2], sys.argv[3]
buf, enters, pending, shown = "", 0, b"", None
RULE = "\x1b[38;5;228m" + "─" * 60 + "\x1b[39m"
def busy():
    return os.path.exists(busy_flag)
def draw():
    rows = buf.split("\n")
    s = "\x1b[2J\x1b[H● probe\r\n"
    s += ("✻ Working… (2s · esc to interrupt)\r\n" if busy() else "\r\n")
    s += RULE + "\r\n\x1b[39m❯\xa0" + (rows[0] if buf else "\x1b[2mkeep going\x1b[0m") + "\r\n"
    for r in rows[1:]:
        s += "  " + r + "\r\n"
    s += RULE + "\r\n  ⏵⏵ bypass permissions on" + (" · esc to interrupt" if busy() else "")
    sys.stdout.write(s)
    sys.stdout.flush()
tty.setraw(0)
log = open(out, "a", buffering=1)
while True:
    state = (buf, busy())
    if state != shown:
        draw()
        shown = state
    ready, _, _ = select.select([0], [], [], 0.1)
    if not ready:
        continue
    b = os.read(0, 1024)
    if not b:
        break
    log.write("%f BYTES %s\n" % (time.time(), "busy" if busy() else "idle"))
    pending += b
    try:
        text, pending = pending.decode("utf-8"), b""
    except UnicodeDecodeError:
        continue
    for ch in text:
        if ch == "\r":
            enters += 1
            if mode == "newline-first" and enters == 1:
                buf += "\n"
            else:
                log.write("%f SUBMIT %r\n" % (time.time(), buf))
                buf = ""
        elif ch == "\x7f":
            buf = buf[:-1]
        else:
            buf += ch
"""
UTF8 = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"

_failures = []


def check(name, cond, detail=""):
    print(("[PASS] " if cond else "[FAIL] ") + name + (" - %s" % detail if detail and not cond else ""))
    if not cond:
        _failures.append(name)


def wait_for(pred, secs, step=0.2):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def main():
    tmux = shutil.which("tmux")
    if not tmux:
        print("NO VERDICT: tmux is not on PATH")
        return 3
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="cl.", dir="/tmp"))
    sock = os.path.join(tmp, "s")
    env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
    env.update(LC_ALL=UTF8, LANG=UTF8)
    pane_py = os.path.join(tmp, "pane.py")
    with open(pane_py, "w", encoding="utf-8") as f:
        f.write(PANE)

    def tm(*args):
        return subprocess.run([tmux, "-u", "-S", sock, *args], env=env, capture_output=True,
                              text=True, timeout=30)

    cases = {"deliver": "plain", "busy": "plain", "newline": "newline-first"}
    files = {}
    try:
        for name, mode in cases.items():
            out, flag = os.path.join(tmp, name + ".out"), os.path.join(tmp, name + ".busy")
            if name == "busy":
                open(flag, "w").close()
            r = tm("new-session", "-d", "-s", name, "-x", "200", "-y", "30",
                   "%s %s %s %s %s" % (sys.executable, pane_py, out, flag, mode))
            files[name] = (out, flag, os.path.join(tmp, name + ".log"))
            if r.returncode:
                print("NO VERDICT: tmux new-session failed: %s" % r.stderr.strip())
                return 3
        drawn = wait_for(lambda: all("❯" in tm("capture-pane", "-p", "-t", n + ":0").stdout
                                     for n in cases), 10)
        if not drawn:
            print("NO VERDICT: a pane never drew its prompt box")
            return 3
        print("[PASS] control: every pane draws its prompt box")

        for name in cases:
            out, flag, log = files[name]
            p = subprocess.run([sys.executable, COMPACT, "--socket", sock, "--target", name + ":0",
                                "--message", "ping", "--delay", "0", "--wake-message", "go",
                                "--wake-delay", "2", "--ready-timeout", "30", "--log", log],
                               env=env, capture_output=True, text=True, timeout=30)
            if p.returncode != 0:
                check("%s: compact.py spawns its sender" % name, False, p.stderr.strip())
        busy_cleared = time.time() + 4.0
        time.sleep(4.0)
        os.remove(files["busy"][1])

        def finished(name):
            lines = read(files[name][2])
            return bool(lines) and (lines[-1].endswith(" OK") or " FAILED " in lines[-1])

        wait_for(lambda: all(finished(n) for n in cases), 60)

        def submits(name):
            return [ln.split(" SUBMIT ", 1)[1] for ln in read(files[name][0]) if " SUBMIT " in ln]

        def outcome(name):
            lines = read(files[name][2])
            return lines[-1] if lines else "(no log)"

        check("deliver: both sends are submitted, the message first, and the log ends OK",
              submits("deliver") == ["'ping'", "'go'"] and outcome("deliver").endswith(" OK"),
              "submits %r, log %r" % (submits("deliver"), read(files["deliver"][2])))
        first = [float(ln.split()[0]) for ln in read(files["busy"][0]) if " BYTES " in ln]
        check("busy: no byte reaches the pane while it shows `esc to interrupt`",
              bool(first) and first[0] >= busy_cleared - 0.5
              and not any(" BYTES busy" in ln for ln in read(files["busy"][0])),
              "first byte at %r, busy until %.1f" % (first[:1], busy_cleared))
        check("busy: once idle, both sends are submitted and the log ends OK",
              submits("busy") == ["'ping'", "'go'"] and outcome("busy").endswith(" OK"),
              "submits %r, log %r" % (submits("busy"), read(files["busy"][2])))
        check("newline: the Enter that became a newline is taken back and the message is "
              "submitted exactly as typed, then the wake line",
              submits("newline") == ["'ping'", "'go'"] and outcome("newline").endswith(" OK"),
              "submits %r, log %r" % (submits("newline"), read(files["newline"][2])))
    finally:
        tm("kill-server")
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if _failures:
        print("FAILED: %d case(s): %s" % (len(_failures), ", ".join(_failures)))
        return 1
    print("ALL CASES PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
