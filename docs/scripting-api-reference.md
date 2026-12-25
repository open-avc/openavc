# Scripting API Reference

Quick reference for the `openavc` module available in all OpenAVC scripts.

> For tutorials and patterns, see the [Scripting Guide](scripting-guide.md). This page is a lookup reference for every function, object, and property.

## Import

```python
from openavc import (
    on_event, on_state_change,                        # Decorators
    devices, state, events, macros, log, isc, plugins,  # Proxy objects
    delay, after, every, cancel_timer, cancel_all_timers,  # Timer functions
    compare,                                          # Condition helper
    Event,                                            # Event class
    PanelMessage,                                     # A message for the panel
)
```

You do not need to install anything. The `openavc` module is injected automatically by the Script Engine.

---

## Decorators

### @on_event(pattern)

Register an async function to run when an event matches `pattern`. Supports glob wildcards: `*` for any run of characters, `?` for any one, `[ab]` for one of those listed. Capitals count: `ui.press.Start` does not match `ui.press.start`.

```python
@on_event("ui.press.btn_power")
async def handle(event):
    ...
```

The handler takes one argument, the `Event` object. A handler that cannot
accept it is refused when the script loads, with an error naming the handler.

### Plain functions (called from a control)

A function that is not decorated can be called by a UI control's **Script
Function** action, which passes its parameters by name.

```python
async def select_source(source, level=50):
    ...
```

The Builder reads the parameters from the signature. A decorated handler is not
callable this way. A duplicate name across two enabled scripts refuses rather
than guessing, and the panel says so.

When the function raises, the panel that was pressed shows "This control
couldn't finish. Contact support." and the exception goes to the Scripts view
and the log. A device command the function sent that failed reads the way a
button wired to that command would. To show the room a sentence of your own,
raise `PanelMessage`:

```python
from openavc import PanelMessage, state

def start_film():
    if state.get("var.lamp_hours", 0) > 2000:
        raise PanelMessage("Projector lamp needs replacing")
```

The panel shows the text as written. A `PanelMessage` is not a script error:
the Scripts view does not count it.

### @on_state_change(pattern)

Register an async function to run when a state key matching `pattern` changes. Supports the same wildcards as `@on_event`, and capitals count here too.

```python
@on_state_change("device.projector_main.power")
async def handle(key, old_value, new_value):
    ...
```

**Handler signature:** `async def handler(key: str, old_value, new_value)`

**Timing:** the handler runs *after* the change is applied — the new value is already in the store. Handlers cannot intercept or pre-empt a change. Sibling handlers run concurrently with no defined order. A handler more than a second behind its key is given only the newest value. See the scripting guide for details.

---

## Event Object

| Property / Method | Returns | Description |
|-------------------|---------|-------------|
| `event.name` | `str` | Full event name (e.g., `"ui.press.btn1"`) |
| `event.payload` | `dict` | Copy of the payload dictionary |
| `event.get(key, default)` | `Any` | Safe access to a payload field |
| `event.<key>` | `Any` | Attribute access to payload fields (raises `AttributeError` if missing) |

---

## devices

Control connected AV equipment.

| Method | Returns | Description |
|--------|---------|-------------|
| `await devices.send(device_id, command, params=None)` | `Any` | Send a command to a device. `params` is a dict or `None`. A command that does not run raises with the sentence Send Command shows for it; an offline device raises `ConnectionError`. |
| `devices.list()` | `list[dict]` | List all devices with connection status. |

```python
await devices.send("projector_main", "power_on")
await devices.send("projector_main", "set_input", {"input": "hdmi1"})
await devices.send("dsp1", "set_fader", {"channel": "program", "level": -12.0})
all_devices = devices.list()
```

**Note:** `params` must be a dict, not keyword arguments. Write `{"input": "hdmi1"}`, not `input="hdmi1"`.

---

## state

Read and write the reactive state store. All values are flat primitives (`str`, `int`, `float`, `bool`, `None`).

| Method | Returns | Description |
|--------|---------|-------------|
| `state.get(key, default=None)` | `Any` | Read a state value. |
| `state.set(key, value, source="script")` | `None` | Write a state value. Triggers change notifications. A `system.*` or `isc.*` key, a value that is not a single value (a list), or a `source` OpenAVC tags its own writes with (`isc`, `system`, `cloud`, `ai`, `heartbeat`, `discovered`) is refused and reported on the script's row; the script carries on. Any other `source` word is yours. |
| `state.delete(key)` | `None` | Remove a key entirely (unlike `set(key, None)` which keeps the key). A `system.*` or `isc.*` key is refused, as with `set`. |
| `state.get_namespace(prefix)` | `dict` | Read all keys under a prefix (e.g., `"device.projector_main."`). |

