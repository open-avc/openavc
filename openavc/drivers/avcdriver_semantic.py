"""Driver-definition validation rules (the .avcdriver contract).

Every cross-field rule that decides whether a driver definition is valid
is reached through this module: ``validate_driver_definition`` walks the
definition section by section and asks a check module about each command
(``command_checks``), response rule (``response_rule_checks``, the
state variables it names, ``reply_name_checks``, and the fault codes it writes
on a child, ``child_fault_checks``), query entry
(``query_entry_checks``), child type and the references into it
(``child_type_checks``), state variable (``state_variable_checks``), device
setting and learned config field (``setting_checks``), the push block
(``push_block_checks``), the Quick Action blocks (``action_checks``), the
framing each way (``framing_checks``), the sign-in (``sign_in_checks``), the
watchdog (``liveness_checks``), the ``routing:`` block
(``routing_checks``), where a value conversion may be declared
(``conversion_checks``), a secret parameter's type (``param_aid_checks``), the ``{name}`` placeholders in its wire templates
(``substitution_checks``), the serial line settings its default_config
holds (``serial_line``) and the other settings a connect reads from it
(``connection_settings``), and its ``discovery:`` block (``discovery_block``,
the one reader the discovery engine runs too). The walk is ``_DefinitionWalk``, one method per
part in the order they report; the sections other parts name into are read
once (``declared_names.DeclaredSections``) and handed to the checks that
follow a name into them. ``validate_driver_warnings`` walks it the same
way for the rules that only warn (``driver_warnings``). The runtime
loader wraps it (handing in the platform release, which a discovery block's
``requires:`` is judged against), and the community driver catalog runs a
copy of the same rules in its CI, so a definition that passes catalog review
is exactly a definition the platform will load.

Judging a definition returns messages; it never raises. Each part of both
walks is asked through ``_guarded``: a part that raises on a value of a kind
it does not read is reported at the place it was reading, what it said before
is kept, and the rest of the walk still runs. So one malformed file is one
message to every caller (the loader, the Builder's Validate and save,
``drivers.check``, the AI's driver tool, the catalog), never an exception
that stops it.

Purity contract: standard library plus the sibling contract modules (the
``spec`` constants table and the check modules). Nothing here may import
the server runtime, transports, or discovery machinery. An import-guard
test enforces this.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from typing import Any, Callable

from openavc.drivers.action_checks import (
    action_entry_errors,
    quick_action_errors,
    validate_actions as validate_actions,
    yaml_action_errors,
)
from openavc.drivers.capture_ref_checks import capture_ref_errors
from openavc.drivers.child_fault_checks import child_fault_code_errors
from openavc.drivers.child_type_checks import (
    child_param_reference_errors,
    child_type_issues,
    followed_count_issues,
    undeclared_child_type_reason as undeclared_child_type_reason,
)
from openavc.drivers.command_checks import CommandSection
from openavc.drivers.connection_settings import connection_setting_errors
from openavc.drivers.conversion_checks import (
    action_param_map_issues,
    param_unknown_issues,
    value_conversion_errors as value_conversion_errors,
    value_conversion_issues,
)
from openavc.drivers.discovery_block import DiscoveryRead, read_discovery_block
from openavc.drivers.driver_id import id_refusals
from openavc.drivers.driver_model import POLL, START_UP, THEN_QUERY, QueryLine, read_driver
from openavc.drivers.declared_names import (
    UNEVALUATED_KEY as UNEVALUATED_KEY,
    DeclaredSections,
)
from openavc.drivers.driver_warnings import (
    credential_name_warnings,
    high_byte_warnings,
    ir_code_set_warnings,
    masked_default_warnings,
    needed_param_warnings,
    poll_length_warnings,
    port_open_warnings,
    undeclared_color_warnings,
    unlabeled_param_warnings,
    unsendable_query_warnings,
    unwatched_silence_warnings,
)
from openavc.drivers.framing_checks import (
    COMMAND_AFFIXES,
    command_affix_errors,
    frame_parser_errors,
    send_frame_errors,
)
from openavc.drivers.liveness_checks import liveness_errors
from openavc.drivers.param_aid_checks import secret_type_errors
from openavc.drivers.platform_floor_checks import (
    platform_version_errors as platform_version_errors,
)
from openavc.drivers.push_block_checks import push_block_errors
from openavc.drivers.query_entry_checks import (
    FollowUp,
    QueryEntries,
    then_query_errors,
)
from openavc.drivers.reply_name_checks import undeclared_name_errors
from openavc.drivers.authored_rule_checks import authored_rule_errors
from openavc.drivers.response_rule_checks import response_rule_errors
from openavc.drivers.routing_checks import (
    routing_block_authored_errors as routing_block_authored_errors,
    routing_block_errors as routing_block_errors,
)
from openavc.drivers.shape_checks import (
    shape_of as _shape_of,
    shape_refusals,
    transport_refusal,
    unsaid,
)
from openavc.drivers.serial_line import line_setting_errors
from openavc.drivers.setting_checks import (
    config_learned_from_errors as config_learned_from_errors,
    device_setting_errors,
    device_setting_map_errors as device_setting_map_errors,
    device_setting_state_key_errors as device_setting_state_key_errors,
)
from openavc.drivers.sign_in_checks import auth_errors
from openavc.drivers.spec import (
    REQUIRED_FIELDS,
    YAML_TRANSPORTS,
    without_null_sections,
)
from openavc.drivers.state_variable_checks import (
    DEVICE_VARIABLE,
    platform_key_errors,
    secret_mark_issues,
    state_variable_errors,
)
from openavc.drivers.substitution_checks import (
    authored_send_issues,
    substitution_issues,
    validate_substitutions as validate_substitutions,
)
from openavc.drivers.tagged_errors import TaggedErrors as _TaggedErrors
from openavc.drivers.tagged_errors import unchecked_message
from openavc.drivers.unknown_keys import unknown_key_errors as unknown_key_errors


def validate_driver_definition(
    driver_def: dict[str, Any],
    *,
    platform_version: str | None = None,
    strict: bool = False,
    keeps_id: bool = False,
) -> list[str]:
    """
    Validate a driver definition.

    Returns a list of error strings. Empty list means valid.

    ``platform_version`` is the release doing the judging: the runtime loader
    passes its own, and a discovery block whose ``requires:`` names a newer
    one is not read (``discovery_block``). None (the catalog, the SDK) reads
    every block.

    ``strict`` is the one switch between the two kinds of door
    (``check_driver_definition`` says which refusals it moves): pass it where
    a driver is being *created* (the Builder's save, Validate, the AI tool,
    ``drivers.check``, catalog CI), and leave it off where one is being
    *loaded*, where those refusals are the notices ``check_driver_definition``
    returns instead.

    The returned list is a ``_TaggedErrors`` — still a plain ``list[str]`` to
    every caller, but it also carries the section each message came from, so
    ``validate_driver_issues`` can hand the Driver Builder something to anchor
    each issue to. This never raises.
    """
    return check_driver_definition(
        driver_def, platform_version=platform_version, strict=strict, keeps_id=keeps_id
    ).errors


@dataclass(frozen=True)
class DefinitionVerdict:
    """What judging one definition came to: the ``errors`` that refuse it,
    and the ``notices``, refusals of the author's doors that a door loading
    the driver reports instead (empty in strict mode)."""

    errors: list[str]
    notices: list[str]


def check_driver_definition(
    driver_def: dict[str, Any],
    *,
    platform_version: str | None = None,
    strict: bool = False,
    keeps_id: bool = False,
) -> DefinitionVerdict:
    """THE verdict on a driver definition, at either kind of door.

    The definition is read with a null top-level field as absent
    (``spec.without_null_sections``), then judged twice over: by the shape
    walk (``shape_checks``, every value's kind against the contract) and by
    the definition walk (``_DefinitionWalk``, every part's own rules). Where
    a part's own message is tagged with a place or one inside it, or with one
    holding it and names it (``shape_checks.unsaid``), the shape walk's
    sentence for that place is left out: the part already said it, in words
    that name the fix. So it is where an
    author's-door message (``_DefinitionWalk.authored``) names that very place.

    Two kinds of refusal come out. The definition walk's refuse at every
    door, as they always have. The author's-door refusals (the shape walk's,
    then the definition walk's own, ``_DefinitionWalk.authored``, then a key
    the contract does not declare, then the platform release the driver's
    fields need) refuse only in ``strict`` mode, the shape walk's first and
    the rest after the definition walk's. At a door that loads a driver the
    first two are ``notices``, so a driver that loaded before still loads and
    the door can say what is wrong with it; the other two are not asked there
    (the loader logs an undeclared key, ``unknown_key_errors`` says why: a
    correct driver written for a newer platform carries keys this one does
    not know). Every refusal the author's doors add later is a notice at load.
    The id's pattern (``driver_id``) refuses in strict mode only, and not where
    ``keeps_id`` says the save keeps an id the library already serves.
    """
    # A file can parse to something other than a mapping. It is reported, not
    # raised on, so one bad file never stops the others loading.
    if not isinstance(driver_def, dict):
        return DefinitionVerdict(_TaggedErrors(["Driver definition must be a mapping"]), _TaggedErrors())
    driver_def = without_null_sections(driver_def)
    walk = _DefinitionWalk(driver_def, platform_version)
    for part, section in walk.parts():
        _guarded(walk.errors, part, section)
    for part, section in walk.authors_parts():
        _guarded(walk.authored, part, section)
    shapes = _TaggedErrors()
    _guarded(shapes, partial(_shape_gaps, shapes, driver_def, walk.errors, walk.authored), "")
    if not strict:
        return DefinitionVerdict(walk.errors, _joined(shapes, walk.authored))
    undeclared = _TaggedErrors()
    _guarded(undeclared, partial(_undeclared, undeclared, driver_def), "")
    refused_id = _TaggedErrors()
    refused_id.at_each(("id", m) for m in id_refusals(driver_def.get("id")) if not keeps_id)
    return DefinitionVerdict(
        _joined(shapes, walk.errors, refused_id, walk.authored, undeclared), _TaggedErrors()
    )


def _joined(*parts: _TaggedErrors) -> _TaggedErrors:
    """The messages of each list in turn, each keeping its place."""
    joined = _TaggedErrors()
    for part in parts:
        joined.extend(part)
    return joined


def _shape_gaps(
    errors: _TaggedErrors, driver_def: dict[str, Any], said: _TaggedErrors, authored: _TaggedErrors,
) -> None:
    """The shape walk's refusals the definition walk left unsaid, each
    tagged with its own place. A part that could not be checked said nothing
    about the value, so its message names no place here. An author's-door
    message at the very place the shape walk refuses says it in words of its
    own (a query entry the driver model reads, ``model_problems``)."""
    placed = [(tag, message) for message, tag in zip(said, said.tags) if tag and _UNCHECKED not in message]
    own_words = {tag for tag in authored.tags if tag}
    refusals = [refusal for refusal in shape_refusals(driver_def) if refusal[0] not in own_words]
    errors.at_each(unsaid(refusals, placed))


def _undeclared(errors: _TaggedErrors, driver_def: dict[str, Any]) -> None:
    """The author's doors' two older refusals: keys the contract does not
    declare (``unknown_key_errors`` tags its own), then the platform release
    the driver's fields need."""
    errors.extend(unknown_key_errors(driver_def))
    errors.ctx = "min_platform_version"
    errors.extend(platform_version_errors(driver_def))


_UNCHECKED = "could not be checked"


def _guarded(
    errors: _TaggedErrors, part: Callable[[], None], section: str, checked: str = _UNCHECKED
) -> None:
    """Ask one part of a walk, tagged with ``section`` until the part says
    where it is. A part that raises is reported at the place it was reading
    (the tag it had set), after what it said before, and the walk goes on."""
    errors.ctx = section
    try:
        part()
    except Exception as exc:  # a value of a kind the part does not read
        errors.append(unchecked_message(errors.ctx, exc, checked))


class _DefinitionWalk:
    """``validate_driver_definition``'s walk over one definition: a method per
    part of the definition, asked in the order they report.

    Each part sets the tag its messages carry before it says anything,
    refuses its section when the section is not the shape it should be, and
    asks that part's check module. The tag is set through the local name
    ``errors``, the form the section-tag scan in
    ``tests/test_driver_definition_validate.py`` reads, so every method that
    sets one names the list that way. The sections other parts name into are
    read once (``declared``, which also names those that are there in another
    shape) and handed to the checks that follow a name into them. A null
    top-level section never reaches it (``spec.without_null_sections``);
    whether a section of another shape is refused is written where the
    section is checked, and the shape walk (``check_driver_definition``)
    names any it leaves unsaid.

    A rule only the author's doors refuse is a part of its own
    (``authors_parts``), saying what it finds into ``authored``, which a door
    loading the driver reports as notices.
    """

    def __init__(self, driver_def: dict[str, Any], platform_version: str | None = None) -> None:
        self.driver_def = driver_def
        self.platform_version = platform_version
        self.errors = _TaggedErrors()
        self.authored = _TaggedErrors()
        self.declared = DeclaredSections(driver_def)
        self.model = read_driver(driver_def)
        self._discovery = DiscoveryRead()

    def authors_parts(self) -> list[tuple[Callable[[], None], str]]:
        """The parts only the author's doors refuse on, in the order they
        report, each with the section it is tagged with until it says where."""
        return [
            (self.rule_names, "responses"),
            (self.child_fault_codes, "responses"),
            (self.capture_refs, "responses"),
            (self.rules_as_meant, "responses"),
            (self.routing_authored, "routing"),
            (self.line_settings, "default_config"),
            (self.connection_settings, "default_config"),
            (self.discovery_authored, "discovery"),
            (self.model_problems, ""),
            (self.transport_named, "transport"),
            (self.params_unread, "commands"),
            (self.secret_types, "commands"),
            (self.seed_keys, "simulator"),
            (self.platform_names, "state_variables"),
            (self.secret_marks, "state_variables"),
        ]

    def secret_marks(self) -> None:
        """Each state variable whose ``secret`` is anything but ``false``
        (``state_variable_checks.secret_mark_issues``)."""
        self.authored.at_each(secret_mark_issues(self.driver_def))

    def platform_names(self) -> None:
        """Each device state variable named as a key the platform writes on
        every device (``state_variable_checks.platform_key_errors``)."""
        errors = self.authored
        for name in self.declared.state_variables:
            errors.ctx = f"state_variables.{name}"
            errors.extend(platform_key_errors(name))

    def seed_keys(self) -> None:
        """Each ``simulator: initial_state`` key that is not text (``5:``,
        which YAML reads as a number). The simulator reads one as its text;
        an author is asked to write it so."""
        simulator = self.driver_def.get("simulator")
        seeds = simulator.get("initial_state") if isinstance(simulator, dict) else None
        errors = self.authored
        errors.ctx = "simulator.initial_state"
        for key in (seeds if isinstance(seeds, dict) else ()):
            if not isinstance(key, str):
                errors.append(
                    f'simulator.initial_state: the key {key} is not text; write it in quotes, as "{key}"'
                )

    def params_unread(self) -> None:
        """A command parameter's ``unknown`` and an action parameter's
        ``map``, which nothing reads (``conversion_checks``)."""
        for found in (param_unknown_issues, action_param_map_issues):
            self.authored.at_each(found(self.driver_def))

    def secret_types(self) -> None:
        """A command's or action's secret parameter that takes no text
        (``param_aid_checks.secret_type_errors``)."""
        errors = self.authored
        errors.extend(secret_type_errors(self.driver_def))

    def transport_named(self) -> None:
        """A transport written as a null or a blank: no transport, which a
        load reads as tcp (``transport_choice``), so it is refused only where
        a driver is written, in the sentence a wrong word gets."""
        transport = self.driver_def.get("transport", "tcp")
        if not transport:
            self.authored.append(transport_refusal(transport))

    def _each_rule(self, check: Callable[[int, Any], list[str]]) -> None:
        """What only the author's doors say of each response rule, at its place."""
        errors = self.authored
        for i, rule in enumerate(self.declared.responses):
            errors.ctx = f"responses[{i}]"
            errors.extend(check(i, rule))

    def rule_names(self) -> None:
        """The state variables each response rule writes and gates on, read
        against those the driver declares (reply_name_checks)."""
        self._each_rule(lambda i, rule: undeclared_name_errors(i, rule, self.declared))

    def child_fault_codes(self) -> None:
        """The fault code each response rule writes on a child, read against
        those a driver may assert (child_fault_checks)."""
        self._each_rule(child_fault_code_errors)

    def capture_refs(self) -> None:
        """Each capture reference a text rule writes that names no capture,
        or one its pattern does not have (capture_ref_checks); the runtime
        skips it, so the value is never written."""
        self._each_rule(capture_ref_errors)

    def routing_authored(self) -> None:
        """What the ``routing:`` block sends that only the author's doors
        judge (routing_checks.routing_block_authored_errors)."""
        errors = self.authored
        errors.ctx = "routing"
        errors.extend(routing_block_authored_errors(self.driver_def))

    def rules_as_meant(self) -> None:
        """What each response rule writes that the runtime reads, but not as
        meant (authored_rule_checks)."""
        self._each_rule(lambda i, rule: authored_rule_errors(i, rule, self.declared.child_types))

    def model_problems(self) -> None:
        """What the driver model reads and what a send carries that only the
        author's doors refuse (``driver_model``, ``authored_send_issues``)."""
        errors = self.authored
        for problem in self.model.problems:
            errors.at(problem.place, f"{problem.place}: {problem.words}")
        errors.at_each(authored_send_issues(self.driver_def))

    def line_settings(self) -> None:
        """Each serial line setting default_config holds, read by the
        contract's one table (serial_line)."""
        errors = self.authored
        for key, message in line_setting_errors(self.driver_def.get("default_config")):
            errors.ctx = f"default_config.{key}"
            errors.append(message)

    def connection_settings(self) -> None:
        """Each other connection setting default_config holds that no device
        can connect with, read as the connect reads it (connection_settings)."""
        self.authored.at_each(
            (f"default_config.{key}", message)
            for key, message in connection_setting_errors(self.driver_def)
        )

    def parts(self) -> list[tuple[Callable[[], None], str]]:
        """Each part in the order they report, with the section a message it
        raises is tagged with when it raises before setting its own place."""
        return [
            (self.driver_fields, ""),
            (self.response_rules, "responses"),
            (self.commands, "commands"),
            (self.config_fields, "config_schema"),
            (self.device_settings, "device_settings"),
            (self.discovery, "discovery"),
            (self.connection_blocks, "push"),
            (self.actions, "actions"),
            (self.state_variables, "state_variables"),
            (self.framing, "frame_parser"),
            (self.child_types, "child_entity_types"),
            (self.query_entries, "polling"),
            (self.routing, "routing"),
            (self.placeholders, ""),
        ]

    def driver_fields(self) -> None:
        """The driver's own fields, tagged with no section but a missing
        one's, which names the field."""
        errors, driver_def = self.errors, self.driver_def
        errors.ctx = ""
        for field in REQUIRED_FIELDS:
            if field not in driver_def:
                errors.at(field, f"Missing required field: {field}")
        self._id()
        errors.ctx = ""
        transport = driver_def.get("transport", "")
        # "bridge" is the sentinel transport for a device that emits through a
        # live bridge instance (an IR device on an emitter port) rather than
        # dialing a host of its own: it opens no socket. A null or blank one
        # reads as tcp where a driver is loaded, so only the author's doors
        # refuse it (transport_named).
        if transport and transport not in YAML_TRANSPORTS:
            errors.ctx = "transport"
            errors.append(transport_refusal(transport))
        # The IR code-set opt-in is a flag that turns on the device page's IR
        # Codes editor; the codes live in the device config / default_config.
        ir_codes_flag = driver_def.get("ir_codes")
        if ir_codes_flag is not None and not isinstance(ir_codes_flag, bool):
            errors.ctx = "ir_codes"
            errors.append(
                "ir_codes: must be a boolean (the code-set lives in "
                "default_config.ir_codes / the device config)"
            )

    def _id(self) -> None:
        """Every reader keys the driver by its id as text: one that is not
        text is refused wherever the driver is loaded, in the shape walk's
        words."""
        errors = self.errors
        errors.ctx = "id"
        if "id" in self.driver_def:
            errors.extend(message for _, message in _shape_of("id", self.driver_def["id"]))

    def response_rules(self) -> None:
        """What each rule says about itself, checked in response_rule_checks.
        A rule's then_query and its child_list's paged reads are checked with
        the query entries."""
        errors = self.errors
        errors.ctx = "responses"
        if "responses" in self.declared.misshapen:
            errors.append("responses: must be a list")
        rules = self.declared.responses
        # `after_json:` only means something where a json rule can consume the
        # frame first, so the whole list decides whether it is inert.
        any_json_rule = any(isinstance(r, dict) and r.get("json") for r in rules)
        for i, rule in enumerate(rules):
            errors.ctx = f"responses[{i}]"
            errors.extend(
                response_rule_errors(i, rule, self.declared.child_types, any_json_rule)
            )

    def commands(self) -> None:
        """Each command, checked in command_checks; then the references its
        parameters make into child_entity_types (child_type_checks, which a
        Python driver reaches through python_info), and the constant text
        wrapped around every byte-stream command (framing_checks, with the
        rest of the send side)."""
        errors, driver_def = self.errors, self.driver_def
        errors.ctx = "commands"
        if "commands" in self.declared.misshapen:
            errors.append("commands: must be a mapping")
        section = CommandSection(driver_def, self.declared)
        for cmd_name, cmd_def in self.declared.commands.items():
            errors.ctx = f"commands.{cmd_name}"
            errors.extend(section.command_errors(cmd_name, cmd_def))
        errors.ctx = "commands"
        child_ref_errors, _ = child_param_reference_errors(driver_def)
        errors.extend(child_ref_errors)
        for frame_key in COMMAND_AFFIXES:
            errors.ctx = frame_key
            errors.extend(command_affix_errors(driver_def, frame_key))

    def config_fields(self) -> None:
        """A config field's learned_from, checked in setting_checks against
        the driver's own state variables. A config_schema that is not a
        mapping has no fields to check here."""
        errors = self.errors
        schema = self.driver_def.get("config_schema")
        fields = schema.items() if isinstance(schema, dict) else ()
        for field_name, field_def in fields:
            if isinstance(field_def, dict) and "learned_from" in field_def:
                errors.ctx = f"config_schema.{field_name}"
                errors.extend(
                    config_learned_from_errors(
                        field_name, field_def, self.declared.state_variables
                    )
                )

    def device_settings(self) -> None:
        """Each device setting, checked in setting_checks against the driver's
        own state variables."""
        errors = self.errors
        errors.ctx = "device_settings"
        settings = self.driver_def.get("device_settings")
        if settings is not None and not isinstance(settings, dict):
            errors.append("device_settings: must be a mapping")
        if not isinstance(settings, dict):
            return
        for setting_name, setting_def in settings.items():
            errors.ctx = f"device_settings.{setting_name}"
            errors.extend(
                device_setting_errors(setting_name, setting_def, self.declared.state_variables)
            )

    def discovery(self) -> None:
        """The ``discovery:`` block, by the one reader discovery runs too
        (``discovery_block``): what no door accepts."""
        errors = self.errors
        errors.ctx = "discovery"
        self._discovery = read_discovery_block(self.driver_def, platform_version=self.platform_version)
        errors.extend(self._discovery.errors)

    def discovery_authored(self) -> None:
        """What ``discovery``'s reading refuses only where a driver is written."""
        errors = self.authored
        errors.ctx = "discovery"
        errors.extend(self._discovery.authored)

    def connection_blocks(self) -> None:
        """The blocks the connection itself reads: ``push:``, the
        device-initiated notifications (push_block_checks, every message
        opening with push:); the sign-in the platform types before any other
        traffic (sign_in_checks); the watchdog's probe while the link is up
        (liveness_checks)."""
        errors, driver_def = self.errors, self.driver_def
        errors.ctx = "push"
        errors.extend(push_block_errors(driver_def))
        errors.ctx = "auth"
        errors.extend(auth_errors(driver_def))
        errors.ctx = "liveness"
        errors.extend(liveness_errors(driver_def))

    def actions(self) -> None:
        """The Quick Action blocks, checked in action_checks: the rule a
        Python driver's DRIVER_INFO shares, every message tagged actions, then
        a YAML definition's own, entry by entry."""
        errors = self.errors
        errors.ctx = "quick_actions"
        errors.extend(quick_action_errors(self.driver_def))
        errors.ctx = "actions"
        errors.extend(action_entry_errors(self.driver_def))
        actions = self.driver_def.get("actions")
        for i, entry in enumerate(actions if isinstance(actions, list) else ()):
            errors.ctx = f"actions[{i}]"
            errors.extend(yaml_action_errors(f"actions[{i}]", entry))

    def state_variables(self) -> None:
        """The driver's own state variables, each one's fields checked in
        state_variable_checks (which a child type's variables ask too); then
        where a value conversion may be declared, checked in conversion_checks
        (python_info asks it with python=True), each message tagged with the
        declaration it is about: a state variable, a child type's, a
        command's parameter or an action's."""
        errors = self.errors
        errors.ctx = "state_variables"
        if "state_variables" in self.declared.misshapen:
            errors.append("state_variables: must be a mapping")
        for var_name, var_def in self.declared.state_variables.items():
            errors.ctx = f"state_variables.{var_name}"
            if isinstance(var_def, dict):
                errors.extend(
                    state_variable_errors(f"State variable '{var_name}'", var_def, DEVICE_VARIABLE)
                )
            else:
                errors.append(f"State variable '{var_name}': must be a dict")
        errors.ctx = "state_variables"
        errors.at_each(value_conversion_issues(self.driver_def))

    def framing(self) -> None:
        """The framing each way, checked in framing_checks: how frames are cut
        from the stream, and the header each one sent is wrapped in."""
        errors, driver_def = self.errors, self.driver_def
        errors.ctx = "frame_parser"
        errors.extend(frame_parser_errors(driver_def))
        errors.ctx = "send_frame"
        errors.extend(send_frame_errors(driver_def))

    def child_types(self) -> None:
        """What each child type says about itself (its name, id_format, state
        variables and instances: roster), checked in child_type_checks."""
        errors = self.errors
        errors.ctx = "child_entity_types"
        if "child_entity_types" in self.declared.misshapen:
            if self.driver_def["child_entity_types"]:
                errors.append("child_entity_types: must be a mapping")
            return
        errors.at_each(child_type_issues(self.driver_def, self.declared.child_types))
        self.authored.at_each(followed_count_issues(self.declared.child_types))

    def query_entries(self) -> None:
        """The poll's entries, the start-up's and each text rule's then_query,
        checked in query_entry_checks against what the definition declares,
        read once for all three. Where each entry sits is the driver model's
        reading (``wire.queries``), the one substitution_checks reads too. The
        order a paged query's list rules sit in is the author's doors' to
        refuse (``page_order_errors``)."""
        queries = QueryEntries(self.driver_def, self.declared)
        self._poll(queries)
        self._each_line(self._lines(START_UP), partial(queries.entry_errors, osc_form=True))
        for i, rule in enumerate(self.declared.responses):
            self._follow_ups(i, rule, queries)
        for line in self.model.wire.queries:
            for message in queries.page_order_errors(line.place, line.written):
                self.authored.at(line.place, message)

    def _poll(self, queries: QueryEntries) -> None:
        errors = self.errors
        errors.ctx = "polling"
        polling = self.driver_def.get("polling")
        if polling is not None and not isinstance(polling, dict):
            errors.append("polling: must be a mapping")
        if not isinstance(polling, dict):
            return
        # The runtime sources poll cadence from default_config.poll_interval
        # only; an interval here would silently do nothing.
        if "interval" in polling:
            errors.append(
                "polling.interval is not read by the runtime. Remove the "
                "interval: key and set default_config.poll_interval instead"
            )
        self._each_line(self._lines(POLL), queries.entry_errors)
        if "when_state" in polling:
            errors.ctx = "polling"
            errors.extend(queries.when_state_errors("polling", polling.get("when_state")))

    def _follow_ups(self, index: int, rule: Any, queries: QueryEntries) -> None:
        """A text rule's ``then_query:`` takes the entries a poll takes, plus
        {child_id} in an entry sent once, naming the child the rule writes. A
        list the rule may not carry is refused whole; otherwise each entry is
        checked against the rule first, then as any entry is."""
        if not isinstance(rule, dict) or "then_query" not in rule:
            return
        errors = self.errors
        errors.ctx = f"responses[{index}]"
        refused = then_query_errors(index, rule)
        errors.extend(refused)
        if refused:
            return
        follow = FollowUp(rule)
        listed = self._lines(THEN_QUERY, index)
        self._each_line(listed, follow.reread_errors)
        self._each_line(listed, partial(queries.entry_errors, follow_up=follow))

    def routing(self) -> None:
        """The ``routing:`` block (where this driver's routing lives, so a
        Matrix can be set up from the device), checked in routing_checks:
        every rule there is a cross-reference into what the driver declares."""
        errors = self.errors
        errors.ctx = "routing"
        errors.extend(routing_block_errors(self.driver_def))

    def placeholders(self) -> None:
        """Every {name} the driver writes into a wire template has to resolve
        (substitution_checks). The messages land in several sections at once
        (a command, a response, the polling list), so the check hands back
        each template's place with its message and each is tagged there;
        otherwise the Builder would anchor a polling issue to a command."""
        errors = self.errors
        errors.at_each(substitution_issues(self.driver_def))

    def _lines(self, origin: str, source: int | None = None) -> list[QueryLine]:
        """The model's query entries from ``origin`` (of one rule, for a
        follow-up), in order."""
        return [
            line for line in self.model.wire.queries
            if line.origin == origin and line.source == source
        ]

    def _each_line(self, lines: list[QueryLine], check: Callable[[str, Any], list[str]]) -> None:
        """Ask ``check`` about each entry as written, tagging what it says
        with the entry's place (``polling.queries[0]``)."""
        errors = self.errors
        for line in lines:
            errors.ctx = line.place
            errors.extend(check(line.place, line.written))


def validate_driver_warnings(driver_def: dict[str, Any]) -> list[str]:
    """Rules an author should see but that must never block anything.

    Deliberately separate from ``validate_driver_definition``: everything that
    function returns is an *error* to every one of its callers (the loader
    drops the driver, the save routes refuse it, catalog CI fails the build).
    A rule that only wants to say "are you sure?" has no home there; each one
    is a function in ``driver_warnings``, asked here in the order they report.

    ``validate_driver_issues`` is what carries these onward, so an editor can
    show them beside the errors without treating them as one.

    Same tagging as the error walk: ``warnings.ctx`` marks where each message
    belongs. A config field's or a parameter's name is written into the tag
    only when a rule says something about it. Each part is asked through
    ``_guarded`` too, and one that raises is a warning like the rest: a file
    that loads today keeps loading.
    """
    if not isinstance(driver_def, dict):
        return _TaggedErrors()
    walk = _WarningWalk(without_null_sections(driver_def))
    for part, section in walk.parts():
        _guarded(walk.warnings, part, section, f"{_UNCHECKED} for warnings")
    return walk.warnings


class _WarningWalk:
    """``validate_driver_warnings``' walk: a part per rule that only warns,
    asked in the order they report."""

    def __init__(self, driver_def: dict[str, Any]) -> None:
        self.driver_def = driver_def
        self.warnings = _TaggedErrors()

    def parts(self) -> list[tuple[Callable[[], None], str]]:
        return [
            (self.masked_defaults, "config_schema"),
            (self.each_of(port_open_warnings), "discovery"),
            (self.each_of(ir_code_set_warnings), "ir_codes"),
            (self.unlabeled_params, "commands"),
            (self.needed_params, "commands"),
            (self.each_of(credential_name_warnings), "commands"),
            (self.each_of(undeclared_color_warnings), "commands"),
            (self.unsendable_queries, "polling.queries"),
            (self.each_of(poll_length_warnings), "polling.queries"),
            (self.each_of(unwatched_silence_warnings), "liveness"),
            (self.high_bytes, "delimiter"),
        ]

    def each_of(self, rule: Callable[[dict[str, Any]], list[str]]) -> Callable[[], None]:
        """The part for a rule that says where its own warnings belong, or
        whose warnings are about its whole section."""
        return lambda: self.warnings.extend(rule(self.driver_def))

    def masked_defaults(self) -> None:
        warnings = self.warnings
        for field_name, found in masked_default_warnings(self.driver_def):
            warnings.ctx = f"config_schema.{field_name}"
            warnings.extend(found)

    def unlabeled_params(self) -> None:
        warnings = self.warnings
        for cmd_name, param_name, found in unlabeled_param_warnings(self.driver_def):
            warnings.ctx = f"commands.{cmd_name}.params.{param_name}"
            warnings.extend(found)

    def needed_params(self) -> None:
        warnings = self.warnings
        for cmd_name, param_name, found in needed_param_warnings(self.driver_def):
            warnings.ctx = f"commands.{cmd_name}.params.{param_name}"
            warnings.extend(found)

    def unsendable_queries(self) -> None:
        warnings = self.warnings
        for place, found in unsendable_query_warnings(self.driver_def):
            warnings.ctx = place
            warnings.extend(found)

    def high_bytes(self) -> None:
        for place, message in high_byte_warnings(self.driver_def):
            self.warnings.at(place, message)


def _as_issues(messages: list[str], severity: str) -> list[dict[str, str]]:
    """Pair each message with the section tag the walk recorded for it."""
    tags = getattr(messages, "tags", None)
    if tags is None or len(tags) != len(messages):
        tags = [""] * len(messages)
    return [
        {"severity": severity, "message": message, "path": tag}
        for message, tag in zip(messages, tags)
    ]


def validate_driver_issues(
    driver_def: dict[str, Any],
    *,
    platform_version: str | None = None,
    strict: bool = False,
    keeps_id: bool = False,
) -> list[dict[str, str]]:
    """The same rules as ``validate_driver_definition``, as issue records.

    Each entry is ``{"severity": "error" | "warning", "message", "path"}``.
    ``path`` says where in the definition the message belongs —
    ``commands.mute``, ``state_variables.volume``, ``config_schema.password``,
    ``responses[2]``, or ``""`` for a whole-driver rule. That is what lets an
    editor put an issue on the right tab and beside the right control without
    knowing any of the rules itself.

    This exists so the driver contract has exactly one implementation. The
    Driver Builder asks this (through ``POST /api/driver-definitions/validate``)
    instead of carrying its own copy of the rules in another language.
    """
    errors = validate_driver_definition(
        driver_def, platform_version=platform_version, strict=strict, keeps_id=keeps_id
    )
    warnings = validate_driver_warnings(driver_def)
    return _as_issues(errors, "error") + _as_issues(warnings, "warning")
