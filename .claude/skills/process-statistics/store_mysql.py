"""What MySQL does in its own way, for store.py. The promises are store.py's.

open_server() and the `number` of its Unreachable are for others too: database_container.py asks with them whether
a server lets a user in.

  * GET_LOCK IS THE TURN OF A WRITER, and it comes before START TRANSACTION, whose first look fixes what the writer sees. MySQL
    has no lock for a whole database that a transaction could begin with, and frees this one when its client dies.
  * MAKING A TABLE OR A FIELD COMMITS BY ITSELF. So complete() runs under the lock, and a second run finishes what a
    killed one began.
  * TEXT: utf8mb4_0900_bin compares and sorts by the characters alone and keeps spaces at the end. A strict sql_mode refuses
    what does not fit; without one MySQL cuts it. A text with an index and every time is VARCHAR(512), because MySQL has no
    index on a LONGTEXT; everything else is LONGTEXT.
  * MYSQL'S OWN WORDS ARE NEVER PASSED ON: they quote what was to be saved. An Error has the number and its name.
  * VALUES ARE TEXTS, NUMBERS AND None. PyMySQL writes a list or a dict into the statement as one, and the ways into another
    statement that its later versions closed all went through those. So nothing else reaches it.
  * NO LIMIT FOR A SELECT, whatever the server's own is (database_container.py sets one, for queries typed by hand): a move and a
    backup read whole tables, and answer_secs says how long a client waits.
  * A SOCKET AND A USER are the whole way in: no host, no port and no password, so there is nothing to keep secret.
"""
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
from fleetlib import EnvironmentFault  # noqa: E402

SESSION = ("SET SESSION sql_mode = 'ANSI_QUOTES,STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION', transaction_isolation = 'REPEATABLE-READ', "
           "lock_wait_timeout = {0}, innodb_lock_wait_timeout = {0}, max_execution_time = 0")
TEXTS = "DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin"
UNKNOWN_DATABASE = 1049


class Unreachable(EnvironmentFault):
    """No server answered, or it does not let this user in. `number` is MySQL's own, or None."""

    def __init__(self, message, number=None):
        super().__init__(message)
        self.number = number


class Error(Exception):
    """What went wrong, without a stored value. `refused`: this statement was, and the next one may well be taken."""

    def __init__(self, text, refused=False):
        super().__init__(text)
        self.refused = refused


def driver():
    try:
        import pymysql
    except Exception as e:      # noqa: BLE001 - missing or broken, it is all the same: no way to the database, and the step has to be kept
        raise Unreachable(f"PyMySQL, the driver for MySQL, cannot be loaded by {sys.executable} ({type(e).__name__}; Ubuntu's package: python3-pymysql)") from None
    return pymysql


def named(error):
    """(number or None, "MySQL error <number> (<name>)") of an error of PyMySQL."""
    from pymysql.constants import CR, ER
    number = error.args[0] if error.args and type(error.args[0]) is int and error.args[0] else None
    names = {v: k for of in (CR, ER) for k, v in vars(of).items() if type(v) is int}
    return number, f"MySQL error {number} ({names.get(number, type(error).__name__)})" if number else f"the connection to MySQL broke ({type(error).__name__})"


@contextlib.contextmanager
def plain_errors(pymysql):
    try:
        yield
    except pymysql.MySQLError as e:
        raise Error(named(e)[1], isinstance(e, (pymysql.DataError, pymysql.IntegrityError, pymysql.ProgrammingError))) from None


def open_server(where, wait=5, answer_secs=None):
    """An open connection to the server at {"socket": path, "user": name}, with no database chosen. `wait` is for its turn, and
    `answer_secs` for the answer to one statement: a server that hangs is given up after that."""
    answer_secs = answer_secs or 2 * wait
    pymysql = driver()
    try:
        return pymysql.connect(unix_socket=where["socket"], user=where["user"], charset="utf8mb4", autocommit=True, init_command=SESSION.format(wait),
                               connect_timeout=wait, read_timeout=answer_secs, write_timeout=answer_secs, cursorclass=pymysql.cursors.DictCursor)
    except pymysql.MySQLError as e:
        number, name = named(e)
        raise Unreachable(f"MySQL at {where['socket']} does not let {where['user']} in: {name}", number) from None


