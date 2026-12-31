"""Why a device would not do what a command is there for: a command or a
setting it does not have, and a value it does not take.

The running system's own check decides (``drivers/param_validation``), and a
value it would send on that is not one the driver lists is said as well. Each
is why, and what there is to do about it on a control (:class:`Refusal`).
"""

from __future__ import annotations

from collections.abc import Generator, Iterator, Mapping
from typing import Any, NamedTuple

from openavc.core.collection_scale import scale_of, scale_sent
from openavc.core.collection_there import Command, Setting, There
from openavc.core.collection_told import Told, is_written
from openavc.core.not_connected import is_open
from openavc.drivers.param_validation import CommandParamError, normalize_and_validate_command_params


class Refusal(NamedTuple):
    why: str
    do: str = ""

    def __str__(self) -> str:
        return f"{self.why} {self.do}".strip()


def refusals(there: There, told: Told, control: Mapping[str, Any]) -> Iterator[Refusal]:
    """``control`` is what sends it, empty for a macro or a script."""
    command = there.command(told.command)
    if told.command not in there.defined:
        yield Refusal(f"{there.name} has no {command.called}.", "Choose another command for it.")
        return
    taken = yield from _refused(command, told)
    yield from (Refusal(f"{command.called} on {there.name} has no {Setting(name).called}.") for name in told.params if name not in command.settings)
    yield from _not_listed(there, command, told, taken)
    yield from _too_far(command, told, control)


def _refused(command: Command, told: Told) -> Generator[Refusal, None, Mapping[str, Any]]:
    """What the running system refuses the command with. A value given as it
    runs is taken for one that will do. Answers the values as it sends them:
    one it knows by its label is that value."""
    params = {name: value for name, value in told.params.items() if is_written(value) or value is None}
    running = told.params.keys() - params.keys()
    asked = {name: one for name, one in command.defined.items() if name not in running and not is_open(told.params.get(name))}
    try:
        return normalize_and_validate_command_params(command.id, asked, params, label=command.called)
    except CommandParamError as problem:
        yield Refusal(str(problem))
        return params


def _not_listed(there: There, command: Command, told: Told, taken: Mapping[str, Any]) -> Iterator[Refusal]:
    """Each value that is not one of those a setting lists."""
    for setting in [one for name, one in command.settings.items() if name in told.params and one.has_codes]:
        wrong = [str(one) for one in told.rows.get(setting.id, (taken.get(setting.id),)) if _is_wrong(setting, one)]
        if wrong:
            yield Refusal(f"{command.called} on {there.name} does not list {', '.join(wrong)}.", "Choose another value for it.")


def _is_wrong(setting: Setting, value: Any) -> bool:
    """Whether a value that is written out is none of those a setting lists."""
    if not is_written(value) or is_open(value) or str(value) == "":
        return False
    return not setting.takes(value)


def _too_far(command: Command, told: Told, control: Mapping[str, Any]) -> Iterator[Refusal]:
    """A slider that goes further than the command does."""
    here = scale_sent(control)
    for setting in _given_its_value(command, told) if here else ():
        there = scale_of(setting)
        if there and not there.holds(here):
            yield Refusal(f"{command.called} takes {there}, and this control sends {here}.", "Change its Min and Max.")


def _given_its_value(command: Command, told: Told) -> list[Setting]:
    return [command.settings[name] for name, value in told.params.items() if value == "$value" and name in command.settings]