### State Key Namespaces

| Prefix | Example | Who Writes |
|--------|---------|------------|
| `device.<id>.*` | `device.projector_main.power` | Drivers. A script may write one, but the device's next report replaces it |
| `var.*` | `var.room_active` | Scripts, macros, UI |
| `ui.<id>.*` | `ui.btn_power.label` | Scripts (UI element overrides) |
| `system.*` | `system.version` | OpenAVC only: a script's write is refused |
| `plugin.<id>.*` | `plugin.mqtt.connected` | Plugins |
| `isc.<peer_id>.*` | `isc.lobby.device.proj1.power` | Other OpenAVC systems only (Inter-System): a script's write is refused |

### UI Element Overrides

Scripts can directly control UI element appearance by setting `ui.*` keys:

| Key Pattern | Type | Description |
|-------------|------|-------------|
| `ui.<element_id>.label` | `str` | Override the element's display text |
| `ui.<element_id>.bg_color` | `str` | Override background color (hex) |
| `ui.<element_id>.text_color` | `str` | Override text color (hex) |
| `ui.<element_id>.visible` | `bool` | Show or hide the element |
| `ui.<element_id>.opacity` | `float` | Set opacity (0.0 to 1.0) |
| `ui.<element_id>.url` | `str` | On a Web Page element, the page it shows |

Set a key to `None` to clear the override and revert to the Appearance binding or default.

A key naming an element the project does not have, or a property the panel does not draw on that element, is stored but changes nothing on a panel. The script editor marks the line.

---

## events

Emit custom events on the event bus.

| Method | Returns | Description |
|--------|---------|-------------|
| `await events.emit(event_name, payload=None)` | `None` | Fire an event. `payload` is a dict or `None`. A name starting with `system.` is OpenAVC's own and raises `ValueError`. |

```python
await events.emit("custom.room_ready", {"zone": "auditorium"})
```

---

## macros

Run named macros.

| Method | Returns | Description |
|--------|---------|-------------|
| `await macros.execute(macro_id)` | `str` | Run a macro by ID and wait for its last step. Returns how the run ended: `"completed"` (every step ran), `"failed"` (at least one step did not), `"cancelled"` (it was stopped partway) or `"skipped"` (it never started; `macro.skipped` says why). The wait counts toward the 30-second limit on a handler or timer callback. |
| `macros.start(macro_id)` | `None` | Start a macro by ID and return at once (no `await`). The macro runs to its last step however long it takes. Call it from a handler or timer, not from a script's top level. |

Both raise `ValueError` for a macro that is not in the project.

---

## log

Write messages to the system log. Messages appear in the Programmer IDE Log View and script console.

| Method | Description |
|--------|-------------|
| `log.info(message)` | Informational message |
| `log.warning(message)` | Warning message |
| `log.error(message)` | Error message |
| `log.debug(message)` | Debug message (hidden unless debug level is enabled) |

---

## isc

Communicate with other OpenAVC instances on the network. ISC must be enabled in the project configuration.

| Method | Returns | Description |
|--------|---------|-------------|
| `await isc.send_to(instance_id, event, payload=None)` | `None` | Send an event to a specific remote instance. |
| `await isc.broadcast(event, payload=None)` | `None` | Send an event to all connected instances. |
| `await isc.send_command(instance_id, device_id, command, params=None)` | `Any` | Send a device command to a remote instance's equipment. |
| `isc.get_instances()` | `list[dict]` | List all discovered/connected peer instances. |
| `isc.RemoteError` | exception | What `send_command` raises when the peer answered and refused — see below. |

Remote state from peers is available in the state store under `isc.<peer_id>.<key>`, and a panel control can bind to it like any other key.

`isc.send_command` fails in three ways worth telling apart, because each is fixed somewhere different:

| Raises | Means | Where to fix it |
|--------|-------|-----------------|
| `ConnectionError` | There is no live connection to that instance, or it dropped before answering. If it dropped, its message says the command may still run there. | The network, or the peer's ISC settings. |
| `TimeoutError` | The peer did not answer within 10 seconds. The command was sent and may still run there, so check the equipment before you send it again. | The peer, or the equipment it was asked about. |
| `isc.RemoteError` | The peer answered and refused. Its message says why: its remote-command allowlist does not permit the command, it is already running as many remote commands as it accepts, or its device reported a fault. | On the **other** instance. |

```python
try:
    await isc.send_command("lobby", "display1", "power_on")
except isc.RemoteError as e:
    log.warning(f"The lobby refused it: {e}")
except (ConnectionError, TimeoutError) as e:
    log.warning(f"No answer from the lobby: {e}")
```

