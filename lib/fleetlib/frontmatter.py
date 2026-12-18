"""The frontmatter of a fleet Markdown file (a SKILL.md, an agent charter): the
one reader of the YAML subset the fleet writes there.

    parse(text) -> (frontmatter dict, body)

The subset: top-level `key: scalar`, `key: >` / `key: |` blocks (a chomping
indicator allowed), and `key:` followed by `  - scalar` items. A scalar is
double-quoted (read as a JSON string), single-quoted, or plain. A block or
quoted value comes back unfolded, a list as a list of str, and `key:` with no
items as None. Stdlib only.

Its readers: the frontmatter and install-section gates (tests/gates/gates.py),
which judge every tracked SKILL.md, and fleetlib.opencode_home, which renders
every charter for opencode. One implementation, so a file the gate passes is
the file the renderer reads, with the same values.

What holds, and why:
  * Anything outside the subset raises ValueError naming the line, never a
    guess: a value a real YAML parser reads differently (a mapping, a comment)
    is refused, and the message says how to write it so it is not.
  * Every refusal is a ValueError, the one type its callers catch. Any other
    exception escapes them: the gates catch ValueError and UnicodeDecodeError,
    so an IndexError would crash a gate instead of naming the file; the
    renderer catches ValueError to skip a charter it cannot read (the agent's
    own becomes its refusal), and any other type would stop the render.
  * The body is every character after the line break that ends the closing
    `---` line, untouched: the renderer copies it byte for byte.
"""

import json
import re

KEY_LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?:[ ]+(.*?))?[ ]*$")
BLOCK = re.compile(r"[>|][+-]?")
ITEM = re.compile(r" +- (.+)")


def _scalar(val, where):
    """One-line scalar: double-quoted, single-quoted or plain; anything else is
    a ValueError. Only a list item can reach it empty (`  -  `: the item
    pattern takes the spaces, the strip leaves nothing), since a `key: value`
    line with no value is a list or block head, never a scalar."""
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
        raise ValueError(f"{where}: a value starting with {val[0]!r} is outside the subset this parser reads; "
                         f"quote it")
    if ": " in val or val.endswith(":"):
        raise ValueError(f"{where}: plain scalar contains ': ', which YAML reads as a mapping; "
                         f"quote it or use a folded block (>)")
    if " #" in val:
        raise ValueError(f"{where}: plain scalar contains ' #', which YAML reads as a comment; quote it")
    return val


def parse(text):
    """(frontmatter dict, body) of `text`. Raises ValueError, naming the line,
    for anything outside the subset (module docstring)."""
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
        m = KEY_LINE.fullmatch(line)
        if not m:
            raise ValueError(f"{where}: not a top-level 'key: value' line (an indented line here is a plain "
                             f"scalar continued, which this parser does not read; use a folded block)")
        key, val = m.group(1), m.group(2) or ""
        if key in out:
            raise ValueError(f"{where}: the key {key!r} again; a key appears once")
        i += 1
        body = []
        while i < end and (not lines[i].strip() or lines[i][0] == " "):
            body.append(lines[i])
            i += 1
        while body and not body[-1].strip():
            body.pop()
        if BLOCK.fullmatch(val):
            if not body:
                raise ValueError(f"{where}: the block scalar {key!r} has no content")
            indent = len(body[0]) - len(body[0].lstrip(" "))
            if any(b.strip() and len(b) - len(b.lstrip(" ")) < indent for b in body):
                raise ValueError(f"{where}: the block scalar {key!r} is less indented than its first line")
            out[key] = (" " if val[0] == ">" else "\n").join(b[indent:] for b in body).strip()
        elif val:
            if body:
                raise ValueError(f"{where}: the plain scalar {key!r} continues on the next line; "
                                 f"use a folded block (>)")
            out[key] = _scalar(val, where)
        else:
            items = [ITEM.fullmatch(b) for b in body if b.strip()]
            if not all(items):
                raise ValueError(f"{where}: {key!r} is followed by something other than '- item' lines "
                                 f"(a nested mapping is outside the subset)")
            out[key] = [_scalar(it.group(1).strip(), where) for it in items] if items else None
    return out, "\n".join(lines[end + 1:])
