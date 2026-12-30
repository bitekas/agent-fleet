"""What others already know, as rows for store.py: Git, GitHub, the ledger of the account switches, the agents' lists of what they
wait for, and their own logs.

Nothing here knows the database, and nothing here writes. The hourly copy in process_statistics.py asks one reader after the other
and saves what each gives.

EVERYTHING THESE READ WAS WRITTEN BY SOMEBODY ELSE: a commit's first line, a name in a file, an agent's log. So none of it is run,
none of it becomes part of a command, and only what has the form of a name, a time or a number leaves this file. An error never says
what stood there. What cannot be read is counted or named, because a source that is silently skipped looks like "nothing happened".
"""
import json
import re
import subprocess
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from fleetlib import FleetError

UTC = timezone.utc
STAMP = "%Y-%m-%d %H:%M:%S"
ANSWER_SECS = 60        # for one answer of GitHub
AT_ONCE = 500           # commits whose files Git lists in one call: all of a long history would be one text of 100 MB
LONGEST = 64 * 2**20    # bytes of a line in a log; a longer one is passed over and not held in memory
FINE = 2**20            # bytes: a place in a log is found to about this
REPEATED = 16 * 2**20   # bytes: after a summary a log holds a piece of older lines once more, with their old times. The longest seen: 9 MB
PAUSE = timedelta(minutes=5)        # an agent whose log says nothing for longer was not at work
VISIT = timedelta(minutes=1)        # and one who names another folder for less went on with its own

