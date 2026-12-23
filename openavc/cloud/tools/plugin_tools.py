"""Mixin for AI tool handlers that manage plugin lifecycle and configuration.

Every answer here is kept in the cloud chat history, so a plugin's own error
text reaches it only when the plugin marked it for the reader by raising
``PluginRefusal``; anything else is the platform's sentence pointing at the
Programmer's Log (``PluginLoader.error_for_cloud``). The Programmer's plugin
card still shows the plugin's text as it stands.

For the same reason a plugin's passwords and keys never go into an answer: a
config comes back as the cloud may carry it (``secret_exits.config_as``), a
field named like one as ``***`` at any depth and every secret the system holds
masked in the rest, and a config sent back with ``***`` still in a field keeps
the saved value there. Nor is one taken from the conversation:
``update_plugin_config`` refuses a login typed into the config (a field the
plugin declares as one, a field named like one, a password in an address), as
the device tools do, and sends the person to the plugin's settings. ``***`` or
the saved-login marker sent back keeps the saved one.
"""

import re
from typing import Any

from openavc.cloud.tools import ToolEditError, answered_here, apply_tool_change, apply_tool_edit
from openavc.core import plugin_outcome
from openavc.core.plugin_extension_rules import plugin_namespace
from openavc.core.plugin_extensions import served_surface_layout
from openavc.core.plugin_stop import REMOVED
from openavc.core.project_loader import UIElement
from openavc.core.project_reconcile import PLUGIN
from openavc.utils.log_redaction import keep_masked_secrets, typed_secrets
from openavc.utils.secret_audience import Exit
from openavc.utils.secret_exits import config_as, text_as

# Said with a config that had something masked, so the next write sends it back.
MASKED_NOTE = (
    "Passwords and keys show as ***. To keep a saved one, send *** back "
    "unchanged; to change it, send the new value."
)


def _masked(config: Any) -> dict[str, Any]:
    """The config as an answer may carry it, and the note when it hid something."""
    shown = config_as(Exit.CLOUD, config)
    return {"config": shown, **({"masked": MASKED_NOTE} if shown != config else {})}


def _typed_logins(plugin_id: str, incoming: Any, stored: Any) -> list[str]:
    """The settings in ``incoming`` that carry a login ``stored`` does not:
    each one the plugin declares (``core/plugin_secrets``) and each one named
    like a credential or holding an address's password, as the person reads
    its name."""
    from openavc.core import plugin_secrets
    from openavc.core.device_logins import SAVED_LOGIN
    from openavc.core.plugin_config import field_named, schema_for_plugin
    from openavc.drivers.param_labels import param_label

    schema = schema_for_plugin(plugin_id)

    def label(path: str) -> str:
        """The setting's label where the schema declares it, else its path."""
        field = field_named(schema, path)
        return param_label(field.path[-1], field.definition) if field else path

    names: list[str] = []
    declared = plugin_secrets.declared_for(plugin_id)
    for item, field, _generated in plugin_secrets.places(incoming, declared):
        new = plugin_secrets.get_field(plugin_secrets.holder_of(incoming, item), field)
        old = plugin_secrets.get_field(plugin_secrets.holder_of(stored, item), field)
        if (
            isinstance(new, (str, int, float)) and not isinstance(new, bool)
            and new not in ("", "***", SAVED_LOGIN) and new != old
        ):
            names.append(label(field) if not item else plugin_secrets.display_path(item, field))
    id_keys = {decl.key: decl.id_key for decl in declared.lists}

    def place(path: str) -> str:
        """``streams[1].password`` as ``streams[lobby].password`` when the entry
        has an id, the name the declared half uses for the same place."""
        match = re.match(r"^(?P<list>[^.\[]+)\[(?P<index>\d+)\](?P<rest>.*)$", path)
        if match is None:
            return label(path)
        entries = incoming.get(match["list"]) if isinstance(incoming, dict) else None
        index = int(match["index"])
        entry = entries[index] if isinstance(entries, list) and index < len(entries) else None
        if isinstance(entry, dict):
            keys = [id_keys.get(match["list"]), "id"] + [k for k in entry if str(k).endswith("_id")]
            for key in keys:
                value = entry.get(key) if key else None
                if isinstance(value, (str, int)) and not isinstance(value, bool) and value != "":
                    return f"{match['list']}[{value}]{match['rest']}"
        return path

    for path in typed_secrets(incoming, stored):
        name = place(path)
        if name not in names:
            names.append(name)
    return names


