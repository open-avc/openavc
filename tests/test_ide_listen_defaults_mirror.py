"""The Programmer's defaults for where the server listens are the server's.

An address the Programmer builds from a saved or unsaved setting (where the
restart waits, the addresses a save's question names, the HTTPS port box, the
panel addresses Settings previews) falls back to the server's default for a
port or the redirect the setting leaves out. Those defaults are copies of
``system_config.DEFAULTS``, written once in ``api/listenDefaults.ts``. A copy
that drifted would send the restart dialog to a port nothing listens on, and a
fallback written again by hand somewhere else would be missed the day the
default changes, so both are checked here.
"""

from __future__ import annotations

import re
from pathlib import Path

from openavc.system_config import DEFAULTS

_SRC = Path(__file__).resolve().parents[1] / "openavc" / "web" / "programmer" / "src"
_DEFAULTS_TS = _SRC / "api" / "listenDefaults.ts"


def _constant(source: str, name: str) -> str:
    found = re.search(rf"export const {name}\s*=\s*([^;]+);", source)
    assert found, f"{name} not found in listenDefaults.ts"
    return found.group(1).strip()


def test_the_programmer_and_the_server_have_the_same_defaults():
    source = _DEFAULTS_TS.read_text(encoding="utf-8")
    assert int(_constant(source, "DEFAULT_HTTP_PORT")) == DEFAULTS["network"]["http_port"]
    assert int(_constant(source, "DEFAULT_TLS_PORT")) == DEFAULTS["tls"]["port"]
    redirect = _constant(source, "DEFAULT_REDIRECT_HTTP")
    assert redirect in ("true", "false")
    assert (redirect == "true") is DEFAULTS["tls"]["redirect_http"]


# A port's default written again as a fallback, or the redirect's default read
# by hand: `?? 8443`, `fallback={8080}`, `redirect_http !== false`,
# `!!tls.redirect_http` (which reads an unsaved redirect as off).
_WRITTEN_AGAIN = re.compile(
    r"\?\?\s*(?:8080|8443)\b"
    r"|fallback=\{\s*(?:8080|8443)\s*\}"
    r"|redirect_http\s*!==?\s*false"
    r"|!!\s*[\w.?]*redirect_http"
)


def _sources():
    for path in sorted(_SRC.rglob("*.ts*")):
        if path == _DEFAULTS_TS or ".test." in path.name or "test" in path.relative_to(_SRC).parts[:1]:
            continue
        yield path


def test_no_other_programmer_file_writes_the_defaults_again():
    written = [
        f"{path.relative_to(_SRC)}:{n}: {line.strip()}"
        for path in _sources()
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if _WRITTEN_AGAIN.search(line)
    ]
    assert not written, "ask api/listenDefaults.ts instead:\n" + "\n".join(written)
