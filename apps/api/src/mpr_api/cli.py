"""Admin commands for the API database.

    uv run python -m mpr_api.cli migrate                                  # alembic upgrade head
    uv run python -m mpr_api.cli create-user --email a@b.org --name "A B" # asks for a password
    uv run python -m mpr_api.cli set-password --email a@b.org
    python -m mpr_api.cli bootstrap-db        # AWS (M8), once per new database; see below

The password is read with a hidden prompt, or from MPR_USER_PASSWORD for scripted setups. It is
never printed or logged.

bootstrap-db (RDS, run as a one-off ECS task by `make app-bootstrap`) connects with the RDS-managed
master credentials (MASTER_DB_USER / MASTER_DB_PASSWORD, injected from Secrets Manager) and creates
the two roles the services use, so none of them runs as the master user:
  mpr_app     API and worker: owns schema app (migrations), reads schema serving
  mpr_loader  pipeline: owns schema serving (the export swaps its tables)
Their passwords come from APP_DB_PASSWORD / LOADER_DB_PASSWORD. Idempotent: re-running it only
re-applies passwords and grants.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import select

from mpr_api.auth import hash_password
from mpr_common.db import session_scope
from mpr_common.models import User

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"
MIN_PASSWORD = 12


def migrate() -> None:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(str(ALEMBIC_INI)), "head")


def _password() -> str:
    password = os.environ.get("MPR_USER_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < MIN_PASSWORD:
        sys.exit(f"The password needs at least {MIN_PASSWORD} characters")
    return password


def create_user(email: str, name: str, role: str, *, if_missing: bool = False) -> None:
    email = email.strip().lower()
    with session_scope() as session:
        if session.scalar(select(User).where(User.email == email)):
            if if_missing:
                print(f"{email} already exists")
                return
            sys.exit(f"{email} already exists (use set-password)")
        session.add(
            User(email=email, name=name, role=role, password_hash=hash_password(_password()))
        )
    print(f"created {role} {email}")


def set_password(email: str) -> None:
    email = email.strip().lower()
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email == email))
        if user is None:
            sys.exit(f"no user {email}")
        user.password_hash = hash_password(_password())
    print(f"password updated for {email}")


BOOTSTRAP_SQL = [
    "create extension if not exists vector",
    "create extension if not exists pg_trgm",
    # the master user must be a member to create schemas owned by these roles (RDS has no superuser)
    "grant mpr_app to current_user",
    "grant mpr_loader to current_user",
    "create schema if not exists app authorization mpr_app",
    "create schema if not exists serving authorization mpr_loader",
    "revoke create on schema public from public",
    "grant connect on database {db} to mpr_app, mpr_loader",
    "grant usage on schema serving to mpr_app",
    "grant select on all tables in schema serving to mpr_app",
    "alter default privileges for role mpr_loader in schema serving grant select on tables to mpr_app",
]


def bootstrap_db() -> None:
    import psycopg
    from psycopg import sql

    from mpr_common.settings import get_settings

    s = get_settings()
    need = ["MASTER_DB_USER", "MASTER_DB_PASSWORD", "APP_DB_PASSWORD", "LOADER_DB_PASSWORD"]
    missing = [k for k in need if not os.environ.get(k)]
    if missing:
        sys.exit(f"missing environment variables: {', '.join(missing)}")
    with psycopg.connect(
        host=s.postgres_host,
        port=s.postgres_port,
        dbname=s.postgres_db,
        user=os.environ["MASTER_DB_USER"],
        password=os.environ["MASTER_DB_PASSWORD"],
        sslmode=s.postgres_sslmode,
        autocommit=True,
        connect_timeout=20,
    ) as conn:
        for role, env in (("mpr_app", "APP_DB_PASSWORD"), ("mpr_loader", "LOADER_DB_PASSWORD")):
            exists = conn.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
            verb = "alter" if exists else "create"
            conn.execute(
                sql.SQL(verb + " role {} with login password {}").format(
                    sql.Identifier(role), sql.Literal(os.environ[env])
                )
            )
            print(f"{'altered' if exists else 'created'} role {role}")
        for stmt in BOOTSTRAP_SQL:
            conn.execute(stmt.format(db=sql.Identifier(s.postgres_db).as_string(conn)))
    print("database bootstrapped: roles mpr_app and mpr_loader, schemas app and serving")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    c = sub.add_parser("create-user")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", choices=["investigator", "admin"], default="investigator")
    s = sub.add_parser("set-password")
    s.add_argument("--email", required=True)
    sub.add_parser("bootstrap-db")
    c.add_argument("--if-missing", action="store_true", help="succeed quietly if the user exists")
    args = parser.parse_args()
    if args.cmd == "migrate":
        migrate()
    elif args.cmd == "create-user":
        create_user(args.email, args.name, args.role, if_missing=args.if_missing)
    elif args.cmd == "bootstrap-db":
        bootstrap_db()
    else:
        set_password(args.email)


if __name__ == "__main__":
    main()
