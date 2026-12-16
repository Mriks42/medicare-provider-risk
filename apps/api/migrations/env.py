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
        connection.execute(text(f"create schema if not exists {APP_SCHEMA}"))
        connection.commit()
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
