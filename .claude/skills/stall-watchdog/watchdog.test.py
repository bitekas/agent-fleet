#!/usr/bin/env python3
"""Offline regression guard for the stall watchdog.

Pure and offline - no tmux, no session, no keystrokes sent. Drives `decide()`,
`looks_like_prompt()` and `pane_digest()` directly, which is the whole reason the
decision logic takes `now` as an argument instead of reading the clock.

The cases that matter are the ones where a wrong answer sends Escape into real
work. Those are marked TEETH.

Run: python3 <skill dir>/watchdog.test.py   (nonzero on failure)

Hermetic: it forces the example config before importing watchdog.py, so it needs no
install, no config of its own and no tmux server, and gives the same verdict on
every machine. Section 7, the opencode backend, serves a stub of the opencode API on
a loopback port it binds itself; it never starts or reaches a real opencode.
"""
import importlib.util
import json as _json
import math as _math
import os
import re as _re
import sys

# ⚠️ The check NAMES carry the chooser glyph and the status-bar arrows, because the
# patterns they are about do. On a console Python has resolved to ascii - any launcher
# with LC_ALL=C and locale coercion disabled - printing a verdict then raises
# UnicodeEncodeError and the run dies with no summary, which is the "never actually
# ran" state wearing a failure's clothes. Force the stream rather than sanitise the
# names: normalising the glyphs out would take the patterns with them.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, OSError, ValueError):
        pass

_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "watchdog.py")
_EXAMPLE_CONFIG = os.path.join(os.path.dirname(_SCRIPT), "config.example.json")

# Resolve the module against the EXAMPLE config, unconditionally, and drop the env
# override before the import. watchdog.py reads its config at IMPORT time, so an
# ambient STALL_WATCHDOG_CONFIG would point this suite at whichever live install
# happened to run it - the suite would then pass or fail depending on whose session
# invoked it, and section 5 below would be asserting the absence of an approve key in
# a file nobody reviewed. Forcing it here is what keeps the guard offline, hermetic
# and identical on every machine, and it is why no config.json ships beside
# watchdog.py: there is no per-install file for the tests to depend on.
#
# ⚠️ The example config is therefore UNDER TEST, not merely present. Section 5's
# checks - no approve key, the {duration} placeholder, poll_secs against stall_secs -
# read whatever this variable names. A real deployment's config gets those same
# checks by exporting STALL_WATCHDOG_CONFIG and re-running... which this line
# deliberately prevents, because a suite whose verdict depends on the machine it
# ran on is not a regression guard. To audit a live config, run
# `python3 watchdog.py doctor` against it instead.
os.environ.pop("STALL_WATCHDOG_CONFIG", None)
os.environ["STALL_WATCHDOG_CONFIG"] = _EXAMPLE_CONFIG

_spec = importlib.util.spec_from_file_location("stall_watchdog", _SCRIPT)
w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w)

_failures = []

# The SAME file the module loaded, never a hardcoded config.json: the two must not be
# able to diverge, or the checks that read this would vouch for a file the module never
# read. Hoisted here because section 2c needs the DEPLOYED cadence and section 5 needs
# the raw text; one read, one source.
with open(w.CONFIG_FILE, encoding="utf-8") as _fh:
    _CFG_RAW = _json.load(_fh)


def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))
    if not cond:
        _failures.append(name)


HOUR = 3600.0

IDLE_PANE = """\
  ⎿  Tip: Use /btw to ask a quick side question without interrupting Claude's work
─────────────────────────────────────────────────────────── <agent>-slack ──
❯
────────────────────────────────────────────────────────────────────────────────
  ⏵⏵ bypass permissions on · 3 monitors · esc to interrupt · ← for agents
"""

WORKING_PANE = """\
● Reading the deals folder…
  ⎿  Found 32 directories
✻ Thinking… (14s · 2.1k tokens · esc to interrupt)
"""

PROMPT_PANE = """\
● Bash(rm -f /tmp/skillscan/*.txt)
  Deleting files in /tmp by wildcard is too dangerous, do you want to continue?

❯ 1. Yes
  2. No, and tell Claude what to do differently (esc)
"""

# ---------------------------------------------------------------------------
# 1. Prompt signature
# ---------------------------------------------------------------------------
check("a real confirmation prompt is recognised", w.looks_like_prompt(PROMPT_PANE))

# TEETH - the two panes below are the ones that must NEVER match. A false positive
# here fires Escape into a live session.
check("TEETH: an idle session is NOT a prompt", not w.looks_like_prompt(IDLE_PANE))
check("TEETH: a working session is NOT a prompt", not w.looks_like_prompt(WORKING_PANE))
check("TEETH: prose mentioning 'yes' or 'no' is not a prompt",
      not w.looks_like_prompt("I asked whether to proceed and the answer was no.\n"
                              "1. Some numbered list item about something else\n"))

# ---------------------------------------------------------------------------
# 2. Digest ignores the volatile footer
# ---------------------------------------------------------------------------
# TEETH - the footer carries a live token count and spinner. If those reach the
# hash, the digest changes every poll, `since` resets every poll, the stall timer
# never expires and the watchdog silently never fires. That failure looks exactly
# like a watchdog that is working.
a = WORKING_PANE.replace("14s · 2.1k tokens", "15s · 2.3k tokens")
check("TEETH: spinner/token churn does not change the digest",
      w.pane_digest(WORKING_PANE) == w.pane_digest(a),
      f"{w.pane_digest(WORKING_PANE)} vs {w.pane_digest(a)}")
check("real content change DOES change the digest",
      w.pane_digest(PROMPT_PANE) != w.pane_digest(IDLE_PANE))

# ---------------------------------------------------------------------------
# 1b. The idle-footer exclusion - the agent must not detect ITSELF
# ---------------------------------------------------------------------------
# ⚠️ The pane being read also displays the agent's own commands and output. This
# repo's own config and tests contain chooser text, so without a structural
# exclusion the watchdog matches an idle session that merely PRINTED a dialog -
# measured. The discriminator: a modal dialog replaces the input
# box and status bar; idle or working, those are always present.
IDLE_FOOT = ("\n────────\n❯ \n────────\n"
             "  ⏵⏵ bypass permissions on · 3 monitors · esc to interrupt · ← for agents · ↓ to manage")

check("option names other than Yes/No are still detected (Compact)",
      w.looks_like_prompt("Conversation is long.\n\n❯ 1. Compact now\n  2. Keep going\n"
                          "\n Esc to cancel · Tab to amend"))
check("option names other than Yes/No are still detected (Login)",
      w.looks_like_prompt("Session expired.\n\n❯ 1. Login\n  2. Cancel\n"
                          "\n Esc to cancel · Tab to amend"))
check("the cursor is found on any option, not just the first",
      w.looks_like_prompt("Pick\n\n  1. A\n❯ 2. B\n  3. C\n\n Esc to cancel · Tab to amend"))

check("TEETH: an idle agent that PRINTED a dialog is not a prompt",
      not w.looks_like_prompt("I found this prompt:\n❯ 1. Yes\n  2. No\n" + IDLE_FOOT))
check("TEETH: an idle agent grepping its own patterns is not a prompt",
      not w.looks_like_prompt("prompt_patterns: ^\\s*❯\\s*\\d+\\.\n" + IDLE_FOOT))
check("TEETH: a working session showing the status bar is not a prompt",
      not w.looks_like_prompt("● Running 1 shell command…\n" + IDLE_FOOT))
# The bare '❯' is the session's own input prompt - requiring a digit and a dot is
# the only thing separating a chooser from the resting state.
check("TEETH: the bare input prompt is not a chooser", not w.looks_like_prompt("❯ \n"))

# ---------------------------------------------------------------------------
# 1c. Is the exclusion ARMED, or merely not needed?
# ---------------------------------------------------------------------------
# ⚠️ "not a prompt" HAS TWO CAUSES AND ONLY ONE IS PROTECTION. looks_like_prompt()
# is False when the structural exclusion fires AND when no prompt pattern happened
# to match - and the second state is unprotected: a chooser the agent PRINTS would
# be read as a real one. A boolean cannot tell those apart, which is why
# idle_exclusion_hits() reports the exclusion separately and why --probe prints it.
#
# An agent-list panel rendered below the status bar puts the idle footer SEVEN
# lines from the bottom, one outside a six-line window. Such a session reads as
# "prompt match False" while the exclusion is inert.
_PANEL = "\n  ● main\n" + "".join(
    f"  ◯ worker{i}  doing something   {i}m\n" for i in range(7))

check("the exclusion is ARMED on a plain idle pane",
      w.idle_exclusion_hits("x" + IDLE_FOOT) != [])
check("TEETH: a panel rendered BELOW the footer pushes the exclusion out of the window",
      w.idle_exclusion_hits("x" + IDLE_FOOT + _PANEL, 6) == [],
      "if this passes trivially the regression it models cannot be detected")
check("TEETH: and widening the window re-arms it",
      w.idle_exclusion_hits("x" + IDLE_FOOT + _PANEL, 24) != [])
# A real dialog must NOT be excluded at any window width, or widening it would buy
# safety by making the watchdog blind - the failure that looks like working.
def _fixture(name):
    """Read a captured pane, recording its ABSENCE as a named failure.

    ⚠️ A missing fixture must red a check that SAYS a fixture is missing. Reading
    one inline raises FileNotFoundError from whichever check happens to touch it
    first, which points the reader at an unrelated section - measured while adding
    section 2c: deleting the permission captures produced a traceback from the
    width check below, about fixtures that section does not own. A traceback is at
    least loud; the failure mode it models is the quiet one, where a harness that
    can only say pass/fail reports "the suite errored" and nobody learns which
    evidence went missing. Deleting this helper reinstates that.

    ⚠️ MEMOISED, and that is not an optimisation. Without it one missing file emits
    an identical failure once per read - five times over for a fixture the width
    sweep below touches at four widths - and pushes five copies of one name into
    the failure list, so `FAILED: 14 check(s)` describes three real problems. A
    count that overstates is the same class of lie as one that understates.
    """
    if name in _FIXTURE_CACHE:
        return _FIXTURE_CACHE[name]
    path = os.path.join(os.path.dirname(_SCRIPT), "fixtures", name)
    try:
        text = open(path, encoding="utf-8").read()
    except FileNotFoundError:
        check(f"fixture {name} is present", False,
              "regenerate from a real tmux capture-pane during a live prompt, never by hand")
        text = ""
    _FIXTURE_CACHE[name] = text
    return text


_FIXTURE_CACHE = {}

_ALL_PROMPT_FIXTURES = ("real-prompt-a.txt", "real-prompt-b.txt", "resume-prompt.txt",
                        "real-prompt-permission-a.txt", "real-prompt-permission-b.txt")

