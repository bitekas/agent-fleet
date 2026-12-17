"""What an opencode agent's home needs at each start: the opencode config, the
rendered charters, the skills tree and the agent's shell environment.

The session supervisor (`agent-daemons.py opencode`) calls render() once at
every start and render_skills() again every 300 s. Every agent-home path comes
from fleetlib.opencode.paths(home); this module builds none itself.

    render(home, agent, fleet, project_dir, model, port, *, variant=None,
           overlay=None, subagents=True, login_path=None) -> list[str]
    render_skills(sources, dest) -> list[str]
    write_shell_env(path, environ, login_path, port, credential_names) -> bool

What holds for every write, and why:
  * A file is written only when its bytes or its mode (always 0600) differ, so a
    second call changes nothing and returns [] (or False). The supervisor logs
    what changed; a renderer that rewrote everything would hide the one change
    that matters in noise.
  * Every write is a temporary file made with O_EXCL in the same directory,
    then os.replace. A reader (opencode, the wrapper) sees the old file or the
    new one, never half of one, and a temporary name can never be a symlink
    someone planted: a fixed name like `<file>.tmp` would be opened through it.
  * Nothing follows a symlink inside the directories this module owns (the
    skills tree, the agents directory, the config and shell-env files). An
    entry that is a symlink where a file or a real directory belongs is
    unlinked and replaced; a write never lands outside the agent's state.
  * render() checks every input and parses every charter BEFORE its first
    write: a refusal leaves the home exactly as it was.

Refusals: RenderRefused (exit 2, the unit's RestartPreventExitStatus) for input
the unit or the agent's checkout got wrong - it is a fleetlib.Refused AND a
ValueError, the type design 3.4 names for a variant typo; EnvironmentFault
(exit 3) when the fleet checkout or the host cannot supply what is needed (a
missing or malformed models.json, no login PATH, no passwd entry).

The charter frontmatter parser reads the YAML subset the fleet's frontmatter
uses (the same subset tests/gates/gates.py's frontmatter gate reads): top-level
`key: scalar`, `key: >` / `|` blocks, and `key:` followed by `  - item` lines.
Anything else is a ValueError, never a guess.
"""

import json
import os
import pwd
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from . import EnvironmentFault, Refused
from .opencode import paths as opencode_paths
from .paths import AGENT_NAME


class RenderRefused(Refused, ValueError):
    """render() refuses its input and wrote nothing (exit 2)."""


# The unit's FLEET_OPENCODE_MODEL and FLEET_OPENCODE_VARIANT (design 3.1, 3.4).
MODEL = re.compile(r"[a-z0-9-]+/[A-Za-z0-9._:-]+")
VARIANT = re.compile(r"[a-z]+")

# opencode's built-in agents: what GET /api/agent lists with no charter rendered
# (opencode 2.5.1). A charter with one of these names would replace the built-in.
BUILTIN_AGENTS = frozenset({"build", "compaction", "explore", "general", "plan", "summary", "title"})

# The config's permission rules: allow everything, then deny the two actions an
# unattended agent must not have (design 3.4). `question` would block the
# session on a person; `execute` is Code Mode, which runs inside the server
# process that holds the provider key and the server password.
PERMISSIONS = (
    {"action": "*", "resource": "*", "effect": "allow"},
    {"action": "question", "resource": "*", "effect": "deny"},
    {"action": "execute", "resource": "*", "effect": "deny"},
)

SKILLS_PARAGRAPH = "Skills this charter names: {} - load each with the skill tool before the work it covers."

# The skills tree: the literal opencode never substitutes, and how deep below a
# skill directory a *.md is read for it. SKILL.md is depth 1. The bound keeps a
# skill's node_modules or browser download (hundreds of MB) out of the scan.
SKILL_DIR_VAR = b"${CLAUDE_SKILL_DIR}"
SKILL_SCAN_DEPTH = 3

# Removed from the agent's shell environment besides the credential names and
# every OPENCODE_* name: systemd's per-process bookkeeping, which describes the
# supervisor and is wrong in every shell the model starts.
SHELL_ENV_REMOVED = frozenset({
    "INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "MANAGERPID", "SYSTEMD_EXEC_PID",
    "LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES",
})
# The names the wrapper accepts (systemd/opencode/shell/bash refuses any other
# record and exits 126, which would take the agent's whole shell down).
SHELL_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

