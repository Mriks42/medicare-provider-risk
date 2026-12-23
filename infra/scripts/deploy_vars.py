"""Record what is deployed in environments/<env>/deploy.auto.tfvars (git-ignored), which Terraform
loads after terraform.tfvars. Every plan then knows the current image tags and whether the app is
up, so a plain `make tf-plan` never plans to tear the app down or drop the pipeline task.

    python infra/scripts/deploy_vars.py app_enabled=true app_image_tag=abc123 ...
    python infra/scripts/deploy_vars.py --show
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

PATH = (
    Path(__file__).resolve().parents[1]
    / "terraform" / "environments" / os.environ.get("TF_ENV", "dev") / "deploy.auto.tfvars"
)  # fmt: skip
KEYS = {
    "app_enabled",
    "app_installed",
    "app_image_tag",
    "pipeline_image_tag",
    "db_snapshot_identifier",
}
LINE = re.compile(r'^(\w+)\s*=\s*"?([^"]*)"?\s*$')


def read() -> dict[str, str]:
    if not PATH.exists():
        return {}
    return {
        m.group(1): m.group(2) for line in PATH.read_text().splitlines() if (m := LINE.match(line))
    }


def write(values: dict[str, str]) -> None:
    lines = [
        "# Written by infra/scripts/deploy_vars.py (make app-push / app-up / app-down / app-destroy). Git-ignored."
    ]
    width = max((len(k) for k in values), default=0)  # aligned like `terraform fmt`
    for k in sorted(values):
        v = values[k]
        lines.append(f"{k:<{width}} = " + (v if v in ("true", "false") else f'"{v}"'))
    PATH.write_text("\n".join(lines) + "\n")


def main() -> None:
    values = read()
    if sys.argv[1:] == ["--show"]:
        for k in sorted(values):
            print(f"{k} = {values[k]}")
        return
    for arg in sys.argv[1:]:
        key, _, value = arg.partition("=")
        if key not in KEYS:
            sys.exit(f"unknown setting {key}; one of {sorted(KEYS)}")
        values[key] = value
    write(values)
    print(f"{PATH.name}: " + ", ".join(f"{k}={values[k]}" for k in sorted(values)))


if __name__ == "__main__":
    main()
