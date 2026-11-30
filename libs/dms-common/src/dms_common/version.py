"""A component's own version (P103-S4, ADR 0282): read from the installed
distribution, so `pyproject.toml` is the only place it is written. Used for
the registry registration, the CycloneDX file and anywhere else a service
reports what it is."""

from __future__ import annotations

from importlib import metadata


def component_version(distribution: str) -> str:
    """The installed version of `distribution` (e.g. "document-service"), or
    "0.0.0" if it isn't installed as a package (a bare source checkout)."""
    try:
        return metadata.version(distribution)
    except metadata.PackageNotFoundError:
        return "0.0.0"
