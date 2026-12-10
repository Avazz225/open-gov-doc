"""`scripts/versions.py changed` (P107-S5, ADR 0291) against a throwaway git
repository: a component changed since the release, or using a changed
library, is listed until its version is raised."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "versions", Path(__file__).resolve().parents[1] / "versions.py"
)
versions = importlib.util.module_from_spec(SPEC)
sys.modules["versions"] = versions  # dataclasses look their module up
SPEC.loader.exec_module(versions)


def _pyproject(name: str, version: str, deps: list[str]) -> str:
    listed = "".join(f'    "{d}",\n' for d in deps)
    return f'[project]\nname = "{name}"\nversion = "{version}"\ndependencies = [\n{listed}]\n'


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_changed_since_release(tmp_path, monkeypatch):
    root = tmp_path
    (root / "services/akten-service/src").mkdir(parents=True)
    (root / "libs/dms-kern/src").mkdir(parents=True)
    (root / "services/akten-service/pyproject.toml").write_text(
        _pyproject("akten-service", "1.0.0", ["fastapi>=0.1", "dms-kern"])
    )
    (root / "libs/dms-kern/pyproject.toml").write_text(_pyproject("dms-kern", "1.0.0", []))
    (root / "libs/dms-kern/src/kern.py").write_text("A = 1\n")
    (root / "VERSION").write_text("1.0.0\n")
    (root / "releases").mkdir()
    (root / "releases/1.0.0.json").write_text(
        json.dumps(
            {
                "version": "1.0.0",
                "components": {
                    "akten-service": {"kind": "service", "version": "1.0.0"},
                    "dms-kern": {"kind": "library", "version": "1.0.0"},
                },
            }
        )
    )
    _git(root, "init", "-q")
    _git(root, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "add", ".")
    _git(root, "-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-qm", "r")
    for name, value in (
        ("ROOT", root),
        ("RELEASES", root / "releases"),
        ("VERSION_FILE", root / "VERSION"),
    ):
        monkeypatch.setattr(versions, name, value)

    assert versions.changed_since_release() == ("1.0.0", [])
    # A library change (not yet committed) concerns the library and its user;
    # a test or a document alone doesn't count.
    (root / "libs/dms-kern/src/kern.py").write_text("A = 2\n")
    (root / "services/akten-service/README.md").write_text("Doku\n")
    product, pending = versions.changed_since_release()
    names = {name: reasons for name, _, reasons in pending}
    assert product == "1.0.0" and set(names) == {"akten-service", "dms-kern"}
    assert "dms-kern" in names["akten-service"][0]
    # Raised components leave the list.
    (root / "libs/dms-kern/pyproject.toml").write_text(_pyproject("dms-kern", "1.0.1", []))
    (root / "services/akten-service/pyproject.toml").write_text(
        _pyproject("akten-service", "1.0.1", ["fastapi>=0.1", "dms-kern"])
    )
    assert versions.changed_since_release() == ("1.0.0", [])