# ⚠️ THIS CHECK IS THE WIDTH SWEEP'S GUARD AND MUST STAY ABOVE IT. The sweep below
# asserts an ABSENCE - no idle signature at any window width - and an absence is
# satisfied for free by an empty string, so a deleted or emptied fixture makes it
# pass twenty times over while measuring nothing. Only a check that asserts the
# fixtures are PRESENT and still read as prompts can tell "swept and found clean"
# from "there was nothing to sweep". Same shape as the two guard pairs in section
# 2c: an absence assertion is never left to stand on its own here.
check("every prompt fixture is present and still reads as a prompt",
      all(w.looks_like_prompt(_fixture(f)) for f in _ALL_PROMPT_FIXTURES),
      f"not recognised: {[f for f in _ALL_PROMPT_FIXTURES if not w.looks_like_prompt(_fixture(f))]}")

check("TEETH: a real captured prompt has no idle signature at ANY window width",
      all(w.idle_exclusion_hits(_fixture(f), n) == []
          for f in _ALL_PROMPT_FIXTURES
          for n in (6, 12, 24, 10**6)))


def _glyph_only_difference(a: str, b: str) -> bool:
    """True when two captures differ ONLY by an animating glyph appearing/vanishing.

    ⚠️ THIS IS WHAT "THE FIXTURES BLINK" ACTUALLY MEANS, AND CHECKING `a != b`
    INSTEAD DOES NOT MEAN IT. Measured: regenerate one of a pair with three
    trailing spaces added to any line and the suite stays fully green - the files
    differ, the digests still match because pane_digest collapses whitespace, and
    the section-6 mechanism the pair exists to reproduce is gone with nothing
    saying so. Substituting the glyph class WITHOUT collapsing whitespace is the
    discriminator: it leaves a whitespace-only edit visible while making a genuine
    blink invisible.

    Delete this and both blinking pairs decay into "two files that happen to
    differ", which is the exact state technical/watchdog.md section 6 says a
    fixture must never be in.
    """
    sub = w._ANIM_GLYPHS.sub
    return a != b and sub(" ", a) == sub(" ", b)

# ---------------------------------------------------------------------------
# 2b. REAL CAPTURES - the synthetic fixtures above were not enough
# ---------------------------------------------------------------------------
# ⚠️ These two files are consecutive `tmux capture-pane` samples taken 10s apart
# while a genuine confirmation prompt was on screen. They exist because the
# synthetic fixtures PASSED while the watchdog was broken: the real pane shows
# "● Running 1 shell command…" and the leading ● blinks, so the same line
# alternates between "● Running…" and "  Running…". That alternation reset the
# stall timer on every poll and the watchdog could never have fired - with green
# tests and a healthy systemd status the whole time.
#
# Never replace these with hand-written panes. A fixture that does not blink
# cannot catch a bug whose entire mechanism is blinking.
_here = os.path.dirname(os.path.abspath(__file__))
REAL_A = _fixture("real-prompt-a.txt")
REAL_B = _fixture("real-prompt-b.txt")

check("real captured prompt is recognised", w.looks_like_prompt(REAL_A))
check("TEETH: two real samples 10s apart hash IDENTICALLY",
      w.pane_digest(REAL_A) == w.pane_digest(REAL_B),
      f"{w.pane_digest(REAL_A)} vs {w.pane_digest(REAL_B)}")
# ⚠️ GUARD FOR THE CHECK ABOVE, and it was missing for as long as that check
# existed: two copies of ONE file hash identically, so `cp real-prompt-a.txt
# real-prompt-b.txt` left the whole suite green with the blink deleted - measured.
# The digest check only means something while the pair genuinely blinks.
check("TEETH: the two rm-guard samples differ ONLY by an animating glyph",
      _glyph_only_difference(REAL_A, REAL_B),
      "identical files, or a difference that is not a blink, make the digest check above vacuous")
# The exact wording of the guard that started all this.
check("the real guard's wording is captured in the fixture",
      "possibly-empty variable path" in REAL_A)
# Walk the state machine on the real pair, alternating them the way the
# blink alternates. This is the end-to-end proof the timer accumulates.
st, act = {}, "wait"
for i in range(12):
    pane = REAL_A if i % 2 == 0 else REAL_B
    act, st = w.decide(st, w.pane_digest(pane), w.looks_like_prompt(pane), i * 20.0, 120.0)
    if act == "deny":
        break
check("TEETH: alternating real samples still reach a deny", act == "deny",
      f"gave up after 12 polls with action={act}")


# ---------------------------------------------------------------------------
# 2c. REAL CAPTURE - an ordinary Bash PERMISSION prompt
# ---------------------------------------------------------------------------
# ⚠️ WHY A SECOND PAIR OF REAL CAPTURES, WHEN 2b ALREADY HAS ONE. The 2b pair is
# the `rm` guard (technical/watchdog.md section 5), a dialog the watchdog meets but
# was not built for. These two are the class it IS built for: an ordinary Bash
# permission confirmation, raised deliberately and reproducibly (section 7 there),
# on a throwaway session started WITHOUT --dangerously-skip-permissions.
#
# They are consecutive `tmux capture-pane` samples 10s apart during an end-to-end
# fire (measured 2026-09-04, Claude Code 2.1.260). They differ in
# exactly one line - the leading ● of "● Creating empty probe file" blinks - which
# is the section-6 mechanism reproduced independently of the 2b pair. DO NOT
# "tidy" that difference away: a fixture pair that does not blink cannot catch a
# bug whose entire mechanism is blinking, and the digest checks below would then
# pass without measuring anything.
#
# ⚠️ Delete these and the suite keeps a green permission-prompt story with nothing
# behind it: the remaining fixtures are all the unreproducible rm guard.
_PERM_A = _fixture("real-prompt-permission-a.txt")
_PERM_B = _fixture("real-prompt-permission-b.txt")

check("both permission samples are recognised as prompts",
      w.looks_like_prompt(_PERM_A) and w.looks_like_prompt(_PERM_B),
      f"a={w.looks_like_prompt(_PERM_A)} b={w.looks_like_prompt(_PERM_B)}")

# Each pattern individually, not just the OR of them: a pattern that silently
# stopped matching this dialog class would otherwise hide behind the other two.
#
# ⚠️ THIS IS DELIBERATELY *TWO* CHECKS, AND THE SECOND ONE IS WHY. A loop that
# generates one check per CONFIGURED pattern cannot see a pattern that was
# DELETED: removing it removes its check too, and the suite stays green having
# quietly stopped measuring that pattern. Measured: a control that deletes the
# selection-cursor pattern reds two unrelated checks and none of the per-pattern
# ones. So the configured set is checked for coverage, and the three
# structural elements are ALSO asserted against the fixture with regexes written
# HERE, which no config edit can delete. Collapse these two into one and the
# deleted-pattern hole reopens.
check("every configured prompt pattern hits the permission capture",
      all(_p.search(_PERM_A) for _p in w.PROMPT_PATTERNS),
      f"misses: {[_p.pattern for _p in w.PROMPT_PATTERNS if not _p.search(_PERM_A)]}")

_STRUCTURAL = {
    "selection cursor (glyph, digit, dot)": r"^\s*❯\s*\d+\.",
    "the confirmation question": r"Do you want to (proceed|continue)",
    "the dialog footer": r"Esc to cancel · Tab to amend",
}
for _what, _rx in _STRUCTURAL.items():
    check(f"the permission capture carries {_what}", bool(_re.search(_rx, _PERM_A, _re.M)),
          "the config is free to change; the CAPTURE showing this element is the fact "
          "the patterns are calibrated against")
def _covered(structural_rx: str) -> bool:
    """Does some CONFIGURED pattern match the element this structural regex names?

    ⚠️ COVERAGE, NOT STRING EQUALITY, AND THE DIFFERENCE IS THE WHOLE POINT.
    Comparing `_p.pattern == structural_rx` reds on any edit to a pattern, including
    a strictly WIDER one that still covers the element - so it would fire on the
    very change technical/watchdog.md section 12 records as a decision still to make
    (widening the cursor pattern to reach unnumbered choosers), and its failure text
    would name neither that change nor this dictionary. A tripwire on your own next
    step, with no defusing
    instruction, is worse than no tripwire. Matching against the element's own text
    keeps the check about coverage, which is what its name claims.
    """
    m = _re.search(structural_rx, _PERM_A, _re.M)
    return bool(m) and any(_p.search(m.group(0)) for _p in w.PROMPT_PATTERNS)


check("the configured patterns still cover every structural element",
      all(_covered(_rx) for _rx in _STRUCTURAL.values()),
      f"uncovered = {[k for k, v in _STRUCTURAL.items() if not _covered(v)]}; "
      f"configured = {[_p.pattern for _p in w.PROMPT_PATTERNS]}")

check("TEETH: the permission prompt's blink does not change the digest",
      w.pane_digest(_PERM_A) == w.pane_digest(_PERM_B),
      f"{w.pane_digest(_PERM_A)} vs {w.pane_digest(_PERM_B)}")

# ⚠️ GUARD FOR THE CHECK ABOVE, and byte-inequality is NOT strong enough to be it.
# The property that matters is that the pair BLINKS; two files that merely differ
# satisfy `!=` while carrying no blink at all, and pane_digest then matches them
# for the wrong reason. Measured: adding trailing whitespace to one line of B keeps
# `!=` true, keeps the digests equal, and leaves the suite fully green with the
# section-6 mechanism deleted.
check("TEETH: the two permission samples differ ONLY by an animating glyph",
      _glyph_only_difference(_PERM_A, _PERM_B),
      "identical fixtures, or a difference that is not a blink, make the digest "
      "check above vacuous")

# ⚠️ THIS DIALOG OFFERS THREE WAYS TO SAY YES, one of which switches the whole
# session to auto mode permanently. The watchdog answers it by sending Escape,
# never by index, and it must never acquire a taught handler: a `known_prompts`
# entry matching this pane would be an approve path for a permission prompt, which
# section 2 of technical/watchdog.md forbids outright. The fixture is the guard -
# it carries that "Yes, and switch to auto mode" line verbatim, so an entry written
# to match it reds this check.
check("the capture really does offer an approve-and-widen option",
      "switch to auto mode" in _PERM_A,
      "without this line the check below cannot detect the entry it exists to forbid")
check("TEETH: a permission prompt matches NO taught handler - it is still refused",
      w.match_known_prompt(_PERM_A) is None and w.match_known_prompt(_PERM_B) is None,
      "a taught answer for a permission prompt is an approve path; there must never be one")

# The state machine over the real blink, at the cadence THIS CONFIG declares - not
# the 20s walk of section 2b, and ⚠️ not a literal. Writing 30 and 120 here made the
# check pass unchanged at poll_secs 60 / stall_secs 600 while its own name still
# said "after 120s" - measured. A cadence check that cannot see the cadence change
# is the check reporting on itself. Section 5's four-samples ratio does not catch it
# either: 600/60 is 10.
_POLL = float(_CFG_RAW["stall"]["poll_secs"])
_STALL = float(_CFG_RAW["stall"]["stall_secs"])
_EXPECTED_POLL = _math.ceil(_STALL / _POLL)

