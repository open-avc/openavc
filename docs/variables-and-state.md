# Variables and State

Manage user variables, monitor device state, and track system activity.

The **State** tab (sidebar) is your central hub for variables, device states, and system activity. It has three sub-tabs:

## Variables

Manages user-defined variables and shows where each is used. Variables are the glue between UI elements, macros, triggers, and scripts.

**Creating Variables:** Click **New Variable** in the header:
- **Name**: descriptive identifier (e.g., `room_active`, `current_source`, `volume_level`)
- **Type**: string, number, or boolean
- **Default value**: initial value on system start
- **Description** (optional): freeform text explaining the variable's purpose. Shows in tooltips and the Variable Key Picker throughout the IDE.

**Current Value:** a variable's detail panel shows the value it holds now and lets you change it. A boolean variable's **Default Value** and **Current Value** are Yes / No choices.

State key format: `var.<name>` (e.g., `var.room_active`, `var.current_source`)

**Persistence:** By default, variables reset to their default value when the server restarts. Enable **Persist Across Restarts** in the variable's detail panel to save the current value to disk. Persisted values survive reboots and power outages, so the system comes back in the same state it was in. Useful for room mode, last selected source, and similar stateful values. Persisted values are stored in `state.json` alongside the project file. A change is saved about a second after it is made (several changes within that second are saved together), and once saved it survives a power cut. A value set while the server stops or restarts is saved too: a **System Stopping** trigger, a script or a plugin can set a persisted variable on the way down, and the system comes back with that value. Persisted values are loaded before any scripts or triggers run at startup, so your automation always sees the correct state from the start. Opening a different project, creating a blank one or restoring a backup starts every variable the way a restart does: from the saved values that project brings (a backup's, none for a library copy or a blank project) or its default.

Keep in mind that device states are always re-polled from hardware when devices reconnect, so they are always current. A persisted variable, however, reflects whatever value it had when the system last ran. If the real world changed while the system was off (for example, someone manually switched an input on a matrix switcher), a persisted variable tracking that input could be stale. For variables that need to stay in sync with hardware, use a **Source Binding** (below) or a **Startup trigger** to re-read the device state and update the variable when the system comes back online. See [Macros and Triggers](macros-and-triggers.md) for details on startup triggers.

**Validation Rules:** In a variable's detail panel, you can set optional validation constraints. For number variables, set a min and/or max value. For string variables, define a list of allowed values (enum). When a value violates its validation rule (set via macro, script, or UI), a warning appears in the variable detail and System Log. Activity records the value change. Validation retains the written value; it does not block or clamp the set, so automation continues running.

**Renaming Variables:** Click the rename icon next to a variable's ID to rename it. The IDE previews every reference that will be updated (macros, triggers, UI bindings, scripts) before applying the change. All references are updated automatically.

**Usage Cross-Reference:** Each variable shows a count and list of everywhere it is referenced: macros, UI elements, triggers, scripts, monitors and plugin settings (a message bridge's row, a control surface's key). Use the **Delete Unused** button in the header to bulk-remove variables with zero references (with confirmation showing which variables will be deleted). If the plugin settings cannot be checked, nothing is deleted; try again in a moment.

**Source Binding:** Variables can optionally be *bound* to a device state key. Choose "Bound to state key" in the Source section of a variable's detail panel, select the device state to mirror, and optionally add a value map to translate hardware values into friendly text (e.g., `on` → `Ready`, `warming` → `Warming Up`). This eliminates the need for scripts for simple device-to-variable mirroring.

**Create variables without leaving the editor:** Anywhere you pick a state key -- a Set Variable action, a UI control's **Value** binding, a macro step, a trigger condition -- the picker has a **Create New Variable** option inline. Give it a name, type, and default, and the variable is created and selected in one step, so you can author a binding and the variable it needs together. This is the "pick, don't type" approach used throughout the IDE: you choose keys from a searchable list that shows each one's live value, instead of typing `var.x` by hand and hoping it matches.

**Two-way controls (read and write a variable):** A UI control can both *show* a variable and *change* it. In the UI Builder, set the control's **Shows > Value** to a `var.*` key and check **Two-way (this control can change it)**. Now a slider writes the variable as you drag it, a select writes it when you pick an option, a text field writes it as you type -- and the control still reflects the variable if a macro or script changes it elsewhere. Two-way is available **only for writable `var.*` keys**. You cannot make a control two-way to a `device.*` key: device state is a read-only mirror of what the hardware last reported, and writing it would simply be overwritten on the next poll. To make a control drive a device, read the device value and add a command under **Does** that uses `$value` (see [UI Builder](ui-builder.md)). This is the binding model's one firm rule: never write `device.*` state directly; drive a device with a command.

**Common Variable Patterns:**

| Variable | Type | Purpose |
|----------|------|---------|
| `room_active` | boolean | Track whether the room is in use |
| `current_source` | string | Track selected input ("laptop", "bluray", "wireless") |
| `projector_status_text` | string | Human-readable status (bound to `device.projector.power` with value map) |
| `volume_level` | number | Track volume for UI feedback |
| `presentation_mode` | string | Current mode ("standard", "video", "teleconference") |

