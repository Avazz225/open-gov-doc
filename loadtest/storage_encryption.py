"""Performance of the envelope encryption at rest (P105-S59, ADR 0289
Decision 3).

Three measurements, on this machine:

1. **Crypto alone:** encrypt and decrypt (AES-256-GCM with a wrapped data
   key) per object size, single core, MB/s.
2. **Write and read through MinIO:** the same objects written and read raw
   and through `EncryptingBackend`, median latency per size and the
   overhead in percent.
3. **The job:** N existing plaintext objects (in MinIO, with their database
   rows) encrypted by `rotation.process`, then rotated to a second master
   key - copies per second and MB/s.

Runs against the Compose stack's PostgreSQL and MinIO, but in a database
and a bucket of its own (`dms_bench_encryption`, `bench-encryption`), both
removed at the end - the development data isn't touched.

    .venv/bin/python loadtest/storage_encryption.py [--objects 1000] [--size-kb 100]
        [--report loadtest/results/storage-encryption-<date>.json]

Reads POSTGRES_PASSWORD, MINIO_ROOT_USER and MINIO_ROOT_PASSWORD from
infra/.env.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import os
import statistics
import time
from datetime import date
from pathlib import Path

import asyncpg
from dms_db_base import build_engine, make_session_factory
from storage_service import encryption, migrations, replication, repository, rotation
from storage_service.backends.s3_backend import S3Backend

ROOT = Path(__file__).resolve().parents[1]
DB = "dms_bench_encryption"
BUCKET = "bench-encryption"
SIZES_KB = [4, 100, 1024, 10 * 1024]


def env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "infra" / ".env").read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"')
    return values


def provider(current: str, *ids: str) -> encryption.StaticKeyProvider:
    keys = {i: base64.b64encode(hashlib.sha256(i.encode()).digest()).decode() for i in ids}
    return encryption.StaticKeyProvider(keys, current)


def crypto_alone(repeat: int = 5) -> list[dict]:
    keys = provider("b1", "b1")
    rows = []
    for size_kb in SIZES_KB:
        data = os.urandom(size_kb * 1024)
        enc = []
        dec = []
        for _ in range(repeat):
            t0 = time.perf_counter()
            blob = encryption.encrypt(data, keys)
            enc.append(time.perf_counter() - t0)
            t0 = time.perf_counter()
            assert encryption.decrypt(blob, keys) == data
            dec.append(time.perf_counter() - t0)
        mb = size_kb / 1024
        rows.append(
            {
                "size_kb": size_kb,
                "encrypt_ms": round(statistics.median(enc) * 1000, 3),
                "decrypt_ms": round(statistics.median(dec) * 1000, 3),
                "encrypt_mb_s": round(mb / statistics.median(enc)),
                "decrypt_mb_s": round(mb / statistics.median(dec)),
                "header_bytes": len(blob) - len(data) - 16,
            }
        )
    return rows


async def through_minio(raw: S3Backend, repeat: int = 7) -> list[dict]:
    wrapped = encryption.EncryptingBackend(raw, provider("b1", "b1"))
    rows = []
    for size_kb in SIZES_KB:
        data = os.urandom(size_kb * 1024)
        timings: dict[str, list[float]] = {k: [] for k in ("w_raw", "r_raw", "w_enc", "r_enc")}
        for i in range(repeat):
            for name, backend in (("raw", raw), ("enc", wrapped)):
                key = f"latency/{name}/{size_kb}/{i}"
                t0 = time.perf_counter()
                await backend.write(key, data)
                timings[f"w_{name}"].append(time.perf_counter() - t0)
                t0 = time.perf_counter()
                assert await backend.read(key) == data
                timings[f"r_{name}"].append(time.perf_counter() - t0)
        med = {k: statistics.median(v) * 1000 for k, v in timings.items()}
        rows.append(
            {
                "size_kb": size_kb,
                "write_ms_plain": round(med["w_raw"], 2),
                "write_ms_encrypted": round(med["w_enc"], 2),
                "read_ms_plain": round(med["r_raw"], 2),
                "read_ms_encrypted": round(med["r_enc"], 2),
                "write_overhead_pct": round(100 * (med["w_enc"] / med["w_raw"] - 1), 1),
                "read_overhead_pct": round(100 * (med["r_enc"] / med["r_raw"] - 1), 1),
            }
        )
    return rows


async def the_job(dsn: str, raw: S3Backend, objects: int, size_kb: int) -> dict:
    os.environ["DMS_DB_POOL_SIZE"] = "10"  # room for 8 workers and the batch query
    engine = build_engine(dsn)
    await migrations.build_runner(engine).run()
    factory = make_session_factory(engine)
    off = encryption.EncryptingBackend(raw, provider(None, "b1", "b2"))  # type: ignore[arg-type]
    started = time.perf_counter()
    async with factory() as session:
        for i in range(objects):
            data = os.urandom(size_kb * 1024)
            key = f"job/{i:06d}"
            checksum = hashlib.sha256(data).hexdigest()
            await repository.upsert_metadata(
                session, object_key=key, backend="bench", checksum_sha256=checksum,
                size_bytes=len(data), content_type=None,
            )  # fmt: skip
            await replication.write_to_targets(
                session, backends={"bench": off}, targets=["bench"], key=key, data=data,
                checksum=checksum,
            )  # fmt: skip
            if i % 200 == 199:
                await session.commit()
        await session.commit()
    seeded = time.perf_counter() - started

    results: dict = {}

    async def run(phase: str, keys: encryption.StaticKeyProvider, concurrency: int) -> None:
        backends = {"bench": encryption.EncryptingBackend(raw, keys)}
        async with factory() as session:
            report = await rotation.process(
                session, backends=backends, provider=keys, lock_target_ids=set(), batch=200,
                max_seconds=3600, session_factory=factory, concurrency=concurrency,
            )  # fmt: skip
        done = report["encrypted"] + report["rewrapped"] + report["recorded"]
        assert done == objects and report["failed"] == 0, report
        results[phase] = {
            "concurrency": concurrency,
            "copies": done,
            "seconds": report["seconds"],
            "copies_per_second": report["copies_per_second"],
            "mb_per_second": round(done * size_kb / 1024 / report["seconds"], 1),
        }

    # Existing plaintext encrypted with the service's default concurrency,
    # then rotations back and forth at 1, 2, 4 and 8 copies at a time (the
    # same I/O per copy: read, write, row lock, commit).
    await run("encrypt_existing", provider("b1", "b1", "b2"), 2)
    for i, concurrency in enumerate((1, 2, 4, 8)):
        current = "b2" if i % 2 == 0 else "b1"
        await run(f"rotate_c{concurrency}", provider(current, "b1", "b2"), concurrency)
    # Fixity across everything afterwards (the last rotation went to b1).
    keys = provider("b1", "b1", "b2")
    backends = {"bench": encryption.EncryptingBackend(raw, keys)}
    async with factory() as session:
        t0 = time.perf_counter()
        sweep = await replication.verify_pending(
            session, backends=backends, limit=objects, interval_seconds=86400
        )
        await session.commit()
        results["fixity_after"] = {**sweep, "seconds": round(time.perf_counter() - t0, 2)}
    await engine.dispose()
    return {"objects": objects, "size_kb": size_kb, "seed_seconds": round(seeded, 2), **results}


async def main() -> tuple[dict, str]:
    parser = argparse.ArgumentParser()
    parser.add_argument("--objects", type=int, default=1000)
    parser.add_argument("--size-kb", type=int, default=100)
    parser.add_argument(
        "--report",
        default=str(ROOT / "loadtest" / "results" / f"storage-encryption-{date.today()}.json"),
    )
    args = parser.parse_args()
    e = env()
    admin = await asyncpg.connect(
        host="localhost", user="dms", password=e["POSTGRES_PASSWORD"], database="dms"
    )
    await admin.execute(f"DROP DATABASE IF EXISTS {DB}")
    await admin.execute(f"CREATE DATABASE {DB}")
    dsn = f"postgresql+asyncpg://dms:{e['POSTGRES_PASSWORD']}@localhost:5432/{DB}"
    raw = S3Backend(
        endpoint_url="http://localhost:9000", access_key=e["MINIO_ROOT_USER"],
        secret_key=e["MINIO_ROOT_PASSWORD"], bucket=BUCKET, region="us-east-1",
    )  # fmt: skip
    await raw.ensure_bucket()
    try:
        report = {
            "date": str(date.today()),
            "machine": f"{os.cpu_count()} logical CPUs; Compose PostgreSQL and MinIO, same host",
            "crypto_alone": crypto_alone(),
            "through_minio": await through_minio(raw),
            "job": await the_job(dsn, raw, args.objects, args.size_kb),
        }
    finally:
        await _empty_bucket(raw)
        await admin.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        await admin.close()
    return report, args.report


async def _empty_bucket(raw: S3Backend) -> None:
    async with raw._client() as s3:  # noqa: SLF001 - the bench's own bucket only
        paginator = s3.get_paginator("list_objects_v2")
        async for page in paginator.paginate(Bucket=BUCKET):
            # One by one: the pinned MinIO wants Content-MD5 on a bulk delete,
            # which current botocore no longer sends.
            for obj in page.get("Contents", []):
                await s3.delete_object(Bucket=BUCKET, Key=obj["Key"])
        await s3.delete_bucket(Bucket=BUCKET)


if __name__ == "__main__":
    result, path = asyncio.run(main())
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
