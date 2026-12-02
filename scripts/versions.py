#!/usr/bin/env python3
"""Versions of OG Doc (P103-S4, ADR 0282).

Every component carries its own SemVer version, raised only when it changes:
- the services, libraries and tools (`pyproject.toml`);
- the frontends (`package.json`);
- the Office add-ins (their manifests).

A product release (`VERSION`, `releases/<version>.json`) lists the
component versions it consists of and sets the Helm chart's version and
image tags.

    scripts/versions.py list
    scripts/versions.py bump patch document-service user-ui …
    scripts/versions.py release 1.0.1 --notes "…"
    scripts/versions.py check

`bump` changes only the version fields; the changelog entry
(`CHANGELOG.md`) is written by hand, naming the closed CVE ids. Standard
library only, so it runs before any environment exists."""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
# Directories under libs/ without a Python package (see the root pyproject's
# workspace exclude).
_NOT_COMPONENTS = {"dms-ui", "dms-showcase", "dms-a11y"}


@dataclass
class Component:
    name: str
    kind: str  # service | library | tool | frontend | addin
    path: Path  # the file holding the version
    version: str

    @property
    def relative(self) -> str:
        return str(self.path.relative_to(ROOT))


# --- reading and writing one version ------------------------------------------------

_PYPROJECT = re.compile(r'(?m)^(version\s*=\s*")([^"]+)(")')
_PACKAGE_JSON = re.compile(r'(?m)^(  "version":\s*")([^"]+)(")')
_LIBREOFFICE = re.compile(r'(<version value=")([^"]+)(")')
_OFFICE = re.compile(r"(<Version>)(\d+\.\d+\.\d+)(\.\d+</Version>)")


def _pattern(path: Path) -> re.Pattern:
    if path.name == "pyproject.toml":
        return _PYPROJECT
    if path.name == "package.json":
        return _PACKAGE_JSON
    if path.name == "description.xml":
        return _LIBREOFFICE
    return _OFFICE


def _read(path: Path) -> str:
    match = _pattern(path).search(path.read_text(encoding="utf-8"))
    if not match:
        raise SystemExit(f"{path}: keine Version gefunden")
    return match.group(2)


def _write(path: Path, version: str) -> None:
    text = path.read_text(encoding="utf-8")
    new, count = _pattern(path).subn(lambda m: m.group(1) + version + m.group(3), text, count=1)
    if count != 1:
        raise SystemExit(f"{path}: Version nicht ersetzt")
    path.write_text(new, encoding="utf-8")


def components() -> list[Component]:
    found: list[Component] = []
    for kind, pattern in (
        ("service", "services/*/pyproject.toml"),
        ("library", "libs/*/pyproject.toml"),
        ("tool", "tools/*/pyproject.toml"),
        ("frontend", "apps/*/package.json"),
    ):
        for path in sorted(ROOT.glob(pattern)):
            if path.parent.name in _NOT_COMPONENTS:
                continue
            found.append(Component(path.parent.name, kind, path, _read(path)))
    for name, relative in (
        ("libreoffice-addin", "apps/libreoffice-addin/description.xml"),
        ("office-addin-manifest", "apps/office-addin/manifest.xml"),
    ):
        path = ROOT / relative
        if path.exists():
            found.append(Component(name, "addin", path, _read(path)))
    return found


def _bumped(version: str, part: str) -> str:
    match = SEMVER.match(version)
    if not match:
        raise SystemExit(f"keine SemVer-Version: {version!r}")
    major, minor, patch = (int(x) for x in match.groups())
    if part == "major":
        return f"{major + 1}.0.0"
    if part == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


# --- the product release ---------------------------------------------------------------

CHART = ROOT / "infra/k8s/dms/Chart.yaml"
VALUES = ROOT / "infra/k8s/dms/values.yaml"
VERSION_FILE = ROOT / "VERSION"
RELEASES = ROOT / "releases"


def _set_chart(version: str) -> None:
    text = CHART.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^version: .*$", f"version: {version}", text, count=1)
    text = re.sub(r"(?m)^appVersion: .*$", f'appVersion: "{version}"', text, count=1)
    CHART.write_text(text, encoding="utf-8")


def _set_image_tags(by_name: dict[str, str]) -> list[str]:
    """Each `image: {repository: dms/<name>, tag: …}` gets that component's
    version; images from elsewhere (postgres, keycloak, …) stay as they are."""
    lines = VALUES.read_text(encoding="utf-8").split("\n")
    changed: list[str] = []
    for index, line in enumerate(lines):
        match = re.match(r"^(\s*)repository: dms/([\w-]+)\s*$", line)
        if not match or match.group(2) not in by_name or index + 1 >= len(lines):
            continue
        tag = re.match(r"^(\s*)tag: [^#]*?(\s*#.*)?$", lines[index + 1])
        if tag:
            comment = tag.group(2) or ""  # a note on the line stays
            lines[index + 1] = f'{tag.group(1)}tag: "{by_name[match.group(2)]}"{comment}'
            changed.append(match.group(2))
    VALUES.write_text("\n".join(lines), encoding="utf-8")
    return changed


