"""xdomea packages (P105-S4): a message and the files it names.

A package is a ZIP or a directory. The message is an XML file whose root is
an xdomea message - by the specification named `<uuid>_<message>.xml`
(`…_Abgabe.Abgabe.0401.xml`), in OG Doc's own export `abgabe.xml`. The files
of a `Primaerdokument/Dateiname` sit next to it; OG Doc's own export puts
them into `dokumente/`. Both layouts are read."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import PurePosixPath

from dms_xdomea.schema import is_message

# How deep below the package root a message file is looked for.
_MESSAGE_DEPTH = 1


def message_candidates(names: Iterable[str]) -> list[str]:
    """XML files near the package root, the specification's own message name
    first."""
    found = [
        n
        for n in names
        if n.lower().endswith(".xml") and n.count("/") <= _MESSAGE_DEPTH and not n.endswith("/")
    ]
    return sorted(found, key=lambda n: (".0401" not in n and ".0503" not in n, n.count("/"), n))


def find_message(names: Iterable[str], read: Callable[[str], bytes]) -> str | None:
    """The package's message file, or `None`. `read` returns a file's bytes;
    only XML files near the root are read."""
    for name in message_candidates(names):
        if is_message(read(name)):
            return name
    return None


def resolve_file(names: set[str], message_name: str, dateiname: str) -> str | None:
    """The package entry of a `Dateiname`: next to the message, in
    `dokumente/`, or a single entry of that file name anywhere."""
    base = str(PurePosixPath(message_name).parent)
    base = "" if base == "." else f"{base}/"
    for candidate in (f"{base}{dateiname}", f"{base}dokumente/{dateiname}"):
        if candidate in names:
            return candidate
    leaf = PurePosixPath(dateiname).name
    matches = [n for n in names if PurePosixPath(n).name == leaf]
    return matches[0] if len(matches) == 1 else None
