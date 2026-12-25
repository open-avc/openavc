"""A driver's state: writing it under the device's name, and checking each
write against what the driver declares.

Every state value a driver reports goes through ``set_state`` or
``set_states`` to ``device.<id>.<property>`` in the state store. The
declaration is ``DRIVER_INFO["state_variables"]``: a key for every declared
variable exists from construction, its value ``None`` until the device
reports one.

The rules worth knowing before changing anything here:

* A write the driver never declared still lands, and is reported: a warning
  once per key at runtime, a raise (``UndeclaredStateError``) in strict mode,
  which the environment variable turns on for a test run and
  ``strict_state`` for one driver alone. ``set_states`` checks every key
  before writing any, so strict mode fails a batch whole.
* A value that is not of its declared type is never refused: the contract
  observer is told, and the debug log says so (Python's ``bool`` passes as a
  number there, not for the observer). ``_write_state`` is THE place that
  reports it: every door a driver writes a value through (``set_state``,
  ``set_states``, and the child doors in drivers/child_entities.py) writes
  through it, so a batch reports a value of the wrong type as a single write
  does. The platform's own statements pass no declaration and are not judged.
* Writing ``connected`` carries every registered child entity with it
  (drivers/child_entities.py), whichever of the two doors wrote it.
* THE reachability read: :attr:`reachable` is the ``connected`` value this
  driver last published, the one its children follow. It is not the
  ``connected`` property, which is True on a held connection (up, and not
  announced until the device answers), nor the state key, which another
  instance of the same device can write (a bring-up a save superseded).
  Whether the device counts as reachable for its children asks it.
* A value reported for a setting the driver marks secret is learned by the
  device's masking before it is stored (:meth:`_learn_reported_secrets`), and
  so is which values it marks ``secret: false`` (:meth:`_learn_readings`).
* A write of ``connected`` carries the device's presence word in the same
  batch, asked of the device manager (core/device_presence.py), so a reader
  judging the drop reads the word that goes with it.

``StateWrites`` is a mixin ``BaseDriver`` inherits, so every name stays on
the driver object. From its host this needs ``device_id``, ``state``,
``DRIVER_INFO``, ``LAST_ERROR_PROPERTY``, ``_observe()`` and the child
entities. ``UndeclaredStateError``, ``strict_driver_state`` and
``STRICT_DRIVER_STATE_ENV`` stay importable from ``openavc.drivers.base``.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from typing import Any

from openavc.core.state_store import StateStore, is_flat_primitive
from openavc.drivers.contract_events import TYPE_MISMATCH, UNDECLARED_STATE
from openavc.drivers.declared_names import declared_enum_values
from openavc.drivers.secret_params import reported_secret_values
from openavc.drivers.spec import PLATFORM_DEVICE_KEYS, PLATFORM_STATE_PROPS, marked_not_secret
from openavc.utils.log_redaction import get_secret_registry
from openavc.utils.logger import get_logger

# These lines have always logged under the driver runtime's name, which the
# IDE's log view shows as their source.
log = get_logger("openavc.drivers.base")


# Env var that turns driver-contract violations from a warning into a raise.
# Set in openavc's own tests/conftest.py and in a driver author's test harness,
# so a driver whose code writes something its DRIVER_INFO never declared fails
# the suite the author is already running instead of shipping silently.
STRICT_DRIVER_STATE_ENV = "OPENAVC_STRICT_DRIVER_STATE"

def strict_driver_state() -> bool:
    """True when the platform should hard-fail on a driver contract violation
    rather than warn.

    Read from the environment on every call rather than cached at import: the
    flag exists to be turned on around a single driver (a test, the Builder's
    Test tab), and an import-time constant cannot be. It costs nothing on a
    correct driver, because the only caller is the violation path itself.
    """
    raw = os.environ.get(STRICT_DRIVER_STATE_ENV, "")
    return raw.strip().lower() in ("1", "true", "yes", "on")


class UndeclaredStateError(ValueError):
    """A driver wrote a state variable it never declared in
    ``DRIVER_INFO["state_variables"]``, under strict mode.

    Only raised when :func:`strict_driver_state` is on — see
    ``BaseDriver._check_undeclared_state`` for why this is a warning at
    runtime and a raise where the author is iterating.
    """


# The Python types a numeric state variable's value may be.
_NUMERIC_TYPES: dict[str, type | tuple[type, ...]] = {
    "integer": int,
    "number": (int, float),
    "float": (int, float),
}


def _type_mismatch(
    declared: str, value: Any, var_def: dict[str, Any], *, bool_is_number: bool = False,
) -> bool:
    """True when ``value`` is not of its ``declared`` type. A type this does
    not check (string, a type it does not know) never mismatches, and nor
    does an enum that declares no values. An enum's values are read as every
    other check reads them (``declared_enum_values``): a choice declared as a
    ``{value, label}`` mapping is its value.

    Python's ``bool`` is an ``int``. The contract observer reports ``True``
    written to a numeric variable; the debug log has always accepted it
    (``bool_is_number``).

    A declaration that is not a type name at all (a list, a dict) checks
    nothing either: the validator reports it, and the write still lands.
    """
    if not isinstance(declared, str):
        return False
    if declared == "enum":
        allowed = declared_enum_values(var_def)
        return allowed is not None and str(value) not in allowed
    if declared == "boolean":
        return not isinstance(value, bool)
    numeric = _NUMERIC_TYPES.get(declared)
    if numeric is None:
        return False
    if isinstance(value, bool):
        return not bool_is_number
    return not isinstance(value, numeric)


def _type_problem(declared: str, value: Any, var_def: dict[str, Any]) -> str:
    """Why ``value`` is not of its ``declared`` type, for the contract
    observer, or "" when it is."""
    if not _type_mismatch(declared, value, var_def):
        return ""
    if declared == "enum":
        return "not one of the declared values"
    return f"declared {declared}, got {type(value).__name__}"


class StateWrites:
    """A driver's state and the checks on each write, for ``BaseDriver``
    (see the module docstring)."""

    # Supplied by BaseDriver; declared here for the methods.
    DRIVER_INFO: dict[str, Any]
    LAST_ERROR_PROPERTY: str
    device_id: str
    state: StateStore
    _last_error_writes: int

    def _init_state_writes(self) -> None:
        # State keys this driver wrote without declaring them. Used to warn
        # once per key instead of once per poll — a driver that writes an
        # undeclared key writes it every cycle, and a per-poll warning is a
        # log flood that trains everyone to ignore the channel.
        self._undeclared_state_seen: set[str] = set()
        # Per-instance strict mode. None means "follow the process-wide env
        # var"; True/False override it for this driver alone. See
        # `strict_state` below for why one driver has to be able to differ.
        self._strict_state_override: bool | None = None
        # Asks the device manager for this device's presence word
        # (core/device_away.py ``presence_of``), handed the values about to be
        # written; None without a manager, and then no word is written.
        self._presence: Callable[[Mapping[str, Any]], str] | None = None
        # The connected value this driver last published (``reachable``).
        self._published_connected = False
        # How many times each name (``power``, ``zone.01.mode``) was written
        # through ``_write_state`` (``writes_made``).
        self._write_counts: dict[str, int] = {}
        # When a reading was last written through ``_write_state``
        # (``last_report``); what a new instance starts with is not one.
        self._last_report: float | None = None

        # Initialize state variables from DRIVER_INFO
        self._init_state_variables()
        self._last_report = None

    def _init_state_variables(self) -> None:
        """Create a state key for every variable this driver declares.

        The keys exist from construction so a binding picker, the IDE's live
        state list and a ``$device.…`` reference all know the reading is on
        offer. The values do not: each starts at ``None`` — "declared, never
        reported" — until the device says otherwise. See
        :meth:`_default_for_var_def` for why the platform does not invent one.

        ``connected`` is the exception, and it is not a reading: the platform
        knows for a fact that a driver being constructed is not connected yet,
        so ``False`` is a statement rather than a guess.

        A reading the store still holds for this device starts at that value
        instead (:meth:`_held_reading`).
        """
        state_vars = self.DRIVER_INFO.get("state_variables", {})
        for prop_name, prop_info in state_vars.items():
            self.set_state(prop_name, self._held_reading(prop_name, prop_info))
        # Always set a connected state
        self.set_state("connected", False)

    def _held_reading(self, name: str, var_def: dict[str, Any]) -> Any:
        """What a declared reading named ``name`` under this device
        (``power``, ``zone.01.mode``) starts at: the value the store holds
        for it, else :meth:`_default_for_var_def`'s ``None``.

        The store holds one only when this instance replaces another of the
        same device on the same driver and address, which kept what the
        device last reported (core/device_manager.py ``_replace_device``).
        Written again as it is, it changes nothing, so nothing watching it
        hears a change the device never made. Every other new instance finds
        the device's keys cleared: a new device, another address, another
        driver, one taken down for good.
        """
        key = f"device.{self.device_id}.{name}"
        if self.state.has(key):
            return self.state.get(key)
        return self._default_for_var_def(var_def)

    def reading_names(self) -> set[str]:
        """The name under this device of every reading this instance
        declares now: its own state variables (``power``) and each registered
        child's (``zone.01.mode``). The platform's own keys are not readings:
        ``connected`` and the rest of ``PLATFORM_DEVICE_KEYS``, and a child's
        presence and label. What a replacement of the same device keeps
        (core/device_manager.py ``_replace_device``)."""
        own = set(self.DRIVER_INFO.get("state_variables", {})) - PLATFORM_DEVICE_KEYS
        return own | self._child_reading_names()

    @staticmethod
    def _default_for_var_def(var_def: dict[str, Any]) -> Any:
        """What a declared state variable holds before the device has spoken —
        per-device and per-child seeding both come through here, and the answer
        is always ``None``.

        The key is created; the value is not invented. Those are two different
        facts and the store already keeps them apart: ``has()`` says the driver
        declares this reading, ``get()`` returning ``None`` says nobody has
        reported it. A binding picker, the IDE's live-state list and a
        ``$device.…`` reference all read the first; every consumer that judges a
        reading reads the second.

        It used to seed a *typed* value — a numeric at its declared ``min``, an
        enum at its first value, a string at ``""`` — and downstream nothing
        could tell that from a reading. A projector that had never been reached
        published ``lamp_hours = 0`` against a true 450 and ``power = "off"``
        for a projector that might be on; the relay shipped both to the cloud as
        fresh readings, and a monitor declaring ``normal_min`` above zero fired
        on the invented one.

        ``None`` is not a new convention invented here — it is the one the rest
        of the platform already documents and was being denied its input:

        * ``core/monitors.py`` — ``None`` is ``NO_VALUE``, drawn "--", never 0.
        * ``cloud/alert_monitor.py`` — a ``None`` reading matches no threshold
          and is "neither in the set nor out of it", so nothing fires on it.
        * ``core/condition_eval.py`` — ``None`` is "no decision", so
          ``power != "on"`` cannot fire a shutdown for a device that simply has
          not polled yet.
        * ``configurable.py``'s ``count_from_state`` — ``None`` means "not
          reported yet", and the roster waits rather than building 0 children.

        ``var_def`` is unused and stays in the signature deliberately: it is
        what a caller has in hand, and taking it away would say the answer might
        one day depend on the declaration again. It must not. A driver that
        wants a value on a child at registration passes ``initial_state``.

        The old rule still exists as ``compiled_protocol.state_var_default`` and
        is still the right answer for the two consumers that must produce a
        value rather than report one — the auto-generated simulator seeding the
        wire values it will serve, and the validator working out what a variable
        would hold.
        """
        return None

    # Flat state keys the platform writes on every device regardless of what
    # the driver declares, so an author is never asked to declare them.
    # `connected` is seeded by _init_state_variables() and thereafter owned by
    # the DeviceManager; a driver that also declares it is fine either way.
    # The contract's list, so the checker passes a reply rule writing one.
    _PLATFORM_STATE_PROPS: frozenset[str] = PLATFORM_STATE_PROPS

    def set_state(self, property_name: str, value: Any) -> None:
        """Set a state value under this device's namespace.

        The property should be declared in ``DRIVER_INFO["state_variables"]``;
        an undeclared one still writes, but is reported (see
        :meth:`_check_undeclared_state`).

        Writing ``connected`` also carries every registered child with it (see
        :meth:`_children_follow_parent`). This method is the hook rather than
        the half-dozen lifecycle sites that flip the flag, because a driver
        overriding ``connect`` or ``disconnect`` still writes the key through
        here — and a child left claiming presence under an unreachable parent
        is the one failure this platform cannot ship.
        """
        declared = self.DRIVER_INFO.get("state_variables", {})
        if declared.get(property_name) is None:
            self._check_undeclared_state(property_name)
        if property_name == self.LAST_ERROR_PROPERTY:
            self._last_error_writes += 1
        self._write_state({property_name: value}, declared)
        if property_name == "connected":
            self._published(value)

    @property
    def reachable(self) -> bool:
        """Whether this device counts as reachable: the ``connected`` value
        this driver last published, which its children follow.

        False on a held connection, whose link is open (``connected`` the
        property is True) while the device has not answered yet. Asked by
        whatever decides on the device's behalf whether it is reachable: a
        child registered while it is not reads ``parent_offline``, and the
        device manager restates this after a superseded bring-up wrote the
        device's key.
        """
        return self._published_connected

    def _published(self, connected: Any) -> None:
        """A write of ``connected``, through either door: what ``reachable``
        reads, and every registered child carried with it."""
        self._published_connected = bool(connected)
        if self._children:
            self._children_follow_parent(bool(connected))

    @property
    def strict_state(self) -> bool:
        """Whether a contract violation raises for *this* driver.

        ``OPENAVC_STRICT_DRIVER_STATE`` is the default and is read per call, so
        it can be turned on around a test run. But it is a *process* variable,
        and the surface that wants strictness most — the Builder's Test tab —
        runs inside a live server that is simultaneously polling real devices.
        Flipping the env var there would make every unrelated driver raise
        mid-poll for as long as somebody has the panel open: a device could go
        offline because a colleague was testing a different driver.

        So the flag is scoped to the instance instead. This is the same check,
        the same exception and the same message as the env var produces — only
        the question "is it on *here*" has a narrower answer. Setting it is the
        caller's job, and the only caller that does is the one-shot driver the
        live test builds, which is attached to nothing.
        """
        if self._strict_state_override is not None:
            return self._strict_state_override
        return strict_driver_state()

    @strict_state.setter
    def strict_state(self, value: bool | None) -> None:
        self._strict_state_override = value

    def _check_undeclared_state(self, property_name: str) -> None:
        """Report a write to a state variable the driver never declared.

        Deliberately *not* the same posture as the child-entity equivalent.
        ``_validate_child_prop`` raises, and ``set_child_state`` skips writes to
        an unregistered child, because those writes have nowhere to go — the
        key they would create is an orphan nothing lists. A flat key does have
        somewhere to go: the write lands, the value is live and correct, and
        the only thing missing is the driver's declaration of it. Raising here
        at runtime would take a working device offline over an author's
        omission and make the end user pay for it.

        Silence is not the alternative — silent inert state is the failure mode
        this platform exists to kill. Undeclared state is real state that no
        binding picker offers, no type is known for, and nothing in the project
        can be built against. So:

        * **Runtime** — ``log.warning`` once per key, which is what someone
          tailing the server log during bring-up sees.
        * **Strict mode** — raise, so the author's own test suite fails on it.
          That is where the author is iterating and where this is actionable.
          See :attr:`strict_state` for why that is per-driver and not only the
          process-wide env var.

        A YAML reply rule's target is checked before it ever runs: the
        author's doors refuse one the driver does not declare
        (``reply_name_checks``). This warning is for what no check can
        see before it runs: a Python driver's write, a name built at runtime.
        """
        if property_name in self._PLATFORM_STATE_PROPS:
            return
        # Every write, not once per key: an observer counts them.
        self._observe(UNDECLARED_STATE, state=property_name)
        driver_id = self.DRIVER_INFO.get("id", "?")
        summary = (
            f"[{self.device_id}] driver '{driver_id}' wrote state "
            f"'{property_name}', which it does not declare in "
            f'DRIVER_INFO["state_variables"]'
        )
        if self.strict_state:
            # Before the seen-set, so every write raises, not just the first.
            raise UndeclaredStateError(
                f"{summary}. Declare it, or stop writing it. (Reported as a "
                f"warning when {STRICT_DRIVER_STATE_ENV} is not set.)"
            )
        if property_name in self._undeclared_state_seen:
            return
        self._undeclared_state_seen.add(property_name)
        log.warning(
            f"{summary}. The value is live, but nothing knows its type and "
            f"no binding picker will offer it"
        )

    def _write_state(
        self,
        values: dict[str, Any],
        declared: Mapping[str, dict[str, Any] | None] | None = None,
    ) -> None:
        """Write ``values``, each named under this device (``power``,
        ``zone.01.mode``), to the store in one batch, first reporting each
        value not of its type in ``declared``.

        Every door a driver hands the platform a value through writes here,
        the child doors included, so each reports a value of the wrong type
        alike (:meth:`_warn_on_type_mismatch`): reported, never refused. What
        is judged is what is stored, so a child's fault code cleared with
        ``""`` is the ``None`` it stores, and a claim the platform drops is
        not judged at all.

        The platform's own statements pass no ``declared``: a child's
        presence seed and its parent's reachability are not the driver's
        values, and a driver may declare ``offline_reason`` as an enum of
        its own codes, which the platform's codes are not in.
        """
        if declared:
            for name, value in values.items():
                self._warn_on_type_mismatch(name, value, declared.get(name))
        if declared is not None:
            self._note_report(values)
            self._learn_readings({name: declared[name] for name in values if name in declared})
        for name in values:
            self._write_counts[name] = self._write_counts.get(name, 0) + 1
        self._learn_reported_secrets(values)
        values = self._with_presence(values)
        prefix = f"device.{self.device_id}."
        self.state.set_batch(
            {prefix + name: value for name, value in values.items()},
            source=f"device.{self.device_id}",
        )

    def _note_report(self, values: Mapping[str, Any]) -> None:
        """Note the time, when ``values`` hold a reading with a value: not
        ``connected`` or another of the platform's keys, nor a reading cleared."""
        if any(value is not None and name not in PLATFORM_DEVICE_KEYS for name, value in values.items()):
            self._last_report = time.monotonic()

    @property
    def last_report(self) -> float | None:
        """When this driver last wrote a reading, its own or a child's
        (monotonic), or None before its first. A write of the value it already
        held counts, which the state store does not announce as a change: the
        device answered (cloud/alert_absence.py)."""
        return self._last_report

    def writes_made(self, name: str) -> int:
        """How many times this driver has written ``name`` (``power``,
        ``zone.01.mode``), a write of the value it already held included,
        which the state store does not announce as a change. A held write
        asks it to tell a key written since the hold from one left alone
        (drivers/reply_throttle.py)."""
        return self._write_counts.get(name, 0)

    def _with_presence(self, values: dict[str, Any]) -> dict[str, Any]:
        """``values`` with the device's presence word added when they write
        ``connected`` and a device manager is attached. A word that cannot be
        worked out is left out and logged: ``connected`` is written whatever
        happens to the word."""
        if "connected" not in values or self._presence is None:
            return values
        try:
            return {**values, "presence": self._presence(values)}
        except Exception:
            log.exception(f"[{self.device_id}] Could not work out the device's presence")
            return values

    def _learn_readings(self, declared: Mapping[str, dict[str, Any] | None]) -> None:
        """Have the masking learn which of these status values the driver
        marks ``secret: false``, before the store tells anyone of one, so the
        cloud, the log and a problem report show one named like a credential as
        it is. Asked at each write, so a declaration the driver changed while
        running counts, and of a child's whole schema as it registers, whose
        kept values are written again by no reading of their own."""
        readings = get_secret_registry().readings
        for name, var_def in declared.items():
            readings.learn(self.device_id, name, marked_not_secret(var_def))

    def _learn_reported_secrets(self, values: dict[str, Any]) -> None:
        """Have the device's masking learn what it reports for a setting its
        driver marks secret (``secret_params.reported_secret_values``) before
        the store tells anyone, as a live write has it learn the value
        written: the log, the cloud and both reports then mask it, while a
        panel on this system still reads it as driver state."""
        settings = self.DRIVER_INFO.get("device_settings")
        if not settings:
            return
        for text in reported_secret_values(settings, values.items()):
            get_secret_registry().add_runtime_secret(self.device_id, text)

    def _warn_on_type_mismatch(
        self, prop_label: str, value: Any, var_def: dict | None
    ) -> None:
        """Report a state value that doesn't match its declared type: to the
        contract observer when there is one, and in a debug message. Helps
        catch driver bugs without being load-bearing — listeners still
        receive the value as written.
        """
        if not var_def or value is None:
            return
        declared = var_def.get("type", "string")
        if self.contract_observer is not None:
            self._observe_type_mismatch(prop_label, value, var_def, declared)
        if not _type_mismatch(declared, value, var_def, bool_is_number=True):
            return
        if declared == "enum":
            log.debug(
                f"[{self.device_id}] State '{prop_label}' value "
                f"{value!r} not in declared enum values {var_def['values']}"
            )
        else:
            log.debug(
                f"[{self.device_id}] State '{prop_label}' declared as "
                f"{declared} but got {type(value).__name__}: {value!r}"
            )

    def _observe_type_mismatch(
        self, prop_label: str, value: Any, var_def: dict[str, Any], declared: str,
    ) -> None:
        """Tell the contract observer about a value not of its declared type."""
        problem = _type_problem(declared, value, var_def)
        if problem:
            self._observe(
                TYPE_MISMATCH, state=prop_label, declared=declared,
                value=value if is_flat_primitive(value) else repr(value),
                problem=problem,
            )

    def set_states(self, updates: dict[str, Any]) -> None:
        """Set multiple state values atomically (listeners see all changes at once)."""
        declared = self.DRIVER_INFO.get("state_variables", {})
        # Check every key before writing any, so strict mode fails the batch
        # whole rather than half-applied — the same rule set_child_state_batch
        # follows for an undeclared child prop.
        for k in updates:
            if k not in declared:
                self._check_undeclared_state(k)
        if self.LAST_ERROR_PROPERTY in updates:
            self._last_error_writes += 1
        self._write_state(updates, declared)
        # Same rule as set_state: reachability carries the children with it,
        # whichever door the driver used to write it.
        if "connected" in updates:
            self._published(updates["connected"])

    def get_state(self, property_name: str) -> Any:
        """Get a state value from this device's namespace."""
        return self.state.get(f"device.{self.device_id}.{property_name}")

    def delete_state(self, property_name: str) -> None:
        """Remove a state key from this device's namespace entirely.

        Unlike set_state(prop, None), the key disappears from the store (and
        from every consumer — the IDE's live state table, the cloud relay,
        WS clients — which are all notified of the removal). For drivers that
        adapt their surface at runtime: after narrowing the instance
        DRIVER_INFO to what the connected hardware actually supports, delete
        the state keys _init_state_variables() seeded for the dropped
        variables so they don't linger as phantom values.
        """
        self.state.delete(
            f"device.{self.device_id}.{property_name}",
            source=f"device.{self.device_id}",
        )
