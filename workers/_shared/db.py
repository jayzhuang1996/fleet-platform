"""
psycopg2 connection pool shared by all workers.

Each worker calls get_conn() at the top of its loop and release_conn()
in a finally block. The pool is lazily initialised on first use so workers
can import this module at startup without needing DATABASE_URL until they
actually start processing jobs.
"""

import os
import psycopg2
from psycopg2 import pool as pg_pool

_pool: pg_pool.ThreadedConnectionPool | None = None


def get_pool() -> pg_pool.ThreadedConnectionPool:
    global _pool
    if _pool is None:
        dsn = os.environ["DATABASE_URL"]
        # minconn=1  keeps one connection warm at all times
        # maxconn=5  cap is generous for a single-worker process on Railway
        _pool = pg_pool.ThreadedConnectionPool(minconn=1, maxconn=5, dsn=dsn)
    return _pool


def get_conn() -> psycopg2.extensions.connection:
    """Check out a connection from the pool."""
    return get_pool().getconn()


def release_conn(conn: psycopg2.extensions.connection) -> None:
    """Return the connection to the pool — always call in a finally block."""
    get_pool().putconn(conn)
