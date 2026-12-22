from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, TypeVar
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from core.models import AppLock

logger = logging.getLogger("db")

T = TypeVar("T")

_TRANSIENT_MARKERS = (
    "database is locked",
    "database table is locked",
    "database is busy",
    "deadlock",
    "serialization failure",
    "could not serialize",
    "try again",
)


def is_transient_db_error(exc: BaseException) -> bool:
    if not isinstance(exc, (OperationalError, DBAPIError)):
        return False
    msg = str(getattr(exc, "orig", exc)).lower()
    return any(marker in msg for marker in _TRANSIENT_MARKERS)


def _configure_sqlite_engine(engine: Engine, *, memory: bool) -> None:
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _connection_record) -> None:  # pragma: no cover - driver hook
        # Take full control of transaction boundaries so we can use BEGIN IMMEDIATE.
        dbapi_conn.isolation_level = None
        cursor = dbapi_conn.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.execute("PRAGMA synchronous=NORMAL")
            if not memory:
                cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()

    @event.listens_for(engine, "begin")
    def _on_begin(conn) -> None:  # pragma: no cover - driver hook
        conn.exec_driver_sql("BEGIN IMMEDIATE")


@dataclass
class _ConnectionTracker:
    condition: threading.Condition = field(
        default_factory=threading.Condition, repr=False, compare=False
    )
    active: int = 0

    def checkout(self) -> None:
        with self.condition:
            self.active += 1

    def checkin(self) -> None:
        with self.condition:
            self.active = max(0, self.active - 1)
            self.condition.notify_all()

    def wait_idle(self, timeout: float = 5.0) -> bool:
        deadline = time.monotonic() + max(0.0, float(timeout))
        with self.condition:
            while self.active > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.condition.wait(remaining)
            return True


class _DbSession(Session):
    def close(self) -> None:
        try:
            super().close()
        finally:
            lock = self.info.pop("_db_memory_lock", None)
            if lock is not None:
                lock.release()


@dataclass
class Db:
    engine: Engine
    session_factory: sessionmaker[Any]
    connection_tracker: Optional[_ConnectionTracker] = field(
        default=None, repr=False, compare=False
    )
    memory_lock: Optional[threading.RLock] = field(
        default=None, repr=False, compare=False
    )

    def session(self) -> Session:
        s = self.session_factory()
        if self.memory_lock is not None:
            self.memory_lock.acquire()
            s.info["_db_memory_lock"] = self.memory_lock
        return s

    def wait_for_idle(self, timeout: float = 5.0) -> bool:
        if self.connection_tracker is None:
            return True
        return self.connection_tracker.wait_idle(timeout)

    def keyed_lock(self, s: Session, *keys: str) -> None:
        """Acquire database-backed keyed locks inside the current transaction.

        Keys are normalized/sorted to guarantee a global acquisition order and
        avoid deadlocks. On PostgreSQL row-level FOR UPDATE locks are used; on
        SQLite the transaction itself is BEGIN IMMEDIATE (serialized writes).
        """
        clean_keys = sorted({str(k) for k in keys if k})
        if not clean_keys:
            return
        dialect = s.get_bind().dialect.name
        if dialect == "postgresql":
            from sqlalchemy.dialects.postgresql import insert as pg_insert

            for key in clean_keys:
                s.execute(
                    pg_insert(AppLock)
                    .values(key=key)
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            s.execute(
                select(AppLock)
                .where(AppLock.key.in_(clean_keys))
                .order_by(AppLock.key)
                .with_for_update()
            ).all()
        elif dialect == "sqlite":
            from sqlalchemy.dialects.sqlite import insert as sqlite_insert

            for key in clean_keys:
                s.execute(
                    sqlite_insert(AppLock)
                    .values(key=key)
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            # BEGIN IMMEDIATE already serializes writers; select for determinism.
            s.execute(
                select(AppLock)
                .where(AppLock.key.in_(clean_keys))
                .order_by(AppLock.key)
            ).all()
        else:  # pragma: no cover - unknown dialect fallback
            from sqlalchemy import insert as generic_insert

            for key in clean_keys:
                s.execute(generic_insert(AppLock).values(key=key))
            s.execute(
                select(AppLock).where(AppLock.key.in_(clean_keys)).order_by(AppLock.key)
            ).all()

    def run_tx(
        self,
        fn: Callable[[Session], T],
        *,
        keys: Iterable[str] = (),
        retries: int = 3,
        retry_delay: float = 0.05,
    ) -> T:
        """Run ``fn(session)`` in a transaction with optional keyed locks.

        Retries the whole transaction on transient busy/deadlock errors. Callers
        must only pass idempotent side-effect-free work (DB changes only).
        """
        keys_tuple = tuple(k for k in keys if k)
        attempt = 0
        while True:
            s = self.session()
            try:
                if keys_tuple:
                    self.keyed_lock(s, *keys_tuple)
                result = fn(s)
                s.commit()
                return result
            except Exception as exc:
                s.rollback()
                if attempt < retries and is_transient_db_error(exc):
                    attempt += 1
                    time.sleep(retry_delay * attempt)
                    continue
                raise
            finally:
                s.close()


def build_database_url(database_url: str, db_path: str) -> str:
    if database_url:
        return database_url
    return f"sqlite:///{db_path}"


def _redact_db_url(raw: str) -> str:
    try:
        u = urlsplit(raw)
    except Exception:
        return "<invalid-db-url>"
    if not u.scheme:
        return raw
    netloc = u.netloc
    if "@" in netloc:
        creds, host = netloc.rsplit("@", 1)
        if ":" in creds:
            user = creds.split(":", 1)[0]
            netloc = f"{user}:***@{host}"
    return urlunsplit((u.scheme, netloc, u.path, u.query, u.fragment))


def create_db(database_url: str, db_path: str) -> Db:
    url = build_database_url(database_url, db_path)
    engine_kwargs: dict = {"future": True}
    memory = url.startswith("sqlite") and (
        ":memory:" in url or "mode=memory" in url
    )
    if url.startswith("sqlite"):
        engine_kwargs["connect_args"] = {
            "check_same_thread": False,
            "timeout": 30,
        }
        if memory:
            engine_kwargs["poolclass"] = StaticPool
    engine = create_engine(url, **engine_kwargs)
    if url.startswith("sqlite"):
        _configure_sqlite_engine(engine, memory=memory)
    SessionFactory = sessionmaker(
        bind=engine,
        expire_on_commit=False,
        future=True,
        class_=_DbSession,
    )
    tracker = _ConnectionTracker()
    memory_lock = threading.RLock() if memory else None

    @event.listens_for(engine, "checkout")
    def _on_checkout(*_args) -> None:  # pragma: no cover - pool hook
        tracker.checkout()

    @event.listens_for(engine, "checkin")
    def _on_checkin(*_args) -> None:  # pragma: no cover - pool hook
        tracker.checkin()

    logger.info("SQLAlchemy engine created: %s", _redact_db_url(url))
    return Db(
        engine=engine,
        session_factory=SessionFactory,
        connection_tracker=tracker,
        memory_lock=memory_lock,
    )