def _login_refusal(names: list[str]) -> str:
    """The answer to a login sent to a plugin tool."""
    one = len(names) == 1
    what = names[0] if one else f"{', '.join(names[:-1])} and {names[-1]}"
    return (
        f"{what} {'is a login' if one else 'are logins'}. Enter "
        f"{'it' if one else 'them'} in this plugin's settings in the Programmer. "
        "Nothing was changed."
    )


def _as_sentence(text: str) -> str:
    """``text`` ending in a full stop, so a sentence can follow it."""
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else f"{text}."


async def _installed_from(plugin_id: str, file_url: str) -> dict[str, Any]:
    """The install's answer, or ``error`` for one refused or whose download
    did not arrive."""
    from openavc.core.plugin_installer import download_failure, install_plugin

    try:
        return await install_plugin(plugin_id, file_url)
    except ValueError as e:
        return {"error": str(e)}
    except Exception as e:
        if why := download_failure(plugin_id, e):
            return {"error": why}
        raise


async def _address_in_the_catalogs(plugin_id: str) -> tuple[str, str]:
    """``(file_url, "")`` for the one catalog entry with this id, or
    ``("", why)`` when there is none to install without being told which: two
    catalogs list the id, none does, or they could not be fetched."""
    from openavc.core.plugin_browse import browse_catalogs

    listing = await browse_catalogs()
    matches = [
        p for p in listing["plugins"] if p.get("id") == plugin_id and p.get("file_url")
    ]
    if len(matches) == 1:
        return matches[0]["file_url"], ""
    if matches:
        named = " and ".join(f"the {p['catalog_name']} catalog" for p in matches)
        return "", (
            f"Plugin '{plugin_id}' is in {named}. Pass the file_url of the "
            "one to install, from browse_community_plugins."
        )
    if listing["error"]:
        return "", f"Could not fetch the plugin catalogs: {listing['error']}"
    return "", f"Plugin '{plugin_id}' not found in the plugin catalogs"


def _not_registered(engine, plugin_id: str) -> str:
    """Why a plugin with no class cannot be enabled: its code did not load
    (core/plugin_outcome.py), or it is not installed."""
    listed = engine.plugin_loader.get_plugin_info(plugin_id) or {}
    if listed.get("status") == plugin_outcome.LOAD_FAILED:
        return plugin_outcome.cloud_sentence(plugin_id)
    return f"Plugin '{plugin_id}' not installed"