_st, _act, _fired_on = {}, "wait", None
for _i in range(2 * _EXPECTED_POLL + 4):
    _pane = _PERM_A if _i % 2 == 0 else _PERM_B
    _act, _st = w.decide(_st, w.pane_digest(_pane), w.looks_like_prompt(_pane),
                         _i * _POLL, _STALL)
    if _act == "deny":
        _fired_on = _i
        break
check(f"TEETH: alternating permission samples reach a deny at {_POLL:.0f}s polling",
      _act == "deny", f"gave up with action={_act}")
# ⚠️ The detail is built apart from the f-string: formatting a None with :.0f
# raises, so a walk that never fired killed the suite HERE with a traceback - no
# check after this one ran and no summary printed - exactly when this check had
# something to report.
_fired_at = "never" if _fired_on is None else f"t={_fired_on * _POLL:.0f}s"
check(f"the deny lands at t={_STALL:.0f}s - the first poll not short of stall_secs",
      _fired_on == _EXPECTED_POLL,
      f"fired {_fired_at} (poll index {_fired_on}), expected index {_EXPECTED_POLL} "
      f"from stall {_STALL:.0f}s / poll {_POLL:.0f}s")

# ---------------------------------------------------------------------------
# 2d. KNOWN GAP - a start-up dialog the patterns do NOT reach
# ---------------------------------------------------------------------------
# ⚠️ THIS SECTION PINS A GAP, NOT A DESIRED BEHAVIOUR, AND THAT DISTINCTION IS THE
# ONLY REASON IT IS SAFE TO HAVE HERE. `fixtures/real-prompt-trust.txt` is a real
# capture of Claude Code's trust-this-folder dialog: a genuinely blocking, modal,
# unattended-fatal prompt that NONE of the three prompt patterns match, because its
# options carry no number and its footer reads "Enter to confirm · Esc to cancel"
# rather than "Esc to cancel · Tab to amend". An unattended session started in a
# folder it has not trusted therefore blocks forever with the watchdog watching it.
# The Claude-in-Chrome start-up dialog has the same shape.
#
# ⚠️ WHEN THIS CHECK GOES RED, THE FIX IS TO RETIRE THE GAP, NOT TO RESTORE THE MISS.
# Red here means someone widened a prompt pattern to reach unnumbered choosers - the
# change technical/watchdog.md section 12 records as a decision still to make. The
# correct response is to delete this section AND the corresponding gap entry in
# technical/watchdog.md section 12 in the SAME commit. It
# is deliberately arranged so that closing the gap cannot be done quietly: a
# documented gap with no test rots into folklore, and a test with no documented gap
# reads as a design decision nobody would dare reverse.
#
# The two checks below the pin are what stop it being vacuous: without them any
# degraded or truncated file passes "is not detected" for free.
_TRUST = _fixture("real-prompt-trust.txt")

check("the trust-dialog capture really is a blocking chooser",
      "Quick safety check" in _TRUST and "Enter to confirm" in _TRUST,
      "without this the pin below passes on any file that is not a prompt")
check("the trust dialog has no NUMBERED option - that is why the cursor pattern misses",
      _re.search(r"^\s*❯\s*\S", _TRUST, _re.M) is not None
      and _re.search(r"^\s*❯\s*\d+\.", _TRUST, _re.M) is None,
      "it must carry a cursor but no digit-and-dot, or it is not the case being pinned")
check("KNOWN GAP: the trust-folder start-up dialog is NOT detected as a prompt",
      not w.looks_like_prompt(_TRUST),
      "RED HERE IS PROGRESS: a pattern now reaches unnumbered choosers. Retire this "
      "section and the matching gap entry in technical/watchdog.md section 12 "
      "together, in one commit.")

# ---------------------------------------------------------------------------
# 3. decide() - the state machine
# ---------------------------------------------------------------------------
d = w.pane_digest(PROMPT_PANE)

act, st = w.decide({}, d, True, 1000.0, HOUR)
check("first sight of a prompt waits (starts the clock)", act == "wait" and st["since"] == 1000.0)

act, st = w.decide(st, d, True, 1000.0 + HOUR - 1, HOUR)
check("one second short of the timeout still waits", act == "wait")

act, st = w.decide(st, d, True, 1000.0 + HOUR + 1, HOUR)
check("past the timeout it denies", act == "deny")
check("denying sets the fired latch", st["fired"] is True)

# TEETH - without the latch the watchdog escapes the same prompt every 30s forever.
act2, st2 = w.decide(st, d, True, 1000.0 + HOUR + 500, HOUR)
check("TEETH: it does not fire twice on one stall", act2 == "wait")

# A changed pane rearms it.
act3, st3 = w.decide(st2, "different-digest", True, 1000.0 + HOUR + 600, HOUR)
check("a changed pane rearms the latch", act3 == "wait" and st3["fired"] is False)

# TEETH - the single most dangerous case: a session sitting idle for days. Unchanged
# forever, but never a prompt, so it must never be touched.
idle = w.pane_digest(IDLE_PANE)
act, st = w.decide({}, idle, False, 0.0, HOUR)
for t in (HOUR, HOUR * 10, HOUR * 100):
    act, st = w.decide(st, idle, False, t, HOUR)
check("TEETH: an idle session is never denied, however long it idles", act == "wait",
      f"action={act}")

# TEETH - long-running work whose pane genuinely does not change must also be safe,
# because it is not a prompt.
work = w.pane_digest(WORKING_PANE)
act, st = w.decide({}, work, False, 0.0, HOUR)
act, st = w.decide(st, work, False, HOUR * 3, HOUR)
check("TEETH: a long unchanged non-prompt is never denied", act == "wait")

# ---------------------------------------------------------------------------
# 3b. The clock times the PROMPT, not the pane - driven through evaluate_once()
# ---------------------------------------------------------------------------
# ⚠️ THESE DRIVE THE REAL COMPOSITION, NOT decide() ALONE, AND THAT IS THE POINT.
# What the clock times is chosen in evaluate_once(), where the captured pane is
# turned into the digest decide() is fed. A check that computes that digest itself
# and hands it to decide() tests a composition the daemon does not run, and stays
# green whichever digest the daemon really uses. So tmux and every keystroke are
# stubbed out and nothing else is: one pane per poll goes in, the polls at which
# the watchdog would have answered come out.
#
# The failure these exist for: a prompt sits unanswered while the session keeps
# writing lines ABOVE it - for example a parent whose other subagents keep working
# while one of them waits on a dialog. A digest of the whole pane changes on every poll,
# the clock restarts on every poll, and the prompt is never answered.
#
# The panes are the real permission and rm-guard captures, cut at the rule their
# dialog is drawn under: the dialog is kept byte for byte, and only the transcript
# above it, or the dialog's own lines, are changed between polls.
_HELD = ("capture_pane", "answer_no_and_notify", "answer_keys_and_notify", "emit", "log")
_WALKED = []   # every walk below, for the never-sooner check at the end of this section


def _walk(panes, poll=_POLL):
    """The polls at which the real evaluate_once() answers, one pane per poll."""
    return _walk_state(panes, poll)[0]


def _walk_state(panes, poll=_POLL):
    """(the polls answered at, the cursor after the last poll).

    ⚠️ The module's own functions are restored in `finally`: every section below
    this one calls them, and a stub left behind would silently test the stub.
    """
    _WALKED.append((list(panes), poll))
    real = {n: getattr(w, n) for n in _HELD}
    answered, state = [], {}
    try:
        for i, pane in enumerate(panes):
            w.capture_pane = lambda pane=pane: pane
            w.answer_no_and_notify = lambda notice, i=i: answered.append(i)
            w.answer_keys_and_notify = lambda keys, notice, i=i: answered.append(i)
            w.emit = w.log = lambda *a: None
            state = w.evaluate_once(state, i * poll)
            # The daemon round-trips its cursor through a JSON file every poll; a
            # state that would not survive that is a state the daemon never has.
            state = _json.loads(_json.dumps(state))
    finally:
        for n, f in real.items():
            setattr(w, n, f)
    return answered, state


def _cut(capture):
    """(transcript lines, dialog lines): the capture split at the rule its dialog is drawn under."""
    lines = capture.split("\n")
    rules = [k for k, ln in enumerate(lines) if _re.fullmatch(r"─+\s*", ln)]
    return (lines[:rules[0]], lines[rules[0]:]) if len(rules) == 1 else (lines, [])


def _scrolled(capture, i, n=3):
    """The capture with `n` new transcript lines written above its dialog at poll i,
    the oldest scrolled off the top, as a fixed-height pane does."""
    transcript, dialog = _cut(capture)
    new = [f"  ⎿  parent session output line {i * n + k}" for k in range(n)]
    return "\n".join((transcript + new)[n:] + dialog)


def _in_dialog(capture, edit):
    """The capture with its dialog's lines passed through `edit`, the transcript kept."""
    transcript, dialog = _cut(capture)
    return "\n".join(transcript + edit(dialog))


def _line_of(dialog, text):
    """The first dialog line containing `text`, else the end of the dialog. Never
    raises: a fixture that lost its structure must reach the shape check below and
    read NO VERDICT, not kill the suite with a traceback before any summary."""
    return next((k for k, ln in enumerate(dialog) if text in ln), len(dialog))


def _typed(text):
    """A line typed into the dialog, just above its footer."""
    def edit(dialog):
        foot = _line_of(dialog, "Esc to cancel")
        return dialog[:foot] + [f" amend: {text}"] + dialog[foot:]
    return edit


def _cursor_on(option):
    """The dialog with its selection cursor moved to `option`."""
    def edit(dialog):
        return [_re.sub(r"^ (❯| ) (\d+)\.",
                        lambda m: f" {'❯' if int(m.group(2)) == option else ' '} {m.group(2)}.", ln)
                for ln in dialog]
    return edit


def _redrawn(dialog):
    """The dialog asking about a DIFFERENT command: only the lines above its question
    change, so the question, the options and the footer read exactly as before."""
    ask = _line_of(dialog, "Do you want to")
    return [ln.replace("wdtest", "wdother") for ln in dialog[:ask]] + dialog[ask:]


def _inner_rule(dialog):
    """The dialog with a second full-width rule drawn inside it, between the command
    and the question. No real capture has one; this pins what happens if one does."""
    ask = _line_of(dialog, "Do you want to")
    return dialog[:ask] + dialog[:1] + dialog[ask:]


def _person_answered_then_raised_again(capture, i, at):
    """A PERSON answered the dialog after poll at-1, and the SAME dialog was raised
    again before poll at - a retried command, or the next of several identical
    queued asks. Nothing the watchdog did marks the boundary: only the transcript
    above, which now records the first one's outcome."""
    if i < at:
        return capture
    transcript, dialog = _cut(capture)
    return "\n".join(transcript[2:] + ["● Bash(the same command)", "  ⎿  (its output)"] + dialog)


def _ruled_below(dialog):
    """The dialog with no rule of its own, and a full-width rule drawn BELOW its
    options instead - as an input box under a dialog drawn without a top rule would."""
    foot = _line_of(dialog, "Esc to cancel")
    return dialog[1:foot] + dialog[:1] + dialog[foot:]


