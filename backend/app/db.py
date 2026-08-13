"""Database engine, session factory and declarative base.

The schema is deliberately kept Postgres-clean: string UUID primary keys,
portable `JSON` columns and timezone-aware datetimes.  Switching to Postgres
is a matter of changing DATABASE_URL.
"""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
    engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )
    if is_sqlite:

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):  # type: ignore[no-untyped-def]
            cursor = dbapi_connection.cursor()
            # WAL lets the polling API read while a job writes progress.
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a request-scoped session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Standalone transactional scope for jobs and scripts."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _add_missing_columns() -> None:
    """Additive, in-place schema upgrade for columns added after first release.

    The prototype ships without Alembic, but an existing local database must not
    break when a nullable column is added.  This inspects the live table columns
    and issues `ALTER TABLE ... ADD COLUMN` for anything present in the models
    but missing in the database.  Only additive, only nullable-or-defaulted
    columns: it never drops or rewrites data.  When the project moves to
    Postgres this is replaced by a real migration tool.
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    existing_tables = set(inspector.get_table_names())

    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        live = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in live:
                continue
            if not column.nullable and column.default is None and column.server_default is None:
                # Cannot add a NOT NULL column without a default to a populated
                # table; surface it rather than corrupting the schema silently.
                raise RuntimeError(
                    f"Cannot add required column {table.name}.{column.name} automatically. "
                    "A migration is needed."
                )
            ddl_type = column.type.compile(dialect=engine.dialect)
            statement = f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {ddl_type}'
            with engine.begin() as conn:
                conn.exec_driver_sql(statement)


def init_db() -> None:
    """Create tables directly (used for tests and first local boot)."""
    from app import models  # noqa: F401  (ensures models are registered)

    Base.metadata.create_all(bind=engine)
    _add_missing_columns()
