"""THE list of every module a frozen server build holds, written beside the build.

The Windows installer and the macOS app run a PyInstaller bundle, which holds
only the modules its build collected, so what a community driver may import
there is what the bundle holds. Each release build writes that list
(``openavc-<version>-windows-modules.txt``, and one per macOS architecture),
and the release publishes it with the installers. openavc-drivers builds its
per-release list from those files (``scripts/frozen_build_modules.py``) and
holds every driver's imports to it.

The list is read from the build's output, so it is what ships: the modules in
the executable's own archive and its PYZ, the standard library's base zip, the
module files beside them, and the modules compiled into the interpreter
itself (the build interpreter's, which the bundle carries). Nothing in the
bundle runs.

    python installer/frozen_modules.py dist/openavc dist/openavc-0.43.0-windows-modules.txt
"""

from __future__ import annotations

import argparse
import sys
import zipfile
from collections.abc import Iterable
from pathlib import Path

_SOURCE_SUFFIXES = (".py", ".pyc")
_COMPILED_SUFFIXES = (".so", ".pyd")
_EXECUTABLES = ("openavc-server.exe", "openavc-server")

#: Fewer modules than this, or no driver base class, is not a server bundle.
_FEWEST = 1000
_ALWAYS_HELD = "openavc.drivers.base"


def module_from_path(relative: Path) -> str | None:
    """The dotted module a file in the bundle's folder is, or None: a source
    or compiled module under importable folder names (``pkg/_ext.abi3.so`` is
    ``pkg._ext``); the standard library's compiled modules (``lib-dynload``)
    are top-level."""
    name = relative.name
    if not name.endswith(_SOURCE_SUFFIXES + _COMPILED_SUFFIXES):
        return None
    stem = name.split(".")[0]
    parts = list(relative.parent.parts)
    if "lib-dynload" in parts:
        parts = []
    if not all(part.isidentifier() for part in [*parts, stem]):
        return None
    return ".".join(parts) if stem == "__init__" else ".".join([*parts, stem])


def _named(paths: Iterable[Path]) -> set[str]:
    return {module for module in map(module_from_path, paths) if module}


def bundle_modules(server_dir: Path) -> set[str]:
    """Every module in a frozen server folder, the interpreter's built-in ones
    included."""
    from PyInstaller.archive.readers import CArchiveReader

    executable = next((server_dir / name for name in _EXECUTABLES if (server_dir / name).is_file()), None)
    if executable is None:
        raise SystemExit(f"No frozen server in {server_dir}")
    archive = CArchiveReader(str(executable))
    # The bootstrap's own modules (struct, the importers) sit in the
    # executable's archive itself; everything else frozen is in its PYZ.
    modules = {name for name, entry in archive.toc.items() if entry[-1] in ("m", "M")}
    modules |= set(archive.open_embedded_archive("PYZ.pyz").toc)
    internal = server_dir / "_internal"
    with zipfile.ZipFile(internal / "base_library.zip") as base:
        modules |= _named(Path(entry) for entry in base.namelist())
    modules |= _named(path.relative_to(internal) for path in internal.rglob("*") if path.is_file())
    return modules | set(sys.builtin_module_names)


def write_list(modules: set[str], out: Path) -> None:
    """Write ``modules`` one a line, sorted; refuse a list that is no server's."""
    if len(modules) < _FEWEST or _ALWAYS_HELD not in modules:
        raise SystemExit(f"{len(modules)} modules and no {_ALWAYS_HELD}? Not a server bundle; nothing written")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(sorted(modules)) + "\n", encoding="utf-8")
    print(f"{len(modules)} modules -> {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("server_dir", type=Path, help="the frozen server folder, e.g. dist/openavc")
    parser.add_argument("out", type=Path, help="the list to write")
    args = parser.parse_args()
    write_list(bundle_modules(args.server_dir), args.out)


if __name__ == "__main__":
    main()
