"""THE capability table: what each capability a plugin declares in
``PLUGIN_INFO["capabilities"]`` lets it do, and the words the Programmer
shows for it.

A capability is a declaration for the integrator to review before installing
the plugin, not a sandbox: a plugin is Python running in the server's
process, and it can open sockets or files with no capability at all. A
capability does one or more of three things:

- gates PluginAPI methods: a plugin that calls one without the capability
  gets ``PluginPermissionError`` (``PluginAPI._require`` asks
  ``capability_for``);
- permits ``PLUGIN_INFO`` fields: a plugin that declares one without the
  capability is refused when it starts (the rows in
  ``core/plugin_declarations.py`` ask ``capability_for_field``);
- says what the plugin does itself, outside the PluginAPI, for the
  integrator to review before installing it. ``usb_access`` does only this:
  a plugin opens a USB device through its own library, and nothing in the
  server's process can stop it.

``words`` says what a capability lets the plugin do, in the integrator's
terms. The Programmer lists them on a plugin's card in Browse, before Install,
and in its details, from ``GET /api/plugins/capability-words``; it keeps no
copy of its own (``tests/test_plugin_capabilities.py``).

``UNGATED_METHODS`` names the public PluginAPI methods that take no
capability. Every public method is in exactly one of the two places
(``tests/test_plugin_capabilities.py``), so a new method's gate is decided
when it is written.

What a plugin's panel element may reach from the panel is the element's own
grant, ticked in the UI Builder, never the plugin's capabilities
(``core/plugin_extensions.py``).

Purity contract: standard library only, like ``plugin_declarations``, which
imports it; openavc-plugins carries a copy so ``validate.py`` and its
contributor guide read the same table.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    """One capability: what the Programmer says it does, the PluginAPI
    methods it gates and the ``PLUGIN_INFO`` fields it permits."""

    name: str
    words: str
    methods: tuple[str, ...] = ()
    fields: tuple[str, ...] = ()


#: Every capability, in the order the docs list them.
CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        "state_read", "Reads all live state: devices, variables and the system",
        methods=("state_get", "state_get_pattern", "state_subscribe"),
    ),
    Capability("state_write", "Publishes its own state", methods=("state_set",)),
    Capability("variable_write", "Changes variables", methods=("variable_set",)),
    Capability("event_emit", "Sends its own events", methods=("event_emit",)),
    Capability("event_subscribe", "Listens for any event", methods=("event_subscribe",)),
    Capability("macro_execute", "Runs macros", methods=("macro_execute",)),
    Capability("device_command", "Sends commands to devices", methods=("device_command",)),
    Capability(
        "network_listen", "Listens on network ports and searches the network for devices",
        methods=("mdns_browse",), fields=("network_ports",),
    ),
    Capability("usb_access", "Uses USB devices"),
    Capability(
        "http_endpoints", "Adds web addresses to this server for the Programmer and panels",
        methods=("register_router", "proxy_to", "viewer_access"),
    ),
    Capability(
        "guest_endpoints", "Serves pages anyone on the network can open without signing in",
        methods=("register_guest_router", "guest_path", "mint_guest_token", "verify_guest_token"),
        fields=("guest_alias",),
    ),
)

#: The public PluginAPI methods and properties that take no capability.
UNGATED_METHODS = frozenset({
    "state_unsubscribe", "event_unsubscribe",
    "add_device", "local_address", "describe_connection_failure", "listen_address",
    "create_task", "create_periodic_task", "cancel_task",
    "config", "save_config", "plugin_id", "platform", "data_dir", "log",
})

CAPABILITY_NAMES = frozenset(c.name for c in CAPABILITIES)

_BY_METHOD = {method: c.name for c in CAPABILITIES for method in c.methods}
_BY_FIELD = {field: c.name for c in CAPABILITIES for field in c.fields}


def capability_for(method: str) -> str:
    """The capability that gates the PluginAPI method ``method``. Raises
    ``KeyError`` for a method the table does not gate."""
    return _BY_METHOD[method]


def capability_for_field(field: str) -> str:
    """The capability a plugin needs to declare the ``PLUGIN_INFO`` field
    ``field``. Raises ``KeyError`` for a field the table does not name."""
    return _BY_FIELD[field]
