"""Alembic environment: only the `app` schema; the version table lives there too."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import text

from mpr_common.db import make_engine
from mpr_common.models import APP_SCHEMA, Base
from mpr_common.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_name(name, type_, parent_names):  # type: ignore[no-untyped-def]
    if type_ == "schema":
        return name == APP_SCHEMA
    return True


def run_migrations_online() -> None:
    engine = config.attributes.get("engine") or make_engine(get_settings())
    with engine.connect() as connection:
        # Create the schema only when missing: `create schema if not exists` needs CREATE on the
        # database even when the schema is there, and in AWS mpr_app owns `app` but may not create
        # schemas (make app-bootstrap makes it).
        exists = connection.execute(
            text("select 1 from pg_namespace where nspname = :s"), {"s": APP_SCHEMA}
        ).first()
        if not exists:
            connection.execute(text(f"create schema {APP_SCHEMA}"))
        connection.commit()  # end the implicit transaction, or Alembic's work is rolled back
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=APP_SCHEMA,
            include_schemas=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
