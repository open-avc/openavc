"""THE rule for when two spellings name one model.

A model is written many ways: "DLP-100" in a catalog, "DLP 100" on a
label, "dlp100" in what a device reports. Two spellings are one model when
their keys are equal (``model_key``): the letters and digits, in order,
whatever the case, the spaces, the punctuation or the accents ("TesiraFORTÉ"
is "TesiraForte"). A plus sign stays, since makers sell an "SQ5+" beside an
"SQ-5" and they are two products. A name with no letter or digit has no key,
and is no model.

Only whole names are compared: "W-1000" is not "W-100", and a report that
carries more than the model ("W-100 v2.1") is not it either.

The Programmer's copy is ``components/shared/modelKey.ts``; both run
``tests/fixtures/model_key_cases.json`` (``tests/test_model_key.py``,
``modelKey.test.ts``). Asked by the Device Audit (whether the driver lists
the model entered, ``audit/driver_choice``; whether the model the driver read
is the one entered, ``audit/report``), by Discovery (which driver lists the
model a device gave, ``discovery/tier_matcher``) and by the community device
list (``discovery/community_index``); through the copy, by the audit's
"Which driver?" step.

Pure stdlib.
"""

from __future__ import annotations

import unicodedata


def model_key(name: object) -> str:
    """What two spellings of one model share; "" for a name with no letter
    or digit, or one that is not text."""
    if not isinstance(name, str):
        return ""
    kept = [c for c in unicodedata.normalize("NFKD", name.lower()) if c.isalnum() or c == "+"]
    return "".join(kept) if any(c != "+" for c in kept) else ""


def same_model(a: object, b: object) -> bool:
    """Whether ``a`` and ``b`` name one model. A name with no key is no model."""
    key = model_key(a)
    return bool(key) and key == model_key(b)
