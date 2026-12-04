# syntax=docker/dockerfile:1
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
# Security updates of the base image's packages at build time (P103-S4, ADR 0282):
# a slim image can lag behind Debian's fixes by weeks.
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock ./
# Third-party dependencies first, from the lock alone (P100-S1, ADR 0271): a change to
# libs/ or this service then reuses this layer instead of reinstalling everything.
RUN uv sync --frozen --package cmis-connector --no-install-workspace
COPY libs/ libs/
COPY services/cmis-connector/ services/cmis-connector/

RUN uv sync --frozen --package cmis-connector
# Components file (P100-S1, ADR 0271): every Python distribution and Debian package in
# this image, frozen at build time - readable without running the service.
RUN uv run --frozen --no-sync --package cmis-connector python -m dms_common.components --name cmis-connector
LABEL org.opencontainers.image.title="cmis-connector" \
      dms.components="/app/META-INF/components.cdx.json"

WORKDIR /app/services/cmis-connector
EXPOSE 8000
# P105-S32: repositoryInfo carries the URLs a client calls next, built from
# the request; behind a reverse proxy, X-Forwarded-Proto/-Host give them.
# --frozen --no-sync (P105-S56): start what the image installed, offline. A
# plain `uv run` re-synced on every start and fetched the build backend from
# PyPI, which a pod without internet egress (NetworkPolicies) can't reach.
CMD ["uv", "run", "--frozen", "--no-sync", "uvicorn", "cmis_connector.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
