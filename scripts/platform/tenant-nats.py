#!/usr/bin/env python3
"""Tenant accounts on the platform's NATS (P105-S42, ADR 0288).

    scripts/platform/tenant-nats.py init                      # once per platform
    scripts/platform/tenant-nats.py add infra/platform/tenants/t2.env
    scripts/platform/tenant-nats.py remove infra/platform/tenants/t2.env

Every tenant gets its own NATS account (subjects, JetStream streams and
consumers of its own, invisible to other accounts). The account comes from the
tenant's env file: DMS_TENANT_ID and the user and password in NATS_URL
(nats://<tenant>:<password>@platform-nats:4222). The volume nats-accounts
holds one file per tenant, tenant-<id>.conf (password as a bcrypt hash), and
tenants.conf, which includes them; infra/nats/platform.conf reads it. After every change the
server reloads its configuration (SIGHUP) - running tenants keep running.

`init` switches the platform's existing NATS from `standalone` to `platform`:
it stops the server, moves its JetStream data from the global account to
account DMS (the platform's own installation), gives that account a user with
a generated password (bcrypt in the volume; there is no anonymous access, so a
tenant can't land in it), creates an empty tenants.conf and sets
NATS_CONFIG=platform and NATS_URL=nats://dms:<password>@nats:4222 in
infra/.env, so the platform's services and tests connect with it.
Start NATS again afterwards (`docker compose -f infra/docker-compose.yml up -d
nats`). Never switch back to `standalone` afterwards: the streams then live in
account DMS.

Environment: PLATFORM_NATS_CONTAINER (default dms-nats-1),
PLATFORM_NATS_DATA_VOLUME (dms_nats-data), PLATFORM_NATS_ACCOUNTS_VOLUME
(dms_nats-accounts). Needs `bcrypt` (the repository's .venv has it) and docker.
"""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import bcrypt

ROOT = Path(__file__).resolve().parents[2]
CONTAINER = os.environ.get("PLATFORM_NATS_CONTAINER", "dms-nats-1")
DATA_VOLUME = os.environ.get("PLATFORM_NATS_DATA_VOLUME", "dms_nats-data")
ACCOUNTS_VOLUME = os.environ.get("PLATFORM_NATS_ACCOUNTS_VOLUME", "dms_nats-accounts")
TENANT_ID = re.compile(r"^[a-z0-9-]+$")


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values


def tenant_of(env_file: str) -> tuple[str, str, str]:
    """(tenant id, user, password) from the tenant's env file."""
    env = read_env(Path(env_file))
    tenant = env.get("DMS_TENANT_ID", "")
    if not TENANT_ID.match(tenant):
        sys.exit(f"{env_file}: DMS_TENANT_ID missing or not a-z, 0-9, -")
    url = urlsplit(env.get("NATS_URL", ""))
    if not url.username or not url.password:
        sys.exit(f"{env_file}: NATS_URL needs user and password (nats://user:pass@host:4222)")
    return tenant, unquote(url.username), unquote(url.password)


def account_name(tenant: str) -> str:
    return "T_" + tenant.upper().replace("-", "_")


def volume_shell(script: str, *, stdin: str | None = None, volume: str = ACCOUNTS_VOLUME) -> str:
    """Runs a shell script in a throwaway container with the volume at /v."""
    result = subprocess.run(
        ["docker", "run", "--rm", "-i", "-v", f"{volume}:/v", "alpine:3", "sh", "-c", script],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def write_index() -> None:
    """tenants.conf includes every tenant file `tenant-<id>.conf` (paths
    relative to it) - and nothing else of the volume, such as the platform
    installation's platform-user.conf."""
    volume_shell(
        "cd /v && : > tenants.conf.new && "
        "for f in $(ls tenant-*.conf 2>/dev/null); do "
        'echo "include \\"$f\\"" >> tenants.conf.new; done && '
        "mv tenants.conf.new tenants.conf"
    )


def reload_server() -> None:
    running = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER],
        capture_output=True,
        text=True,
    ).stdout.strip()
    if running == "true":
        since = subprocess.run(
            ["docker", "exec", CONTAINER, "date", "-u", "+%Y-%m-%dT%H:%M:%SZ"],
            capture_output=True,
            text=True,
        ).stdout.strip()
        subprocess.run(["docker", "kill", "-s", "HUP", CONTAINER], check=True, capture_output=True)
        # A configuration the server can't parse is rejected on reload and the
        # old one stays active - only its log says so.
        time.sleep(1.5)
        log = subprocess.run(
            ["docker", "logs", "--since", since or "10s", CONTAINER],
            capture_output=True,
            text=True,
        )
        failed = [
            line for line in (log.stdout + log.stderr).splitlines() if "Failed to reload" in line
        ]
        if failed:
            sys.exit(f"{CONTAINER}: reload rejected, the old configuration stays: {failed[-1]}")
        print(f"{CONTAINER}: configuration reloaded")
    else:
        print(f"{CONTAINER} isn't running; the accounts apply at its next start")