## Device States

Browse all devices and their live state properties. Each property shows:
- The full state key (e.g., `device.projector.power`). Click to copy.
- The current live value
- Driver metadata (type, possible values) when available
- Where the property is referenced (macros, UI bindings, scripts)

Use this view to discover available state keys when building macros or UI bindings.

**A blank value means the device has not reported it.** Every property a driver
declares gets a key as soon as the device is added, so you can bind to it and
reference it before the hardware is even on the bench — but the value stays empty
until the device sends one. A projector that has never been reached shows a blank
lamp-hour count rather than `0`, because zero would be a reading nobody took.

That absence carries through everywhere: a Dashboard tile draws `--`, a monitor
with limits set stays quiet rather than alerting (and an alert already open for
it closes), a panel control draws no value,
and a macro condition on the key makes no decision (it is neither equal nor not
equal to anything). Once the device reports, everything reads normally.

A property that stays blank on a *connected* device means the driver has not
reported it yet — some values only arrive when they change. A Startup trigger
that runs a poll or a read command is the usual fix.

### Is the device there?

Every device has `device.<id>.presence`, one word for its connection state.
Bind a status label, a trigger or a condition to it rather than combining
`connected`, `paused` and the other keys yourself.

| Word | The device is |
|------|---------------|
| `online` | connected |
| `restarting` | coming back from a restart or a wake that one of its commands started. `device.<id>.restart_seconds` is the most seconds it should still take, updated each time OpenAVC tries to reconnect |
| `asleep` | put to sleep by one of its commands (a display's standby, a computer shut down). Its wake command still goes out |
| `paused` | paused by Live Test or a Device Audit. It takes no command until the pause ends, its wake command included |
| `waiting_for_driver` | waiting for its driver to be installed |
| `disabled` | turned off in the project |
| `offline` | out of reach. `offline_reason` and `offline_detail` say why |
| `connecting` | not connected yet, and no reason is published: just added, its first connect in progress, or the moment between a drop and its reason |

A device that is `restarting`, `asleep` or `paused` is away on purpose, so
OpenAVC Cloud raises no offline alert for it. A pause counts for its first
hour: a device still paused after that is alerted on again, and the alert says
who paused it and since when ("paused for Live Test since 14:02"). A display
that went quiet in standby reads `offline` with the reason `no_response`, and a
Power On still reaches it while OpenAVC holds a connection open to it.

## How is a macro running?

Every macro has three keys a control, a trigger or a script can read. In the state picker they are under **Macro**, by the macro's name.

| Key | What it holds |
|-----|---------------|
| `system.macro.<macro_id>.running` | `true` while the macro runs |
| `system.macro.<macro_id>.progress` | How far through its steps it is, from 0 to 100. It reads `100` for a second when the macro finishes, then `0` |
| `system.macro.<macro_id>.step` | The description of the step it is on. Empty when it is not running |

When two runs of one macro overlap, the keys follow the one started last, and `running` stays `true` until both have ended.

## Is this panel connected?

`system.panel_connected` is `false` on a panel that has lost its connection to OpenAVC, and `true` everywhere else. Each panel answers for itself, so use it in a control on the page. In a trigger, a macro or a script it is always `true`.

## Monitor a reading

Some readings tell you whether the room is all right: projector lamp hours, a DSP's temperature, whether the amp is faulted, whether the room is occupied. Tag one with **Monitor** and it appears on the Dashboard with its live value, and on the system's health card in OpenAVC Cloud if this system is paired.

You can tag a reading from either place it already appears:

- **State > Variables**, on the variable you want to watch.
- **State > Device States**, on any property you have selected.
- **Devices**, on any row of a device's Live State list.
- **Devices > Child Entities**, on any reading of a sub-unit: expand its row, or type into the filter box above the list to find the reading directly. This is where the per-channel readings are — a level per output, a fault per zone, signal presence per input — and a row with something watched carries a small mark, so you can find it again without opening every one.

They all write to the same list, so it does not matter which you use.

To stop watching a reading, click **Monitored**. If you set anything on it (what it is shown as, what normal looks like, how long it has to stay wrong), you are asked first, since those settings go with it.

### Setting what normal looks like

Tagging alone is enough. The reading shows up with its value and label, and nothing is claimed about whether it is good or bad.

If you want to be told when it goes wrong, open the monitor and fill in two things:

- **Normal is.** For a number, the range it should stay inside, its limits included. For anything else, the values that mean everything is fine. Anything you tick is normal; anything else is not. A reading matches a value whatever its capitals (a device reporting `ON` is the value `on`), and 1 and 1.0 are one value. When a device has two values that differ only in capitals, such as `Mic` and `mic`, each reading is matched to its own.
- **Tell me if it stays wrong for.** How many minutes it has to be wrong before an alert is raised. Leave it blank to be told straight away.

The delay matters more than it looks. A projector that is off is perfectly normal at 3am and a problem ten minutes into a lecture, and a mute that has been on for four seconds is somebody pressing a button.

An alert stays open while the reading is outside normal and closes once it is back. A reading that goes blank closes it too, as does one that stops being a number when you set a range: the tile no longer calls either one wrong. A reading goes blank when its device is deleted, and for a moment while the device is set up again after you edit it, so an alert can close and open again once the device reports the same reading.

The label, unit, type and range are filled in from what the driver or the variable already declares, so most readings need nothing typed. All of it stays editable: a driver's 0–10000 hour lamp range is the lamp's range, not the point at which you want telling.

### Rounding a number

A number is shown exactly as the device reports it, which is usually what you want and occasionally reads as `0.08000000566244125 A`. That is not a fault: plenty of gear reports a reading at one precision and it reaches the software at another, and every digit of it is genuinely what arrived.

Set **Decimals** on the monitor to say how many places to show, from 0 to 20. It changes what is displayed and nothing else — the Dashboard tile, the health card in the cloud and the sentence in the alert all read it, so all three say the same thing. Leave it blank to show the reading as it arrives.

Rounding never changes the judgement. A reading outside its limits that happens to round to a value inside them is still outside them, and the tile still says so. It applies to numbers only: a word you have given a value, a yes/no reading and text the device reports are all shown as they are.

### Words instead of raw values

A reading with a handful of possible values can carry a word for each one, so the Dashboard tile and the cloud health card read "Occupied" rather than Yes, or "No Signal" rather than `none`. Naming a value does not say anything about whether it is healthy. That is the tick beside it.

### Where the alert goes

A monitor with limits raises an alert through OpenAVC Cloud, using whatever notification routes you have already set up. The limit lives in the project, so it travels with the room and works before the system is ever paired. Fleet-wide rules ("tell me when any system's disk goes above 90%") still belong in the cloud portal's Alert Rules page, which is a different job.

That page lists what each room's project monitors under **Set in the project**, so an alert from a limit you set here can be traced back to it. They are shown there, not edited there: the project owns them, and the next time the project loads it would overwrite anything the portal had changed.

## Is each service running?

Each service that runs beside the project keeps three state keys a panel, a trigger or a script can read: `system.service.<name>.state`, `.reason` and `.since`. The names are:

| Name | Service |
|------|---------|
| `isc` | Inter-System Communication |
| `mdns_announcement` | The announcement panels and the panel app find this server by |
| `cloud_agent` | The connection to OpenAVC Cloud |
| `cloud_certificate` | The trusted certificate OpenAVC Cloud issues |
| `update_checks` | The automatic checks for updates |
| `panel_software` | Panel software updates on appliance hardware |

The state is `running`, `retrying`, `given_up` (it stopped trying until somebody acts), `failed_to_start`, or `off` (switched off, nothing to do on this system, or stopped). While a service is not running, `reason` says why, such as `Cannot reach OpenAVC Cloud.` or `Lobby 2 refused this system's shared auth key. Use the same key on both systems.` A service whose own work ended on an error reads `given_up` with `Stopped on an error. Restart the server to start it again; the server log has the details.` The reason is empty while the service runs, and for a service that is `off` except one thing: Inter-System Communication that the project turns on, on a system that has it switched off in `system.json` (`isc.enabled`), reads `off` with a reason saying so. `since` is when the state last changed. Inter-System Communication reads `retrying` while any peer it dials is unreachable or refuses the key, and its reason names each one.

The Dashboard's **Services** section shows a line for each service that is not `off`, or is `off` with a reason, with its state and reason, and so does the space's page in the cloud portal.

## `$` references

A `$`-prefixed value is a live reference that resolves to the current value when it runs, instead of a fixed value you type in:

- `$var.<name>` reads a project variable (e.g. `$var.target_volume`).
- `$device.<id>.<property>` reads a device's live state (e.g. `$device.dsp_1.output_level`).
- `$system.<property>` reads a system value.

These references work the same way in macro steps, triggers, and UI Builder bindings. Anywhere you can set a command parameter or a value, you can use one. You pick them from the `$` picker (the picker lists every variable and state key with its current value) rather than typing the key by hand, so there is nothing to misspell.

A reference is normally the **whole** value: `$var.target_volume` is a number on its way to a device, and half a number means nothing. The one place references are filled in *inside* a sentence is the message on an [Ask for Help](macros-and-triggers.md#ask-for-help) step, because that one is prose on its way to a person.

## Activity

A live feed of recent state changes across the entire system (up to 500 entries). Each entry shows the timestamp, key, old and new values, and the source of the change (device, macro, script, UI, API). Use the filter buttons to narrow by namespace, or type a specific variable or device key in the search box to filter to just that key.

## See Also

- [Programmer IDE Overview](programmer-overview.md). IDE layout, state concepts, and typical workflow.
- [Macros and Triggers](macros-and-triggers.md). Command sequences and automation conditions.
- [Scripting Guide](scripting-guide.md). Complete Python scripting API.
- [Node-RED](node-red.md). A flow that reads and writes these variables can be the room's logic.
