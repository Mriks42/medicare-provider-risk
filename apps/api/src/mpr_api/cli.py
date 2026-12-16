"""Admin commands for the API database.

    uv run python -m mpr_api.cli migrate                                  # alembic upgrade head
    uv run python -m mpr_api.cli create-user --email a@b.org --name "A B" # asks for a password
    uv run python -m mpr_api.cli set-password --email a@b.org

The password is read with a hidden prompt, or from MPR_USER_PASSWORD for scripted setups. It is
never printed or logged.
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


def create_user(email: str, name: str, role: str) -> None:
    email = email.strip().lower()
    with session_scope() as session:
        if session.scalar(select(User).where(User.email == email)):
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
    args = parser.parse_args()
    if args.cmd == "migrate":
        migrate()
    elif args.cmd == "create-user":
        create_user(args.email, args.name, args.role)
    else:
        set_password(args.email)


if __name__ == "__main__":
    main()
