"""Tests for BaseDriver child-entity APIs (P3 of the device-with-children plan).

A "child entity" is a sub-unit owned by a parent device — encoders on a
matrix controller, decoders on a presentation switcher, zones on a DSP.
Drivers declare them in DRIVER_INFO["child_entity_types"] and manage live
instances via register_child / deregister_child / set_child_state /
set_child_state_batch / set_children_state_batch / poll_children.

The platform owns the state-key format:

    device.<parent_id>.<child_type>.<local_id_padded>.<property>

These tests cover the seven acceptance items called out in the plan plus
the edge cases that drove the design (idempotency, padded IDs, atomicity,
synthetic `online`, range validation, schema rejection).
"""

from __future__ import annotations

from typing import Any

import pytest

from openavc.core.event_bus import EventBus
from openavc.core.state_store import StateStore
from openavc.drivers.base import BaseDriver


# ---------------------------------------------------------------------------
# Fixture driver — declares two child types with realistic shapes.
# ---------------------------------------------------------------------------


class _FakeControllerDriver(BaseDriver):
    """Test fixture: a controller-style driver with two child types.

    `encoder` uses 3-digit padded IDs (mirroring real AV-over-IP gear).
    `decoder` uses no padding so we can prove the platform respects the
    declared pad_width per type, not globally.
    """

    DRIVER_INFO: dict[str, Any] = {
        "id": "fake_controller",
        "name": "Fake Controller",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "child_entity_types": {
            "encoder": {
                "label": "Encoder",
                "label_plural": "Encoders",
                "id_format": {
                    "type": "integer", "min": 1, "max": 762, "pad_width": 3,
                },
                "state_variables": {
                    "name": {"type": "string"},
                    "ip": {"type": "string"},
                    "signal_present": {"type": "boolean"},
                    "audio_source": {
                        "type": "enum", "values": ["HDMI", "ANALOG"],
                    },
                    "lan_mode": {"type": "integer", "min": 1, "max": 2},
                },
                "summary_fields": ["name", "ip", "signal_present"],
                "label_field": "name",
            },
            "decoder": {
                "label": "Decoder",
                "id_format": {
                    "type": "integer", "min": 1, "max": 32,
                    # no pad_width — IDs render bare ("5", not "005").
                },
                "state_variables": {
                    "name": {"type": "string"},
                    "source": {"type": "integer", "min": 0, "max": 762},
                },
            },
        },
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


def _make_driver(
    device_id: str = "ctrl1",
    child_entities: dict[str, dict[str, dict[str, Any]]] | None = None,
) -> _FakeControllerDriver:
    """Fresh driver + state/event store, the device connected. Each test gets
    an isolated set. A child registered while its device is unreachable
    starts offline, which these tests are not about."""
    drv = _FakeControllerDriver(
        device_id=device_id,
        config={},
        state=StateStore(),
        events=EventBus(),
    )
    drv.set_state("connected", True)
    if child_entities is not None:
        drv.set_project_child_entities(child_entities)
    return drv


# ---------------------------------------------------------------------------
# register_child
# ---------------------------------------------------------------------------


def test_child_entity_register_creates_state_keys():
    drv = _make_driver()
    drv.register_child("encoder", 5, initial_state={"name": "Lobby TX"})

    # Every declared prop got a key, with caller overrides applied.
    assert drv.state.get("device.ctrl1.encoder.005.name") == "Lobby TX"

    # The rest exist and hold no reading: the child was registered, not read.
    # A value here would be the platform speaking for the hardware — an encoder
    # reporting "HDMI" as its source before anybody asked it.
    for prop in ("ip", "signal_present", "audio_source", "lan_mode"):
        key = f"device.ctrl1.encoder.005.{prop}"
        assert drv.state.has(key), prop
        assert drv.state.get(key) is None, prop

    # Platform-managed `online` defaults to True (registered → assumed online).
    # It is the platform's own statement about the child rather than a reading
    # off it, which is why it has an arm of its own.
    assert drv.state.get("device.ctrl1.encoder.005.online") is True


def test_child_entity_register_idempotent():
    """Calling register_child twice with the same (type, id) is a no-op the
    second time — it does not stomp existing state with fresh defaults."""
    drv = _make_driver()
    drv.register_child("encoder", 5, initial_state={"name": "First"})
    drv.set_child_state("encoder", 5, "signal_present", True)
    # Drift the synthetic `online` flag too — second register must not reset it.
    drv.set_child_state("encoder", 5, "online", False)

    drv.register_child("encoder", 5, initial_state={"name": "Second"})

    assert drv.state.get("device.ctrl1.encoder.005.name") == "First"
    assert drv.state.get("device.ctrl1.encoder.005.signal_present") is True
    assert drv.state.get("device.ctrl1.encoder.005.online") is False
    # Still only registered once.
    assert drv.list_children("encoder") == [5]


def test_register_online_default_true_when_initial_state_omitted():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    assert drv.state.get("device.ctrl1.encoder.001.online") is True


def test_register_online_can_be_set_false_via_initial_state():
    drv = _make_driver()
    drv.register_child("encoder", 1, initial_state={"online": False})
    assert drv.state.get("device.ctrl1.encoder.001.online") is False


def test_register_unknown_initial_state_prop_raises_and_rolls_back():
    drv = _make_driver()
    with pytest.raises(ValueError, match="not declared"):
        drv.register_child("encoder", 7, initial_state={"bogus": "x"})
    # No partial state should remain.
    assert drv.list_children("encoder") == []
    assert drv.state.get("device.ctrl1.encoder.007.name") is None


def test_register_unknown_child_type_raises():
    drv = _make_driver()
    with pytest.raises(ValueError, match="did not declare"):
        drv.register_child("video_wall", 1)


def test_register_id_out_of_range_raises():
    drv = _make_driver()
    with pytest.raises(ValueError, match="between 1 and 762"):
        drv.register_child("encoder", 1000)  # max is 762
    with pytest.raises(ValueError, match="between 1 and 762"):
        drv.register_child("encoder", 0)


def test_register_rejects_non_integer_id():
    drv = _make_driver()
    with pytest.raises(TypeError):
        drv.register_child("encoder", "5")  # str, not int
    with pytest.raises(TypeError):
        # bool is a subclass of int but should still be rejected — otherwise
        # register_child("encoder", True) silently lands at ID 1.
        drv.register_child("encoder", True)


# ---------------------------------------------------------------------------
# Padded local IDs
# ---------------------------------------------------------------------------


def test_state_keys_use_padded_local_id():
    """Encoder pad_width=3 → IDs render as 001/005/762, not 1/5/762."""
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.register_child("encoder", 762)
    snapshot = drv.state.snapshot()
    assert "device.ctrl1.encoder.005.name" in snapshot
    assert "device.ctrl1.encoder.762.name" in snapshot
    assert "device.ctrl1.encoder.5.name" not in snapshot


def test_state_keys_respect_per_type_padding():
    """Decoder declares no pad_width → IDs render bare."""
    drv = _make_driver()
    drv.register_child("decoder", 5)
    snapshot = drv.state.snapshot()
    assert "device.ctrl1.decoder.5.name" in snapshot
    assert "device.ctrl1.decoder.005.name" not in snapshot


# ---------------------------------------------------------------------------
# deregister_child
# ---------------------------------------------------------------------------


def test_child_entity_deregister_removes_state_keys():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.register_child("encoder", 6)
    drv.register_child("decoder", 1)

    drv.deregister_child("encoder", 5)

    snap = drv.state.snapshot()
    assert not any(k.startswith("device.ctrl1.encoder.005.") for k in snap)
    # Sibling and other-type children are untouched.
    assert "device.ctrl1.encoder.006.name" in snap
    assert "device.ctrl1.decoder.1.name" in snap
    assert drv.list_children("encoder") == [6]


def test_deregister_fires_delete_notifications():
    """A subscriber on the child prefix sees one delete per state key."""
    drv = _make_driver()
    drv.register_child("encoder", 5)

    captured: list[tuple[str, Any, Any]] = []
    drv.state.subscribe_children(
        "ctrl1", "encoder",
        lambda k, o, n, s: captured.append((k, o, n)),
    )

    drv.deregister_child("encoder", 5)

    deleted_keys = {k for k, _o, n in captured if n is None}
    assert "device.ctrl1.encoder.005.name" in deleted_keys
    assert "device.ctrl1.encoder.005.online" in deleted_keys


def test_deregister_unknown_child_is_noop():
    drv = _make_driver()
    # No prior register; should not raise and should not fire anything.
    captured: list = []
    drv.state.subscribe("*", lambda k, o, n, s: captured.append(k))
    drv.deregister_child("encoder", 5)
    assert captured == []


# ---------------------------------------------------------------------------
# list_children
# ---------------------------------------------------------------------------


def test_list_children_empty_when_none_registered():
    drv = _make_driver()
    assert drv.list_children("encoder") == []
    # Unknown types also return [] (not a raise) — they're just queries.
    assert drv.list_children("anything") == []


def test_list_children_returns_insertion_order():
    drv = _make_driver()
    drv.register_child("encoder", 7)
    drv.register_child("encoder", 2)
    drv.register_child("encoder", 10)
    assert drv.list_children("encoder") == [7, 2, 10]


# ---------------------------------------------------------------------------
# set_child_state / set_child_state_batch
# ---------------------------------------------------------------------------


def test_set_child_state_unknown_prop_raises():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    with pytest.raises(ValueError, match="not declared"):
        drv.set_child_state("encoder", 5, "bogus", 1)


def test_set_child_state_writes_to_correct_key():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.set_child_state("encoder", 5, "name", "Stage TX")
    assert drv.state.get("device.ctrl1.encoder.005.name") == "Stage TX"


def test_set_child_state_allows_synthetic_online_prop():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.set_child_state("encoder", 5, "online", False)
    assert drv.state.get("device.ctrl1.encoder.005.online") is False


def test_set_child_state_batch_unknown_prop_aborts_entire_batch():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    with pytest.raises(ValueError):
        drv.set_child_state_batch("encoder", 5, {"name": "OK", "bogus": 1})
    # The valid "name" update must NOT have landed — validation is up-front.
    assert drv.state.get("device.ctrl1.encoder.005.name") is None


def test_set_child_state_batch_writes_all_props():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.set_child_state_batch("encoder", 5, {
        "name": "Stage", "ip": "10.0.0.5", "signal_present": True,
    })
    assert drv.state.get("device.ctrl1.encoder.005.name") == "Stage"
    assert drv.state.get("device.ctrl1.encoder.005.ip") == "10.0.0.5"
    assert drv.state.get("device.ctrl1.encoder.005.signal_present") is True


# ---------------------------------------------------------------------------
# set_children_state_batch — atomicity
# ---------------------------------------------------------------------------


def test_set_children_state_batch_atomic():
    """All children's state is in place before any per-key listener fires.

    A bulk subscriber is the cleanest way to assert atomicity: it receives
    one delta list containing every change in the transaction, after the
    store has fully been updated. If the writes were per-key, the bulk
    callback would receive multiple smaller deltas instead.
    """
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("encoder", 2)
    drv.register_child("encoder", 3)

    # Snapshot state for atomicity check: when the bulk callback fires, the
    # store must already reflect *every* write in the batch.
    callbacks: list[list[tuple]] = []
    snapshots: list[dict] = []

    def _bulk(changes: list[tuple]) -> None:
        callbacks.append(list(changes))
        snapshots.append(drv.state.snapshot())

    drv.state.subscribe_bulk("device.ctrl1.encoder.*", _bulk)

    drv.set_children_state_batch([
        ("encoder", 1, {"name": "A", "signal_present": True}),
        ("encoder", 2, {"name": "B", "signal_present": True}),
        ("encoder", 3, {"name": "C", "ip": "10.0.0.3"}),
    ])

    # Exactly one bulk callback, with all 6 changes (3 children × 2 props).
    # Every value we wrote differs from the seeded default, so the store's
    # no-op short-circuit doesn't drop any of them.
    assert len(callbacks) == 1
    assert len(callbacks[0]) == 6

    # And at callback time, all per-child state is already visible.
    snap = snapshots[0]
    assert snap["device.ctrl1.encoder.001.name"] == "A"
    assert snap["device.ctrl1.encoder.001.signal_present"] is True
    assert snap["device.ctrl1.encoder.002.name"] == "B"
    assert snap["device.ctrl1.encoder.003.name"] == "C"
    assert snap["device.ctrl1.encoder.003.ip"] == "10.0.0.3"


def test_set_children_state_batch_rejects_unknown_prop_before_any_write():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("encoder", 2)
    with pytest.raises(ValueError):
        drv.set_children_state_batch([
            ("encoder", 1, {"name": "Updated"}),
            ("encoder", 2, {"bogus": "x"}),
        ])
    # Neither update lands — validation is up-front.
    assert drv.state.get("device.ctrl1.encoder.001.name") is None


def test_set_children_state_batch_empty_is_noop():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    captured: list = []
    drv.state.subscribe("*", lambda k, o, n, s: captured.append(k))
    drv.set_children_state_batch([])
    drv.set_children_state_batch([("encoder", 1, {})])
    assert captured == []


# ---------------------------------------------------------------------------
# StateStore.subscribe_children helper
# ---------------------------------------------------------------------------


def test_subscribe_children_helper():
    """state.subscribe_children resolves to the right glob pattern, fires
    on matching keys, and does NOT fire on unrelated devices/types."""
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("decoder", 1)

    seen: list[str] = []
    drv.state.subscribe_children(
        "ctrl1", "encoder", lambda k, o, n, s: seen.append(k),
    )

    drv.set_child_state("encoder", 1, "name", "X")
    drv.set_child_state("decoder", 1, "name", "Y")  # different type
    drv.set_child_state("encoder", 1, "signal_present", True)

    assert "device.ctrl1.encoder.001.name" in seen
    assert "device.ctrl1.encoder.001.signal_present" in seen
    assert "device.ctrl1.decoder.1.name" not in seen


# ---------------------------------------------------------------------------
# poll_children
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_poll_children_batches_and_applies():
    drv = _make_driver()
    for eid in range(1, 11):
        drv.register_child("encoder", eid)

    seen_batches: list[list[int]] = []

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        seen_batches.append(list(batch_ids))
        # Echo back a state update for every id we were asked about.
        return {eid: {"name": f"E{eid:03d}"} for eid in batch_ids}

    await drv.poll_children(
        "encoder", fetch, batch_size=3, inter_batch_delay=0,
    )

    # 10 IDs / batch_size 3 → batches of 3, 3, 3, 1.
    assert [len(b) for b in seen_batches] == [3, 3, 3, 1]
    assert seen_batches[0] == [1, 2, 3]
    assert seen_batches[-1] == [10]

    # State was applied for every encoder.
    for eid in range(1, 11):
        assert drv.state.get(f"device.ctrl1.encoder.{eid:03d}.name") == f"E{eid:03d}"


@pytest.mark.asyncio
async def test_poll_children_skips_results_for_unregistered_ids():
    """The fetch hook is free to return extra IDs that aren't registered
    (e.g. a child was removed concurrently); the helper drops them rather
    than blowing up validation when computing a state key for an unknown
    child."""
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("encoder", 2)

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        return {
            1: {"name": "Real"},
            999: {"name": "Ghost"},  # not registered — must be ignored
        }

    await drv.poll_children("encoder", fetch, batch_size=10, inter_batch_delay=0)
    assert drv.state.get("device.ctrl1.encoder.001.name") == "Real"
    # No 999-flavored state should exist.
    assert "device.ctrl1.encoder.999.name" not in drv.state.snapshot()


@pytest.mark.asyncio
async def test_poll_children_empty_when_nothing_registered():
    drv = _make_driver()
    fetched: list[list[int]] = []

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        fetched.append(batch_ids)
        return {}

    await drv.poll_children("encoder", fetch)
    assert fetched == []


# ---------------------------------------------------------------------------
# Project-side child_entities -> register_child label injection (P4)
# ---------------------------------------------------------------------------


def test_register_child_injects_project_label():
    """When DeviceManager passes child_entities (from the project file),
    register_child seeds the synthetic `label` state key from the project's
    ChildEntityConfig.label so listeners see the user's name without a
    second update round-trip."""
    drv = _make_driver(child_entities={
        "encoder": {
            "005": {"label": "Lobby TX", "config": {}},
        },
    })
    drv.register_child("encoder", 5)
    assert drv.state.get("device.ctrl1.encoder.005.label") == "Lobby TX"


def test_register_child_label_defaults_empty_without_project_entry():
    """A child with no project-side label gets `label = ""`, not None."""
    drv = _make_driver(child_entities={})
    drv.register_child("encoder", 5)
    assert drv.state.get("device.ctrl1.encoder.005.label") == ""


def test_register_child_initial_state_label_wins_over_project_label():
    """An explicit initial_state[label] takes precedence over the project's
    stored label. This matters for drivers that compute a label from
    discovered metadata (e.g. the device's hostname) when no user label
    has been authored yet."""
    drv = _make_driver(child_entities={
        "encoder": {"005": {"label": "Project Label"}},
    })
    drv.register_child("encoder", 5, initial_state={"label": "Driver Label"})
    assert drv.state.get("device.ctrl1.encoder.005.label") == "Driver Label"


def test_register_child_label_writable_via_set_child_state():
    """set_child_state accepts the synthetic `label` key without raising
    — the IDE writes user-edited labels back through this path."""
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.set_child_state("encoder", 5, "label", "Updated")
    assert drv.state.get("device.ctrl1.encoder.005.label") == "Updated"


def test_register_child_padded_id_lookup():
    """Project entries are keyed by the padded id string, matching the
    state-store convention. Encoder 5 with pad_width=3 must look up "005",
    not "5"."""
    drv = _make_driver(child_entities={
        "encoder": {
            "5": {"label": "WRONG — unpadded key"},
            "005": {"label": "Correct"},
        },
    })
    drv.register_child("encoder", 5)
    assert drv.state.get("device.ctrl1.encoder.005.label") == "Correct"


def test_register_child_project_entries_for_other_types_ignored():
    """Project entries for child_type X don't bleed into child_type Y."""
    drv = _make_driver(child_entities={
        "decoder": {"5": {"label": "Decoder label"}},
    })
    drv.register_child("encoder", 5)
    assert drv.state.get("device.ctrl1.encoder.005.label") == ""


# ---------------------------------------------------------------------------
# String local IDs + dynamic per-child schemas
#
# These exercise the two generic child-entity capabilities used by any
# runtime-discovered device whose sub-units are named (not numbered) and whose
# per-unit control set is only known at connect time. The fixture below is an
# invented DSP — no real product — with a `component` type (string id,
# dynamic per-child schema) and a `named_control` type (string id, static
# schema), mirroring how such a device's topology is auto-imported.
# ---------------------------------------------------------------------------


class _AcmeDspDriver(BaseDriver):
    """Invented DSP fixture: string-keyed, dynamically-schema'd children."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_dsp",
        "name": "Acme DSP",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "child_entity_types": {
            "component": {
                "label": "Component",
                "label_plural": "Components",
                "dynamic": True,
                "id_format": {"type": "string"},
                # No fixed state_variables — each component publishes its own
                # control set at register_child(schema=...).
                "summary_fields": ["label", "kind"],
            },
            "named_control": {
                "label": "Named Control",
                "id_format": {"type": "string", "max_length": 64},
                "state_variables": {
                    "value": {"type": "number"},
                    "string": {"type": "string"},
                },
            },
        },
    }

    async def send_command(self, command: str, params: dict | None = None) -> Any:
        return None


def _make_dsp(device_id: str = "dsp1") -> _AcmeDspDriver:
    """A fresh DSP driver, its device connected (see _make_driver)."""
    drv = _AcmeDspDriver(
        device_id=device_id, config={}, state=StateStore(), events=EventBus(),
    )
    drv.set_state("connected", True)
    return drv


def test_string_local_id_static_type_creates_keys():
    drv = _make_dsp()
    drv.register_child("named_control", "Volume", initial_state={"value": -12.0})
    assert drv.state.get("device.dsp1.named_control.Volume.value") == -12.0
    # Declared but not supplied and not read: the key exists, holding nothing.
    assert drv.state.has("device.dsp1.named_control.Volume.string")
    assert drv.state.get("device.dsp1.named_control.Volume.string") is None
    assert drv.state.get("device.dsp1.named_control.Volume.online") is True
    assert drv.list_children("named_control") == ["Volume"]
    assert drv.is_child_registered("named_control", "Volume") is True
    assert drv.get_child_state("named_control", "Volume")["value"] == -12.0


def test_string_local_id_rejects_unsafe_and_wrong_type():
    drv = _make_dsp()
    # Dot would collide with the state-key separator.
    with pytest.raises(ValueError):
        drv.register_child("named_control", "Room.Volume")
    # Whitespace / glob metacharacters are rejected.
    with pytest.raises(ValueError):
        drv.register_child("named_control", "Main Gain")
    with pytest.raises(ValueError):
        drv.register_child("named_control", "gain*")
    # Empty is rejected.
    with pytest.raises(ValueError):
        drv.register_child("named_control", "")
    # Over max_length (64) is rejected.
    with pytest.raises(ValueError):
        drv.register_child("named_control", "x" * 65)
    # An integer where a string id is declared is a TypeError.
    with pytest.raises(TypeError):
        drv.register_child("named_control", 5)


def test_integer_type_rejects_string_id():
    """A static integer-id driver still rejects a string id (no regression
    from adding string support)."""
    drv = _make_driver()
    with pytest.raises(TypeError):
        drv.register_child("encoder", "five")


def test_dynamic_child_schema_per_instance():
    """Two components of the same dynamic type carry different control sets;
    each validates against its own schema."""
    drv = _make_dsp()
    drv.register_child(
        "component", "PgmGain",
        schema={
            "gain": {"type": "number", "label": "Gain (dB)"},
            "mute": {"type": "boolean"},
        },
        initial_state={"gain": -6.0, "label": "Program Gain"},
    )
    drv.register_child(
        "component", "PgmRouter",
        schema={"select_1": {"type": "integer"}},
    )

    # PgmGain's discovered controls exist; the platform `online`/`label` too.
    assert drv.state.get("device.dsp1.component.PgmGain.gain") == -6.0
    assert drv.state.get("device.dsp1.component.PgmGain.mute") is None
    assert drv.state.get("device.dsp1.component.PgmGain.label") == "Program Gain"
    assert drv.state.get("device.dsp1.component.PgmGain.online") is True
    assert drv.state.get("device.dsp1.component.PgmRouter.select_1") is None

    # Each child validates against ITS OWN schema.
    drv.set_child_state("component", "PgmGain", "gain", -3.0)
    assert drv.state.get("device.dsp1.component.PgmGain.gain") == -3.0
    # PgmGain has no `select_1`; PgmRouter has no `gain`.
    with pytest.raises(ValueError):
        drv.set_child_state("component", "PgmGain", "select_1", 2)
    with pytest.raises(ValueError):
        drv.set_child_state("component", "PgmRouter", "gain", -3.0)


def test_dynamic_child_schema_exposed_via_get_child_schema():
    drv = _make_dsp()
    drv.register_child(
        "component", "PgmGain",
        schema={"gain": {"type": "number"}, "mute": {"type": "boolean"}},
    )
    schema = drv.get_child_schema("component", "PgmGain")
    assert "gain" in schema and "mute" in schema
    # Platform-managed keys injected into the effective schema.
    assert "online" in schema and "label" in schema
    # The type is reported dynamic; the type-level schema carries no controls.
    types = drv.get_child_entity_types()
    assert types["component"]["dynamic"] is True
    assert set(types["component"]["state_variables"]) == {
        "online", "label", "offline_reason", "offline_detail",
    }
    assert drv.is_child_type_dynamic("component") is True
    assert drv.is_child_type_dynamic("named_control") is False


def test_schema_arg_rejected_on_static_type():
    drv = _make_dsp()
    with pytest.raises(ValueError):
        drv.register_child(
            "named_control", "Volume",
            schema={"value": {"type": "number"}},
        )


def test_dynamic_initial_state_unknown_prop_rolls_back_schema():
    """A bad initial_state prop rolls back the registration AND the stored
    per-child schema, so a corrected retry succeeds."""
    drv = _make_dsp()
    with pytest.raises(ValueError):
        drv.register_child(
            "component", "PgmGain",
            schema={"gain": {"type": "number"}},
            initial_state={"nonexistent": 1},
        )
    assert drv.is_child_registered("component", "PgmGain") is False
    # Stored schema was cleaned up — a retry with a different schema works.
    drv.register_child(
        "component", "PgmGain",
        schema={"mute": {"type": "boolean"}},
    )
    assert "mute" in drv.get_child_schema("component", "PgmGain")
    assert "gain" not in drv.get_child_schema("component", "PgmGain")


def test_deregister_dynamic_child_drops_schema():
    """Deregistering a dynamic child clears its stored schema so a later
    re-register can publish a fresh one (topology changed on the device)."""
    drv = _make_dsp()
    drv.register_child(
        "component", "Blk",
        schema={"gain": {"type": "number"}},
    )
    drv.deregister_child("component", "Blk")
    assert drv.state.get("device.dsp1.component.Blk.gain") is None
    # Re-register with a different control set.
    drv.register_child(
        "component", "Blk",
        schema={"position": {"type": "number"}, "label2": {"type": "string"}},
    )
    schema = drv.get_child_schema("component", "Blk")
    assert "position" in schema
    assert "gain" not in schema


def test_dynamic_child_set_batch_validates_per_instance():
    drv = _make_dsp()
    drv.register_child(
        "component", "Mix",
        schema={
            "in_1_gain": {"type": "number"},
            "out_1_mute": {"type": "boolean"},
        },
    )
    drv.set_child_state_batch(
        "component", "Mix",
        {"in_1_gain": -10.0, "out_1_mute": True},
    )
    assert drv.state.get("device.dsp1.component.Mix.in_1_gain") == -10.0
    assert drv.state.get("device.dsp1.component.Mix.out_1_mute") is True
    # A batch with any unknown prop aborts entirely.
    with pytest.raises(ValueError):
        drv.set_child_state_batch(
            "component", "Mix",
            {"in_1_gain": 0.0, "bogus": 1},
        )


# ---------------------------------------------------------------------------
# Guardrails: unregistered-child writes + collision warning
# ---------------------------------------------------------------------------


def test_set_child_state_on_unregistered_child_is_skipped(caplog):
    """A write to an unregistered child used to create orphan state keys —
    visible in Live State and binding pickers but absent from GET /children."""
    drv = _make_driver()
    with caplog.at_level("WARNING"):
        drv.set_child_state("encoder", 99, "name", "Ghost")
    assert drv.state.get("device.ctrl1.encoder.099.name") is None
    assert "unregistered child" in caplog.text


def test_set_child_state_batch_on_unregistered_child_is_skipped(caplog):
    drv = _make_driver()
    with caplog.at_level("WARNING"):
        drv.set_child_state_batch("encoder", 99, {"name": "Ghost", "ip": "10.0.0.9"})
    assert drv.state.get("device.ctrl1.encoder.099.name") is None
    assert "unregistered" in caplog.text


def test_children_batch_skips_unregistered_entries_applies_rest(caplog):
    drv = _make_driver()
    drv.register_child("encoder", 1)
    with caplog.at_level("WARNING"):
        drv.set_children_state_batch([
            ("encoder", 1, {"name": "Live"}),
            ("encoder", 42, {"name": "Ghost"}),
        ])
    assert drv.state.get("device.ctrl1.encoder.001.name") == "Live"
    assert drv.state.get("device.ctrl1.encoder.042.name") is None
    assert "unregistered" in caplog.text


def test_reregister_same_id_with_different_schema_warns(caplog):
    """Two device-native names that sanitize to the same local id collide —
    the second register is an idempotent no-op, which was silent (one
    component just never appeared in the Children panel)."""
    drv = _make_dsp()
    drv.register_child(
        "component", "Main_Gain",
        schema={"gain": {"type": "number"}},
    )
    with caplog.at_level("WARNING"):
        drv.register_child(
            "component", "Main_Gain",
            schema={"mute": {"type": "boolean"}},
        )
    assert "different schema" in caplog.text
    # Same schema again is a clean idempotent no-op — no warning.
    caplog.clear()
    with caplog.at_level("WARNING"):
        drv.register_child(
            "component", "Main_Gain",
            schema={"gain": {"type": "number"}},
        )
    assert "different schema" not in caplog.text


# ---------------------------------------------------------------------------
# Child fault vocabulary — a child gets more than one boolean.
#
# `online` alone made an endpoint somebody carried out of the rack and one
# sitting right there with a wedged service read identically, and the remedy
# for the two is nothing alike. These pin the pair that tells them apart.
# ---------------------------------------------------------------------------


def test_the_two_fault_keys_are_injected_like_online_and_label():
    drv = _make_dsp()
    schema = drv.get_child_entity_types()["named_control"]["state_variables"]
    assert schema["offline_reason"]["type"] == "string"
    assert schema["offline_detail"]["type"] == "string"


def test_reserved_props_is_what_the_schema_injects_from():
    """The constant used to be declared and read nowhere — a second list
    beside two hardcoded setdefaults, claiming to be the rule while the rule
    lived elsewhere. It is now load-bearing, and this is what says so."""
    drv = _make_dsp()
    schema = drv.get_child_entity_types()["named_control"]["state_variables"]
    for prop in BaseDriver._CHILD_RESERVED_PROPS:
        assert prop in schema, prop


def test_a_child_registers_present_and_claiming_nothing():
    drv = _make_dsp()
    drv.register_child("named_control", "Gain1")
    state = drv.get_child_state("named_control", "Gain1")
    assert state["online"] is True
    assert state["offline_reason"] is None
    assert state["offline_detail"] is None


def test_a_declared_enum_fault_key_still_registers_claiming_nothing():
    """A driver may DECLARE the fault keys to attach its own label or help,
    and the natural way to declare `offline_reason` (the way the Driver
    Builder would author it) is an enum of the codes. Declaring it must not
    change what it registers holding: an eight-output frame arriving with
    eight `not_responding` faults nobody has is the failure this pins.

    It is worth keeping even though both halves of the seeding ladder now
    answer None — the explicit arm and _default_for_var_def's fallthrough —
    because those are two different statements ("no code is claimed" vs
    "declared, nobody has reported it") that happen to agree, and only one of
    them is the rule for these keys.
    """

    class EnumDeclaring(BaseDriver):
        DRIVER_INFO = {
            "id": "enum_declaring",
            "name": "Enum Declaring",
            "child_entity_types": {
                "port": {
                    "label": "Port",
                    "state_variables": {
                        "offline_reason": {
                            "type": "enum",
                            "values": ["not_responding", "service_fault"],
                        },
                    },
                },
            },
        }

        async def connect(self) -> bool:
            return True

        async def disconnect(self) -> None:
            return None

        async def send_command(self, command: str, params: Any = None) -> Any:
            return None

    drv = EnumDeclaring("dev", {}, StateStore(), EventBus())
    drv.set_state("connected", True)
    drv.register_child("port", 1)
    assert drv.get_child_state("port", 1)["offline_reason"] is None


def test_a_driver_may_write_the_fault_keys_through_the_normal_path():
    drv = _make_dsp()
    drv.register_child("named_control", "Gain1")
    drv.set_child_state_batch(
        "named_control", "Gain1", drv.child_fault("not_responding"),
    )
    state = drv.get_child_state("named_control", "Gain1")
    assert state["online"] is False
    assert state["offline_reason"] == "not_responding"
    assert "power" in state["offline_detail"].lower()


def test_child_fault_clears_both_keys_and_restores_presence():
    """A fault nothing ever clears makes one transient failure look permanent
    for as long as the device stays up."""
    drv = _make_dsp()
    drv.register_child("named_control", "Gain1")
    drv.set_child_state_batch(
        "named_control", "Gain1", drv.child_fault("service_fault"),
    )
    drv.set_child_state_batch("named_control", "Gain1", drv.child_fault())
    state = drv.get_child_state("named_control", "Gain1")
    assert state["online"] is True
    assert state["offline_reason"] is None
    assert state["offline_detail"] is None


def test_a_fault_code_always_takes_the_boolean_down_with_it():
    """The coupling is the point: `online` is the one glanceable signal, so a
    wedged endpoint reads as not-in-service rather than green with the answer
    hidden in a column somebody has to know to read."""
    for code in ("not_responding", "service_fault"):
        assert BaseDriver.child_fault(code)["online"] is False


def test_a_driver_may_word_its_own_sentence():
    fault = BaseDriver.child_fault("service_fault", "Stream engine is idle.")
    assert fault["offline_detail"] == "Stream engine is idle."
    assert fault["offline_reason"] == "service_fault"


def test_an_unrecognised_code_is_refused_rather_than_written():
    """It would otherwise reach a panel as a bare token with no sentence
    behind it, and a driver typo would look like a code the frontend has
    not learned yet."""
    with pytest.raises(ValueError, match="not a child fault code"):
        BaseDriver.child_fault("wedged")


def test_a_driver_that_declares_a_reserved_prop_keeps_its_own_definition():
    """How a driver adds wording (a label, a help string, a cloud_priority)
    without taking the key over."""

    class Declaring(BaseDriver):
        DRIVER_INFO = {
            "id": "declaring",
            "name": "Declaring",
            "child_entity_types": {
                "port": {
                    "label": "Port",
                    "state_variables": {
                        "offline_reason": {
                            "type": "string",
                            "label": "Why This Port Is Down",
                        },
                    },
                },
            },
        }

        async def connect(self) -> bool:
            return True

        async def disconnect(self) -> None:
            return None

        async def send_command(self, command: str, params: Any = None) -> Any:
            return None

    drv = Declaring("dev", {}, StateStore(), EventBus())
    schema = drv.get_child_entity_types()["port"]["state_variables"]
    assert schema["offline_reason"]["label"] == "Why This Port Is Down"
    # ...and the ones it did not declare still arrive.
    assert schema["offline_detail"]["type"] == "string"


# ---------------------------------------------------------------------------
# What the child-entity runtime does at its edges: the defaults an undeclared
# id_format falls back to, what a refused registration leaves behind, how the
# parent's reachability treats a child that already carries a code, and what
# each door reports. Pinned result by result, so a restructuring that changes
# any of them fails here.
# ---------------------------------------------------------------------------

import asyncio  # noqa: E402
import copy  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402

from openavc.core.connection_fault import (  # noqa: E402
    CHILD_NOT_RESPONDING,
    CHILD_PARENT_OFFLINE,
)


def _driver_with_types(child_types: dict[str, Any]) -> BaseDriver:
    class _Typed(BaseDriver):
        DRIVER_INFO = {
            "id": "acme_widget",
            "name": "Acme Widget",
            "transport": "tcp",
            "state_variables": {},
            "commands": {},
            "child_entity_types": child_types,
        }

        async def send_command(self, command: str, params: Any = None) -> Any:
            return None

    return _Typed("w1", {}, StateStore(), EventBus())


def _observed(drv: BaseDriver) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    drv.contract_observer = lambda kind, detail: seen.append((kind, detail))
    return seen


def test_integer_ids_start_at_one_and_have_no_ceiling_when_undeclared():
    drv = _driver_with_types({"zone": {"id_format": {"type": "integer"}}})
    with pytest.raises(ValueError, match=re.escape("Child zone local_id 0 must be at least 1")):
        drv.register_child("zone", 0)
    drv.register_child("zone", 1)
    drv.register_child("zone", 1_000_000)
    assert drv.list_children("zone") == [1, 1_000_000]
    assert drv.state.has("device.w1.zone.1000000.online")


def test_an_undeclared_id_format_is_an_unpadded_integer():
    drv = _driver_with_types({"zone": {}})
    drv.register_child("zone", 7)
    assert drv.format_child_id("zone", 7) == "7"
    with pytest.raises(TypeError, match=re.escape("Child zone local_id must be int, got str: '7'")):
        drv.register_child("zone", "7")


def test_string_ids_are_capped_at_128_characters_when_undeclared():
    drv = _make_dsp()
    drv.register_child("component", "a" * 128)
    with pytest.raises(ValueError, match=re.escape("exceeds id_format.max_length 128")):
        drv.register_child("component", "b" * 129)


def test_the_string_id_checks_run_type_then_characters_then_length():
    drv = _make_dsp()
    with pytest.raises(TypeError, match=re.escape(
        "Child named_control local_id must be str (id_format.type is 'string'), got int: 5"
    )):
        drv.register_child("named_control", 5)
    with pytest.raises(ValueError, match=re.escape(
        "Child named_control local_id 'a b' is not a valid string id "
        "(allowed characters: letters, digits, '_', '-')"
    )):
        drv.register_child("named_control", "a b")
    with pytest.raises(ValueError, match=re.escape(
        f"Child named_control local_id {'c' * 65!r} exceeds id_format.max_length 64"
    )):
        drv.register_child("named_control", "c" * 65)


def test_an_unsupported_id_kind_is_refused_before_the_id_is_looked_at():
    drv = _driver_with_types({"slot": {"id_format": {"type": "uuid"}}})
    with pytest.raises(ValueError, match=re.escape(
        "Child type 'slot' id_format.type 'uuid' not supported "
        "(only 'integer' and 'string' are supported)"
    )):
        drv.register_child("slot", 1)
    assert drv.list_children("slot") == []


def test_integer_range_messages():
    drv = _make_driver()
    with pytest.raises(ValueError, match=re.escape("Child encoder local_id 763 must be between 1 and 762")):
        drv.register_child("encoder", 763)
    with pytest.raises(TypeError, match=re.escape("Child encoder local_id must be int, got bool: True")):
        drv.register_child("encoder", True)


def test_a_per_child_schema_must_be_a_dict_of_var_defs():
    drv = _make_dsp()
    with pytest.raises(TypeError, match=re.escape("Child component schema must be a dict, got list")):
        drv.register_child("component", "Blk", schema=["gain"])  # type: ignore[arg-type]
    with pytest.raises(TypeError, match=re.escape(
        "Child component schema property 'gain' must map to a var-def dict, got str"
    )):
        drv.register_child("component", "Blk", schema={"gain": "number"})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match=re.escape(
        "Child type 'named_control' is not declared `dynamic: true`; a per-child "
        "schema is only allowed for dynamic child types"
    )):
        drv.register_child("named_control", "x", schema={})
    assert drv.list_children("component") == []


def test_an_undeclared_initial_state_prop_is_refused_with_the_whole_sentence():
    drv = _make_dsp()
    with pytest.raises(ValueError, match="^" + re.escape(
        "Child component initial_state property 'nonexistent' not declared in "
        "child_entity_types['component'].state_variables (or this child's dynamic schema)"
    ) + "$"):
        drv.register_child(
            "component", "Blk", schema={"gain": {"type": "number"}},
            initial_state={"nonexistent": 1},
        )
    drv2 = _make_driver()
    with pytest.raises(ValueError, match="^" + re.escape(
        "Child encoder initial_state property 'bogus' not declared in "
        "child_entity_types['encoder'].state_variables"
    ) + "$"):
        drv2.register_child("encoder", 1, initial_state={"bogus": 1})


def test_an_undeclared_child_prop_write_is_refused_with_the_whole_sentence():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    with pytest.raises(ValueError, match="^" + re.escape(
        "Child encoder property 'bogus' not declared in "
        "child_entity_types['encoder'].state_variables"
    ) + "$"):
        drv.set_child_state("encoder", 1, "bogus", 1)
    dsp = _make_dsp()
    dsp.register_child("component", "Blk", schema={"gain": {"type": "number"}})
    with pytest.raises(ValueError, match="^" + re.escape(
        "Child component property 'mute' not declared in "
        "child_entity_types['component'].state_variables (or this child's dynamic schema)"
    ) + "$"):
        dsp.set_child_state_batch("component", "Blk", {"gain": 1.0, "mute": True})
    assert dsp.state.get("device.dsp1.component.Blk.gain") is None


def test_a_refused_registration_leaves_no_schema_behind():
    drv = _make_dsp()
    with pytest.raises(ValueError):
        drv.register_child(
            "component", "Blk", schema={"gain": {"type": "number"}},
            initial_state={"nonexistent": 1},
        )
    drv.register_child("component", "Blk")
    assert "gain" not in drv.get_child_schema("component", "Blk")


def test_a_refused_registration_keeps_the_other_children_of_its_type():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    with pytest.raises(ValueError):
        drv.register_child("encoder", 2, initial_state={"bogus": 1})
    assert drv.list_children("encoder") == [1]
    assert drv.state.get("device.ctrl1.encoder.001.online") is True
    assert not drv.state.has("device.ctrl1.encoder.002.online")
    drv.register_child("encoder", 2)
    assert drv.list_children("encoder") == [1, 2]


def test_a_refused_registration_of_the_only_child_forgets_the_type():
    drv = _make_driver()
    with pytest.raises(ValueError):
        drv.register_child("encoder", 2, initial_state={"bogus": 1})
    assert drv._children == {}


def test_a_refused_registration_still_uses_up_an_epoch():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    with pytest.raises(ValueError):
        drv.register_child("encoder", 2, initial_state={"bogus": 1})
    drv.register_child("encoder", 3)
    assert drv._children["encoder"] == {1: 1, 3: 3}


def test_deregister_forgets_the_dynamic_schema():
    drv = _make_dsp()
    drv.register_child("component", "Blk", schema={"gain": {"type": "number"}})
    drv.deregister_child("component", "Blk")
    drv.register_child("component", "Blk")
    assert "gain" not in drv.get_child_schema("component", "Blk")
    assert drv._children == {"component": {"Blk": 2}}


def test_register_seeds_every_prop_in_schema_order_in_one_batch():
    drv = _make_driver(child_entities={"encoder": {"005": {"label": "Lobby TX"}}})
    batches: list[dict[str, Any]] = []
    original = drv.state.set_batch

    def recording(updates: dict[str, Any], source: str = "") -> None:
        batches.append(dict(updates))
        original(updates, source=source)

    drv.state.set_batch = recording  # type: ignore[method-assign]
    drv.register_child("encoder", 5, initial_state={"ip": "10.0.0.5", "offline_reason": ""})
    assert batches == [{
        "device.ctrl1.encoder.005.name": None,
        "device.ctrl1.encoder.005.ip": "10.0.0.5",
        "device.ctrl1.encoder.005.signal_present": None,
        "device.ctrl1.encoder.005.audio_source": None,
        "device.ctrl1.encoder.005.lan_mode": None,
        "device.ctrl1.encoder.005.online": True,
        "device.ctrl1.encoder.005.label": "Lobby TX",
        "device.ctrl1.encoder.005.offline_reason": None,
        "device.ctrl1.encoder.005.offline_detail": None,
    }]


def test_the_parent_going_offline_leaves_a_driver_claimed_code_alone():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("encoder", 2)
    drv.set_child_state_batch(
        "encoder", 2, drv.child_fault(CHILD_NOT_RESPONDING, "Encoder 2 is wedged"),
    )
    drv.set_state("connected", False)
    assert drv.state.get("device.ctrl1.encoder.001.online") is False
    assert drv.state.get("device.ctrl1.encoder.001.offline_reason") == CHILD_PARENT_OFFLINE
    assert drv.state.get("device.ctrl1.encoder.002.offline_reason") == CHILD_NOT_RESPONDING
    assert drv.state.get("device.ctrl1.encoder.002.offline_detail") == "Encoder 2 is wedged"
    drv.set_state("connected", True)
    assert drv.state.get("device.ctrl1.encoder.001.online") is True
    assert drv.state.get("device.ctrl1.encoder.001.offline_reason") is None
    assert drv.state.get("device.ctrl1.encoder.002.offline_reason") == CHILD_NOT_RESPONDING
    assert drv.state.get("device.ctrl1.encoder.002.online") is False


def test_the_parent_drop_is_one_batch_across_types_in_registration_order():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("decoder", 4)
    drv.register_child("encoder", 2)
    batches: list[list[str]] = []
    original = drv.state.set_batch

    def recording(updates: dict[str, Any], source: str = "") -> None:
        batches.append(list(updates))
        original(updates, source=source)

    drv.state.set_batch = recording  # type: ignore[method-assign]
    drv.set_state("connected", False)
    drv.set_state("connected", False)
    # The parent's own key is a write of its own.
    assert [b for b in batches if b != ["device.ctrl1.connected"]] == [[
        f"device.ctrl1.{key}.{prop}"
        for key in ("encoder.001", "encoder.002", "decoder.4")
        for prop in ("online", "offline_reason", "offline_detail")
    ]]


def test_a_child_whose_id_no_longer_fits_its_type_is_skipped_when_the_parent_drops():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.register_child("decoder", 30)
    info = copy.deepcopy(drv.DRIVER_INFO)
    info["child_entity_types"]["decoder"]["id_format"]["max"] = 10
    drv.DRIVER_INFO = info
    drv.set_state("connected", False)
    assert drv.state.get("device.ctrl1.encoder.005.offline_reason") == CHILD_PARENT_OFFLINE
    assert drv.state.get("device.ctrl1.decoder.30.online") is True


def test_presence_mode_of_an_undeclared_type_reads_assumed():
    drv = _make_driver()
    assert drv._child_presence_mode("nope") == "assumed"
    assert drv._child_presence_mode("encoder") == "assumed"


def test_get_child_state_of_an_unregistered_child_is_empty_even_with_keys_in_the_store():
    drv = _make_driver()
    drv.state.set("device.ctrl1.encoder.007.name", "Orphan")
    assert drv.get_child_state("encoder", 7) == {}


def test_each_door_reports_an_unregistered_child_in_its_own_words(caplog):
    drv = _make_driver()
    seen = _observed(drv)
    with caplog.at_level(logging.WARNING, logger="openavc.drivers.base"):
        drv.set_child_state("encoder", 9, "name", "x")
        drv.set_child_state_batch("encoder", 9, {"name": "x", "ip": "y"})
        drv.set_children_state_batch([("encoder", 9, {"name": "x", "ip": "y"})])
    assert [r.getMessage() for r in caplog.records if r.name == "openavc.drivers.base"] == [
        "[ctrl1] set_child_state for unregistered child encoder/9 (prop 'name') "
        "skipped — call register_child first",
        "[ctrl1] set_child_state_batch for unregistered child encoder/9 skipped — "
        "call register_child first",
        "[ctrl1] set_children_state_batch entry for unregistered child encoder/9 "
        "skipped — call register_child first",
    ]
    assert seen == [
        ("child_unregistered", {"child_type": "encoder", "local_id": 9, "props": ["name"]}),
        ("child_unregistered", {"child_type": "encoder", "local_id": 9, "props": ["ip", "name"]}),
        ("child_unregistered", {"child_type": "encoder", "local_id": 9, "props": ["ip", "name"]}),
    ]


def test_the_schema_collision_warning_says_what_happened(caplog):
    drv = _make_dsp()
    drv.register_child("component", "Gain", schema={"gain": {"type": "number"}})
    with caplog.at_level(logging.WARNING, logger="openavc.drivers.base"):
        drv.register_child("component", "Gain", schema={"gain": {"type": "number"}})
        drv.register_child("component", "Gain")
        drv.register_child("component", "Gain", schema={"mute": {"type": "boolean"}})
    assert [r.getMessage() for r in caplog.records if r.name == "openavc.drivers.base"] == [
        "[dsp1] register_child('component', 'Gain') ignored: id already registered "
        "with a different schema — likely an id collision after sanitization, or a "
        "schema change without deregister_child() first",
    ]


def test_a_child_write_of_the_wrong_type_is_reported_under_the_child_key():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    seen = _observed(drv)
    drv.set_child_state("encoder", 5, "lan_mode", "two")
    assert len(seen) == 1
    kind, detail = seen[0]
    assert kind == "type_mismatch"
    assert {k: detail[k] for k in ("state", "declared", "value")} == {
        "state": "encoder.005.lan_mode", "declared": "integer", "value": "two",
    }
    assert detail["problem"]
    assert drv.state.get("device.ctrl1.encoder.005.lan_mode") == "two"


def _mismatches(seen: list[tuple[str, dict[str, Any]]]) -> list[tuple[str, Any]]:
    return [(d["state"], d["value"]) for kind, d in seen if kind == "type_mismatch"]


def test_every_child_door_reports_a_wrong_type_alike():
    """A YAML driver writes every child through a batch, so a batch that
    skipped the check left a child value of the wrong type reported to no one."""
    drv = _make_driver()
    drv.register_child("encoder", 5)
    drv.register_child("encoder", 6)
    seen = _observed(drv)
    drv.set_child_state_batch("encoder", 5, {"lan_mode": "two", "name": "Lobby"})
    drv.set_children_state_batch([
        ("encoder", 5, {"lan_mode": "three"}),
        ("encoder", 6, {"audio_source": "SDI", "signal_present": True}),
    ])
    assert _mismatches(seen) == [
        ("encoder.005.lan_mode", "two"),
        ("encoder.005.lan_mode", "three"),
        ("encoder.006.audio_source", "SDI"),
    ]
    assert drv.state.get("device.ctrl1.encoder.005.lan_mode") == "three"
    assert drv.state.get("device.ctrl1.encoder.006.audio_source") == "SDI"


def test_a_value_given_at_registration_is_reported_too():
    drv = _make_driver()
    seen = _observed(drv)
    drv.register_child("encoder", 5, initial_state={"lan_mode": "two"})
    # Registered already: the second call writes nothing, so reports nothing.
    drv.register_child("encoder", 5, initial_state={"lan_mode": "four"})
    assert _mismatches(seen) == [("encoder.005.lan_mode", "two")]
    assert drv.state.get("device.ctrl1.encoder.005.lan_mode") == "two"


def test_a_child_write_that_is_not_made_reports_no_type():
    drv = _make_driver()
    drv.register_child("encoder", 5)
    seen = _observed(drv)
    with pytest.raises(ValueError):
        drv.set_child_state_batch("encoder", 5, {"lan_mode": "two", "nope": 1})
    with pytest.raises(ValueError):
        drv.set_children_state_batch([("encoder", 5, {"lan_mode": "two", "nope": 1})])
    with pytest.raises(ValueError):
        drv.register_child("encoder", 6, initial_state={"lan_mode": "two", "nope": 1})
    drv.set_child_state_batch("encoder", 9, {"lan_mode": "two"})
    drv.set_children_state_batch([("encoder", 9, {"lan_mode": "two"})])
    drv.set_child_state_batch("encoder", 5, {"lan_mode": None})
    assert _mismatches(seen) == []


class _EnumFaultDriver(BaseDriver):
    """Declares a child's fault code as an enum of its own codes, the way the
    Driver Builder would author it: the platform's own codes are not in it."""

    DRIVER_INFO: dict[str, Any] = {
        "id": "acme_widget",
        "name": "Acme Widget",
        "transport": "tcp",
        "state_variables": {},
        "commands": {},
        "child_entity_types": {
            "port": {
                "label": "Port",
                "id_format": {"type": "integer", "min": 1, "max": 8},
                "instances": {"presence": "reported"},
                "state_variables": {
                    "offline_reason": {
                        "type": "enum", "values": ["not_responding", "service_fault"],
                    },
                },
            },
        },
    }

    async def send_command(self, command: str, params: Any = None) -> Any:
        return None


def test_the_platform_own_statements_are_judged_by_no_declaration():
    """Seeding a reported roster's slot not_fitted, marking a child under an
    unreachable device parent_offline, and dropping a driver's claim of it are
    the platform's statements, not the driver's values."""
    drv = _EnumFaultDriver("w1", {}, StateStore(), EventBus())
    seen = _observed(drv)
    drv.register_child("port", 1)
    drv.register_child("port", 2, initial_state={"online": True})
    drv.set_state("connected", True)
    drv.set_state("connected", False)
    drv.set_states({"connected": True})
    drv.set_child_state("port", 1, "offline_reason", "parent_offline")
    assert drv.get_child_state("port", 1)["offline_reason"] == "not_fitted"
    # Clearing a fault with "" stores None, which nothing judges.
    drv.set_child_state_batch("port", 2, {"offline_reason": ""})
    drv.set_child_state("port", 2, "offline_reason", "")
    assert _mismatches(seen) == []
    drv.set_child_state("port", 2, "offline_reason", "acme_jammed")
    assert _mismatches(seen) == [("port.2.offline_reason", "acme_jammed")]


async def test_poll_children_pauses_between_batches_and_not_after_the_last(monkeypatch):
    drv = _make_driver()
    for eid in range(1, 11):
        drv.register_child("encoder", eid)
    pauses: list[float] = []

    async def fake_sleep(delay: float, *args: Any, **kwargs: Any) -> None:
        pauses.append(delay)

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        return {eid: {"name": str(eid)} for eid in batch_ids}

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    await drv.poll_children("encoder", fetch, batch_size=3, inter_batch_delay=0.25)
    assert pauses == [0.25, 0.25, 0.25]
    pauses.clear()
    await drv.poll_children("encoder", fetch, batch_size=3, inter_batch_delay=0)
    assert pauses == []
    pauses.clear()
    await drv.poll_children("encoder", fetch, batch_size=50, inter_batch_delay=0.25)
    assert pauses == []


async def test_poll_children_applies_the_whole_poll_in_one_batch_and_drops_reregistered():
    drv = _make_driver()
    for eid in range(1, 5):
        drv.register_child("encoder", eid)
    applied: list[list[tuple[str, int, dict[str, Any]]]] = []
    original = drv.set_children_state_batch

    def recording(updates: list[tuple[str, int, dict[str, Any]]]) -> None:
        applied.append(list(updates))
        original(updates)

    drv.set_children_state_batch = recording  # type: ignore[method-assign]

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        if 1 in batch_ids:
            drv.deregister_child("encoder", 2)
            drv.register_child("encoder", 2)
        return {eid: {"name": f"E{eid}"} for eid in batch_ids}

    await drv.poll_children("encoder", fetch, batch_size=2, inter_batch_delay=0)
    assert applied == [[
        ("encoder", 1, {"name": "E1"}),
        ("encoder", 3, {"name": "E3"}),
        ("encoder", 4, {"name": "E4"}),
    ]]
    assert drv.state.get("device.ctrl1.encoder.002.name") is None


async def test_poll_children_applies_nothing_when_every_result_is_stale():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    calls: list[Any] = []
    drv.set_children_state_batch = calls.append  # type: ignore[method-assign]

    async def fetch(batch_ids: list[int]) -> dict[int, dict[str, Any]]:
        return {99: {"name": "ghost"}}

    await drv.poll_children("encoder", fetch)
    assert calls == []


def test_children_state_batch_validates_every_live_entry_before_writing_any():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.register_child("encoder", 2)
    with pytest.raises(ValueError, match="'bogus'"):
        drv.set_children_state_batch([
            ("encoder", 1, {"name": "ok"}),
            ("encoder", 77, {"bogus": 1}),
            ("encoder", 2, {"bogus": 1}),
        ])
    assert drv.state.get("device.ctrl1.encoder.001.name") is None


def test_children_state_batch_of_only_unregistered_entries_writes_nothing():
    drv = _make_driver()
    calls: list[Any] = []
    original = drv.state.set_batch
    drv.state.set_batch = lambda u, source="": (calls.append(u), original(u, source=source))  # type: ignore[method-assign]
    drv.set_children_state_batch([("encoder", 5, {"name": "x"})])
    assert calls == []


def test_the_parent_drop_leaves_a_code_alone_even_beside_online_true():
    drv = _make_driver()
    drv.register_child("encoder", 1)
    drv.set_child_state("encoder", 1, "offline_reason", "service_fault")
    drv.set_state("connected", False)
    assert drv.state.get("device.ctrl1.encoder.001.offline_reason") == "service_fault"
    assert drv.state.get("device.ctrl1.encoder.001.online") is True


def test_deregister_under_a_type_with_no_children_is_a_noop_for_any_id():
    drv = _make_driver()
    drv.deregister_child("encoder", [1])  # type: ignore[arg-type]
    drv.deregister_child("nope", {"a": 1})  # type: ignore[arg-type]
    assert drv._children == {}