---

## plugins

Call methods that plugins expose via their `SCRIPT_API` declaration.

```python
# Async method (most plugin methods)
await plugins.<plugin_id>.<method>(*args, **kwargs)

# Sync method (when the plugin marks `sync: True`)
result = plugins.<plugin_id>.<method>(*args, **kwargs)
```

| Pattern | Returns | Description |
|---------|---------|-------------|
| `plugins.<plugin_id>` | `_PluginProxy` | Proxy for a running plugin. Raises `AttributeError` if the plugin isn't installed or running. |
| `plugins.<plugin_id>.<method>` | `Callable` | The bound method. Call signature is whatever the plugin defined. Raises `AttributeError` listing available methods if the name doesn't exist. |
| `dir(plugins)` | `list[str]` | Plugin ids that are currently running and have script methods. |
| `dir(plugins.<plugin_id>)` | `list[str]` | Method names registered by that plugin. |

Whether a method needs `await` depends on the plugin author's choice — async by default, `sync: True` opts a method out. Check the plugin's docs or the script editor's hover help.

---

## Timer Functions

### delay(seconds)

Async sleep. Must be awaited. Pauses the current handler without blocking the system.

```python
await delay(15)  # Wait 15 seconds
```

### after(seconds, callback, *args) -> str

Schedule a function to run once after a delay. Returns a timer ID for cancellation. Non-blocking. Extra positional arguments are passed to the callback.

```python
timer_id = after(15, my_function)
timer_id = after(5, set_input, "hdmi1")  # passes "hdmi1" to set_input()
```

### every(seconds, callback, *args) -> str

Schedule a function to run repeatedly at an interval. Returns a timer ID. Non-blocking. Extra positional arguments are passed to the callback. Call it at the top of the script, where every load starts it again: one started in a `system.started` handler stops at the script's first edit, and the script check marks it.

```python
timer_id = every(60, check_status)
timer_id = every(30, poll_device, "projector_main")  # passes "projector_main" to poll_device()
```

### cancel_timer(timer_id) -> bool

Cancel a timer created by `after()` or `every()`. Returns `True` if cancelled, `False` if not found.

```python
cancelled = cancel_timer(timer_id)
```

### cancel_all_timers() -> int

Cancel every timer the calling script started with `after()` or `every()`. Other scripts' timers keep running. Returns the number of timers cancelled.

```python
count = cancel_all_timers()
```

