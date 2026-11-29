import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5.0)
    connection.execute("PRAGMA busy_timeout = 5000")
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def check_database(path: Path) -> None:
    with closing(_connect(path)) as connection:
        connection.execute("PRAGMA user_version").fetchone()
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.OperationalError:
            pass


@contextmanager
def transaction(path: Path) -> Iterator[sqlite3.Connection]:
    with closing(_connect(path)) as connection, connection:
        yield connection
