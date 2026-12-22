#!/usr/bin/env python3
"""Create, verify, list and close cans: a task, or an agent's whole work, put
away on disk so it can be picked up later. The policy - when to can, the
recursive stop, what to write in each section, how to restore - is SKILL.md's.
This header is the contract of the script.

    can.py new <slug> --level task|agent [--dir <path>] [--worktree <path>]...
    can.py verify <dir>
    can.py list [--waiting-on <address>]
    can.py close <dir> --outcome restored|dropped [--note <text>]

WHERE. Every can is a directory `<home>/state/cans/<YYYYMMDDTHHMMZ>-<slug>/`,
where <home> is the calling agent's home: the parent of $CLAUDE_CONFIG_DIR,
realpath'd and checked against the host settings' agents_root
(fleetlib.paths.agent_home). Nothing else is configured. `verify` and `close`
take only a directory that is a DIRECT child of that cans directory after
realpath, whose own last component is not a symlink and whose name is a can
name; anything else is refused before it is read or removed.

EXIT CODES:

    0  done: CAN, VERIFIED, the list (or NONE), CLOSED - on stdout
    1  verify only: INCOMPLETE <dir>, then one `- <finding>` line per finding,
       on stdout
    2  refusing: <why> - on stderr; nothing was created, changed or removed
    3  NO VERDICT: <why> - on stderr; the environment is wrong (no agent home,
       no host settings, git cannot run, a write failed) or the script crashed

EXIT 1 WITH NO `INCOMPLETE` LINE IS A CRASH, NOT A FINDING: Python exits 1 on
an uncaught exception and on a SyntaxError in a half-merged copy of this file.
That is why main() maps every unexpected exception to 3; do not narrow it.

THE INVENTORY. `new` reads the session's subagents from disk, never from the
subagents: $CLAUDE_CODE_SESSION_ID names the session, its transcript is
`<config>/projects/*/<id>.jsonl`, and every subagent at every depth has
`<config>/projects/*/<id>/subagents/agent-<agent id>.meta.json` beside its
`agent-<agent id>.jsonl`. The layout is Claude Code's own, not a published
interface, so each part that is not found is a NO VERDICT line, never an empty
list: an empty list reads as "nothing to stop", and a live subagent then dies
mid-write at the restart. "none" is printed only from positive evidence: the
subagents directory exists, can be listed, and holds no subagent entry. A meta
that does not parse, or lacks a pinned key, is NO VERDICT for that entry,
named; the others are still listed. `finished: true` is counted, not listed;
`false` or absent is listed for the agent to mark, because `false` stays false
for a subagent that died with an earlier process. can.test.py pins the layout
in fixtures/.

DELETION. `close` renames the can to a dot-name in the cans directory (one
atomic step, so a second or concurrent close finds nothing and is refused),
appends its closed.log line, then removes the renamed tree with
shutil.rmtree, which removes a symlink inside the tree and never follows it.
No shell `rm`: a variable path in an rm stops an unattended session at a
confirmation prompt nobody answers.

Stdlib plus the fleet's own lib/ (fleetlib, for the agent home).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

FLEET_LIB = Path(os.path.realpath(__file__)).parents[3] / "lib"

SLUG = r"[a-z0-9][a-z0-9-]{0,63}"
SLUG_RE = re.compile(SLUG)
CAN_NAME_RE = re.compile(r"(\d{8}T\d{4}Z)-(" + SLUG + ")")
SESSION_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
AGENT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
META_RE = re.compile(r"agent-(.+)\.meta\.json")
SUB_TRANSCRIPT_RE = re.compile(r"agent-(.+)\.jsonl")
# The entries of a subagents/ directory that are not subagents: across eight
# sessions' directories, every name was agent-<id>.meta.json, agent-<id>.jsonl or
# one of these (measured 2026-12-18, Claude Code 2.1.349). Every other entry is NO
# VERDICT, named (read_subagents): a name added here must come from a measurement.
NOT_SUBAGENTS = ("model-calls",)
HEADER_RE = re.compile(r"([a-z][a-z ]*?):(?: (.*)|)")
ADDRESS_RE = re.compile(r"session|[^\s:]+(?::[^\s:]+){1,3}")

FILL = "<fill"
HEADER_KEYS = ("level", "created", "agent", "session", "transcript", "requester",
               "request", "waiting on", "why")
REPEATABLE = ("waiting on",)
SECTIONS = {
    "task": ("Task", "Where it stands", "Worktrees", "Processes", "Files", "Subagents",
             "Waits and timers", "Owed", "Restore"),
    "agent": ("Why", "Task cans", "Followers and monitors", "Scheduled tasks", "Claims",
              "Owed", "Hold intake", "Restore"),
}
# A subagent's mark in the Subagents section, one word for each case SKILL.md
# section 4 names. `stopped` is the one whose state lives only in its note.
STATUSES = ("stale", "stopped", "drained", "stopped without a note", "other task")
CLOSED_LOG = "closed.log"
OUTCOMES = ("restored", "dropped")
GIT_TIMEOUT = 60
GIT_ENV_DROP = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                "GIT_COMMON_DIR", "GIT_NAMESPACE")


class Refused(Exception):
    """Bad input: exit 2, nothing changed."""


class Fault(Exception):
    """The environment is wrong: exit 3."""


# --------------------------------------------------------------- the home

def _fleetlib():
    if str(FLEET_LIB) not in sys.path:
        sys.path.insert(0, str(FLEET_LIB))
    try:
        import fleetlib.paths  # noqa: PLC0415 - late, so a broken lib is a 3
    except Exception as e:  # noqa: BLE001
        raise Fault(f"fleetlib cannot be imported from {FLEET_LIB} ({type(e).__name__}: {e})")
    return fleetlib


def cans_root() -> str:
    """`<home>/state/cans`, the home realpath'd. Every failure to find the home is a 3."""
    fl = _fleetlib()
    try:
        home = fl.paths.agent_home()
    except fl.FleetError as e:
        raise Fault(str(e))
    if not home.is_dir():
        raise Fault(f"the agent home {home} is not a directory")
    return os.path.join(str(home), "state", "cans")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_minute(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%MZ")


def one_line(text: str) -> str:
    return " ".join(str(text).split())


# ----------------------------------------------------------- resolving a can

def resolve_can(arg: str, root: str) -> tuple[str, str]:
    """The can directory `arg` names, as (its real path, its name). Refused unless
    it is a directory directly inside the cans directory, not reached through a
    symlink of its own, with a can name."""
    root_real = os.path.realpath(root)
    stripped = arg.rstrip("/") or "/"
    if os.path.islink(stripped):
        raise Refused(f"{arg} is a symlink, not a can")
    real = os.path.realpath(arg)
    if real == root_real:
        raise Refused(f"{arg} is the cans directory itself, not a can")
    if os.path.dirname(real) != root_real:
        raise Refused(f"{arg} is not a can: {real} is not directly inside {root_real}")
    name = os.path.basename(real)
    if not CAN_NAME_RE.fullmatch(name):
        raise Refused(f"{arg} is not a can: {name!r} is not <YYYYMMDDTHHMMZ>-<slug>")
    try:
        st = os.lstat(real)
    except FileNotFoundError:
        closed = closed_line(root_real, name)
        raise Refused(f"no can at {real}" + (f"; closed.log has it: {closed}" if closed else "")) from None
    if not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{real} is not a directory, so not a can")
    return real, name


def closed_line(root_real: str, name: str) -> Optional[str]:
    try:
        with open(os.path.join(root_real, CLOSED_LOG), encoding="utf-8", errors="replace") as f:
            hits = [line.rstrip("\n") for line in f if line.split(" ")[1:2] == [name]]
    except OSError:
        return None
    return hits[-1] if hits else None


def resolve_new_dir(arg: str, root: str, slug: str) -> str:
    """The directory `new --dir` names, which must not exist yet."""
    root_real = os.path.realpath(root)
    stripped = arg.rstrip("/") or "/"
    if os.path.lexists(stripped):
        raise Refused(f"--dir {arg} already exists; a can is never written over")
    real = os.path.realpath(stripped)
    if real == root_real:
        raise Refused(f"--dir {arg} is the cans directory itself, not a can")
    if os.path.dirname(real) != root_real:
        raise Refused(f"--dir {arg} is not directly inside {root_real}")
    m = CAN_NAME_RE.fullmatch(os.path.basename(real))
    if not m:
        raise Refused(f"--dir {arg}: {os.path.basename(real)!r} is not <YYYYMMDDTHHMMZ>-<slug>")
    if m.group(2) != slug:
        raise Refused(f"--dir {arg} names the slug {m.group(2)!r}, not {slug!r}")
    return real


# ---------------------------------------------------------------------- git

def git(cwd: str, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROP}
    env["GIT_OPTIONAL_LOCKS"] = "0"  # never take index.lock under a subagent's commit
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                              env=env, timeout=GIT_TIMEOUT)
    except FileNotFoundError:
        raise Fault("git is not on PATH") from None
    except subprocess.TimeoutExpired:
        raise Fault(f"git {' '.join(args)} in {cwd} did not finish in {GIT_TIMEOUT}s") from None


