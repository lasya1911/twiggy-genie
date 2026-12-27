"""Database boundary: local SQLite or explicitly configured shared PostgreSQL."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
import psycopg
from psycopg.rows import dict_row
from psycopg.pq import TransactionStatus

INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)
LOCK_ID = 721651943

def is_postgres():
    return bool(os.getenv("DATABASE_URL", "").strip())

class PostgresConnection:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        if sql.strip().upper() == "BEGIN IMMEDIATE":
            self.conn.execute("BEGIN")
            # Serialize write transactions across connections, as SQLite does.
            return self.conn.execute("SELECT pg_advisory_xact_lock(%s)", (LOCK_ID,))
        return self.conn.execute(sql.replace("?", "%s"), params)

    def executescript(self, sql):
        for statement in sql.split(";"):
            statement = statement.strip()
            if statement and not statement.upper().startswith("PRAGMA"):
                self.execute(statement)

@contextmanager
def connect():
    if is_postgres():
        # Never silently fall back to an empty SQLite DB on remote failure.
        with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
                             row_factory=dict_row, connect_timeout=15,
                             prepare_threshold=None) as conn:
            try:
                yield PostgresConnection(conn)
                if conn.info.transaction_status == TransactionStatus.INTRANS:
                    conn.execute("COMMIT")
            except BaseException:
                if conn.info.transaction_status in (TransactionStatus.INTRANS, TransactionStatus.INERROR):
                    conn.execute("ROLLBACK")
                raise
    else:
        conn = sqlite3.connect(os.getenv("TWIGGY_DB", str(Path(__file__).parent / "twiggy.sqlite3")),
                               timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()