# "penetration testing" is the tests of the security review. The word stands in the installs' settings, and one that isn't here stops their copy.
KINDS = ("implementation", "penetration testing", "e2e tests", "unit tests", "documents and plans", "not counted")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,39}")
KIND_OF_AGENT = re.compile(r"[A-Za-z0-9][\w:. -]{0,59}")
WORDS = re.compile(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*")
CHANGED = re.compile(r"\n?(\d+|-)\t(\d+|-)\t(.*)", re.S)
WHEN = re.compile(rb'"timestamp":\s?"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)')
ROW_TIME = re.compile(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?:-(\d\d:\d\d))?Z")
ACCOUNT = re.compile(r"([\w.+-]+)@")
MESSAGE_TIME = re.compile(r"(?:/p|[:=])(1\d{9})\.?\d{6}(?!\d)")        # in the address of a chat message
# What a line can raise when its form is not the one we know. It costs only itself: it stays in its log, so whoever stops at it stops there every hour.
ODD_LINE = (ValueError, LookupError, TypeError, AttributeError, OverflowError, RecursionError)
USED_UP = re.compile(r"You['\u2019]ve (?:hit|reached) your")


class NoAnswer(FleetError):
    """A source that did not answer, or in a form that is not known."""


def stamp(t):
    return t.strftime(STAMP)


def utc(text):
    """A time as others write it, as ours."""
    return stamp(datetime.fromisoformat(text).astimezone(UTC))


# ------------------------------------------------------------------ Git: what landed. `ask` is Git in one repository

def fetched(ask, branch):
    """The newest state of a branch like `origin/main`, under a name of its own: the agent whose repository this is may be in the
    middle of something, and its own `origin/main` never moves under its hands."""
    remote, _, name = branch.partition("/")
    mine = f"refs/process-statistics/{branch}"
    ask("-c", "gc.auto=0", "-c", "maintenance.auto=false", "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--refmap=", remote,
        f"+refs/heads/{name}:{mine}", GIT_TERMINAL_PROMPT="0")
    return mine


def landed_lines(ask, branch, known, agents, codes, kinds, subject_pattern):
    """The rows of every commit of the branch that is not known yet, a list for each portion, without the merges: what they bring was counted where it was
    made. In portions, so that the past of a large repository is not one text. A commit has a row also when nothing in it counts:
    without one it would be asked for again every hour."""
    todo = [c for c in ask("rev-list", "--reverse", "--no-merges", branch).split() if c not in known]
    for n in range(0, len(todo), AT_ONCE):
        told = ask("log", "--no-walk=unsorted", "--stdin", "-z", "--numstat", "-M", "--format=%H%x00%ct%x00%an%x00%s", given="\n".join(todo[n:n + AT_ONCE]).encode())
        parts, rows = iter([*told.split("\0"), ""]), []
        commit = next(parts)
        while commit:
            made, author, subject = int(next(parts)), next(parts), next(parts)
            lines = {}
            while m := CHANGED.match(part := next(parts, "")):
                added, removed, path = m.groups()
                if not path:                        # it was moved: the old name and the new one follow
                    _, path = next(parts), next(parts)
                if added != "-":
                    kind = next((k["kind"] for k in kinds if re.search(k["pattern"], path)), KINDS[0])
                    lines[kind] = [a + int(b) for a, b in zip(lines.get(kind, (0, 0)), (added, removed))]
            named = [c for c in dict.fromkeys(w.upper() for w in WORDS.findall(subject)) if c in codes]
            for kind, (added, removed) in (lines or {KINDS[-1]: (0, 0)}).items():
                rows.append({"git_commit": commit, "committed_at": stamp(datetime.fromtimestamp(made, UTC)), "agent": made_by(subject, author, agents, subject_pattern),
                             "ticket_codes": ", ".join(named) or None, "kind": kind, "lines_added": added, "lines_removed": removed})
            commit = part
        yield rows


def made_by(subject, author, agents, subject_pattern):
    """The agent who made a commit: the name at the beginning of its first line, else its author. One agent may commit under a
    person's name, and then only the first line says it. Anybody else, a person or a program, is no agent: None."""
    said = subject_pattern and re.search(subject_pattern, subject)
    for name in ((said[1] or "") if said else "", author):
        if name.lower() in agents:
            return name.lower()
    return None


def own_commits(ask, commit, base_commit):
    """The commits on the branch's own line between two that a step saved. Not all that lie between them: every branch takes in the
    main one before it lands, and with it the work of everybody else. The line itself is not enough either: a branch that was only
    moved forward runs through what others landed, so the caller keeps what the work's own agent made."""
    return ask("rev-list", "--first-parent", "--no-merges", commit, f"^{base_commit}").split()


# ------------------------------------------------------------------ GitHub: what was deployed

def github(folder, path):
    """GitHub's answer to one question about the repository of this folder. It only ever reads."""
    try:
        p = subprocess.run(["gh", "api", "--method", "GET", path], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=ANSWER_SECS)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise NoAnswer(f"GitHub did not answer ({type(e).__name__})") from None
    if p.returncode:
        status = re.search(rb"\(HTTP (\d{3})\)", p.stderr)
        raise NoAnswer("GitHub did not answer (" + (f"HTTP {status[1].decode()}" if status else f"gh ended with {p.returncode}") + ")")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise NoAnswer("GitHub answered with something else than JSON") from None


def listed(folder, path, key):
    found, page = [], 1
    while True:
        here = github(folder, f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")[key]
        found += here
        if len(here) < 100:
            return found
        page += 1


def server_releases(folder, ask, cfg, known, since=None):
    """The commits that reached the live server and are not known yet, each with the end of its first green deploy. A run counts by
    the job that deploys the server and not by its own end: another job of it can fail. Every attempt is asked for, and every event:
    a deploy that somebody started by hand is one too."""
    found = {}
    try:
        begun = f"&created=%3E%3D{since}" if since else ""
        for run in listed(folder, f"repos/{{owner}}/{{repo}}/actions/workflows/{quote(cfg['workflow'], safe='')}/runs?branch={quote(cfg['branch'].partition('/')[2], safe='')}{begun}", "workflow_runs"):
            if run["head_sha"] in known or not re.fullmatch(r"[0-9a-f]{40}", run["head_sha"]):
                continue
            for job in listed(folder, f"repos/{{owner}}/{{repo}}/actions/runs/{int(run['id'])}/jobs?filter=all", "jobs"):
                if job["name"] == cfg["job"] and job["conclusion"] == "success":
                    found.setdefault(run["head_sha"], []).append((utc(job["completed_at"]), str(run["html_url"])))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise NoAnswer("GitHub answered in a form that is not known") from None
    rows = []
    for commit, deploys in found.items():
        at, link = min(deploys)
        rows.append({"git_commit": commit, "server_live_at": at, "link": link if link.startswith("https://") and len(link) < 300 else None, **version_at(ask, commit, cfg)})
    return sorted(rows, key=lambda r: r["server_live_at"])


def version_at(ask, commit, cfg):
    """The version that stands in the version file of that commit, and the release's name."""
    try:
        told = json.loads(ask("show", f"{commit}:{cfg['version_file']}"))
        version, name = (cfg[k].format_map(told) for k in ("version", "name"))
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, AttributeError, TypeError):
        version = name = ""
    return {"version": version if NAME.fullmatch(version) else None, "name": name if NAME.fullmatch(name) else commit[:9]}


# ------------------------------------------------------------------ the ledger of the account switches

def account_switches(file, agents, since):
    """([rows], how many of the last days have a time that cannot be read). A row of the ledger is a switch when it names two accounts that differ. The
    account itself never leaves this function. A second row with the account the agent already had is the same switch, written down twice."""
    rows, unread, now_has = [], [], {}
    for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
        cells = cells_of(line)
        if len(cells) < 4 or cells[1].lower() not in agents:
            continue
        old, new = ACCOUNT.match(cells[2]), ACCOUNT.match(cells[3])
        if not new or old and old[1] == new[1] or not old and not cells[2].lower().startswith("none"):
            continue
        m = ROW_TIME.match(cells[0])
        try:
            at = datetime.strptime(f"{m[1]} {m[3] or m[2]}", "%Y-%m-%d %H:%M")          # of two times the later one: then it went on
        except (TypeError, ValueError):         # it has not the form of a time, or there is no such time
            unread.append(cells[0][:10])
            continue
        if m[3] and m[3] < m[2]:
            at += timedelta(days=1)
        rows.append((at, cells[1].lower(), new[1]))
    found = []
    for at, agent, new in sorted(rows):
        if now_has.get(agent) != new:
            found.append({"agent": agent, "switched_at": stamp(at)})
        now_has[agent] = new
    return found, sum(day >= since[:10] for day in unread)


# ------------------------------------------------------------------ the agents' lists of what they wait for

def cells_of(line):
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip())[1:-1]] if line.lstrip().startswith("|") else []


