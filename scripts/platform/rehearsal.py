#!/usr/bin/env python3
"""Rehearsal of the multi-tenant platform (P105-S52, ADR 0288): three tenants
from scratch through the operator's tools, the features across tenants, the
footprint, and their removal.

    DMS_FLEET_OPERATOR_TOKEN=… .venv/bin/python scripts/platform/rehearsal.py \\
        --report /tmp/rehearsal.json [--no-build] [--keep]

Runs on the development platform (the main Compose project with
fleet-management). Reads the platform's passwords from infra/.env, as the
operator's own steps do.

1. `dms platform tenant create` for t2 „Kreis Nord" (shared, from a template),
   t3 „Amt Süd" (shared) and t4 „Zweckverband" (Keycloak of its own); then
   each bundle's steps - database, NATS account, bucket, `tenant-up.sh`,
   `template-apply`, `broker-apply` - as printed (the tenants' env files
   stay in the bundle directory, never in infra/platform/tenants/).
2. Checks:
   - the template's object type is in t2;
   - a person of t3 admitted to t2 has both tenants and the switcher's list;
   - a share from t2 with a person of t3 (guest in t2, „Geteilt aus" at
     home after the relay) and a pending share with a person of t4;
   - suspending t3: its person can't sign in at t3 and isn't a guest in t2
     any more, while the person admitted to t2 still signs in there;
     resuming undoes it;
   - t4 is a platform tenant without a shared realm, with its login button.
3. Footprint per tenant: containers, memory, CPU, database size.
4. Removal (unless `--keep`): deletion with a second operator, then each
   removal step as printed.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
FLEET = os.environ.get("DMS_FLEET_URL", "http://localhost:8031")
PASSWORD = "Probe-12345"
TENANTS = {
    "t2": {"name": "Kreis Nord", "offset": 10000, "keycloak": "shared", "template": True},
    "t3": {"name": "Amt Süd", "offset": 20000, "keycloak": "shared", "template": False},
    "t4": {"name": "Zweckverband", "offset": 30000, "keycloak": "dedicated", "template": False},
}
TEMPLATE = {
    "schema_version": "1.0",
    "exported_at": "2026-12-04T00:00:00Z",
    "object_types": [
        {
            "name": "Bauakte",
            "applies_to": "folder",
            "attributes": [],
            "allowed_parent_types": ["$ROOT"],
            "icon": "folder",
            "allowed_child_folder_types": [],
            "allowed_document_types": [],
        }
    ],
}
http = httpx.Client(timeout=60.0)
results: list[dict] = []


def check(step: str, ok: bool | None, detail: object = "") -> None:
    outcome = "note" if ok is None else ("pass" if ok else "fail")
    results.append({"step": step, "outcome": outcome, "detail": str(detail)[:300]})
    mark = {"pass": "ok  ", "fail": "FAIL", "note": "note"}[outcome]
    print(f"{mark} {step}" + (f" ({detail})" if detail != "" else ""), flush=True)


def platform_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "infra/.env").read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    env = dict(os.environ)
    env["PLATFORM_POSTGRES_PASSWORD"] = values.get("POSTGRES_PASSWORD", "")
    env["PLATFORM_S3_ROOT_USER"] = values.get("MINIO_ROOT_USER", "")
    env["PLATFORM_S3_ROOT_PASSWORD"] = values.get("MINIO_ROOT_PASSWORD", "")
    return env


def read_env(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#") and "=" in line
    )


def dms(*args: str) -> dict:
    out = subprocess.run(
        [str(ROOT / ".venv/bin/dms"), "-o", "json", *args],
        capture_output=True, text=True, cwd=ROOT, timeout=600,
    )  # fmt: skip
    if out.returncode != 0:
        raise RuntimeError(f"dms {' '.join(args)}: {out.stderr or out.stdout}")
    return json.loads(out.stdout) if out.stdout.strip() else {}


def run_step(step: str, tenant: str, env_file: Path, env: dict, *, no_build: bool) -> None:
    """A bundle or removal step as printed: the `PLATFORM_…=…` prefix comes
    from the environment, the env file is the bundle's."""
    command = re.sub(r"^[A-Z0-9_]+=… ", "", step).replace(
        f"infra/platform/tenants/{tenant}.env", str(env_file)
    )
    args = shlex.split(command)
    if args[0] == "dms":
        dms(*args[1:])
        return
    if args[0] == "scripts/platform/tenant-up.sh" and len(args) == 2 and no_build:
        args.append("--no-build")
    answer = None
    if "--drop" in args:
        values = read_env(env_file)
        answer = values["POSTGRES_DB"] if "tenant-postgres" in args[0] else values["S3_BUCKET"]
    out = subprocess.run(
        args, cwd=ROOT, env=env, input=(answer + "\n") if answer else None,
        capture_output=True, text=True, timeout=1800,
    )  # fmt: skip
    if out.returncode != 0 and args[0] == "scripts/platform/tenant-up.sh":
        # One retry: a container that lost a start-up race is started again.
        out = subprocess.run(
            [*args[:2], "--no-build"], cwd=ROOT, env=env, capture_output=True, text=True,
            timeout=1800,
        )  # fmt: skip
        check(f"{tenant}: tenant-up needed a second start", None, out.returncode)
    if out.returncode != 0:
        raise RuntimeError(f"{command}: {out.stderr[-500:]}")


