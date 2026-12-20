"""What a driver may import on every install type, beyond the standard library.

``DRIVER_PACKAGES`` is THE list of the platform's packages a driver, its
simulator and its discovery companion may import, by import name. Every
install type ships each of them whole: Linux, Docker and the Raspberry Pi image
install them with pip, and the frozen builds (the Windows installer, the macOS
app) collect every module ``promised_module`` keeps from each one
(``installer/openavc.spec``), since PyInstaller otherwise bundles only what the
platform's own code imports. The spec's build fails when one of them is not in
the bundle.

``FROZEN_BUILD_EXCLUDES`` are the standard-library modules the frozen builds
leave out; the spec excludes them and a driver may not import them. Every
other pure-Python module of the standard library ships in both frozen builds
too (``standard_library_modules``, which the spec collects), so the Windows
installer and the macOS app hold the same standard library as each other and
as a source install; a compiled one ships when a module that imports it does.

openavc-drivers vendors this file (``scripts/vendor_platform_contract.py``) for
its every-install check, which refuses an import from outside these packages
and the standard library. Standard library only: the spec loads it by path.
"""

from __future__ import annotations

from pathlib import Path

#: Import names, each shipped whole on every install type. A package added
#: here is one the platform installs (``requirements.txt``) and promises
#: drivers from that release on.
DRIVER_PACKAGES: frozenset[str] = frozenset({
    "openavc", "httpx", "httpcore", "websockets", "aiohttp", "defusedxml",
    "cryptography", "yaml", "serial", "serial_asyncio", "gmqtt", "croniter",
    "ifaddr", "psutil", "pydantic", "packaging", "certifi", "tzdata",
    "bacpypes3", "xknx", "pyzipper", "Cryptodome",
})

#: Standard-library modules the frozen builds leave out.
FROZEN_BUILD_EXCLUDES: frozenset[str] = frozenset({
    "tkinter", "unittest", "test", "distutils", "setuptools", "pip",
})

#: Parts of a promised package that are not the package a driver uses: its
#: own tests, its command line (``serial.__main__`` waits for a keypress when
#: imported), and a frozen build's simulator (shipped as files, beside the
#: bundle, for the process that runs it).
_NOT_PROMISED_PARTS = frozenset({"tests", "test", "SelfTest", "conftest", "pytest_plugin", "__main__"})
_NOT_PROMISED_TREES = ("openavc.simulator",)


def promised_module(name: str) -> bool:
    """Whether the dotted module ``name`` is one the frozen builds promise
    drivers: anything in a ``DRIVER_PACKAGES`` package but its tests and its
    command line."""
    parts = name.split(".")
    if parts[0] not in DRIVER_PACKAGES:
        return False
    if any(name == tree or name.startswith(tree + ".") for tree in _NOT_PROMISED_TREES):
        return False
    return not any(part in _NOT_PROMISED_PARTS or part.startswith("test_") for part in parts)


#: Standard-library parts that are programs or data of their own, not modules
#: a driver uses, which the frozen builds do not collect whole: the IDE and its
#: turtle, the demos, pip's and the virtual environments' installers, pydoc's
#: topics, the 2to3 converter, the start-up hooks the bundle replaces or an
#: interpreter's packager adds, and the jokes and frozen test modules.
_STANDARD_LIBRARY_TOOLS = frozenset({
    "idlelib", "turtle", "turtledemo", "ensurepip", "venv", "pydoc_data",
    "lib2to3", "site", "sitecustomize", "usercustomize", "this", "antigravity",
    "__hello__", "__phello__",
})
_STANDARD_LIBRARY_TEST_PARTS = frozenset({"test", "tests", "idle_test"})


def promised_standard_library_module(name: str) -> bool:
    """Whether the dotted standard-library module ``name`` is one the frozen
    builds collect: any but the excluded ones, the tools and the tests."""
    parts = name.split(".")
    if parts[0] in FROZEN_BUILD_EXCLUDES or parts[0] in _STANDARD_LIBRARY_TOOLS:
        return False
    return not any(part in _STANDARD_LIBRARY_TEST_PARTS for part in parts)


def standard_library_modules(stdlib: Path) -> list[str]:
    """Every pure-Python standard-library module under ``stdlib`` (the build
    interpreter's ``sysconfig`` ``stdlib`` folder) the frozen builds collect,
    sorted: read from the file names, nothing imported, so a module for
    another operating system is listed too and its analysis finds its own
    missing parts."""
    found = set()
    for path in stdlib.rglob("*.py"):
        parts = list(path.relative_to(stdlib).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        if parts and all(part.isidentifier() for part in parts):
            found.add(".".join(parts))
    return sorted(name for name in found if promised_standard_library_module(name))