def _answered_then_raised_again(capture, i, answered_at):
    """After the watchdog's answer, the SAME dialog raised again - a retried command,
    or the next of several identical queued asks - under a transcript that now
    records the refusal."""
    if i <= answered_at:
        return capture
    transcript, dialog = _cut(capture)
    return "\n".join(transcript[2:] + ["❯ WATCHDOG: you entered a stall", "● Retrying"] + dialog)


_PAIRS = {"permission prompt": (_PERM_A, _PERM_B), "rm-guard prompt": (REAL_A, REAL_B)}
# The poll a prompt is first answered at while the pane above it keeps moving: the
# prompt must then sit unchanged for TWICE stall_secs (evaluate_once() says why).
_MOVING = _math.ceil(2 * _STALL / _POLL)
_N = _EXPECTED_POLL + 2 * _MOVING + 3   # polls per walk: room for three denies with the pane moving
_STOP = _EXPECTED_POLL + 2         # the poll at which an interaction stops, past one full window
# The polls a person's answer can fall before, while the first dialog is still
# inside its own stall_secs: the identical dialog raised after it is a NEW prompt
# that somebody is plainly there for, and it is owed a full stall_secs of its own.
_PERSON_AT = [at for at in range(1, _EXPECTED_POLL + 1) if at * _POLL <= _STALL]

# NO VERDICT unless the panes are what the checks below say they are: every pane a
# prompt, the dialog cut out of a real capture, and the transcript genuinely moving.
_shape = {name: (_cut(a)[1] != [] and _cut(b)[1] != []
                 and all(w.looks_like_prompt(_scrolled(a if i % 2 == 0 else b, i)) for i in range(_N))
                 and _scrolled(a, 0) != _scrolled(a, 2))
          for name, (a, b) in _PAIRS.items()}
check("the 3b panes are real dialogs, each still read as a prompt with its transcript moving",
      all(_shape.values()), f"{_shape}: every check in 3b below is NO VERDICT until this holds")

for _name, (_a, _b) in _PAIRS.items():
    _blink = [_a if i % 2 == 0 else _b for i in range(_N)]
    # CONTROL: the harness can fire at all. Same real captures, nothing moving but
    # the blink. If this does not answer at t=stall_secs, the stubs or the cadence
    # are broken and the reproduction below is no evidence of anything.
    _control = _walk(_blink)
    check(f"CONTROL ({_name}): evaluate_once answers an unchanged prompt first at t={_STALL:.0f}s",
          _control[:1] == [_EXPECTED_POLL], f"answered at polls {_control}")
    _ok = _shape[_name] and _control[:1] == [_EXPECTED_POLL]

    def _teeth(what, cond, detail):
        """One check of this pair, failed as NO VERDICT while the instrument is broken."""
        check(f"TEETH ({_name}): {what}", _ok and cond,
              ("" if _ok else "NO VERDICT - the shape or CONTROL check above failed. ") + detail)

    # The latch, on the same walk: the prompt never changes again, so one answer.
    _teeth("the fired latch answers one unchanged prompt once, however long it stays",
           _control == [_EXPECTED_POLL], f"answered at polls {_control}")

    # THE REPRODUCTION. The dialog is byte for byte unchanged on every poll; only
    # lines above it move. Answered, at twice stall_secs: never is the bug.
    _got = _walk([_scrolled(_a if i % 2 == 0 else _b, i) for i in range(_N)])
    _teeth("lines changing ABOVE an unchanged prompt do not restart the clock",
           _got[:1] == [_MOVING],
           f"answered at polls {_got}, expected the first at {_MOVING} (twice stall_secs, the pane moving)")

    # THE SAFETY HALF. Something typing into the prompt keeps it alive: no answer
    # while the typing goes on, and a full stall_secs after the last keystroke.
    # Red here means the clock stopped seeing the prompt's own text.
    # One more letter per poll, never a space and never from a fixed string: the
    # digest collapses whitespace, so a keystroke adding only a space is no change,
    # and a fixed string runs out at a slower cadence than the shipped one - either
    # would move the last change and red this check with nothing wrong.
    _got = _walk([_in_dialog(_blink[i], _typed("n" * (min(i, _STOP) + 1))) for i in range(_N)])
    _teeth("text typed into the prompt restarts the clock",
           _got[:1] == [_STOP + _EXPECTED_POLL],
           f"answered at polls {_got}, expected the first at {_STOP + _EXPECTED_POLL} "
          f"(typing stopped at poll {_STOP})")

    # A selection moving is interaction too, and the cursor glyph is the only thing
    # that moves. Red here means the cursor is being normalised away as animation.
    _got = _walk([_in_dialog(_blink[i], _cursor_on(1 + min(i, _STOP) % 2)) for i in range(_N)])
    _teeth("a selection moving inside the prompt restarts the clock",
           _got[:1] == [_STOP + _EXPECTED_POLL],
           f"answered at polls {_got}, expected the first at {_STOP + _EXPECTED_POLL} "
          f"(the cursor stopped at poll {_STOP})")

    # The dialog redrawn for a DIFFERENT command, its question and options word for
    # word the same: a new prompt, so a fresh clock. Red here means the clock times
    # only the chooser and has lost the part of the dialog that says what it asks.
    # Redrawn one poll before the first dialog would have been answered, so an
    # inherited clock answers the new one at once, and a fresh one a window later.
    # ⚠️ THE TRANSCRIPT MOVES THROUGHOUT, OR THIS MEASURES THE PANE CLOCK INSTEAD. In
    # a still pane a redraw is one change and then stillness, which the pane clock
    # alone gives a full stall_secs - a region that lost the command would stay
    # green there. With lines moving above, only the region can see the redraw.
    # Scroll the clean capture FIRST, then edit its dialog: _cut() finds no single
    # rule in a capture that already carries a second one, and the "moving" lines
    # would then land below the dialog, inside the region.
    _redraw_at = _MOVING - 1
    _got = _walk([_in_dialog(_scrolled(_blink[i], i), (lambda d: d) if i < _redraw_at else _redrawn)
                  for i in range(_N)])
    _teeth("the dialog redrawn for a different command starts a fresh clock",
           _got[:1] == [_redraw_at + _MOVING],
           f"answered at polls {_got}, expected the first at {_redraw_at + _MOVING} "
          f"(redrawn at poll {_redraw_at}, lines moving above)")
    # The same, with a rule drawn INSIDE the dialog above its question. The region
    # must start at the dialog's own top rule, never the nearest one, or the command
    # falls outside it and the redraw goes unseen.
    _got = _walk([_in_dialog(_scrolled(_blink[i], i),
                             _inner_rule if i < _redraw_at else lambda d: _inner_rule(_redrawn(d)))
                  for i in range(_N)])
    _teeth("a rule drawn inside the dialog does not cut its command out of the clock",
           _got[:1] == [_redraw_at + _MOVING],
           f"answered at polls {_got}, expected the first at {_redraw_at + _MOVING}")
    # A dialog with no rule of its own and a rule BELOW its first prompt line is
    # timed as the whole pane. Red here means the region was cut at that lower
    # rule: the options above it fall out of the clock, and a selection moving
    # through them goes unseen.
    _got = _walk([_in_dialog(_blink[i], lambda d, i=i: _cursor_on(1 + min(i, _STOP) % 2)(_ruled_below(d)))
                  for i in range(_N)])
    _teeth("a rule drawn BELOW the prompt never cuts the prompt out of the clock",
           _got[:1] == [_STOP + _EXPECTED_POLL],
           f"answered at polls {_got}, expected the first at {_STOP + _EXPECTED_POLL} "
          f"(the cursor stopped at poll {_STOP})")

    # ⚠️ THE SAME DIALOG RAISED AGAIN AFTER A PERSON ANSWERED IT. Its text is
    # identical, so the timed digest alone carries the first one's clock over to it,
    # and the new one is answered as early as the poll that first sees it - while
    # somebody is plainly at the terminal. Only the pane tells them apart: one change
    # and then stillness, where the transcript under a stall keeps moving. So the new
    # one is owed a full stall_secs of its own, wherever the answer fell.
    _late = {at: _walk([_person_answered_then_raised_again(_blink[i], i, at) for i in range(_N)])
             for at in _PERSON_AT}
    _teeth("an identical prompt raised after a PERSON answered gets a full stall_secs of its own",
           _PERSON_AT != [] and all(g[:1] and (g[0] - at) * _POLL >= _STALL and g[0] <= at + _EXPECTED_POLL
                                    for at, g in _late.items()),
           f"answered at polls {_late} (keyed by the poll that first saw the new one), "
           f"each expected no sooner than stall_secs after its key")
    # And with the transcript moving the whole time, which is what the doubled
    # window is for: answered, and still never inside stall_secs of the new one.
    _late = {at: _walk([_scrolled(_person_answered_then_raised_again(_blink[i], i, at), i) for i in range(_N)])
             for at in _PERSON_AT}
    _teeth("... and with lines changing above it, a person who answered within stall_secs still "
           "leaves the new one a full stall_secs, and it is answered",
           _PERSON_AT != [] and all(g[:1] and (g[0] - at) * _POLL >= _STALL and g[0] <= _MOVING
                                    for at, g in _late.items()),
           f"answered at polls {_late}, each expected no sooner than stall_secs after its key "
           f"and no later than {_MOVING}")
    # KNOWN GAP, pinned so that closing it is noticed: with lines moving above it, a
    # person who spent longer than stall_secs on the first dialog leaves the identical
    # new one less than stall_secs - none at all if the new one is first seen on the
    # poll the first would have been answered at. No capture tells the two apart.
    _got = _walk([_scrolled(_person_answered_then_raised_again(_blink[i], i, _MOVING), i) for i in range(_N)])
    check(f"KNOWN GAP ({_name}): with lines moving above it, an identical prompt raised after a "
          "person spent over stall_secs on the first can be answered on the poll that first sees it",
          _got[:1] == [_MOVING], f"answered at polls {_got}; the gap reads closed unless the first is {_MOVING}")
    # Lines that STOP moving: whichever window closes first answers the prompt -
    # stall_secs after the pane stilled, or twice stall_secs after the prompt last
    # changed. That can be sooner than the whole-pane clock alone, which would wait
    # stall_secs from the moment the pane stilled whatever the prompt's age.
    _stops = {m: _walk([_scrolled(_blink[i], min(i, m)) for i in range(_N)])
              for m in range(1, _MOVING + 1)}
    _teeth("lines that stop moving: answered when the first of the two windows closes",
           _stops != {} and all(g[:1] == [min(m + _EXPECTED_POLL, _MOVING)] for m, g in _stops.items()),
           f"answered at polls {_stops} (keyed by the last poll the lines moved), "
           f"each expected at min(key + {_EXPECTED_POLL}, {_MOVING})")

    # ⚠️ THE SAME DIALOG RAISED AGAIN AFTER AN ANSWER. Its text is identical, so the
    # timed digest cannot tell it from the one answered - and the latch would then
    # hold it unanswered for ever, which is the hang this watchdog exists to end.
    # What tells them apart is the watchdog's own answer: after it, ANY change of
    # the pane means what is on screen is a new prompt. Expected: answered once at
    # stall_secs, then a full stall_secs after the new one appeared.
    _again = [_answered_then_raised_again(_blink[i], i, _EXPECTED_POLL) for i in range(_N)]
    _got = _walk(_again)
    _teeth("the same dialog raised again after an answer gets a fresh clock, not the latch",
           _got == [_EXPECTED_POLL, 2 * _EXPECTED_POLL + 1], f"answered at polls {_got}")
    # And with the session still writing above the re-raised dialog: the latch is
    # released once, then the new prompt is timed like any other with the pane
    # moving - twice stall_secs from the poll that first saw it.
    _got = _walk([_again[i] if i <= _EXPECTED_POLL + 1 else
                  _scrolled(_again[i], i) for i in range(_N)])
    _teeth("... and it is answered while lines keep changing above it",
           _got[:2] == [_EXPECTED_POLL, _EXPECTED_POLL + 1 + _MOVING], f"answered at polls {_got}")
    # That walk leaves the dialog up after its second answer, as an Escape that did
    # not dismiss it would, with the pane still moving. Each answer restarts the
    # clock, so it is answered again at most once per stall_secs - never per poll.
    # ⚠️ Fewer than two answers is NO VERDICT, never a pass and never this check's
    # failure: there is no spacing to measure, and all() over nothing is True.
    _teeth("a prompt that outlives its answer is never answered on consecutive polls",
           len(_got) >= 2 and all(b - a > _EXPECTED_POLL for a, b in zip(_got, _got[1:])),
           f"answered at polls {_got}" + ("" if len(_got) >= 2 else
                                          " - NO VERDICT: fewer than two answers, nothing to space"))

