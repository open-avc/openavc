"""A catalog confidence level reads the same wherever OpenAVC shows it.

The levels are the driver contract's (``drivers/spec.CONFIDENCE_LEVELS``,
strongest first). The Device Audit's summary page words a suggested level
from ``audit/confidence.py`` ``LEVEL_WORDS``; the Programmer's Browse
Drivers, the audit's driver picker and its Report step word a level, and
rank two, through ``components/shared/confidenceLevels.ts``. Two things keep
it one rule:

* both tables word exactly the contract's levels, the same way;
* no other module writes a level's words, or ranks the levels, itself (Browse
  Drivers, the driver picker and the Report step each had their own copy).

Read with a regex rather than executed, like ``test_ide_presence_mirror.py``:
the point is to catch one side being edited without the other.
"""

from __future__ import annotations

import re
from pathlib import Path

from openavc.audit.confidence import LEVEL_WORDS
from openavc.drivers.spec import CONFIDENCE_LEVELS

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "openavc"
SRC = PACKAGE / "web" / "programmer" / "src"
READER = SRC / "components" / "shared" / "confidenceLevels.ts"
OWNER = PACKAGE / "audit" / "confidence.py"

#: A level's words written as a string, in either language.
_WORDS = re.compile(r"""["'`](?:Full support|Partial support)""")
#: A table that ranks the levels by hand (``{ full: 3, partial: 2 }``).
_RANK = re.compile(r"""\bfull["']?\s*:\s*\d""")


def _ts_words() -> dict[str, str]:
    src = READER.read_text(encoding="utf-8")
    body = re.search(r"export const CONFIDENCE_WORDS[^=]*=\s*\{([^}]*)\}", src)
    assert body, "CONFIDENCE_WORDS not found in confidenceLevels.ts"
    return dict(re.findall(r"""(\w+)\s*:\s*["']([^"']*)["']""", body.group(1)))


def test_the_summary_page_words_every_level_the_contract_has():
    assert list(LEVEL_WORDS) == list(CONFIDENCE_LEVELS)


def test_the_programmer_words_each_level_as_the_summary_page_does():
    assert _ts_words() == LEVEL_WORDS


def _programmer_modules() -> list[Path]:
    return sorted(
        path for path in [*SRC.rglob("*.ts"), *SRC.rglob("*.tsx")]
        if "node_modules" not in path.parts and ".test." not in path.name
        and path != READER
    )


def test_no_other_module_words_or_ranks_a_level_itself():
    found = []
    for path in [*_programmer_modules(), *sorted(PACKAGE.rglob("*.py"))]:
        if path == OWNER or "node_modules" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in (_WORDS, _RANK):
            if pattern.search(text):
                found.append(f"{path.relative_to(REPO).as_posix()}: {pattern.pattern}")
    assert found == [], (
        "a level worded or ranked outside confidenceLevels.ts / LEVEL_WORDS; "
        f"read the table there instead: {found}"
    )
