"""What another make of device is told in the place of each command a
collection sends.

What says the same is used without asking (``core/collection_ways``), and is
shown to be looked at where one of the two names says more. Any other is a
question, one for each different thing the collection does
(``core/collection_which``). What is left without an answer is not set: it is
written so that it sends nothing, and is asked again (``core/collection_connect``).
"""

from __future__ import annotations

from collections.abc import Mapping

from openavc.core.collection_between import Between
from openavc.core.collection_file import CommandInfo, SettingInfo
from openavc.core.collection_offer import Doing, Offer
from openavc.core.collection_places import Answer, Places
from openavc.core.collection_rows import as_one
from openavc.core.collection_there import Setting, There
from openavc.core.collection_told import Said, Told, Use, uses_of
from openavc.core.collection_ways import sure
from openavc.core.collection_which import Which


class Does:
    def __init__(self, between: Between) -> None:
        self.between, self.there = between, between.there
        self.answers: dict[Use, Answer] = {}
        self.places = Places(between)
        self._which = Which(between, self.places)

    @property
    def half(self) -> set[str]:
        """The keys of those picked with something they need to know not answered."""
        return self._which.half

    def settle(self, wanted: Mapping[Use, list[str]]) -> None:
        """Ask everything. On the same driver only what it does not have is another."""
        doings = [(Doing.of(use, self.between.role), by) for use, by in wanted.items()]
        same = {doing.use: offer for doing, _by in doings if (offer := self._the_same(doing))}
        for use, offer in same.items():
            self._which.map_types(use, offer)
        for doing, by in doings:
            offer = same.get(doing.use)
            if offer is None or not self.between.is_same_driver:
                offer = self._which.way(doing, offer, by)
            if offer is not None:
                self.answers[doing.use] = Answer(doing, offer, tuple(by))

    def _the_same(self, doing: Doing) -> Offer | None:
        if self.between.is_same_driver and doing.use.command in self.there.defined:
            return _as_it_is(doing, self.there)
        return sure(doing, self.there)

    def tell(self, told: Told) -> Said | None:
        """The command to write in the place of one, None where it is not set.
        On the same driver one it does not have stays as it was saved."""
        uses = list(uses_of(told, self.between.role.child_params.get(told.command, {})))
        found = [answer.offer for use in uses if (answer := self.answers.get(use))]
        said = as_one(told, found) if len(found) == len(uses) else None
        if said is None:
            return Said.same(told) if self.between.is_same_driver else None
        return said._replace(names={**self._left_blank(told, said), **said.names})

    def _left_blank(self, told: Told, said: Said) -> dict[str, str]:
        """A place for each setting that is given nothing, which clears a text."""
        info = self.between.role.command_info.get(told.command) or CommandInfo()
        used = {*said.names.values(), *said.values}
        free = [one for id_, one in self.there.command(said.command).settings.items() if id_ not in used]
        blank = [name for name, value in told.params.items() if value in (None, "") and name not in said.names]
        places = {name: _the_same_of(free, Setting.saved(name, info.settings.get(name) or SettingInfo())) for name in blank}
        return {name: place for name, place in places.items() if place}


def _the_same_of(settings: list[Setting], was: Setting) -> str:
    """The one of ``settings`` that has the name of another, empty for none or for several."""
    found = [one.id for one in settings if one.named.is_same(was.named)]
    return found[0] if len(found) == 1 else ""


def _as_it_is(doing: Doing, there: There) -> Offer:
    """The same command on the same driver, each value as it is."""
    command = there.command(doing.use.command)
    return Offer(command, {}, {name: name for name in doing.command.settings if name in command.settings})