class PluginToolsMixin:
    """Plugin listing, install/uninstall, enable/disable, and config tools."""

    async def _list_plugins(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine:
            return {"error": "Engine not available"}
        from openavc.core.plugin_enable import with_switch

        return [with_switch(engine.project, p) for p in engine.plugin_loader.list_plugins(for_cloud=True)]

    async def _browse_community_plugins(self, input: dict) -> Any:
        """Every plugin catalog's plugins, each naming its catalog and the
        ``file_url`` an install of it takes, and why one does not run on this
        system; and each installed plugin's update (core/plugin_updates.py).
        The tool keeps its first name."""
        from openavc.core.plugin_browse import browse_catalogs
        from openavc.core.plugin_updates import updates_in

        listing = await browse_catalogs()
        return {**listing, "updates": updates_in(listing["plugins"])}

    async def _install_plugin(self, input: dict) -> Any:
        plugin_id = input.get("plugin_id", "")
        file_url = input.get("file_url", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        # No address given: the one catalog entry with this id.
        if not file_url:
            file_url, problem = await _address_in_the_catalogs(plugin_id)
            if problem:
                return {"error": problem}

        result = await _installed_from(plugin_id, file_url)
        if result.get("status") == plugin_outcome.LOAD_FAILED:
            # The error is what loading the plugin's code raised: its own
            # text, or Python's. The Installed tab shows it; the Log has it.
            return {**result, "error": plugin_outcome.cloud_sentence(plugin_id)}
        return result

    async def _update_plugin(self, input: dict) -> Any:
        """Update an installed plugin to the newer version in the catalog it
        came from, as the Programmer's Update does (core/plugin_update.py):
        its project entry, settings included, stays as it is, and a new
        version that does not start leaves the previous one in place."""
        from openavc.core import plugin_enable
        from openavc.core.plugin_update import update_plugin
        from openavc.core.plugin_updates import update_for

        engine = self._get_engine()
        if not engine:
            return {"error": "Engine not available"}
        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        update, why = await update_for(plugin_id)
        if update is None:
            return {"error": why}
        run = plugin_enable.UpdateRun(engine, plugin_id, for_cloud=True)
        try:
            result = await update_plugin(plugin_id, update["file_url"], run)
        except ValueError as e:
            return {"error": str(e)}
        if result["status"] != "installed":
            return result
        return {
            **result,
            "status": "updated",
            "previous_version": update["installed_version"],
            "version": update["version"],
        }

    async def _uninstall_plugin(self, input: dict) -> Any:
        from openavc.core.plugin_installer import uninstall_plugin, uninstall_refusal

        engine = self._get_engine()
        if not engine:
            return {"error": "Engine not available"}

        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        project_plugins = engine.project.plugins if engine.project else None
        try:
            # Asked before anything stops: a plugin that may not go keeps
            # running (mirrors the REST uninstall endpoint).
            refusal = uninstall_refusal(plugin_id, project_plugins)
            if refusal:
                return {"error": refusal}
            # Stopped if running, and forgotten: its files go next, whether
            # or not the project has an entry for it.
            await engine.plugin_loader.stop_plugin(plugin_id, REMOVED)
            result = await uninstall_plugin(plugin_id, project_plugins)
        except ValueError as e:
            return {"error": str(e)}

        # Remove from project file. apply_project bumps the revision (a stale
        # editor PUT would otherwise silently restore the entry).
        if engine.project and plugin_id in engine.project.plugins:
            def mutate(project):
                project.plugins.pop(plugin_id, None)
                project.plugin_dependencies = [
                    d for d in project.plugin_dependencies
                    if d.plugin_id != plugin_id
                ]

            await apply_tool_edit(engine, mutate)

        return result

    async def _enable_plugin(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        from openavc.core import plugin_enable
        from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        if plugin_class is None:
            return {"error": _not_registered(engine, plugin_id)}

        # The change first, and its reconcile starts the plugin; a start that
        # failed is then saved as turned off, so a broken plugin is not tried
        # again at every start of the server (core/plugin_enable.py, as the
        # REST enable endpoint does).
        err, outcome = await apply_tool_change(engine, plugin_enable.turn_on(plugin_id, plugin_class))
        if err:
            return err
        success = await plugin_enable.started(engine, plugin_id, outcome)
        config = plugin_enable.entry_config(engine, plugin_id)

        if not success:
            # This answer speaks for the plugin, whose entry is off again.
            answered_here(PLUGIN, plugin_id)
            reason = engine.plugin_loader.error_for_cloud(plugin_id)
            if reason:
                said = f"Plugin '{plugin_id}' failed to start: {_as_sentence(reason)}"
            else:
                said = (
                    f"Plugin '{plugin_id}' couldn't start. "
                    "The Programmer's Log has the details."
                )
            return {
                "status": "error",
                "error": f"{said} The enable was rolled back; its config is preserved.",
                "plugin_id": plugin_id,
                **_masked(config),
            }

        return {
            "status": "enabled",
            "plugin_id": plugin_id,
            **_masked(config),
        }

    async def _disable_plugin(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        def mutate(project):
            if plugin_id not in project.plugins:
                raise ToolEditError({"error": f"Plugin '{plugin_id}' not in project"})
            project.plugins[plugin_id].enabled = False

        # The plugins-section reconcile stops the running plugin.
        err = await apply_tool_edit(engine, mutate)
        if err:
            return err

        return {"status": "disabled", "plugin_id": plugin_id}

    async def _get_plugin_config(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        entry = engine.project.plugins.get(plugin_id)
        if entry is None:
            return {"error": f"Plugin '{plugin_id}' not in project"}

        # Also get schema/setup fields if the plugin class is available
        from openavc.core.plugin_config import (
            missing_required_answer,
            missing_required_fields,
            required_field_names,
            schema_for_plugin,
            with_plugin_defaults,
        )
        from openavc.core.plugin_loader import _PLUGIN_CLASS_REGISTRY

        plugin_class = _PLUGIN_CLASS_REGISTRY.get(plugin_id)
        schema = schema_for_plugin(plugin_id) or {}
        # As the plugin runs with it and the settings form draws it: a setting
        # the saved config holds no value for at its default.
        config = with_plugin_defaults(plugin_id, entry.config)
        result: dict[str, Any] = {
            "plugin_id": plugin_id,
            **_masked(config),
        }

        if plugin_class:
            # A surface layout, and how that kind of surface is written: a
            # surface with buttons by its config's buttons array, a routing
            # matrix by its plugin's actions.
            surface_layout = getattr(plugin_class, "SURFACE_LAYOUT", None)
            if surface_layout:
                result["surface_layout"] = served_surface_layout(plugin_id, surface_layout)
                result.update(surface_format(surface_layout, plugin_id))

            # Plugin-specific AI guidance (optional, declared by plugin author)
            ai_guide = getattr(plugin_class, "AI_GUIDE", None)
            if ai_guide:
                result["ai_guide"] = ai_guide

        result["schema"] = schema
        # Each by its dotted path through groups, as the save's
        # missing_required names it; the ones the saved config leaves unset
        # also by the label the plugin's page names them with.
        result["required_fields"] = required_field_names(schema)
        result.update(missing_required_answer(missing_required_fields(config, schema)))
        return result

    async def _update_plugin_config(self, input: dict) -> Any:
        engine = self._get_engine()
        if not engine or not engine.project:
            return {"error": "No project loaded"}

        plugin_id = input.get("plugin_id", "")
        if not plugin_id:
            return {"error": "plugin_id is required"}

        # 'config' must be explicit — defaulting an omitted arg to {} would
        # silently wipe the plugin's configuration and restart it broken.
        # (An explicit {} is a legitimate complete config for a plugin whose
        # schema has no required fields; only the missing key is an error.)
        if "config" not in input:
            return {
                "error": "config is required — pass the complete configuration "
                         "object (call get_plugin_config first)"
            }
        new_config = input["config"]
        if not isinstance(new_config, dict):
            return {"error": "config must be an object"}

        if plugin_id not in engine.project.plugins:
            return {"error": f"Plugin '{plugin_id}' not in project"}

        from openavc.core.plugin_config import (
            config_problems_added,
            config_save_applied,
            missing_required_answer,
            missing_required_for_plugin,
            missing_required_warning,
            validate_config_for_plugin,
            with_plugin_defaults,
        )

        # What the AI read (get_plugin_config): the saved config with the
        # defaults filled, so a default sent back as it was read is no change.
        read = with_plugin_defaults(plugin_id, engine.project.plugins[plugin_id].config)

        # A login typed into the conversation is not taken: the person enters
        # it in the plugin's settings, where it never passes through the chat.
        typed = _typed_logins(plugin_id, new_config, read)
        if typed:
            return {"error": _login_refusal(typed), "login_settings": typed}

        # The config the AI read had its passwords as ***; one sent back
        # unchanged means keep the saved value, never "the password is ***".
        new_config, unresolved = keep_masked_secrets(
            new_config, read, shown=lambda text: text_as(Exit.CLOUD, text),
        )
        if unresolved:
            return {
                "error": (
                    f"Plugin '{plugin_id}': {', '.join(unresolved)} came back as *** "
                    "but there is no saved value there to keep. Send the real "
                    "value, or ask the user to enter it in the Programmer."
                )
            }

        # Validate config against plugin's CONFIG_SCHEMA if available.
        # Wrong types are rejected; required fields that aren't set yet
        # only warn, mirroring the REST path — the config may legitimately
        # be built up across several calls.
        err = validate_config_for_plugin(plugin_id, new_config)
        if err:
            return {"error": f"Plugin '{plugin_id}': {err}"}
        # The plugin's own judgement, as on the REST path: refuse what this
        # call adds, keep and report what the stored config already carried.
        added, kept = config_problems_added(
            plugin_id, new_config, engine.project.plugins[plugin_id].config,
        )
        if added:
            return {"error": f"Plugin '{plugin_id}': {' '.join(added)}"}
        missing = missing_required_for_plugin(plugin_id, new_config)

        def mutate(project):
            if plugin_id not in project.plugins:
                raise ToolEditError({"error": f"Plugin '{plugin_id}' not in project"})
            project.plugins[plugin_id].config = new_config

        # The change hands the config to the running plugin (core/plugin_config
        # config_save_applied), so one it refuses or cannot save hands nothing.
        err, outcome = await apply_tool_change(engine, mutate)
        if err:
            return err
        applied = config_save_applied(outcome, plugin_id, engine.plugin_loader)

        result = {"status": "updated", "plugin_id": plugin_id, "applied": applied}
        if kept:
            result["config_problems"] = kept
        if missing:
            result.update(missing_required_answer(missing))
            result["warning"] = missing_required_warning(plugin_id, missing)
        elif applied == "start_failed":
            reason = engine.plugin_loader.error_for_cloud(plugin_id)
            if reason:
                result["warning"] = (
                    f"Config saved, but plugin '{plugin_id}' failed to start with "
                    f"it and is stopped: {_as_sentence(reason)}"
                )
            else:
                result["warning"] = (
                    f"Config saved, but plugin '{plugin_id}' failed to start with "
                    f"it and is stopped. Check the config values and plugin logs."
                )
        return result


# Standard config format for control surface plugins (Stream Deck, X-Keys, etc.),
# sent by get_plugin_config with any plugin that declares a SURFACE_LAYOUT. The
# Surface Configurator writes this format; the platform documents it once so
# the AI can configure any surface plugin without plugin-specific hardcoding.
#: The SURFACE_LAYOUT types whose surface is set by the config's buttons array.
BUTTON_LAYOUTS = ("grid", "strip", "custom")

MATRIX_SURFACE_FORMAT = """\
A matrix surface is the plugin's routing grid. It is drawn from live state, not \
from the config, and has no buttons array: its rows are the destinations \
rows_state_pattern matches, its columns the sources columns_state_pattern matches, \
and route_state_pattern (with {{row}}) names the state key whose value is the source \
routed to each row. Clicking a crosspoint emits {namespace}action.route, or \
{namespace}action.unroute when it is routed, with the payload \
{{"row": <the row's token>, "col": <the column's token>}}, each token the * part \
of its key. To route from a macro or script, emit that event.
"""


def surface_format(layout: Any, plugin_id: str) -> dict[str, str]:
    """How a surface of this layout's type is written, for the assistant:
    the button format for one with buttons, the routing for a matrix,
    nothing for a type this release does not draw."""
    layout_type = layout.get("type") if isinstance(layout, dict) else None
    if layout_type in BUTTON_LAYOUTS:
        return {"buttons_format": SURFACE_BUTTONS_FORMAT}
    if layout_type == "matrix":
        return {"surface_format": MATRIX_SURFACE_FORMAT.format(namespace=plugin_namespace(plugin_id))}
    return {}


def _press_default(field: str) -> str:
    """A key's press timing when none is written: the panel's, from the
    schema (a dial's hold threshold is the same one)."""
    return str(UIElement.KEY_DEFAULTS["bindings"][f"do.press.{field}"])


SURFACE_BUTTONS_FORMAT = """\
Control surface buttons are stored in a top-level "buttons" array (NOT under "pages").
Each entry in the array represents one physical button:

{
  "index": 0,            // Button position (0-based, left-to-right then top-to-bottom)
  "page": 0,             // Page number (0-based, for multi-page surfaces)
  "label": "Power",      // Text shown on the button (optional)
  "icon": "power",       // Lucide icon name, e.g. "power", "volume-2", "play" (optional)
  "bg_color": "#1a1a2e", // Per-button default background color, hex (optional)
  "text_color": "#e0e0e0", // Per-button default text color, hex (optional)
  "label_source": "var.x",   // State key whose live value replaces the label (optional)
  "value_source": "var.lvl", // State key shown live under the label (optional)
  "unit": "dB",              // Appended to the live value (optional)
  "display_decimals": 1,     // Decimal places a number shows, 0-20 (optional)
  "meter": { "min": 0, "max": 100, "color": "#8ab493",   // Level bar along the
    "thresholds": [{ "above": 90, "color": "#e05341" }] }, // bottom edge (optional)
  "bindings": {          // Action and feedback configuration
    "press": [{            // MUST be an array of action objects
      "action": "macro",           // Action type: "macro", "device.command", "state.set", "navigate"
      "macro": "macro_name"        // For macro action
      // OR for device.command:
      // "action": "device.command", "device": "device_id", "command": "cmd", "params": {}
      // OR for state.set:
      // "action": "state.set", "key": "var.my_var", "value": "new_value"
      // OR for deck-page navigation:
      // "action": "navigate", "page": "__next_page__" (next), "__prev_page__" (previous),
      //   or a 0-based page index, e.g. "page": 2

      // Optional mode (default is "tap"):
      // "mode": "toggle",  — requires toggle_key, toggle_value, off_action
      // "mode": "hold_repeat", — optional hold_repeat_ms (default HOLD_REPEAT_MS)
      // "mode": "tap_hold", — requires hold_action; optional hold_threshold_ms (default HOLD_THRESHOLD_MS)
    }],
    "feedback": {         // Visual feedback based on state (optional)
      "source": "state",
      "key": "device.my_device.power",   // State key to watch
      "condition": { "equals": true },   // When this matches, button shows active style
      "style_active": { "bg_color": "#ff0606", "text_color": "#ffffff" },
      "style_inactive": { "bg_color": "#56aa02", "text_color": "#ffffff" },
      "label_active": "OFF",             // Condition matches (device IS on) — show what pressing WILL DO
      "label_inactive": "ON"            // Condition doesn't match (device is off) — show what pressing WILL DO
    },
    "visible_when": {     // Hide the button unless this state condition holds (optional)
      "key": "device.projector_1.power",
      "operator": "eq",   // eq, ne, gt, lt, gte, lte, truthy, falsy
      "value": "on"       // omit value for truthy/falsy; use "any":[...] for OR logic
    }
  }
}

Color priority: feedback style > per-button defaults > global plugin config defaults.
A hidden button (visible_when false) renders as a blank black key and ignores presses.
Only include fields you need. Unassigned buttons can be omitted from the array.

Locked buttons (optional): entries that must stay identical on every page (page
switchers, mute-all, help) go in a top-level "global_buttons" array. Same entry shape
as "buttons" but with NO "page" field. A global_buttons entry at an index wins over
any per-page button at that index, on every page. A button navigating to a specific
page index is automatically highlighted while that page is showing.

Pages exist by being used (there is no page-count setting): placing a button, paging
rule, page name, or numeric navigate target on page N creates pages 0 through N.

Automatic paging (optional): add a top-level "auto_page" array alongside "buttons" to
switch pages automatically when state changes:

"auto_page": [
  { "page": 1, "when": { "key": "device.projector_1.power", "operator": "eq", "value": "on" } },
  { "page": 0, "when": { "key": "device.projector_1.power", "operator": "ne", "value": "on" } }
]

Each "when" uses the same operator schema (and supports "any":[...] for OR). Rules are
evaluated in order; the first match wins, so list more specific conditions first.

Dials (optional): surfaces with rotary encoders report a dial_count in their plugin
state. Configure them with a top-level "dials" array (dials are not paged):

"dials": [
  {
    "index": 0,            // Dial position (0-based)
    "label": "Volume",     // Shown on the surface's display if it has one
    "icon": "volume-2",    // Optional icon on the dial's strip readout
    "unit": "%",           // Optional unit appended to the live value
    "display_decimals": 0, // Optional decimal places the live value shows
    "meter": {...},        // Optional level-bar override (automatic when the
                           // adjust has min+max; false disables)
    "adjust": {            // Optional: turn increments a numeric state value
      "key": "var.volume", // var.* variable or the plugin's own plugin.<id>.* state
      "step": 2,           // Added per detent turned (negative when turned back)
      "min": 0, "max": 100 // Optional clamp
    },
    "cw": [{...}],         // Optional actions, fired once per detent turned
    "ccw": [{...}],        // (capped at 8 per event for fast spins)
    "press": [{...}],      // Optional actions on dial push
    "long_press": [{...}], // Optional: hold then release fires these instead
    "hold_threshold_ms": HOLD_THRESHOLD_MS, // Optional (default HOLD_THRESHOLD_MS)
    "pressed_adjust": {...}, // Optional: turning WHILE pushed adjusts this
                             // (fine trim); pressed_cw/pressed_ccw also exist.
                             // A push that turned never fires press/long_press.
    "touch": [{...}],        // Optional: tapping the dial's strip readout
                             // (default: tap presses the dial)
    "long_touch": [{...}],   // Optional long-tap override
    "fader": true            // Optional: taps/swipes on the readout jump the
                             // adjust value to the touched position
  }
]

Action objects use the same format as button "press" actions. A macro or trigger
watching the adjust key turns the dial into a device control (volume, gain, pan).

Touchscreen strip (optional): surfaces reporting has_touchscreen render one zone per
dial by default — the dial's label, icon, live adjust value, and an automatic level
bar when the adjust has bounds; tapping a dial's zone presses the dial. With nothing
configured at all the strip shows a clock ({"touchscreen": {"idle": "blank"}} opts
out). Take over the strip with a top-level "touchscreen" object:

"touchscreen": {
  "zones": [
    {
      "label": "Mics",                 // Static label (label_source state key overrides)
      "value_source": "var.mic_gain",  // State key whose live value is displayed
      "unit": "dB",                    // Optional unit appended to the value
      "display_decimals": 1,           // Optional decimal places, 0-20
      "icon": "mic",                   // Optional Lucide icon
      "meter": { "min": 0, "max": 100, "thresholds": [{...}] },  // Level bar
      "feedback": {...},               // Optional state-driven colors (same
                                       // schema as button feedback)
      "touch": [{...}],                // Optional actions when the zone is tapped
      "long_touch": [{...}],           // Optional actions on long-press (falls back to touch)
      "drag_adjust": {                 // Optional: a horizontal swipe steps a value
        "key": "var.mic_gain", "step": 1, "min": 0, "max": 100,
        "fader": true                  // Taps/swipes jump to the touched position
      },
      "bg_color": "#1a1a2e", "text_color": "#e0e0e0"  // Optional colors
    }
  ]
}

Zones split the strip evenly; explicit "x"/"w" pixel bounds override (strip is
800x100). Default per-dial zones wire drag_adjust to the dial's adjust
automatically, so swiping under a dial does what turning it does. Every touch
briefly flashes the touched zone. Custom zones replace ALL default per-dial
zones — carry over any readouts that should stay.

Touch keys (optional): surfaces reporting touch_key_count in plugin state have
color-only keys at the indices after the LCD keys (key_count .. key_count +
touch_key_count - 1). Configure them as ordinary "buttons" entries at those
indices: presses and feedback work normally, but the key shows only its
bg_color (or feedback bg colors) as an RGB glow — label and icon are ignored.

Info screen (optional): surfaces reporting has_info_screen accept a top-level
"info_strip" object that renders their small secondary screen:

"info_strip": { "source": "state", "key": "var.room_temp", "label": "Temp" }
// or static text:
"info_strip": { "source": "text", "text": "Room A", "label": "" }
// or two elements side by side:
"info_strip": { "items": [
  { "label": "Temp", "key": "var.room_temp", "unit": "F" },
  { "source": "text", "text": "Room A" }
] }

A "state" source shows the key's live value and refreshes when it changes.
Info elements accept the same display fields as zones (icon, unit,
display_decimals, meter, feedback). With no info_strip configured the screen shows a clock;
{"source": "clock"} asks for it explicitly, {"source": "blank"} turns it off.
""".replace("HOLD_REPEAT_MS", _press_default("hold_repeat_ms")).replace(
    "HOLD_THRESHOLD_MS", _press_default("hold_threshold_ms")
)