def git_out(cwd: str, *args: str) -> Optional[str]:
    r = git(cwd, *args)
    return r.stdout.strip() if r.returncode == 0 else None


def head_of(top: str) -> str:
    """The commit HEAD names, or `none` on a branch with no commit yet."""
    return git_out(top, "rev-parse", "--verify", "-q", "HEAD^{commit}") or "none"


def uncommitted(top: str) -> int:
    """Paths `git status` reports, untracked ones included, ignored ones not."""
    r = git(top, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if r.returncode != 0:
        raise Fault(f"git status failed in {top}: {r.stderr.strip()}")
    tokens, n, i = r.stdout.split("\0"), 0, 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok:
            continue
        n += 1
        if "R" in tok[:2] or "C" in tok[:2]:
            i += 1  # a rename or copy carries its original path as the next token
    return n


def record_worktree(arg: str) -> dict:
    if not os.path.isdir(arg):
        raise Refused(f"--worktree {arg} is not a directory")
    top = git_out(arg, "rev-parse", "--show-toplevel")
    if not top:
        raise Refused(f"--worktree {arg} is not inside a git work tree")
    top = os.path.realpath(top)
    upstream = git_out(top, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    upstream_sha = git_out(top, "rev-parse", "--verify", "-q", "@{u}^{commit}") if upstream else None
    return {
        "path": top,
        "branch": git_out(top, "symbolic-ref", "-q", "--short", "HEAD") or "detached",
        "head": head_of(top),
        "upstream": f"{upstream} {upstream_sha}" if upstream and upstream_sha else "none",
        "uncommitted": uncommitted(top),
    }


# ----------------------------------------------------------------- inventory

class NoVerdict:
    def __init__(self, why: str):
        self.why = why


def session_inventory(level: str) -> dict:
    """session id, transcript path and (task level) subagents, each a value or a NoVerdict."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not sid:
        nv = NoVerdict("CLAUDE_CODE_SESSION_ID is unset")
        return {"session": nv, "transcript": nv, "subagents": nv}
    if not SESSION_ID_RE.fullmatch(sid):
        nv = NoVerdict(f"CLAUDE_CODE_SESSION_ID {sid!r} is not a session id")
        return {"session": nv, "transcript": nv, "subagents": nv}
    config = os.path.realpath(os.path.expanduser(os.environ["CLAUDE_CONFIG_DIR"]))
    projects = os.path.join(config, "projects")
    pattern = os.path.join(glob.escape(projects), "*", sid + ".jsonl")
    found = sorted(p for p in glob.glob(pattern) if os.path.isfile(p))
    if len(found) != 1:
        why = (f"no transcript matches {projects}/*/{sid}.jsonl" if not found
               else f"{len(found)} transcripts match {projects}/*/{sid}.jsonl")
        return {"session": sid, "transcript": NoVerdict(why),
                "subagents": NoVerdict(f"{why}, so the session directory is unknown")}
    out = {"session": sid, "transcript": found[0], "subagents": None}
    if level == "task":
        out["subagents"] = read_subagents(os.path.join(os.path.dirname(found[0]), sid, "subagents"))
    return out


def meta_problem(meta) -> Optional[str]:
    """Why a parsed meta is not the pinned layout, or None."""
    if not isinstance(meta, dict):
        return "is not a JSON object"
    for key in ("agentType", "description"):
        if not isinstance(meta.get(key), str):
            return f"has no string {key}"
    depth = meta.get("spawnDepth")
    if type(depth) is not int or depth < 1:
        return "has no spawnDepth of 1 or more"
    parent = meta.get("parentAgentId")
    if depth >= 2 and not (isinstance(parent, str) and parent):
        return f"is at depth {depth} with no parentAgentId"
    if parent is not None and not isinstance(parent, str):
        return "has a parentAgentId that is not a string"
    if "finished" in meta and type(meta["finished"]) is not bool:
        return "has a finished that is neither true nor false"
    return None


def read_subagents(sub: str):
    """{"dir", "unfinished": [...], "finished": n, "unreadable": [(id, why)]}, or NoVerdict."""
    try:
        names = os.listdir(sub)
    except FileNotFoundError:
        return NoVerdict(f"no {sub}: this session started no subagent, or Claude Code's layout "
                         f"moved; list your subagents by hand")
    except NotADirectoryError:
        return NoVerdict(f"{sub} is not a directory; list your subagents by hand")
    except OSError as e:
        return NoVerdict(f"{sub} cannot be listed ({e.strerror}); list your subagents by hand")
    metas, transcripts, unknown = {}, set(), []
    for n in names:
        m = META_RE.fullmatch(n)
        if m:
            metas[m.group(1)] = n
            continue
        m = SUB_TRANSCRIPT_RE.fullmatch(n)
        if m:
            transcripts.add(m.group(1))
        elif n not in NOT_SUBAGENTS:
            # an entry this list does not know is the first sign the layout moved; ignored,
            # a renamed subagent (subagent-<id>.*, agent-<id>.info.json) would read as "none"
            unknown.append(n)
    unfinished, unreadable, finished = [], [], 0
    for n in sorted(unknown):
        unreadable.append((n, f"{n} is not an entry this inventory knows (agent-<id>.meta.json, "
                              f"agent-<id>.jsonl, {', '.join(NOT_SUBAGENTS)}); the layout may have moved"))
    for aid in sorted(transcripts - set(metas)):
        unreadable.append((aid, f"agent-{aid}.jsonl has no agent-{aid}.meta.json beside it"))
    for aid, n in sorted(metas.items()):
        if not AGENT_ID_RE.fullmatch(aid):
            unreadable.append((aid, f"{n}: {aid!r} is not a subagent id"))
            continue
        try:
            with open(os.path.join(sub, n), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError) as e:
            unreadable.append((aid, f"{n} does not parse ({type(e).__name__}: {e})"))
            continue
        problem = meta_problem(meta)
        if problem:
            unreadable.append((aid, f"{n} {problem}"))
            continue
        if meta.get("finished") is True:
            finished += 1
            continue
        transcript = os.path.join(sub, f"agent-{aid}.jsonl")
        unfinished.append({
            "id": aid, "type": one_line(meta["agentType"]), "description": one_line(meta["description"]),
            "parent": meta.get("parentAgentId") or "root", "depth": meta["spawnDepth"],
            "transcript": transcript + ("" if os.path.isfile(transcript) else " (absent)"),
        })
    unfinished.sort(key=lambda s: (s["depth"], s["id"]))
    return {"dir": sub, "unfinished": unfinished, "finished": finished, "unreadable": unreadable}


# --------------------------------------------------------------- can.md text

STATUS_FILL = "<fill: " + ", ".join(STATUSES[:-1]) + " or " + STATUSES[-1] + ">"


def entry_lines(s: dict) -> list[str]:
    return [f"- id: {s['id']}", f"  type: {s['type']}", f"  description: {s['description']}",
            f"  parent: {s['parent']}", f"  depth: {s['depth']}", f"  transcript: {s['transcript']}",
            f"  status: {STATUS_FILL}",
            f"  note: <fill: agents/{s['id']}.md, or none and why>"]


def subagents_body(inv) -> list[str]:
    if isinstance(inv, NoVerdict):
        return [f"subagents: NO VERDICT: {inv.why}", "",
                "<fill: each subagent this session started, in the entry form SKILL.md section 2 "
                "gives, or none when it started none>"]
    out = []
    if inv["unfinished"]:
        out += [f"Unfinished (finished false or absent), from {inv['dir']}. Mark each.", ""]
        for s in inv["unfinished"]:
            out += entry_lines(s)
    for aid, why in inv["unreadable"]:
        out += [f"- id: {aid}", f"  NO VERDICT: {why}", f"  status: {STATUS_FILL}",
                f"  note: <fill: agents/{aid}.md, or none and why>"]
    if not out:
        out = [f"none: no unfinished subagent in {inv['dir']}."]
    out += ["", f"Finished: {inv['finished']}, not listed; their transcripts are in {inv['dir']}."]
    return out


def worktrees_body(wts: list[dict]) -> list[str]:
    if not wts:
        return ["<fill: none, or each worktree of this task in the entry form SKILL.md section 2 gives>"]
    out = []
    for w in wts:
        out += [f"- path: {w['path']}", f"  branch: {w['branch']}", f"  HEAD: {w['head']}",
                f"  upstream: {w['upstream']}", f"  uncommitted: {w['uncommitted']} paths"]
        if w["uncommitted"]:
            out.append("  what the uncommitted work is: <fill>")
    return out


def task_cans_body(root: str, exclude: str) -> list[str]:
    out = []
    for name, info in open_cans(root):
        if name == exclude or (not isinstance(info, NoVerdict) and info.get("level") == "agent"):
            continue
        out.append(f"- {name}: <fill: canned now, or canned earlier while waiting on whom>")
    return out or ["none"]


def can_md(level: str, created: str, agent: str, inv: dict, wts: list[dict],
           task_cans: list[str]) -> str:
    def val(v, what):
        return f"<fill: {what}; can.py said NO VERDICT: {v.why}>" if isinstance(v, NoVerdict) else v
    lines = [
        f"level: {level}",
        f"created: {created}",
        f"agent: {agent}",
        f"session: {val(inv['session'], 'the session id, or unknown')}",
        f"transcript: {val(inv['transcript'], 'the transcript path, or unknown')}",
        "requester: <fill: name and chat id>",
        "request: <fill: the address of the request>",
        "waiting on: <fill: person; the address of the question; the availability line at can "
        "time - one such line per person, or none>",
        "why: <fill: one line>",
    ]
    fill = {
        "Task": "the request verbatim or its address; the definition of done; the brief and "
                "checklist paths",
        "Where it stands": "what is done; what remains; the exact next step, a command or an edit",
        "Processes": "each process with its exact command, its directory and the address its "
                     "clients were given, stopped, with what the relaunch needs to take that "
                     "address back; or none",
        "Files": "each temporary file on its own line in one of the three forms SKILL.md "
                 "section 2 gives (copied, moved, referenced); or none",
        "Waits and timers": "the blockers rows, scheduled task ids, Monitors stopped with their "
                            "commands; or none",
        "Owed": "what is owed to whom, where; or none",
        "Restore": "the ordered steps for this task" if level == "task" else
                   "followers first, then each task can whose wait has cleared, in order; a can "
                   "still waiting stays canned",
        "Why": "handover, soft-restart, reboot or fleet shutdown; who asked, where",
        "Followers and monitors": "the exact commands; or none",
        "Scheduled tasks": "ids and pending runs; or none",
        "Claims": "each claim held; or none",
        "Hold intake": "what arrived during the hold; or none",
    }
    for section in SECTIONS[level]:
        lines += ["", f"## {section}", ""]
        if section == "Worktrees":
            lines += worktrees_body(wts)
        elif section == "Subagents":
            lines += subagents_body(inv["subagents"])
        elif section == "Task cans":
            lines += task_cans
        else:
            lines.append(f"<fill: {fill[section]}>")
    return "\n".join(lines) + "\n"


# -------------------------------------------------------------- parsing a can

def parse_can(text: str) -> dict:
    """{"header": [(lineno, key, value)], "bad_header": [lineno], "sections":
    {name: [(lineno, line, in_fence)]}, "dup_sections": [name], "lines": [...]}."""
    lines = text.splitlines()
    header, bad, i = [], [], 0
    while i < len(lines) and lines[i].strip():
        m = HEADER_RE.fullmatch(lines[i].rstrip())
        if m:
            header.append((i + 1, m.group(1), (m.group(2) or "").strip()))
        else:
            bad.append(i + 1)
        i += 1
    sections, dups, cur, fence = {}, [], None, False
    for j in range(i, len(lines)):
        line = lines[j]
        opens = line.lstrip().startswith("```")
        if not fence and not opens and line.startswith("## "):
            cur = line[3:].strip()
            if cur in sections:
                dups.append(cur)
            sections.setdefault(cur, [])
            continue
        if opens:
            fence = not fence
        if cur is not None:
            sections[cur].append((j + 1, line, fence or opens))
    return {"header": header, "bad_header": bad, "sections": sections, "dup_sections": dups,
            "lines": lines}


def header_values(parsed: dict, key: str) -> list[str]:
    return [v for _, k, v in parsed["header"] if k == key]


def open_cans(root: str):
    """[(name, header dict or NoVerdict)] for every can directory, oldest first."""
    try:
        names = sorted(os.listdir(root))
    except FileNotFoundError:
        return []
    except OSError as e:
        raise Fault(f"{root} cannot be listed ({e.strerror})")
    out = []
    for name in names:
        if not CAN_NAME_RE.fullmatch(name):
            continue  # closed.log, a closing tombstone, anything that is not a can
        path = os.path.join(root, name)
        if os.path.islink(path) or not os.path.isdir(path):
            out.append((name, NoVerdict("not a directory, so not a can")))
            continue
        try:
            with open(os.path.join(path, "can.md"), encoding="utf-8") as f:
                parsed = parse_can(f.read())
        except FileNotFoundError:
            out.append((name, NoVerdict("it has no can.md")))
            continue
        except (OSError, UnicodeDecodeError) as e:
            out.append((name, NoVerdict(f"its can.md cannot be read ({e})")))
            continue
        info = {k: (header_values(parsed, k)[0] if header_values(parsed, k) else "?")
                for k in HEADER_KEYS if k not in REPEATABLE}
        info["waiting on"] = header_values(parsed, "waiting on")
        out.append((name, info))
    return out


# ------------------------------------------------------------------ addresses

def address_parts(a: str) -> list[str]:
    """An address split on ':', with the two legacy forms read as the grammar says."""
    parts = a.split(":")
    if len(parts) == 2 and parts[0] == "slack":
        return ["slack", "channel", parts[1]]
    if len(parts) == 2 and parts[0] == "dm":
        return ["slack", "dm", parts[1]]
    return parts


def same_conversation(given: str, recorded: str) -> bool:
    """Equal, or one is the other with a thread appended: a reply outside the
    question's thread still finds the can (a wider match costs one can read;
    a narrower one leaves a can nobody restores)."""
    a, b = address_parts(given), address_parts(recorded)
    if len(a) < 3 or len(b) < 3:
        return a == b
    return a[:3] == b[:3] and (len(a) == 3 or len(b) == 3 or a[3:] == b[3:])


def waits_on(lines: list[str], address: str) -> bool:
    for line in lines:
        for tok in re.split(r"[\s;,()]+", line):
            tok = tok.strip("`")
            if tok and ADDRESS_RE.fullmatch(tok) and same_conversation(address, tok):
                return True
    return False


# --------------------------------------------------------------------- modes

def cmd_new(slug: str, level: str, dir_arg: Optional[str], worktrees: list[str]) -> int:
    if not SLUG_RE.fullmatch(slug):
        raise Refused(f"slug {slug!r} is not {SLUG}")
    if level == "agent" and worktrees:
        raise Refused("--worktree is for a task can: the agent level has no Worktrees section; "
                      "can each task first")
    root = cans_root()
    t = now_utc()
    target = (resolve_new_dir(dir_arg, root, slug) if dir_arg
              else os.path.join(os.path.realpath(root), f"{t:%Y%m%dT%H%MZ}-{slug}"))
    seen, wts = set(), []
    for w in worktrees:  # every refusal before anything is created
        rec = record_worktree(w)
        if rec["path"] not in seen:
            seen.add(rec["path"])
            wts.append(rec)
    inv = session_inventory(level)
    task_cans = task_cans_body(root, os.path.basename(target)) if level == "agent" else []
    agent = Path(root).parents[1].name  # <home>/state/cans: the home's name is the agent's
    try:
        os.makedirs(root, mode=0o700, exist_ok=True)
    except OSError as e:
        raise Fault(f"{root} cannot be created ({e.strerror})") from None
    try:
        os.mkdir(target, 0o700)
    except FileExistsError:
        raise Refused(f"{target} already exists (a can made this minute with this slug); "
                      f"use another slug, or wait a minute") from None
    except OSError as e:
        raise Fault(f"{target} cannot be created ({e.strerror})") from None
    text = can_md(level, iso_minute(t), agent, inv, wts, task_cans)
    try:
        os.mkdir(os.path.join(target, "files"), 0o700)
        os.mkdir(os.path.join(target, "agents"), 0o700)
        with open(os.path.join(target, "can.md"), "x", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        raise Fault(f"{target} was created but could not be filled ({e.strerror}); "
                    f"close it with --outcome dropped and run new again") from None
    out = [f"CAN {target}"]
    for key in ("session", "transcript"):
        v = inv[key]
        out.append(f"{key}: NO VERDICT: {v.why}" if isinstance(v, NoVerdict) else f"{key}: {v}")
    if level == "task":
        s = inv["subagents"]
        if isinstance(s, NoVerdict):
            out.append(f"subagents: NO VERDICT: {s.why}")
        else:
            if s["unfinished"] or s["unreadable"]:
                out.append(f"subagents: {len(s['unfinished'])} unfinished, {s['finished']} finished")
            else:
                out.append(f"subagents: none ({s['finished']} finished)")
            out += [f"subagent {aid}: NO VERDICT: {why}" for aid, why in s["unreadable"]]
        out += [f"worktree: {w['path']} {w['branch']} {w['head']} uncommitted {w['uncommitted']}"
                for w in wts]
    else:
        n = sum(1 for line in task_cans if line != "none")
        out.append(f"task cans: {n} open" if n else "task cans: none")
    out.append(f"fill: {text.count(FILL)} placeholders in {target}/can.md; verify refuses the can "
               f"until none is left")
    print("\n".join(out))
    return 0


def resolve_path(value: str, can_dir: str) -> str:
    value = os.path.expanduser(value.strip().strip("`"))
    return value if os.path.isabs(value) else os.path.join(can_dir, value)


def verify_findings(can_dir: str, root: str) -> list[str]:
    try:
        with open(os.path.join(can_dir, "can.md"), encoding="utf-8") as f:
            parsed = parse_can(f.read())
    except FileNotFoundError:
        return ["no can.md"]
    except (OSError, UnicodeDecodeError) as e:
        raise Fault(f"{can_dir}/can.md cannot be read ({e})") from None
    findings = [f"line {n}: not a 'key: value' header line" for n in parsed["bad_header"]]
    for key in HEADER_KEYS:
        values = header_values(parsed, key)
        if not values:
            findings.append(f"the header has no '{key}:' line")
        elif len(values) > 1 and key not in REPEATABLE:
            findings.append(f"the header has {len(values)} '{key}:' lines")
        elif any(not v for v in values):
            findings.append(f"the header's '{key}:' is empty")
    for n, line in enumerate(parsed["lines"], 1):
        if FILL in line:
            findings.append(f"line {n}: a <fill> left: {one_line(line)[:120]}")
    level = (header_values(parsed, "level") or [""])[0]
    if level not in SECTIONS:
        return findings + [f"level is {level!r}, neither task nor agent, so the sections cannot be checked"]
    secs = parsed["sections"]
    findings += [f"'## {name}' appears more than once" for name in sorted(set(parsed["dup_sections"]))]
    for name in SECTIONS[level]:
        if name not in secs:
            findings.append(f"no '## {name}' section")
        elif not any(line.strip() for _, line, _ in secs[name]):
            findings.append(f"'## {name}' is empty: fill it, or write none")
    if level == "task":
        findings += check_worktrees(secs.get("Worktrees", []))
        findings += check_subagents(secs.get("Subagents", []), can_dir)
        findings += check_files(secs.get("Files", []), can_dir)
    else:
        findings += check_task_cans(secs.get("Task cans", []), root)
    return findings


def entries(body, start_key: str) -> list[dict]:
    """`- <start_key>: v` opens an entry; indented `key: v` lines fill it. Fenced lines are skipped."""
    out = []
    for n, line, fenced in body:
        if fenced:
            continue
        m = re.fullmatch(r"- " + re.escape(start_key) + r":\s*(.*)", line.rstrip())
        if m:
            out.append({start_key: m.group(1).strip(), "_line": n})
            continue
        m = re.fullmatch(r"\s+([A-Za-z][A-Za-z ]*?):\s*(.*)", line.rstrip())
        if m and out:
            out[-1].setdefault(m.group(1), m.group(2).strip())
    return out


def stray_bullets(body, section: str, readable) -> list[str]:
    """A top-level bullet verify cannot read would be skipped, so its check would
    pass unseen: each one is a finding. A placeholder line is already one."""
    return [f"line {n}: a '## {section}' line verify cannot read; use the form SKILL.md section 2 gives"
            for n, line, fenced in body
            if not fenced and line.startswith("- ") and FILL not in line and not readable(line.rstrip())]


def check_worktrees(body) -> list[str]:
    findings = stray_bullets(body, "Worktrees", lambda line: line.startswith("- path:"))
    for e in entries(body, "path"):
        path, recorded = e["path"], e.get("HEAD")
        if FILL in path:
            continue
        if not os.path.isdir(path):
            findings.append(f"worktree {path} is missing")
            continue
        top = git_out(path, "rev-parse", "--show-toplevel")
        if not top:
            findings.append(f"worktree {path} is not a git work tree")
            continue
        if recorded is None:
            findings.append(f"worktree {path} has no recorded HEAD line")
            continue
        current = head_of(path)
        if current != recorded:
            findings.append(f"worktree {path}: HEAD moved, {recorded} recorded, {current} now; "
                            f"record the new HEAD or read the log")
    return findings


def check_subagents(body, can_dir: str) -> list[str]:
    findings = stray_bullets(body, "Subagents", lambda line: line.startswith("- id:"))
    for e in entries(body, "id"):
        aid, status, note = e["id"], e.get("status"), e.get("note")
        if status is None:
            findings.append(f"subagent {aid} has no status line")
        elif FILL not in status and not any(status == s or status.startswith(s + " ") for s in STATUSES):
            findings.append(f"subagent {aid}: status {status!r} is not one of {', '.join(STATUSES)}")
        if note is None:
            findings.append(f"subagent {aid} has no note line")
            continue
        if FILL in note:
            continue
        if note == "none" or note.startswith("none "):
            s = status or ""
            if (s == "stopped" or s.startswith("stopped ")) and not s.startswith("stopped without a note"):
                findings.append(f"subagent {aid} is stopped, so its note is the only record of it; "
                                f"name the note")
            continue
        if not os.path.isfile(resolve_path(note.split()[0], can_dir)):
            findings.append(f"subagent {aid}: note {note.split()[0]} is missing")
    return findings


def check_files(body, can_dir: str) -> list[str]:
    findings = stray_bullets(body, "Files", lambda line: " -> " in line or line.endswith("(referenced)"))
    for n, line, fenced in body:
        if fenced or FILL in line:  # a placeholder is already a finding
            continue
        line = line.rstrip()
        if line.startswith("- ") and line.endswith("(referenced)") and " -> " not in line:
            path = line[2:-len("(referenced)")].strip().strip("`")
            if not path:
                findings.append(f"line {n}: a (referenced) bullet that names no path")
            elif not os.path.exists(resolve_path(path, can_dir)):
                findings.append(f"line {n}: {path} (referenced) is missing")
            continue
        if " -> " not in line:
            continue
        dest = line.split(" -> ", 1)[1].split()
        if not dest:
            continue
        if not os.path.exists(resolve_path(dest[0], can_dir)):
            findings.append(f"line {n}: {dest[0].strip('`')} is missing")
    return findings


def check_task_cans(body, root: str) -> list[str]:
    findings, root_real = [], os.path.realpath(root)
    for n, line, fenced in body:
        m = re.match(r"- `?([^`\s:,]+)", line)
        if fenced or not m or m.group(1) == "none":
            continue
        tok = m.group(1)
        if "/" in tok:
            real = os.path.realpath(os.path.expanduser(tok))
            if os.path.dirname(real) != root_real:
                findings.append(f"line {n}: {tok} is not a can in {root_real}")
                continue
            tok = os.path.basename(real)
        if not CAN_NAME_RE.fullmatch(tok):
            findings.append(f"line {n}: {tok!r} is not a can name")
        elif not os.path.isfile(os.path.join(root_real, tok, "can.md")):
            findings.append(f"line {n}: names the task can {tok}, which does not exist")
    return findings


def cmd_verify(arg: str) -> int:
    root = cans_root()
    can_dir, _ = resolve_can(arg, root)
    findings = verify_findings(can_dir, root)
    if findings:
        print("\n".join([f"INCOMPLETE {can_dir}"] + [f"- {f}" for f in findings]))
        return 1
    print(f"VERIFIED {can_dir}")
    return 0


def cmd_list(address: Optional[str]) -> int:
    if address is not None and not ADDRESS_RE.fullmatch(address):
        raise Refused(f"--waiting-on {address!r} is not an address (<transport>:<kind>:<conversation>"
                      f"[:<thread>])")
    root = cans_root()
    root_real = os.path.realpath(root)
    out = []
    for name, info in open_cans(root):
        path = os.path.join(root_real, name)
        if isinstance(info, NoVerdict):
            out.append(f"CAN {path} | NO VERDICT: {info.why}")  # cannot be excluded by a filter
            continue
        if address is not None and not waits_on(info["waiting on"], address):
            continue
        waiting = " / ".join(info["waiting on"]) or "?"
        out.append(f"CAN {path} | {info['level']} | {info['created']} | waiting on: {waiting} "
                   f"| why: {info['why']}")
    print("\n".join(out) if out else "NONE")
    return 0


def cmd_close(arg: str, outcome: str, note: Optional[str]) -> int:
    root = cans_root()
    can_dir, name = resolve_can(arg, root)
    root_real = os.path.dirname(can_dir)
    tomb = os.path.join(root_real, f".closing-{name}-{secrets.token_hex(4)}")
    try:
        os.rename(can_dir, tomb)  # atomic: of two closes, one finds nothing
    except FileNotFoundError:
        raise Refused(f"no can at {can_dir}: closed by another close") from None
    except OSError as e:
        raise Fault(f"{can_dir} cannot be moved aside ({e.strerror}); nothing was closed") from None
    line = f"{iso_minute(now_utc())} {name} {outcome} {one_line(note or '') or '-'}\n"
    log = os.path.join(root_real, CLOSED_LOG)
    try:
        fd = os.open(log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as e:
        raise Fault(f"{log} cannot be appended ({e.strerror}); the can is at {tomb}, not closed in "
                    f"the log") from None
    try:
        shutil.rmtree(tomb)
    except OSError as e:
        raise Fault(f"closed in the log, but {tomb} could not be removed ({e.strerror})") from None
    print(f"CLOSED {name} {outcome}")
    return 0


# ---------------------------------------------------------------------- main

class _Parser(argparse.ArgumentParser):
    def error(self, message):  # a usage error is a refusal, in the refusal's own words
        self.print_usage(sys.stderr)
        print(f"refusing: {message}", file=sys.stderr)
        sys.exit(2)


def _parser() -> argparse.ArgumentParser:
    p = _Parser(prog="can.py", description="Create, verify, list and close cans.")
    sub = p.add_subparsers(dest="mode", required=True)
    n = sub.add_parser("new", help="create a can and print CAN <dir>")
    n.add_argument("slug")
    n.add_argument("--level", required=True, choices=("task", "agent"))
    n.add_argument("--dir", dest="dir_arg")
    n.add_argument("--worktree", action="append", default=[])
    v = sub.add_parser("verify", help="VERIFIED, or INCOMPLETE with one line per finding")
    v.add_argument("dir")
    li = sub.add_parser("list", help="one line per open can, or NONE")
    li.add_argument("--waiting-on", dest="waiting_on")
    c = sub.add_parser("close", help="log the can in closed.log and remove it")
    c.add_argument("dir")
    c.add_argument("--outcome", required=True, choices=OUTCOMES)
    c.add_argument("--note")
    return p


def main(argv: Optional[list] = None) -> int:
    args = _parser().parse_args(argv)  # a usage error exits 2 from here
    try:
        if args.mode == "new":
            return cmd_new(args.slug, args.level, args.dir_arg, args.worktree)
        if args.mode == "verify":
            return cmd_verify(args.dir)
        if args.mode == "list":
            return cmd_list(args.waiting_on)
        return cmd_close(args.dir, args.outcome, args.note)
    except Refused as e:
        print(f"refusing: {e}", file=sys.stderr)
        return 2
    except Fault as e:
        print(f"NO VERDICT: {e}", file=sys.stderr)
        return 3
    except Exception as e:  # noqa: BLE001 - a crash must never read as INCOMPLETE (see the header)
        print(f"NO VERDICT: can.py {args.mode} crashed: {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
