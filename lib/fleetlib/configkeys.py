"""A skill's config.example.json as the statement of the keys an install's
config.json carries: which it must carry, which it may leave out, and what a
given config.json misses or carries beyond them.

    missing, unknown = configkeys.compare(example, install)

A KEY is the dotted path to a value that is not an object (a list is one value)
or to an empty object. `_`-prefixed keys are documentation and are dropped at
any depth in both files, except that the example's `_optional`, in any object,
says what of that object an install may leave out:

    "_optional": true            the whole object
    "_optional": ["a", "b"]      its keys a and b

Either form is ONE group, left out whole or carried complete. A config that
carries part of a group misses the rest: the group is one thing (a shared
checkout and the directory its sessions' worktrees go in), and half of it is a
value an agent reads with nothing behind it. A key outside every group that was
left out whole is required, and a key the example does not carry is unknown,
except an empty object standing where the example has keys, which is reported
by the keys it lacks. Groups nest: a key is excused when ANY group holding it
is left out whole.

A malformed `_optional` raises FleetError: neither true nor a non-empty list of
keys the object carries, a name repeated, or true on the top level (which would
make the whole file optional, and a comparison that excuses every key cannot go
red). A marker naming a key that is not there makes no key optional while
reading as if it did, so it is refused rather than ignored.

Reads parsed values, never files: each caller loads its own JSON and words its
own findings. A caller holds config.example.json to an install's config.json
(the fixture install's, under tests/run-all.sh); nothing at run time reads a
skill's config through here.
"""

from . import FleetError

MARKER = "_optional"


def _dotted(path):
    return ".".join(path) or "<top level>"


def _walk(obj, pre, keys, groups):
    if not isinstance(obj, dict):
        keys.add(pre)
        return
    names = [k for k in obj if not k.startswith("_")]
    if not names and pre:
        keys.add(pre)
    if groups is not None and MARKER in obj:
        groups.append(_group(obj, obj[MARKER], names, pre))
    for k in names:
        _walk(obj[k], pre + (k,), keys, groups)


def _group(obj, marker, names, pre):
    """The prefixes one `_optional` marker covers; FleetError when malformed."""
    where = f"`{_dotted(pre + (MARKER,))}`"
    if marker is True:
        if not pre:
            raise FleetError(f"{where} is true: the top level is the whole file, never an optional group")
        return (pre,)
    if not isinstance(marker, list) or not marker:
        raise FleetError(f"{where} is {marker!r}: it is true or a non-empty list of this object's keys")
    for name in marker:
        if not isinstance(name, str) or name not in names:
            raise FleetError(f"{where} names {name!r}, which is not a key of `{_dotted(pre)}`")
    if len(set(marker)) != len(marker):
        raise FleetError(f"{where} names a key twice: {marker!r}")
    return tuple(pre + (name,) for name in marker)


def keys(obj):
    """Every key path of a parsed config (a set of tuples), `_` keys dropped."""
    out = set()
    _walk(obj, (), out, None)
    return out


def groups(example):
    """The example's optional groups, each a tuple of the key-path prefixes it
    covers, in document order. FleetError when a marker is malformed."""
    out = []
    _walk(example, (), set(), out)
    return out


def compare(example, install):
    """(missing, unknown): sorted dotted keys the install lacks and is not
    excused from, and keys it carries that the example does not."""
    want, opt = set(), []
    _walk(example, (), want, opt)
    have = keys(install)

    def under(key, prefix):
        return key[:len(prefix)] == prefix

    def left_out(group):
        return not any(under(h, p) for h in have for p in group)

    def excused(key):
        return any(left_out(g) for g in opt if any(under(key, p) for p in g))

    missing = [k for k in want - have if not excused(k)]
    # An empty object where the example has keys is reported by those keys alone.
    unknown = [k for k in have - want if not any(under(w, k) for w in want)]
    return sorted(_dotted(k) for k in missing), sorted(_dotted(k) for k in unknown)