# A pane that is NOT a prompt behaves exactly as it always has: the clock times the
# whole pane, and nothing is ever answered. The idle pane printing a real dialog is
# the case the structural exclusion exists for - and with lines moving above it.
_printed = [_scrolled(_PERM_A, i) + IDLE_FOOT for i in range(_N)]
check("the printed-dialog panes differ from a live prompt ONLY by the idle footer",
      w.looks_like_prompt(_scrolled(_PERM_A, 0)) and not w.looks_like_prompt(_printed[0]),
      "without this the check below would pass on a pane that was never a prompt candidate")
_got, _st = _walk_state(_printed)
_still = _walk([_printed[0]] * _N)
check("TEETH: an idle session that printed a dialog is never answered, lines moving above or not",
      _got == [] and _still == [], f"answered at polls {_got} with lines moving, {_still} without")
check("a pane that is not a prompt is timed as the whole pane, as it always was",
      _st.get("digest") == w.pane_digest(_printed[-1])
      and _walk_state([IDLE_PANE])[1].get("digest") == w.pane_digest(IDLE_PANE),
      f"{_st.get('digest')} vs {w.pane_digest(_printed[-1])}")
check("TEETH: an idle session is never answered by evaluate_once, however long it idles",
      _walk([IDLE_PANE] * _N, poll=HOUR) == [])


# ⚠️ THE RULE, OVER EVERY WALK ABOVE, MEASURED WITHOUT THE CODE UNDER TEST. An
# answer may come only once the dialog has been unchanged for stall_secs AND either
# the whole pane for stall_secs, or the dialog for twice stall_secs. The dialog is
# cut out here at the first full-width rule of the pane - not by _region_start() -
# and the ages are counted from the panes themselves, so a composition that answers
# early reds here whichever helper it went wrong in. The rule is one-directional:
# it says when an answer is ALLOWED, and later is always allowed.
def _dialog_part(pane):
    lines = pane.split("\n")
    k = next((k for k, ln in enumerate(lines) if _re.fullmatch(r"─+\s*", ln)), 0)
    return "\n".join(lines[k:])


_early, _answers, _doubled = [], 0, 0
for _panes, _poll in list(_WALKED):
    _seen, _since = {}, {}
    _got = _walk(_panes, _poll)
    for _i, _pane in enumerate(_panes):
        for _kind, _d in (("dialog", w.pane_digest(_dialog_part(_pane))), ("pane", w.pane_digest(_pane))):
            if _seen.get(_kind) != _d:
                _seen[_kind], _since[_kind] = _d, _i * _poll
        if _i in _got:
            _answers += 1
            _dialog_age, _pane_age = _i * _poll - _since["dialog"], _i * _poll - _since["pane"]
            _doubled += _pane_age < _STALL
            if not (_dialog_age >= _STALL and (_pane_age >= _STALL or _dialog_age >= 2 * _STALL)):
                _early.append((_i, _dialog_age, _pane_age))
# NO VERDICT unless both branches of the rule were exercised: answers in a still
# pane, and answers in a moving one - else the check proved half of nothing.
check("TEETH: every answer in every walk waited for the dialog to sit unchanged for stall_secs, "
      "and the pane too or the dialog for twice that",
      len(_WALKED) >= 10 and _doubled >= 2 and _answers - _doubled >= 2 and _early == [],
      f"{len(_WALKED)} walks, {_answers} answers, {_doubled} of them with the pane moving; "
      f"early (poll, dialog age s, pane age s): {_early}")


# --probe is what an operator tunes the patterns from, so it must describe the
# region the clock really times, counted the way its own header counts the pane.
def _probe(pane):
    """What `watchdog.py --probe` prints for `pane`, tmux stubbed out."""
    import contextlib
    import io
    real_capture, real_argv, out = w.capture_pane, sys.argv, io.StringIO()
    try:
        w.capture_pane = lambda: pane
        sys.argv = [real_argv[0], "--probe"]
        with contextlib.redirect_stdout(out):
            w.main()
    finally:
        w.capture_pane, sys.argv = real_capture, real_argv
    return out.getvalue()


# A U+2028 in the transcript is a line break to str.splitlines() and not to tmux,
# so it is planted above the dialog: counted two ways, the header and the region
# line disagree.
_odd = _PERM_A.replace("\n", " \u2028 x\n", 1)
_rows = len(_odd.rstrip("\n").split("\n"))
_want = f"the last {len(_cut(_odd)[1]) - _odd.endswith(chr(10))} of {_rows} lines"
_said = _probe(_odd)
check("--probe names the timed region in the same line count as its pane header",
      f"--- pane ({_rows} lines) ---" in _said and _want in _said,
      f"expected '{_want}' under a {_rows}-line header; it said "
      f"{[ln for ln in _said.splitlines() if ln.startswith(('--- pane', 'timed region'))]}")
_dialog_only = "\n".join(_cut(_PERM_A)[1])
_said = _probe(_dialog_only)
check("--probe does not call a dialog whose rule is its first line 'the WHOLE pane'",
      "WHOLE" not in _said and "timed region" in _said,
      f"{[ln for ln in _said.splitlines() if ln.startswith('timed region')]}")

# ---------------------------------------------------------------------------
# 4. The notice says the refusal was mechanical
# ---------------------------------------------------------------------------
# Not cosmetic: an agent that reads this as a considered decision will accept it
# and move on, when the entire point is that it should re-examine the command.
notice = w.NOTICE.lower()
check("the notice states a stall occurred", "stall" in notice)
check("the notice states the answer was NO", "no" in notice)
check("the notice admits it was unthinking",
      "without thinking" in notice or "no idea" in notice)
check("the notice says the command did not run",
      "refused" in notice and "not executed" in notice)
check("the notice tells the agent to inform whoever was waiting", "waiting" in notice)

# ---------------------------------------------------------------------------
# 5. There is no approve path anywhere in the config
# ---------------------------------------------------------------------------
# TEETH - an auto-approve option would defeat the guard unsupervised. Its absence
# is a design property, so it gets a test rather than a comment.
raw = _CFG_RAW
action_keys = [k for k in raw.get("action", {}) if not k.startswith("_")]
check("TEETH: config exposes no approve/yes/confirm key",
      not any(k.lower() in ("approve_key", "yes_key", "confirm_key", "accept_key")
              for k in action_keys),
      f"action keys = {action_keys}")
check("the deny key is Escape", raw["action"]["deny_key"] == "Escape")

# ⚠️ The notice must NOT hardcode a duration. It did once, and a later tuning of
# stall_secs turned the one sentence whose job is "how long you were gone" into a
# lie - sending the agent looking for an hour-long gap that never happened.
check("TEETH: the notice carries a {duration} placeholder, not a fixed number",
      "{duration}" in raw["action"]["notice"])
check("TEETH: the notice states no hardcoded time",
      not any(t in raw["action"]["notice"] for t in ("60 minutes", "an hour", "120 seconds")),
      raw["action"]["notice"][:80])

# poll_secs must stay well below stall_secs or the window is sampled too few times
# for an "unchanged since" comparison to mean anything.
check("poll_secs leaves at least 4 samples inside the stall window",
      raw["stall"]["stall_secs"] / raw["stall"]["poll_secs"] >= 4,
      f"{raw['stall']['stall_secs']}/{raw['stall']['poll_secs']} = "
      f"{raw['stall']['stall_secs']/raw['stall']['poll_secs']:.0f} samples")

check("format_notice renders minutes for a 2-minute stall",
      "2 minutes" in w.format_notice("gone for {duration}.", 120.0),
      w.format_notice("gone for {duration}.", 120.0))
check("format_notice renders seconds for a short stall",
      "45 seconds" in w.format_notice("gone for {duration}.", 45.0))
check("format_notice renders hours for a long stall",
      "hours" in w.format_notice("gone for {duration}.", 7200.0),
      w.format_notice("gone for {duration}.", 7200.0))


# ---------------------------------------------------------------------------
# Taught prompts. The Claude Code session-resume prompt blocks a start-up with no
# Monitors armed; the shipped entry answers "continue, not compact". ⚠️ Refusing
# is safe because it is uninformed; CHOOSING is not - so these tests exist to
# prove the match cannot fire on the wrong prompt.
# ---------------------------------------------------------------------------

_resume = _fixture("resume-prompt.txt")

check("the resume prompt is detected as a prompt at all",
      w.looks_like_prompt(_resume))

_k = w.match_known_prompt(_resume)
check("the resume prompt matches its taught handler",
      _k is not None and _k["name"] == "claude-code-resume-return",
      str(_k and _k["name"]))

# ⚠️ THREE OUTCOMES, NOT TWO, AND THE THIRD IS THE ONE THAT LIES. With no handler
# matched, `_k["keys"]` raises and the run dies HERE - past the checks it already
# printed, before the FAILED summary, so the suite exits with a traceback and no
# verdict, where its callers expect two exit states: 0 pass, 1 with every failing
# check named on stdout. A check that could not run must SAY it could not run; it
# must never inherit the surrounding pass.
if _k is None:
    for _name in ("TEETH: it answers CONTINUE, not compact - Down then Enter",
                  "TEETH: its notice says 'as-is' and does NOT claim it compacted",
                  "TEETH: the notice tells the session to re-arm Monitors"):
        check(_name, False, "NOT RUN - no taught handler matched, so there was nothing to check")
