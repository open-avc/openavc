"""A boolean reads Yes / No in every sentence a person reads.

``openavc/utils/boolean_words.py`` is the server's copy, the Programmer's is
``components/shared/booleanWords.ts``, and ``core/monitors.py`` spells the same
two words itself because it is vendored on its own. These tests hold the three
together and pin what the helper does.
"""

from __future__ import annotations

import re
from pathlib import Path

from openavc.core import monitors
from openavc.utils.boolean_words import BLANK, NO, YES, boolean_word, spoken_value, value_text

ROOT = Path(__file__).resolve().parent.parent
BOOLEAN_WORDS_TS = (
    ROOT / "openavc" / "web" / "programmer" / "src" / "components" / "shared" / "booleanWords.ts"
)


def test_a_boolean_reads_yes_or_no():
    assert boolean_word(True) == "Yes"
    assert boolean_word(False) == "No"
    assert value_text(True) == "Yes"
    assert value_text(False) == "No"


def test_anything_else_reads_as_it_is():
    assert value_text("true") == "true"
    assert value_text(0) == "0"
    assert value_text(1) == "1"
    assert value_text("hdmi2") == "hdmi2"


def test_a_whole_number_reads_as_the_programmer_writes_it():
    """A reading that arrives as 511.0 is written 511, as the Programmer's
    screens write it beside the sentence. A fraction stays as it is."""
    assert value_text(511.0) == "511"
    assert value_text(0.0) == "0"
    assert value_text(-3.0) == "-3"
    assert value_text(0.5) == "0.5"
    assert value_text(-12.25) == "-12.25"


def test_no_value_reads_as_the_callers_word():
    assert value_text(None, "not reported") == "not reported"
    assert value_text(None) == "None"


def test_text_with_nothing_in_it_reads_as_a_word_inside_a_sentence():
    """A blank value would leave a gap ("went from Lobby to "); no value at
    all still reads as the caller's own word."""
    assert spoken_value("", "not reported") == "blank"
    assert spoken_value("  ", "not reported") == "blank"
    assert spoken_value(None, "not reported") == "not reported"
    assert spoken_value("Lobby", "not reported") == "Lobby"
    assert spoken_value(False, "not reported") == "No"
    assert spoken_value(0, "not reported") == "0"


def test_the_programmer_uses_the_same_words():
    src = BOOLEAN_WORDS_TS.read_text(encoding="utf-8")
    words = dict(re.findall(r'export const (YES|NO|BLANK) = "([^"]*)";', src))
    assert words == {"YES": YES, "NO": NO, "BLANK": BLANK}


def test_the_monitor_rule_uses_the_same_words():
    assert monitors.monitor_reading({"key": "device.acme.ready"}, True) == YES
    assert monitors.monitor_reading({"key": "device.acme.ready"}, False) == NO
