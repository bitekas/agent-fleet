"""What SQLite does in its own way, for store.py, the only module that uses this one. The promises are store.py's.

  * `BEGIN IMMEDIATE` is the turn of a writer. With an ordinary BEGIN, SQLite refuses some of several writers and their
    steps are lost.
  * Every connection opens with mode=rw, so that none makes a file by the way.
  * The -wal beside the file is a part of it. One that lost its database would be read into whatever file comes to lie there.
"""
import os
import re
import sqlite3
import urllib.parse
from pathlib import Path

ERROR = sqlite3.Error


def index(what):
    return re.sub(r"(\w+) \((\w+)\)", r"\1_by_\2", what)


class Database:
    def __init__(self, path, wait, mode="rw"):
        self.db = sqlite3.connect(f"file:{urllib.parse.quote(str(path))}?mode={mode}", uri=True, timeout=wait, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.execute, self.executemany, self.close = self.db.execute, self.db.executemany, self.db.close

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

    def lacks(self, tables, indexed):
        """Whether a table, a field or an index of this version is missing."""
        have = {r["name"] for r in self.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}
        return bool({index(w) for w in indexed} - have) or any(
            {f.split()[0] for f in fields} - self.fields(table) for table, fields in tables.items())

    def complete(self, tables, indexed):
        for table, fields in tables.items():
            self.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(fields)}) STRICT")
            have = self.fields(table)
            for f in fields:
                if f.split()[0] not in have:
                    self.execute(f"ALTER TABLE {table} ADD COLUMN {f}")
        for what in indexed:
            self.execute(f"CREATE INDEX IF NOT EXISTS {index(what)} ON {what}")

    def holds(self, *tables):
        return {r["name"] for r in self.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}.issuperset(tables)

    def damage(self):
        try:
            said = [r[0] for r in self.execute("PRAGMA integrity_check(3)")]
        except ERROR as e:
            said = [str(e)]
        return None if said == ["ok"] else "; ".join(said)

    def backup(self, target):
        target = Path(target)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
        tmp.unlink(missing_ok=True)
        os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        out = Database(tmp, 0)
        try:
            self.db.backup(out.db)
            out.execute("PRAGMA journal_mode=DELETE")       # so that a backup is one file
        finally:
            out.close()
        os.replace(tmp, target)


def is_there(where):
    return os.path.exists(where["file"])


def connect(where, wait):
    db = Database(where["file"], wait)
    db.execute("PRAGMA synchronous=NORMAL")
    return db


def make(where, wait, source):
    """A new file: empty, or `source` whole."""
    if source is None:
        os.close(os.open(where["file"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    else:
        source.backup(where["file"])
    db = Database(where["file"], wait)
    db.execute("PRAGMA journal_mode=WAL")
    return db


def set_aside(where, name):
    """Rename what is there, each of the three files by itself. Returns the new paths."""
    path = Path(where["file"])
    aside = path.with_name(f"{path.stem}.{name}.sqlite3")
    old = [end for end in ("", "-wal", "-shm") if os.path.lexists(f"{path}{end}")]
    for end in old:
        os.rename(f"{path}{end}", f"{aside}{end}")
    return [f"{aside}{end}" for end in old]
