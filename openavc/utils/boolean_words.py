"""THE words a value reads as in a sentence the server writes: Yes and No, and blank.

The server half of the Programmer's ``components/shared/booleanWords.ts``. A
sentence the server writes for a person (a device audit's progress lines, its
results, its summary and timeline) reads a boolean the way the Programmer's
own screens do, so "Auto Attenuation: Yes" on the device page is not "Wrote
true to Auto Attenuation" on the audit. Data keeps true / false: report.json,
the API and the project file are unchanged. A text value with nothing in it
reads "blank" there (:func:`spoken_value`), so the sentence has no gap.

``core/monitors.py`` spells the same two words itself, because it is vendored
on its own and may import nothing from the package; ``tests/test_boolean_words.py``
holds the three copies together.

Pure stdlib.
"""

from __future__ import annotations

from typing import Any

YES = "Yes"
NO = "No"
BLANK = "blank"


def boolean_word(value: bool) -> str:
    """The word for a boolean."""
    return YES if value else NO


def value_text(value: Any, empty: str | None = None) -> str:
    """A value as a sentence shows it.

    A boolean reads Yes / No; ``None`` reads ``empty`` when the caller gives
    one; a whole number that arrived as a float reads without its ``.0``, as
    the Programmer writes it (511, not 511.0); anything else is its text.
    """
    if isinstance(value, bool):
        return boolean_word(value)
    if value is None and empty is not None:
        return empty
    # Below 1e21, where JavaScript's own String() would turn to an exponent.
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e21:
        return str(int(value))
    return str(value)


def spoken_value(value: Any, missing: str) -> str:
    """A value in the middle of a sentence or a line: as :func:`value_text`,
    with a word for text that holds nothing to read, so "Current Scene went
    from Lobby to blank" and not "went from Lobby to ". ``missing`` is the
    caller's word for no value at all, which is not the same thing."""
    if isinstance(value, str) and not value.strip():
        return BLANK
    return value_text(value, missing)