def waiting_for(file, codes, people):
    """({(ticket, whom): when that was asked, or None}, [why a row is left out, for each such row]), from an agent's blockers.md.
    `people` gives for each name whom it means. An agent deletes a row with its answer, so a list that cannot be read as a whole says
    nothing about any of them: it is being written right now, or somebody broke it."""
    lines = iter(file.read_text(encoding="utf-8").splitlines())
    head = next(([c.lower() for c in cells] for line in lines if (cells := cells_of(line))), [])
    if not {"expected", "from", "why", "where"} <= {*head} or not all(re.fullmatch(":?-+:?", c) for c in cells_of(next(lines, "")) or ["none"]):
        raise NoAnswer(f"{file} has no table with the columns that the agent skill gives it")
    found, others = {}, []
    for line in lines:
        cells = cells_of(line)
        if not cells:
            break
        if len(cells) != len(head):
            raise NoAnswer(f"{file} has a row with {len(cells)} cells under a head with {len(head)}")
        row = dict(zip(head, cells))
        name = re.sub(r"\([^)]*\)", " ", row["from"])         # "Cleo (through ben)" is Cleo
        whom = {key for one, key in people.items() if re.search(rf"(?<![\w-]){re.escape(one)}(?![\w-])", name, re.I)}
        # The first cell that names a ticket counts: the reason often names others too, "because 7F4 needs it".
        named = next(filter(None, ({w.upper() for w in WORDS.findall(row[c])} & codes for c in ("expected", "why", "where"))), set())
        if len(named) != 1 or len(whom) != 1:       # of two nobody can tell which one waits
            others.append("two tickets" if named else "no ticket") if len(named) != 1 else others.append("two people" if whom else "nobody we know")
            continue
        asked = [stamp(datetime.fromtimestamp(int(t), UTC)) for t in MESSAGE_TIME.findall(row["where"])]
        key = (*named, *whom)
        found[key] = min(filter(None, (found.get(key), *asked)), default=None)
    return found, others


# ------------------------------------------------------------------ the agents' logs

def main_logs(root, agent):
    """The logs of the agent itself, without those of its subagents."""
    return sorted((root / agent / ".claude/projects").glob("*/*.jsonl"))


def subagent_logs(root):
    """{subagent: its log}"""
    return {log.stem.removeprefix("agent-"): log for log in root.glob("*/.claude/projects/*/*/subagents/agent-*.jsonl")}


def written_at(line):
    m = WHEN.search(line)
    try:
        return m and datetime.fromisoformat(m[1].decode()).replace(tzinfo=UTC)
    except ValueError:
        return None         # there is no such time


def place_of(f, since):
    """Where in an open log the lines from `since` on begin, or a little before. Logs are large, some over a GB, so it halves its way
    there and does not read them from the beginning every hour. Halving alone can end too late: where it looks into a piece of
    repeated lines, their old times say "further on", and new lines before that piece would be passed over without a word. So it
    goes back again as long as there are new ones before the place it found."""
    begins = f"{since:%Y-%m-%dT%H:%M:%S}".encode()
    low, high = 0, f.seek(0, 2)
    while high - low > FINE:
        middle = (low + high) // 2
        f.seek(middle)
        f.readline(LONGEST)
        at = None
        while at is None and f.tell() < high and (line := f.readline(LONGEST)):
            at = WHEN.search(line)
        low, high = (middle, high) if at and at[1] < begins else (low, middle)
    while low:
        before = max(low - REPEATED, 0)
        f.seek(before)
        if all(m[1] < begins for m in WHEN.finditer(f.read(low - before))):
            break
        low = before
    return low