else:
    check("TEETH: it answers CONTINUE, not compact - Down then Enter",
          _k["keys"] == ["Down", "Enter"], str(_k["keys"]))

    check("TEETH: its notice says 'as-is' and does NOT claim it compacted",
          "as-is" in _k["notice"] and "compact" in _k["notice"].lower()
          and "NOT compact" in _k["notice"], _k["notice"][:70])

    check("TEETH: the notice tells the session to re-arm Monitors",
          "re-arm" in _k["notice"].lower(), _k["notice"][-60:])

# Named for the guard they actually capture. Section 2c owns the fixtures that are
# permission prompts; calling these two that as well made the suite read as though
# the class was already covered, which is the gap section 2c exists to close.
#
# ⚠️ Both are ABSENCE assertions and both pass on an empty string, so a deleted
# fixture would leave them green. Their guard is "every prompt fixture is present
# and still reads as a prompt" in section 1c, which covers all five fixtures - not
# a local one. Named here because 200 lines away is too far to be found by anyone
# reading only this.
for name, fx in [("rm-guard prompt A", _fixture("real-prompt-a.txt")),
                 ("rm-guard prompt B", _fixture("real-prompt-b.txt"))]:
    check(f"TEETH: {name} does NOT match a taught handler - still refused",
          w.match_known_prompt(fx) is None)

check("TEETH: a pane merely MENTIONING the resume text still matches only on the real string",
      w.match_known_prompt("we discussed resuming the full session yesterday") is None)

check("comment-only entries in known_prompts are ignored",
      all(not n["name"].startswith("_") for n in w.KNOWN_PROMPTS))

# ---------------------------------------------------------------------------
# 6. The loop re-executes itself when watchdog.py changes - and only then
# ---------------------------------------------------------------------------
# The unit runs this file from the host fleet checkout and is root-owned, so the
# re-exec is the only way a `fleet upgrade` reaches a running watchdog. Two failure
# directions, both silent: no re-exec, and the watchdog runs the old code until the
# next reboot; a re-exec every cycle, and the stall timer never survives long enough
# to fire, while systemd shows the service healthy.
import shutil as _shutil
import subprocess as _subprocess
import tempfile as _tempfile
import time as _time

# A SHORT, RESOLVED base: the end-to-end case below puts a tmux socket under it, and a
# unix socket path holds at most 103 bytes on macOS, whose TMPDIR alone is about 50.
# Resolved because tmux reports its socket directory by realpath, and macOS's /tmp is
# /private/tmp.
_rx_tmp = os.path.realpath(_tempfile.mkdtemp(prefix="wdr.", dir="/tmp"))
_rx_file = os.path.join(_rx_tmp, "watchdog.py")
with open(_rx_file, "w") as _fh:
    _fh.write("# stand-in for watchdog.py\n")
_calls = []


def _fake_execv(path, args):
    _calls.append((path, list(args)))


_rec = w.self_mtime(_rx_file)
check("an unchanged file does not re-execute",
      w.maybe_reexec(_rec, _rx_file, execv=_fake_execv) is False and _calls == [], repr(_calls))
_st = os.stat(_rx_file)
os.utime(_rx_file, ns=(_st.st_atime_ns, _st.st_mtime_ns + 5_000_000_000))
w.maybe_reexec(_rec, _rx_file, execv=_fake_execv)
check("TEETH: a changed mtime re-executes this interpreter on the same argv",
      _calls == [(sys.executable, [sys.executable, *sys.argv])], repr(_calls))


def _gone_execv(path, args):
    raise FileNotFoundError(2, "No such file or directory", path)


try:
    w.maybe_reexec(_rec, _rx_file, execv=_gone_execv)
    _rx_exit = "returned"
except SystemExit as _e:
    _rx_exit = _e.code
check("TEETH: a re-exec whose interpreter is gone exits 75 (the service manager restarts it), "
      "never returns into the loop and never dies on a traceback", _rx_exit == 75, repr(_rx_exit))

# A file dated in the FUTURE when the process starts. Recorded at start, it is equal
# to itself on every later cycle, so nothing happens.
_calls.clear()
_future_ns = int((_time.time() + 10 * 365 * 86400) * 1e9)
os.utime(_rx_file, ns=(_future_ns, _future_ns))
_rec_future, _start_ns = w.self_mtime(_rx_file), _time.time_ns()
for _ in range(5):
    w.maybe_reexec(_rec_future, _rx_file, execv=_fake_execv)
check("TEETH: a file dated in the future does not re-execute, cycle after cycle",
      _calls == [], repr(_calls))
# CONTROL for the check above: it only discriminates if the tempting rule - "newer than
# when I started" - WOULD have fired on this same file. If this ever reads False the
# fixture stopped being future-dated and the check above passes for free.
check("CONTROL: a clock-based rule would re-execute on that same file every cycle",
      all(w.self_mtime(_rx_file) > _start_ns for _ in range(5)),
      f"mtime {w.self_mtime(_rx_file)} vs start {_start_ns}")

os.remove(_rx_file)
check("a file briefly absent (mid-checkout) is not a change",
      w.maybe_reexec(_rec_future, _rx_file, execv=_fake_execv) is False and _calls == [],
      repr(_calls))

# End to end, with a real process: a copy of watchdog.py on a throwaway config runs its
# loop against a tmux socket directory where no server exists (every capture fails and
# is logged; no key can be sent), its file is touched, and the SAME pid must come back
# up with a second "watchdog up" line - and then stay put.
_e2e = os.path.join(_rx_tmp, "e2e")
os.makedirs(os.path.join(_e2e, "state"))
# ⚠️ THE SOCKET DIRECTORY MUST EXIST. tmux treats TMUX_TMPDIR as the first of several
# candidate directories and moves on to /tmp when it cannot create `tmux-<uid>` inside
# it: with the directory missing, a capture reached the machine's default server and
# answered "can't find session" (measured 2026-11-06, tmux 3.6). Created, it holds no
# server, so every capture fails with an "error connecting to <that directory>/..." line
# and nothing else is reached. A host without tmux fails every capture earlier, which is
# just as safe.
os.makedirs(os.path.join(_e2e, "no-tmux-server"))
_copy = os.path.join(_e2e, "watchdog.py")
_shutil.copy2(_SCRIPT, _copy)
_e2e_cfg = _json.loads(_json.dumps(_CFG_RAW))
_e2e_cfg["tmux"] = {"tmpdir": os.path.join(_e2e, "no-tmux-server"), "target": "nobody:0"}
_e2e_cfg["stall"]["poll_secs"] = 0.2
_e2e_cfg["state"]["dir"] = os.path.join(_e2e, "state")
_e2e_cfg["owner"]["claude_config_dir"] = None
with open(os.path.join(_e2e, "config.json"), "w", encoding="utf-8") as _fh:
    _json.dump(_e2e_cfg, _fh)
_log_path = os.path.join(_e2e, "stderr.log")
_env = {k: v for k, v in os.environ.items() if k != "TMUX"}
_env["STALL_WATCHDOG_CONFIG"] = os.path.join(_e2e, "config.json")


def _log_text():
    with open(_log_path, encoding="utf-8", errors="replace") as _fh:
        return _fh.read()


def _wait_for(pred, secs=10.0):
    _deadline = _time.monotonic() + secs
    while _time.monotonic() < _deadline:
        if pred():
            return True
        _time.sleep(0.05)
    return pred()


with open(_log_path, "w") as _log:
    _proc = _subprocess.Popen([sys.executable, _copy], env=_env, stdout=_subprocess.DEVNULL,
                              stderr=_log, cwd=_e2e)
try:
    _up_once = _wait_for(lambda: _log_text().count("WATCHDOG-INFO watchdog up") >= 1)
    _st = os.stat(_copy)
    os.utime(_copy, ns=(_st.st_atime_ns, _st.st_mtime_ns + 5_000_000_000))
    _up_twice = _wait_for(lambda: _log_text().count("WATCHDOG-INFO watchdog up") >= 2)
    _time.sleep(1.0)        # five more cycles: the fresh process must not re-execute again
    _text = _log_text()
    check("a real loop comes up, re-executes once when its file changes, and comes back up",
          _up_once and _up_twice and _text.count("changed on disk - re-executing") == 1
          and _proc.poll() is None,
          f"up_once={_up_once} up_twice={_up_twice} rc={_proc.poll()} log={_text[-400:]!r}")
    check("the re-executed loop is the same process (exec, not a respawn)",
          _proc.poll() is None and _text.count("WATCHDOG-INFO watchdog up") == 2,
          _text[-300:])
    _sock_dir = os.path.join(_e2e, "no-tmux-server")
    _capture_errors = [ln for ln in _text.splitlines() if ln.startswith("WATCHDOG-ERROR")]
    check("the throwaway loop reached no tmux server at all",
          _capture_errors and all(_sock_dir in ln or "No such file or directory: 'tmux'" in ln
                                  for ln in _capture_errors),
          _text[-300:])
finally:
    _proc.kill()
    _proc.wait()
    _shutil.rmtree(_rx_tmp, ignore_errors=True)

# ---------------------------------------------------------------------------
# 7. The opencode capture backend (capture.kind: opencode)
# ---------------------------------------------------------------------------
# ⚠️ AGAINST A STUB OF THE API, NEVER A REAL opencode, AND THROUGH THE REAL HTTP PATH.
# The stub is lib/fleetlib/opencode.test.py's Stub, a loopback server on a bind(0)
# port: one stub for both files, so it cannot drift from the one the client's own
# tests answer through. In watchdog.py only emit and log are replaced: the capture,
# the clock, decide() and every reject run as the daemon runs them, so no check here
# can pass on a composition the daemon does not run (section 3b's argument). And
# `subprocess` is replaced by a tripwire for the whole section: the backend starts
# no program, which is what lets verify-privileges keep WATCHDOG_COMMANDS ("tmux",).
#
# The stub answers as the pinned server does where it matters: only
# location[directory] selects a location (anything else is answered for the server's
# own directory, where nothing is pending), Basic auth must carry the exact password,
# and a second reject is 404 for a permission and 409 FormAlreadySettledError for a
# form. Each CONTROL below is what stops the check beside it passing on a stub or a
# config that could not have failed it.
import base64 as _base64
import contextlib as _contextlib
import hashlib as _hashlib
import io as _io

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(_SCRIPT)))))
_oc_tmp = os.path.realpath(_tempfile.mkdtemp(prefix="wdo.", dir="/tmp"))
_OC_PW = "pw-FAKE-watchdog-" + os.urandom(6).hex()
_OC_AUTH = "Basic " + _base64.b64encode(f"opencode:{_OC_PW}".encode()).decode()
_OC_HOME = os.path.join(_oc_tmp, "home")
_OC_SID = "ses_fleet_ada_20261217T120000"
_OC_SUB = "ses_fleet_ada_sub_20261217T120001"       # a subagent's session, same location
_OC_PERM, _OC_FORM = ("permission", _OC_SID, "per_0001"), ("form", _OC_SUB, "frm_0001")
_OC_PWFILE = os.path.join(_OC_HOME, "secrets", "personal", "opencode-password")
_OC_SESSFILE = os.path.join(_OC_HOME, "state", "opencode", "session-id")
for _d in (os.path.dirname(_OC_PWFILE), os.path.dirname(_OC_SESSFILE)):
    os.makedirs(_d)
