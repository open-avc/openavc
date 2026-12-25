# Scripting Guide

Python scripting API for OpenAVC automation.

> Scripts provide advanced logic beyond what macros can express. If you are new to OpenAVC, start with [Macros and Triggers](macros-and-triggers.md). Macros handle most use cases without code.

## Overview

OpenAVC scripts are Python files that react to events and state changes. They run inside the OpenAVC process with full access to devices, state, and the event bus.

Scripts live in the active project's `scripts/` folder (`projects/default/scripts/`) and are registered in the project's `.avc` file. Use the **Code** view in the Programmer IDE to write and test scripts.

## The openavc Module

Every script imports from the `openavc` module, which is injected by the Script Engine at runtime:

```python
from openavc import (
    on_event, on_state_change,                          # Decorators
    devices, state, events, macros, log, isc, plugins,  # Proxy objects
    delay, after, every, cancel_timer, cancel_all_timers,  # Timer functions
    compare,                                            # Condition helper
    Event,                                              # Event class (for type hints)
)
```

You do not need to install anything. The `openavc` module is provided automatically when the Script Engine loads your script.

## Decorators

### @on_event(pattern)

Register a function to run when an event fires. The handler takes one argument: an `Event` object with attribute access to payload fields.

```python
@on_event("ui.press.btn_system_on")
async def handle_system_on(event):
    log.info(f"Event: {event.name}")        # "ui.press.btn_system_on"
    log.info(f"Element: {event.element_id}") # "btn_system_on"
    await devices.send("projector_main", "power_on")
```

If a handler cannot accept that single argument, the script is refused when it loads and the error names the handler, rather than failing later the first time the event happens to fire.

#### Synchronous vs. asynchronous handlers

A handler can be a plain `def` or an `async def`. Use `async def` for anything that talks to a device or waits: `await devices.send(...)` and `await delay(...)` work only there. A plain `def` suits a quick reaction, and code that calls something slow that cannot be awaited, such as a library that fetches from a web service.

A plain `def` handler runs on its script's own thread, so a blocking line in it (`time.sleep()`, a slow request) delays only that script's next plain handler. Device commands, the touch panels and other scripts keep running. A script's plain handlers run one at a time, in the order things happened, and each call one makes, such as `state.set()`, takes effect before its next line. A plain `def` cannot `await`: to send a device command from one, use `after(0, devices.send, "projector_main", "power_on")` or `macros.start(...)`.

An `async def` handler runs alongside the rest of the system, between its `await`s, so it must never block. A blocking call there freezes everything until it returns, and the time limit cannot interrupt it. Wait with `await delay(seconds)`, and put blocking calls in a plain `def`.

Each run of a handler gets 30 seconds. An async handler still running then is stopped. A plain one cannot be stopped mid-line: it is reported as timed out, and its next call into OpenAVC is refused, which ends it. Code that never calls in again runs on until it finishes. While three runs of one script are stuck like that, its plain handlers are refused until the script is reloaded or the server restarts.

When the server stops or restarts, an `@on_state_change` handler that is still running gets a few seconds to finish, so a persisted variable it sets is saved. If it is still running after that, the server stops without waiting for it.

The same rules apply to `after()`/`every()` timer callbacks and to functions a control calls. A handler or callback that fails or times out is reported on the script's row in the Scripts list (see **Script errors** under [Tips](#tips)).

```python
# Fine: quick, synchronous reaction
@on_state_change("var.room_active")
def on_room_active(key, old, new):
    state.set("var.status_text", "Active" if new else "Idle")

# A plain def may call something that blocks
import urllib.request

@on_event("ui.press.refresh_weather")
def refresh_weather(event):
    reply = urllib.request.urlopen("https://weather.example/today", timeout=10)
    state.set("var.weather", reply.read().decode()[:100])

# Do this for anything that talks to a device or waits: async, with await
@on_event("ui.press.start")
async def on_start(event):
    await devices.send("projector_main", "power_on")
    await delay(2)
    await devices.send("projector_main", "set_input", {"input": "hdmi1"})
```