def gateway(t: str) -> str:
    return f"http://localhost:{8009 + TENANTS[t]['offset']}/api"


def login(t: str, username: str, password: str = PASSWORD) -> httpx.Response:
    return http.post(
        f"{gateway(t)}/auth-service/login", json={"username": username, "password": password}
    )


def bearer(t: str, username: str, password: str = PASSWORD) -> dict:
    r = login(t, username, password)
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def wait_ready(t: str) -> None:
    for _ in range(90):
        try:
            if login(t, "users-admin", "users-admin").status_code == 200:
                h = bearer(t, "users-admin", "users-admin")
                if (
                    http.get(f"{gateway(t)}/folder-service/folders/root", headers=h).status_code
                    < 500
                ):
                    return
        except httpx.HTTPError:
            pass
        time.sleep(5)
    raise RuntimeError(f"{t} didn't become ready")


def person(t: str, username: str) -> dict:
    admin = bearer(t, "users-admin", "users-admin")
    r = http.post(
        f"{gateway(t)}/auth-service/users",
        headers=admin,
        json={
            "username": username,
            "email": f"{username}@example.test",
            "first_name": username.split(".")[0].title(),
            "last_name": "Probe",
            "password": PASSWORD,
        },
    )
    r.raise_for_status()
    return r.json()


def claims(token: str) -> dict:
    part = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))


# --- phases --------------------------------------------------------------------


def create_tenants(bundle_dir: Path, env: dict, no_build: bool, env_files: dict[str, Path]) -> None:
    """Fills `env_files` as it goes, so a failure still removes what exists."""
    template = bundle_dir / "vorlage.json"
    template.write_text(json.dumps(TEMPLATE))
    for t, spec in TENANTS.items():
        args = [
            "platform", "tenant", "create", t, "--name", spec["name"],
            "--gateway", f"http://host.docker.internal:{8009 + spec['offset']}",
            "--compose-port-offset", str(spec["offset"]), "--bundle-dir", str(bundle_dir),
        ]  # fmt: skip
        if spec["keycloak"] == "dedicated":
            args += ["--component", "keycloak=dedicated"]
        if spec["template"]:
            args += ["--template", str(template)]
        created = dms(*args)
        env_files[t] = bundle_dir / f"{t}.env"
        check(
            f"{t}: created through fleet, bundle written", env_files[t].exists(), created["status"]
        )
        started = time.time()
        for step in created["steps"]:
            if "template-apply" in step or "broker-apply" in step:
                continue  # after the tenant is ready
            run_step(step, t, env_files[t], env, no_build=no_build)
        wait_ready(t)
        check(f"{t}: steps run, tenant ready", True, f"{round(time.time() - started)} s")
        for step in created["steps"]:
            if "template-apply" in step or "broker-apply" in step:
                run_step(step, t, env_files[t], env, no_build=no_build)
                check(f"{t}: {step.split()[3]}", True)