# Both as a supervisor may leave them, a newline at the end: the password reaches the
# server only through fleetlib.opencode.read_password's strip (the auth CONTROL below).
with open(_OC_PWFILE, "w") as _fh:
    _fh.write(_OC_PW + "\n")
os.chmod(_OC_PWFILE, 0o600)    # as the supervisor makes it: read_password refuses a mode the group or others share
with open(_OC_SESSFILE, "w") as _fh:
    _fh.write(_OC_SID + "\n")


def _oc_kit():
    """(Stub, free_port) from lib/fleetlib/opencode.test.py, or (None, None) with the
    failure recorded: a stub that cannot load must read as NO VERDICT, not a traceback."""
    try:
        _spec_k = importlib.util.spec_from_file_location(
            "fleetlib_opencode_test", os.path.join(_REPO, "lib", "fleetlib", "opencode.test.py"))
        _kit = importlib.util.module_from_spec(_spec_k)
        _spec_k.loader.exec_module(_kit)
        return _kit.Stub, _kit.free_port
    except Exception as _e:  # noqa: BLE001 - any failure here is the instrument's
        check("the opencode stub loads from lib/fleetlib/opencode.test.py", False,
              f"{type(_e).__name__}: {_e} - every check in section 7 is NO VERDICT")
        return None, None


class _OcApi:
    """The agent's opencode server, for this section: one session at `directory`, the
    asks pending there, and every reject it was sent as (kind, session, id, message)."""

    def __init__(self, stub_cls):
        self.directory = os.path.join(_oc_tmp, "checkout")
        self.pending = []          # [(kind, session id, ask id)], in the order listed
        self.rejects = []
        self.settled = set()       # ask ids a reject took
        self.status = {}           # ask id -> (status, body): its reject's answer instead
        self.sticky = False        # a reject that does not take: the ask stays listed
        self.stub = stub_cls(self.answer)
        self.url = self.stub.url

    def answer(self, method, path, query):
        req = self.stub.requests[-1]
        if req["headers"].get("Authorization") != _OC_AUTH:
            return 401, {"_tag": "Unauthorized"}, {}
        parts = path.strip("/").split("/")
        if method == "GET" and parts == ["api", "session", _OC_SID]:
            return 200, {"data": {"id": _OC_SID, "location": {"directory": self.directory}}}, {}
        if method == "GET" and path in ("/api/permission/request", "/api/form"):
            where = query.get("location[directory]", [_oc_tmp])[0]
            kind = "form" if path == "/api/form" else "permission"
            data = ([{"id": i, "sessionID": s} for k, s, i in self.pending if k == kind]
                    if where == self.directory else [])
            return 200, {"location": {"directory": where}, "data": data}, {}
        if len(parts) >= 5 and parts[:2] == ["api", "session"] and (method, parts[3]) in (
                ("POST", "permission"), ("DELETE", "form")):
            kind, sid, aid = parts[3], parts[2], parts[4]
            message = ((req["body"] or {}).get("message") if kind == "permission"
                       else query.get("message", [None])[0])
            self.rejects.append((kind, sid, aid, message))
            if aid in self.status:
                return self.status[aid] + ({},)
            if (kind, sid, aid) not in self.pending:
                return ((404, {"_tag": "PermissionNotFoundError"}, {}) if kind == "permission"
                        else (409, {"_tag": "FormAlreadySettledError"}, {}))
            if not self.sticky:
                self.settled.add(aid)
            return 204, None, {}
        return 404, {"_tag": "NotFound"}, {}


def _oc_config(name, url, edit=None):
    """The example config as an opencode agent's: no tmux key and no terminal patterns
    (the keys design 3.7 says are not required), the three opencode keys, its own state
    directory. `edit` changes it further. Returns the path written."""
    c = _json.loads(_json.dumps(_CFG_RAW))
    c.pop("tmux")
    for _k in ("prompt_patterns", "idle_patterns", "known_prompts"):
        c["stall"].pop(_k)
    c["capture"] = {"kind": "opencode"}
    c["opencode"] = {"url": url, "password_file": _OC_PWFILE, "session_file": _OC_SESSFILE}
    c["state"]["dir"] = os.path.join(_oc_tmp, "state-" + name)
    c["owner"]["claude_config_dir"] = None
    if edit:
        edit(c)
    path = os.path.join(_oc_tmp, name + ".json")
    with open(path, "w", encoding="utf-8") as _fh:
        _json.dump(c, _fh)
    return path


def _oc_load(path, name):
    """watchdog.py imported afresh against `path` -> (module, None) or (None, its exit text)."""
    _prev = os.environ["STALL_WATCHDOG_CONFIG"]
    os.environ["STALL_WATCHDOG_CONFIG"] = path
    try:
        _sp = importlib.util.spec_from_file_location(f"stall_watchdog_{name}", _SCRIPT)
        _m = importlib.util.module_from_spec(_sp)
        _sp.loader.exec_module(_m)
        return _m, None
    except SystemExit as _e:
        return None, str(_e.code)
    finally:
        os.environ["STALL_WATCHDOG_CONFIG"] = _prev


class _NoSubprocess:
    """Stands in for `subprocess` in the opencode module: any use of it is recorded."""
    used = []

    def __getattr__(self, name):
        _NoSubprocess.used.append(name)
        raise AssertionError(f"the opencode backend used subprocess.{name}")


def _oc_walk(m, api, plan, n=_N, poll=_POLL, move=None):
    """(the polls at which the real evaluate_once() of `m` sent rejects, the cursor
    after the last poll, the exception a poll raised or None).

    `plan` is [(ask, raised at poll, settled by a PERSON at poll or None)]: at poll i
    the server lists every ask raised by then that neither a person nor a reject that
    took has settled. `move`, a poll index, moves the session and its asks to another
    directory from that poll on."""
    real = {k: getattr(m, k) for k in ("emit", "log")}
    answered, state, err = [], {}, None
    api.rejects, api.settled = [], set()
    try:
        m.emit = m.log = lambda *a: None
        for i in range(n):
            if move is not None and i == move:
                api.directory = os.path.join(_oc_tmp, "moved")
            api.pending = [a for a, at, person in plan
                           if at <= i and (person is None or i < person) and a[2] not in api.settled]
            before = len(api.rejects)
            try:
                state = m.evaluate_once(state, i * poll)
            except Exception as e:  # noqa: BLE001 - reported by the check that reads it
                err = e
                break
            state = _json.loads(_json.dumps(state))
            if len(api.rejects) > before:
                answered.append(i)
    finally:
        for k, f in real.items():
            setattr(m, k, f)
        api.directory = os.path.join(_oc_tmp, "checkout")
    return answered, state, err


