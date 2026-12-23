"""Fill the app's secrets in Secrets Manager (make app-secrets). Never prints a value.

    <prefix>/app/config     jwt_secret (generated once), demo_user_email / demo_user_password
                            (from .env DEMO_USER_*: the account `make app-user` creates)
    <prefix>/app/anthropic  ANTHROPIC_API_KEY from .env (empty: AI features off in AWS)
    <prefix>/db/passwords   app, loader: generated once (random, 32 bytes); the database roles get
                            them from the bootstrap task

Values come from the laptop and go straight to Secrets Manager, so they are never in code,
images, Terraform state or logs. Re-running changes only what differs; generated values are kept.

    --rotate jwt   new JWT signing key (then `make app-restart`: everyone signs in again)
    --rotate db    new passwords for mpr_app and mpr_loader (then `make app-bootstrap` sets them
                   on the database, and `make app-restart`)
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
ENV_DIR = ROOT / "infra" / "terraform" / "environments" / os.environ.get("TF_ENV", "dev")


def dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def secret_names() -> dict[str, str]:
    raw = subprocess.run(
        ["terraform", f"-chdir={ENV_DIR}", "output", "-json", "app_secret_names"],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "AWS_PROFILE": os.environ.get("TF_AWS_PROFILE", "mpr")},
    ).stdout
    return json.loads(raw)


def current(client, name: str) -> str | None:  # type: ignore[no-untyped-def]
    try:
        return str(client.get_secret_value(SecretId=name)["SecretString"])
    except ClientError as e:
        if e.response["Error"]["Code"] == "ResourceNotFoundException":  # no value yet
            return None
        raise


def put(client, name: str, value: str, old: str | None) -> None:  # type: ignore[no-untyped-def]
    if value == old:
        print(f"  {name}: unchanged")
        return
    client.put_secret_value(SecretId=name, SecretString=value)
    print(f"  {name}: {'set' if old is None else 'updated'}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fill the app's secrets from .env")
    parser.add_argument("--rotate", choices=["jwt", "db"], action="append", default=[])
    rotate = set(parser.parse_args().rotate)
    env = dotenv(ROOT / ".env")
    missing = [k for k in ("DEMO_USER_EMAIL", "DEMO_USER_PASSWORD") if not env.get(k)]
    if missing:
        sys.exit(f".env needs {', '.join(missing)} (the demo account for the deployed app)")
    if len(env["DEMO_USER_PASSWORD"]) < 12:
        sys.exit("DEMO_USER_PASSWORD needs at least 12 characters")

    names = secret_names()
    session = boto3.Session(
        profile_name=os.environ.get("TF_AWS_PROFILE", "mpr"),
        region_name=os.environ.get("AWS_REGION", "us-east-2"),
    )
    client = session.client("secretsmanager")
    print("app secrets:")

    old = current(client, names["app_config"])
    cfg = json.loads(old) if old else {}
    if "jwt" in rotate or "jwt_secret" not in cfg:
        cfg["jwt_secret"] = secrets.token_hex(32)
    cfg["demo_user_email"] = env["DEMO_USER_EMAIL"]
    cfg["demo_user_password"] = env["DEMO_USER_PASSWORD"]
    put(client, names["app_config"], json.dumps(cfg, sort_keys=True), old)

    old = current(client, names["anthropic"])
    put(client, names["anthropic"], env.get("ANTHROPIC_API_KEY", ""), old)
    if not env.get("ANTHROPIC_API_KEY"):
        print("  (no ANTHROPIC_API_KEY in .env: the deployed app runs without AI features)")

    old = current(client, names["db_passwords"])
    db = json.loads(old) if old else {}
    for role in ("app", "loader"):
        if "db" in rotate or role not in db:
            db[role] = secrets.token_urlsafe(32)
    put(client, names["db_passwords"], json.dumps(db, sort_keys=True), old)

    if "jwt" in rotate:
        print("next: make app-restart (everyone signs in again)")
    if "db" in rotate:
        print(
            "next: make app-bootstrap (sets the new passwords on the database), then make app-restart"
        )


if __name__ == "__main__":
    main()
