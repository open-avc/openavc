"""Whether a device reports back the value a setting was written with.

THE read-back rule: ``readback_state_key`` names the state variable a setting
reads back through, and ``readback_confirms`` decides whether the device's
report agrees with the value written. A queued write's confirmation and a
live write's wait (core/pending_settings.py), the device's settings answer
(core/device_info.py), which serves that variable and its value to the
device page and the cloud AI, the Device Audit's own reading of which
variable a setting reads back through (whether the settings step can test a
setting, the status table's settings rows: audit/settings.py,
audit/listen.py) and every comparison it makes on such a variable
(audit/settings.py, audit/setting_reading.py) ask it. Pure: no state of its
own.
"""

from __future__ import annotations

from typing import Any

from openavc.drivers.base import validate_device_setting_value
from openavc.drivers.setting_model import read_setting

# A report the setting's declaration refuses.
_NOT_READ = object()


def readback_confirms(key: str, sdef: Any, expected: Any, actual: Any) -> bool:
    """Does a device's reported value agree with the setting we wrote?

    THE rule for it: a queued write's confirmation, a live write's
    (``await_setting_readback``), and every comparison the Device Audit makes
    on a variable a setting reads back through (``audit/setting_reading``).
    ``expected`` is the value as written, after
    ``validate_device_setting_value``; ``actual`` the device's report.

    ``None`` is the platform's "declared, never reported" (see
    ``BaseDriver._init_state_variables``) and is never a confirmation.

    Otherwise the device is allowed to report the same value in its own form —
    ``"70"`` for ``70``, ``"on"`` for ``True``, an enum's label for its wire
    value — so the read-back is put through the setting's own declared schema,
    the same coercion the write went through. A report the schema reads as
    another of the setting's declared ``values`` is that option, never the
    one written, even one that differs only in case. Anything else (a
    report the schema refuses, free text) is compared as text, apart from
    case and surrounding spaces, rather than counting as a mismatch on a
    technicality.
    """
    if actual is None:
        return False
    if actual == expected:
        return True
    try:
        read = validate_device_setting_value(key, sdef, actual)
    except Exception:
        read = _NOT_READ
    if read == expected:
        return True
    if read is not _NOT_READ and _names_options(sdef):
        return False  # another of the setting's own options
    return str(actual).strip().lower() == str(expected).strip().lower()


def _names_options(sdef: Any) -> bool:
    """A declaration that lists the values a setting takes."""
    return isinstance(sdef, dict) and isinstance(sdef.get("values"), list) and bool(sdef["values"])


def readback_state_key(key: str, sdef: Any, state_vars: Any) -> Any:
    """The state variable a device setting reads back through, or None when
    the driver declares no such variable and there is nothing to confirm the
    setting against. The setting's ``state_key``, as ``setting_model``
    reads it."""
    state_key = read_setting(key, sdef).state_key
    return state_key if state_key in state_vars else None
