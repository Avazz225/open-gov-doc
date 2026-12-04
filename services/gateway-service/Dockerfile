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
RUN uv sync --frozen --package gateway-service --no-install-workspace
COPY libs/ libs/
COPY services/gateway-service/ services/gateway-service/
# The published API contract (P105-S29, ADR 0287), served at /api/openapi.json.
COPY docs/api/og-doc-api.json docs/api/og-doc-api.json

RUN uv sync --frozen --package gateway-service
# Components file (P100-S1, ADR 0271): every Python distribution and Debian package in
# this image, frozen at build time - readable without running the service.
RUN uv run --frozen --no-sync --package gateway-service python -m dms_common.components --name gateway-service
LABEL org.opencontainers.image.title="gateway-service" \
      dms.components="/app/META-INF/components.cdx.json"

WORKDIR /app/services/gateway-service
EXPOSE 8000
# --frozen --no-sync (P105-S56): start what the image installed, offline. A
# plain `uv run` re-synced on every start and fetched the build backend from
# PyPI, which a pod without internet egress (NetworkPolicies) can't reach.
CMD ["uv", "run", "--frozen", "--no-sync", "uvicorn", "gateway_service.main:app", "--host", "0.0.0.0", "--port", "8000"]