def release(version: str, notes: str) -> None:
    if not SEMVER.match(version):
        raise SystemExit(f"keine SemVer-Version: {version!r}")
    target = RELEASES / f"{version}.json"
    if target.exists():
        raise SystemExit(
            f"{target.relative_to(ROOT)} gibt es schon - Releases werden nicht überschrieben"
        )
    found = components()
    by_name = {c.name: c.version for c in found}
    RELEASES.mkdir(exist_ok=True)
    manifest = {
        "product": "OG Doc",
        "version": version,
        "date": date.today().isoformat(),
        "notes": notes,
        "components": {c.name: {"kind": c.kind, "version": c.version} for c in found},
    }
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    VERSION_FILE.write_text(version + "\n", encoding="utf-8")
    _freeze_api_contract(version)
    _set_chart(version)
    tagged = _set_image_tags(by_name)
    print(f"OG Doc {version}: {len(found)} Komponenten, {len(tagged)} Image-Tags im Helm-Chart")


def _freeze_api_contract(version: str) -> None:
    """The released API contract (P105-S29, ADR 0287): a copy of
    docs/api/og-doc-api.json under the release's version, the baseline the
    breaking-change check of `scripts/api-contract.py` compares against."""
    current = ROOT / "docs" / "api" / "og-doc-api.json"
    if not current.exists():
        return
    contract = json.loads(current.read_text(encoding="utf-8"))
    contract["info"]["version"] = version
    text = json.dumps(contract, ensure_ascii=False, indent=2) + "\n"
    # The working copy follows VERSION, as `api-contract.py build` writes it.
    current.write_text(text, encoding="utf-8")
    target = ROOT / "docs" / "api" / "releases" / f"og-doc-api-{version}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def check() -> int:
    """Consistency: SemVer everywhere; VERSION, the chart and the latest
    release agree; every component of the latest release still exists."""
    problems: list[str] = []
    found = components()
    for c in found:
        if not SEMVER.match(c.version):
            problems.append(f"{c.relative}: {c.version!r} ist keine SemVer-Version")
    product = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else None
    chart = CHART.read_text(encoding="utf-8")
    if product:
        if f"version: {product}" not in chart or f'appVersion: "{product}"' not in chart:
            problems.append(f"Chart.yaml passt nicht zu VERSION {product}")
        manifest_path = RELEASES / f"{product}.json"
        if not manifest_path.exists():
            problems.append(f"releases/{product}.json fehlt")
        else:
            listed = json.loads(manifest_path.read_text(encoding="utf-8"))["components"]
            current = {c.name: c.version for c in found}
            for name, entry in listed.items():
                if name not in current:
                    problems.append(
                        f"{name} steht in releases/{product}.json, existiert aber nicht"
                    )
                elif _key(current[name]) < _key(entry["version"]):
                    problems.append(
                        f"{name}: {current[name]} ist älter als im Release ({entry['version']})"
                    )
    for line in problems:
        print(line, file=sys.stderr)
    print("Versionen stimmig" if not problems else f"{len(problems)} Probleme")
    return 1 if problems else 0


def _key(version: str) -> tuple[int, int, int]:
    match = SEMVER.match(version)
    return tuple(int(x) for x in match.groups()) if match else (0, 0, 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Versionen von OG Doc (ADR 0282)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    bump = sub.add_parser("bump")
    bump.add_argument("part", choices=["patch", "minor", "major"])
    bump.add_argument("names", nargs="+")
    set_all = sub.add_parser("set-all", help="alle Komponenten auf eine Version (Ausgangsstand)")
    set_all.add_argument("version")
    rel = sub.add_parser("release")
    rel.add_argument("version")
    rel.add_argument("--notes", default="")
    sub.add_parser("check")
    args = parser.parse_args(argv)

    if args.command == "list":
        for c in components():
            print(f"{c.name:34} {c.kind:9} {c.version:9} {c.relative}")
        return 0
    if args.command == "bump":
        by_name = {c.name: c for c in components()}
        unknown = [n for n in args.names if n not in by_name]
        if unknown:
            raise SystemExit(f"unbekannte Komponenten: {', '.join(unknown)}")
        for name in args.names:
            c = by_name[name]
            new = _bumped(c.version, args.part)
            _write(c.path, new)
            print(f"{name}: {c.version} -> {new}")
        return 0
    if args.command == "set-all":
        if not SEMVER.match(args.version):
            raise SystemExit(f"keine SemVer-Version: {args.version!r}")
        for c in components():
            _write(c.path, args.version)
        print(f"alle Komponenten auf {args.version}")
        return 0
    if args.command == "release":
        release(args.version, args.notes)
        return 0
    return check()


if __name__ == "__main__":
    raise SystemExit(main())
