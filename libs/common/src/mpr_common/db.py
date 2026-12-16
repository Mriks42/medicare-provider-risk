"""Postgres access shared by the API and the worker (SQLAlchemy 2, psycopg 3).

Two schemas in the one database:
  serving  read-only for the app; written only by the pipeline's export (postgres_load.py)
  app      owned by the app: users and the job queue (models.py, Alembic migrations in apps/api)
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import URL, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from mpr_common.settings import Settings, get_settings


def database_url(settings: Settings) -> URL:
    return URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password or None,
        host=settings.postgres_host or "localhost",
        port=settings.postgres_port,
        database=settings.postgres_db,
        query={"sslmode": settings.postgres_sslmode},
    )


def make_engine(settings: Settings, **kwargs: object) -> Engine:
    return create_engine(
        database_url(settings),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"application_name": kwargs.pop("application_name", "mpr-app")},
        **kwargs,
    )


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings())


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """A session that commits on success and rolls back on error."""
    session = _session_factory()()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()