Supports glob wildcards:

```python
@on_event("ui.press.*")
async def handle_any_press(event):
    log.info(f"Button pressed: {event.name}")
```

#### Event Object

The `Event` object (available via `from openavc import Event`) wraps the event name and payload:

| Property | Description |
|----------|-------------|
| `event.name` | Full event name string (e.g., `"ui.press.btn1"`) |
| `event.payload` | Copy of the payload dict |
| `event.get(key, default)` | Safe access to payload fields |
| `event.<key>` | Attribute access to payload fields (raises `AttributeError` if missing) |

### Called from a control

A button, slider or list row can call one of your functions directly. Write an
ordinary function, with whatever arguments make sense:

```python
from openavc import devices, state, log

async def select_source(source, level=50):
    """Route a source and set the program volume."""
    await devices.send("switcher", "route", {"input": source, "output": 1})
    await devices.send("dsp", "set_control", {"block": "PgmLvl", "control": "level_1", "value": level})
    state.set("var.current_source", source)
```

In the UI Builder, give the control a **Script Function** action, pick
`select_source`, and fill in its parameters. The Builder reads them from the
function itself, so the names always match. One function then serves every
button that calls it:

| Button | source | level |
|---|---|---|
| Laptop | `laptop` | `50` |
| Wireless | `wireless` | `50` |
| Blu-ray | `bluray` | `70` |

A parameter can also carry what the control itself is doing. Press the **$**
button beside it and pick `$value`, and a slider hands the function its own
position:

```python
def set_volume(level):
    log.info(f"Fader moved to {level}")
```

Notes:

- The function has to be a plain function in an enabled script. A handler
  decorated with `@on_event` is called by the system with an `Event` when its
  pattern fires, so it is not offered as a control target and naming one does
  nothing.
- A `def` runs inline and an `async def` is awaited, the same as a handler, so
  use `async def` for anything that talks to equipment or waits.
- If two enabled scripts define the same function name, a control that names it
  refuses rather than guessing, and says so on the panel. Rename one.
- When the function raises, the panel that was pressed shows "This control
  couldn't finish. Contact support." and the exception, with the line that
  raised it, goes to the Scripts view and the log. A device command the
  function sent that failed reads the way a button wired straight to that
  command would ("Lobby Display couldn't run Power On. Contact support."), so
  a failed press is never silent.
- To tell the room something yourself, raise `PanelMessage` with the
  sentence. The panel shows it as written, and the Scripts view does not count
  it as a failure:

  ```python
  from openavc import PanelMessage, state

  def start_film():
      if state.get("var.lamp_hours", 0) > 2000:
          raise PanelMessage("Projector lamp needs replacing")
  ```

### @on_state_change(pattern)

Register a function to run when a state key changes.

```python
@on_state_change("device.projector_main.power")
async def projector_power_changed(key, old_value, new_value):
    if new_value == "warming":
        state.set("var.projector_status_text", "Warming up...")
    elif new_value == "on":
        state.set("var.projector_status_text", "Ready")
    elif new_value == "off":
        state.set("var.projector_status_text", "Off")
```

Supports glob wildcards:

```python
@on_state_change("device.*.power")
async def any_device_power_changed(key, old_value, new_value):
    log.info(f"{key}: {old_value} -> {new_value}")
```

#### Timing

Your handler runs **after** the value is updated. By the time the body executes, the new value is already in the store and other listeners have already started reacting. You cannot "intercept" a change or block it from being seen — `@on_state_change` is for *reacting* to changes, not gating them.

A few practical consequences:

- `state.get(key)` at the start of your handler returns `new_value` (or possibly an even newer value, if more changes have happened since your handler was scheduled).
- Multiple matching handlers run concurrently. Don't depend on a specific order between sibling `@on_state_change` handlers.
- Every handler runs as its own task after the change, so a long-running one does not hold up other state changes. One script's plain `def` handlers see the changes one at a time, in order (see [Synchronous vs. asynchronous handlers](#synchronous-vs-asynchronous-handlers) above).
- A handler that takes longer than its key takes to change (a meter, a level) is given every change while it is less than a second behind. After that, the changes in between are skipped and it gets the newest value, with `old_value` the value before the skipped ones. A handler that watches several keys never misses one key because another changed. A handler that goes on skipping for 10 seconds is reported once on the script's row in the Scripts list.
- If one state change leads your handler to set another, which triggers another handler, and so on, the system caps that cascade depth as a safety net against accidental feedback loops (for example a handler that toggles the very value it reacts to). Keep reactions acyclic.
- `@on_state_change("device.x.power")` and `@on_event("state.changed.device.x.power")` have effectively the same timing — both fire as async tasks after the change. Prefer `@on_state_change` for clearer intent.

## Proxy Objects

### devices (Device Control)

```python
await devices.send(device_id, command, params=None)
devices.list()
```

The `params` argument is a dictionary. Pass `None` (or omit it) for commands that take no parameters.

```python
# No parameters
await devices.send("projector_main", "power_on")

# With parameters (pass a dict)
await devices.send("projector_main", "set_input", {"input": "hdmi1"})
await devices.send("switcher_main", "route", {"input": 3, "output": 1})
await devices.send("dsp1", "set_fader", {"channel": "program", "level": -12.0})

# List all devices
all_devices = devices.list()
```

When a command does not run, `devices.send` raises with the sentence Send Command shows for the same failure, such as "Main Projector couldn't run Power On. The Device Log on its page has the details." A device that is offline raises `ConnectionError`, so a script can handle that case on its own:

```python
try:
    await devices.send("projector_main", "power_on")
except ConnectionError:
    state.set("var.projector_status", "Offline")
```

### state (State Store)

```python
state.get(key, default=None)        # Read a value
state.set(key, value, source="script")  # Write a value (source: any word but OpenAVC's own, such as "isc" or "system")
state.delete(key)                    # Remove a key entirely (unlike set(key, None) which keeps the key)
state.get_namespace(prefix)          # Read all keys under a prefix
```

```python
power = state.get("device.projector_main.power")
is_active = state.get("var.room_active", False)

state.set("var.room_active", True)
state.set("var.current_source_name", "Laptop")

# Get all device keys for projector_main
proj_state = state.get_namespace("device.projector_main.")

# Clean up a temporary state key
state.delete("var.temp_countdown")
```

All state values are flat primitives: `str`, `int`, `float`, `bool`, or `None`. No nested objects.

State key namespaces: `device.<id>.*` (device state), `var.*` (user variables), `ui.*` (UI state), `system.*` (system info), `plugin.<id>.*` (plugin state), `isc.*` (remote instances). Scripts can read any key, and write any key except two:

- `system.*` and `isc.*` keys belong to OpenAVC and to other OpenAVC systems. A `state.set` or `state.delete` on one is refused: the value is not written, the reason shows on the script's row in the Scripts list, and the script carries on with its next line. The same happens to a value that is not a single value, such as a list.
- A `device.*` key can be written, but the device's next report replaces the value. To change the device, send it a command. Writing one by hand is a way to try a control's binding before the device is connected.

The script editor marks each of these lines as you type.

#### Controlling UI Elements from Scripts

You can directly change UI element appearance by setting `ui.*` state keys. These override Appearance and visibility bindings and take effect immediately on the panel.

```python
# Change a button's label and color
state.set("ui.btn_power.label", "WARMING...")
state.set("ui.btn_power.bg_color", "#FFC107")
state.set("ui.btn_power.text_color", "#000000")

# Hide or dim an element
state.set("ui.btn_advanced.visible", False)
state.set("ui.btn_locked.opacity", 0.3)

# Clear an override (reverts to Appearance binding or default)
state.set("ui.btn_power.label", None)
```

Available override keys for any element: `label`, `visible`, `bg_color`, `text_color`, `opacity`; on a Web Page element, also `url`, the page it shows. The element ID is the same ID shown in the UI Builder properties panel. `label` replaces a control's words, or its caption on a slider, dropdown or meter; an image, a clock or a control with no caption has none for it to replace.