def init() -> None:
    subprocess.run(["docker", "stop", CONTAINER], check=False, capture_output=True)
    moved = volume_shell(
        "cd /v && mkdir -p jetstream && "
        'if [ -d "jetstream/\\$G" ] && [ ! -d jetstream/DMS ]; then '
        'mv "jetstream/\\$G" jetstream/DMS && echo moved; fi',
        volume=DATA_VOLUME,
    )
    volume_shell("touch /v/tenants.conf")
    env_file = ROOT / "infra" / ".env"
    text = env_file.read_text() if env_file.exists() else ""
    if not re.search(r"^NATS_CONFIG=", text, re.M):
        text = text.rstrip("\n") + (
            "\n\n# P105-S42 (ADR 0288): this NATS serves the tenants of the platform"
            " (scripts/platform/tenant-nats.py init).\nNATS_CONFIG=platform\n"
        )
    has_user = volume_shell("test -s /v/platform-user.conf && echo yes || true").strip() == "yes"
    if not has_user or not re.search(r"^NATS_URL=nats://dms:", text, re.M):
        password = secrets.token_urlsafe(24)
        hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(11)).decode()
        volume_shell(
            "cat > /v/platform-user.conf",
            stdin=f'users: [ {{ user: "dms", password: "{hashed}" }} ]\n',
        )
        text = re.sub(r"^NATS_URL=.*\n?", "", text, flags=re.M).rstrip("\n") + (
            "\n# The platform installation's NATS user (account DMS), see tenant-nats.py.\n"
            f"NATS_URL=nats://dms:{password}@nats:4222\n"
        )
        print("account DMS has a new password (NATS_URL in infra/.env)")
    env_file.write_text(text if text.endswith("\n") else text + "\n")
    print(
        "JetStream data moved from the global account to DMS"
        if moved.strip()
        else "no JetStream data to move (already done or empty)"
    )
    print("NATS_CONFIG and NATS_URL are set in infra/.env; now restart NATS and the services:")
    print("  docker compose -f infra/docker-compose.yml up -d --no-build")


def add(env_file: str) -> None:
    tenant, user, password = tenant_of(env_file)
    if user == "dms":
        sys.exit("user 'dms' is the platform's own installation")
    hashed = bcrypt.hashpw(password.encode(), bcrypt.gensalt(11)).decode()
    block = (
        f"# Tenant {tenant} (scripts/platform/tenant-nats.py)\n"
        f"{account_name(tenant)}: {{\n"
        "  jetstream: enabled\n"
        f'  users: [ {{ user: "{user}", password: "{hashed}" }} ]\n'
        "}\n"
    )
    volume_shell(f"cat > /v/tenant-{tenant}.conf", stdin=block)
    write_index()
    reload_server()
    print(f"account {account_name(tenant)} for tenant {tenant} (user {user})")


def remove(env_file: str) -> None:
    tenant, user, password = tenant_of(env_file)
    deleted = delete_streams(user, password)
    volume_shell(f"rm -f /v/tenant-{tenant}.conf")
    write_index()
    reload_server()
    volume_shell(f"rm -rf /v/jetstream/{account_name(tenant)}", volume=DATA_VOLUME)
    print(f"account {account_name(tenant)} removed ({deleted} streams deleted)")


def delete_streams(user: str, password: str) -> int:
    """The tenant's streams, deleted through its own account while it still
    exists (the server then frees their storage)."""
    port = (
        subprocess.run(
            ["docker", "port", CONTAINER, "4222/tcp"], capture_output=True, text=True
        ).stdout.split("\n")[0]
        or ""
    ).strip()
    if not port:
        return 0
    import asyncio

    import nats

    async def run() -> int:
        connection = await nats.connect(
            f"nats://{user}:{password}@{port}", allow_reconnect=False, connect_timeout=5
        )
        try:
            js = connection.jetstream()
            names = [info.config.name for info in await js.streams_info()]
            for name in names:
                await js.delete_stream(name)
            return len(names)
        finally:
            await connection.close()

    try:
        return asyncio.run(run())
    except Exception as exc:  # noqa: BLE001 - removal continues, storage dir goes below
        print(f"streams not deleted through the account ({exc}); removing their storage")
        return 0


def main() -> None:
    if len(sys.argv) == 2 and sys.argv[1] == "init":
        init()
    elif len(sys.argv) == 3 and sys.argv[1] in ("add", "remove"):
        (add if sys.argv[1] == "add" else remove)(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
