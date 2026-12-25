"""A variable a device setting reads back through, read as that setting's
value, for every comparison the Device Audit makes on one.

A device may report a setting's value in its own form: an option's label for
its value ("HDMI 1" for "1"), "on" for true, "40" for 40. The platform
confirms a written setting by one rule, ``core/setting_readback.
readback_confirms``, which reads the report through the setting's
declaration. The audit asks the same rule wherever it judges whether the
device shows a value on such a variable: the settings step (``settings``: the
value a setting already has, a write the device never reported, the fresh
read before a write) and a command's declared effect on it (``effects``,
:func:`setting_says`). So the audit never calls a setting written, held or
put back by another rule than the one that confirms it.

Whether such a variable changed (``changes``) is a stricter question:
:func:`setting_reads_alike` asks whether the setting's declaration writes
both readings as one value, so a label and its value are one reading, while
a free-text name that changed only in case still changed.

A variable no device setting reads back through, or more than one does, has
no one declaration to read it by (:func:`settings_by_variable` leaves it
out), and a value the setting refuses (a ``sets:`` value outside its list)
is not one the setting can say anything about (:func:`setting_says` answers
None): each caller reads those by its own rule.

A variable a setting the driver marks secret reads through
(:class:`StatusMask`) is shown as ``***`` wherever the audit shows
it as a status value (:func:`shown_status_value`: the connect step's status
table, what changed), as the settings step shows the setting itself. So is
text or a number a driver wrote under a credential's name
(``session_token``, ``password``, a ``username`` too, as a report about one
device masks it),
by the rule the cloud, the assistant and a problem report mask state by
(``utils/secret_exits.named_secret_state``), unless the driver marks it
``secret: false``; nothing registered it, so the
traffic keeps it as the device sent it, which is what a driver is graded on.
A record the audit keeps about a status value names it in one of
:data:`NAMING_FIELDS` and holds it in :data:`VALUE_FIELDS`
(:func:`shown_status_records`: a change, a command's moves, a status query's
answer, a contract event's detail); so are a channel's or zone's values
(:func:`shown_child_values`).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NamedTuple

from openavc.core.setting_readback import readback_confirms, readback_state_key
from openavc.drivers.base import validate_device_setting_value
from openavc.drivers.secret_params import (
    is_marked_reading,
    readings_marked_not_secret,
    secret_setting_state_keys,
)
from openavc.utils.log_redaction import REDACTED
from openavc.utils.secret_exits import named_secret_state

# What the value gate raises for a value a declaration refuses, and for a
# declaration it cannot read.
_REFUSED = (ValueError, TypeError)

# Where a record the audit keeps about a status value names it, and the
# fields that hold the value itself.
NAMING_FIELDS = ("name", "key", "state", "state_key")
VALUE_FIELDS = ("value", "now", "before", "old", "new", "first", "last", "original")


class Setting(NamedTuple):
    """One device setting: its key and its declaration."""

    key: str
    definition: Any


def settings_by_variable(info: Mapping[str, Any]) -> dict[str, Setting]:
    """Each state variable exactly one of the driver's device settings reads
    back through (``readback_state_key``), with that setting."""
    variables = info.get("state_variables") or {}
    found: dict[str, list[Setting]] = {}
    for key, sdef in (info.get("device_settings") or {}).items():
        state_key = readback_state_key(key, sdef, variables)
        if state_key is not None:
            found.setdefault(state_key, []).append(Setting(key, sdef))
    return {state_key: only for state_key, (only, *more) in found.items() if not more}


class StatusMask(NamedTuple):
    """What a driver says of its own status values: which hold a setting it
    marks secret, and which are no secret whatever their names read like."""

    #: ``drivers/secret_params.secret_setting_state_keys``.
    secret: frozenset[str] = frozenset()
    #: ``drivers/secret_params.readings_marked_not_secret``.
    readings: frozenset[str] = frozenset()


def status_mask(info: Mapping[str, Any]) -> StatusMask:
    """What the driver's ``DRIVER_INFO`` says of its status values."""
    return StatusMask(
        secret_setting_state_keys(info.get("device_settings")), readings_marked_not_secret(info),
    )


def shown_status_value(mask: StatusMask, key: str, value: Any) -> Any:
    """The status value ``key`` (``mode``, ``relay.1.token``) as the audit
    shows it: ``***`` when it holds a setting the driver marks secret, or when
    it is under a credential's name (``named_secret_state``) and the driver
    does not mark it ``secret: false``."""
    if key in mask.secret and value not in (None, ""):
        return REDACTED
    if is_marked_reading(mask.readings, key):
        return value
    return REDACTED if named_secret_state(key, value, usernames=True) else value


def shown_status_records(mask: StatusMask, value: Any) -> Any:
    """``value`` with each record in it that names a status value showing
    that value as :func:`shown_status_value` does, at any depth. Never
    changes ``value``."""
    if isinstance(value, list):
        return [shown_status_records(mask, item) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: shown_status_records(mask, item) for key, item in value.items()}
    names = [out[field] for field in NAMING_FIELDS if isinstance(out.get(field), str)]
    for name in filter(None, names):
        out.update(_values_shown(mask, name, out))
    return out


def shown_child_values(mask: StatusMask, children: dict[str, Any]) -> dict[str, Any]:
    """The status table's channels and zones (``{type: {id: {property:
    value}}}``) as the audit shows them, each as :func:`shown_status_value`
    gives it."""
    return {
        child_type: {
            local_id: {
                prop: shown_status_value(mask, f"{child_type}.{local_id}.{prop}", value)
                for prop, value in props.items()
            }
            for local_id, props in ids.items()
        }
        for child_type, ids in children.items()
    }


def _values_shown(mask: StatusMask, name: str, record: dict[str, Any]) -> dict[str, Any]:
    """``record``'s value fields as the status value ``name`` shows them."""
    return {
        field: shown_status_value(mask, name, record[field])
        for field in VALUE_FIELDS if field in record
    }


def _written(setting: Setting, value: Any) -> tuple[bool, Any]:
    """``value`` as the setting writes it, through the platform's value gate,
    and whether the gate took it."""
    try:
        return True, validate_device_setting_value(setting.key, setting.definition, value)
    except _REFUSED:
        return False, None


def setting_says(setting: Setting, value: Any, reported: Any) -> bool | None:
    """Does ``reported`` say ``value``, as the platform confirms a write of
    the setting? ``value`` (a command's parameter, a ``sets:`` value, an
    earlier report) is put through the setting's declaration as a write is
    first. None when the declaration refuses ``value``: it has no say on it."""
    took, written = _written(setting, value)
    if not took:
        return None
    return readback_confirms(setting.key, setting.definition, written, reported)


def setting_reads_alike(setting: Setting, one: Any, other: Any) -> bool:
    """Are two readings one value of the setting: does its declaration take
    both and write them as the same value?"""
    took_one, first = _written(setting, one)
    took_other, second = _written(setting, other)
    return took_one and took_other and first == second
