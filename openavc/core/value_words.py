"""
THE words a value is written in, and THE number a reading is read as.

Two readers every comparison of a reading starts from, kept below everything
that compares: the monitor rule (``core/monitors.py``), the comparison of a
reading with what an author wrote (``core/condition_eval.py``) and the words
that mean true and false (``drivers/truth_words.py``) all import them from
here, and the monitor rule asks the comparison, so neither could hold them
without importing the other. ``core/monitors.py`` still names both, so a
reader that took them from there reads the same two functions.

Pure stdlib apart from the usable-number rule (``drivers/usable_number``, a
stdlib leaf), which says whether a number is one at all: the cloud keeps a
copy of the monitor rule and the comparison, and the simulator and the driver
validator import the comparison, so what they stand on stays this small.
"""

from __future__ import annotations

import decimal
import math
import re
from typing import Any

from openavc.drivers.usable_number import number_value


def value_words(value: Any) -> str:
    """A value as JavaScript spells it, so a map key reads the same on the
    panel and in the Programmer: a boolean is "true", and a float is written
    as ``String()`` writes a number (``_number_words``: 1.0 is "1", 0.00001 is
    "0.00001", 1e21 is "1e+21"). A number variable holds 1.0, which the
    Programmer's tile reads as the number 1, so the monitor rule's tile and
    alert read a value through it; so does ``core/condition_eval``, which
    reads every authored map's key through it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return _number_words(value)
    return str(value)


def _number_words(number: float) -> str:
    """``String(number)`` in JavaScript: the shortest digits that read back
    as the number (``repr`` finds the same ones), written with a point from
    1e-7 up to 1e21 and with an exponent outside that. A float that is no
    finite number keeps Python's "inf", "-inf" and "nan": no JSON carries one
    to the panel, and a driver's value map names one that way."""
    if not math.isfinite(number):
        return str(number)
    if number == 0:
        return "0"
    _sign, digit_tuple, exponent = decimal.Decimal(repr(abs(number))).as_tuple()
    whole = "".join(map(str, digit_tuple))
    digits = whole.rstrip("0")
    point = len(whole) + int(exponent)  # the number is 0.<digits> x 10**point
    sign = "-" if number < 0 else ""
    if len(digits) <= point <= 21:
        return sign + digits + "0" * (point - len(digits))
    if 0 < point <= 21:
        return sign + digits[:point] + "." + digits[point:]
    if -6 < point <= 0:
        return sign + "0." + "0" * -point + digits
    power = point - 1
    mantissa = digits if len(digits) == 1 else digits[0] + "." + digits[1:]
    return f"{sign}{mantissa}e{'+' if power >= 0 else '-'}{abs(power)}"


#: What counts as a number when a range is compared against a reading.
#: Deliberately narrower than ``float()``: a state value is a flat primitive off
#: a wire, and ``float()`` also accepts ``"inf"``, ``"nan"`` and (unlike the
#: IDE's mirror) rejects things JavaScript's ``Number()`` takes. Pinning both
#: sides to one spelling of "is this a number" is what keeps the two from
#: disagreeing about a reading neither of them should be judging. Each digit
#: has one place it can match, so text a device sent that is no number fails
#: in time in proportion to its length (tests/test_number_reader_is_linear.py).
#: ``re.ASCII``: JavaScript's ``\d`` is 0-9 alone, where Python's is every
#: script's digits.
_NUMERIC_RE = re.compile(r"^[+-]?(\d+(?:\.\d*)?|\.\d+)([eE][+-]?\d+)?$", re.ASCII)


def as_number(value: Any) -> float | None:
    """The reading as a number, or ``None`` when a range cannot address it.

    A boolean is not a number here. ``float(True)`` is ``1.0`` in Python, so
    without this a range declared on a numeric key would quietly start judging
    an unrelated boolean as "0, which is below your minimum". Nor is an
    infinity, NaN or an integer too large for a float, written as a number or
    spelled (``"1e400"``): the usable-number rule's ``number_value`` decides
    that, so a reading of NaN is never inside every range and an alert rule's
    value of ``"1e400"`` is refused at the save. The IDE's copy is
    ``asNumber`` in ``valueWords.ts``.
    """
    if isinstance(value, str):
        text = value.strip()
        return number_value(float(text)) if _NUMERIC_RE.match(text) else None
    return number_value(value)