Timer callbacks get the same protections as event handlers: every callback is bounded by the handler timeout, and a callback that fails or times out is counted on its script's row in the Scripts list and emits a `script.error` event (`script_id`, `handler`, `event` (`every() timer` or `after() timer`), `timer_id`, `error`, `traceback`). A plain `def` callback runs on its script's own thread, so it may block, up to that limit (see the [Scripting Guide](scripting-guide.md#synchronous-vs-asynchronous-handlers)).

---

## Condition Helper

### compare(actual, operator, target=None) -> bool

Compare two values with the same operator semantics macros and triggers use. Handles operator aliases (`"=="`, `">="`, `"equals"`, ...) and coerces types the way condition evaluation does everywhere else — so `compare("75", "gte", 50)` is `True` even though the state value arrived as a string, and a hopeless type mismatch returns `False` instead of raising `TypeError`.

Operators: `eq`, `ne`, `gt`, `lt`, `gte`, `lte`, `truthy`, `falsy` (plus aliases). For `truthy`/`falsy` the `target` argument is ignored.

```python
if compare(state.get("var.volume"), "gte", 50):
    await devices.send("amp_main", "duck")
```

Scripts generated by **Convert to Script** use `compare()` for every macro condition so the script behaves exactly like the macro did.

---

## Event Types

Events fired by the system that scripts can listen for with `@on_event`.

| Pattern | Payload Fields | Description |
|---------|---------------|-------------|
| `ui.press.<element_id>` | `element_id` | Button pressed |
| `ui.release.<element_id>` | `element_id` | Button released |
| `ui.hold.<element_id>` | `element_id` | Button held past threshold |
| `ui.toggle_off.<element_id>` | `element_id` | Toggle button turned off |
| `ui.change.<element_id>` | `element_id`, `value` | Slider or select value changed |
| `ui.brightness.<element_id>` | `element_id`, `value` | A Color Picker's brightness bar was moved, when it is connected to the light's dimmer |
| `ui.select.<element_id>` | `element_id`, `value` | List row selected |
| `ui.route.<element_id>` | `element_id`, `input`, `output` | Video route changed |
| `ui.audio_route.<element_id>` | `element_id`, `input`, `output` | Audio-breakaway route changed |
| `ui.mute_route.<element_id>` | `element_id`, `output`, `mute` | Output mute changed via matrix |
| `ui.audio_mute_route.<element_id>` | `element_id`, `output`, `mute` | Audio-breakaway output mute changed |
| `ui.submit.<element_id>` | `element_id`, `value` | Text input or keypad submitted |
| `ui.failed.<element_id>` | `element_id`, `interaction`, `device`, `message` | A control was used and it did not work. `message` is the sentence the panel shows, `device` the ID of the device that did not take the command, or `None`. One use of a control sends it once, for its first failure. See [What the Panel Does on Its Own](panel-automatic-behavior.md#show-a-message-when-a-control-fails) |
| `ui.page.<page_id>` | (none) | A panel went to this page. Going back or closing an overlay (`$back`, `$dismiss`) visits no page and sends nothing |
| `ui.subpage.<element_id>` | `element_id`, `page_id` | A Sub-page Container was switched to a sub-page. `element_id` is the container and `page_id` the sub-page it now shows |
| `device.connected.<device_id>` | (none) | Device connected |
| `device.disconnected.<device_id>` | (none) | Transport-level loss (socket dropped, serial port gone, poll watchdog tripped) |
| `device.error.<device_id>` | `device_id`, `error` | Protocol/parse/command failure on an otherwise-live connection. `error` is the error's own text, or its type (such as `TimeoutError`) when it has no text; for a command, the device's password and secret parameters in it show as `***`. Complementary to `device.disconnected`; if a single exception is both, only `device.disconnected` fires |
| `macro.started.<macro_id>` | `macro_id`, `name`, `total_steps` | Macro began executing |
| `macro.completed.<macro_id>` | `macro_id`, `name` | Macro finished executing |
| `macro.cancelled.<macro_id>` | `macro_id`, `name` | Macro was cancelled |
| `macro.step_error.<macro_id>` | `macro_id`, `call_chain`, `step_index`, `total_steps`, `action`, `device`, `group`, `command`, `error`, `message`, `description` | A step failed. Fires whether or not the macro stops there — subscribe to this, not `macro.error`, to react to a failure |
| `macro.error.<macro_id>` | `macro_id`, `name`, `error`, `message` | The macro stopped because a step failed. Only fires when the macro has **Stop on Error** set; without it the run continues and ends on `macro.completed` |
| `macro.skipped.<macro_id>` | `macro_id`, `name`, `code`, `message`, `reason` | The macro did not start. `code` is `macro_cooldown` or `macro_overlap` (its own Cooldown or Overlap setting refused the run), `macro_queue_timeout` (its Overlap is Queue and the run before it was still going after five minutes), `macro_queue_cancelled` (the macro was cancelled or changed while this run waited behind another), or `stopping` (the system is shutting down). `message` is the sentence for that code, and `reason` holds the same sentence |
| `system.started` | (none) | System startup complete. Comes once per server start: a script loaded or edited later does not get it |
| `system.stopping` | (none) | System shutting down |
| `system.project.reloaded` | (none) | The project was saved or reloaded, by any change, including the ones the system saves on its own (a setup action, a queued device setting, a value a device fills in, a plugin's own settings). Not fired for a save a handler of this event makes while it runs, or while the system shuts down |
| `help.requested` | `help_id`, `message`, `severity`, `at` | An **Ask for Help** step raised a help request |
| `help.acknowledged` | `help_id`, `acknowledged_by`, `acknowledged_at` | Someone acknowledged the help request in the cloud |
| `isc.peer_connected` | `instance_id`, `name` | Another instance connected |
| `isc.peer_disconnected` | `instance_id`, `name` | Another instance disconnected |
| `isc.<instance_id>.<event>` | `source_instance`, ... | Event from a remote instance |
| `plugin.<plugin_id>.<event>` | (plugin-defined) | Event sent by a plugin |
| `custom.<anything>` | (user-defined) | User-defined events. Fired by a macro's **Emit Event** step, by the same action on a control, or by `events.emit()` |

> **Note on schedules:** Scheduled actions are handled by triggers that directly execute macros, not by events. To run a script on a schedule, create a macro with an "Emit Event" step that fires a custom event, handle that event in your script with `@on_event`, and add a schedule trigger to the macro.

---

## See Also

- [Scripting Guide](scripting-guide.md). Tutorials, patterns, and complete examples.
- [Macros and Triggers](macros-and-triggers.md). When macros are enough and you don't need scripts.
- [Variables and State](variables-and-state.md). Managing state without code.