def lines_of(log, since=None):
    """The lines of a log, those from `since` on and some older ones. One that is still being written is left for the next time."""
    with log.open("rb") as f:
        begin = place_of(f, since) if since else 0
        f.seek(begin)
        if begin:
            f.readline(LONGEST)
        while line := f.readline(LONGEST):
            whole = line.endswith(b"\n")
            while line and not line.endswith(b"\n"):
                line = f.readline(LONGEST)
            if whole:
                yield line


def begins_at(log):
    """The first time that stands in a log, or None."""
    return next(filter(None, map(written_at, lines_of(log))), None)


def standstills(logs, since=None):
    """([(when the account was used up, when the agent went on or None)], how many answers said it in words that are not known). The
    agent went on with its next real answer. `since` has to lie outside of a standstill, or that one would seem to begin there."""
    answers, unknown = [], 0
    for log in logs:
        for line in lines_of(log, since):
            if b'"assistant"' not in line:
                continue
            try:
                r = json.loads(line)
                if r["type"] != "assistant":
                    continue
                at, message = datetime.fromisoformat(r["timestamp"]).astimezone(UTC).replace(microsecond=0), r["message"]
                if since and at < since:
                    continue
                if not r.get("isApiErrorMessage"):
                    if message.get("model") != "<synthetic>":           # the harness wrote it, and nobody answered
                        answers.append((at, False))
                elif r.get("error") == "rate_limit":
                    if USED_UP.match("".join(p.get("text", "") for p in message["content"] if isinstance(p, dict))):
                        answers.append((at, True))
                    else:
                        unknown += 1
            except ODD_LINE:
                continue
    found, stands_since = [], None
    for at, used_up in sorted(answers):
        if used_up and stands_since is None:
            stands_since = at
        elif not used_up and stands_since is not None:
            found.append((stands_since, at))
            stands_since = None
    return found + ([(stands_since, None)] if stands_since else []), unknown


def kind_of_agent(log):
    """What kind of agent a subagent is, or None. It stands beside its log."""
    try:
        kind = json.loads(log.with_name(log.stem + ".meta.json").read_text(encoding="utf-8"))["agentType"]
        return kind if KIND_OF_AGENT.fullmatch(kind) else None
    except (OSError, *ODD_LINE):
        return None


def written_by(content):
    """Every text that an agent wrote itself: its words, and what it gave to its tools."""
    if isinstance(content, str):
        yield content
    elif isinstance(content, dict):
        for name, value in content.items():
            if name not in ("id", "type", "signature"):
                yield from written_by(value)
    elif isinstance(content, list):
        for part in content:
            yield from written_by(part)


def working_times(log, since, folders, is_folder):
    """[(folder or None, from, to)]: when this agent worked, and for which folder. Agents write out whole paths, so a log names its
    folder again and again, and a minute belongs to the folder named last. `folders` finds paths, as (agent, folder), and
    `is_folder` says whether there is such a one: our texts are full of examples.
    A line that names the folder the agent is in moves it nowhere, also when it names others. A visit of less than VISIT belongs to
    the folder before it, the time before the first folder to the first, and a pause of more than PAUSE to none."""
    points = []
    for line in lines_of(log, since):
        at = written_at(line)
        if at is None or at < since:
            continue
        named = []
        if b'"assistant"' in line and b"/workspaces/" in line:
            try:
                r = json.loads(line)
                if r["type"] == "assistant":
                    named = [f for text in written_by(r["message"]["content"]) for a, n in folders.findall(text) if is_folder(f := f"{a}/{n.rstrip('.')}")]
            except ODD_LINE:
                pass
        points.append((at, named))
    points.sort(key=lambda p: p[0])
    moves = []
    for at, named in points:
        if named and (not moves or moves[-1][1] not in named):
            moves.append((at, named[-1]))
    kept = []
    for (at, folder), (until, _) in zip(moves, [*moves[1:], (points[-1][0], None)]) if moves else ():
        if not kept or until - at >= VISIT and folder != kept[-1][1]:
            kept.append((at, folder))
    begins, rows = [at for at, _ in kept], []
    for (at, _), (until, _) in zip(points, points[1:]):
        if at == until or until - at > PAUSE:
            continue
        folder = kept[max(bisect_right(begins, at) - 1, 0)][1] if kept else None
        if rows and rows[-1][0] == folder and rows[-1][2] == at:
            rows[-1][2] = until
        else:
            rows.append([folder, at, until])
    return [tuple(r) for r in rows]