A `ui.` key naming an element the project does not have, or a key the panel does not draw on that element (a slider's `value`, say), is stored but changes nothing on a panel. The script editor marks the line and names the element, or the keys the panel draws on it.

#### Comparing State Values

Device state often arrives as strings (a projector reporting `"75"` for lamp hours, `"on"` for power). A plain Python comparison like `state.get("device.proj.lamp_hours") > 1000` raises `TypeError` on a string, and `"75" == 75` is simply `False`. The `compare()` helper applies the same type coercion macros and triggers use, so scripts behave like the rest of the system:

```python
from openavc import compare

if compare(state.get("device.proj.lamp_hours"), "gte", 1000):
    log.warning("Lamp needs replacement soon")

# Operators: eq, ne, gt, lt, gte, lte, truthy, falsy (aliases like ">=" work too)
```

Scripts created with **Convert to Script** in the Macros view use `compare()` for every condition automatically.

### events (Event Bus)

```python
await events.emit(event_name, payload=None)
```

```python
await events.emit("custom.room_ready", {"room": "auditorium"})
```

A name starting with `system.` is OpenAVC's own, and `events.emit()` raises an error for one. The script editor marks that line, and an `@on_event` for a `system.` name OpenAVC never sends, with the `custom.` name to use.

A chain of events, each sent by a handler of the one before, stops after four. The fifth is not sent and the handler carries on past the `events.emit()` line. It is counted on the script's row in the Scripts list, and the editor marks the line that sent it. Two handlers that send each other's events are the usual cause.

#### Handlers with no emitter

A `custom.` event comes from one of four places: a macro's **Emit Event**
step, a control's **Emit Event** action, another script's `events.emit()`, or
an outside system sending it over the API (a Node-RED flow, or a
`POST /api/events` from anything that can make an HTTP request — see
[Node-RED](node-red.md)). A handler waiting for one that nothing in the
project emits looks correct in every way — the script loads, the room simply
does not react — so the IDE marks it: the `@on_event` line carries a warning
and the script list marks the file. If the event is meant to arrive from
outside, the mark is telling you what this script depends on; otherwise it
clears as soon as something in the project emits that name.

Nothing is blocked, and writing the handler before the macro that will fire it
is a normal way to work. Handlers for events the platform itself sends
(`ui.`, `device.`, `plugin.`, `isc.`, `cloud.`) are never marked this way —
those can arrive from anywhere.

### macros (Macro Engine)

```python
await macros.execute(macro_id)   # run it and wait for its last step
macros.start(macro_id)           # start it and continue at once (no await)
```

Both run a macro by its ID. A macro that is not in the project raises `ValueError`.

Use `await macros.execute(...)` when the next line of your script needs the macro to have finished. It gives back how the run ended, as one of four words:

| Result | What happened |
|--------|---------------|
| `"completed"` | Every step ran. |
| `"failed"` | At least one step did not. With **Continue on Error** (the default) the macro still ran the steps after it. |
| `"cancelled"` | The macro was stopped partway: somebody cancelled it, or another macro in its cancel group started. |
| `"skipped"` | The macro never started, so nothing was sent. The `macro.skipped` event says why (see [Event Types](#event-types)). |

```python
from openavc import log, macros, on_event

@on_event("ui.press.btn_start")
async def start_presentation(event):
    outcome = await macros.execute("system_on")
    if outcome != "completed":
        log.warning(f"System On ended {outcome}")
```

The wait counts toward the 30-second limit on every async handler and timer callback: a macro still running at 30 seconds is stopped partway, its remaining steps never run, the handler stops at that `await` without running the lines after it, and the log shows the handler as timed out.

Use `macros.start(...)` for anything longer, such as a shutdown that waits for a projector to cool or a computer to turn off. It returns at once, the way a panel button's Macro action does, and the macro runs to its last step on its own, even if the script is reloaded.

```python
from openavc import after, macros, on_event

@on_event("custom.space_empty")
def space_empty(event):
    after(600, macros.start, "system_off")  # System Off in 10 minutes
```

Call `macros.start` from a handler or a timer callback, not from a script's top level; to run a macro when the system starts, give the macro a Startup trigger instead. To act when a started macro ends, handle `macro.completed.<macro_id>` (see [Event Types](#event-types)).

### log (Logger)

```python
log.info(message)
log.warning(message)
log.error(message)
log.debug(message)
```

Log messages appear in the Programmer IDE's Log View and in the script console.

### isc (Inter-System Communication)

```python
await isc.send_to(instance_id, event, payload=None)
await isc.broadcast(event, payload=None)
await isc.send_command(instance_id, device_id, command, params=None)
isc.get_instances()
isc.RemoteError          # exception (see below)
```

Communicate with other OpenAVC instances on the network. ISC must be enabled in the project's `isc` configuration.

```python
from openavc import isc, on_event, log

# Send an event to a specific instance
await isc.send_to("lobby-instance-id", "custom.all_off", {"zone": "building"})

# Broadcast to all connected instances
await isc.broadcast("custom.fire_alarm", {"zone": "all"})

# Send a device command to a remote instance's equipment
result = await isc.send_command("lobby-instance-id", "display1", "power_off")

# List all discovered peers
peers = isc.get_instances()
for p in peers:
    log.info(f"Peer: {p['name']} connected={p['connected']}")

# React to events from remote instances
@on_event("isc.*.custom.panic_button")
async def handle_remote_panic(event):
    log.warning(f"Panic from {event.source_instance}")
    await devices.send("display_main", "show_alert")
```

#### When a remote command fails

`isc.send_command` can fail in three ways, and they are worth telling apart, because each one is fixed somewhere different:

- **`isc.RemoteError`** — the other instance answered, and its answer was no. The message says why: its `allowed_remote_commands` allowlist does not permit the command, it is already running as many remote commands as it accepts, or the device it was asked about reported a fault. The fix is on **that** instance, not this one.
- **`ConnectionError`** — there is no live connection to that instance, or it dropped before answering. If it dropped, the message says the command may still run there.
- **`TimeoutError`** — the peer did not answer within 10 seconds. The command was sent and may still run there, so check the equipment before you send it again. A toggle sent twice ends up where it started.

```python
try:
    await isc.send_command("lobby-instance-id", "display1", "power_off")
except isc.RemoteError as e:
    log.warning(f"The lobby refused it: {e}")
except (ConnectionError, TimeoutError) as e:
    log.warning(f"No answer from the lobby: {e}")
```

Remote state from peers is available in the state store under `isc.<peer_id>.<key>`, and a panel control can bind to it like any other key:

```python
# Read state from a remote instance
remote_power = state.get("isc.lobby-id.device.projector1.power")
```

### plugins (Plugin Methods)

```python
from openavc import plugins

# Async methods
await plugins.audio_player.play("chime_soft", volume=0.6)

# Sync methods (no await)
sounds = plugins.audio_player.list_sounds()
```

Plugins can register methods under `openavc.plugins.<plugin_id>` via their `SCRIPT_API` declaration. Each method is called like a normal Python function — positional and keyword arguments work as the plugin author defined them. Whether you `await` depends on whether the plugin marked the method as async (the default) or `sync: True`.

If the plugin isn't installed or isn't currently running, the proxy raises `AttributeError` with a message naming the plugin id. If the plugin is running but the method doesn't exist, the error message lists the methods that *are* available — useful for catching typos.

To see what's available in your project, hover any `plugins.<plugin_id>` reference in the script editor or check the plugin's docs (look for the `SCRIPT_API` section in its README).

## Timer Functions

### delay(seconds)

Async sleep. Pauses the current handler. Must be awaited.

```python
await devices.send("projector_main", "power_on")
await delay(15)  # Wait for warmup
await devices.send("projector_main", "set_input", {"input": "hdmi1"})
```

### after(seconds, callback)

Non-blocking: schedules a function to run once after a delay. Returns a timer ID.

```python
async def set_input():
    await devices.send("projector_main", "set_input", {"input": "hdmi1"})

timer_id = after(15, set_input)
```

### every(seconds, callback)

Recurring timer. Returns a timer ID. Start it at the top of the script, where every load starts it again. Started in a `system.started` handler, it runs only until the script's first edit, because that event comes once, when the server starts. The editor marks that line, and the script list marks the file.

```python
async def check_status():
    power = state.get("device.projector_main.power")
    log.info(f"Projector power: {power}")

timer_id = every(60, check_status)
```

### cancel_timer(timer_id)

Cancel a timer created by `after()` or `every()`. Returns `True` if cancelled, `False` if the timer was not found.

```python
timer_id = every(60, check_status)
# Later...
cancel_timer(timer_id)
```

### cancel_all_timers()

Cancel every timer this script started with `after()` or `every()`. Other scripts' timers keep running. Returns the number of timers cancelled. Useful for cleanup when the script switches modes.

```python
count = cancel_all_timers()
log.info(f"Cancelled {count} timers")
```

## State Key Conventions

| Pattern | Example | Description |
|---------|---------|-------------|
| `device.<id>.<property>` | `device.projector_main.power` | Device state |
| `device.<id>.<type>.<local_id>.<property>` | `device.matrix_main.encoder.005.signal_present` | Child-entity state (sub-units like encoders, zones, presets). Read it, subscribe with `@on_state_change`, and use it in conditions exactly like any other key. |
| `var.<name>` | `var.room_active` | User-defined variable |
| `ui.<id>.<property>` | `ui.vol_slider.visible` | Changes a control on every panel (see Controlling UI Elements from Scripts) |
| `system.<property>` | `system.version` | System state |

## Event Types

| Pattern | Description |
|---------|-------------|
| `ui.press.<element_id>` | Button pressed |
| `ui.release.<element_id>` | Button released |
| `ui.hold.<element_id>` | Button held past threshold |
| `ui.toggle_off.<element_id>` | Toggle button turned off |
| `ui.change.<element_id>` | Slider or select value changed (payload includes `value`) |
| `ui.brightness.<element_id>` | A Color Picker's brightness bar was moved, when it is connected to the light's dimmer (payload includes `value`) |
| `ui.select.<element_id>` | List row selected (payload includes `value`) |
| `ui.route.<element_id>` | Video route changed (payload includes `input`, `output`) |
| `ui.audio_route.<element_id>` | Audio-breakaway route changed (payload includes `input`, `output`) |
| `ui.mute_route.<element_id>` | Output mute changed via matrix (payload includes `output`, `mute`) |
| `ui.audio_mute_route.<element_id>` | Audio-breakaway output mute changed (payload includes `output`, `mute`) |
| `ui.submit.<element_id>` | Text input or keypad submitted (payload includes `value`) |
| `ui.failed.<element_id>` | A control was used and it did not work (payload includes `interaction`, `device` and `message`, the sentence the panel shows). See [What the Panel Does on Its Own](panel-automatic-behavior.md#show-a-message-when-a-control-fails) |
| `ui.page.<page_id>` | A panel went to this page (no payload). Going back or closing an overlay (`$back`, `$dismiss`) visits no page and sends nothing |
| `ui.subpage.<element_id>` | A Sub-page Container was switched to a sub-page (payload includes `page_id`, the sub-page it now shows) |
| `device.connected.<device_id>` | Device connected |
| `device.disconnected.<device_id>` | Device disconnected — transport-level loss (socket dropped, serial port gone, poll watchdog tripped) |
| `device.error.<device_id>` | Protocol/parse/command failure on an otherwise-live connection (payload includes `device_id`, `error`: the error's own text, or its type, such as `TimeoutError`, when it has no text; for a command, the device's password and secret parameters in it show as `***`). Distinct from `device.disconnected.<device_id>` — see note below |
| `macro.started.<macro_id>` | Macro began executing |
| `macro.completed.<macro_id>` | Macro finished executing |
| `macro.cancelled.<macro_id>` | Macro was cancelled |
| `macro.step_error.<macro_id>` | A step failed (payload includes `error` and a readable `message`). Fires whether or not the macro stops there, so this is the one to listen for |
| `macro.error.<macro_id>` | The macro stopped because a step failed (payload includes `error` and the failed step's readable `message`). Only fires on a macro with **Stop on Error** set — otherwise the run continues past the failure and ends on `macro.completed` |
| `macro.skipped.<macro_id>` | The macro did not start (payload includes `code`, which names the reason, and `message`, its sentence; the codes are in the [Scripting API Reference](scripting-api-reference.md)) |
| `system.started` | System startup complete. Comes once per server start: a script loaded or edited later does not get it |
| `system.stopping` | System shutting down |
| `system.project.reloaded` | The project was saved or reloaded: an edit, an import, a cloud push, or a change the system saves on its own (a device setup action's settings, a setting queued for an offline device or cleared once the device takes it, a value a device fills in, a plugin's own settings). A save your handler makes while it runs does not fire it again, and it is not fired while the system shuts down |
| `help.requested` | An **Ask for Help** step raised a help request (payload includes `help_id`, `message`, `severity`) |
| `help.acknowledged` | Someone acknowledged the help request in the cloud (payload includes `help_id`, `acknowledged_by`) |
| `isc.peer_connected` | Another OpenAVC instance connected (payload includes `instance_id`, `name`) |
| `isc.peer_disconnected` | Another OpenAVC instance disconnected (payload includes `instance_id`, `name`) |
| `isc.<instance_id>.<event>` | Event from a remote OpenAVC instance |
| `plugin.<plugin_id>.<event>` | Event sent by a plugin |
| `custom.<anything>` | User-defined events |

> **`device.disconnected` vs `device.error`.** These two are complementary, not interchangeable. `device.disconnected` fires when the transport itself fails — the TCP socket drops, the serial port unplugs, the poll watchdog trips on a connectionless transport. The device's `connected` state flips to `False` at the same moment. `device.error` fires when a command or poll completes against a live transport but the protocol layer fails: a command the device rejects, a decode error, an HTTP 5xx, a malformed response, a driver's response rule that fails while reading a reply (once for each rule). The connection is presumed alive; only that operation went wrong. A command OpenAVC refuses before sending anything (a parameter out of range, missing or of the wrong type, a command the driver does not have, a device that is offline) fires no event: whoever sent it gets the refusal. If the same exception is both (e.g. a TCP write fails because the socket just died), only `device.disconnected` fires — the transport callback owns that path.
>
> **Note on schedules:** Scheduled actions are handled via triggers, not events. A schedule trigger directly executes its macro when the cron expression matches. To run a script on a schedule, create a macro with an Emit Event step that fires a custom event, handle that event in your script with `@on_event`, and attach a schedule trigger to the macro.

## Complete Examples

### Room On / Off

```python
from openavc import on_event, devices, state, log, delay

@on_event("ui.press.btn_system_on")
async def system_on(event):
    log.info("System ON triggered")
    state.set("var.room_active", True)

    await devices.send("projector_main", "power_on")
    await devices.send("screen_relay", "close", {"channel": 1})
    await devices.send("display_lobby", "power_on")

    await delay(15)
    await devices.send("projector_main", "set_input", {"input": "hdmi1"})
    await devices.send("switcher_main", "route", {"input": 3, "output": 1})
    await devices.send("dsp1", "set_control", {"block": "Level1", "control": "level_1", "value": -12.0})

@on_event("ui.press.btn_system_off")
async def system_off(event):
    await devices.send("screen_relay", "open", {"channel": 1})
    await delay(5)
    await devices.send("projector_main", "power_off")
    await devices.send("dsp1", "set_control", {"block": "Mute1", "control": "mute_1", "value": True})
    await devices.send("display_lobby", "power_off")
    state.set("var.room_active", False)
```

### Volume Mapping

```python
from openavc import on_event, devices

@on_event("ui.change.vol_slider")
async def volume_changed(event):
    # UI slider: 0-100, DSP expects: -100.0 to 0.0 dB
    # event.value contains the slider value
    db = (event.value / 100.0) * 100.0 - 100.0
    await devices.send("dsp1", "set_control", {"block": "PgmLvl", "control": "level_1", "value": db})
```

### State-Reactive Logic

> **Tip:** For simple device-to-variable mirroring like the example below, you can now use **variable source binding** instead of a script. In the State tab, edit a variable and set its Source to "Bound to state key" with a value map. Scripts are still the right choice for complex transformations, conditional logic, or when you need to update multiple variables from one state change.

```python
from openavc import on_state_change, state

@on_state_change("device.projector_main.power")
async def projector_state_changed(key, old_value, new_value):
    status_map = {
        "warming": "Warming up...",
        "on": "Ready",
        "cooling": "Cooling down...",
        "off": "Off"
    }
    state.set("var.projector_status_text", status_map.get(new_value, "Unknown"))
```

### Recurring Status Check with Timer

```python
from openavc import state, log, every

async def poll_occupancy():
    occupied = state.get("device.sensor1.occupied", False)
    if not occupied and state.get("var.room_active"):
        log.warning("Room active but unoccupied -- consider auto-shutdown")

every(300, poll_occupancy)
```

The timer is started at the top of the script, below the function it calls. It starts each time the script loads, and saving an edit clears the old one and starts the new one.

## Tips

- **Use `async def` for any handler that talks to a device or waits**, with `await` on the command or delay. A plain `def` handler runs on its script's own thread: it may block, up to the 30-second limit, but cannot `await`.
- **Script errors**: a handler, timer callback or control's function that throws or times out is counted on the script's row in the Scripts list, and hovering the row shows the last failure. So is a control's call refused before the function runs (no such function, two scripts defining it, or parameters it does not take), on each script it names, and an event dropped at the chain limit. Open the script and the editor marks the line that raised or sent it. Each failure is also logged and, except a dropped event, sent to the Programmer's WebSocket connections (never a panel's) as a `script.error` event with `script_id`, `handler`, `event`, `error`, and `traceback` fields. The system keeps running: one broken handler does not take down the server, and the mark stays until you reload the script, so a failure overnight is still there in the morning.
- **Error handling**: wrap device commands in `try`/`except` if the device might be offline.
- **Hot reload**: click **Save & Reload Script** in the Code view to reload a script without restarting the server. Saving, disabling or deleting a script stops the version that was running: a handler of it still running at that moment finishes, but a timer it starts after that does not run, and a handler that had not started yet does not run either.
- **No sandbox**: scripts run in the server process with full Python access. This is intentional. The programmer IS the system administrator (same trust model as Crestron SIMPL# or Q-SYS Lua).
- **Never block inside an `async def`**: use `await delay()` instead of `time.sleep()`. A blocking call there freezes the entire system. Blocking calls belong in a plain `def`.
- **Nothing at the top level should loop.** Code outside a handler runs once, when the script loads, and it gets 10 seconds. Past that the load is abandoned and the script does not run. Work that repeats belongs in `every()`. A loop that calls into the platform is stopped at its next call, so fixing the script and clicking Run clears it; a loop that calls nothing at all cannot be stopped and keeps a core busy until the server restarts, which is slow enough to make healthy devices look like they are dropping offline. The Scripts list says which one you have.
- **Params are dicts**: `devices.send()` takes an optional dictionary as its third argument, not keyword arguments. Write `devices.send("proj", "set_input", {"input": "hdmi1"})`, not `devices.send("proj", "set_input", input="hdmi1")`.

## See Also

- [Scripting API Reference](scripting-api-reference.md). Quick lookup for every function, object, and property.
- [Macros and Triggers](macros-and-triggers.md). Automation without code.
- [Programmer Overview](programmer-overview.md). IDE walkthrough.
- [Scheduling Guide](scheduling-guide.md). Cron schedules, trigger-schedules, and timers.
- [Creating Drivers](creating-drivers.md). Driver development guide.
