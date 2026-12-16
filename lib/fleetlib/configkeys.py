"""A skill's config.example.json as the statement of the keys an install's
config.json carries: which it must carry, which it may leave out, and what a
given config.json misses or carries beyond them.

    missing, unknown = configkeys.compare(example, install)
    configkeys.trimmed(example, install)   # the example as this install's shape

A KEY is the path to a value that is not an object (a list is one value, and
nothing inside it is read) or to an empty object. `_`-prefixed keys are
documentation and are dropped at any depth in both files, except that the
example's `_optional`, in any object outside a list, says what of that object
an install may leave out:

    "_optional": true            the whole object
    "_optional": ["a", "b"]      its keys a and b

Either form is ONE group, left out whole or carried complete. A config that
carries part of a group misses the rest: the group is one thing (a shared
checkout and the directory its sessions' worktrees go in), and half of it is a
value an agent reads with nothing behind it. Groups nest: a key is excused when
ANY group holding it is left out whole. Every other key of the example is one
the config must carry. A key the config carries and the example does not is
unknown, except a value standing where the example has an object (an empty
object, a string), which is reported by the keys it lacks.

A malformed example raises FleetError, because each of these makes a
comparison that reads as a check and cannot see what it claims to:
  * an `_optional` that is neither true nor a non-empty list of keys the
    object carries, or names one twice: a marker naming a key that is not there
    makes no key optional while reading as if it did;
  * an `_optional` inside a list, which nothing reads;
  * groups that cover every key, so that an empty config.json passes.

Findings name a key by its dotted path; a name that holds a dot makes that path
ambiguous to a reader, never to the comparison, which works on tuples.

Reads parsed values, never files: each caller loads its own JSON and words its
own findings. The skills' config tests hold an install's config.json to the
example with compare(); `fleet skills` reads a config.json equal to trimmed()
as the example copied and not filled in.
"""

from . import FleetError
from .manifest import strip_comments

MARKER = "_optional"


def _dotted(path):
    return ".".join(path) or "<top level>"


def _under(key, prefix):
    return key[:len(prefix)] == prefix


def _marker_inside(obj):
    if isinstance(obj, dict):
        return MARKER in obj or any(_marker_inside(v) for v in obj.values())
    if isinstance(obj, list):
        return any(_marker_inside(v) for v in obj)
    return False


def _walk(obj, pre, keys, groups):
    if isinstance(obj, list) and groups is not None and _marker_inside(obj):
        raise FleetError(f"`{_dotted(pre)}` is a list, which is one value: an `{MARKER}` inside it is never read")
    if not isinstance(obj, dict):
        keys.add(pre)
        return
    names = [k for k in obj if not k.startswith("_")]
    if not names and pre:
        keys.add(pre)
    if groups is not None and MARKER in obj:
        groups.append(_group(obj[MARKER], names, pre))
    for k in names:
        _walk(obj[k], pre + (k,), keys, groups)


def _group(marker, names, pre):
    """The prefixes one `_optional` marker covers; FleetError when malformed."""
    where = f"`{_dotted(pre + (MARKER,))}`"
    if marker is True:
        return (pre,)
    if not isinstance(marker, list) or not marker:
        raise FleetError(f"{where} is {marker!r}: it is true or a non-empty list of this object's keys")
    for name in marker:
        if not isinstance(name, str) or name not in names:
            raise FleetError(f"{where} names {name!r}, which is not a key of `{_dotted(pre)}`")
    if len(set(marker)) != len(marker):
        raise FleetError(f"{where} names a key twice: {marker!r}")
    return tuple(pre + (name,) for name in marker)


def _shape(example):
    """(keys, groups) of an example, validated."""
    want, opt = set(), []
    _walk(example, (), want, opt)
    if want and all(any(_under(k, p) for g in opt for p in g) for k in want):
        raise FleetError(f"every key is in an `{MARKER}` group, so an empty config.json would pass")
    return want, opt


def keys(obj):
    """Every key path of a parsed config (a set of tuples), `_` keys dropped."""
    out = set()
    _walk(obj, (), out, None)
    return out


def groups(example):
    """The example's optional groups, each a tuple of the key-path prefixes it
    covers, in document order. FleetError when the example is malformed."""
    return _shape(example)[1]


def _left_out(group, have):
    return not any(_under(h, p) for h in have for p in group)


def compare(example, install):
    """(missing, unknown): sorted dotted keys the install lacks and is not
    excused from, and keys it carries that the example does not."""
    want, opt = _shape(example)
    have = keys(install)
    missing = [k for k in want - have
               if not any(_left_out(g, have) for g in opt if any(_under(k, p) for p in g))]
    unknown = [k for k in have - want if not any(_under(w, k) for w in want)]
    return sorted(_dotted(k) for k in missing), sorted(_dotted(k) for k in unknown)


def trimmed(example, install):
    """The example with its `_` keys dropped and without each optional group the
    install leaves out whole: what the example becomes when it is copied and
    trimmed as its comments allow, and nothing else is changed."""
    _, opt = _shape(example)
    have = keys(install)
    out = strip_comments(example)
    for g in opt:
        if _left_out(g, have):
            for prefix in g:
                _delete(out, prefix)
    return out


def _delete(obj, path):
    if not path:
        return
    for name in path[:-1]:
        obj = obj.get(name) if isinstance(obj, dict) else None
    if isinstance(obj, dict):
        obj.pop(path[-1], None)