_Stub, _free_port = _oc_kit()
_api = _OcApi(_Stub) if _Stub else None
try:
    # --- config loading: which keys are required follows capture.kind --------------
    _url = _api.url if _api else "http://127.0.0.1:1"
    wo, _why = _oc_load(_oc_config("oc", _url), "oc")
    check("an opencode config with no tmux.* and no terminal patterns loads",
          wo is not None, f"it exited: {_why}")
    check("under opencode TMUX_TMPDIR and TMUX_TARGET are None, not undefined, and no pattern is armed",
          wo is not None and wo.OPENCODE and wo.TMUX_TMPDIR is None and wo.TMUX_TARGET is None
          and wo.PROMPT_PATTERNS == [] and wo.IDLE_PATTERNS == [] and wo.KNOWN_PROMPTS == [],
          str(wo and (wo.OPENCODE, wo.TMUX_TMPDIR, wo.TMUX_TARGET)))
    # CONTROL: the keys that config lacks ARE required under tmux, or the check above
    # would pass on a loader that requires nothing.
    _m, _why = _oc_load(_oc_config("oc-as-tmux", _url, lambda c: c["capture"].update(kind="tmux")), "t1")
    check("CONTROL: the same config with capture.kind tmux exits on the missing tmux key",
          _m is None and "missing required key 'tmux.tmpdir'" in (_why or ""), f"it said: {_why}")

    def _no_target(c):
        c["tmux"].pop("target")
    _tc = _json.loads(_json.dumps(_CFG_RAW))
    _no_target(_tc)
    with open(os.path.join(_oc_tmp, "tmux-no-target.json"), "w", encoding="utf-8") as _fh:
        _json.dump(_tc, _fh)
    _m, _why = _oc_load(os.path.join(_oc_tmp, "tmux-no-target.json"), "t2")
    check("capture.kind tmux without tmux.target still exits WATCHDOG-CONFIG ... missing required key",
          _m is None and (_why or "").startswith("WATCHDOG-CONFIG")
          and "missing required key 'tmux.target'" in _why, f"it said: {_why}")
    _tc = _json.loads(_json.dumps(_CFG_RAW))
    _tc.pop("capture", None)
    with open(os.path.join(_oc_tmp, "tmux-no-capture.json"), "w", encoding="utf-8") as _fh:
        _json.dump(_tc, _fh)
    _m, _why = _oc_load(os.path.join(_oc_tmp, "tmux-no-capture.json"), "t3")
    check("a config with no capture key at all is a tmux config, as every config before it was",
          _m is not None and not _m.OPENCODE and _m.TMUX_TARGET == _CFG_RAW["tmux"]["target"], f"{_why}")
    _m, _why = _oc_load(_oc_config("oc-kind", _url, lambda c: c["capture"].update(kind="screen")), "t4")
    check("an unknown capture.kind exits naming it", _m is None and "capture.kind is 'screen'" in (_why or ""),
          f"it said: {_why}")
    _m, _why = _oc_load(_oc_config("oc-nosess", _url, lambda c: c["opencode"].pop("session_file")), "t5")
    check("capture.kind opencode without opencode.session_file exits on the missing key",
          _m is None and "missing required key 'opencode.session_file'" in (_why or ""), f"it said: {_why}")
    _m, _why = _oc_load(_oc_config("oc-pw", _url, lambda c: c["opencode"].update(
        password_file=os.path.join(_OC_HOME, "elsewhere"))), "t6")
    check("a password_file that read_password(home) would not read is refused at start, never read past",
          _m is None and "opencode.password_file" in (_why or "") and "read_password" in _why, f"it said: {_why}")
    # A RELATIVE path is the one shape the check above cannot see: its home is '', so
    # it names the very file read_password('') reads - relative to the cwd, which is /
    # under the service manager and anything at all in a shell.
    _m, _why = _oc_load(_oc_config("oc-rel", _url, lambda c: c["opencode"].update(
        password_file="secrets/personal/opencode-password")), "t7")
    check("a relative opencode file path is refused at start: the unit's cwd is not the shell's",
          _m is None and "opencode.password_file" in (_why or "") and "absolute" in _why, f"it said: {_why}")

    if wo is None or _api is None:
        check("section 7 has an opencode module and a stub to drive", False,
              "NO VERDICT: every check below needs both")
    else:
        wo.subprocess = _NoSubprocess()
        _plan2 = [(_OC_PERM, 0, None), (_OC_FORM, 0, None)]

        def _oc_try(fn, *args):
            """(fn's result, None) or (None, what it raised - SystemExit included). ⚠️ Every
            call into the opencode module outside _oc_walk goes through this: one that
            raised would end the suite on a traceback with no summary, the "never ran"
            state wearing a failure's clothes (measured: a 401 did exactly that)."""
            try:
                return fn(*args), None
            except (Exception, SystemExit) as e:  # noqa: BLE001 - reported by the caller's check
                return None, e

        def _poll(pending, state, now):
            _api.pending = pending
            st, e = _oc_try(wo.evaluate_once, _json.loads(_json.dumps(state)), now)
            return st or {}, e

        # --- the digest: the sorted ids, so the server's order is not a change -------
        # ⚠️ TWO ASKS OF ONE KIND, REORDERED. pending_asks() lists every permission
        # before every form, so swapping a permission and a form changes nothing the
        # watchdog sees, and a digest that dropped sort() stayed green - measured.
        _P2 = ("permission", _OC_SUB, "per_0002")
        wo.emit = wo.log = lambda *a: None
        _s1, _e1 = _poll([_OC_PERM, _P2], {}, 0.0)
        _s2, _e2 = _poll([_P2, _OC_PERM], _s1, _POLL)
        _s3, _e3 = _poll([_OC_PERM, ("permission", _OC_SUB, "per_0003")], _s2, 2 * _POLL)
        _s4, _e4 = _poll([], {}, 0.0)
        _errs = [e for e in (_e1, _e2, _e3, _e4) if e is not None]
        check("two polls with the same asks, listed in another order, give the same digest and keep the clock",
              not _errs and _s1.get("digest") == _s2.get("digest") and _s2.get("since") == 0.0,
              f"{str(_s1.get('digest'))[:16]} / {str(_s2.get('digest'))[:16]}, since {_s2.get('since')}, "
              f"errors {_errs}")
        check("CONTROL: an ask set differing by one id is another digest and restarts the clock",
              not _errs and _s3.get("digest") != _s2.get("digest") and _s3.get("since") == 2 * _POLL
              and _s4.get("digest") != _s1.get("digest"), f"{str(_s3.get('digest'))[:16]}, since {_s3.get('since')}")
        check("the digest is the sha256 of the sorted ask ids (design 3.7)",
              _s1.get("digest") == _hashlib.sha256("\n".join(sorted(["per_0001", "per_0002"])).encode()).hexdigest(),
              str(_s1.get("digest")))

        # --- the clock: once, at stall_secs, and the doubled window never engages -----
        _got, _st, _err = _oc_walk(wo, _api, _plan2)
        _rejects = list(_api.rejects)
        # NO VERDICT where stall_secs and twice it land on one poll: the check could not
        # tell the doubled window from the plain one.
        _apart = _MOVING != _EXPECTED_POLL
        check(f"decide() fires once, at t={_STALL:.0f}s (poll {_EXPECTED_POLL}): never sooner, never again, "
              "and not at twice stall_secs - under opencode the whole capture IS the timed digest",
              _apart and _err is None and _got == [_EXPECTED_POLL],
              ("" if _apart else f"NO VERDICT - stall_secs and twice it are both poll {_MOVING}. ")
              + f"answered at polls {_got}, error {_err!r}")
        _want = wo.format_notice(wo.NOTICE, _EXPECTED_POLL * _POLL)
        check("every ask is rejected, each in its own session, with action.notice and its {duration} filled",
              sorted(_rejects) == sorted([("permission", _OC_SID, "per_0001", _want),
                                          ("form", _OC_SUB, "frm_0001", _want)])
              and "{duration}" not in _want and "2 minutes" in _want,
              f"{[(k, s, i, (msg or '')[:60]) for k, s, i, msg in _rejects]}")
        # The latch: a reject that does not take leaves the same asks listed, and the
        # watchdog must not reject them again every poll.
        _api.sticky = True
        _got, _, _err = _oc_walk(wo, _api, _plan2)
        _api.sticky = False
        check("the fired latch holds while the ask set stays exactly as it was answered",
              _err is None and _got == [_EXPECTED_POLL], f"answered at polls {_got}")

        # An ask raised again after a PERSON answered it: a new id, so a fresh clock of
        # its own - the case the terminal backend needs the doubled window for.
        _again = [(_OC_PERM, 0, 2), (("permission", _OC_SID, "per_0002"), 2, None)]
        _got, _, _err = _oc_walk(wo, _api, _again)
        check("an ask raised again after a person answered it gets a full stall_secs of its own",
              _err is None and _got == [2 + _EXPECTED_POLL], f"answered at polls {_got}")
        _more = [(_OC_PERM, 0, None), (_OC_FORM, 2, None)]
        _got, _, _err = _oc_walk(wo, _api, _more)
        check("a second ask restarts the clock, and the one answer then rejects both",
              _err is None and _got == [2 + _EXPECTED_POLL] and len(_api.rejects) == 2,
              f"answered at polls {_got}, rejects {len(_api.rejects)}")
        _got, _, _err = _oc_walk(wo, _api, [], poll=HOUR)
        check("TEETH: with no ask pending nothing is ever rejected, however long it idles",
              _err is None and _got == [] and _api.rejects == [], f"answered at polls {_got}")
        # The session moved: its location is read every poll. A watchdog that kept the
        # first one would list nothing from poll 1 on, and never answer.
        _got, _, _err = _oc_walk(wo, _api, _plan2, move=1)
        check("a session moved to another directory is followed: its asks there are answered",
              _err is None and _got == [_EXPECTED_POLL], f"answered at polls {_got}")

        # --- the races a reject can lose are tolerated, and nothing else is -----------
        _api.status = {"per_0001": (404, {"_tag": "PermissionNotFoundError"}),
                       "frm_0001": (409, {"_tag": "FormAlreadySettledError"})}
        _got, _, _err = _oc_walk(wo, _api, _plan2, n=_EXPECTED_POLL + 1)
        check("a reject answered 404, or 409 FormAlreadySettledError for a form, is tolerated",
              _err is None and _got == [_EXPECTED_POLL] and len(_api.rejects) == 2,
              f"answered at polls {_got}, error {_err!r}")
        _api.status = {"per_0001": (500, {"_tag": "Boom"})}
        _got, _, _err = _oc_walk(wo, _api, _plan2, n=_EXPECTED_POLL + 1)
        check("CONTROL: any other answer fails the poll as kind opencode - after the other asks were still tried",
              isinstance(_err, wo.CaptureError) and _err.kind == "opencode" and "500" in str(_err)
              and ("form", _OC_SUB, "frm_0001", _want) in _api.rejects,
              f"error {_err!r}, rejects {[r[:3] for r in _api.rejects]}")
        _api.status = {}

        # --- auth, files, probe, doctor ---------------------------------------------
        _api.pending = []
        check("the password file ends in a newline, so the polls above went through read_password's strip",
              open(_OC_PWFILE).read().endswith("\n"))
        with open(_OC_PWFILE, "w") as _fh:
            _fh.write("pw-FAKE-wrong\n")
        _, _e401 = _oc_try(wo.capture_asks)
        with open(_OC_PWFILE, "w") as _fh:
            _fh.write(_OC_PW + "\n")
        check("CONTROL: the stub refuses a wrong password, so the polls above could have failed on one",
              isinstance(_e401, wo.CaptureError) and _e401.kind == "opencode" and "401" in str(_e401)
              and _OC_PW not in str(_e401), repr(_e401))
        os.rename(_OC_SESSFILE, _OC_SESSFILE + ".away")
        _, _enf = _oc_try(wo.capture_asks)
        os.rename(_OC_SESSFILE + ".away", _OC_SESSFILE)
        check("a missing session file is a failed poll of kind opencode, naming the file",
              isinstance(_enf, wo.CaptureError) and _enf.kind == "opencode" and _OC_SESSFILE in str(_enf),
              repr(_enf))

        def _main_out(*argv):
            """What `watchdog.py <argv>` prints, and what it raised (None when it returned)."""
            real_argv, out = sys.argv, _io.StringIO()
            try:
                sys.argv = [real_argv[0], *argv]
                with _contextlib.redirect_stdout(out):
                    _, e = _oc_try(wo.main)
            finally:
                sys.argv = real_argv
            return out.getvalue() + ("" if e is None else f"\n[raised {e!r}]")

        _api.pending, _api.rejects = [_OC_PERM, _OC_FORM], []
        _said = _main_out("--probe")
        check("--probe prints the asks and the digest, and rejects nothing",
              "per_0001" in _said and "frm_0001" in _said and "prompt match  True" in _said
              and _hashlib.sha256(b"frm_0001\nper_0001").hexdigest() in _said and _api.rejects == [],
              _said[-300:])
        _said = _main_out("doctor")
        check("doctor names the server and the session file, and reports the asks it reached",
              _api.url in _said and _OC_SESSFILE in _said and "reachable" in _said
              and "2 ask(s) pending" in _said and "tmux" not in _said, _said[-300:])
        _api.pending = []

        # --- a failed poll is RECORDED, by the real loop in a real process ------------
        def _once(name, url):
            cfgp = _oc_config(name, url)
            env = {k: v for k, v in os.environ.items() if k != "TMUX"}
            env["STALL_WATCHDOG_CONFIG"] = cfgp
            r = _subprocess.run([sys.executable, _SCRIPT, "--once"], env=env, capture_output=True,
                                text=True, timeout=60, stdin=_subprocess.DEVNULL)
            try:
                with open(os.path.join(_oc_tmp, "state-" + name, "stall-watchdog.json")) as fh:
                    return _json.load(fh), r
            except (OSError, ValueError):
                return None, r

        _saved, _r = _once("oc-down", f"http://127.0.0.1:{_free_port()}")
        _cap = (_saved or {}).get("capture_error") or {}
        check("an unreachable server is recorded: capture_error.kind == 'opencode', with its error and time",
              _cap.get("kind") == "opencode" and "unreachable" in str(_cap.get("error"))
              and isinstance(_cap.get("at"), (int, float)) and "path" in _cap,
              f"state {_saved}, stderr {_r.stderr[-300:]!r}")
        _saved, _r = _once("oc-up", _api.url)
        check("CONTROL: the same run against the live stub records no capture_error and the empty set's digest",
              _saved is not None and "capture_error" not in _saved
              and _saved.get("digest") == _hashlib.sha256(b"").hexdigest(),
              f"state {_saved}, stderr {_r.stderr[-300:]!r}")

        check("the opencode backend started no program: subprocess was never touched",
              _NoSubprocess.used == [], f"used {_NoSubprocess.used}")
finally:
    if _api is not None:
        _api.stub.close()
    _shutil.rmtree(_oc_tmp, ignore_errors=True)

print()
if _failures:
    print(f"FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
    sys.exit(1)
print("ALL CHECKS PASSED")