def scenarios() -> None:
    admin2 = bearer("t2", "users-admin", "users-admin")
    types = http.get(f"{gateway('t2')}/object-type-service/object-types", headers=admin2).json()
    check(
        "t2: object type „Bauakte“ from the template",
        any(o.get("name") == "Bauakte" for o in types),
    )

    # A person in two tenants.
    bert = person("t3", "bert.sued")
    r = http.post(
        f"{gateway('t2')}/auth-service/users/join",
        headers=admin2,
        json={"username": "bert.sued", "email": "bert.sued@example.test"},
    )
    check("t2 admits bert of t3", r.status_code == 200, r.status_code)
    token = login("t2", "bert.sued").json()["access_token"]
    check(
        "bert's token at t2 names t2 and t3",
        sorted(claims(token).get("og_tenant", [])) == ["t2", "t3"],
    )
    listed = http.get(
        f"{gateway('t2')}/auth-service/me/tenants", headers={"Authorization": f"Bearer {token}"}
    ).json()
    check(
        "the switcher lists both tenants", sorted(e["id"] for e in listed) == ["t2", "t3"], listed
    )

    # Shares.
    carla = person("t3", "carla.sued")
    folder = http.post(
        f"{gateway('t2')}/folder-service/folders", headers=admin2, json={"name": "Probe Bauakte"}
    ).json()
    for _ in range(40):
        if http.get(
            f"{gateway('t2')}/folder-service/folders/{folder['id']}", headers=admin2
        ).is_success:
            break
        time.sleep(1)
    base = {"resource_id": folder["id"], "resource_type": "folder", "label": "Probe Bauakte"}
    r = http.post(
        f"{gateway('t2')}/auth-service/shares",
        headers=admin2,
        json={**base, "tenant": "t3", "username": "carla.sued", "email": "carla.sued@example.test"},
    )
    check(
        "t2 shares a folder with carla (t3)",
        r.status_code == 201 and r.json()["state"] == "active",
        r.text[:120],
    )
    person("t4", "dora")
    r = http.post(
        f"{gateway('t2')}/auth-service/shares",
        headers=admin2,
        json={**base, "tenant": "t4", "username": "dora", "email": "dora@example.test"},
    )
    check(
        "t2 shares with dora (t4, own Keycloak): waits for her first sign-in",
        r.status_code == 201 and r.json()["state"] == "pending_person",
        r.text[:120],
    )
    guest = login("t2", "carla.sued")
    check(
        "carla signs in at t2 as a guest",
        guest.status_code == 200
        and claims(guest.json()["access_token"])["realm_access"]["roles"] == ["og-guest"],
    )
    gh = {"Authorization": f"Bearer {guest.json()['access_token']}"}
    check(
        "carla sees the shared folder",
        http.get(f"{gateway('t2')}/folder-service/folders/{folder['id']}", headers=gh).status_code
        == 200,
    )
    relay = http.post(
        f"{FLEET}/share-notices/relay",
        headers={"Authorization": f"Bearer {os.environ['DMS_FLEET_OPERATOR_TOKEN']}"},
    ).json()
    check("the platform relays the notices", relay.get("errors") == [], relay)
    received = http.get(
        f"{gateway('t3')}/auth-service/me/received-shares", headers=bearer("t3", "carla.sued")
    ).json()
    check(
        "carla's home t3 shows „Geteilt aus Kreis Nord“",
        [r["from_tenant_name"] for r in received] == ["Kreis Nord"],
        received,
    )

    # Suspension.
    dms("platform", "tenant", "suspend", "t3")
    check("t3 suspended: carla can't sign in at t3", login("t3", "carla.sued").status_code == 401)
    check("t3 suspended: carla is no guest in t2", login("t2", "carla.sued").status_code == 401)
    check(
        "t3 suspended: bert, admitted to t2, still signs in there",
        login("t2", "bert.sued").status_code == 200,
    )
    dms("platform", "tenant", "resume", "t3")
    check("t3 resumed: carla signs in at t3 again", login("t3", "carla.sued").status_code == 200)
    check("t3 resumed: carla is a guest in t2 again", login("t2", "carla.sued").status_code == 200)

    # The dedicated tenant.
    mode = http.get(
        f"{gateway('t4')}/auth-service/tenant-mode",
        headers=bearer("t4", "users-admin", "users-admin"),
    ).json()
    check(
        "t4 is a platform tenant without a shared realm",
        mode == {"tenant": "t4", "shared_realm": False},
        mode,
    )
    offered = http.get(f"{gateway('t2')}/auth-service/saml-idps/public").json()
    check(
        "t2's login page offers „Zweckverband“",
        {"alias": "tenant:t4", "display_name": "Zweckverband"} in offered,
        offered,
    )
    _ = bert, carla


