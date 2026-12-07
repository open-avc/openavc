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
leave out; the spec excludes them and a driver may not import them.

openavc-drivers vendors this file (``scripts/vendor_platform_contract.py``) for
its every-install check, which refuses an import from outside these packages
and the standard library. Standard library only: the spec loads it by path.
"""

from __future__ import annotations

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