class Database:
    def __init__(self, server, name, wait):
        self.server, self.name, self.wait = server, name, wait

    def _run(self, how, statement, values, rows):
        if wrong := {type(v).__name__ for row in rows for v in row if type(v) not in (str, int, float, type(None))}:
            raise TypeError(f"no value for a database: {', '.join(sorted(wrong))}")
        cursor = self.server.cursor()
        with plain_errors(driver()):
            getattr(cursor, how)(statement.replace("?", "%s"), values)
        return cursor

    def execute(self, statement, values=()):
        values = tuple(values)
        return self._run("execute", statement, values, [values])

    def executemany(self, statement, rows):
        return self._run("executemany", statement, rows, rows)

    def stream(self, statement):
        """The rows one after another as plain tuples, while they are read: they stay in the server until their turn."""
        pymysql = driver()
        with plain_errors(pymysql), self.server.cursor(pymysql.cursors.SSCursor) as cursor:
            cursor.execute(statement)
            yield from cursor

    def close(self):
        with contextlib.suppress(driver().MySQLError):      # it was closed already
            self.server.close()

    def is_current(self):
        return True

    def begin_write(self):
        if [*self.execute("SELECT GET_LOCK(?, ?) AS got", (self.name, self.wait))] != [{"got": 1}]:
            raise Error(f"no turn to write within {self.wait} seconds")
        self.execute("START TRANSACTION")

    def begin_read(self):
        self.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")

    def commit(self):
        self.execute("COMMIT")
        self._give_back()

    def rollback(self):
        try:
            self.execute("ROLLBACK")
            self._give_back()
        except Error:
            self.close()        # and the server rolls back and gives the turn to the next one
            raise

    def _give_back(self):
        self.execute("DO RELEASE_LOCK(?)", (self.name,))

    def _known(self, what, of):
        return [tuple(r.values()) for r in self.execute(f"SELECT DISTINCT table_name AS a, {what} AS b FROM information_schema.{of} WHERE table_schema = ?", (self.name,))]

    def fields(self, table):
        return {field for of, field in self._known("column_name", "columns") if of == table}

    def only_read(self):
        """From now on every write is refused."""
        self.execute("SET SESSION TRANSACTION READ ONLY")

    def lacks(self, tables, indexed):
        """The fields and indexes of this version that are missing."""
        return sorted({*indexed} - {index for _, index in self._known("index_name", "statistics")}) + sorted(
            f"{t}.{f}" for t, f in {(t, f.split()[0]) for t, fields in tables.items() for f in fields} - {*self._known("column_name", "columns")})

    def complete(self, tables, indexed):
        for table, fields in tables.items():
            typed = {f.split()[0]: self._typed(table, *f.split(maxsplit=1), indexed) for f in fields}
            self.execute(f"CREATE TABLE IF NOT EXISTS {table} ({', '.join(typed.values())}) ENGINE = InnoDB {TEXTS}")
            have = self.fields(table)
            for f, how in typed.items():
                if f not in have:
                    self.execute(f"ALTER TABLE {table} ADD COLUMN {how}")
        have = {index for _, index in self._known("index_name", "statistics")}
        for index, (table, field) in indexed.items():
            if index not in have:
                self.execute(f'CREATE INDEX {index} ON {table} ("{field}")')

    @staticmethod
    def _typed(table, field, kind, indexed):
        """A field as MySQL makes it: its name is quoted, because `rank` is a word of MySQL's own."""
        short = "PRIMARY" in kind or field.endswith("_at") or (table, field) in indexed.values()
        how = {"INTEGER PRIMARY KEY": "BIGINT AUTO_INCREMENT PRIMARY KEY", "INTEGER": "BIGINT", "REAL": "DOUBLE",
               "TEXT PRIMARY KEY": "VARCHAR(512) PRIMARY KEY", "TEXT": "VARCHAR(512)" if short else "LONGTEXT"}[kind]
        return f'"{field}" {how}'

    def tables(self):
        return {table for table, _ in self._known("0", "tables")}

    def runs_by_itself(self):
        return False        # nobody but this module makes one

    def damage(self, tables):
        said = [r["Msg_text"] for r in self.execute(f"CHECK TABLE {', '.join(tables)}")]
        return "; ".join(s for s in said if s != "OK") or None


def connect(where, wait, answer_secs=None):
    """The database at {"socket", "user", "database"}, or None when the server has none of that name."""
    server = open_server(where, wait, answer_secs)
    try:
        server.select_db(where["database"])
    except driver().MySQLError as e:
        server.close()
        number, name = named(e)
        if number == UNKNOWN_DATABASE:
            return None
        raise Unreachable(f"MySQL at {where['socket']} does not open {where['database']}: {name}", number) from None
    return Database(server, where["database"], wait)


def make(where, wait, answer_secs):
    """An empty one, or the one that is there."""
    server = Database(open_server(where, wait, answer_secs), None, wait)
    server.execute(f"CREATE DATABASE IF NOT EXISTS {where['database']} {TEXTS}")
    server.close()
    return connect(where, wait, answer_secs)
