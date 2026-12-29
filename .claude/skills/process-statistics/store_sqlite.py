"""What SQLite does in its own way, for store.py, the only module that uses this one. The promises are store.py's.

  * `BEGIN IMMEDIATE` is the turn of a writer. With an ordinary BEGIN, SQLite refuses some of several writers and their
    steps are lost.
  * Every connection opens with mode=rw, so that none makes a file by the way.
  * The -wal beside the file is a part of it. One that lost its database would be read into whatever file comes to lie there.
"""
import contextlib
import os
import sqlite3
import time
import urllib.parse
from pathlib import Path

ERROR = sqlite3.Error
REFUSED = (sqlite3.IntegrityError, sqlite3.DataError, sqlite3.ProgrammingError, sqlite3.InterfaceError)     # this statement; the next may be taken
DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)


def which(path):
    """The file itself and not its name, or None: one that was put in its place is another."""
    with contextlib.suppress(OSError):
        found = os.stat(path)
        return found.st_dev, found.st_ino


class Database:
    def __init__(self, path, wait, mode="rw"):
        self.path, self.file = path, which(path)
        self.db = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?mode={mode}", uri=True, timeout=wait, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.execute, self.executemany, self.close = self.db.execute, self.db.executemany, self.db.close

    def stream(self, statement):
        """The rows one after another as plain tuples, while they are read."""
        cursor = self.db.cursor()
        cursor.row_factory = None
        try:
            yield from cursor.execute(statement)
        finally:
            cursor.close()

    def is_current(self):
        """Whether its file is still the one of that name."""
        return self.file is not None and which(self.path) == self.file

    def begin_write(self):
        self.execute("BEGIN IMMEDIATE")

    def begin_read(self):
        self.execute("BEGIN")

    def commit(self):
        self.execute("COMMIT")

    def rollback(self):
        self.execute("ROLLBACK")

    def fields(self, table):
        return {r["name"] for r in self.execute(f"PRAGMA table_info({table})")}

    def only_read(self):
        """From now on every write is refused."""
        self.execute("PRAGMA query_only=ON")

    def lacks(self, tables, indexed):
        """The fields and indexes of this version that are missing."""
        have = {r["name"] for r in self.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        return sorted({*indexed} - have) + sorted(
            f"{table}.{f}" for table, fields in tables.items() for f in {f.split()[0] for f in fields} - self.fields(table))

    def complete(self, tables, indexed):
        for table, fields in tables.items():
            self.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(fields)}) STRICT")
            have = self.fields(table)
            for f in fields:
                if f.split()[0] not in have:
                    self.execute(f"ALTER TABLE {table} ADD COLUMN {f}")
        for index, (table, field) in indexed.items():
            self.execute(f"CREATE INDEX IF NOT EXISTS {index} ON {table} ({field})")

    def tables(self):
        return {r["name"] for r in self.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

    def runs_by_itself(self):
        """Whether something in it does: a trigger, or a view, which can stand in for a table."""
        return any(r["type"] in ("trigger", "view") for r in self.execute("SELECT type FROM sqlite_master"))

    def damage(self, _):
        try:
            said = [r[0] for r in self.execute("PRAGMA integrity_check(3)")]
        except ERROR as e:
            said = [str(e)]
        return None if said == ["ok"] else "; ".join(said)

    def backup(self, out):
        self.db.backup(out.db)


@contextlib.contextmanager
def whole_file(target, journal="DELETE", right_before=lambda: None, mode=0o600):
    """An empty database to fill, which is at `target` once all of it is there. If that fails, on a full disk for one, nothing has
    changed and nothing is left. DELETE makes it one file for good; WAL is for one that is used. What a run left that was killed
    goes first, when it is over an hour old: a younger one may be another's at work. First, because on a disk that such files have
    filled no copy ends well, and because after os.replace nothing may fail any more: a caller takes an error for `nothing changed`."""
    target = Path(target)
    for left in target.parent.glob(".*.sqlite3.[0-9]*.tmp*"):
        with contextlib.suppress(FileNotFoundError):
            if time.time() - left.stat().st_mtime > 3600:
                left.unlink()
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    parts = [Path(f"{tmp}{end}") for end in ("", "-journal", "-wal", "-shm")]
    parts[0].unlink(missing_ok=True)
    try:
        os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        out = Database(tmp, 0)
        try:
            yield out
            out.execute(f"PRAGMA journal_mode={journal}")
        finally:
            out.close()
        right_before()
        os.chmod(tmp, mode)
        os.replace(tmp, target)
    finally:
        for part in parts:
            part.unlink(missing_ok=True)


def connect(where, wait, _=None):
    """The database at {"file"}, or None when no file is there."""
    if not os.path.exists(where["file"]):
        return None
    db = Database(where["file"], wait)
    db.execute("PRAGMA synchronous=NORMAL")
    return db


def make(where, wait, _):
    """A new, empty file."""
    os.close(os.open(where["file"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    db = Database(where["file"], wait)
    db.execute("PRAGMA journal_mode=WAL")
    return db


def set_aside(where, aside):
    """Rename what is there, each of the three files by itself. Returns the new paths."""
    path = where["file"]
    old = [end for end in ("", "-wal", "-shm") if os.path.lexists(f"{path}{end}")]
    for end in old:
        os.rename(f"{path}{end}", f"{aside}{end}")
    return [f"{aside}{end}" for end in old]