LOGIN_PATH_MARK = "FLEET-LOGIN-PATH-c41e"


def _log(message):
    print(f"opencode_home: {message}", file=sys.stderr, flush=True)


# ------------------------------------------------------------------ the fleet

def pin_dir(fleet):
    """<fleet>/systemd/opencode: the pin, models.json and the shell wrapper."""
    return Path(fleet) / "systemd" / "opencode"


def declared_model(fleet, model):
    """The `models.json` entry for `model` ("<provider>/<id>"), or None when the
    file does not declare it. A missing or malformed file is the fleet checkout's
    fault (EnvironmentFault): the file ships with every release that ships this
    module, and without it a variant typo would reach the model unchecked."""
    path = pin_dir(fleet) / "models.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise EnvironmentFault(f"cannot read the declared models {path}: {e.strerror}") from None
    except ValueError as e:
        raise EnvironmentFault(f"the declared models {path} are not JSON: {e}") from None
    if not isinstance(data, dict):
        raise EnvironmentFault(f"the declared models {path} are not one JSON object")
    entry = data.get(model)
    if entry is not None and not isinstance(entry, dict):
        raise EnvironmentFault(f"the entry {model!r} of {path} is not an object")
    return entry


# ------------------------------------------------------- the agent's environment

def read_login_path(timeout=30):
    """The agents user's login PATH: the PATH `/bin/bash -lc` ends up with, which
    is what a Claude agent's commands run under (its unit starts its session
    through `/bin/bash -lc`). The value is printed between two marks, so a
    login profile that writes to stdout cannot leak its text into the PATH."""
    mark = LOGIN_PATH_MARK
    try:
        r = subprocess.run(["/bin/bash", "-lc", f'printf "%s%s%s" {mark} "$PATH" {mark}'],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise EnvironmentFault(f"cannot read the login PATH from /bin/bash -lc: {e}") from None
    parts = os.fsdecode(r.stdout).split(mark)
    if r.returncode != 0 or len(parts) != 3 or not parts[1]:
        err = os.fsdecode(r.stderr).strip()[:200]
        raise EnvironmentFault(f"/bin/bash -lc printed no login PATH (exit {r.returncode}"
                               + (f": {err}" if err else "") + ")")
    return parts[1]


def credential_names(path):
    """The variable names of a credential file, never its values. Lines are
    `NAME=value`, read as systemd's EnvironmentFile= reads them: blank lines and
    lines starting with `#` or `;` are skipped, and a leading `export ` is
    dropped (removing one name too many from a shell environment costs nothing;
    one too few leaks a key). A file that cannot be read is a refusal, because
    without its names the shell environment cannot be scrubbed."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="surrogateescape")
    except OSError as e:
        raise RenderRefused(f"cannot read the credential file {path}: {e.strerror}") from None
    names = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in "#;" or "=" not in line:
            continue
        name = line.split("=", 1)[0].strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        if name:
            names.append(name)
    return names


def _port(port):
    try:
        if isinstance(port, bool):
            raise ValueError
        value = int(port)
    except (TypeError, ValueError):
        raise RenderRefused(f"the port {port!r} is not an integer") from None
    if not 1024 <= value <= 65535:
        raise RenderRefused(f"the port {value} is outside 1024-65535")
    return value


def _check_login_path(value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise RenderRefused("the login PATH is empty or not a string")


def _passwd_home():
    try:
        return pwd.getpwuid(os.getuid()).pw_dir
    except KeyError:
        raise EnvironmentFault(f"uid {os.getuid()} has no passwd entry, so the agent's shell has no HOME") from None


def write_shell_env(path, environ, login_path, port, credential_names):
    """Write the agent's shell environment to `path`: NUL-terminated `NAME=value`
    records, sorted by name, mode 0600 (design 3.4). It is `environ` (the
    supervisor's own: the unit's Environment= lines plus the credential file
    systemd loaded) with SHELL_ENV_REMOVED, every OPENCODE_* name and every
    name in `credential_names` removed; PATH replaced by `login_path`; HOME the
    agents user's passwd home, never the agent home (git, gh, ssh and the fleet
    host config live under it); and FLEET_OPENCODE_URL added. A name the
    wrapper would refuse is left out and logged. Returns whether it wrote."""
    _check_login_path(login_path)
    drop = SHELL_ENV_REMOVED | set(credential_names)
    env = {k: v for k, v in environ.items() if k not in drop and not k.startswith("OPENCODE_")}
    env["PATH"] = login_path
    env["HOME"] = _passwd_home()
    env["FLEET_OPENCODE_URL"] = f"http://127.0.0.1:{_port(port)}"
    odd = sorted(k for k in env if not SHELL_NAME.fullmatch(k))
    if odd:
        _log(f"left out of the shell environment, not shell names: {' '.join(odd)}")
    data = b"".join(os.fsencode(k) + b"=" + os.fsencode(env[k]) + b"\0"
                    for k in sorted(env) if SHELL_NAME.fullmatch(k))
    return _write(path, data)


# --------------------------------------------------------------- the charters

_KEY_LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?:[ ]+(.*?))?[ ]*$")
_BLOCK = re.compile(r"[>|][+-]?")


def _scalar(val, where):
    if not val:
        raise ValueError(f"{where}: an empty list item")
    if val.startswith('"'):
        try:
            out = json.loads(val)
        except ValueError:
            out = None
        if not isinstance(out, str):
            raise ValueError(f"{where}: a double-quoted scalar the parser cannot read")
        return out
    if val.startswith("'"):
        if len(val) < 2 or not val.endswith("'") or "'" in val[1:-1].replace("''", ""):
            raise ValueError(f"{where}: a single-quoted scalar the parser cannot read")
        return val[1:-1].replace("''", "'")
    if val[0] in "[]{}&*!%@`|>#,?:-" and not re.match(r"-?[0-9]", val):
        raise ValueError(f"{where}: a value starting with {val[0]!r} is outside the subset the parser reads")
    if ": " in val or val.endswith(":"):
        raise ValueError(f"{where}: a plain scalar holding ': ', which YAML reads as a mapping")
    if " #" in val:
        raise ValueError(f"{where}: a plain scalar holding ' #', which YAML reads as a comment")
    return val


def parse_frontmatter(text):
    """(frontmatter dict, body) of a charter or skill file. The body is every
    character after the closing `---` line, so writing it back reproduces the
    source exactly. Raises ValueError, naming the line, for anything outside
    the subset; a block or quoted value is unfolded, a list is a list of str."""
    lines = text.split("\n")
    if lines[0] != "---":
        raise ValueError("line 1: the frontmatter must open with '---'")
    try:
        end = lines.index("---", 1)
    except ValueError:
        raise ValueError("the frontmatter is never closed by a '---' line") from None
    out, i = {}, 1
    while i < end:
        line, where = lines[i], f"line {i + 1}"
        if "\t" in line[:len(line) - len(line.lstrip())]:
            raise ValueError(f"{where}: a tab in the indentation")
        if not line.strip() or line.startswith("#"):
            i += 1
            continue
        m = _KEY_LINE.fullmatch(line)
        if not m:
            raise ValueError(f"{where}: not a top-level 'key: value' line")
        key, val = m.group(1), m.group(2) or ""
        if key in out:
            raise ValueError(f"{where}: the key {key!r} again")
        i += 1
        body = []
        while i < end and (not lines[i].strip() or lines[i][0] == " "):
            body.append(lines[i])
            i += 1
        while body and not body[-1].strip():
            body.pop()
        if _BLOCK.fullmatch(val):
            if not body:
                raise ValueError(f"{where}: the block scalar {key!r} has no content")
            indent = len(body[0]) - len(body[0].lstrip(" "))
            if any(b.strip() and len(b) - len(b.lstrip(" ")) < indent for b in body):
                raise ValueError(f"{where}: the block scalar {key!r} is less indented than its first line")
            out[key] = (" " if val[0] == ">" else "\n").join(b[indent:] for b in body).strip()
        elif val:
            if body:
                raise ValueError(f"{where}: the plain scalar {key!r} continues on the next line")
            out[key] = _scalar(val, where)
        else:
            items = [re.fullmatch(r" +- (.+)", b) for b in body if b.strip()]
            if not all(items):
                raise ValueError(f"{where}: {key!r} is followed by something other than '- item' lines")
            out[key] = [_scalar(it.group(1).strip(), where) for it in items] if items else None
    return out, "\n".join(lines[end + 1:])


def _yaml_json_string(text):
    """`text` as a JSON string that is also a YAML double-quoted scalar on one
    line: every character that is not printable is escaped, so no YAML parser
    reads a line break or a forbidden control character in it."""
    return "".join(c if c.isprintable() else json.dumps(c)[1:-1] for c in json.dumps(text, ensure_ascii=False))


def render_charter(source_text, mode, model_ref):
    """The opencode form of one charter (design 3.4): frontmatter with exactly
    `description` (folded to one line, a JSON string), `mode` and `model` (a
    flow mapping), then the source body byte for byte, then the skills
    paragraph when the source has a `skills:` list. Raises ValueError for a
    charter the parser cannot read or one with no description."""
    fm, body = parse_frontmatter(source_text)
    description = fm.get("description")
    description = " ".join(description.split()) if isinstance(description, str) else ""
    if not description:
        raise ValueError("no non-empty 'description'")
    head = "\n".join(["---", f"description: {_yaml_json_string(description)}", f"mode: {mode}",
                      f"model: {json.dumps(model_ref)}", "---", ""])
    out = head + body
    skills = fm.get("skills")
    if isinstance(skills, list) and skills:
        if not out.endswith("\n"):
            out += "\n"
        out += "\n" + SKILLS_PARAGRAPH.format(", ".join(f"`{s}`" for s in skills)) + "\n"
    elif skills is not None and not isinstance(skills, list):
        _log(f"'skills' is not a list, so no skills paragraph: {skills!r}")
    return fm, out.encode("utf-8")


def _charters(agents_src, agent, model_ref, subagents):
    """({output file name: bytes}, the own charter's frontmatter). Parses only;
    writes nothing. The own charter missing, unreadable or named after a
    built-in agent is a refusal; any other charter in that state is skipped
    with a log line."""
    own = agents_src / f"{agent}.md"
    if agent in BUILTIN_AGENTS:
        raise RenderRefused(f"the agent name {agent!r} is one of opencode's built-in agents")
    wanted, own_fm = {}, None
    sources = sorted(agents_src.glob("*.md")) if agents_src.is_dir() else []
    for src in sources:
        name, is_own = src.stem, src.stem == agent
        if not (is_own or subagents):
            continue
        if name in BUILTIN_AGENTS:
            _log(f"charter {src} skipped: {name!r} is one of opencode's built-in agents")
            continue
        try:
            fm, data = render_charter(src.read_bytes().decode("utf-8"), "primary" if is_own else "subagent",
                                      model_ref)
        except (OSError, UnicodeDecodeError, ValueError) as e:
            if is_own:
                raise RenderRefused(f"the agent's own charter {src} cannot be rendered: {e}") from None
            _log(f"charter {src} skipped: {e}")
            continue
        wanted[f"{name}.md"] = data
        if is_own:
            own_fm = fm
    if own_fm is None:
        raise RenderRefused(f"the agent's own charter {own} is missing")
    return wanted, own_fm


# ------------------------------------------------------------------ render()

def _split_model(model):
    if not isinstance(model, str) or not MODEL.fullmatch(model):
        raise RenderRefused(f"the model {model!r} is not <provider>/<model id>")
    return model.split("/", 1)


def _project(home, project_dir):
    rel = PurePosixPath(str(project_dir))
    if not str(project_dir) or rel.is_absolute() or ".." in rel.parts or str(rel) == ".":
        raise RenderRefused(f"the project directory {project_dir!r} is not a directory name under the agent home")
    return home / rel


def render(home, agent, fleet, project_dir, model, port, *, variant=None, overlay=None, subagents=True,
           login_path=None):
    """Write the opencode config, the charters, the skills tree and the shell
    environment for `agent` (design 3.4). Returns the paths it changed; a second
    call with the same inputs returns [].

    home         the agent home (<agents_root>/<agent>)
    fleet        the fleet checkout: models.json and the shell wrapper
    project_dir  the agent's checkout, a directory name under `home`
    model        "<provider>/<model id>", the unit's FLEET_OPENCODE_MODEL
    port         the unit's FLEET_OPENCODE_PORT
    variant      the unit's FLEET_OPENCODE_VARIANT, None when empty
    overlay      a dict whose top-level keys replace the config's, a None value
                 deleting one: the end-to-end test's seam to the fake model.
                 Nothing in production sets it
    subagents    False renders the agent's own charter only (decision 4)
    login_path   the login PATH; None runs `/bin/bash -lc` once for it
    """
    home, fleet = Path(home), Path(fleet)
    if not isinstance(agent, str) or not AGENT_NAME.fullmatch(agent):
        raise RenderRefused(f"the agent name {agent!r} is not a fleet agent name")
    project = _project(home, project_dir)
    provider, model_id = _split_model(model)
    port = _port(port)
    if variant is not None and (not isinstance(variant, str) or not VARIANT.fullmatch(variant)):
        raise RenderRefused(f"the variant {variant!r} is not lowercase letters")
    if overlay is not None and not isinstance(overlay, dict):
        raise RenderRefused("the config overlay is not a JSON object")
    p = opencode_paths(home)

    entry = declared_model(fleet, model)
    if variant is not None and entry is not None:
        listed = [v.get("id") for v in entry.get("variants") or [] if isinstance(v, dict)]
        if variant not in listed:
            raise RenderRefused(f"the variant {variant!r} is not one {model} declares "
                                f"({', '.join(map(str, listed)) or 'none'})")
    model_ref = {"providerID": provider, "model": model_id}
    if variant is not None:
        model_ref["variant"] = variant

    charters, own_fm = _charters(project / ".claude" / "agents", agent, model_ref, subagents)

    instructions = [project / "CLAUDE.md"]
    if own_fm.get("memory") == "user":
        instructions.append(home / ".claude" / "agent-memory" / agent / "MEMORY.md")
    config = {
        "$schema": "https://opencode.ai/config.json",
        "update": "disable",
        "share": "disabled",
        "automations": False,
        "snapshots": False,
        "default_agent": agent,
        "model": model,
        "small_model": model,
        "enabled_providers": [provider],
    }
    if entry is not None:
        config["providers"] = {provider: {"models": {model_id: entry}}}
    config.update({
        "skills": [str(p.skills)],
        "instructions": [str(f) for f in instructions if f.is_file()],
        "shell": str(pin_dir(fleet) / "shell" / "bash"),
        "permissions": [dict(rule) for rule in PERMISSIONS],
    })
    for key, value in (overlay or {}).items():
        if value is None:
            config.pop(key, None)
        else:
            config[key] = value

    names = credential_names(p.credential_file)
    path_value = read_login_path() if login_path is None else login_path
    _check_login_path(path_value)
    _passwd_home()

    changed = []
    if _write(p.config_file, (json.dumps(config, indent=2) + "\n").encode("utf-8")):
        changed.append(str(p.config_file))
    changed += _sync_files(p.agents_dir, charters)
    changed += render_skills([home / ".claude" / "skills", project / ".claude" / "skills"], p.skills)
    if write_shell_env(p.shell_env, os.environ, path_value, port, names):
        changed.append(str(p.shell_env))
    return changed


# ------------------------------------------------------------ the skills tree

def render_skills(sources, dest):
    """Mirror every skill directory of `sources` into `dest` (design 3.4).
    Returns the paths it changed.

    A skill is a directory holding SKILL.md; when a name is in two sources the
    first wins and the other is logged. A *.md at depth 3 or less below the
    skill, outside any node_modules, that holds the literal ${CLAUDE_SKILL_DIR}
    is written as a copy with each occurrence replaced by `<source>/<name>` as
    linked, never resolved (opencode never substitutes it). Every directory
    between the skill and such a copy is a real directory; every other entry is
    a symlink to the original, and a skill with no copy is one symlink. An entry
    of `dest` whose source is gone is removed."""
    dest = os.path.abspath(dest)
    changed = []
    _real_dir(dest, changed)
    seen = {}
    for root in sources:
        root = os.path.abspath(root)
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            linked = os.path.join(root, name)
            if not os.path.isfile(os.path.join(linked, "SKILL.md")):
                continue
            if name in seen:
                _log(f"skill {linked} is shadowed by {seen[name]}")
                continue
            seen[name] = linked
            copies = _rewrites(linked)
            if copies:
                _mirror(linked, os.path.join(dest, name), copies, "", changed)
            else:
                _link(os.path.join(dest, name), linked, changed)
    for entry in sorted(os.listdir(dest)):
        if entry not in seen:
            _remove(os.path.join(dest, entry), changed)
    return changed


def _rewrites(skill):
    """{path relative to `skill`: rewritten bytes} for every *.md to copy."""
    out = {}
    replacement = os.fsencode(skill)
    for cur, dirs, files in os.walk(skill, followlinks=True):
        rel_dir = os.path.relpath(cur, skill)
        depth = 0 if rel_dir == "." else rel_dir.count(os.sep) + 1
        dirs[:] = [d for d in dirs if d != "node_modules" and depth + 1 < SKILL_SCAN_DEPTH]
        for fn in files:
            path = os.path.join(cur, fn)
            if not fn.endswith(".md") or not os.path.isfile(path):
                continue
            try:
                with open(path, "rb") as fh:
                    data = fh.read()
            except OSError:
                continue
            if SKILL_DIR_VAR in data:
                out[fn if rel_dir == "." else os.path.join(rel_dir, fn)] = data.replace(SKILL_DIR_VAR, replacement)
    return out


def _mirror(src, dest, copies, rel, changed):
    _real_dir(dest, changed)
    wanted = set()
    for entry in sorted(os.listdir(src)):
        r = os.path.join(rel, entry) if rel else entry
        wanted.add(entry)
        target = os.path.join(dest, entry)
        if r in copies:
            if _write(target, copies[r]):
                changed.append(target)
        elif any(k.startswith(r + os.sep) for k in copies):
            _mirror(os.path.join(src, entry), target, copies, r, changed)
        else:
            _link(target, os.path.join(src, entry), changed)
    for entry in sorted(os.listdir(dest)):
        if entry not in wanted:
            _remove(os.path.join(dest, entry), changed)


# ------------------------------------------------------------ file primitives

def _real_dir(path, changed):
    """Make `path` a real directory: a symlink or a file there is unlinked first,
    so nothing is ever created through a link."""
    if os.path.islink(path) or (os.path.lexists(path) and not os.path.isdir(path)):
        os.unlink(path)
    if not os.path.isdir(path):
        os.makedirs(path)
        changed.append(str(path))


def _remove(path, changed):
    """Remove `path` without following it: a symlink or file is unlinked, a real
    directory removed with its contents (shutil.rmtree does not follow links)."""
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
    else:
        shutil.rmtree(path)
    changed.append(str(path))


def _sync_files(directory, wanted):
    """Make `directory` hold exactly the files of `wanted` ({name: bytes})."""
    changed = []
    _real_dir(directory, changed)
    for entry in sorted(os.listdir(directory)):
        if entry not in wanted:
            _remove(os.path.join(directory, entry), changed)
    for name, data in wanted.items():
        target = os.path.join(directory, name)
        if _write(target, data):
            changed.append(target)
    return changed


def _link(path, target, changed):
    """Make `path` a symlink to `target`, swapped in by rename."""
    if os.path.islink(path) and os.readlink(path) == target:
        return
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    tmp = os.path.join(os.path.dirname(path), f".{os.path.basename(path)}.{secrets.token_hex(8)}.tmp")
    os.symlink(target, tmp)
    os.replace(tmp, path)
    changed.append(str(path))


def _write(path, data):
    """Make `path` a regular file holding `data` with mode 0600; returns whether
    it wrote. The current file is read without following a symlink, and the new
    one is a mkstemp file in the same directory renamed over it."""
    path = os.fspath(path)
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None and stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            if fh.read() == data:
                return False
    if st is not None and stat.S_ISDIR(st.st_mode):
        shutil.rmtree(path)
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=f".{os.path.basename(path)}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.lexists(tmp):
            os.unlink(tmp)
        raise
    return True