def footprint() -> dict:
    result = {}
    for t in TENANTS:
        ids = subprocess.run(
            ["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project=dms-{t}"],
            capture_output=True, text=True,
        ).stdout.split()  # fmt: skip
        stats = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}|{{.CPUPerc}}", *ids],
            capture_output=True, text=True,
        ).stdout.splitlines()  # fmt: skip
        memory = cpu = 0.0
        for line in stats:
            used, _, percent = line.partition("|")
            value = used.split("/")[0].strip()
            number = float(re.sub(r"[^0-9.]", "", value) or 0)
            memory += (
                number / 1024
                if value.endswith("MiB")
                else number
                if value.endswith("GiB")
                else number / 1024 / 1024
            )
            cpu += float(percent.strip().rstrip("%") or 0)
        size = subprocess.run(
            ["docker", "exec", "dms-postgres-1", "psql", "-U", "dms", "-d", "dms", "-At", "-c",
             f"select pg_database_size('dms_{t}')"],
            capture_output=True, text=True,
        ).stdout.strip()  # fmt: skip
        result[t] = {
            "containers": len(ids),
            "memory_gib": round(memory, 2),
            "cpu_percent": round(cpu, 1),
            "database_mib": round(int(size or 0) / 1024 / 1024, 1),
        }
        check(f"{t}: footprint", None, result[t])
    return result


def remove(env_files: dict[str, Path], env: dict) -> None:
    second = http.post(
        f"{FLEET}/operators",
        headers={"Authorization": f"Bearer {os.environ['DMS_FLEET_OPERATOR_TOKEN']}"},
        json={"name": "rehearsal-approver"},
    ).json()
    try:
        for t in [t for t in TENANTS if t in env_files]:
            dms("platform", "tenant", "delete", t)
            approved = subprocess.run(
                [str(ROOT / ".venv/bin/dms"), "-o", "json",
                 "platform", "tenant", "delete-approve", t],
                capture_output=True, text=True, cwd=ROOT,
                env={**os.environ, "DMS_FLEET_OPERATOR_TOKEN": second["token"]},
            )  # fmt: skip
            answer = json.loads(approved.stdout)
            check(
                f"{t}: deleted with a second operator",
                answer["tenant"]["status"] == "deleted",
                answer.get("keycloak"),
            )
            for step in answer["removal_steps"]:
                try:
                    run_step(step, t, env_files[t], env, no_build=True)
                except RuntimeError as exc:
                    check(f"{t}: removal step {step.split()[0]}", False, exc)
            check(f"{t}: removal steps run", True)
    finally:
        subprocess.run(
            ["docker", "exec", "dms-postgres-1", "psql", "-U", "dms", "-d", "dms", "-c",
             f"delete from fleet.fleet_operator where id='{second['id']}';"
             "delete from fleet.tenant where status='deleted' and id in ('t2','t3','t4');"],
            capture_output=True,
        )  # fmt: skip


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--report", type=Path)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--keep", action="store_true", help="keep the three tenants")
    args = parser.parse_args()
    if not os.environ.get("DMS_FLEET_OPERATOR_TOKEN"):
        print("DMS_FLEET_OPERATOR_TOKEN is needed (a fleet operator's token)", file=sys.stderr)
        return 2
    env = platform_env()
    bundle_dir = Path(tempfile.mkdtemp(prefix="og-doc-rehearsal-"))
    started = time.time()
    env_files: dict[str, Path] = {}
    usage: dict = {}
    try:
        create_tenants(bundle_dir, env, args.no_build, env_files)
        scenarios()
        usage = footprint()
    except Exception as exc:  # noqa: BLE001 - reported, then removed
        check("rehearsal ran through", False, exc)
    finally:
        if not args.keep and env_files:
            remove(env_files, env)
        for f in bundle_dir.glob("*"):
            f.unlink()
        bundle_dir.rmdir()
    counts = {o: sum(r["outcome"] == o for r in results) for o in ("pass", "fail", "note")}
    report = {
        "minutes": round((time.time() - started) / 60, 1),
        "counts": counts,
        "footprint": usage,
        "results": results,
    }
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(f"\n{counts} in {report['minutes']} min")
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    sys.exit(main())
