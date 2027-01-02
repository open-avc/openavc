# Creating Device Drivers for OpenAVC

OpenAVC supports three ways to create device drivers, from easiest to most powerful:

1. **Driver Builder UI.** Visual wizard in the Programmer IDE. No code required.
2. **Driver Definition File (.avcdriver).** Write a YAML file by hand. No code required.
3. **Python Driver.** Full Python class for advanced protocols.

All three methods produce drivers that work identically at runtime. Choose the simplest method that covers your device's protocol.

> **You may not need a driver at all.** If you only have a handful of commands for a single device, add a **Generic** device (TCP, Serial, or HTTP) and define its commands and responses with the tables on the device page. See [No-Code Commands and Responses](devices-and-drivers.md#no-code-commands-and-responses). Create a driver when you want to reuse it across projects, share it with the community, or handle a protocol that needs real logic.

Python drivers can be created and edited directly in the **Code** view of the Programmer IDE with hot-reload support, so you can write, test, and iterate without restarting the server.

| Method | Skill Level | Best For |
|--------|-------------|----------|
| Driver Builder UI | Beginner | Text-based protocols (Extron SIS, Kramer, generic RS-232) |
| .avcdriver File | Intermediate | Text-based protocols, sharing drivers as files |
| Python Driver | Advanced | Binary protocols, complex state, custom auth schemes |

---

## Quick Decision Guide

**Can the device be controlled with text commands over TCP or serial?**
(e.g., sending `"POWR ON\r"` and getting back `"POWR=ON\r"`)

- **Yes:** Use the **Driver Builder UI** or a **.avcdriver definition**.
- **No, it uses HTTP/REST:** Use a **.avcdriver definition** with `transport: http`. HTTP commands use `method`, `path`, and `body` fields instead of raw command strings. See the HTTP section below.
- **No, it uses OSC (Open Sound Control):** Use the **Driver Builder UI** or a **.avcdriver definition** with `transport: osc`. OSC commands use `address` and `args` fields. See the OSC section below.
- **No, it uses a binary protocol:** Use a **Python driver**.
- **No, it uses UDP broadcast:** Use a **Python driver** (see the Wake-on-LAN driver as an example).

---

## Method 1: Driver Builder UI

The Driver Builder is a visual tool inside the Programmer IDE. Open it by clicking **Devices** in the sidebar, then selecting the **Drivers** tab and clicking the **Create** tab.

### How the editor is laid out

The editor has six tabs across the top, each grouping a single concern:

| Tab | What lives here |
|-----|-----------------|
| **General** | Identity (id, name, manufacturer, category, version, author, description), Help & Setup text, Publishing metadata (min platform version, protocols, tags, source URL) |
| **Connection** | Transport (TCP/serial/UDP/OSC/HTTP/Bridge, plus "Also Usable Over" for multi-transport drivers), Bridge Ports (`bridge`), Authentication, Push Notifications (`push`), Connection Watchdog (`liveness`), Connect Sequence (`on_connect`), Frame Parser, Configuration Fields (`config_schema` + computed fields) |
| **Behavior** | State Variables, Child Entity Types (`child_entity_types`, with the instances roster, ID format and per-field cloud priority), Commands, Responses (including per-child routing), Polling, Actions, Device Settings |
| **Discovery** | Discovery fingerprints (mDNS, SSDP, AMX DDP beacon, WS-Discovery type, TCP/UDP probes, Python file) and hints (OUI, hostname, open port, manufacturer alias, SNMP PEN) |
| **Simulation** | Simulator definition (initial state, controls, command handlers, error modes, capacity, connections) |
| **Test** | Live tester — runs commands through the real driver runtime against a device |

The Connection and Behavior tabs use collapsible sub-sections. Each section header shows a count or status hint (`5 commands`, `enabled`, `none`) so you can scan a tab without expanding everything. Sections that are populated open by default; empty optional ones (Authentication, Connect Sequence, Frame Parser, Polling, Device Settings, Configuration Fields) collapse on a fresh driver to keep the surface clean.

Every section header carries a "Learn more" link that opens the matching part of these docs in a new tab.

### Validation

Validation runs on every keystroke. Issues appear as inline rows at the top of the affected tab, and the tab label shows a colored dot: red for errors (block save), amber for warnings (never block a save). An issue with a response rule also appears in that rule's card on the Behavior tab.

What's flagged:

- **Driver ID**: missing, illegal characters, or duplicates of another saved driver.
- **Driver name**: missing.
- **Publish quality** (warnings): missing `description`, `version`, `author`, or `help.overview`.
- **Commands, setting writes and the connection watchdog**: any `{placeholder}` in what they send (a command's send/path/body/headers/query_params/address/args, a setting write's, the `liveness` probe and its args, an `on_connect` OSC message's args) that names nothing they fill from: a command fills from its parameters and the config, a setting write from `{value}` and the config, the probe and the `on_connect` messages from the config alone. Catches typos that would otherwise leave a literal `{level}` on the wire. For a command that declares no parameters this is a warning, since a macro or script can pass the value when it runs the command. In a command or a setting write the push tokens (`{listener_port}`, `{push_callback_url}`, `{push_session}`) count as filled. `{child_id}` does not: only a query sent once per child, or one that follows a reply naming a child, fills it, so a command that acts on a child declares a parameter for it. A query line and a response's `match` are flagged the same way; they fill from the config and `{listener_port}`. An OSC argument whose value its type cannot send (`type: f, value: abc`) is flagged too.
- **Parameter names**: illegal characters surface as an inline error instead of being silently stripped.
- **Responses**: a pattern the platform cannot use (see [the `responses` entry](#responses-entry)); a state variable a rule writes, or a bare `only_when:` key, that the driver does not declare under State Variables; a `mappings:` entry that names no state variable, so what it reads is never stored; and a child's `offline_reason` written as anything but `not_fitted`, `not_responding`, `service_fault` or `""` (see [Saying what is wrong with a sub-unit](#saying-what-is-wrong-with-a-sub-unit)).
- **Polling** (warnings): a poll that takes longer than its interval, and a device that could stop answering with nothing to notice (see [Checking the file against the driver contract](#checking-the-file-against-the-driver-contract)).
- **Parameter labels** (warnings): a command parameter with no label.

### Step-by-step walkthrough

#### 1. Create a new driver

Click **Create New Driver** in the left panel. The editor opens on the **General** tab.

The driver list distinguishes built-in drivers (shipped with the platform — lock icon, "built-in" tag) from user drivers (created or installed). Clicking a built-in offers **Customize a Copy** instead of opening it for in-place editing — built-in files are read-only.

#### 2. General tab: identity, help text, publishing

Fill in identity:

| Field | Example | Notes |
|-------|---------|-------|
| Driver ID | `acme_sw4` | Lowercase letters, digits, underscores. Renamable later, but not to another driver's ID; devices in the current project that use the old ID then need reassigning. |
| Driver Name | `Acme SW4 Switcher` | Shown in the Add Device dialog. |
| Manufacturer | `Acme` | |
| Category | Switcher | Dropdown — pick the closest fit. |
| Version | `1.0.0` | Semver. Bump on every meaningful change. |
| Author | `Your Name` | |
| Description | `Controls the Acme SW4 HDMI switcher over RS-232 or TCP.` | One sentence. Shown in the catalog. |

Below the identity block, the **Help & Setup** section takes these markdown fields:

- **Overview** — what the device is, who uses it.
- **Setup Instructions** — step-by-step the integrator follows to get the device talking (IP setup, pairing, physical buttons).
- **Connection hint** (optional) — a short troubleshooting line shown on the device's offline banner when it can't connect. Use it for a device-specific cause the platform can't infer, such as a remote-access setting (SSH, a control port, an API toggle) the integrator must enable on the device first.

Overview and Setup appear in the Add Device dialog when someone picks this driver; the connection hint appears later, on the device's offline banner.

The **Publishing** section holds catalog metadata (`min_platform_version`, `protocols`, `tags`, `source_url`, default ports, simulated flag). Verified is server-controlled and read-only.

#### 3. Connection tab: how the driver talks to the device

The Transport section is required — pick TCP, serial, UDP, OSC, HTTP, or Bridge (for a device with no address of its own that emits through a bridge's port, such as an IR-controlled device). Transport-specific fields appear:

- **TCP**: default port, message delimiter, TLS.
- **Serial**: default baud rate, parity, data bits, stop bits and flow control (see [Serial config fields](#serial-config-fields)).
- **HTTP**: base URL form, default headers, auth (token / api key), timeout.
- **OSC**: dual UDP socket settings.
- **UDP**: default port.

Every transport but Bridge has **Inter-Command Delay (seconds)**, the shortest gap between commands. Over HTTP, with a delay set, requests go one at a time, each that long after the previous response.

The transport also decides what the Add Device dialog asks for: an IP address and port for TCP, UDP, OSC and HTTP, the serial port for serial, nothing for Bridge. The Builder writes those fields into the driver (`host` and `port` in `config_schema`) and swaps them when the transport changes. A network driver that lacks them gets them when you open it in the Builder; save it to keep them.

Common to text protocols: **Message Delimiter** marks the end of each message. `\r` for most AV gear (Extron, Kramer, PJLink), `\r\n` for some network devices.

When the same command and response strings work byte-identically over more than one medium (network and a serial line, typically), tick the extra media under **Also Usable Over**. The per-device connection then offers a choice of transport, including routing through a serial bridge.

**Bridge Ports** — declare here that this device IS a bridge other devices connect through (a serial-to-Ethernet gateway or IR emitter box). Each port gets an id (e.g. `serial:1`), a kind (serial, IR, or relay), a label for the connection picker, and for serial ports the TCP pass-through port. Declaring ports is enough for the connection picker; the behavior behind a port (pushing serial line settings, emitting IR) needs a Python driver. A device connects through a serial port only when that port names its pass-through port, and through an IR port; a relay port can be declared, but no device connects through one yet.

The other Connection sub-sections are optional:

- **Authentication** — for devices that present a `login:` / `password:` prompt over Telnet or SSH after connect (Lutron HomeWorks QS, some Cisco gear, legacy serial-over-IP gateways). Off by default.
- **Connect Sequence** (`on_connect`): wire strings sent automatically on every connect. Common uses: turning on the device's feedback mode, asking for a full state dump, subscribing to OSC updates. Each step can be sent only while the device reports a state, and can name the state variable its reply reports (**Reports**).
- **Frame Parser** — advanced. Only for binary protocols framed by length prefix or fixed length. Most drivers leave this off and rely on the message delimiter instead.
- **Configuration Fields** (`config_schema`) — per-device settings users fill in on the Add Device dialog (display IDs, instance tags, custom passwords). Become `{placeholders}` in command strings. **Filled In From** picks a state variable the device reports the field's value in (a model, a channel count), so it fills itself in once the device connects (`learned_from`, below). The **Computed Fields** table underneath builds derived values from other config fields via templates (`config_derived`), so one friendly field can drive several address forms.

#### 4. Behavior tab: state, commands, responses, polling, settings

Order matters here. Build them in the order they appear:

**State Variables**: the read-only properties the driver reports. Each entry has a type (string, integer, number, boolean, enum), a required label, optional help text, for an enum the values the device reports (each with an optional label, shown in pickers in place of the value), and for numerics optional min/max/step and a unit (used by the simulator and panel UI to auto-generate sliders, and by the UI Builder to match a bound control to the driver's range). Tick **Control** on the variables an integrator would bind a panel control to; the UI Builder's value picker lists those first. A numeric variable also takes scale, offset and no-reading values, for a device that sends its own numbers (see the `state_variables` entry below). A string variable that holds a color says so under **Color**, with how the device writes one. A numeric variable that is how bright a light is says so there too, as **Brightness**.

| Variable ID | Label | Type | Notes |
|-------------|-------|------|-------|
| `input` | Current Input | Integer | |
| `volume` | Volume | Integer | min 0, max 100 |
| `mute` | Mute | Boolean | |

**Commands** — actions the driver can perform. Each command's shape depends on the transport:

- **TCP / serial / UDP**: a single **Send** field. `{param_name}` placeholders substitute parameter values; `{config_key}` placeholders substitute device config (e.g., `{set_id}`).
- **HTTP**: method, path, body, headers, query params. Every field supports `{placeholders}`.
- **OSC**: address + a typed argument list (`f`/`i`/`s`/`h`/`d`/`T`/`F`/`N`).

Renaming a command's ID carries every place the driver names it: another command's wake command and read-back queries, actions and quick actions, start-up and poll lines, a response's follow-up queries, the routing command, and push registration. Removing a command that any of those still name asks first: the Builder lists each one, and Remove takes them out with the command (a response rule keeps everything but the follow-up query, and another command keeps everything but the field that named it). A command nothing else names is removed at once.

**Parameters** for each command let users fill in what to send. Each parameter has a type, optional required flag, label, help, default, and (numeric) min/max bounds and scale/offset, (enum) allowed values, or (free text) a `pattern` regex the value must match. One that takes a color says how under **Color** (see [`commands` entry](#commands-entry)). Renaming a parameter also renames its `{placeholder}` in that command's send string, path, body, headers, OSC address and arguments, and Sets State rows, and a parameter whose choices come from it, or whose input type follows it, follows it under the new name.

**A parameter's label** is its name on every form that sends the command: the device page, a macro step, a button's action, Quick Actions and a device audit. With no label, the key is shown made readable: `input_id` reads "Input ID", and a last word that is a unit goes in brackets, so `timeout_ms` reads "Timeout (ms)" and `gain_db` "Gain (dB)". Give a parameter a label whenever that still reads poorly: a key like `value`, `src` or `ch` says little on a form. The Driver Builder lists each parameter with no label as a warning on the Behavior tab; a warning never stops the driver from saving or loading.

**What the runtime enforces.** Everything you declare about a parameter is checked before the command reaches the device, however the command was run — a panel button, a macro, a schedule, the REST API, or the AI assistant. A value outside `min`/`max`, of the wrong type, or failing a `pattern` is refused, and the reason names the command and the parameter by their labels: **Route: Output must be at most 8, got 99.** In a YAML driver's `send` line, a value placed inside a longer line must stay on that line: one holding a line break, or a typed `\r` or `\n`, is refused, because what follows it would reach the device as a second command (a value that is meant to carry one declares `trim: false`, under [`commands` entry](#commands-entry)). A device setting's `write` line is held to the same rule. **Required** works the same way — leave a required parameter out and the command is refused with **Route: Output is required.** (the command's label and the parameter's, or the parameter's name made readable when it has no label) rather than sending something incomplete. Tick Required only when the command genuinely cannot run without the value; if you would rather the driver filled in something the user did not give, that is a **Default**, not a requirement. A Default is filled in for every caller (platform 0.38.0): a script, the REST API or the AI assistant that leaves an optional parameter out gets its Default, checked like any other value, so a YAML `send` never goes out with the placeholder still in it. A blank counts as left out, except on free text (below). On a Required parameter a Default only sets where the Programmer's form starts, and leaving the parameter out is still refused. On 0.37.2 and earlier only the Programmer's forms fill a Default in.

**A parameter the command sends is required unless something fills it.** In a YAML driver, a parameter whose `{placeholder}` appears in what the command sends (its `send` line, HTTP path, body, query or headers, OSC address or arguments, read-back query, or `udp:` block) is treated as Required when it has no Default and no config field of the same name fills it, even with `required: false`. The device page asks for it, and a send that leaves it out is refused naming it, the same as a ticked Required. The Driver Builder's Validate warns about each such parameter: tick Required, or give it a Default. A parameter no template names is left as you declared it.

A poll, start-up or follow-up line that names a command sends it with no values, so a command with a Required parameter is refused every time that line goes out, and Validate warns about the line. Give the parameter a Default, or have the line send its own text.

**A blank counts as nothing, except on free text.** An empty box on a required number, port, option, or child parameter is refused exactly like an omitted one: a blank names no quantity and no endpoint, so sending it would only reach the device as an incomplete command. A required **text** parameter is the exception and keeps a blank as a real value, because an empty string is a thing a device can be told: clearing a display name means sending an empty name.

A command name the driver does not declare is refused the same way, with `Command 'query_evrything' not found on device 'switcher_1'`. Worth recognising: that is what a misspelled command in a Quick Action looks like from the device page.

**A command the device's connection cannot carry is not sent, and says so.** A command's own fields decide how it goes out: an `address` makes it an OSC message, a `path` or `method` an HTTP request, anything else its `send` line. A field left empty or null (`path: ""`) decides nothing, so a `send` beside an empty `path` goes out as its line (platform 0.41.0). On a device whose connection is another kind (an HTTP command on a TCP device, or a device whose connection was changed on its page), nothing goes to the device, and whatever ran the command (Send Command, a panel button, a macro, a script, the AI assistant) is told it was not sent: `Reboot was not sent: it is written as an HTTP request, and this device's connection is TCP. Check the command and the device's connection.` A panel shows `Lobby Display couldn't run Reboot. Contact support.`, and a command that restarts the device or puts it to sleep starts neither. A start-up line naming such a command is skipped with a warning in the log, and a poll line reports it as a device error each cycle.

**An error your own code raises is reported as your code's.** When a handler fails at something the platform has no name for — a reply it could not parse, a helper deep inside a protocol — the answer is `switcher_1 couldn't run Query Input. The Device Log on its page has the details.` and the exception itself goes to that Device Log. It does not read as `Device 'switcher_1' not found`: that sentence is reserved for an id nothing in the project holds, so when you do see it, the id is wrong and the cabling is not the place to look.

**Number formatting on the wire.** The runtime coerces each parameter to its declared type before substituting it, so an `integer` parameter always sends a whole number. A value of `26.0` (for example from a slider bound to the command) goes out as `26`, not `26.0`. For a `number` parameter, set **Decimals** to round to a fixed number of places (`decimals: 0` sends a whole number, `decimals: 1` sends one place). For finer control on a single placeholder, a format spec works inline: `{level:03d}` zero-pads (e.g. `007`), `{addr:02X}` hex-formats, and `{gain:.1f}` fixes one decimal place. Specs work even when the value arrives as a whole-number float.

**Escape sequences** in command strings: `\r`, `\n`, `\t`, `\\`, `\xHH` (hex byte, e.g. `\x1B` for ESC).

**Ask before sending** — tick it on a command that erases or resets the device, and write the sentence to ask if the plain question ("Send Factory Reset?") is not enough (the `confirm` field). Whoever sends the command by hand, from the device page, Live Test or a device audit, is asked first; macros, triggers and panel buttons send it without asking.

**Sets State / Reports** — at the bottom of each command card, declare what the command does to device state: **Sets State** rows name the state variables the command changes (to a literal, or to one of the command's `{param}` values), and **Reports** marks the command as a status query answered with the named variable. The auto-generated simulator applies and answers these instead of guessing from the command's name, so Live Test and simulation behave like the real device. On a command with exactly one `child_id` parameter, both can name a state variable of that child type, or one of the properties every child has (`online`, `label`, `offline_reason`, `offline_detail`) — the effect applies to the addressed child.

Example for the switcher above:

| Command ID | Label | Send | Parameters |
|------------|-------|------|------------|
| `set_input` | Set Input | `{input}!\r` | `input` (Integer) |
| `set_volume` | Set Volume | `{level}V\r` | `level` (Integer, min 0, max 100) |
| `mute_on` | Mute On | `1Z\r` | (none) |
| `mute_off` | Mute Off | `0Z\r` | (none) |
| `query_input` | Query Input | `!\r` | (none) |

**Responses** — patterns matched against incoming data. Capture groups update state variables.

| Regex Pattern | Mapping |
|---------------|---------|
| `In(\d+) All` | group 1 → `input` (integer) |
| `POWR=(\d)` | group 1 → `power` (string) with map `{"0": "off", "1": "on"}` |

The **set:** shorthand is also supported (`set: {mute: "$1"}` for capture-group references, `set: {signal: true}` for static literals). The builder preserves whichever form was loaded so byte-equal round-trips stay byte-equal.

A response rule can also switch its kind to **JSON body** for devices that reply with JSON (most HTTP APIs): rows map a JSON field path (`status.power`, dot paths and list indices allowed) to a state variable, with optional type coercion and value map, and **Only when body has key(s)** scopes the rule to bodies carrying a named key — useful when different endpoints reuse a field name. All rows of a JSON rule apply to a matching body, so one reply can populate many variables. Once a JSON rule has read a body the text rules don't see it; a text rule that must read something the JSON rows don't — an error field arriving beside the readings — is marked **Also run after JSON rules** (below its pattern, shown once the driver has a JSON rule).

**Polling**: periodic queries that keep state fresh on devices that don't push updates. List the command names (or raw query strings) to send each cycle. The cadence (seconds) is the **Poll Interval** field, stored as `default_config.poll_interval`. **Pause Polling** polls only while the device reports the state you choose, so nothing is sent to a unit in standby that any command would wake, and each query can carry a state condition of its own (`when_state`, below). A per-child query takes how many children one reply covers (**Children per query**), for a list read a page at a time.

**Actions** — promote commands to one-click buttons at the top of the device view. Each action picks a command (or opens a URL for a `link` action), with optional label, icon, confirmation prompt, availability (online / offline / always), input-field overrides, and visibility conditions. The **Open Web UI button** setting is auto-detect by default — a device with a browser page gets the button on its own — with **Always show** (optionally a URL template like `http://{host}:8080`) and **Never show** as overrides. Drivers using the older flat `quick_actions` list show it here read-only with a one-click conversion into full actions.

**Device Settings**: writable values stored on the device hardware (labels, IDs, lock codes). Pending writes queue while the device is offline and replay on reconnect. **+ Wire value map** sends the device's own word for a value, such as `ON` and `OFF`. Less common than state variables; most drivers don't need this.

**Routing** — for devices that switch something. Says which ports are routed to, which property reports what is routed there, and which command does the routing, so a **Matrix** control can be set up from the device instead of typed in port by port. Every field is a pick from what you have already declared. Leave it off for anything that doesn't switch, and leave it off for an ordinary switcher too — OpenAVC reads the driver and works that out. Turn it on when it wouldn't: a routing command that needs a fixed extra value (one command covering video, audio and USB, told which by a `signal` parameter), a device that routes itself and has no output ports to list, or a property that reads like routing and isn't. See [`routing` section](#routing-section).

#### 5. Discovery tab (optional)

Declarations the discovery engine uses to match found devices to this driver. The Discovery tab has four sections: **Fingerprints**, **Hints**, **Advanced**, and **Help**.

**Fingerprints** identify the driver alone — one match is enough. Each "Add" button appends an editable row. A row added and left with nothing in it is left out when the driver is saved:

- **mDNS service** — the service type the device announces (e.g. `_pjlink._tcp.local.`). Optional TXT-record filter when the service type is generic.
- **SSDP device-type** — the UPnP device-type URN (e.g. `urn:acme-com:device:Switcher:1`). A generic type such as `urn:schemas-upnp-org:device:MediaRenderer:1` is announced by many makers' devices, so give it a `manufacturer` or `model` filter.
- **AMX DDP beacon** — `make` (required) and optional `model_pattern` glob.
- **WS-Discovery type** — a type the device answers a WS-Discovery question for, written as its name without a prefix (`NetworkVideoTransmitter`) and its namespace (`http://www.onvif.org/ver10/network/wsdl`). A new row starts with that pair, the type nearly every IP camera and video encoder answers for. Optional `hardware`, `manufacturer` and `name` filters match the device's own scopes.
- **TCP probe** — connect to a port, optionally send bytes, match the response. Set the port, choose `send_ascii` or `send_hex` (or omit for connect-only banner reads), and pick exactly one of `expect` (substring), `expect_regex`, or `expect_hex` (the reply starts with these bytes). Set `tls: true` for an HTTPS-only device — the probe wraps the connection in TLS (without cert verification) before sending, so you can fingerprint the device's own landing page (e.g. send an HTTP `GET /` and `expect` a string from the returned HTML). Set `telnet: true` (the **Telnet** box) for a Telnet device that sends nothing more until the options it offers are answered: each option is declined, and what the device sends next is matched. Optional `extract_manufacturer` lifts a manufacturer string into the matcher's enrichment path so peer drivers can claim the device via `manufacturer_alias`. Free-form `extract` rules pull other metadata (model, version) out of the response. A scan connects to the port once and reads what it says before any probe runs: a probe that sends nothing is matched against that, and when the port asks for a user name or password, a probe that sends bytes runs only if its `expect` matches the prompt. A probe for a device that asks for a login therefore looks for something the prompt shows, such as a banner line above it.
- **UDP probe** — same shape as TCP probe, but broadcasts on the chosen port.
- **Python file** — sibling `<driver_id>_discovery.py` that implements multi-step handshakes, binary parsers, broadcast-then-per-host TCP follow-ups, or any wire format too dynamic for the declarative blocks. The escape-hatch when the other fingerprint types don't fit. The companion exposes `async def probe(ctx)` and emits evidence via `ctx.emit_broadcast(host, *, response, txt, port, matched_pattern)`, `ctx.emit_active(host, response, *, port, matched_pattern)`, or `ctx.emit_oui(mac, host, *, vendor)`. Pass `port=` and `matched_pattern=` so the scan-results "Why?" reveal can render the full `"UDP probe on port <p> matched <kind:value>"` / `"TCP probe on port <p> returned <excerpt>"` phrasing (binary TCP probes whose response excerpt would be gibberish fall back to `"TCP probe on port <p> matched <kind:value>"`). Bind every socket to `ctx.source_ip`; consult the engine's existing port-scan results via `ctx.hosts_by_open_port` instead of re-iterating subnets (it never lists a port a device in the project is connected to). Open each TCP connection inside `async with ctx.hold_port(host, port):`, so no other identification check opens that port meanwhile. Every `host` you emit for must be an IP within `ctx.target_subnets` — the engine ignores emits for hosts outside the scanned ranges. The platform runs the probe on its own worker thread and enforces a hard timeout (default 10 s, capped at 30 s); use async I/O throughout — a probe that blocks in synchronous calls stalls only itself, but gets cut off at the timeout instead of cancelled cleanly. The file must be in the driver folder before the driver is saved: the Builder names a missing one on the Discovery tab and does not save until it is there. To add it, import the driver as a `.zip` holding the `.avcdriver` and its `_discovery.py`.

Each fingerprint has a per-row **Cross-vendor** toggle. Tick it when the same wire signal is emitted by more than one vendor's devices. When only cross-vendor fingerprints match a device, a vendor-specific driver that its hints name is offered beside yours, ahead of it or after it (**Cross-vendor demotion**, below).

**Hints** narrow candidates without identifying alone — combine to surface the device as *possible* with a candidate list:

- **OUI** — MAC vendor block (e.g. `00:0e:dd`). A maker whose only IEEE assignment is a medium or small block writes that block's 7 or 9 hex digits (e.g. `18:66:96:1`), because the three octets around it belong to other companies too.
- **Hostname pattern** — regex against the device's reverse-DNS, NetBIOS or mDNS host name (an mDNS name is matched without `.local`).
- **Open port** — vendor-specific TCP port the device leaves open. Generic web/SSH ports (22, 80, 443, 8000, 8080, 8443, 8888) are rejected — they would match every web/SSH device.
- **Manufacturer alias** — case-insensitive exact match against any manufacturer string the scan captured (probe response, AMX DDP `make`, etc.).
- **SNMP enterprise number** — the device's IANA Private Enterprise Number.

**Advanced** holds help text on the cross-vendor toggle and the convention for manual-only devices (leave Fingerprints and Hints empty — the driver is still installable manually from the Add Device dialog).

**Help** shows a one-screen example of a typical fingerprint + hint declaration and a link to the full schema reference (later in this guide).

Skip the Discovery tab entirely if the device has no network announcement and no useful hints — the driver is still installable manually.

#### 6. Simulation tab (optional)

Adds simulator support so the driver can be exercised without real hardware. Most drivers can rely on auto-generated simulation; the editor here lets you customize initial state, push behavior, command handlers, error modes, the device's **Capacity**, what it does with a second **Connection** (TCP devices), and (for richer simulators) state machines and controls. See [Writing Simulators](https://docs.openavc.com/writing-simulators/) for the full guide.

#### 7. Test tab: run it against a device

The test panel runs commands through the real `ConfigurableDriver` runtime — auth handshake and connect sequence run first, parameter substitution and response patterns work the same as production. Anything that works here will work when the driver is wired into a project device.

For each test:

- **Host / Port** — for TCP, HTTP, UDP, and OSC drivers. Defaults to the driver's `default_config.port`. An HTTP driver with no port starts at 443 when its `ssl` setting is on, otherwise 80. Override per test.
- **Serial Port** — for serial drivers. Accepts a device path like `COM3` on Windows or `/dev/ttyUSB0` on Linux. To test without the device, save the driver, add a device that uses it, then start simulation (see "Without hardware" below).
- **Driver Config** — fields declared in `config_schema` (credentials, instance tags) appear here so you can fill them in without saving them to defaults.
- **Command** — pick a defined command from the dropdown. The form below shows its parameters with typed inputs, and a live wire-format preview shows exactly what the driver would put on the wire. The preview is built by the same runtime that does the sending, so it accounts for everything the send does: parameter formats like `{level:02X}`, the driver's command prefix and suffix, escape sequences such as `\x02` (shown as bytes in the hex line beneath), and any `send_frame` packet header. OSC commands preview as the address and typed arguments from the encoded packet; HTTP commands preview as the request line, every header the device gets (the driver's default headers, the body's content type and the sign-in header, with the token or key shown as `***`), and the body. Building the preview contacts no device and sends nothing. A required parameter you haven't filled in yet reads **Select…** rather than showing you one of its values, so the form never looks answered when it isn't — the preview underneath names the parameter that is still missing.
- **Raw probe** — also available in the dropdown. Sends arbitrary bytes without auth or on_connect. Useful for one-off "what does this device say" checks. It leaves through the network adapter chosen under Settings > Network > **Reach devices through**, as the driver's own connection does. A serial port opens at the driver's own baud rate, data bits, parity, stop bits and flow control, and a setting the port can't use is refused with a message naming it. A TCP driver whose `ssl` setting is on is probed over TLS, and the **Verify TLS certificate** box starts from the driver's `verify_ssl`. The command and delimiter take the same escapes as a command's `send` (`\r`, `\n`, `\t`, `\\`, `\xHH`) and go out as the same bytes the driver would send; any other backslash is sent as typed. A command or delimiter with an incomplete backslash escape (a `\x` without two hex digits after it) is refused before anything is sent.

Each result shows what the device was sent, every received chunk (with `\r` and `\n` made visible), and any state variable changes the responses produced. The sent line is read from the connection, so it holds the values after `map`, `scale` and defaults, and the command prefix and suffix. An HTTP request shows its method, path and body, an OSC message its address and arguments, and a `udp:` command the address it went to and its payload. A line that is not text is shown in hex, a password or key as `***`, and a command that was refused shows no sent line.

**Undeclared state is reported here, not quietly written.** If a response rule writes a state variable the driver doesn't declare under **State Variables**, the result row says so instead of listing it under state changes as though it worked. That write does land at runtime, and what it produces is a live value nothing knows the type of and no binding picker offers — visible on the device page, impossible to build a panel against. The message names the variable, so the fix is either to declare it or to correct the rule that writes it. It appears separately from a send or connect error because it isn't a problem with the device: the exchange worked, and the declaration is what's wrong. A response rule that fails while reading the reply is reported the same way, by its `match:`, `address:` or what it sets, with the error, and fails the test. The check applies only to the driver being tested — devices running in your project are unaffected while the panel is open.

**A channel or zone ID that cannot be read is reported.** When a `child_set` or `child_list` rule matches a reply but cannot read which channel or zone it means (the ID is not the kind the type's `id_format` takes, or a page does not say where it starts), the result row says so in the words a [Device Audit](device-audit.md) report uses, and the test does not pass: `A reply's status could not be matched to a channel or zone: output: the reply does not say which output its list starts at ("0x11").`

**A reply value the driver cannot use is reported.** When a value in a reply does not convert to its state variable's declared type (`abc` for an `integer`, `maybe` for a `boolean`), or a value written is not of its declared type (a word that is not one of an `enum`'s values), the result row says so in a Device Audit's words and the test does not pass: `A reply's value could not be converted to the type the driver says it is: "abc" (declared integer).` and `A status value is not the type the driver says it is: volume (declared integer, got str).` At runtime the value is still stored as it came, so it also shows under state changes, except on a `boolean`, which is left empty.

**A channel or zone beyond the test's roster is listed.** When a reply names a channel or zone the test has not set up (output 9 from a switcher whose roster defaults to 4 outputs), a grey line under the result says so: `Status for a channel or zone that is not set up on this device: channel 9.` The test still passes, since a device answers for every channel it has, and the line tells you why that reply changed nothing.

**Production-device conflict warning.** When you type a host and port, or a serial port, that's already used by a device in your project, the panel surfaces a warning above the Send button identifying the device. Many AV devices (Sony BVM, Christie projectors, Crestron 3-Series console) accept only one TCP control session at a time, so testing would kick the live device offline. You can:

- **Pause device**: cleanly disconnect the production driver and suppress auto-reconnect for the duration of the test. The panel offers a **Resume** button to bring it back online. Closing the test tab automatically resumes any devices the panel paused, and as a safety net the server resumes a paused device on its own if the test session disappears without cleaning up (browser crash, lost connection). A paused device's page reads "Paused for Live Test in the Driver Builder. It reconnects when you leave the Test tab.", with a **Resume** button, and its status dot's tooltip reads "Paused for Live Test". Saving the driver mid-test, or saving the project from another tab, reloads the device without bringing it back online, so an edit-and-retest loop can't drop the production device onto the port you're testing. That includes a save with a mistake that stops the driver loading: the device is still paused after the save that fixes it.
- **Connect anyway** — proceed without pausing. Use this when you know the device is already gone (e.g. it's been physically disconnected), or when the device tolerates multiple sessions.

While the space is simulated, each device connects to the simulator on this computer, so testing its real address or serial port gives no warning. Stopping simulation during a test puts each device back on its equipment. A paused device stays paused when simulation starts or stops.

The check covers TCP and serial ports; UDP, HTTP, and OSC don't have the single-session problem.

**Rate limit.** The Send button is throttled to one call per 2 seconds. When you press it too fast, a brief countdown appears on the button ("Rate limited (1.4s)") and the result row is tagged **Throttled** so you can tell it apart from a device protocol failure.

#### Live YAML preview

Click the **YAML** button in the editor header to open a side pane showing the serialized driver in real time. Read-only — it's exactly what gets saved as the `.avcdriver` file. Useful for double-checking that the form output matches what you'd write by hand.

#### Save, duplicate, export

- **Save** — writes to `driver_repo/`. Available in the Add Device dialog immediately.
- **Duplicate** (copy icon in the driver list) — clones the driver with a unique ID and `(Copy)` appended to the name. Replaces the export/reimport ritual for branching a driver. The verified flag is cleared on the copy since it hasn't been validated.
- **Export .avcdriver** — downloads the driver file to share with others or commit to a git repo.

#### When someone else changes the driver you have open

Another Programmer, a second browser tab, or the AI assistant can save the same driver while you have it open. If you haven't changed anything yet, the editor opens their copy as soon as they save it. If you have unsaved edits, your next **Save** stops with "This driver was changed by another session since you opened it." and three choices:

- **Reload Theirs** opens the copy they saved. Your unsaved edits are discarded.
- **Save Mine Over It** saves your edits. Their change is replaced.
- **Keep Editing** closes the message and leaves your edits in the editor. The next Save asks again.

The Code view's **Save** and **Save & Reload Driver** stop the same way for a Python driver, with the same three choices. The Code view does not open the other copy by itself: choose Reload Theirs to see it.

### Importing and Exporting Drivers

#### Exporting a driver to share it

You can export any driver as an `.avcdriver` file:

- **From the list**: Click the download icon next to a driver in the left panel.
- **From the editor**: Click the **Export** button in the editor header (next to Save).

This downloads an `.avcdriver` file you can share with other OpenAVC users, commit to a git repo, or back up.

An installed driver of either kind can also be exported from its page under **Installed**. A Python driver is a `.zip` with its simulator and discovery files.

If the driver has [collections](collections.md#collections-in-a-driver), you are asked whether they go with it. Choose **With its collections** for a `.zip` with the driver and its collections, or **Driver only** for a system on OpenAVC 0.43.0 or older, which cannot open one that has collections.

#### Importing a driver someone shared with you

Click **Import from File** in the left panel. You have two options:

- **Choose a file**: Click "Choose a .avcdriver or .zip file" to pick a driver definition file, or the `.zip` of an exported driver of either kind.
- **Paste JSON/YAML**: Paste the definition text directly into the text area and click Import.

The driver is validated, saved to `driver_repo/`, and immediately available for use.

If the file has the same ID as an installed driver, choose **Update Driver** to
replace that definition. The dialog lists the devices in the current project
that will reconnect. Their IDs and connection settings stay the same. This is
also how to apply edits made to an exported YAML file.

Choose **Import a Copy** to keep both definitions under separate IDs, or
**Cancel** to leave the installed driver unchanged. Built-in drivers can only
be imported as copies. If validation fails, the imported definition opens as a
draft to correct; the saved driver and its devices keep running until a valid
update is saved.

A new driver's ID can use only lowercase letters, digits and underscores. When
the file's ID has anything else (`Acme.Widget-2`), the import opens as an
unsaved draft with a cleaned ID filled in (`acme_widget_2`) and a line saying
so: check it, then save. A copy is named the same way (`acme_widget_2_copy`).

#### What about Python drivers?

Python drivers (`.py` files) can also be imported through the UI or installed from the community repository. They are saved to `driver_repo/` and loaded automatically at startup.

#### Ready-made controls for your driver

You can put [collections](collections.md) in a driver, so whoever installs it has controls or an example page to start from. Build them on a page with a device on your driver and save them, then open the driver under **Installed** and choose **Add a collection to this driver**. They are kept in a file named for the driver's own, `acme_widget_collections.json` beside `acme_widget.avcdriver`, and exporting and importing the driver takes it along. `python -m openavc.drivers.check` on the driver file checks the collections too, and names each command or status in them that the driver does not have.

A set of controls is one job, such as picking a source. It goes on somebody else's page, so leave its theme alone. A whole page is an example of what the driver can do: a few of the controls people use most, each job in a group of its own, so it can be copied to another page in one piece. It is offered, with its picture, to whoever adds a device on your driver.

One example page that shows the major parts of the driver is usually enough. If the device has so many major features that one page would be crowded, make two or three, each for a different part of what it does, and name each for that part: "Acme Widget Video Wall Example". They are offered side by side, and the person adding the device picks the ones they want.

Name the page after the device and end the name with "Example": "Acme Widget Example". If the rest of the name is the driver's, the page takes the name of the device it is added for ("Lobby Widget Example"), and so does a title on it that says "Acme Widget". It can have [a theme of its own](ui-builder.md#a-theme-for-one-page) in the manufacturer's colors.

Use plain, numbered names for what each installation names for itself: "Source 1", "Display 1", "Layout 1". A made-up name like "Lobby" or "Apple TV" is one more thing for the programmer to change. Where the device reports the real names, give each control a [live name](ui-builder.md#live-name): the button still says "Source 1" in your collection, and shows the device's own name for that source wherever it is added. Do the same for a title that stands over the controls for one display, and press **Use live names** on a dropdown.

#### Ready-made controls from a terminal

If you write drivers in a text editor, you can make the collections there too, for a YAML or a Python driver. Start a project for them:

```bash
python -m openavc.core.collection.driver_make start acme_sw4.avcdriver work/room.avc
```

The project has one device on your driver, with the driver's ID as its own, and an empty page. If the driver has collections, each one is open in the project, and the command prints the one that saves them again.

Give each collection a page in the project's `ui.pages`. This one is for the [Acme SW4](#full-example-text-protocol-switcher) below:

```json
{
  "id": "sources",
  "name": "Sources and volume",
  "elements": [
    {
      "id": "input_1", "type": "button", "label": "Input 1",
      "bindings": {
        "do": {"press": [{"action": "device.command", "device": "acme_sw4", "command": "set_input", "params": {"input": 1}}]},
        "show": {"look": {
          "key": "device.acme_sw4.input", "condition": {"equals": 1},
          "style_active": {"bg_color": "var(--panel-accent)", "text_color": "var(--panel-bg)"}, "style_inactive": {}
        }}
      }
    },
    {
      "id": "mute", "type": "button", "label": "Mute",
      "bindings": {"do": {"press": [{
        "action": "device.command", "device": "acme_sw4", "command": "mute_on",
        "mode": "toggle", "toggle_key": "device.acme_sw4.mute", "toggle_value": true,
        "off_action": {"action": "device.command", "device": "acme_sw4", "command": "mute_off"}
      }]}}
    },
    {
      "id": "volume", "type": "slider", "label": "Volume", "min": 0, "max": 100,
      "bindings": {
        "do": {"change": [{"action": "device.command", "device": "acme_sw4", "command": "set_volume", "params": {"level": "$value"}}]},
        "show": {"value": {"key": "device.acme_sw4.volume"}}
      }
    }
  ],
  "layouts": [
    {"id": "landscape", "orientation": "landscape", "primary": true, "placements": {
      "input_1": {"x": 5, "y": 5, "w": 16, "h": 14},
      "mute": {"x": 23, "y": 5, "w": 16, "h": 14},
      "volume": {"x": 5, "y": 22, "w": 34, "h": 16}
    }},
    {"id": "portrait", "orientation": "portrait", "placements": {
      "input_1": {"x": 5, "y": 5, "w": 40, "h": 9},
      "mute": {"x": 50, "y": 5, "w": 40, "h": 9},
      "volume": {"x": 5, "y": 17, "w": 85, "h": 11}
    }}
  ]
}
```

Then put it in the driver, with the page's ID, a name and a description:

```bash
python -m openavc.core.collection.driver_make save acme_sw4.avcdriver work/room.avc \
    --controls sources "Sources and volume" "An input, mute and volume."
```

- **`--controls`** saves the controls of a page, to go on any page. **`--page`** saves the page itself, with the dialogs it opens. Whoever adds it is not asked about child entities: the ones it was made with stand for those their device has. **`--macro`** and **`--script`** save one of those. Repeat them to save several at once.
- Saving one under a name the driver already has replaces it.
- Whatever would not work with the driver is an error, and nothing is saved. A line that starts with "note" is something to look at: a status the driver does not declare, a control too small to touch, controls that overlap.

What to know when you write one:

- **Placements** are percentages of the page, once for each way round.
- **A button that turns something on and off** is a `toggle`, which lights up on its own. A button for one of several choices, like Input 1 here, lights up through `show.look`.
- **Colors** are codes like `#4CAF50`, or the theme's own as `var(--panel-accent)`.
- **A whole page's own theme** is a theme file, as the Theme Studio exports it, in a `themes` folder beside the project: `work/themes/acme.json`, with `"theme_id": "acme"` on the page. Give a dialog the page opens the same `theme_id`.
- **For a device with [child entities](devices-and-drivers.md#child-entities)**, make the controls for one of them, the first the device has. Whoever adds the collection picks which one theirs are for. On a whole page, use the first few, numbered in the order of their IDs: "Source 1" is the lowest. On each system the page takes the ones that device has, in the same order, so it also works where the IDs are hardware addresses.
- **For a matrix of all of them**, give the project's device a few as examples, `"child_entities": {"output": {"1": {"label": "Output 1"}, "2": {"label": "Output 2"}}}`, and list those, each with a `label_key` and no `label`. Added to a project, the matrix lists every one that device has.
- **For any other control**, make one in the UI Builder and look at how it is written in the project file.

Last, install the driver on a test system, add the collection to a page, and press each control with the device or its simulator connected.

### Community Driver Repository

The **Browse Community** tab in the Driver Builder view connects to the [OpenAVC Community Driver Library](https://github.com/open-avc/openavc-drivers) on GitHub. From there you can:

- Search for drivers by manufacturer, model, or device type
- Browse community-contributed drivers (both YAML and Python)
- Filter by category (Projector, Display, Switcher, Audio, Camera, etc.)
- Install with one click
- Update an installed driver when a newer version is published ([Updating Drivers](devices-and-drivers.md#updating-drivers))

Installed drivers are saved to `driver_repo/` and immediately available in the "Add Device" dialog.

---

## Method 2: Driver Definition File (.avcdriver)

A driver definition is a YAML file with the `.avcdriver` extension. It's what the Driver Builder UI creates under the hood. Writing one by hand is useful for sharing drivers, version-controlling them, or when you want to work in a text editor.

YAML was chosen over JSON because it supports comments (essential for documenting protocol details from manufacturer manuals) and doesn't require double-escaping regex patterns.

### Where to put .avcdriver files

| Directory | Purpose |
|-----------|---------|
| `openavc/drivers/definitions/` | Built-in drivers (shipped with OpenAVC) |
| `driver_repo/` | Community and user drivers |

Both directories are scanned at startup. Files are loaded, validated, and registered automatically.

You can also import an `.avcdriver` file through the Driver Builder UI (click **Import from File**), which copies it into `driver_repo/` for you.

### Full Example: Text-Protocol Switcher

```yaml
# Acme SW4 Switcher Driver
# Reference: Acme SW4 control protocol guide, section 3
# Protocol: text-based over TCP (port 23) or RS-232 (9600 8N1)

id: acme_sw4
name: Acme SW4 Switcher
manufacturer: Acme
category: switcher
version: 1.0.0
author: OpenAVC Community
description: Controls the Acme SW4 HDMI switcher over TCP or serial.
transport: tcp
delimiter: "\r\n"

help:
  overview: >
    Controls the Acme SW4 HDMI switcher. Supports input routing,
    volume control, and mute.
  # Use `|` (literal), not `>` (folded), for numbered steps. Folded style
  # joins the lines, so the Add Device dialog shows "1. … 2. …" as one
  # run-on paragraph.
  setup: |
    1. Connect the switcher to the network or via RS-232 (9600 8N1).
    2. For TCP, use port 23 (the switcher's default control port).

default_config:
  host: ""
  port: 23
  poll_interval: 15

config_schema:
  host:
    type: string
    required: true
    label: IP Address
  port:
    type: integer
    default: 23
    label: Port
  poll_interval:
    type: integer
    default: 15
    min: 0
    label: Poll Interval (sec)

state_variables:
  input:
    type: integer
    label: Current Input
  volume:
    type: integer
    label: Volume
  mute:
    type: boolean
    label: Mute

commands:
  set_input:
    label: Set Input
    send: "{input}!\r\n"             # e.g., "3!\r\n" to select input 3
    help: Route a specific input to all outputs.
    params:
      input: { type: integer, required: true, label: Input, help: "Input number (1-based)" }

  set_volume:
    label: Set Volume
    send: "{level}V\r\n"             # e.g., "45V\r\n" to set volume to 45
    help: Set the audio volume level.
    params:
      level: { type: integer, required: true, label: Volume, help: "Volume level 0-100" }

  mute_on:
    label: Mute On
    send: "1Z\r\n"
    help: Mute the audio output.
    params: {}

  mute_off:
    label: Mute Off
    send: "0Z\r\n"
    help: Unmute the audio output.
    params: {}

  query_input:
    label: Query Input
    send: "!\r\n"                    # Response: "In3 All"
    params: {}

  query_volume:
    label: Query Volume
    send: "V\r\n"                    # Response: "Vol45"
    params: {}

responses:
  # "In3 All" -> input = 3
  - match: 'In(\d+) All'
    set: { input: "$1" }

  # "Vol45" -> volume = 45
  - match: 'Vol(\d+)'
    set: { volume: "$1" }

  # "Amt1" -> mute = true, "Amt0" -> mute = false
  - match: 'Amt(\d+)'
    set: { mute: "$1" }

polling:
  # Cadence comes from default_config.poll_interval (15s above), not here.
  queries:
    - "!\r\n"                        # Query current input
    - "V\r\n"                        # Query current volume
```

For **TCP and serial** drivers, each query is the raw protocol string to send (including its line terminator), as above. A query may instead be the **name of a declared command** — on any transport it then runs as that command, so its response is matched and any `command_prefix` / `command_suffix` framing is applied (name a framed command here rather than re-typing its wire string). On **HTTP** a query that isn't a command name is treated as a path. The same applies to `on_connect`.

Notice how much cleaner this is compared to JSON: comments explain the protocol, regex patterns don't need double-escaping, and the structure is easy to scan.

### Definition Reference

A JSON Schema for the `.avcdriver` format is published with the community driver library:

```
https://raw.githubusercontent.com/open-avc/openavc-drivers/main/avcdriver.schema.json
```

Add this line to the top of any `.avcdriver` file and editors with YAML Language Server support (VS Code, Neovim, JetBrains, and others) will validate it live and autocomplete field names as you type:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/open-avc/openavc-drivers/main/avcdriver.schema.json
```

Field names have to be spelled exactly. Write `state_varibles` and the driver
would otherwise load with no state variables at all and no complaint, so the
device connects and simply has nothing to show. A key the format doesn't
recognize is therefore an error everywhere a driver is written or brought in:
the Driver Builder, saving, importing a file, and community catalog review.
Editors with the schema line above flag it as you type, usually suggesting the
spelling you meant.

Drivers already installed are treated more gently. One carrying an
unrecognized key still loads and still runs, with a warning in the log naming
the key. A driver written for a newer version of OpenAVC can mention a field
this one hasn't learned yet, and taking its devices offline over that would be
worse than ignoring it.

The tables below document each field in detail.

#### Top-level fields

| Field | Required | Description |
|-------|----------|-------------|
| `id` | Yes | Unique driver identifier: lowercase letters, digits and underscores only (`a-z`, `0-9`, `_`). The file is saved as the ID plus `.avcdriver`. |
| `name` | Yes | Human-readable display name. |
| `transport` | Yes | `"tcp"`, `"serial"`, `"http"`, `"udp"`, `"osc"`, or `"bridge"` (an IR device that emits through a bridge; see IR devices below). |
| `manufacturer` | No | Manufacturer name. Default: `"Generic"`. |
| `category` | No | One of: `projector`, `display`, `switcher`, `audio`, `camera`, `video`, `streaming`, `lighting`, `power`, `utility`. |
| `version` | No | Semantic version. Default: `"1.0.0"`. |
| `author` | No | Who wrote this driver. |
| `description` | No | Brief description. |
| `help` | No | Help text object: `{overview: "...", setup: "...", connection: "..."}`. `overview` and `setup` are shown in the Add Device dialog, and all three are available to the AI assistant. `overview` and `setup` are required when the block is present; `connection` is optional and is shown on the device's page when it is offline. Put what the installer must do on the device before OpenAVC can reach it in `setup`. |
| `delimiter` | No | Message delimiter. Default: `"\\r"`. Use `"\\r\\n"` for CRLF. Write a byte above 7F in single quotes (`'\xFE'`): in double quotes it is sent as two bytes. |
| `command_prefix` | No | A constant string prepended to every command's `send` string. Set it once for a protocol whose commands all share a fixed lead-in (a "packet header") instead of repeating it on each command. Byte-stream transports only (TCP/serial/UDP). |
| `command_suffix` | No | A constant string appended to every command's `send` string (its terminator). Set it once so you don't type `\r` on every command. Byte-stream transports only. Supports the same escape sequences as `send`. |
| `default_config` | No | Default values for config fields. A [connection setting no device can connect with](#connection-settings-that-are-refused) is refused. |
| `config_schema` | No | Describes config fields shown in "Add Device" dialog. |
| `device_settings` | No | Configurable settings that live on the device. See below. |
| `state_variables` | No | State properties this driver exposes. |
| `child_entity_types` | No | Sub-units this device manages (encoders, decoders, zones, presets). See below. |
| `commands` | No | Commands this driver can send. |
| `actions` | No | Commands promoted to one-click buttons at the top of the device view (icon, confirm, visibility). See below. |
| `quick_actions` | No | Legacy flat-list form of `actions`. Still accepted; write `actions` in new drivers. |
| `responses` | No | Regex patterns for parsing device replies. |
| `auth` | No | Login handshake performed between TCP connect and `on_connect`. See `auth` section below. |
| `on_connect` | No | List of raw commands sent immediately after connecting. Use for enabling verbose/feedback mode or requesting initial state. |
| `polling` | No | Periodic status query configuration. |
| `liveness` | No | Connection watchdog — send a probe on an interval, reconnect after consecutive misses. See `liveness` section below. |
| `push` | No | Device-initiated push notifications — a multicast group the device sends frames to, an SSE event stream on its HTTP API, a TCP port the device dials back to, or an HTTP listener the device posts webhooks to. Everything feeds the same `responses` rules. See `push` section below. |
| `frame_parser` | No | Advanced: custom receive framing (see below). |
| `send_frame` | No | Advanced: send-side packet framing — wraps every command in a binary header with a computed data length. The send twin of `frame_parser` (see below). Byte-stream transports only. |
| `protocols` | No | Protocol names this driver speaks (e.g., `["pjlink"]`, `["extron_sis"]`). Helps discovery match devices to drivers. |
| `discovery` | No | Discovery declarations — fingerprints and hints. See Discovery below. |
| `inline_protocol` | No | Built-in generic devices only. Turns on the no-code Commands & Responses editor on the device page, where the commands, responses and state variables live in that device's own config and merge into the driver at runtime. A driver you write ships its protocol in the driver file, so leave this off. |

#### `config_schema` entry

```json
"host": {
  "type": "string",
  "required": true,
  "label": "IP Address",
  "default": "",
  "description": "Help text shown below the field"
}
```

A field named `mac_address` (a plain string, not `secret`) is filled in from Discovery: a device added from a scan gets the MAC address the scan read, the way `host` gets the address. Use that name for the MAC a Wake-on-LAN power-on needs.

Types: `string`, `text`, `integer`, `number`, `float`, `boolean`, `enum`, `table`. A field typed `password` in an existing driver is read as a `string` field marked `secret: true`; write `secret: true` in a new one. For `enum`, add a `"values"` array; for `table`, add a `"columns"` map (see below). Each `values` entry is a plain value or a `{value, label}` pair: the Add Device dropdown shows the label, and the value is what is saved and what `{placeholders}` send. In the Driver Builder, **Allowed Values** takes one row per choice, with the label optional.

List each value once, in every `values` list a driver declares (a config field's, a state variable's, a parameter's, a device setting's). Two entries are one value when they are the same kind of value and the same value: `1` and `1.0` are one number, `true` is never `1` and never the text `"true"`, and text is compared exactly, case and spaces included. A `{value, label}` entry is its value. A list that names one value twice is refused when the driver is saved or checked, naming both positions, and named on its Installed entry if it is already installed.

Quote a word YAML reads as true or false wherever the field holds text or a choice: each `values` entry, the `default` of a text or `enum` field, and a fixed value a response's `set:` or a command's `sets:` writes into a text or `enum` state variable. YAML reads a bare `on`, `off`, `yes`, `no`, `true` or `false` as true or false, and that goes out as `True`: `values: [on, off]` sends `POWER True`, while `values: ["on", "off"]` sends `POWER on`. A driver that leaves one unquoted is refused when it is saved or checked, and named on its Installed entry if it is already installed. A file imported into the Driver Builder is read the same way, so a bare `on` shows there as `true`: type the device's word in its place.

Spaces typed before or after a value are removed when it is saved, and again when the device connects, so an IP address pasted as `" 192.168.1.50"` dials `192.168.1.50`. That applies to every `string`, `integer`, `number` and `float` field and to the connection fields (`host`, `port`, `username`, `base_url` and the rest), never to a `secret: true` field, a `password`, a multi-line `text` field, a `table`, or a field with `values` to pick from. Mark a field `secret: true` or make it `text` when a space at either end is part of the value.

`required: true` marks a field the driver cannot work without. Add Device and
Edit Device refuse to save it blank and name it ("Model is required."), and a
device edit through the REST API or the AI assistant is refused the same way.
A field with a value in `default_config` is never blank, so mark `required` on
a field only the integrator can answer: an IP address, a password, a model the
device cannot report. A field counts only where it applies: `host` is asked of
a device connected over the network, `port` of one connected over the network
or a direct serial line, and neither of a device reached through a bridge. A
`table` field is set up on the device page and is not checked. A project that
already holds a device with the field blank still opens and saves; that device
is asked for the field the next time it is opened in Edit Device, and its other
edits (a table row, an IR code) still save. A required `host` is also
checked when the device connects, for every driver: a network device with no
address is not dialed, its card reads "No address is set for this device.",
and it is not retried until the address is set. Leave `host` unmarked when a
blank address means something to your driver (a multicast or broadcast
default).

`advanced: true` collapses a field behind an **Advanced** group in the Add Device
and Edit Device dialogs. Nothing changes about how the value is stored or read;
it is purely where the field sits on screen. Use it for a setting that already
has a working default and only gets touched when something needs tuning (a poll
interval, an inter-command delay), or for one whose answer is not knowable at
the moment the device is added, such as the port of a stream that gets turned on
later. Do not mark a field the driver cannot work without.

An older platform that predates this flag ignores it and draws the field
normally, so it needs no `min_platform_version`.

`learned_from: <state variable>` makes a field **fill itself in from the
device**. Use it for a value the device reports about itself that an
integrator also has to pick before the equipment exists: a model, a channel or
bay count, a MAC address for Wake-on-LAN. The integrator picks it when building
or simulating a project; once the device is connected to the real equipment,
the value it reports in that state variable is saved into the field. A wrong
pick is corrected the first time the device is reached, and the value is still
there after a restart, when the device may be off.

```yaml
config_schema:
  channel_count:
    type: enum
    label: Channels
    learned_from: channel_count_reported   # a declared state variable
    values: [2, 4, 8]
```

- It is saved when the device connects, and again whenever that state
  variable changes while it is connected. A value the device reports while it
  is still connecting is picked up when it connects.
- **Nothing is saved while the device is simulated.** The simulator reports
  what it was told, so a simulated device never changes the project. When
  simulation stops, what the equipment reports on its first connection is
  saved; a value still as the simulator left it is not, until the equipment
  reports a different one.
- Only a value the field accepts is saved: a listed `enum` value (a reported
  `4` matches a listed `"4"` or `4`, and the listed one is stored), a number
  within `min` and `max` (in the Driver Builder, Min and Max under Filled In
  From), a non-empty string, a boolean. Anything else is left alone and noted
  once in the device log.
- The device keeps running; nothing reconnects. The device page shows the new
  value, and the device form marks the field **From the device** beside its
  label. Write the field's `description` for what the setting is: the form
  adds no sentence of its own.
- A field a child roster is built from (`instances` `count_from` or
  `ids_from`) rebuilds that roster as soon as it is saved, the way **Refresh
  from Device** does. A count roster that already follows the device through
  `count_from_state` needs nothing more.
- From OpenAVC 0.41.0, a field a reply's `match` or OSC
  `address` names, or a `config_derived` template reads, takes effect as soon
  as it is saved too: the next reply is read with the new value, and the
  derived values are worked out again. Before that, replies were read with
  the value the device was added with until it was added again.
- Your driver keeps reading the state variable first while it is connected.
  The field is what it has when the device has not reported yet: before the
  first connection, and in simulation.
- Not on a `secret` field, a `table`, or a field saved with the device's
  connection (`host`, `port`, `username`, `password`, `base_url`, `ssl`, the
  serial line settings, `bridge`, `bridge_port`, `usb_serial`): the driver is
  refused.
- Takes effect on platform 0.37.0 and does not raise `min_platform_version`:
  an older platform ignores `learned_from`, and the field keeps the value the
  integrator picked.

A Python driver declares it the same way in `DRIVER_INFO["config_schema"]` and
needs no code: it only has to publish the state variable.

`text` renders as a multi-line monospace textarea in the Add Device dialog. Use it for config that doesn't fit in a single line — zone definitions for room combiners, channel-name maps, custom command translation tables, anything the integrator pastes from manufacturer software. The raw string is preserved on save (no JSON parsing or number coercion); your driver parses it at `__init__` time. With `secret: true` the box hides what is pasted into it and keeps its line breaks: use that for a client key or a certificate.

`table` renders a friendly row editor **on the device page** (not the Add Device dialog — the dialog just points the user to it). Use it for a repeatable list of typed rows the integrator declares — a Modbus register map, a DSP block list, a point/channel table. You declare the columns; the platform renders one input per column (dropdowns for `enum`, number inputs for numeric types, a checkbox for `boolean`) with Add/Remove rows and per-cell validation. The stored value is a **list of row objects** keyed by column id, so your driver reads `self.config.get("<field>", [])` as a list of dicts (no string parsing). Each column is a normal scalar field spec:

```yaml
config_schema:
  register_map:
    type: table
    label: Register Map
    row_label: register          # singular noun for the "+ Add register" button
    help: Declare each register you want to read or write.
    columns:
      name:    { type: string,  label: Name, required: true }
      address: { type: integer, label: Address, min: 0, max: 65535 }
      access:  { type: enum,    label: Access, default: r,
                 values: [ { value: r, label: Read }, { value: w, label: Write }, { value: rw, label: "Read/Write" } ] }
      scale:   { type: number,  label: Scale, default: 1 }
      unit:    { type: string,  label: Unit }
```

Column cell types: `string`/`text` (text input), `integer`/`number`/`float` (number input, honoring `min`/`max`), `boolean` (checkbox), `enum` (dropdown over `values`, which may be plain strings or `{value, label}` pairs). A column may set `required`, `default`, and `help` (shown as the header tooltip). A blank row is dropped on save. Authoring a table field in the Driver Builder GUI is planned; for now declare it in the `.avcdriver`/Python `DRIVER_INFO` directly.

#### `device_settings` entry

Device settings are configurable values that live **on the device**, readable via polling and writable by the driver. Unlike config (which is stored in the project file), device settings are pushed directly to the device hardware. Examples: NDI source name, device hostname, tally mode, video format.

```yaml
device_settings:
  ndi_name:
    type: string
    label: NDI Source Name
    help: >
      The name other devices use to subscribe to this NDI source
      on the network. Must be unique across all NDI devices.
    state_key: ndi_name
    default: CAMERA-1
    setup: true
    unique: true
    write:
      method: POST
      path: /encodesetup
      body: '{"NDIName": "{value}"}'
```

| Field | Required | Description |
|-------|----------|-------------|
| `type` | Yes | `string`, `integer`, `number`, `float`, `boolean`, or `enum`. |
| `label` | Yes | Human-readable label shown in the Programmer IDE. |
| `help` | Yes | Inline help text explaining what the setting does. |
| `state_key` | No | Which state variable provides the current value. Left out or empty, it is the setting's own key. When that variable declares `scale` / `offset`, the setting's `{value}` is converted back to the device's own number before it is written. |
| `default` | Yes | Default value for new devices. |
| `setup` | No | If `true`, the setting is prompted during add-to-project. Default: `false`. |
| `unique` | No | If `true`, the system generates a non-clashing default (appends device ID). Default: `false`. |
| `values` | No | For `enum` type: array of allowed values. Each entry is a plain wire value or a `{value, label}` pair (the editor shows the label, the wire value is written). Unlike a command picker, a setting write that resolves to nothing in the list is rejected — it is persisted device config, not forgiving free text. |
| `min` / `max` | No | For `integer` / `number` types: value range. |
| `regex` | No | Optional regex for string validation. |
| `secret` | No | If `true`, the setting is a login, such as an admin PIN. The Programmer masks its value and its input (the Driver Builder's **Secret** box), the log, the cloud and the Device Audit mask the value once it is written or the device reports it, and it is never queued for a device that is offline: it is entered on the device's page once the device is online. The AI assistant never writes one. A setting named `password` is one whatever it declares. Give it no default. New in OpenAVC 0.42.0; an earlier release loads the driver and ignores the key. Default: `false`. |
| `map` | No | The device's own word for each value, written in place of `{value}` (YAML drivers, platform 0.37.0+, see below). |
| `write` | No | How to write the setting to the device (YAML drivers only, see below). |

**Write definitions (YAML drivers):**

For HTTP drivers, the `write` section specifies the HTTP request to send:

```yaml
write:
  method: POST
  path: /encodesetup
  body: '{"NDIName": "{value}"}'
```

A `body` that is valid JSON is sent as JSON; anything else (XML, form text) is sent as written. Either way the device's answer goes through your response rules, so a device that answers a write with the new value shows it on the device page at once.

A write can carry `headers` and `query_params` as a command does. Put the value in `query_params` rather than in the `path` when the device reads it from the address: each query value is encoded for the address, so a name like `Lobby & Café` or `Room #2` arrives as written, where the same text written into `path` would break the request (platform 0.41.0):

```yaml
write:
  method: GET
  path: /api/name
  query_params:
    set: "{value}"
```

For TCP/serial drivers, use a `send` string:

```yaml
write:
  send: 'SET HOSTNAME {value}\r'
```

A `write` needs `send`, `path` / `method`, or `address` (an OSC driver). One with none of them, or with all of them empty, would send nothing when the setting is changed, so a driver that has one can't be saved or added to the catalog. One already installed still loads, and the log names the setting.

The `{value}` placeholder is replaced with the new setting value at runtime. Config values like `{host}` are also available, and so are the push tokens a command can use (`{push_callback_url}`, `{push_session}`). A placeholder that names none of these is sent as written, and the log names it, as it does for a command.

A `boolean` setting arrives as a real true/false, and `integer` / `number` as a real number, so use a Python format spec to shape the wire form:

- **Boolean flag byte** (`1` / `0`): `{value:d}` — for example `send: 'TALLY{value:d}\r'` or `path: /cgi?cmd=TAE{value:d}`. Plain `{value}` on a boolean would send `True` / `False`, which most devices reject.
- **Zero-padded number**: `{value:03d}` sends `63` as `063` for fixed-width fields.

**The device's own words (platform 0.37.0+, YAML drivers).** When a device writes a value as a word of its own, such as `ON` / `OFF` for a flag or `AUTO` for a mode, declare the words in `map` and keep the setting's real type. The device page still offers Yes / No or the enum's choices, and the word is sent in place of `{value}`:

```yaml
device_settings:
  high_density:
    type: boolean
    label: High Density
    state_key: high_density      # a boolean state variable; its response rule maps "ON" / "OFF" to true / false
    default: false
    map: { "true": "ON", "false": "OFF" }
    write:
      send: 'SET HIGH_DENSITY {value}\r'
```

The keys are values the setting takes: `"true"` and `"false"` on a boolean setting, the declared `values` on an enum. A value not in the map is written as it is. Quote every key and word: YAML reads a bare `true`, `ON`, `off` or `yes` as a boolean, and the driver is refused. The simulator reads the word back to the setting value.

Every device setting needs a `state_key` that polling actually populates. That polled value is the read-back shown in the editor, and it is what the platform waits for before clearing a setting that was queued while the device was offline: the queued write is sent on connect and held until the device reports the new value back. If a setting can be written but never read, leave it as a command instead, so the UI never shows a stale value.

**Python drivers** override `set_device_setting(key, value)` instead of using `write` definitions:

```python
async def set_device_setting(self, key: str, value: Any) -> Any:
    match key:
        case "ndi_name":
            await self._api_post("encodesetup", {"NDIName": str(value)})
            self.set_state("ndi_name", str(value))
        case _:
            raise ValueError(f"Unknown device setting: {key}")
```

**In the Programmer IDE**, device settings appear in a dedicated "Device Settings" section in the device detail view, separate from commands. Each setting shows its current value (from state polling), label, and help text. Users can click to edit and the new value is pushed directly to the device.

#### `state_variables` entry

```json
"power": {
  "type": "enum",
  "values": ["off", "on", "warming", "cooling"],
  "label": "Power State",
  "help": "Current power state. 'warming' and 'cooling' are transitional."
}
```

```yaml
output_1_fader_db:
  type: number
  label: Output 1 Gain (dB)
  min: -80.0
  max: 10.0
  step: 0.5
  unit: dB
  control: true
```

Types: `string`, `integer`, `number`, `float`, `boolean`, `enum`. An `enum` lists each of its `values` once (see the [`config_schema` entry](#config_schema-entry)).

The `label` field is required — it's the human-readable name shown wherever the variable appears (device card, properties panel, simulator), and a state variable without one fails validation so the whole driver won't load. The optional `help` field provides a description shown in the Driver Builder UI and available to the AI assistant.

OpenAVC writes some keys itself on every device, such as `name`, `enabled`, `paused` and `presence`. A state variable of the same name would share the key, and a driver that reported its own `paused` would have OpenAVC hold the device and refuse its commands. The driver check refuses these names and suggests another: name the variable for what it reports, such as `playback_paused`. A child's variables have keys of their own and may use any name.

Numeric variables can declare their real range and resolution:

- `min` / `max` — the value range the device reports. The UI Builder offers to match a bound slider, fader, gauge, or meter to this range, and the simulator UI renders a matching slider.
- `step` — the device's value resolution (e.g. `0.5` for a fader that moves in half-dB increments). Fills the matched control's Step.
- `unit` — the unit as text (e.g. `dB`, `Hz`, `%`). Fills the matched control's Unit. Without it, the UI falls back to parsing a trailing "(dB)" from the label.

**Converting the device's own numbers (platform 0.37.0+, YAML drivers).** Many devices send a value as their own number rather than the real one: gain as `000`–`060` meaning -18 to +42 dB, a level in hundredths of a dB, `255` for "no reading". Declare the conversion on the numeric variable and the variable holds the real value:

- `scale` and `offset` — the real value is the device's number × `scale` + `offset` (defaults 1 and 0). Gain sent as `000`–`060` for -18 to +42 dB is `offset: -18`; a level in hundredths of a dB is `scale: 0.01`.
- `unknown` — the values the device sends when it has nothing to report. The variable is left empty instead. A number matches by value (`255` matches `0255`), text exactly.

```yaml
state_variables:
  gain:
    type: integer
    label: Gain
    unit: dB
    min: -18
    max: 42
    offset: -18
  battery_temp:
    type: integer
    label: Battery Temperature
    offset: -40
    unknown: [255]
```

Every response rule that writes the variable is converted, in text, JSON and OSC rules alike, except a value that comes out of a rule's `map:`, which is used as written. `min`, `max`, `step` and `default` are in real units. A command parameter that sets the value declares the same `scale` and `offset` (see [`commands` entry](#commands-entry)), but never `unknown`: a parameter is sent, not read, so Validate refuses `unknown` on one (from OpenAVC 0.41.0, a driver already installed with one loads, ignores it and names it on its Installed entry). A device setting converts through its state variable. A Python driver converts in its own code, so these keys are refused there.

The auto-generated simulator holds the real value and answers in the form the driver's response rules read: the number converted back, empty sent as the first `unknown` value, and as many digits as the rule reads, so a rule reading `(\d{3})` is answered `030`, not `30`.

Any variable can also declare:

- `control: true` — marks a variable an integrator would bind a panel control to (a fader level, a mute, a source selection), as opposed to a read-out or metadata. The UI Builder's value picker lists flagged variables first. Ordering only — unflagged variables always remain pickable.

- `color_form` — on a `string` variable that holds a color, how the color is written: `code` (`#FF8000`), `hex` (`FF8000`) or `rgb` (`255,128,0`). On an `integer` or `number` variable that holds how bright the light is, `brightness`, with its `min` and `max`. The UI Builder connects both to a Color Picker when someone chooses the light. A device that reports a color in parts, or as a place on the CIE chart, needs one more variable for the whole color, which a Python driver can work out from them.

- `secret: false` — says the value is not a login or a key although its name reads like one. OpenAVC Cloud, the AI assistant, problem reports, device audits and the log show a variable whose name holds a word such as `token`, `password`, `private` or `session_key` as `***`, because many devices hand out real logins under those names. When yours is only the device's own ID or a status, mark it and the value shows:

  ```yaml
  preset_token: { type: string, label: Preset ID, secret: false }
  ```

  `false` is the only value it takes. Leave it out for a value that does sign in to something. A setting in `config_schema` with the same name as the variable shows its value too, for a setting that picks one of those IDs. In the Driver Builder, check **Not a password or key** under the variable, which appears when its name hides the value. It takes effect on OpenAVC 0.43.0. Earlier versions ignore it and run the driver as before, so it does not raise the driver's minimum version.

**A declared variable has no value until your driver reports one.** The platform creates the state key as soon as the device is added, so the UI Builder's value picker offers it, the State tab lists it and a `$device.<id>.<variable>` reference resolves — but it holds nothing until you call `set_state`. That is deliberate: a panel showing "0 h" for a lamp with 450 hours on it, or "off" for a projector nobody has reached, is worse than a panel showing "--". Downstream, "nothing reported" is understood everywhere — a Dashboard tile draws `--`, a monitor with limits stays quiet instead of alerting, a fader draws no handle, and a macro condition on the variable makes no decision. So report early: read your device's values in `_initial_sync` or on the first poll rather than leaving a variable blank until something happens to change it. Note that `min` is range metadata for the UI, not a starting value.

#### `child_entity_types` entry

Some devices are really a controller for many sub-units: a video matrix manages hundreds of encoders and decoders, a DSP has dozens of zones, a presentation switcher has video-wall presets. Declaring `child_entity_types` lets the driver register those sub-units as **child entities** so each gets its own state, its own row in the device's Child Entities tab, and addressable state keys (`device.<id>.<type>.<local_id>.<property>`) — without inventing your own key conventions.

Drivers that don't declare `child_entity_types` behave exactly as before: one flat device.

```yaml
child_entity_types:
  encoder:
    label: Encoder
    label_plural: Encoders
    id_format:
      type: integer      # only integer IDs are supported
      min: 1
      max: 762
      pad_width: 3       # render encoder 5 as "005" in state keys
    state_variables:
      name: { type: string }
      ip: { type: string }
      signal_present: { type: boolean, cloud_priority: high }
      edid_block: { type: string, cloud_priority: low }
    summary_fields: [name, ip, signal_present]
    label_field: name
```

- `label` / `label_plural`: Human-readable names shown in the IDE.
- `id_format`: How the controller addresses this sub-unit.
  - `type: integer` (default): numbered sub-units. `min`/`max` bound the valid range (`min` is 1 when left out; `max` has no limit). A command whose child id is outside it is refused before it is sent, and a child outside it is never registered (before OpenAVC 0.41.0 a command took an id below 1 on a type with no `min`). `pad_width` zero-pads the ID when it appears in state keys (omit it, or set it to `0`, to leave the ID unpadded).
  - `type: string`: sub-units keyed by a device-native **name** instead of a number (a Q-SYS component Code Name, an MQTT topic leaf, a zone name). The name must be `[A-Za-z0-9_-]` only (so it's safe in a state key and in glob subscriptions) and at most `max_length` characters (default 128). Sanitize the device's native name to that charset and keep the original in the child's `label`.
- `state_variables`: Same shape as device `state_variables` (types: `string`, `integer`, `number`, `float`, `boolean`, `enum`), including the optional `min`/`max`/`step`/`unit` numeric metadata, the `scale`/`offset`/`unknown` conversion, `secret: false` for an ID whose name reads like a login's, and the `control: true` flag: a child variable flagged as a control is what the UI Builder's value picker and the `options_from: child_schema` command cascade list first. The platform always adds four keys per child, so you don't declare those: a boolean `online`, a string `label` (the user's own name for the unit), and `offline_reason` / `offline_detail` for saying what is wrong with one (see [Saying what is wrong with a sub-unit](#saying-what-is-wrong-with-a-sub-unit)). You may still declare any of them if you want your own label, help text or `cloud_priority` on it; yours wins, and the others are still added. Each variable may carry an optional `cloud_priority`:
  - `high` — relayed to the cloud at the fast top-level cadence (for latency-sensitive fields like routing or mute).
  - `low` — relayed at the slow verbose cadence (for chatty per-IO state).
  - omitted — the default per-child cadence.
- `summary_fields`: Which fields show as columns in the Child Entities list (the rest stay in the expanded per-child view). These name **type-level** `state_variables` — the properties every child of the type has. Omit it and the list falls back to the first three fields you declared (the platform's reserved keys are skipped — the row draws those itself), which is what you want for a normal type and is a trap for a `dynamic` one: see the note under `dynamic` below. Naming a reserved key here explicitly is honoured, if you want the raw value as a column beside the mark.
- `label_field`: Which field carries the controller's own name for the unit. It is the name a control's [live name](ui-builder.md#live-name) shows. The user's friendly label is separate and lives in the project file.
- `dynamic: true`: Mark a type **dynamic** when each sub-unit's control set is only known at connect time and **differs between sibling units** — e.g. a DSP whose components are user-built (a gain has gain/mute, a custom block has whatever the designer named). Leave `state_variables` empty (or with only the fields every child shares); each child publishes its own schema when you register it (see below). A per-child schema **replaces** the type's for that child rather than adding to it, so merge the shared fields into the schema you pass to `register_child` (`{**type_vars, **discovered}`) or a write to `name` on that child is refused as undeclared. The IDE renders each dynamic child's discovered controls in its expanded row. Dynamic types are a **Python-driver** capability (a YAML `instances:` roster is fixed or config-driven; enumerating sub-units from the device at runtime needs Python).

  **`summary_fields` and `dynamic` together.** The two look like they conflict — `summary_fields` is one list for the whole type, and a dynamic type's children each have their own schema — but they answer different questions and never meet. The columns come from the type; the per-child schema drives the expanded row and the command param pickers, and is never consulted for columns. So declare the handful of properties *every* child genuinely has (a name, an online-ish status, a type tag) in `state_variables` and list those in `summary_fields`. The trap is doing what "leave `state_variables` empty" reads like: with nothing declared at type level there is nothing for the fallback to pick either, and the Child Entities list renders with no columns of its own — no matter how much state each child is publishing. (The fallback skips the platform's four reserved keys, since the row already draws presence as a status mark and the label in its own column; picking them would render the same fact twice.)
- `instances`: Makes the type real at runtime for **YAML drivers** — see the next section. Without it, a YAML declaration is types-only and children are created only by a Python driver's `register_child`.

##### Declarative children in YAML (`instances`, `child_set`, `each_child`)

A YAML driver creates children by adding an `instances:` rule to the type declaration. The roster is built as soon as the device is added to the project — before it has ever been reached — so a page can be authored against `output.1.volume` on a bench where the frame is still in its box. Exactly one roster source:

```yaml
child_entity_types:
  output:
    label: Output
    id_format: { type: integer, min: 1, max: 16, pad_width: 2 }
    state_variables:
      input:  { type: integer, label: Routed Input, cloud_priority: high }
      volume: { type: integer, label: Volume (dB) }
    instances:
      count: 6                 # fixed: registers IDs 1..6
      # count_from: output_count   # or: an integer config field (frame size varies by model)
      # ids_from: zone_ids         # or: a comma-separated config field ("1,2,4" — sparse IDs)
      # ids: [st, m]               # or: a literal fixed list (protocol-fixed rosters like main buses)
      label: "Output {id}"     # optional initial label; a user's project label always wins
      # presence: reported     # only if these IDs are SLOTS that can be empty — see below
```

**Are these IDs fitted hardware, or places something can go?** `count: 7` writes the same either way, and only you know which you meant. Six mic inputs on a mixer are always there; seven AT-LINK extension positions on the same mixer are usually empty. Say which with `presence`:

| `presence` | Means | The platform's behaviour |
|---|---|---|
| `assumed` (default) | Every ID is real hardware | The children are in service whenever the device is reachable, and offline when it is not. Your driver never has to say anything about presence. |
| `reported` | The IDs are slots that may be empty | The children register **offline** with the reason `not_fitted`, and stay that way until your driver says otherwise. |

On a `reported` roster the response that reports a populated slot is what puts it in service, so it clears the reason at the same time:

```yaml
  - match: 'g_extstatus 0000 \S+ NC ([1-7]),"((?:[^"]|"")*)"'
    child_set:
      - type: extension
        id: $1
        state:
          device_name: $2
          online: "true"
          offline_reason: ""
          offline_detail: ""
```

Leave `presence` off unless the roster's steady state on a bare unit is blank. An empty slot draws as unavailable rather than as a fault — it is not counted in the "N down" badge and never reaches the device page's trouble banner — so marking always-fitted channels `reported` would hide real failures, not surface them.

**Letting the device size the roster (`count_from_state`).** When the hardware reports how many sub-units it has, you don't have to make the installer type the number. Add `count_from_state` beside `count_from`, naming an integer state variable the device publishes:

```yaml
    instances:
      count_from: output_count       # what to use before the device answers
      count_from_state: num_outputs  # what to follow once it does
```

The roster is built from the config field at connect, then re-sized as soon as the state variable arrives, and again whenever it changes. The config field stays the offline fallback, so a device that never reports (or reports zero) still comes up with a sensible roster. A reported count above the type's `max`, or above 1024, is ignored and logged. Add `learned_from:` naming the same state variable on that config field and the count the device reports is also saved into the field, so the project matches the hardware once it has been reached (see `config_schema` entry above). `count_from_state` goes with `count_from` only; it is not a fifth roster source. `count`, `ids` and `ids_from` fix the roster, so beside any of them it is refused when you validate or save the driver (a driver already installed with one still loads, its roster comes from that source alone, and its entry under **Installed** says what to change).

Route response captures into child state with `child_set:` on a response entry. `id` is a capture reference (`$1`) or a literal; a literal must be an ID the child type can hold, a whole number where its IDs are integers (the default), on a regex, OSC or `json: true` rule alike. From OpenAVC 0.42.0, one on a regex or OSC rule that it cannot hold is refused when the driver is saved or checked, and named on its Installed entry if it is already installed. Each state value is a capture reference or a literal, coerced by the child property's declared type. A capture reference is a `$` followed directly by the capture's number (`$1`, `$2`, no space or sign); in the long `{ group, map }` forms below, `group:` takes the number alone or the same `$N`:

```yaml
responses:
  # The device echoes which output a value belongs to — capture it as the ID:
  - match: 'Out(\d+) In(\d+)'
    child_set:
      - { type: output, id: $1, state: { input: $2 } }
  # A combined status line reports several children at fixed positions —
  # one entry per child with literal IDs:
  - match: '^x(\d+)AVx1,\s*x(\d+)AVx2$'
    child_set:
      - { type: output, id: 1, state: { input: $1 } }
      - { type: output, id: 2, state: { input: $2 } }
```

A response entry can carry `set:` (flat state) and `child_set:` together; first-match-wins dispatch is unchanged. A routed ID that isn't registered is skipped, since devices legitimately answer for ports beyond a configured roster; the Test tab lists it and a Device Audit names it. A reply whose ID is not the kind `id_format` declares is skipped and named in the Test tab and a Device Audit. An entry whose optional ID capture did not take part is left alone, so one rule can read replies of several widths. `child_set` works on regex responses (TCP, serial, UDP, HTTP text), on OSC address rules and on `json: true` rules (both below).

When the protocol's channel numbers differ from your child IDs — a 0-based wire where children are 1-based, or a special code for a stereo channel — use the long ID form to translate the captured wire ID:

```yaml
responses:
  # Wire channels 0-5 are inputs 1-6. A captured ID the map doesn't cover
  # skips the entry, so a separate rule can claim special channels first.
  - match: 'GICL \S+ NC (\d+),(\d+)'
    child_set:
      - type: input
        id: { group: 1, map: { "0": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6 } }
        state: { level: $2 }
```

**OSC drivers** route with `child_set:` too, but an address match has no capture groups — the child ID comes from an **address segment** (`{segment: N}`, a 0-based index into the `/`-split address) or a literal, and each state value from a **positional argument** (`{arg: N}`) or a literal. The `map:` forms (wire-ID translation with unmapped-skip, per-value maps) work the same as on regex rules:

```yaml
responses:
  # One rule covers every channel: in /ch/07/mix/fader, segment 1 is "07".
  - address: "/ch/*/mix/fader"
    child_set:
      - type: channel
        id: { segment: 1 }
        state: { fader: { arg: 0 } }
  # The console reports on/off; the child models mute — map + coerce:
  - address: "/ch/*/mix/on"
    child_set:
      - type: channel
        id: { segment: 1 }
        state: { mute: { arg: 0, map: { "0": "true", "1": "false" } } }
  # A fixed address routes to one child (string-ID main buses):
  - address: "/main/st/mix/fader"
    child_set:
      - { type: main, id: st, state: { fader: { arg: 0 } } }
```

**JSON drivers** route with `child_set:` as well, from platform 0.34.0. A JSON body carries no capture and no address, so there is nothing in it to route *on*: the ID is always a **literal**, one entry per child, and each state value is a **JSON path** into the same body — the strings a json `set:` takes, plain or as `{ key, type, map }`. The path is what says which child the value belongs to:

```yaml
responses:
  # One status reply carries every zone as an array element. Each zone is its
  # own entry, reading its own slot.
  - json: true
    set:
      pickup_mode: { key: audio.pickup.mode }        # flat state, same rule
    child_set:
      - type: zone
        id: 1
        state:
          enabled:   audio.zones.0.enabled
          elevation: audio.zones.0.angles.1
      - type: zone
        id: 2
        state:
          enabled:   audio.zones.1.enabled
          elevation: audio.zones.1.angles.1
  # The device reports a word where the child models a boolean — map + coerce,
  # the same {key, type, map} spec a json set: value takes:
  - json: true
    child_set:
      - type: channel
        id: rx1
        state:
          mute: { key: rx1.audio.mute, map: { "on": "true", "off": "false" } }
```

Everything else about the rule is unchanged: `require:`, `only_when:` and `throttle:` apply as they do to any json rule, a flat `set:` can sit alongside, and an ID that isn't registered is skipped as it is on a regex rule. A body with nothing at an entry's paths says nothing about that child. A driver using it needs `min_platform_version: "0.34.0"`.

**A list in one reply** (`child_list:`, platform 0.37.0). A matrix often answers every output's tie, or every output's mute, in one line. `child_list:` on a regex rule spreads that list across the children. `group` is the capture holding the list (default `$1`), `element` the pattern for one item, `separator` the text between items (leave it out when the items are written side by side), and `state` reads each item's own captures. An item names its child by its place in the list, counting from `start` (default 1), or by a capture of its own (`id`). `group` and `start` count the rule's captures; `id` and `state` count the item's.

```yaml
responses:
  # "Ties 3,1,2,4": output 1 has input 3, output 2 has input 1, and so on.
  - match: '^Ties (.+)$'
    child_list: { type: output, element: '(\d+)', separator: ',', state: { input: $1 } }
  # "VID 3>1,5>2": each item names its own output.
  - match: '^VID (.+)$'
    child_list: { type: output, element: '(\d+)>(\d+)', separator: ',', id: $2, state: { input: $1 } }
  # "Mut0120": one digit per output, written side by side, both mutes in each digit.
  - match: '^Mut(\d+)$'
    child_list:
      type: output
      element: '(\d)'
      state:
        video_mute: { group: 1, map: { "0": "false", "1": "true", "2": "false", "3": "true" } }
        audio_mute: { group: 1, map: { "0": "false", "1": "false", "2": "true", "3": "true" } }
```

With a separator, an item that does not match still holds its place, so the items after it keep their children. A list of one item is still a list, so the same rule reads the device's answer about a single child. A rule takes `child_list` or `child_set`, not both, and a flat `set:` can sit beside it. An ID that isn't registered is skipped. When the list names children by their place, a place the roster leaves out (a page of 16 read over a roster of 1, 2, 17 and 18) is not reported; an item that names its own ID the roster lacks is listed in the Test tab and named in a Device Audit, and an ID that is not the kind `id_format` declares and a page that does not say where it starts are reported in the Test tab and a Device Audit. An item with no ID of its own is passed over. Keep `element` to character classes and alternations (no lookarounds) so the simulator can write the reply.

Poll each child with an `each_child:` entry in `polling.queries` (also allowed in `on_connect`). It expands to one query per registered child, substituting `{child_id}` with the unpadded local ID — format specs work, so `{child_id:02d}` zero-pads for padded-address protocols:

```yaml
polling:
  queries:
    - "PWR?\r"                                  # sent once
    - { each_child: output, send: "?VOUT{child_id}\r", query_for: input }   # once per output
    - { each_child: channel, send: "/ch/{child_id:02d}/mix/fader" }  # OSC, zero-padded
```

`query_for:` on an `each_child` entry names which of the **child type's** state variables the reply reports (requires platform 0.24.0). It may also name a property every child has (`online`, `label`, `offline_reason`, `offline_detail`), for a device you ask whether each zone is fitted or what it is called. Earlier platforms refuse a driver that does so for a property its child type does not declare, so set `min_platform_version: "0.43.0"`, or declare the property under the type's `state_variables`. In simulation an undeclared one is answered once `simulator.initial_state` gives the child a value (`zone.1.online: true`). It drives the device simulator: with the pairing declared, the auto-generated simulator models every child's state independently and answers each expanded query from that child's own values — without it, per-child queries go unanswered in simulation unless you script them by hand.

A query sent once that asks for a list names the child variable with its type, `query_for: output.input`, and the simulator answers it with every child, in the shape of the `child_list` rule that fills that variable. A device that answers a page of children starting at the one asked for (16 outputs a read, say) takes a per-child entry with `page_size:`. It goes out once per page, for the page's first child, and `start` reads where the page begins from the reply (platform 0.37.0):

```yaml
responses:
  - match: '^Page(\d+) ((?:\d\d ?)+)$'
    child_list: { type: output, group: $2, element: '(\d\d)', start: $1, state: { input: $1 } }
polling:
  queries:
    - { send: "TIES?\r", query_for: output.input }                                         # the whole list
    - { each_child: output, page_size: 16, send: "PAGE? {child_id}\r", query_for: input }  # outputs 1, 17, 33 ...
```

A reply that does not say where its list starts (an optional `start` capture that did not match) writes nothing, so one page is never written over another. The rule that fills a paged query's variable has to take its `start` from the reply or name each item with `id`; one counting from a fixed `start` would write every page onto the first children, and the driver is refused. When two rules fill the same variable, put the one that places a page first: the first rule that matches a reply reads it, so the driver is refused with them the other way round.

##### Gating a query on a config field (`when:`)

Some devices only stream a value once you *ask* them to — a level meter you arm with a `subscribe` per channel, for instance. That traffic is welcome on one job and a nuisance on the next, so make it the integrator's choice: give a query a `when:` naming a config field, and it only runs while that field is on.

```yaml
config_schema:
  enable_meters:
    type: boolean
    default: false
    label: "Enable Level Meters"
    description: "Stream live meter levels. Increases network traffic."

on_connect:
  # One subscribe per channel — only when the installer ticked the box.
  - { each_child: channel, send: "subscribe /amp/channels/{child_id}/levels/level_db\n", when: enable_meters }
  - { send: "subscribe /amp/powerSupply/acLineWatts\n", when: enable_meters }
```

`when:` works on entries in both `on_connect` and `polling.queries`, with or without `each_child` (the plain `{ send: ..., when: ... }` form exists so a one-off query can be gated too). The field must be one you declared in `config_schema` or `default_config` — a name that doesn't exist is a load error rather than a query that silently never runs. Pair a metering stream with `throttle:` on its response rules and `cloud_priority: low` on the state variables it feeds.

##### Holding a query back on the device's state (`when_state:`, platform 0.37.0)

Some devices wake from standby at any command they receive, so polling them would wake them every interval. `when_state:` sends an entry only while the device's own state variables hold the values you give. On `polling` it holds back the whole poll; on an `on_connect` or `polling.queries` entry it holds back that entry, so a reconnect to a unit in standby leaves it there. An `osc` driver also asks every reply address once its `on_connect` steps have gone; the `polling` gate holds those back as well. Since 0.37.1 the `polling` gate also holds back the check an `osc` or `http` driver makes when it connects (the OSC `/info` query, the HTTP HEAD request), so the device reads connected without having answered, as it stays connected while its polls are held. After a server restart nothing has been reported yet, so the first connect still checks. Since 0.38.0 it also holds back a `liveness` probe (see the `liveness` section).

```yaml
responses:
  - match: '^STANDBY$'
    set: { standby: "true" }
  - match: '^AWAKE$'
    set: { standby: "false" }

polling:
  when_state: { standby: false }
  queries:
    - "STATUS?\r"
    - { send: "PICTURE?\r", when_state: { power: ["on", "warming"] } }
```

Each key is one of the device's state variables (not a child's), with the value it must hold or a list of the values it may hold, and every key must hold. Quote a word YAML reads as a boolean (`"on"`). An empty value is refused: give the value the device reports. A variable the device has not reported yet holds nothing back, so the first connect still asks for it. The gate is checked again before each line goes out, so a reply that puts the device in standby stops the rest of that poll. A gated line waits for a command sent just before it and its `inter_command_delay`, so set `inter_command_delay` to give the device time to answer the command that puts it in standby.

A response rule has to set the variable back when the device leaves the state, because a command's `sets:` is never applied at runtime: read the reply to the wake command, or the notice the device sends. While a poll is held nothing is sent, so the device stays connected, and nothing notices a unit that is switched off or unplugged in the meantime. Say so in the help of the command that puts the device in that state.

Per-child **writes** need nothing new — declare a command with a `child_id` parameter (see `commands`) and the platform validates and substitutes the ID (as the unpadded local ID; use a format spec like `{channel:02d}` in the send string / OSC address when the wire wants zero-padding). Validation here means both halves: the value has to be the kind of id the type declares, **and** it has to fall inside the `min`/`max` of that type's `id_format`. An id outside the declared range is refused before anything reaches the wire, with a message naming the parameter and the range (`Set Zone Level: Zone must be between 1 and 32, got 99.`) — so declaring an honest `id_format` is what buys you the check. Per-child values that the device persists (a zone volume, an output mute) are modeled as child state variables plus a `child_id` command, not as `device_settings` — a device setting's `state_key` is flat and can't address a child. The IDE's per-child "Refresh from Device" re-derives the roster from config automatically.

Python drivers declare the same block in `DRIVER_INFO` and register instances at runtime with `self.register_child(type, local_id, initial_state=...)`, update them with `set_child_state` / `set_children_state_batch`, and remove them with `deregister_child`. For a **dynamic** type, pass the discovered control schema when registering:

```python
# Each component discovered over the wire publishes its own controls.
self.register_child(
    "component", "PgmGain",                       # string local_id (sanitized Code Name)
    schema={
        "gain": {"type": "number", "label": "Gain (dB)"},
        "mute": {"type": "boolean", "label": "Mute"},
    },
    initial_state={"gain": -6.0, "label": "Program Gain"},
)
self.set_child_state("component", "PgmGain", "gain", -3.0)   # validated against THIS child's schema
```

Each dynamic child's schema is validated independently, so `PgmGain` (gain/mute) and a sibling `PgmRouter` (select_1…) reject each other's props. To change a child's control set after the device topology changes, `deregister_child` then register again with the new schema. See the BaseDriver child-entity API for details.

#### Exposing a previewable video stream

If a device — or a child entity — offers a video stream a browser can show (a camera, an AV-over-IP encoder's preview feed), publish two state variables and the **Video Panel** plugin lists it automatically as a selectable source in the UI Builder. No manual setup, no plugin-specific code:

| Property | Type | Value |
|----------|------|-------|
| `preview_url` | string | The stream URL, reachable **from the OpenAVC server** (the server proxies it to the panel; the panel never connects to the AV network directly). Set it to `""` when no stream is available right now. |
| `preview_format` | string | `mjpeg` for multipart MJPEG over HTTP (rendered as a live image), `rtsp`, or `srt` (both played through the same WebRTC pipeline). Optional: with it left out, the URL's scheme is used. |

A login written into the address (`rtsp://user:password@host/...`) plays on the server and shows in full in Live State. A paired cloud account receives the address with its password shown as `***`. Prefer leaving the login out and letting the integrator add the stream under Video Streams with its login; offer it in the address only as an opt-in setting whose help says it shows in Live State.

Declare them like any other `state_variables` entry and set them as the device reports. The plugin reuses the device's or child's `label` (or `name`) for the dropdown entry, so there's nothing extra to name. Device-level keys are `device.<id>.preview_url`; child-level keys follow the child-entity convention (`device.<id>.<type>.<padded>.preview_url`). A worked example is the `chazy_control_pro` encoder child, which derives these from its secondary-stream URLs. Whether the stream needs transcoding is not your problem — the consumer reads that back from the stream itself.

##### When there is no stream, and something could be done about it

Most devices never need this. Publish these three only where a stream *would*
exist but something is missing, so the picker can say so instead of showing an
empty list:

| Property | Type | Value |
|----------|------|-------|
| `preview_status` | string | `""` (or not published) means there is a stream. That is the normal case and nothing else needs setting. `needs_setup` means there is a preview here and a setting is missing. `unavailable` means this scope has no preview at all right now. |
| `preview_setup_field` | string | For `needs_setup`: the **device config** field that would give it a stream. Empty otherwise. |
| `preview_status_detail` | string | One sentence, in your own words, telling the user what to do. Shown beside the source in the picker. |

The field named in `preview_setup_field` is a **device** config field even when
the status is published on a child entity, because that is where a driver's
configuration lives. The picker looks it up in your `config_schema`, so it is
shown with your label and help text, and writes the value into the device's
config.

For example, a device that reports an output has SRT running but never says
which port it is on: the driver knows there is a picture and cannot build a URL
for it.

```python
self.set_child_state_batch("output", number, {
    "preview_url": "",
    "preview_format": "",
    "preview_status": "needs_setup",
    "preview_setup_field": f"srt_port_{number}",
    "preview_status_detail": (
        f"SRT is running on Output {number}, but the device does not report "
        f"which port. Enter the SRT port set for this output on the device."
    ),
})
```

Write the sentence as an instruction, not an explanation. The person reading it
is trying to get a picture onto a panel.

Sources marked `needs_setup` or `unavailable` are listed with their sentence
rather than hidden. A device that is offline is marked by the picker itself, so
that is not something to report here.

#### `commands` entry

```yaml
set_input:
  label: Set Input
  send: "{input}!\r"
  help: Switch the active input source on the switcher.
  params:
    input: { type: integer, required: true, label: Input, help: "Input number (1-based)" }
```

- `send`: The raw bytes to send. `{param_name}` placeholders are substituted at runtime. Config values like `{set_id}` are also available. Supported escape sequences: `\r`, `\n`, `\t`, `\\`, `\xHH` (hex byte). Write a byte above 7F in single quotes (`'\xFE'`). In double quotes YAML turns it into the character þ, which is sent as two bytes (C3 BE). The driver check warns about one in `delimiter`, `command_prefix`, `command_suffix`, `send_frame` and the sign-in's `line_ending`, but not in a command, whose text may carry accents.
- `raw`: Optional. Set `raw: true` to send this command's `send` string exactly as written, skipping the driver's `command_prefix` / `command_suffix` framing (below). Use it for the odd command that doesn't share the common frame.
- `available_offline`: Optional. Set `available_offline: true` to let the command run while the device is offline. By default a command sent to a disconnected device is refused, which is right for anything that talks over the control link. Use it only where the command needs no live connection: the standard case is a Wake-on-LAN power on, which sends a magic packet so a macro, schedule, or panel button can wake a device that is fully off the network. Parameter validation still runs, and a Quick Action button promoted from the command stays available while the device is offline instead of hiding. A device paused for Live Test or a Device Audit takes no command at all, this one included. Requires platform 0.24.0.
- `restarts_device_for`: Optional, a whole number of seconds from 1 to 600. The mirror of `available_offline`: that one says a command works while the device is away, this one says a command *makes* it go away. Set it when sending the command restarts the device and takes its control channel off the network with it, which a signage display doing a full boot on power-on will, and a reboot or factory-reset command almost always does. For that long the platform reports the device as restarting rather than as a fault: no `offline_reason` is published, so nothing counts it as an error or alerts on it, the device card says it is coming back, and a panel control bound to it says the same instead of telling somebody to check the network. The polls and liveness checks the device misses meanwhile, and the dropped connection, are logged as information that says the device is restarting, not as warnings. The window ends the moment the device reconnects, when the seconds run out, or immediately if the device answers with a fault a person has to fix (a rejected login, an untrusted certificate). A fault on OpenAVC's own side, such as a driver that could not set the device up or a login not saved on this system, shows on the card at once and alerts, and the window keeps running. Measure the gap on real hardware and round up; leave it unset when the control channel survives the command, as it does on a display that stays reachable in standby or a projector that reports a warming state. Validate, the Driver Builder's save, `python -m openavc.drivers.check` and the catalog refuse any other value (0, a negative number, a fraction, more than 600, text); a driver already installed with one keeps loading, with the problem shown on its Installed entry, and the platform reads its value rounded up to the whole second and held to 600, or as no restart when it is not a number above 0. Requires platform 0.34.0.
- `sleeps_device`: Optional, the id of the command that wakes the device. Set it on a command that puts the device to sleep and takes it off the network until it is woken: a display whose standby closes its control port, a computer told to shut down, hibernate or sleep. After the command runs and the device drops, the platform reports it as asleep rather than as a fault: `device.<id>.asleep` is `true`, no `offline_reason` is published (nothing counts it as an error or alerts on it), the device card and the panel say "Asleep. Power On wakes it." (with the wake command's label), and a panel control that sends the wake command stays live while every other control bound to the device greys out. The wake command must exist, set `available_offline: true` (it has to work with the device off the network, a Wake-on-LAN Power On for example) and declare `restarts_device_for` with the measured seconds the device takes to come back: after it is sent, the card says the device is waking up, and a device that has not returned in that time reads as the real fault. A device still connected 15 minutes after the sleeping command did not go to sleep, and a later drop is a fault as usual. A device that answers with a fault a person has to fix (a rejected login, an untrusted certificate) is awake, and the fault shows as itself. A fault on OpenAVC's own side, such as a driver that could not set the device up or a login not saved on this system, shows on the card and alerts while the device stays asleep: once it is fixed, the card shows "Asleep" again. Leave it unset when the control channel stays up in standby. Takes effect on platform 0.39.0; an older platform reports the device offline as before, so declaring it does not raise `min_platform_version`.
- `read_back`: Optional. Queries sent after the command, each as its own message, so its new value is read at once instead of at the next poll. See **Reading a command's value back** below. Takes effect on platform 0.39.0 and does not raise `min_platform_version`.
- `confirm`: Optional. `true`, which asks "Send <label>?", or the sentence to ask, written like `help`: `confirm: "Erases every preset and returns the unit to DHCP."`. A blank sentence asks nothing. Whoever sends the command by hand is asked first: from the device page's Send Command, a Quick Action button for it (unless the action sets its own `confirm`), the Driver Builder's Live Test, or a device audit. Macros, triggers, schedules and panel buttons send it without asking. Declare it on every command that erases or resets the device. Requires platform 0.36.0.
- `udp`: Optional. Send this command as one UDP datagram beside the driver's main transport instead of over it: a Wake-on-LAN packet to a display in standby, or a message to a signage presentation's UDP receiver. A command declares `udp` *or* `send` / `path` / `address` / `ir`, never two of them. The block and its two forms are under **Sending a UDP datagram beside the main transport** below. Requires platform 0.34.0.
- `ir`: Optional, from OpenAVC 0.42.0. Send this command as an IR code through the IR bridge port the device is bound to: `ir: { pronto: "0000 006D ...", repeat: 2 }`, the code as Pronto hex and how many times it is sent (a whole number from 1 to 50, default 1). It is for an IR driver whose codes devices do not edit; a code-set the device page's **IR Codes** editor can change goes in `default_config.ir_codes` instead (**IR devices and IR bridges** below).
- `help`: Optional description of what the command does. Shown in the Programmer IDE command testing panel, macro editor, UI builder, and used by the AI assistant to understand commands. A device audit shows it as "What it should do" when it asks whoever is testing whether the command worked, so write what the device does in words a person watching it can check ("Mutes the output channel"), and give every command one.

> **Command framing.** When a text protocol wraps every command in a fixed header and terminator, declare them once at the driver level with `command_prefix` and `command_suffix` and author bare `send` strings. For example, `command_prefix: "!1"` and `command_suffix: "\r"` turn a command whose `send` is `PWR01` into `!1PWR01\r` on the wire. Both are opt-in and byte-stream only (TCP/serial/UDP); an OSC or HTTP command is never framed, and a single command can opt out with `raw: true`. To poll a framed command, list its **name** in `polling.queries` (it runs as that command, so the frame is applied and the response is matched) rather than re-typing the framed string.
- `params`: Parameter definitions. Each key matches a `{placeholder}` in the send string, so it is a name made of letters, digits and underscores that starts with a letter or underscore. A name a placeholder cannot carry, such as `1x` or `in-1`, would never be filled in, so it is refused when the driver is saved or checked, and named on the driver's Installed entry if one is already installed. The same holds for a field of `config_schema`, `default_config` or `config_derived`. Give each a `label`, its name on every form that sends the command (with none, forms show the key made readable and validation warns), and optionally `help` describing what values are expected.

Parameter types are `string`, `integer`, `number`, `boolean`, `enum`, and `child_id`. A Python driver may also declare `file`, for a command that takes a file ([A command that takes a file, or hands one back](#a-command-that-takes-a-file-or-hands-one-back)). A `child_id` parameter targets one of the driver's declared `child_entity_types` — set `child_type` to the type name. The command picker offers a dropdown of that device's registered children, and the integer local ID is substituted into the `{placeholder}`:

```yaml
route_decoder:
  label: Route Decoder
  send: "SET DEC {decoder_id} SWITCH {encoder_id}\r"
  params:
    decoder_id: { type: child_id, child_type: decoder, required: true }
    encoder_id: { type: child_id, child_type: encoder, required: true }
```

**Wire value maps (YAML drivers).** Any command parameter may declare a `map:` translating the validated value to what the protocol wants on the wire — most useful when a `child_id`'s local ID differs from the protocol's channel number (0-based channels, letter codes). The map is applied after validation, so `min`/`max`/`enum` checks see the value the operator picked; values the map doesn't cover pass through unchanged. A value picks its entry the way a reply picks one (see [Value maps](#value-maps)). A `boolean` parameter maps with the keys `"true"` and `"false"`, for a device that wants `ON` / `OFF` or `1` / `0` rather than `True` (platform 0.37.0+; earlier platforms match only `"True"` and `"False"`). A Python driver is handed the value as picked and maps it in its own code, so a `map` in its `DRIVER_INFO` is refused when the driver is saved or checked:

```yaml
set_input_level:
  label: Set Input Level
  send: "SICL S 0000 00 NC {channel},{level} \r"
  params:
    # Children are inputs 1-6; the wire speaks channels 0-5.
    channel:
      type: child_id
      child_type: input
      required: true
      map: { "1": "0", "2": "1", "3": "2", "4": "3", "5": "4", "6": "5" }
    level: { type: integer, required: true, min: 0, max: 511 }
```

**Device numbers (platform 0.37.0+, YAML drivers).** A numeric parameter may declare the same `scale` and `offset` as the state variable it sets (see [`state_variables` entry](#state_variables-entry)). The operator enters the real value, `min` and `max` are checked against it, and the device is sent (value − `offset`) ÷ `scale`, rounded to a whole number. A matching `map:` entry wins over the conversion.

```yaml
set_gain:
  label: Set Gain
  send: "< SET {channel} AUDIO_GAIN {gain:03d} >"
  params:
    channel: { type: child_id, child_type: channel, required: true }
    # -6 dB goes out as 012.
    gain: { type: integer, required: true, min: -18, max: 42, offset: -18 }
```

**Enum labels.** An `enum` parameter's `values` entries may be plain strings or `{value, label}` pairs. The **label** is what the operator picks in the dropdown and reads in a macro; the **value** is what goes on the wire — so you label a code set once instead of defining one command per code. A caller may pass either the label or the wire value (picker, macro `$var`, or the REST/cloud API); the runtime normalizes to the value. Plain-string lists behave exactly as before.

```yaml
set_dsp:
  label: DSP Mode
  send: "LMD{mode}"
  params:
    mode:
      type: enum
      required: true
      values:
        - { value: "00", label: Stereo }
        - { value: "0f", label: Multi Channel Stereo }
        - "ff"   # a plain string is still fine (value == label)
```

**Option pickers.** Wherever the platform already knows a parameter's valid values, turn the field into a dropdown so an operator picks instead of typing a string they can misspell. Beyond `enum` (a static list) and `child_id` (live child entities), a parameter can say where its options come from. These pickers appear on every authoring surface — Send Command, Quick Actions, macro steps, and UI Builder button bindings — and stay forgiving (you can still type a value the device hasn't reported yet):

- `options_state: <key>` — a dropdown sourced from this device's state. The IDE reads `device.<id>.<key>`, whose value is a JSON-encoded list (plain strings or `{value, label}` objects), and offers it. The driver publishes the list as a state variable and keeps it current (snapshot banks, named controls, router inputs, mixer channels — anything it enumerates at runtime).
- `options_from: { param: <sibling>, source: child_schema }` — a *cascading* dropdown: the options follow another parameter's choice. With `source: child_schema`, picking a component in a sibling `child_id` parameter populates this one with that component's controls: its `control: true` variables, nothing from a component that marks its variables `control: false` and none `true` (a meter), and every variable only from one that marks none either way. This is how a "control name" follows the chosen component instead of being free-typed. A command that works on only some controls narrows the list with `types` and `units`, read from each control's own declaration: `types: [boolean]` offers only on/off controls (a toggle), `types: [number], units: [dB]` offers only levels in dB (a level step). Units are compared ignoring case, and a control with no `unit` is left out when `units` is given. Leave both off and every control is offered.
- `type_from: { param: <sibling> }` — make a parameter's *input type* follow the control chosen in a sibling cascade. The named sibling is itself an `options_from: { source: child_schema }` parameter; once a control is picked there, this parameter renders as that control's type (a number spinner with its range, a Yes/No for a boolean, etc.) instead of plain text. Until a control is picked, it stays a forgiving text box.

```yaml
recall_snapshot:
  label: Recall Snapshot
  send: "RECALL {bank}\r"
  params:
    bank: { type: string, required: true, label: Snapshot Bank, options_state: snapshot_banks }

set_component_control:
  label: Set Component Control
  params:
    component: { type: child_id, child_type: component, required: true }
    control:   { type: string, required: true, options_from: { param: component, source: child_schema } }
    value:     { type: string, required: true, type_from: { param: control } }   # follows the picked control's type

toggle_component_control:
  label: Toggle Component Control
  params:
    component: { type: child_id, child_type: component, required: true }
    control:   { type: string, required: true, options_from: { param: component, source: child_schema, types: [boolean] } }
```

**Forgiving free-text.** For a value that genuinely can't be listed, keep it a text box but constrain its shape so a typo can't silently go on the wire:

- `min` / `max` on an `integer`/`number` parameter bound the value. Out-of-range values are rejected at command time, and the IDE shows an inline error and blocks the send/save.
- `pattern` is a regex the value must fully match — a shape check for an IP, hostname, or fixed-length ID. Same enforcement, runtime and IDE.
- Leading and trailing whitespace is trimmed before the value is checked and sent. A raw passthrough parameter whose edge whitespace is part of the payload (say, a trailing line terminator) can declare `trim: false` to keep it; its `pattern` is then checked against the value with its whitespace, in the IDE as at command time. `trim: false` also lets the value carry line breaks (`\r`, `\n`) inside a longer `send` line, which any other value is refused for. A parameter that is the whole line (`send: "{command}\r"`) may carry them without it.

These rules apply to every driver format — a Python driver's declared `min`/`max`/`pattern` are enforced at command time exactly like a YAML driver's.

**A color.** A light takes a color its own way: a code, red, green and blue levels, hue and saturation, or a place on the CIE color chart. Say which with `color_form` on the parameter, and OpenAVC converts the color before the command goes to your driver. Whoever runs the command gives the color as a code, `#FF8000`, whether that is a [Color Picker](ui-builder.md#color-picker) on a panel, a macro, a script or the REST API. In the UI Builder, the light appears in a Color Picker's **Device** list, and choosing it connects the command with the color filled in. The same goes for any other command that takes a color, such as one that shows text. Where the color is not `required`, the list shows the command by its `label`.

| `color_form` | Parameter type | What your driver gets for `#FF8000` |
|--------------|----------------|--------------------------------------|
| `code` | `string` | `#FF8000` |
| `hex` | `string` | `FF8000` |
| `rgb` | `string` | `255,128,0` |
| `red`, `green`, `blue` | `integer` or `number` | A level from the parameter's `min` to its `max`: `255`, `128` and `0` for 0 to 255, `1`, `0.502` and `0` for a `number` from 0 to 1 |
| `hue`, `saturation`, `brightness` | `integer` or `number` | The same, a level from `min` to `max`: `30` for a hue from 0 to 360, `100` for a saturation from 0 to 100 |
| `cie_x`, `cie_y` | `number` | `0.543`, `0.407` |

A command that takes a color in parts declares one on each part, and all of them are given the same code. A level needs both `min` and `max`. A `pattern` on the parameter must accept the form you declare. A value that is not a color code goes through as it was given, so a level can still be sent as a number, or a color by a name the device knows. Where a command takes two colors, such as text and its background, put the main one first: the picker fills in the first.

```yaml
show_color:
  label: Show Color
  send: "COLOR {color}\r"
  params:
    color: { type: string, required: true, label: Color, color_form: hex }

set_zone_color:
  label: Set Zone Color
  send: "ZONE {zone} {red} {green} {blue}\r"
  params:
    zone:  { type: child_id, child_type: zone, required: true, label: Zone }
    red:   { type: integer, required: true, min: 0, max: 100, color_form: red }
    green: { type: integer, required: true, min: 0, max: 100, color_form: green }
    blue:  { type: integer, required: true, min: 0, max: 100, color_form: blue }
```

**The light's dimmer.** A command whose only color part is `brightness` is the light's dimmer, and a Color Picker's brightness bar runs it. Declare it on the level of the command that dims the light, and on the reading that holds the level:

```yaml
state_variables:
  zone_color: { type: string, label: Color, color_form: hex }
  zone_level: { type: integer, label: Level, min: 0, max: 100, color_form: brightness }

commands:
  set_level:
    label: Set Level
    send: "LEVEL {level}\r"
    params:
      level: { type: integer, required: true, min: 0, max: 100, label: Level, color_form: brightness }
```

Declare the reading that follows the command: the level the light was set to, not one that moves by itself while a scene plays. A device whose lights are child entities declares both the same way on the child type, and the command takes a required `child_id`. The picker then lists each light by its name.

A light with no list to choose from, such as a channel on a lighting console, takes its number as a required parameter. Give that parameter the same name in the color command and the dimmer's. The Color Picker shows one box for it under **Device**, and both commands get the number.

Declare the color the device reports too, on its [state variable](#state_variables-entry), so the picker shows the color the light has. `color_form` takes effect on OpenAVC 0.43.0. Earlier versions ignore it and run the driver as before, so it does not raise the driver's minimum version.

The Driver Builder and `python -m openavc.drivers.check` warn about a text parameter whose name ends in `color`, `colour` or `rgb`, and about a command that requires `red`, `green` and `blue` numbers, when they declare no `color_form`. The driver still works. If the device takes only names such as `red`, list them as an `enum`. If it takes a form that is not in the table, give the parameter a `pattern` for that form. Neither draws the warning.

**A unit and a secret.** Neither changes the value the device receives:

- `unit` puts a unit beside the input when the command is run (`%`, `ms`, `dB`) — worth setting wherever the number alone is ambiguous. The same key means the same thing on a state variable. A device setting takes no `unit` (the device page lists a setting by its label and value), so name the unit in the setting's label instead: `Page Volume (dB)`.
- `secret: true` masks the input, for a parameter that carries a password, PIN, or key. Use it wherever a credential would otherwise sit on screen in plain text. It goes on a `string` parameter: a PIN or code is text. Validate, the Driver Builder's save, `python -m openavc.drivers.check` and the catalog refuse it on any other type, and refuse a parameter named `password` that is not a `string`; a driver already installed with one keeps loading, with the problem shown on its Installed entry. The same key does the same job on a `config_schema` field. A parameter marked this way, or named `password`, is also kept off the project when someone saves it in a macro step or a control's action: the system keeps the value, the step holds a placeholder, and your driver receives the real value when the step runs or the action's **Test** button sends it. Your driver is never sent the placeholder itself: a command holding one the system cannot fill in, such as one copied into a parameter that is not marked, is refused before your driver sees it. A value that does not fit the parameter is refused by the parameter's name and the rule it broke, without the value, and the log shows the value as `***`. The mark is what counts: a parameter named `pin`, `token` or `stream_key` that is not marked is kept in the project as typed and shown on screen, so mark every one that carries a credential. The Driver Builder and `python -m openavc.drivers.check` warn on a text parameter or config field whose name ends in `password`, `passphrase`, `pin`, `psk`, `secret`, `api_key` or `stream_key` and is not marked. The same holds for a command a device defines in its own settings: its parameter is a secret when that command marks it or names it `password`, whatever the driver's command of the same name says.

```yaml
set_audio_delay:
  label: Set Audio Delay
  send: "DELAY {delay}\r"
  params:
    delay: { type: integer, required: true, label: Mute Time, min: 0, max: 10000, unit: ms }

login:
  label: Log In
  send: "LOGIN {password}\r"
  params:
    password: { type: string, required: true, label: Password, secret: true }
```

```yaml
connect_host:
  send: "CONNECT {host}\r"
  params:
    host:  { type: string, label: Host, pattern: '^\d{1,3}(\.\d{1,3}){3}$' }   # dotted-quad IPv4
    level: { type: integer, label: Level, min: 0, max: 100 }
```

These constraints are checked by the runtime, so they hold no matter how the command is sent (Send Command, a macro, the API). The IDE mirrors them as you author so you catch a bad value before sending.

**Declared state effects (`sets` / `query_for`).** The device simulator normally infers what a command does from its name (`power_on` sets `power`, `set_volume` sets `volume`). When a command's name doesn't line up with the state variable it affects — or a status query's text says nothing about what it returns — declare it (requires platform 0.24.0):

```yaml
set_volume:
  send: "MVL{level:02X}"
  params:
    level: { type: integer, required: true, min: 0, max: 100 }
  sets: { master_volume: "{level}" }   # param value → state variable

blank_screen:
  send: "OSDBLK1"
  sets: { video_mute: true }           # literal value

get_status:
  send: "STA?"
  query_for: power                     # the reply reports this variable
```

- `sets`: a map of state variable → value applied when the command runs in simulation. A value written as `"{param}"` takes that parameter's value (format specs in the send template are honored, so a hex-formatted `{level:02X}` decodes back to the number); anything else is a literal. Keys must name declared state variables.
- `query_for`: names the state variable the device reports in answer to this command, so the simulator replies with its current value.

On a command with exactly one `child_id` parameter, `sets` keys and `query_for` may instead name state variables **of that parameter's child type**, or a property every child has (`online`, `label`, `offline_reason`, `offline_detail`) — the simulator then applies the effect to the addressed child's own state and answers from it, and the Device Audit checks it there, so a `set_zone_level` command moves only the zone it names. Any other name still resolves against the device-level variables.

Declared semantics always beat name inference. Commands whose names already follow the conventions need nothing.

**Sending a UDP datagram beside the main transport (`udp`).** Some devices take one message on a channel other than their control link: a display in standby has closed its LAN port and only a Wake-on-LAN packet brings it back, and a signage player's presentation listens for commands on a UDP port of its own while the player is controlled over HTTP. A command with a `udp` block sends one datagram from a socket opened for the send and closed after it (requires platform 0.34.0). It needs no connection, so paired with `available_offline: true` it runs while the device is unreachable, which is the whole point of a wake. The block takes one of two forms:

```yaml
# The wake-on-LAN recipe: a power_on that works while the display is off the network.
default_config:
  mac_address: ""            # typed in for a display that has never connected
config_schema:
  mac_address: { type: string, label: MAC Address, description: "Learned on every connection; fill in to wake a display that has never connected." }
state_variables:
  mac_address: { type: string, label: MAC Address }   # the driver learns it from the device
commands:
  power_on:
    label: Power On
    available_offline: true
    udp:
      magic_packet: mac_address   # the config field; the state variable of the same name is read first
    sets: { power: true }         # so the simulated display comes on too

# A message to a presentation's UDP receiver, on a port that is a config field.
config_schema:
  udp_port: { type: integer, label: UDP Receiver Port, default: 5000 }
commands:
  send_udp_message:
    label: Send UDP Message
    udp:
      port: "{udp_port}"
      payload: "{message}"
    params:
      message: { type: string, required: true, label: Message }
```

- `magic_packet`: names the config field that holds the device's MAC address, so it can be typed in under Edit Device for a device that has never connected. Declare a state variable of the same name too and the MAC the device reports on connect is read first. Give the config field `learned_from: mac_address` as well and that MAC is saved into the device's settings, so a power-on after a server restart, while the device is off, still knows where to send. The packet (six `0xFF` bytes, then the MAC sixteen times) goes to the broadcast address *and* directly to `host`, so a switch that filters broadcast between subnets does not stop it. Port defaults to 9. A reported value that is not a MAC address (the all-zero one some devices report before they know their own) gives way to the typed one. A command run before any MAC is known, or with a typed value that is not a MAC address, sends nothing and is refused: the Programmer names the device and the field by its `label` and says where to fill it in, and a panel says the device can't be turned on until its setup is finished.
- `payload`: the datagram bytes. `{param}` and `{config}` placeholders and the `\r`, `\n`, `\xHH` escapes work exactly as in `send`. The datagram is **not** framed by `command_prefix` / `command_suffix` or `send_frame`: the side channel speaks its own protocol. `port` is required, as a number or as a `{config_field}` placeholder so it can be set per device.
- `host`: where the datagram goes. Defaults to the device's own host; a `{config_field}` works here too.
- `broadcast: true`: send the payload to 255.255.255.255 instead of `host`. A magic packet always broadcasts as well as sending to the host. A broadcast goes out through the adapter chosen under Settings > Network > **Reach devices through**, or, with **Every connected adapter**, once through each connected adapter (requires platform 0.37.0; before it, through one adapter the computer picks). While the chosen adapter isn't connected (unplugged, say), the broadcast is not sent, and the command fails saying so.

In the Driver Builder, tick **Send over UDP instead of the device connection** on the command and choose between a message and a magic packet. The Test tab's dry run shows the datagram and every address it goes to. In the simulator, a device with a `udp` command also listens for datagrams on its port: the datagram appears in the Simulator UI's protocol log, a payload runs through the same command pipeline as a line on the transport, and a magic packet applies the command's declared `sets`, so a simulated display wakes like a real one.

**Reading a command's value back (`read_back`).** `sets:` is never applied at runtime, so a value the device does not report by itself stays at its old reading until the next poll after the command. When the device's answer to a set carries no value (an acknowledgement such as `OK`), when it never reports a change back to the controller that made it, or when its document asks for each reply before the next message, list the query that reads the value under `read_back`:

```yaml
commands:
  set_volume:
    label: Set Volume
    send: "SV{level:03d}\r"         # answered "OK"
    read_back: "GV\r"               # answered "VOL035"
    params:
      level: { type: integer, required: true, label: Volume, min: 0, max: 100 }
```

- Each entry is a query, or a list of them. A command name runs that command with this one's values for its parameters, so each parameter it declares has to be a parameter of this command too. Anything else is sent the way a `polling.queries` string is: on `tcp`, `serial` and `udp` a raw protocol string (`send_frame` applies, `command_prefix` / `command_suffix` do not), on `http` a request line (`METHOD /path body`; a bare path is a GET), on `osc` an address sent with no arguments. `{param}` takes this command's parameter as it was sent (after `map:` and `scale`), and config fields work as in `send`.
- `read_back: true` reads the command itself back: an OSC command's own address with no arguments, or a GET of an HTTP command's own path (without its `query_params` or body). An HTTP API that reads with POST writes the read as a line (`POST /api/status`) or names the command that reads.
- The queries go out after the command's write (on `http`, after its response), spaced like poll lines, and the command returns without waiting for them. A device that needs each reply before the next message declares `inter_command_delay`, which spaces them from the command as it spaces every other line. None go out while `polling.when_state` holds the poll, so a command that puts a unit in standby is not followed by a query that wakes it.
- A query already waiting to go out is not queued again, so a slider dragged through many values is read back after its last value rather than once per value.
- The driver's own lines never read back: a poll entry or start-up step that names a command runs it without its `read_back`, and a command named in a `read_back` may not declare one of its own.
- Not on a `udp` or `ir` command, and not in a Python driver, which reads a value back in its own `send_command`.
- Keep the poll that reads these values. An older platform ignores `read_back` and still runs the driver, and the poll is what reads the value there.

Check on the hardware that the query answers after the set has taken effect. Some devices acknowledge a change before they make it, and a query sent with those reads the old value; leave it off those commands and say why in a comment beside each.

In the Driver Builder, tick **Reads its value back** on the command. The Test tab's dry run lists the read-back after the command's wire. The simulator answers a read-back the way it answers a poll query: one that reads what the command `sets` (exactly one variable) is answered with that variable's value, and one filled from the command's `child_id` parameter is answered for every child of that type.

#### `actions` (Quick Action buttons)

Every command appears in the device view's "Send Command" list. For a device
with many commands, promote the few an operator reaches for to prominent
one-click buttons at the top of the view. The Send Command list still shows
everything — the strip is additive.

Declare the buttons with `actions`, with per-button icon, confirmation, and visibility:

```yaml
actions:
  - id: power_on            # required, unique
    kind: command           # promotes a command (the default kind)
    icon: power             # optional lucide icon name
  - id: reboot
    kind: command
    command: reboot_device  # command to send (defaults to the action id)
    icon: rotate-ccw
    confirm: "Reboot now? The device drops offline until it restarts."
  - id: recall_preset
    kind: command
    label: Recall Preset
    params:                 # same shape as command params; opens a dialog
      preset: { type: integer, required: true, min: 1, max: 8 }
```

- `icon`: a [lucide](https://lucide.dev/icons/) icon name in kebab-case (e.g. `power`, `search`, `rotate-ccw`).
- `confirm`: `true`, which asks "Send <button label>?", or the sentence to ask. Use it for anything disruptive. A command that declares its own `confirm` asks from its button without this, worded with the button's label; `confirm: false` here turns that off for the button, and a blank sentence leaves the command's own question in place.
- `params`: the button's own input fields, in place of its command's. Give the same names as the command's parameters. What the operator enters goes to the command as it is, and the command's own parameter converts it, so `map`, `scale` and `offset` belong there; on a button's field they are refused when the driver is saved or checked.
- `availability`: `online` (default) hides the button while the device is offline; `offline` shows it only while offline; `always` ignores connection state.
- `visible_when`: show the button only when a device state condition holds — `{ key: "device.$id.alarm", operator: truthy }`, or an `{any: [...]}` / `{all: [...]}` group. `$id` resolves to the device's id. Operators: `eq, ne, gt, lt, gte, lte, truthy, falsy`, or another spelling of one: `==`, `!=`, `>`, `<`, `>=`, `<=`, `equals`, `not_equals`, and from OpenAVC 0.43.0 `equal`, `not_equal`, `greater_than`, `less_than`, `greater_or_equal`, `less_or_equal`.

Each promoted command id must name a declared command.

Promote the everyday controls: power, input, mute, level, a preset recall. A device audit lists the promoted commands first, marked **Suggested**, and asks whoever runs it to start with them, so a setup step (a device search, "add all") or anything disruptive belongs in the Send Command list instead. A promoted command that asks for a confirmation (its own `confirm` or the action's), or declares `restarts_device_for`, is not marked.

Two other kinds exist. `kind: link` opens a URL in a new tab and sends the device nothing (see [`web_ui`](#web_ui-open-web-ui-button) below). `kind: setup` is a provisioning wizard that runs while the device is offline — Python drivers only, because it needs a handler; see [Setup actions](#setup-actions-provisioning-wizards).

**Legacy form.** Older drivers may declare `quick_actions`, a flat list of command ids (`quick_actions: [power_on, power_off]`) — each becomes a button labelled by the command. It is still accepted and behaves the same at runtime, but write `actions` in new drivers; the Driver Builder shows a `quick_actions` list read-only with a one-click conversion. If an id appears in both, the `actions` entry wins.

#### `web_ui` (Open Web UI button)

Most networked devices have their own browser interface, so this is **automatic** — you usually don't declare anything. If a device answers on a web port (80, 443, or 8080), or it's an HTTP driver, the device view gets an "Open Web UI" button on its own, pointing at the right address. A device at this computer's own address (`127.0.0.1` or `localhost`, a program OpenAVC controls on the same machine) is never searched for a page, because what answers there is usually OpenAVC itself; name its page here if it has one. Set `web_ui` only to override that:

```yaml
# (nothing) — auto-detect. The button appears when a web interface is found.

web_ui: true                        # force on; button opens https://<device host>
web_ui: "http://{host}:8080/admin"  # force on with a URL template ({host}/{port}/{config_key} substituted)
web_ui: false                       # force off; no button even if a web port is open
```

The button opens the URL in a new browser tab; nothing is sent to the device. Declaring your own `kind: link` action replaces the auto-added button (use that when you want a custom label or icon). Available on platform 0.24.0 and later.

#### `responses` entry

The shorthand `set` format is recommended (cleaner, matches community driver conventions):

```yaml
# Shorthand — set state variables directly from capture groups
- match: 'In(\d+) All'
  set: { input: "$1" }

# With a value map — translate raw values to friendly names
- match: 'POWR=(\d)'
  set: { power: "$1" }
  # In the verbose format, value maps are supported:
  # mappings:
  #   - { group: 1, state: power, type: string, map: { "0": "off", "1": "on" } }
```

- `match`: A regular expression. Use capture groups `()` to extract values.
- `set`: Maps capture groups to state variables declared under `state_variables`. `"$1"` refers to the first capture group, `"$2"` to the second, etc. Literal strings without `$` set a static value. A literal `null` leaves the variable empty, the same as a device that has nothing to report (platform 0.37.0+).

A `set:` value on a `match:` rule is always one of those two — a capture reference or a static. It is **not** the place for a value map, even though the `{ group, map }` shape is what you write inside `child_set:` and on a `json: true` rule. Put a value map on a `match:` rule in the verbose `mappings:` list below; writing one under `set:` is rejected when the driver is validated.

**Verbose format** (used when you need type conversion or value maps):

```yaml
- match: 'POWR=(\d)'
  mappings:
    - { group: 1, state: power, type: string, map: { "0": "off", "1": "on" } }
```

- `mappings[].group`: Which regex capture group (1-based). `0`, or leaving it out, reads the whole text the pattern matched.
- `mappings[].state`: Which state variable to update, one declared under `state_variables`.
- `mappings[].type` (optional): How to convert the captured text: `string`, `integer`, `float`, `boolean`. Leave it out and the state variable's own declared type is used, which is normally what you want.
  A `boolean` reads `on`, `true`, `yes` and `enabled` as true and `off`, `false`, `no` and `disabled` as false, in any case and with spaces around ignored, and a number by its value (`1`, `01` and `2` are true, `0` and `00` false). Anything else leaves the variable empty rather than false, and the first time a variable gets such a word, the device's log and its errors name the word and the variable; give the rule a `map:` for the device's own word.
- `mappings[].map` (optional): A lookup table. If the captured value names a key in this object, the mapped value is used instead (see [Value maps](#value-maps) for how a value names a key). The mapped value is then converted with `type` just like an unmapped capture, so the stored state matches its declared type regardless of transport. A mapped value of `null` leaves the variable empty instead, whatever its type, so a device's "no reading" code can map straight to empty: `map: { "--": null }` (platform 0.37.0+). The same holds for a `map:` or a literal in `child_set:` and `child_list:`, on a `json: true` rule and on an OSC rule.

**One rule can use both forms.** When a response line has one field that needs a value map and several that don't, put the mapped field in `mappings:` and the plain ones in `set:` — both are applied. There is no need to rewrite the whole rule in the verbose form just because one field needs a map:

```yaml
- match: 'STATUS (\d),(\d+),([01])'
  set: { level: "$2", muted: "$3" }      # plain captures
  mappings:                               # the one field needing a map
    - { group: 1, state: mode, map: { "0": "Low", "1": "High" } }
```

If the same state variable appears in both, the `mappings:` entry wins.

Responses are checked in order. The first matching pattern wins.

**Throttling high-rate telemetry.** A response entry may declare `throttle: <seconds>` to write the rule at most once per window. The first matching frame applies at once. Frames that arrive inside the window are held, and the newest one is written when the window ends, so the last value of a burst always lands: a talker who stops moving, or a meter that comes to rest, shows where it stopped. If something else writes that variable first (a polled reply, another rule), the newer value stays. Use it on telemetry a device sends many times a second, such as audio level meters and talker or position feedback:

```yaml
- match: 'METER (\d+),(\d+)'
  throttle: 0.5            # apply at most every 0.5 s (~2 updates/sec)
  set: { meter_in: "$1", meter_out: "$2" }
```

Don't throttle ordinary command replies or state-change notices: they arrive rarely, and a throttle only delays them. Works on regex, `json: true`, and OSC address rules alike, and a rule that routes to child entities gets a window per child. From OpenAVC 0.41.0, a child the device takes off the roster takes its held frame with it, and a child added to the roster, or back on it, has its first frame written at once. Before platform 0.37.0 a frame inside the window was dropped rather than held, so the last value of a burst could stay unwritten until the next change.

**Ignoring a reading the device's current mode isn't using.** Some devices keep reporting a table that only one of their modes actually acts on. An HDMI matrix with an extracted-audio matrix is the usual case: it answers `GET OUT1 AS IN` with a stored assignment whether or not the audio ports are taking from it, so when the frame is set to keep audio with the video, that number describes nothing anyone can hear. Publish it anyway and every reader believes it — the panel names a source, an alert fires on it, a script branches on it.

A response entry may declare `only_when:` to gate the whole rule on a state condition:

```yaml
- match: '(?i:^OUT0*([1-9]\d*)\s+AS\s+IN0*([1-9]\d*)\s*$)'
  only_when: { key: examx_mode, operator: equals, value: "2" }   # 2 = independent audio matrix
  child_set:
    - { type: output, id: "$1", state: { audio_input: "$2" } }
```

A bare `key` is one of this driver's own state variables, or a key the platform keeps for every device such as `connected`. Write a full state key (`device.$id.…`, `var.…`) to read anything else; `$id` expands to the device's own id, the same as in an action's `visible_when`. The operators are `visible_when`'s, and a `{ any: [...] }` / `{ all: [...] }` group works the same way.

The condition is checked when the frame arrives, so **the value it reads has to be one this driver keeps current** — poll the mode, or parse it from the same status dump. A mode read once at connect leaves the gate stuck wherever it was.

**A value the device hasn't reported yet fails every comparison.** `equals`, `not_equals`, `gt` and the rest are all false until it arrives, so a gate on something the device reports (its model, how many zones it has) keeps its rule off until that report comes in. To keep the rule on until then, add `falsy`, which holds for a value not reported yet:

```yaml
only_when: { any: [{ key: zone_count, operator: equals, value: 4 }, { key: zone_count, operator: falsy }] }   # a four-zone unit, or not reported yet
```

`falsy` also holds for `0`, `false` and an empty string, so use it where none of those is a real reading.

A rule that doesn't apply is skipped whole: the state variable keeps whatever it last held rather than being cleared, and the frame falls through to any later rule that matches it. Works on regex, `json: true`, and OSC address rules alike.

**Reading many fields from one JSON reply.** A regex response stops at the first match, so it can't fill several state variables from a single JSON body. When a reply is a JSON object (common with HTTP/REST devices), use a `json: true` response instead — it parses the body once and applies every mapping:

```yaml
responses:
  - json: true
    set:
      in_use:      { key: inUse, type: boolean }
      sessions:    { key: sessions, type: integer }
      status_text: { key: status }                  # type taken from the state variable
      mode:        { key: video.mode, map: { "1": Extended, "2": Clone } }
```

Each `set` value is the JSON field to read: a plain key, a dot path (`video.mode`), or a `{ key, type, map, contains }` object. Write a key that is a number in quotes (`key: "0"`), and a `map` as reply value → stored value pairs; from OpenAVC 0.42.0, an unquoted number or a `map` written as a list is refused when the driver is saved or checked, and named on its Installed entry if it is already installed (the number is read as its text, the list is not read). Missing keys are left alone, and a key that lands on a list or object yields its length. A reply wrapped in a single-element array (`[{ ... }]` — some devices wrap every reply that way) is unwrapped to its object first; multi-element arrays are ambiguous and are not parsed. A reply that repeats a name keeps the values under every copy: two objects under one name are read as one, the later copy winning where both hold the same name, and any other repeat keeps its last value (platform 0.38.0 and earlier read only the last copy). You can add several `json: true` responses — they all run against every reply — and a body that isn't JSON falls through to your regex patterns. In the no-code Commands & Responses editor this is the "has a JSON field" response mode (one field per row).

A `json: true` rule also takes the verbose `mappings:` list, one `{ state, key, type, map, contains }` entry per field; the editor writes this form when one field fills two state variables. A rule with a `mappings:` list does not read its `set:`, so from OpenAVC 0.43.0 a `set:` beside one is refused when the driver is saved or checked, and named on its Installed entry if it is already installed. From OpenAVC 0.41.0, an entry with no `type` takes its state variable's declared type, as a `set` value does; before, it stored the value as text.

**A list of flags becomes one boolean per flag with `contains`.** A device that reports its warnings as an array of names (`"warnings": ["NoLink", "LowBattery"]`) gives a trigger nothing to compare against: the length says how many, not which. `contains` stores whether the value at the key holds the given entry instead of the value itself — membership for an array, a key for an object, a substring for a string — so each flag lands in its own boolean a trigger or an alert rule can watch:

```yaml
responses:
  - json: true
    set:
      no_link:       { key: warnings, contains: NoLink }
      low_battery:   { key: warnings, contains: LowBattery }
      warning_count: warnings              # the same key, read plainly: the count
```

The same spec works inside a json rule's `child_set:` state map. Pair it with a boolean state variable; the value is stored under the variable's declared type like any other mapping. Needs platform 0.34.0.

Because every json rule runs against every reply, two endpoints on the same device that reuse a field name with different meanings would cross-write each other's state — a paired peripheral's `status` landing in the main unit's power state, say. Scope such a rule with `require:` — a JSON key (or list of keys, all required) that must be present in the body before the rule applies:

```yaml
responses:
  - json: true
    require: supportedStatuses     # only the power-management reply has this
    set:
      system_status:   { key: status }
      power_mode:      { key: powerMode }
      standby_timeout: { key: standbyTimeout }
```

Rules whose mapped keys are unique across the device's replies don't need it.

**Reading something the JSON rules don't.** As soon as a `json: true` rule resolves one of its keys, the reply is finished with — your regex rules don't see it. That is right while the json rules read everything the body carries. Some devices bundle in something they don't: a reply that answers two methods at once, one accepted and one refused, carries the accepted value *and* an error envelope, and no json key reads the error. Mark the one regex rule that has to see such a body with `after_json: true`:

```yaml
responses:
  - json: true
    set:
      volume: { key: audio.out.level, type: integer }

  # The same reply can also carry {"error": [406, {"desc": "..."}]}. Only a
  # rule marked after_json is still eligible once a json rule has read it.
  - match: '"error":\[.*?(\d{3}),\{"desc":"([^"]*)"'
    after_json: true
    mappings:
      - { group: 2, state: last_error }
```

The flag changes eligibility and nothing else: the rule still has to match, still honours `only_when:` and `throttle:`, and first-match-wins still applies among the rules that are eligible. Rules without the flag keep stopping at a json rule, so adding one doesn't open the frame to the rest of the table. It only means something on a `match:` rule in a driver that has `json: true` rules; anywhere else the driver is rejected rather than quietly ignoring it. Needs platform 0.34.0.

**Reading values again when a report says they changed.** Some devices announce a change without saying what it changed to: a matrix sends one word when somebody makes a tie at its front panel, and a receiver reports that a microphone is back without its settings. `then_query:` sends queries as soon as the rule applies, so the values are read at once instead of at the next poll:

```yaml
responses:
  # "CHG": a tie was made at the front panel. Read every output's tie.
  - match: '^CHG$'
    set: {}
    then_query:
      - { each_child: output, send: "IN? {child_id}\r", query_for: input }

  # "AVAIL 2 YES": output 2 is back in service. Read its name again.
  - match: '^AVAIL (\d) YES$'
    child_set:
      - { type: output, id: "$1", state: { available: "true" } }
    then_query:
      - { send: "NAME? {child_id}\r", query_for: name }
```

Each entry takes the forms a `polling.queries` entry takes: a query string or command name, `{ send, when, when_state, query_for }`, or `{ each_child, send }` for one query per child. In an entry sent once, `{child_id}` is the id of the child the rule's `child_set` writes, and `query_for` names one of that child type's variables or a property every child has; a rule that writes no child, or children of more than one type, is rejected. The queries are spaced like poll lines, and none are sent while `polling.when_state` holds the poll. A match that arrives while the rule's queries are going out, or within 2 seconds of the last one, sends nothing more (counted per child), so a device that answers the query with a line the same rule matches is asked once; the next poll reads anything that changes inside that window. From OpenAVC 0.41.0, a child the device takes off the roster is not queried, even by queries already on their way, and a child added to the roster, or back on it, is read at once. The queries go out on every match, not only when a value changes: if a poll query's answer matches the rule (a poll that asks every output whether it is in service, in the example above), every poll sends them as well. When the device reports that value's changes by itself, ask it in `on_connect` instead of the poll. A query that reads back a value the rule has just written is rejected. Works on `match:` rules only. The simulator answers these queries the way it answers poll queries, so give each a `query_for`. Takes effect on platform 0.38.0 and does not raise `min_platform_version`: an older platform ignores `then_query` and still runs the driver, so keep the poll that reads these values, which is what reads them there.

Response patterns (and the `auth` prompt regexes) are validated when the driver loads: an invalid regex, or one with nested/overlapping quantifiers that can cause catastrophic backtracking against hostile device input (for example `(.+)+`, `(a|a)+`, `(foo|foobar)*`), is rejected and the driver won't load. Anchor and bound your patterns instead. Patterns are Python regular expressions: an inline flag such as `(?i)` and a named group written `(?P<name>...)` work, and a named group written `(?<name>...)` is rejected. The Driver Builder checks a pattern the same way a load does.

**Config values in patterns**: You can use config value placeholders like `{level_control}` in response patterns, with a format spec if you need one (`{set_id:02d}`). They are resolved when the driver connects. This is useful for protocols like QSC Q-SYS where responses include user-configured control names. The value goes in as plain text, never as regex: a control named `Gain.1 (L)` matches exactly `Gain.1 (L)`, so a name with a dot, a bracket or a plus sign needs no escaping by whoever types it. Write the regex around the placeholder, not through it: `\{unit}` or a group name built from a placeholder becomes something else once the value is in. When the driver is saved or checked, each pattern is tried with the driver's `default_config` filled in, and one that does not compile then is refused; a driver already installed with one still loads, and the pattern is named on its Installed entry.

#### Value maps

Every value map in a driver file picks its entry the same way: a reply's `map:` (in `mappings:`, a `json: true` rule's value spec, a child's `state:`), a command parameter's and a device setting's. The value looks for the key it spells exactly, then for one that differs only in case, then for one it equals as a true/false or a number (platform 0.41.0+). So a device that answers `on` matches the key `"ON"`, a JSON `true` matches the key `"true"`, and a JSON `1.0` matches the key `"1"`. Two pieces of text compare as text: the key `"01"` matches a text reply of `01`, never `1`, though a number (a JSON or OSC `1`, an integer parameter's value) matches it as a number. When two keys differ only in case and neither is spelled exactly, the one first in alphabetical order (capitals first) wins, so give them the same mapped value.

Quote every key: YAML reads bare digits as a number (`01:` arrives as 1) and a bare `on`, `off`, `yes`, `no`, `true` or `false` as a true/false. Quote a mapped value too where the variable holds text or an enum choice: a bare `on` there stores `True`, not the word `on`. A driver that leaves one unquoted is refused when it is saved or checked, and named on its Installed entry if it is already installed.

#### `on_connect` section

Commands sent once immediately after the TCP/serial connection is established, before polling starts. Use this to enable feedback modes, request initial state, or set up the device for real-time notifications. The lines are spaced the same way as poll lines (see the `polling` section).

```yaml
on_connect:
  - "NOTIFY ON\r\n"  # ask the device to push every change
```

```yaml
on_connect:
  - "GET ALL\r\n"    # request every current value
```

For **OSC** drivers, a bare address subscribes for pushes (`/subscribe`). When the connect message needs to *set* a value rather than just subscribe, use the `{address, args}` form with typed arguments — the Driver Builder shows an argument editor for each OSC step:

```yaml
on_connect:
  - "/subscribe"                                          # subscribe
  - { address: "/main/mute", args: [{ type: i, value: "0" }] }   # set a value on connect
```

Many AV devices can push state changes in real-time (volume knob turned, input switched from front panel) but only after the controller enables feedback mode. Without `on_connect`, the driver relies entirely on polling and misses changes between poll cycles.

An initial-status step can also be written as `{ send: "STATUS?\r", query_for: power }` — the same declared state pairing as a polling query — so the device simulator answers it with the named variable's current value (requires platform 0.24.0).

#### `auth` section

For Telnet-style devices that present `Username:` / `Password:` prompts before accepting commands. The handshake runs after the TCP connection is established and before `on_connect` commands are sent. Add `username` and `password` fields to `default_config` and `config_schema` so the user can enter credentials in the Add Device dialog.

The handshake reads a raw byte stream, so it is only valid on `tcp` and `serial` transports — declaring `auth` on `udp`, `http`, or `osc` is a validation error. Both `username_prompt` and `password_prompt` are required; a handshake declared without them is rejected at load time rather than silently connecting unauthenticated.

```yaml
auth:
  type: telnet_login              # only type supported today
  username_prompt: "login: "      # regex matched against incoming bytes
  password_prompt: "Password: "   # regex matched against incoming bytes
  success_pattern: "GNET> "       # optional regex; if omitted, success is assumed
  failure_pattern: "Login incorrect"  # optional regex; matches => fail fast
  username_field: username        # which config field holds the username (default: "username")
  password_field: password        # which config field holds the password (default: "password")
  skip_if_empty: true             # if true and username is blank, the handshake is skipped (default: true)
  prompt_optional: false          # true if the device may not ask at all; see below (default: false)
  timeout_seconds: 10             # seconds to wait for each prompt before failing; more than 0 (default: 10)
  line_ending: "\r\n"             # appended after username and password (default: "\r\n")
```

**How it works:**

1. The transport's frame parser is dropped to raw mode for the duration of the handshake. This lets the driver see partial prompts like `Login: ` that have no trailing newline.
2. The driver waits for `username_prompt` to appear in the incoming bytes, then sends `<username><line_ending>`.
3. It waits for `password_prompt`, then sends `<password><line_ending>`.
4. If `success_pattern` is set, the driver waits for it. Otherwise it briefly drains any post-password noise and assumes success.
5. The original frame parser is restored, then `on_connect` runs.

**A blank credential.** With `skip_if_empty` and the field it types first left blank, the driver signs in to nothing, which is right for a unit with no password set. Over TCP it still listens briefly after connecting, before it sends anything (until the device has been quiet for half a second, at most 2.5 seconds): if the device sends `username_prompt`, the connection fails as a refused login, and the device card says the device asks for a sign-in and names the blank setting (its `config_schema` label). Otherwise what the device sent meanwhile goes through the response rules as usual.

**A device that may not ask.** Some units ask for a password over the network and never on their serial port, and some have none set. With `prompt_optional: true` the driver signs in when `username_prompt` comes. When it has not come within `timeout_seconds`, the driver carries on without signing in, and what the device sent meanwhile goes through the response rules. Without it, a filled-in password fails that connection. Such a connection takes `timeout_seconds` longer to come up, so keep it a little longer than the device takes to ask. Only the first prompt can be missing: once the driver has typed a credential, each later stage has to come. A `failure_pattern` still fails the connection. Takes effect on platform 0.43.0; an earlier one ignores the field and fails the connection when the prompt never comes.

A `timeout_seconds` of 0 or less is refused when the driver is saved or checked. A driver already installed with one still loads: its Installed entry names the problem, and the sign-in waits the default 10 seconds.

**Testing against the simulator:** the auto-generated simulator mirrors the handshake. It presents the prompts, waits as long for each credential as the driver waits for each prompt, honors the declared `line_ending`, and skips authentication in the same cases the driver would (`skip_if_empty` with a blank username). With `prompt_optional` it still asks whenever a username is filled in. Its **Device asks for a sign-in (even with none set)** error mode prompts anyway, the way a unit with a password set does, to check what the device card says when the setting is left blank. It accepts any credentials except the designated bad credential: a username or password of `invalid` makes the simulator reject the login — emitting `failure_pattern` when declared, otherwise re-prompting for the username — so you can exercise the driver's auth-failure handling without real hardware.

If the device's auth scheme isn't a prompt-and-response Telnet login (for example, a `LOGIN <password>` command-style auth or JSON-RPC `login` method), `auth: type: telnet_login` does not fit and you should use a Python driver.

#### `polling` section

```json
"polling": {
  "queries": ["!\\r\\n", "V\\r\\n"]
}
```

- `queries`: Command strings sent each cycle.
- `when_state`: Optional. Polls only while the device reports a state (see `when_state:` under child polling).

A query may also be written in mapping form to carry extra semantics: `{ send: "V\r", when: enable_meters }` gates it on a config field (see `when:` under child polling), `{ send: "V\r", when_state: { standby: false } }` sends it only while the device reports a state (see `when_state:` there too), and `{ send: "V\r", query_for: volume }` names the state variable the reply reports so the device simulator answers the query with that variable's current value instead of guessing from command names (requires platform 0.24.0; `query_for` must name a declared state variable, or `<child type>.<variable>` for a list read, see `child_list:` under child entities).

The poll cadence is **not** set in the `polling` block — it comes from `default_config.poll_interval` (in seconds), which device config can override per-instance. Set `poll_interval: 0` to disable polling. A top-level `polling.interval` is inert (the runtime never reads it) and is rejected by the community-catalog build, so don't add one.

**How fast the lines go.** On `tcp` and `serial`, the lines a driver sends on its own (`on_connect`, poll lines, `then_query` and `read_back` queries, and the `liveness` probe) are spaced by `inter_command_delay` when the driver sets one, and otherwise 50 ms apart. When the device's documentation states a minimum time between commands, set `inter_command_delay` to it. A command sent from a panel or a macro waits at most for the line being sent, never for the rest of the poll. The spacing adds up: 60 poll lines take about 3 seconds at 50 ms and 30 seconds with an `inter_command_delay` of 0.5, so keep `poll_interval` well above that. On `udp` and `osc`, only `inter_command_delay` spaces the lines, except that the reply addresses an `osc` driver asks once it connects go at least 5 ms apart. On `http`, `inter_command_delay` spaces every request, poll, start-up and command alike: requests go one at a time, each that long after the previous response, so a device whose manual asks for a gap between commands gets it. Left at 0, HTTP requests are not spaced and may overlap.

A line in both `on_connect` and `polling` is sent once at connect: the first poll, which runs as soon as `on_connect` finishes, skips it, unless start-up could not send it.

**A device that answers nothing goes offline.** On `tcp`, `udp` and `osc`, a driver that polls and declares any `responses` rule is watched for silence: when three polls in a row send something and nothing at all comes back before the next one is due, the device goes offline with *Not responding* (`no_response`), and the card says whether anything answered on that connection. Anything the device sends counts as an answer, a reply no rule matches included, so a poll query only has to be something the device answers in every state (standby, warm-up, idle). After that, the reconnects keep the device offline until it answers a poll, so a device that never answers stays offline instead of reading connected for three polls of every retry. `max_missed_polls` in the device config changes the count. A poll held back by `when_state:` sends nothing and is not counted, and when it holds back the poll on one of those reconnects, the device comes online as soon as it has answered anything on the new connection (a start-up query, or the state the gate reads). The check is off for a driver with a `liveness` block (the probe decides instead), for one with no response rules, and on `serial`.

**Replies that no rule reads are reported.** On the same transports, when three polls in a row bring replies and none of them matches a `responses` rule, the log gets one warning naming the last reply, and a declared `last_error` state variable holds "Something is answering on this connection, but this driver reads none of it" until a reply is read again. When no reply ever ends with the driver's `delimiter` (a device that ends its lines with CR alone, read by a driver that frames on CR LF), both say instead that none of the replies ends the way the driver expects. The device stays connected. This is what a driver pointed at the wrong port sees (a telnet login prompt, another product's protocol). Replies a rule leaves unread on purpose, such as acknowledgements, are fine as long as something in each poll is read. A reply a rule matched counts as read even when that rule fails partway through reading it (a value too large for its declared type, for example). The failing rule is skipped, the driver's other rules still read the reply, and the log and a `device.error` event name the rule and the error, once for each rule: `Response rule "match: PWR=(\w+)" failed on a reply and was skipped: ... Check this rule in the driver.` A reply whose rule matched but could read none of its channel or zone IDs, and read nothing else, counts as unread too. It runs beside a `liveness` block too: when that block's probe then takes the device offline, the card shows the same sentence instead of saying the device stopped answering, and the warning is not repeated on each automatic reconnect.

#### `liveness` section

A `liveness` block arms a watchdog for a link that can die without the transport noticing: send a probe every `interval` seconds, expect a reply within `timeout`, and after `max_failures` misses in a row drop the connection, so the platform reconnects and the device card shows *Not responding*. The reconnects keep the device offline until it answers a probe, and each one sends the probe as soon as the connection opens. On those reconnects the probe waits up to `interval` for its reply instead of `timeout`, so a unit still starting up comes online as soon as it answers. A polled driver with response rules on `tcp`, `udp` or `osc` already goes offline when its polls stop drawing replies (see polling above). Declare `liveness` for a device you don't poll (push only), a `serial` device, one whose poll interval is too long to notice silence in time, or one that sends data on its own so steadily (metering) that silence never shows without an `expect` pattern. With a `liveness` block the probe alone decides.

```yaml
liveness:
  send: "STATUS?\r\n"      # raw protocol string, same rules as polling.queries
                           # (escape sequences, {config} substitution, terminator included);
                           # on osc transport, an OSC address (optional args: list)
  expect: "^(STATUS|ERR)"  # optional regex: only matching replies count. Without it,
                           # any data that arrives during the wait counts
  interval: 30             # seconds between probes (default 30)
  timeout: 5               # reply deadline per probe (default 5)
  max_failures: 2          # misses in a row before dropping the link (default 2)
```

- **Probe with something every unit answers however it is set up**, such as a status or version query the driver already polls (its reply also goes through the normal response rules). Never with something the integrator configured: a zone, a preset, an object address, a table row.
- **Any reply counts, an error included.** Leave `expect` off unless the device sends so much on its own that any data would hide a dead control channel. When you set it, match the error reply as well as the normal one (`^(STATUS|ERR)`, not `^STATUS`), with the whitespace the protocol allows (`"cmd"\s*:\s*"status"`, not `"cmd":"status"`).
- **The probe pauses while `polling.when_state` holds the poll** (platform 0.38.0), so a unit that any message wakes from standby can carry one: in standby no probe goes out and none is counted as missed. As with the poll, a unit switched off or unplugged in standby is not noticed until it leaves standby. After a drop for missed probes, a reconnect that finds the unit in standby comes online once it has answered anything on the new connection (on `tcp`, `udp` and `osc`; on `serial` it stays offline until it leaves standby and answers a probe). An older platform sends the probe in every state, so a driver whose poll is gated needs `min_platform_version: "0.38.0"` before it adds a `liveness` block.

Valid on `tcp`, `serial`, `udp`, and `osc`. HTTP drivers don't need it: every HTTP poll awaits its response, so missed polls take the device offline.

From OpenAVC 0.42.0, every `tcp` connection checks a link that has been quiet for a minute, so a device whose network dies (a switch, a cable, its PoE) goes offline in about 90 seconds even when nothing is sent to it. Earlier releases do this only with `tcp_keepalive: true` in `default_config`. It proves the TCP path is up, not that the device answers the protocol: something else listening on the port passes it. The replies to your polls, or a `liveness` probe, prove that. `tcp_keepalive: false` turns it off, for a device that closes its connection when the check arrives.

#### `routing` section

Optional, and only for devices that switch something. It tells OpenAVC where your driver's routing lives, so somebody building a panel can set a **Matrix** control up from the device instead of typing every port in from the manual.

You do not need it. Without it OpenAVC reads the same driver and works the routing out on its own: it looks for a child type that reports what is routed to it, then for the command that switches it. That is right for an ordinary switcher and it is how every driver behaved before this block existed. Declare it when the answer would be wrong:

- **The routing command needs a value the property name cannot supply.** One command covering six signals, told which by a `signal:` or `stream:` parameter. If nothing fills that in, the route goes out missing a required parameter and the device refuses it.
- **The device routes itself.** An AV-over-IP endpoint shows one source at a time and has no output ports to list, so there is no destination child to find.
- **Something reads like routing and is not.** A `dante_audio_source` that picks between Dante and analogue, not between encoders. Only your driver knows.

```yaml
routing:
  destination_child_type: decoder   # the ports routed TO, in your own words. Omit it
                                    # when the device itself is the destination.
  source_child_type: encoder        # the ports routed FROM. Omit it when the sources
                                    # are the routing command's own accepted values.
  command: dec_route                # the command that routes, when every plane shares one
  planes:                           # one per independently routable thing
    - label: Video                  # what to call it where somebody picks between planes
      route_property: source_video  # the property a crosspoint lights from  (required)
      params: {signal: VIDEO}       # fixed values sent with every route on this plane
    - {label: Audio, route_property: source_audio, params: {signal: AUDIO}}
    - {label: USB,   route_property: source_usb,   params: {signal: USB}}
```

`params:` can also go on the block itself, for a fixed value every plane sends. It goes out on each plane that has no `params` of its own, and its names must be ones a plane's could be: each a parameter of that plane's command and neither end of the route. From OpenAVC 0.42.0, a name that is not is refused when the driver is saved or checked, and named on its Installed entry if it is already installed.

**A destination with several planes is not one destination.** A decoder that routes video, audio, IR, RS-232, USB and CEC independently declares six planes, because each becomes its own Matrix control watching its own property. That is the case no amount of renaming reaches, and it is why this block exists in this shape.

Every plane may override any of the shared keys, for a device whose planes do not all route the same way — one command per stream rather than a selector parameter:

```yaml
routing:
  destination_child_type: rx
  source_child_type: tx
  planes:
    - {label: All Streams, route_property: source,       command: route}
    - {label: Video,       route_property: video_source, command: route_video}
    - {label: Audio,       route_property: audio_source, command: route_audio}
```

Two more keys exist for commands whose parameter names are unusual: `destination_param` and `source_param` name which parameter takes which end. Leave them out and OpenAVC works it out from the command, which is right for anything called `output`/`zone`/`decoder` or typed to the destination child type. Leave `destination_param` out **entirely** when the command addresses the device itself and takes no destination:

```yaml
routing:
  planes:                                   # no destination_child_type: this device IS
    - label: Video                          # the destination, so the matrix has one row
      route_property: video_source
      command: set_video_source
      source_param: source
```

Notes:

- **Declaring the block replaces the guess.** The planes you list are the planes offered, in your order. That is most of its value: it is the only way to stop a property that merely looks like routing from being proposed.
- **It changes nothing about how the driver runs.** No command is sent differently and no state is read differently. This is answered when somebody draws a panel.
- Every name in the block must point at something the driver declares — a child type, a state variable on it, a command, that command's parameters. The validator checks all of them and names the nearest match on a typo, because a wrong name here fails silently later: a Matrix whose crosspoints never light.
- It says where routing lives, not what the values mean. If your device accepts one vocabulary and reports another (takes `0`, reports `Mic`), the person setting the panel up is still told — that is theirs to settle, not the driver's.
- The Driver Builder has a **Routing** section on the Behavior tab where every field is a pick from what the driver already declares.
- Needs platform 0.27.0, so set `min_platform_version: "0.27.0"` when you use it.

#### `frame_parser` (advanced)

For protocols that don't use a simple delimiter, you can specify a frame parser:

```json
"frame_parser": {
  "type": "length_prefix",
  "header_size": 2,
  "header_offset": 0,
  "include_header": false
}
```

Types: `length_prefix` (reads a length header then N bytes) and `fixed_length` (messages are always N bytes). A third type, `struct_frame`, frames a push listener's dial-back notifications only (the `push` section below). For anything more complex, use a Python driver.

For `length_prefix`:

- `header_size` — bytes that hold the body length. Must be `1`, `2`, or `4`.
- `header_offset` — added to the length the header decodes to. Use a negative value (e.g. `-2`) when the length field counts the header bytes themselves, so only the body is read. Default `0`.
- `include_header` — `true` keeps the header bytes in the parsed frame; `false` (default) returns just the body.
- `length_offset` — constant bytes **before** the length field, when the length isn't the first thing on the wire. Default `0`. The `send_frame` example below puts its 4-byte length at offset 8, behind a 4-byte magic and a header-size field.
- `header_extra` — constant bytes **after** the length field, before the data (in that example, version + reserved = 4). Default `0`. The full fixed header consumed per frame is `length_offset + header_size + header_extra`.
- `length_endian` — `big` (default) or `little`. Byte order of the length field.

For `fixed_length`, set `length` to the byte count of every frame, 1 or more.

The simulator answers in the same frame, so a simulated device's replies reach the driver whole (platform 0.41.0). It writes the constant bytes before and after the length field as zero bytes, which the driver skips unread; a driver that also declares `send_frame` gets its replies in that header instead.

#### `send_frame` (advanced)

The send-side twin of `frame_parser`. Use it when a protocol wraps every command in a binary packet header whose data-length is **computed per message** — something a static `command_prefix` can't express, because the length changes with each command (a query like `POWER?` is longer than a set like `PW1`). The example is a 16-byte header: a 4-byte magic, a header-size field, a 4-byte data length, then version and reserved bytes, wrapping a text command that `command_prefix` and `command_suffix` frame as `!1…<CR>`.

```yaml
send_frame:
  type: length_prefix
  header: "ACME\x00\x00\x00\x10"     # magic + fixed header-size (16), big-endian
  length_size: 4                     # width of the computed data-length field
  length_endian: big                 # big (default) | little
  after_length: "\x01\x00\x00\x00"   # version + 3 reserved bytes, before the data
```

On the wire each command becomes `header + <computed length> + after_length + (command_prefix + send + command_suffix)`. The length is the byte length of the framed command data (e.g. `!1PW1\r` = 6). `header` and `after_length` are literal-escape byte strings (`\r`, `\n`, `\xHH`). `send_frame` applies to every byte-stream send origin — commands, raw poll/on_connect queries, the liveness probe, and device-setting writes — so a length-framed device answers all of them.

Pair it with a matching `frame_parser` to read the device's replies. Here the reply header is identical, so the parser is `length_prefix` with the 4-byte length at offset 8:

```yaml
frame_parser:
  type: length_prefix
  length_offset: 8    # skip the magic + header-size
  header_size: 4      # 4-byte length field
  header_extra: 4     # skip version + reserved
```

`command_prefix` / `command_suffix` still handle the inner framing (`!1` and `\r`); `send_frame` adds the outer packet header on top. For a serial protocol that uses the same `!1…\r` command bodies but no packet header, drop `send_frame` and keep just `command_prefix` / `command_suffix`.

#### `push` section

Most devices report state only when polled, and some push updates on the connection the driver already holds — both of those need nothing special. A `push` block is for devices that deliver notifications on a **separate channel the platform must open**. Five types are supported: `multicast` (the device sends state-change frames to a multicast group that OpenAVC joins), `sse` (the device streams updates over a Server-Sent-Events endpoint on its HTTP API), `tcp_listener` (the device dials back to a TCP port on the OpenAVC server after a registration command tells it where), `http_listener` (the device delivers notifications by posting HTTP requests — webhooks — to a callback URL OpenAVC assigns), and `udp_listener` (the device sends a UDP packet to an address and port set on the device itself, such as an SNMP agent's trap destination). A `{config_field}` template in a push block fills the way one in `send` does, format spec included: `path: "/events/zone{zone:02d}"` streams `/events/zone03` for zone 3. A format spec in a push block needs platform 0.41.0, and the catalog build does not raise `min_platform_version` for it, so set `min_platform_version: "0.41.0"` yourself.

```yaml
# UDP multicast — the device sends frames to a group OpenAVC joins:
push:
  type: multicast
  group: "{notify_group}"   # literal address, or a {config_field} the user can change
  port: "{notify_port}"
```

- `type` — `multicast`.
- `group` — the IPv4 multicast group (224.0.0.0 – 239.255.255.255), as a literal or a `{config_field}` template. Use a template with a matching `config_schema` field when the device's notification target is user-configurable, so an installer who changed it on the device can match it in OpenAVC.
- `port` — the UDP port, literal or `{config_field}` template.

```yaml
# SSE — the driver holds a GET open with Accept: text/event-stream and the
# device streams updates back. HTTP transport only:
push:
  type: sse
  path: /v2/configuration/system/status   # one path, or a list of paths
  idle_timeout: 200                        # optional, seconds
```

- `type` — `sse`.
- `path` — the event-stream URL path on the device, or a **list** of paths for devices that stream each resource separately. Literal paths start with `/`; `{config_field}` templates are allowed.
- `idle_timeout` — optional. If the stream is silent (keepalives included) for this many seconds, the connection is presumed dead and reopened. Set it above the device's keepalive interval; omit it to wait indefinitely.

Some devices open the stream **empty** and wait to be told what to send: the reply names the session it opened, and the controller subscribes that session to resources with a second request. In the example below, `GET /api/subscriptions` answers with a `Content-Location` header naming the session and an `open` event repeating it, a `PUT` of a path list to `/api/subscriptions/{id}` arms it, and a `close` event says the device ended it. Declare that handshake with a `session` block and the register commands:

```yaml
push:
  type: sse
  path: /api/subscriptions
  idle_timeout: 300
  session:
    header: Content-Location          # response header carrying the session id
    event: open                       # opening event that repeats it (fallback)
    key: sessionUUID                  # JSON key in that event's data
    pattern: "([0-9a-fA-F-]{36})$"   # optional: pick the id out of the value
    close_event: close                # the device ended the session: reopen now
  register:                           # run once the session is named, and on every reopen
    - subscribe_device
    - { command: subscribe_channel, each_child: channel }
    - { command: subscribe_meters, each_child: channel, when: enable_meters }
  unregister: end_session             # optional; runs on a graceful disconnect

commands:
  subscribe_device:
    method: PUT
    path: /api/subscriptions/{push_session}/add
    body: '["/api/device/state", "/api/device/identity"]'
  subscribe_channel:
    method: PUT
    path: /api/subscriptions/{push_session}/add
    body: '["/api/channel/{channel}"]'
    params:
      channel: { type: child_id, child_type: channel, map: { 1: 0, 2: 1 } }
  end_session:
    method: DELETE
    path: /api/subscriptions/{push_session}
```

- `session.header` — the response header on the stream's 200 reply that carries the session id. Read first.
- `session.event` + `session.key` — the opening event's type and the JSON key in its data that carries the id; the fallback when the header is missing. Declare at least one source (the header, or event + key), or both. The opening event is never fed to the response rules.
- `session.pattern` — optional regex applied to the header value and the event value: the id is the first capture group, or the whole match. Use it when the id sits inside a path; without it the whole value is the id.
- `session.close_event` — optional. When the device sends this event it has ended the session (a reboot, a password change), so the stream reopens at once, as a new session, instead of holding a dead connection until `idle_timeout`.
- `register` — the command(s) that subscribe the session, run once the session is named and again on every reopen (every reopen is a new session, and the device sends the current value of everything subscribed as soon as it is armed, so a reopen is also a free resync). One command name, or a list whose entries are a name or `{command, when, each_child}`: `when` names a config field the entry needs truthy (an integrator's opt-in switch for a meter feed, say), and `each_child` runs the command once per registered child of that type, passing the child's local id as the command's `child_id` parameter (a per-channel subscription follows the roster, so a two-channel receiver never asks for channels it does not have). Put the resources a device may refuse in their own entries: a refused registration is logged (once, until it succeeds again) and the rest still arm. The token `{push_session}` substitutes the session id into any command's path, body and headers while the session is live, and is withdrawn between sessions.
- `unregister` — optional; the command that ends the session. Runs best-effort when the device is disconnected on purpose, while `{push_session}` still resolves.

A `session` block needs a single `path`. The `register` list form, its dict entries and the `session` block need platform 0.34.0; `register` and `unregister` as single command names also work on the TCP listener shape below.

```yaml
# TCP listener — the device dials back to a port on the OpenAVC server and
# pushes framed notifications (Panasonic PTZ cameras work this way):
push:
  type: tcp_listener
  port: "{notify_port}"          # local inbound port; 0 = OS-assigned
  register: start_notifications  # command that tells the device where to dial
  unregister: stop_notifications # optional; frees the device's subscriber slot
  frame_parser:                  # how the pushed frames are parsed
    type: struct_frame
    header_reserve: 22           # reserved bytes before the length field
    length_size: 2               # 1 | 2 | 4
    length_endian: big           # big (default) | little
    length_adjust: -8            # added to the length value to get the payload size
    mid_reserve: 4               # reserved bytes between length and payload
    trailer_reserve: 24          # reserved bytes after the payload
```

- `type` — `tcp_listener`.
- `port` — the local TCP port OpenAVC listens on, as a literal (0–65535), or a `{config_field}` template so the installer can change it per device. `0` lets the operating system pick a free port — convenient, but only a fixed port can be opened in a host firewall: on a Linux install with `ufw` or `firewalld` active, OpenAVC opens a fixed push port by itself when the service next starts, and leaves a `0` port alone. Devices pointed at the same port share one listener; each device's frames are matched to it by source address.
- `register` — the name of a command that tells the device where to dial back. Reference the reserved `{listener_port}` token in the command's `path`/`send` string — it resolves to the actual bound port. The command runs right after the listener opens, and again on every reconnect, so devices whose registrations don't survive a reboot or a link cut re-arm automatically.
- `unregister` — optional; the command that cancels the registration. It runs best-effort when the device is disconnected on purpose (project reload, device removed), freeing the device's subscriber slot — dial-back devices typically allow only a handful of registered controllers.
- `frame_parser` — how the dial-back byte stream is split into notifications (it's a separate stream, so the control transport's framing doesn't apply). `struct_frame` fits the common shape above: reserved header, length field, reserved bytes, payload, reserved trailer. `length_prefix` and `fixed_length` are also accepted, with the fields the top-level `frame_parser` takes and held to the same values. Omit it to dispatch raw reads (fine for devices that send one plain-text line per connection).

```yaml
# HTTP listener — the device POSTs notifications to a callback URL OpenAVC
# assigns (webhook style, e.g. Cisco codec HttpFeedback):
push:
  type: http_listener
```

- `type` — `http_listener`. Nothing else to declare: OpenAVC builds the callback URL at connect time — the server address as the device can reach it, on the web port, with a path unique to the device. Each notification is handled in the order it arrived, and the device gets its answer once its own has been handled.
- Tell the device where to post by sending its registration command from `on_connect`. The token `{push_callback_url}` substitutes the assigned URL into command bodies, paths, and headers:

```yaml
on_connect:
  - register_feedback

commands:
  register_feedback:
    method: POST
    path: /api/register
    body: '{"url": "{push_callback_url}", "events": ["status"]}'
```

Because `on_connect` re-runs on every reconnect, the registration refreshes itself — a device that lost its registration (reboot, failed deliveries) is re-registered the moment the driver reconnects. Devices that expire registrations on their own can also include the registration command in the `polling` list as a keepalive.

```yaml
# UDP listener — the device sends a packet to an address and port set on the
# device itself, each time something changes (SNMP traps work this way):
push:
  type: udp_listener
  port: "{status_port}"   # the port set on the device as its destination
```

- `type` — `udp_listener`.
- `port` — the local UDP port OpenAVC listens on (1–65535), as a literal or a `{config_field}` template. It has to be the port the device is set to send to, so give it a `config_schema` field when the device lets the installer choose. Devices sending to the same port share one listener; each packet goes to the device it came from, matched by source address.
- Nothing registers: the person installing the device sets its destination to the OpenAVC server's address and this port, in the device's own setup (say so in `help.setup`). Keep the poll: it reads the device's state when it connects and after anything the device did not send.
- A port below 1024 (SNMP traps use 162) needs permission to listen on. The Windows, macOS, Linux service and Raspberry Pi installs have it, and so does the Docker image from 0.40.0 unless the container drops its capabilities; a source checkout run as an ordinary user on Linux does not ([Deployment](deployment.md#a-device-that-sends-to-a-udp-port) has the Docker settings). Where the server lacks it, the log says it could not listen and the device works at poll speed.
- OpenAVC takes the port for itself: if another program on the server already listens on it (an SNMP trap daemon on 162, say), the listener cannot open, the log says so, and the device works at poll speed.
- Needs platform 0.40.0 in a YAML driver: an older release refuses to load a `.avcdriver` that names it. A Python driver that declares it still runs on an older release, without the push.

A Python driver declares the same block in `DRIVER_INFO["push"]` and receives each packet in `_handle_push_datagram(data, source)`. Override that method to decode a binary packet; the default splits the packet on the driver's delimiter and feeds `on_data_received`, as for a multicast datagram. Packets reach it one at a time, in the order they arrived, as messages reach `on_data_received`: the next waits until the call before it returns.

How it behaves:

- The subscription starts as soon as the device connects — **before** `on_connect` (and any `register` command) runs, so a device whose notifications must be armed never sends a frame the platform misses. It stops when the device disconnects and re-arms automatically on reconnect.
- Everything that arrives goes through the driver's normal `responses` rules — same `match`/`set` semantics as a polled reply, nothing new to learn. A multicast or UDP-listener datagram, or a dial-back frame, carrying several messages is split on the driver's `delimiter` first; an SSE event and an HTTP-listener request body dispatch whole, exactly like an HTTP response body (pair JSON payloads with `json: true` response rules).
- Multicast frames, UDP-listener packets, dial-back connections, and HTTP-listener posts are accepted **only from the device's own address**, so two identical devices pushing the same way each update their own OpenAVC device. SSE needs no filtering — the stream rides the driver's own HTTP session, with its authentication and TLS settings.
- **Response dispatch applies only the first matching rule per body.** That bites with push: a device that pushes a small leaf-shaped body per change but is polled with one broad query returning many values will parse the push fine and drop all but one value on every poll. Poll at the same granularity the device pushes.
- A dropped SSE stream reconnects on its own with exponential backoff (1 s doubling to 30 s); a device reboot re-establishes the subscription without any user action. A stream the device refuses because the password is wrong stops instead, and the device goes offline as `auth_failed` (see **A refused password** under the HTTP transport). Dial-back and webhook devices open connections toward OpenAVC, so there is nothing to reconnect on this side — re-registration on reconnect (plus polling) covers a device that rebooted. A dial-back device that keeps one connection open does not have to dial again when the driver reconnects: on a fixed port, what it sends next reaches the driver.
- Push supplements polling; it doesn't replace it. Keep your `polling` block as the baseline resync — if the network filters multicast, an event stream drops, or a device quietly stops posting, the device still works, just at poll speed.

Many devices ship with notifications disabled and a runtime command to enable them — send it from `on_connect` (or, for dial-back devices, name it in `push.register`). If a device offers a continuous meter stream on the same channel, gate it behind a config field (substituted into the arming command) and put a `throttle:` on the meter response rule so panels get smooth readings without flooding the system.

Network requirements (worth repeating in your driver's `help.setup` text): for multicast, the device and OpenAVC must be on the same VLAN (multicast doesn't cross VLANs without a router configured for it), and switches with IGMP snooping need an IGMP querier or the group may never reach the server. For a TCP or UDP listener, the device sends **to** the OpenAVC server on the listener port — a host firewall on the server must allow that inbound port (a Linux install opens a fixed multicast or listener port in `ufw` or `firewalld` on its own, at the next service start), and the device must be able to reach the server's address. An HTTP listener works the same way but rides the existing web port: the **device connects to OpenAVC**, so a firewall rule that only allows OpenAVC → device drops the notifications, and the callback URL is plain HTTP unless the server is HTTPS-only, in which case most devices need their certificate checking relaxed to accept OpenAVC's self-signed certificate (note it in `help.setup` if your device has such a switch). SSE has no special requirements — it's an ordinary outbound HTTPS/HTTP connection to the device's existing API port, just held open. When a join fails, a port can't be bound, a stream can't connect, or a registration is rejected, nothing breaks — the driver logs the gap and polling carries on.

The simulator understands `push` too: a driver with a multicast push block emits its `simulator.notifications` templates to the group instead of the control connection; a driver with an SSE push block serves its declared event-stream paths and delivers the templates there (with a `session` block it names each subscription in the declared header and opening event, so the driver's register commands run against it and a `command_handlers` entry can answer them); a driver with a TCP-listener push block gets a real dial-back loop — the simulator recognizes the `register`/`unregister` commands (via their `{listener_port}` token), tracks subscribers, and dials each one with the templates wrapped in the declared frame container (each simulated device listens on a port of its own, so devices set to share one port each update only their own OpenAVC device); a driver with an HTTP-listener push block POSTs the templates to whatever callback URL your registration command handler captured with `register_callback(...)`; and a driver with a UDP-listener push block sends each template as one packet to the listener port its settings name, on the computer OpenAVC runs on, the way the device sends to the address set on it (each simulated device's packets reach only its own OpenAVC device, as on site). So you can watch push updates end-to-end against a simulated device in all five shapes. A Python simulator sends a packet to the listener with `send_to_listener(data, port)`, and the SNMP simulator base sends a v2c trap with `send_trap(...)`. See the [notifications section](https://github.com/open-avc/openavc-drivers/blob/main/docs/writing-simulators.md) of the simulator guide.

### Discovery

The `discovery:` block tells the matcher which network signals identify your device. Two kinds of declarations:

- **Fingerprints** identify the driver alone. One match is enough. Result state: *identified*.
- **Hints** narrow candidates. Several hints together produce a *possible* match with a candidate driver list. Result state: *possible*.

**Choosing a fingerprint type.** Most AV devices make themselves known over multicast: by announcing themselves on one of three channels, or by answering a WS-Discovery question. Pick the one your device actually uses. `mdns:` matches the device's Bonjour / Avahi service-type announcement (e.g. `_pjlink._tcp.local.`) and is the common case for projectors, displays, and networked audio gear. `ssdp:` matches the UPnP device-type URN advertised in SSDP announcements (e.g. `urn:acme-com:device:Switcher:1`) and shows up on media renderers, smart displays, and consumer-grade AV devices; when a vendor's whole product family advertises one URN, add a `model:` (or `manufacturer:` / `friendly_name:`) filter to the entry — it matches the device-description XML the scanner fetches, so each model can map to its own driver. `amx_ddp:` matches the AMXB make / model beacon many AV control-system devices emit on multicast `239.255.250.250:9131`; provide a `make` string and an optional `model_pattern` glob. `ws_discovery:` matches a type the device answers a WS-Discovery question for: a scan asks for each type a driver names, on multicast `239.255.255.250:3702`, and IP cameras and video encoders answer for the type `NetworkVideoTransmitter`. When the device doesn't announce, fall back to `tcp_probe:` or `udp_probe:` to actively send a control-port query and match the response. Reach for `python:` only when the wire format is too dynamic for the declarative blocks (multi-step handshakes, binary parsing, broadcast-then-per-host TCP follow-ups).

A driver with no `discovery:` block at all is invisible to the matcher and still installable by hand; that is the normal state for a serial device, so nothing warns about it. A block that is there but declares nothing to match on gets a warning in the server log and in the driver library's build, and so does an `oui` entry that names no prefix (it is left out).

Validate, `python -m openavc.drivers.check` and the driver catalog list every problem in the block, not just the first. A YAML driver whose block is malformed does not load. A few problems stop a driver from saving but not from loading: a `requires:` that is not a version, an empty `mdns` or `ssdp` string, a key an `mdns`, `ssdp`, `amx_ddp` or `ws_discovery` entry does not read, a `ws_discovery` type written with a prefix (`dn:NetworkVideoTransmitter`; the entry is left out), or a `hostname` pattern that is not a valid regular expression. A driver that already has one of these still loads, and the problem is shown on its entry in Installed. Inside a probe or an entry, a setting written with no value, such as `timeout_ms:` left empty, reads as not set.

The matcher is deterministic: there is no scoring. A signal either fires or it does not. Fingerprints always beat hint accumulation when both fire. When fingerprints from more than one driver fire on the same device, the Discovery card offers every one of those drivers in a dropdown and the user picks, so a probe that a sibling product also answers should expect something only your device says.

**Always declare hints alongside any fingerprint.** A fingerprint-only driver is fragile: the same device shows up via several scanner paths — an SSDP NOTIFY, an mDNS announcement, a banner-grab on the control port, or just an ARP-table sweep that captures the OUI. A driver claiming only one path silently misses the rest, even when the discovery scan already has the device's manufacturer string and hostname in evidence. Hints (`oui`, `hostname`, `port_open`, `manufacturer_alias`) cost nothing to declare and let the driver claim the device regardless of how it was found. Hints never produce *identified* on their own, but they turn an *unknown* into a *possible (candidate: <your driver>)* — strictly better, since the user gets a one-click choice.

**Cross-vendor demotion.** Some fingerprints identify a *protocol class*, not a specific vendor (a multi-vendor projector control protocol, a multi-vendor camera discovery beacon, a control-system family beacon). Drivers hosting those signals declare `cross_vendor: true` on the relevant fingerprint. When cross-vendor fingerprints are the only ones that match, the matcher consults peer drivers' hints (`oui`, `hostname`, `manufacturer_alias`, `snmp_pen`, `port_open`). The hint naming the fewest drivers decides. When several name equally few, the cross-vendor driver stays first if any of them names only it; otherwise an `oui`, `hostname`, `snmp_pen` or `manufacturer_alias` hint decides before a `port_open` one. A `port_open` hint naming only the cross-vendor driver, its own protocol's port, counts for nothing here. Each vendor-specific peer the hints name is then offered on the Discovery card:

- **It has no fingerprint of its own:** it leads, and the cross-vendor driver follows it in `alternatives`.
- **It has a fingerprint of its own that the device did not answer:** the cross-vendor driver leads, and the peer follows it.
- **Its `category` differs from the kind of equipment the device is:** the category the device reported, or, when it reported none, the cross-vendor driver's own `category` (a protocol only projectors answer says the device is a projector). It never leads, and follows the cross-vendor driver.

Among peers on the same side of the cross-vendor driver, one that lists the model the device reported among its compatible models comes first, then one of the category it reported. When a vendor-specific fingerprint also matches, its driver leads without consulting hints, even when the cross-vendor match came from an announcement or a broadcast search and yours from a `tcp_probe`. The user can pick another driver from the dropdown on the Discovery card.

If your driver targets a device that also responds to a generic cross-vendor probe, declare every brand string the firmware emits in `manufacturer_alias`. The exact string varies by vendor and model — list every variant you've seen (e.g. `["NEC", "Sharp NEC", "Sharp"]`, `["EPSON", "Seiko Epson"]`). You don't opt into the cross-vendor probe yourself — the anchor driver hosts it. Your `manufacturer_alias` is what puts your driver on the card when only the cross-vendor probe answered: first when your driver has no fingerprint of its own, after the cross-vendor driver when the device did not answer yours. A fingerprint of your own that the device answers makes your driver the identification outright.

```yaml
discovery:
  # ─── Fingerprints — any one alone identifies this driver ──────────

  mdns: "_pjlink._tcp.local."
  # OR list:
  #   mdns:
  #     - "_pjlink._tcp.local."
  #     - service: "_http._tcp.local."
  #       txt: { manufacturer: "Acme" }    # TXT-record filter

  ssdp: "urn:acme-com:device:Switcher:1"
  # OR list; entries can filter on the UPnP device description when the
  # URN is a generic one or a vendor's whole family shares it:
  #   ssdp:
  #     - device_type: "urn:acme-com:device:Switcher:1"
  #       model: "SW4"                   # exact match, case-insensitive
  #     - device_type: "urn:schemas-upnp-org:device:MediaRenderer:1"
  #       manufacturer: "Acme"           # a generic type needs a filter
  #       # also: friendly_name

  amx_ddp:
    make: "Acme"
    model_pattern: "SW*"               # optional, default "*"

  ws_discovery:
    type: "NetworkVideoTransmitter"    # the type's name, without a prefix
    namespace: "http://www.onvif.org/ver10/network/wsdl"
    cross_vendor: true                 # many makers' cameras answer for it
    # optional filters on the device's onvif://www.onvif.org/<category>/<value>
    # scopes, exact match, case-insensitive:
    #   hardware: "W-100"
    #   manufacturer: "Acme"
    #   name: "Lobby camera"

  tcp_probe:
    port: 4352
    tls: false                          # optional — TLS-wrap before send/read
                                        # for an HTTPS-only device. Default false.
    cert_subject: "CN=ACME-"            # optional — regex matched against the
                                        # device's own TLS certificate subject.
                                        # Requires tls: true. A probe with only
                                        # cert_subject matches on the cert alone.
    telnet: false                       # optional — refuse every Telnet option
                                        # the device offers, for one that waits
                                        # for its options to be answered.
    send_ascii: "%1POWR ?\r"           # exactly one of: send_ascii, send_hex,
                                        # (omit for connect-only banner read)
    expect: "%1POWR=[01]"               # exactly one of: expect (substring),
                                        # expect_regex, expect_hex
    cross_vendor: false                 # default false
    extract_manufacturer: "PJLink"      # optional — feeds manufacturer_alias path
    extract:                             # optional — free-form metadata
      model:
        regex: "model=(.+)"
        group: 1
    timeout_ms: 3000                    # optional, default 3000, max 10000

  udp_probe:
    port: 6454
    send_hex: "417274..."
    expect_regex: "ACME"
    cross_vendor: false
    extract_manufacturer: "Acme"
    timeout_ms: 2000                    # optional, default 2000 for UDP
                                        # (tcp_probe defaults to 3000), max 10000
    reply_port: 6455                    # optional: the port the answer comes
                                        # back on, when it is not the sender's

  python:
    file: ./pjlink_class1_discovery.py
    cross_vendor: true
  # Path is relative to the driver YAML. The module must export
  # `async def probe(ctx) -> None`; the companion API is under
  # "5. Discovery tab" above.

  # ─── Hints — combine to narrow candidates ─────────────────────────

  oui: ["aa:bb:cc"]                           # MAC vendor blocks
  hostname: ["^ACME-"]                        # regex patterns
  port_open: [2202]                           # vendor-specific TCP ports
  manufacturer_alias: ["NEC", "Sharp NEC"]   # case-insensitive
  snmp_pen: 17049                             # IANA Private Enterprise Number
```

| Field | Kind | Description |
|-------|------|-------------|
| `mdns` | Fingerprint | mDNS service type the device announces. Bare string or list; list entries can be `{service, txt, instance_pattern, cross_vendor}`. `txt` requires TXT-record values, for a service type many devices announce (`_http._tcp`). `instance_pattern` is a regex the service instance's name must hold a match for, searched without regard to case, for a maker that announces one service type for a whole line and puts the model in the instance name (`TesiraForte03117051`): each driver claims the type for the names it controls, and a name no driver's pattern matches identifies nothing. Two drivers may share a service type only when each entry has a filter of its own. |
| `ssdp` | Fingerprint | UPnP device-type URN announced in SSDP `ST` / `NT` headers. Bare string or list; list entries can be `{device_type, model, manufacturer, friendly_name}` — the optional fields match the device's UPnP description exactly (case-insensitive), so several drivers can share a family-wide URN. |
| `amx_ddp` | Fingerprint | AMX Device Discovery Protocol beacon match. Provide `make` (required) and optional `model_pattern` glob. |
| `ws_discovery` | Fingerprint | A WS-Discovery type the device answers for. A mapping or a list of them, each `{type, namespace, hardware, manufacturer, name, cross_vendor}`: `type` is the type's name without a prefix and `namespace` its namespace, both required. A scan asks for every type a driver names, on multicast `239.255.255.250:3702`, or each scanned address directly when the scan does not cover this computer's own network, and matches the answer on the type's name whatever prefix the device writes. The optional filters match the device's `onvif://www.onvif.org/<category>/<value>` scopes exactly (case-insensitive). |
| `tcp_probe` | Fingerprint | Connect to `port`, optionally send `send_ascii` / `send_hex`, match exactly one of `expect` (a substring) / `expect_regex` / `expect_hex` (the reply's first bytes). Optional `tls` (TLS-wrap the connection, no cert verification, for an HTTPS-only device), `telnet` (refuse every Telnet option the device offers, for one that waits for its options to be answered; see "A Telnet device that waits for an answer" below), `cert_subject` (regex matched against the device's own TLS certificate subject — requires `tls: true`, and a probe carrying only `cert_subject` identifies the device by its certificate with nothing sent), `cross_vendor`, `extract_manufacturer`, `extract` rules, `timeout_ms` (≤ 10000), `then` (a second exchange on the same connection — see "Identifying a device by what it does NOT answer" below). |
| `udp_probe` | Fingerprint | Broadcast on `port`, match the response. Same sub-fields as `tcp_probe` except `tls`, `cert_subject`, `telnet` and `then`, which need a connection; `timeout_ms` defaults to 2000 (vs 3000 for `tcp_probe`). Optional `reply_port`, for a device that answers on a fixed port (see "A device that answers on a fixed port" below). |
| `python` | Fingerprint | Sibling `<driver_id>_discovery.py` with `async def probe(ctx) -> None`. Use when the wire format needs Python (multi-step handshakes, binary parsers, broadcast-then-per-host TCP follow-ups). Sub-fields: `file` (the file beside the driver, as `./<name>` or its name alone; the name has to end in `_discovery.py`, since a scan runs no other, and a path into another folder is refused) and optional `cross_vendor`. May also be written as a bare string — `python: ./my_driver_discovery.py` — when there is nothing to say but the path. **Works the same from a Python driver's `DRIVER_INFO`**, with the path relative to the `.py` file; see the note below. |
| `oui` | Hint | MAC OUI prefixes (e.g. `["00:05:a6"]`). Drives the *possible* state and the "Unknown device, vendor: …" display. The IEEE registry says who holds a prefix: a maker whose only block is a medium (MA-M, 28-bit) or small (MA-S, 36-bit) one writes its 7 or 9 hex digits (`18:66:96:1`), since the three octets around it are split among many companies. A MAC falls in the longest prefix any driver declares. Check the holder before declaring a prefix read off a device: a network module's maker holds some device MACs, and its prefix appears on other brands' products. |
| `hostname` | Hint | Regex patterns matched against the device's reverse-DNS, NetBIOS or mDNS host name (case-insensitive; an mDNS name without `.local`). |
| `port_open` | Hint | TCP ports the device leaves open (e.g. `[1710, 4352]`). Generic web/SSH ports (22, 80, 443, 8000, 8080, 8443, 8888) are disallowed. |
| `manufacturer_alias` | Hint | Manufacturer / make strings the device returns when a scan captures one (probe response, AMX DDP `make`, ONVIF Manufacturer field, etc.). Case-insensitive exact match after whitespace strip. The device's own words count too: what a port sends on connect, and a web or SSDP server's `Server` name. There an alias matches as a whole word or phrase; one of three letters or digits only at the start of a line, and a shorter one only as a whole line. List every variant. Multiple drivers may share an alias. |
| `snmp_pen` | Hint | IANA Private Enterprise Number. |

**Keys a later release added.** Some keys and forms are read only from a later
OpenAVC release: an `ssdp` entry's `model`, `manufacturer` and `friendly_name`
from 0.23.0, `cert_subject` from 0.24.0, a probe's `then:` step from 0.32.0, an
`oui` entry written as a 7- or 9-digit block from 0.36.0, `reply_port` from
0.37.2, and `ws_discovery`, a `tcp_probe`'s `telnet` and an `mdns` entry's `instance_pattern` from 0.42.1. The published schema's description of each key names its release.
None of them raises the driver's `min_platform_version`. When the block uses
one newer than the driver's `min_platform_version`, write `requires:` in the
block, set to the newest such release:

```yaml
min_platform_version: "0.25.0"
discovery:
  requires: "0.32.0"            # the then: step below is read from 0.32.0
  tcp_probe:
    port: 5000
    send_ascii: "ID?\r"
    expect: "ACME"
    then:
      send_ascii: "BIG?\r"
      expect_silence: true
```

An older OpenAVC then installs and runs the driver and skips its discovery
hints, so a scan on it does not suggest the device; add it by hand there. The
driver catalog refuses a block that needs `requires:` and does not have it, and
a YAML driver that writes `requires:` with a `min_platform_version` below
0.23.0, since an older release refuses the key.

A probe's `tls` is read from 0.15.0, before any release reads `requires:`, and
OpenAVC 0.11.0 to 0.14 refuses a YAML driver that uses it. A YAML driver that
sets `tls` declares `min_platform_version: "0.15.0"` or later; the driver
catalog refuses one that does not. A Python driver's floor does not move: an
older release skips its discovery hints and runs it.

**Identifying a device by what it does NOT answer.** Some product families are
nested: the smaller model's command set is a strict subset of the bigger one's.
When that happens there is no question only the small model answers, so a
single send/expect pair cannot tell them apart — and a fingerprint that matches
both will confidently label every big console as the small one, which is worse
than not identifying it at all.

The discriminator in that situation runs backwards: there is a question the BIG
model answers and the small one ignores. A `then:` block expresses exactly
that. It runs as a second exchange on the same connection, only after the first
one matched:

```yaml
discovery:
  tcp_probe:
    port: 51325
    send_hex: "B0 63 00 B0 62 44 B0 60 7F"   # both models answer this
    expect_hex: "B0 63 00 B0 62 44"
    then:
      send_hex: "B0 63 00 B0 62 27 B0 60 7F" # only the bigger model has this
      expect_silence: true                    # so ours must stay quiet
      timeout_ms: 600
```

`expect_silence: true` inverts the step — the probe matches only when the
device sends nothing back. A `then:` block can instead carry its own `expect` /
`expect_regex` / `expect_hex` for a second *positive* step, in which case both
halves must match. It is `tcp_probe` only: a UDP probe is a fire-and-forget
broadcast with no connection to reuse.

A positive second step is also how to identify a device whose first answer says
nothing about it: a WebSocket server answers the upgrade with a generic `101
Switching Protocols`, and only the message sent after it gets the device's own
greeting. The probe's `extract` rules read the first reply, then the
certificate, then the second step's reply, each filling only what the ones
before it left empty, so a model or serial number that only the greeting
carries still reaches the scan's card (OpenAVC 0.37.1 and later; before that,
the device is identified with nothing extracted). A WebSocket frame a client
sends must be masked: a masking key of zeros leaves the payload readable in
`send_hex`.

Two things to keep in mind. A silence step has to spend its whole timeout
proving the negative — it cannot stop early the way a matcher can — so give it
a short `timeout_ms` rather than inheriting the probe's. And silence on the
second step never rescues a failed first step: the device still has to identify
itself positively before the absence means anything.

**A Telnet device that waits for an answer.** A Telnet server opens a session
by offering options (`ff fd 18`: "do terminal type"; `ff fb 01`: "will echo").
Most AV devices send their banner straight after, whether or not the client
answers. Some send nothing more until each offer is answered. For those, set
`telnet: true`: every option is declined the way a raw control client declines
it (`ff fc 18`, `ff fe 01`), and the read goes on until the device sends
something else:

```yaml
tcp_probe:
  port: 23
  telnet: true
  expect: "Welcome to the Acme Widget Control Server"
  timeout_ms: 5000
```

The match and every `extract` rule run on the reply with the option bytes left
out, so `expect_regex: "^\\s*Welcome"` works. A `telnet` probe always gets a
connection of its own. To ask the device something once it has greeted you, use
`then:`: a `send_ascii` on the probe itself goes out the moment the connection
opens, before the options are settled. A device can take a few seconds after
the last option to send its banner, so give the probe a `timeout_ms` that covers
it; the read does not stop early while the device has sent nothing but options.

`telnet` is read from OpenAVC 0.42.1. An earlier release skips the driver's
whole `discovery:` block, as for `reply_port` below.

**A device that answers on a fixed port.** Most devices reply to a UDP query
by sending the answer back to the port the query came from, which is where the
scan listens. Some answer by broadcasting to a fixed port of their own instead,
whoever asked. Name that port in `reply_port`:

```yaml
discovery:
  udp_probe:
    port: 40001                  # where the query goes
    send_hex: "AC 01"
    expect_hex: "AC 02"
    reply_port: 40002            # where every unit broadcasts its answer
    extract:
      # the model: the text after a type byte 09 and its length byte
      model: { regex: '\x09[\s\S]([\x20-\x7e]+)' }
```

The scan starts listening on `reply_port` before it sends the query. It listens
on every network the computer is on, because a broadcast reaches only a socket
open to all of them, and keeps only the answers from the networks it is
scanning. Two drivers may name the same reply port; each sees every answer and
keeps the ones its own `expect` matches. When another program on the computer
holds the port without sharing it, the probe is not sent and the scan says so
in its warnings; the rest of the scan runs as usual. On a Linux install with a
host firewall on, OpenAVC opens the reply port at its next service start after
a scan first reads the driver, and a scan before then names the port in its
warnings. `extract` rules read a
binary answer as text, one character per byte, so a field is captured by the
bytes around it, as above.

`reply_port` is new in OpenAVC 0.37.2. The catalog marks a driver that declares
it, and OpenAVC before 0.37.2 skips that driver's whole `discovery:` block: the
driver installs and runs, and its devices are added by their address there.

#### Validation rules

Enforced at driver-load time and mirrored at catalog-build time by `openavc-drivers/scripts/build_index.py`:

1. **`port_open` rejects generic web/SSH ports `{22, 80, 443, 8000, 8080, 8443, 8888}`** — they would match every web/SSH device. Other ports are accepted.
2. **`tcp_probe` and `udp_probe` accept exactly one of `send_ascii` / `send_hex`.** Both is an error; omitting both is allowed for TCP connect-only banner reads. A device audit has already listened to every open port by the time it runs the identification checks, so a plain-TCP probe that sends nothing, does not answer Telnet and has no `then:` step is matched against what the port said then, with no connection of its own; it connects only when the port said nothing.
3. **Probes declare exactly one of `expect` / `expect_regex` / `expect_hex`.** Required for both `tcp_probe` and `udp_probe`. Regex patterns are compiled at load time — invalid patterns fail validation.
4. **`timeout_ms` ≤ 10 000.** Hard cap.
5. **`extract_manufacturer:` is sugar for the manufacturer-alias enrichment path.** The probe runner lifts the value into the evidence response so the matcher can pick a vendor-specific peer when this driver carries `cross_vendor: true`. The value is the driver's, not the device's: a Discovery card's **Why this match?** list and a device audit say which driver named that manufacturer when its probe matched. Every driver that declares the same `manufacturer_alias` still counts it.
6. **`manufacturer_alias` is case-insensitive and de-duplicated** at parse time. Multiple drivers may declare the same alias.
7. **Fingerprint collisions raise.** Two drivers cannot claim the same fingerprint (same kind, same source ID, same TXT filter) without explicit cross-vendor framing. The signal index raises at build time.
8. **`reply_port` is `udp_probe` only.** A TCP probe's answer comes back on its own connection. **`telnet` is `tcp_probe` only**: a UDP probe has no session to negotiate.
9. **Template drivers exempt.** Drivers whose ID starts with `generic_` skip discovery validation entirely — they are project starting points, not discoverable devices.

#### A `discovery:` block in a Python driver

Everything above is written as YAML because that is where most `discovery:`
blocks live, but the block is read from a driver's definition, not from a file
format — so a **Python** driver declares the identical structure as a
`"discovery"` key in `DRIVER_INFO`, `_discovery.py` companion included:

```python
DRIVER_INFO = {
    "id": "acme_widget",
    # ...
    "discovery": {
        "mdns": "_acme._tcp.local.",
        "oui": ["00:05:a6"],
        "python": "./acme_widget_discovery.py",   # relative to THIS .py file
    },
}
```

The companion is the same `async def probe(ctx) -> None` module, and it is
installed alongside the driver the same way. The one thing to get right is the
path: it resolves relative to the driver file, so a Python driver at
`switchers/acme_widget.py` pairs with `switchers/acme_widget_discovery.py`. If
the file is missing the driver is refused at load with a message naming the
path it looked for, rather than loading into a state where the device is
theoretically matchable and never actually found.

A Python driver's block is checked by the same rules as a YAML one, and
`python -m openavc.drivers.check` and the catalog refuse the same problems. A
Python driver that is already installed still loads with a malformed block,
and the problem is shown on its entry in Installed. Its discovery hints are not
used until the block is fixed, unless the problem is one of the few above that
only stop a driver from saving.

When you bump a driver to use a new schema field your platform target may lack, set `min_platform_version` so older OpenAVC instances grey out the driver instead of trying to parse fields they don't understand.

The floor holds however the driver arrives. Browse Community greys the driver out, and importing the file by hand — an upload, a `.zip` bundle, or saving it in the Driver Builder — is refused with the version it needs and the version you are on. So a driver you download from a manufacturer's own site behaves the same as one installed from the catalog, which matters because the systems the floor protects are the ones that have not updated.

Write the floor as a release (`"0.40.0"`) or, rarely, a pre-release of one (`"0.40.0-rc1"`). A release candidate is older than its release: a system on 0.40.0-rc1 does not meet a `"0.40.0"` floor, and can install the driver once it updates to 0.40.0. The same rule applies to a discovery block's `requires:`.

You don't have to work that version out by hand. Every field that arrived in a particular release says so in its description — "Requires platform 0.23.0" — and the checks read the same annotation, so the floor is computed from the driver rather than remembered:

```bash
python -m openavc.drivers.check switchers/acme_widget.avcdriver
```

A `min_platform_version` lower than a field the driver uses is an error, and the message names the field. Declaring too low is not a style problem: the install gate believes the declaration, so the driver installs on a release that reads the file, ignores the fields it doesn't recognise, and runs wrong — a push subscription that never arms, a command whose framing is quietly dropped. Raising the floor costs something in the other direction (nobody on an older release can install the driver at all), so it's worth knowing which field is buying it.

Four floors come from something other than a field. A Python driver loads only on 0.25.0 or later, so a lower `min_platform_version` on one is an error. A serial setting in `default_config` written as a word or as decimal text (`Even` for the parity, `"9600.0"` for the baud rate) needs 0.41.0, the first release that reads it that way; write `E` and `9600` to keep the lower floor (see [Serial config fields](#serial-config-fields)). A poll, start-up, follow-up or `read_back` line on HTTP that names a method or carries a body needs 0.42.0; write a bare path or a command's name to keep the lower floor (see [HTTP polling](#http-polling)). A query whose `query_for` names `online`, `label`, `offline_reason` or `offline_detail` needs 0.43.0 when its child type does not declare that property; declare it to keep the lower floor.

CI in the community-driver repo enforces the same rules across the whole catalog before any driver enters the index, and additionally requires a `min_platform_version` on any driver that uses a field with a floor, or writes a serial setting, an HTTP request line or a `query_for` that way.

Some fields only make a driver better, and their description says "Takes effect on platform 0.38.0" instead of "Requires". They don't raise `min_platform_version`: an older platform ignores the field (it logs a warning naming the key it doesn't know) and runs the rest of the driver, so the driver stays installable there and gets the improvement once the platform is updated. Write the driver so it is correct without the field. `then_query:` and a command's `read_back:` are two: the driver still polls the values they read. A config field's `learned_from:` is another: the driver reads the reported value while it is connected, so on an older platform only the saved setting stays as the integrator picked it.

#### Protocol Declaration

The top-level `protocols` field is metadata for catalog tagging — it does **not** affect discovery matching. The matcher uses the `discovery:` block above. Declare `protocols` so the catalog can group drivers by protocol family:

```yaml
protocols: ["pjlink"]
```


**Where to find MAC prefixes:** Look at the MAC address of your device (shown in device network settings or `arp -a`). The first three octets (e.g., `00:05:a6`) identify the manufacturer. You can verify at [IEEE OUI lookup](https://standards-oui.ieee.org/).

### HTTP/REST Drivers (.avcdriver)

For devices controlled via HTTP/REST APIs (Panasonic PTZ cameras, Sony Bravia displays, Crestron DM NVX, Zoom Rooms, etc.), set `transport: http` and use HTTP-specific command fields.

HTTP commands use `method`, `path`, and `body` instead of `send`:

```yaml
# Acme PTZ Camera (HTTP CGI control)
id: acme_ptz_camera
name: Acme PTZ Camera
manufacturer: Acme
category: camera
transport: http

default_config:
  host: ""
  port: 80
  poll_interval: 5

config_schema:
  host:
    type: string
    required: true
    label: IP Address
  port:
    type: integer
    default: 80
    label: Port
  auth_type:
    type: enum
    values: ["none", "basic", "digest"]
    default: "none"
    label: Authentication
  username:
    type: string
    default: "admin"
    label: Username
  password:
    type: string
    default: ""
    label: Password
    secret: true
  verify_ssl:
    type: boolean
    default: false
    label: Verify SSL Certificate

state_variables:
  power:
    type: enum
    values: ["off", "on"]
    label: Power State
  pan:
    type: string
    label: Pan Position
  tilt:
    type: string
    label: Tilt Position

commands:
  power_on:
    label: Power On
    method: GET
    path: "/cgi-bin/ptz?cmd=power&value=1"

  power_off:
    label: Power Off
    method: GET
    path: "/cgi-bin/ptz?cmd=power&value=0"

  recall_preset:
    label: Recall Preset
    method: GET
    path: "/cgi-bin/ptz?cmd=preset&value={preset:02d}"
    params:
      preset:
        type: integer
        required: true
        label: Preset Number
        min: 1
        max: 100

  set_pan_tilt:
    label: Set Pan/Tilt
    method: GET
    path: "/cgi-bin/ptz?cmd=pantilt&pan={pan}&tilt={tilt}"
    params:
      pan:
        type: string
        required: true
        label: Pan (hex, 4 chars)
      tilt:
        type: string
        required: true
        label: Tilt (hex, 4 chars)

responses:
  # Power query response contains "power=1" (on) or "power=0" (off)
  - match: 'power=1'
    set: { power: "on" }
  - match: 'power=0'
    set: { power: "off" }

polling:
  # Cadence comes from default_config.poll_interval (5s above), not here.
  queries:
    - "/cgi-bin/ptz?cmd=power"
```

When the device answers with a JSON object instead of plain text like this, use a `json: true` response (see the `responses` entry section above) so one reply fills every state variable, rather than writing a regex per field.

#### HTTP command fields

| Field | Required | Description |
|-------|----------|-------------|
| `method` | No | HTTP method: `GET`, `POST`, `PUT`, `DELETE`. Default: `GET`. |
| `path` | Yes | URL path (appended to `http://host:port`). Supports `{param}` substitution. |
| `body` | No | Request body. Parsed as JSON when possible (Content-Type set to `application/json`); otherwise sent as raw bytes (no Content-Type unless you set one in `headers`). Supports `{param}` substitution. Used with POST/PUT. |
| `query_params` | No | Query parameters as key-value pairs. Supports `{param}` substitution. |
| `headers` | No | Custom request headers as a key-value map. Use this when the device requires a specific `Content-Type` for non-JSON bodies (e.g. `text/xml` for SOAP / Cisco RoomOS xAPI), or any other custom header. Values support `{param}` substitution. |
| `params` | No | Parameter definitions (same as TCP/serial commands). |

Example with custom headers (XML body):

```yaml
commands:
  put_xml:
    method: POST
    path: "/putxml"
    headers: { Content-Type: "text/xml" }
    body: "<Command><Audio><Volume><Set><Level>{level}</Level></Set></Volume></Audio></Command>"
    params:
      level: { type: integer, required: true, default: 50, min: 0, max: 100 }
```

#### When the device answers with an error status

The answer to an HTTP command is matched against `responses` whatever its status, so state shows what the device reports. A status of 400 or above then means the command did not finish (OpenAVC 0.41.0 and later). A 4xx (a path the device does not know, a refused password, a value it will not take, busy) reads as "The equipment could not accept the command". A 5xx reads as "The command did not finish successfully". Send Command shows the failure, a panel press says so, a macro step counts it as failed, and a command's `read_back` still runs. A device setting write answered 400 or above fails the same way, and a queued setting stays queued for the next connect. The status is in the device's log ("Command 'power_on' was answered HTTP 404"), its traffic view and the Driver Builder's Live Test, which shows the answer's body under what was received. A 2xx or 3xx is done; redirects are not followed.

Poll, `on_connect` and follow-up requests are not failed by their status: their answers are read as usual and weighed against the password (below).

#### Connection settings that are refused

Every device added on a driver starts from its `default_config`, so a connection setting there that can't be used would leave each of them offline. Validate, the Builder's save, the Code view's save, `python -m openavc.drivers.check` and the community catalog refuse one, on any transport that reads it, and name the setting and what to write:

- `timeout`, `connect_timeout`, `verify_timeout`, `inter_command_delay`, `keepalive` or `retries` that is not a number. A number written as text (`"5"`) is fine.
- `port` or `listen_port` that is not a port number.
- `delimiter` that is not text, such as `13`. Write `"\r"`.
- `default_headers` that is not a set of names and values.
- `transport` that is not one of the transports.

Leave a number out or blank to use its default, and leave `port` blank when the integrator has to enter it. A driver that already has one of these still loads, with the problem shown on its entry under Installed. Serial line settings are checked the same way (see [Serial config fields](#serial-config-fields)).

#### TCP config fields

These fields in `config_schema` (or `default_config`) are recognized by the TCP transport:

| Field | Description |
|-------|-------------|
| `host` | Device IP or hostname (required) |
| `port` | TCP port (required) |
| `ssl` | Wrap the connection in TLS (default: false). Use for a device that exposes its control port over TLS. |
| `verify_ssl` | Verify the device's TLS certificate (default: true; set false for a self-signed cert) |
| `timeout` | Connection timeout in seconds (default: 5) |
| `inter_command_delay` | Minimum seconds between sends (default: 0). Use for gear that drops back-to-back commands. Left at 0, a YAML driver's `on_connect` and poll lines still go 50 ms apart (see the `polling` section). |

`ssl` / `verify_ssl` mirror the HTTP transport's fields, so a single `transport: tcp` driver reaches a plaintext or a TLS-wrapped device just by toggling `ssl` in config — no Python `connect()` override needed.

#### Serial config fields

These fields in `default_config` are a serial device's line settings. Add Device and the Builder's Connection tab offer each one, starting at the driver's value.

| Field | Values | Default |
|-------|--------|---------|
| `port` | The serial port, such as `COM3` or `/dev/ttyUSB0` (required) | No default |
| `baudrate` | Any whole number above zero. The pickers list 1200 to 230400 and show any other rate a driver sets. | 9600 |
| `bytesize` | Data bits: 5, 6, 7 or 8 | 8 |
| `parity` | `N` (none), `E` (even), `O` (odd), `M` (mark) or `S` (space) | `N` |
| `stopbits` | 1, 1.5 or 2 | 1 |
| `flow_control` | `none`, `hardware` (RTS/CTS) or `software` (XON/XOFF) | `none` |
| `inter_command_delay` | Minimum seconds between sends (default: 0) | 0 |

Each setting reads the same wherever OpenAVC reads it. Parity and flow control may be written as the letter, the word or the other name in any capitals (`Even`, `even` and `E` are one parity; `None` is no parity; `RTS/CTS` is hardware flow control), and the numbers as numbers or as text (`"1"`, `"1.5"`). Validate, the Builder's save, `python -m openavc.drivers.check` and the community catalog refuse a value no serial port can use, such as parity `X`, a baud rate that is not a whole number or a flow control not in the list, and name the setting and what to write. A driver that already holds one still loads, with the problem shown on its entry under Installed. OpenAVC 0.40.0 and earlier read only the letter in any capitals, the short words and whole numbers, and take a flow control they don't know as `none`. So a driver whose `min_platform_version` is below 0.41.0 writes `E`, `hardware` and `9600`; the checks refuse another spelling there, and name the setting and what to write.

#### HTTP config fields

These fields in `config_schema` are recognized by the HTTP transport:

| Field | Description |
|-------|-------------|
| `host` | Device IP address (IPv4 or IPv6) or hostname (required). A URL such as `https://device.local:8443/api` also works: its scheme, port and path are used, and `port` and `ssl` are not read. OpenAVC 0.40.0 and earlier do not connect to a URL here, so a driver for the community library asks for the address and uses `port` and `ssl` |
| `port` | Port number (default: 80, or 443 when `ssl` is on) |
| `ssl` | Use HTTPS (default: false) |
| `auth_type` | `"none"`, `"basic"`, `"bearer"`, `"api_key"`, `"digest"` |
| `username` | For basic/digest auth |
| `password` | For basic/digest auth |
| `token` | For bearer auth |
| `api_key` | For API key auth |
| `api_key_header` | Header name for API key (default: `X-API-Key`) |
| `verify_ssl` | Verify HTTPS certificates (default: true, set false for self-signed) |
| `timeout` | Request timeout in seconds (default: 10) |
| `max_response_bytes` | Ceiling on the response body size in bytes (default: 33554432 / 32 MB). Raise it only for a device that legitimately returns a larger body, such as a firmware or log export. |
| `inter_command_delay` | Seconds between one response and the next request (default: 0). Above 0, requests go one at a time; a command sent meanwhile waits behind at most the request in flight. Set it to the gap the device's manual asks for between commands. |

#### HTTP polling

For HTTP drivers, polling queries, `on_connect` steps, a rule's `then_query` and a `read_back` query can be:
- **Command names**: executes that command (e.g., `"get_status"`)
- **Request lines**: the method, the path, then any body, read the same way as a command's `send:` on HTTP:
  - `"/api/status"` (no method) sends a GET of that path
  - `"POST /api/status"` sends a POST; the method can be GET, POST, PUT, DELETE, PATCH, HEAD or OPTIONS, in any case
  - `'PUT /api/subscribe {"events": true}'` sends the text after the path as the body: as JSON when it is JSON, otherwise as plain text
  - `'/api/power {"on": true}'` (a JSON body with no method) sends a POST
  - a path is ended by a space, so write a space inside a path as `%20`

From OpenAVC 0.42.0, a request line can name its method and carry a body. Earlier releases send every line that is not a command name as a GET of the whole line, so a driver for them writes a bare path or names a command.

Response text from polled endpoints is matched against `responses` patterns, same as TCP/serial.

**A refused password.** A device that answers a request with 401, 403 or 407 has refused it. Many devices lock an account, or the controller's address, after a few refused logins, so the start-up and poll requests, the connection check and the event stream (`push: {type: sse}`) stop as soon as the refusal is clearly the password's:

- A query that answered earlier on the same connection, or an event stream that opened on it, is now refused with 401 or 407: the password changed on the device. The device goes offline as `auth_failed` at once, and nothing more is sent.
- Three requests refused before any query has answered: the password is wrong. Each different query counts once; the connection check's `HEAD /` counts when it is refused with 401 or 407 (a 403 there often means only that the device has no home page), and each time the event stream is refused and tries again counts on its own, so a device whose only traffic is its event stream stops too. During start-up this fails the connection attempt.
- Every request in one poll cycle refused: `auth_failed` at the end of that cycle.

A query or event stream refused from the start while others answer is something this account may not read, and it never takes the device offline; the event stream keeps trying. The connection check's and the event stream's answers never count as the password working, because many devices serve their home page or event stream to anyone. Put a query every account can read first in `on_connect` and `polling`, so a wrong password is caught on it. After `auth_failed` the platform stops reconnecting until the device's credentials are edited or Reconnect is pressed.

#### JSON body with parameter substitution

For REST APIs that expect JSON bodies, use the `body` field. Parameter placeholders `{name}` are substituted, and literal JSON braces are preserved:

```yaml
commands:
  set_volume:
    label: Set Volume
    method: POST
    path: "/api/audio"
    body: '{"channel": "program", "level": {level}}'
    params:
      level:
        type: integer
        required: true
        min: 0
        max: 100
```

With `level=75`, this sends `POST /api/audio` with body `{"channel": "program", "level": 75}`.

### Managing Drivers via API

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/driver-definitions` | GET | List all driver definitions |
| `/api/driver-definitions/{id}` | GET | Get a single definition |
| `/api/driver-definitions` | POST | Create a new definition |
| `/api/driver-definitions/{id}` | PUT | Update a definition |
| `/api/driver-definitions/{id}` | DELETE | Delete a definition |
| `/api/driver-definitions/{id}/test-command` | POST | Test a command against live hardware |

### OSC (Open Sound Control) Drivers

For devices controlled via OSC over UDP (Behringer X32, ETC Eos, TouchDesigner, Resolume, etc.), set `transport: osc` and use OSC-specific command and response fields.

OSC commands use `address` and `args` instead of `send` (TCP/serial) or `method`/`path` (HTTP). OSC responses match by address pattern instead of regex.

#### OSC Command Format

```yaml
commands:
  set_ch1_fader:
    label: Set Channel 1 Fader
    address: "/ch/01/mix/fader"
    args:
      - type: f
        value: "{level}"
    params:
      level:
        type: number
        label: Level (0.0-1.0)

  mute_ch1:
    label: Mute Channel 1
    address: "/ch/01/mix/on"
    args:
      - type: i
        value: "0"

  query_info:
    label: Query Info
    address: "/info"
    # No args — sends address only (query)
```

Argument types: `f` (float32), `i` (int32), `s` (string), `h` (int64), `d` (float64), `T` (true), `F` (false), `N` (nil).

A `value` written without a placeholder has to be one its type can send: `f` and `d` take a number (`"1.0"` or `1.0`), `i` a number (cut to a whole one), `h` a whole number, and `s` any text; `T`, `F` and `N` carry no value of their own. A numeric argument with no value, or one like `type: f, value: abc`, is refused when the driver is saved or checked, and named on the driver's Installed entry if one is already installed. That holds for an OSC command, a setting's OSC `write`, a `liveness` probe's `args` and an `on_connect` message. A `liveness` probe whose arguments cannot be sent switches the watchdog off with one warning in the log, so the device stays connected without it.

Argument `value` strings support `{param}` substitution from the command's params and device config, including format specs — `value: "{level}"` sends the param as-is, `value: "{level:.2f}"` formats it first. Address paths substitute the same way.

#### OSC Response Format

```yaml
responses:
  - address: "/ch/01/mix/fader"
    mappings:
      - arg: 0
        state: ch1_fader
        type: float

  - address: "/ch/01/mix/on"
    mappings:
      - arg: 0
        state: ch1_mute
        type: boolean
        map:
          "0": "true"
          "1": "false"
```

Responses use `address` instead of `match`/`pattern`, and `arg` (argument index) instead of `group` (regex capture group). An OSC rule does not read `set:`; from OpenAVC 0.43.0 one is refused when the driver is saved or checked, and named on its Installed entry if it is already installed. Address patterns support `*` wildcards (e.g., `/ch/*/mix/fader`). A setting named in an address (`/ws/{workspace_id}/level`) is matched exactly as typed from OpenAVC 0.43.0, so a `*` in the setting is not a wildcard. From OpenAVC 0.42.0, a mapping with no `type` takes its state variable's declared type, as on a text rule, so an integer variable stores the number a device sends rather than its text; before, it stored the text.

#### OSC on_connect and Polling

```yaml
# on_connect: send bare addresses (no args) or dicts with args
on_connect:
  - "/subscribe"
  - "/info"

# Polling: command names or bare OSC addresses
# (cadence is default_config.poll_interval, not an interval key here)
polling:
  queries:
    - "renew_subscription"
```

Once the `on_connect` steps have gone, the platform also asks every reply address in `responses` that has no wildcard, by sending it with no arguments, so the state is filled in on connect. It does this only for a driver that declares `on_connect`: without start-up steps the state fills in from the polls and from what the device sends. `polling.when_state` holds these back as it holds a poll.

#### Connection Verification

When connecting, the platform sends an OSC `/info` query to verify the device is reachable. It is not sent while `polling.when_state` holds the poll back (since 0.37.1). If your device doesn't respond to `/info`, add `verify_timeout: 0` to `default_config` to skip the check:

```yaml
default_config:
  host: ""
  port: 8000
  verify_timeout: 0
```

After that, a driver that polls, has any `responses` rule and has no `liveness` block goes offline (`no_response`) when three polls in a row get no reply, and stays offline through the reconnects until it answers a poll (see the `polling` section).

#### Listen Port

Most OSC devices reply to the sender's port (set `listen_port: 0`, the default). Some devices send feedback to a separate port. Set `listen_port` in the config if your device documentation specifies one, and the device's control port as `port` in `default_config`.

#### Extracting a value from a JSON reply (`json_path`)

Some OSC devices answer with the useful value inside JSON: the reply has a
single string argument holding something like
`{"status":"ok","data":"Intro Music"}`. Add `json_path` to a mapping to parse
that string and pull out the value before it is coerced and stored:

```yaml
responses:
  # The string arg is JSON; take its "data" field.
  - address: "/status/clip/name"
    mappings:
      - arg: 0
        json_path: data
        state: current_clip
        type: string
```

`json_path` is a dot-separated path of object keys and integer list indices:
`data`, `data.name`, `data.0`. If the path lands on an array or object, its
**length** is used — so a `boolean` state becomes "is there anything?" and an
`integer` state becomes the count:

```yaml
  # data is a JSON array of playing clips; boolean-coerces to "anything playing?"
  - address: "/status/playing"
    mappings:
      - arg: 0
        json_path: data
        state: is_playing
        type: boolean
```

If the argument isn't valid JSON, or the path doesn't resolve, the mapping is
skipped (the existing state is left untouched) rather than storing a wrong
value. Omit `json_path` for the normal behavior — the argument is read directly
by its OSC type. `json_path` also works on regex/text responses (TCP/HTTP), where
it is applied to the captured group.

#### OSC over TCP (SLIP framing)

Some OSC devices accept OSC over **TCP** as well as UDP. TCP is the reliable
path when replies are large (a long list in one reply) or delivery matters. Add a
`transport_mode` config field; when it is `tcp`, the platform frames OSC with
SLIP (RFC 1055) over a TCP connection and replies arrive on the same socket
(`listen_port` is not used in TCP mode):

```yaml
config_schema:
  transport_mode:
    type: enum
    values: [udp, tcp]
    default: udp
    label: Transport
default_config:
  transport_mode: udp
```

UDP is the default, so OSC drivers that don't declare `transport_mode` are
unaffected.

#### Derived config values (`config_derived`)

`config_derived` computes extra config values from other config fields. The
classic use is an **optional address prefix**, for a device whose messages are
either global (`/play`) or scoped to one zone (`/zone/<name>/play`). Expose one
friendly `zone` field and derive the prefix:

```yaml
config_derived:
  zone_prefix: "/zone/{zone}"       # "" when zone is blank

commands:
  play:
    label: Play
    address: "{zone_prefix}/play"   # "/play", or "/zone/<name>/play"
```

Each entry is a template substituted from config. If **any** `{field}` it
references is empty or missing, the whole derived value becomes `""` — so the
optional segment simply disappears. Derived values are computed when the device
connects and are visible to every command address, `on_connect` entry, response
address, and poll query, exactly like a real config field.

---

### Multi-transport drivers and bridges

Some text protocols run identically over the network and over RS-232. If yours does, add a `transports` list so the same driver can connect either way:

```yaml
transport: tcp          # the default medium
transports: [tcp, serial]
```

A device using this driver then shows a connection picker (`Network (IP)`, `Direct serial`, `Through a bridge`) in its Connection settings. Only declare `transports` when the command and response strings are byte-for-byte identical across the listed media. If they differ, ship separate drivers instead.

A YAML driver can list `tcp`, `serial`, `udp`, `http` and `osc`. A Python driver can also list `ssh`, `mqtt`, `snmp` and `gpio` in `DRIVER_INFO["transports"]`, and its own code can handle what differs between them. A name that is none of these is refused.

In simulation, a device is served the transport it picked, not the driver's default (OpenAVC 0.41.0 and later): a device on a `[tcp, udp]` driver set to UDP gets a UDP simulator. A serial pick is simulated over TCP, as every serial device is.

`transport` names one transport. Written as `null`, left blank or as a word that is none of them, Validate and the Driver Builder's save refuse the file with a sentence naming the transports a YAML driver can use. A file already installed with a null or blank transport still loads and connects over TCP, and its Installed entry says why it would be refused. A Python driver's `DRIVER_INFO["transport"]` is held to the same rule, against every transport a Python driver can use.

A **bridge** is a device that other devices connect through, such as a serial-to-Ethernet adapter. A bridge driver declares the typed ports it exposes:

```yaml
bridge:
  ports:
    - id: "serial:1"
      kind: serial            # serial, ir, or relay
      passthrough_port: 4999  # serial: the TCP port that pipes this line
      label: "RS-232 Port 1"
```

`ports` is a list even with one port, and `default_config` is a mapping. From OpenAVC 0.42.0 a Python driver's `DRIVER_INFO` is held to the same shapes, refused by `python -m openavc.drivers.check` and the Code view's save and named on its Installed entry if it is already installed.

A downstream device binds to a bridge from its own Connection settings (choose `Through a bridge`, then pick the bridge and port). For a serial port, the platform routes the downstream over the bridge's pass-through with no extra code. Pushing baud and parity to the hardware needs a Python driver that overrides `prepare_bridge_port` (see Method 3). The settings it is handed are read the way the device's own connection reads them: `parity` as one letter, `flow_control` as `none`, `hardware` or `software`, and the numbers as numbers, however the device's settings spell them (OpenAVC 0.40.0 and earlier hand them on as written). A setting OpenAVC cannot read is handed on as written, for the bridge to refuse. Make that method idempotent: the platform calls it before a bound device connects, and again for every bound port whenever the bridge reconnects, so a bridge that was power-cycled sets its ports back up by itself. The second call can arrive while the bound device is already connected through the pass-through, so use the bridge's own command connection rather than anything that disturbs the data path. When the port cannot take a setting's value (stop bits of 1.5 on a port that takes 1 or 2), raise `ConnectionFaultError("<what the port takes>", code="invalid_config")` from `openavc.core.connection_fault`. From OpenAVC 0.42.0, the bound device is then not dialled at the bridge's old settings: it reads offline with your sentence until its settings change or someone presses Reconnect, and a bound device already connected when the bridge comes back refusing goes offline the same way. Any other failure (the bridge not answering, a read that failed) is logged and the device connects anyway, so raise that code only for a value the port refuses. The Global Cache iTach IP2SL driver in the community library is a complete example.

### IR devices and IR bridges

An **IR device** is controlled by an infrared remote through an IR bridge. It has no address of its own, so it uses `transport: bridge` and sets `ir_codes: true`. Its commands are a code-set: a map of named codes stored as vendor-neutral **Pronto hex** plus a per-command repeat. Each code becomes a device command, so panel buttons and macros bind to it normally.

A code's `repeat` is how many times it is sent: a whole number from 1 to 50, 1 when left out. A code's `label` is the command's name as people see it, and defaults to the code's name. A device whose saved code has a repeat outside that range (written by hand, or saved by an older release) still runs: OpenAVC sends the nearest number the range allows, rounding a fraction down, and the device page lists the code. A code with no Pronto text cannot be sent, so the device page lists it too. From OpenAVC 0.42.0, the driver checker refuses a shipped code like either, and the AI Assistant is refused one, naming the code.

A driver on `transport: bridge` has no connection of its own, so each of its commands sends an IR code (an `ir:` block) or a `udp:` datagram, and it has no `polling.queries`. From OpenAVC 0.42.0 the checker refuses a `send`, HTTP or OSC command or a poll query on it, and warns when an `ir_codes: true` driver is on any other transport.

The built-in **IR Device** (`generic_ir`) is authored per-device in the device page's **IR Codes** editor (learn from a remote, paste Pronto, type a raw code, or search a database). To publish a ready-made code-set as a community driver, use the same shape and ship the codes in `default_config.ir_codes`:

```yaml
id: brandx_tv_ir
name: BrandX TV (IR)
manufacturer: BrandX
category: display
transport: bridge         # no address of its own; emits through a bridge
ir_codes: true            # shows the IR Codes editor; codes become commands
default_config:
  ir_codes:
    power_on: { label: "Power On",    pronto: "0000 006D 0000 0022 ...", repeat: 1 }
    vol_up:   { label: "Volume Up",   pronto: "0000 006D 0000 0022 ...", repeat: 2 }
    hdmi1:    { label: "Input HDMI1", pronto: "0000 006D 0000 0022 ...", repeat: 1 }
```

In the Driver Builder, tick **IR code-set device** on the General tab and the **IR Codes** list appears under it: add a code, give it a command name and a label, and paste its Pronto hex and repeat. Each device of the driver starts with these codes, and its own code of the same name replaces one.

An **IR bridge** declares `kind: ir` ports. Unlike a serial port, an IR port has no transparent pipe, so it needs a Python driver that emits and (optionally) learns: override `bridge_emit` to convert a Pronto code to the hardware's wire format and send it, and the `bridge_learn_*` methods plus `can_learn` to capture codes from a remote. Use `openavc.transport.ir_codec` for the Pronto step. The Global Cache iTach IP2IR driver is a complete example.

## Method 3: Python Driver

Python drivers give you full control. Use this method when:

- The device uses a **binary protocol** (bytes, checksums, length headers).
- The device's authentication scheme isn't a Telnet-style `Username:` / `Password:` prompt handshake. (Prompt-driven Telnet auth is supported declaratively via the `.avcdriver` `auth` section — use that first. Python is needed for `LOGIN <password>` command-style auth, JSON-RPC login, OAuth, challenge-response, etc.)
- You need **complex state logic** that can't be expressed as regex patterns.
- The device uses a **non-standard transport** (UDP, HTTP, etc.).
- The device must be **provisioned before it will connect** — e.g. a control interface that ships switched off. A Python driver can declare a setup action (a Quick Action with `kind: "setup"`) and implement `run_setup_action`, a wizard that runs while the device is offline, talks to the device over its own connection, and can rewrite the device config and reconnect when done. See [Setup actions](#setup-actions-provisioning-wizards) below.

### What a Python driver may import

A Python driver, its simulator and its discovery companion may import Python's standard library and the packages OpenAVC installs for drivers, by import name: `httpx`, `httpcore`, `websockets`, `aiohttp`, `defusedxml`, `cryptography`, `Cryptodome`, `yaml`, `serial`, `serial_asyncio`, `gmqtt`, `croniter`, `ifaddr`, `psutil`, `pydantic`, `packaging`, `certifi`, `tzdata`, `bacpypes3`, `xknx`, `pyzipper`, and `openavc` itself. Every install type holds all of them, the Windows installer and the macOS app included, except `tkinter`, `unittest` and the other modules no build ships, and a module that exists on one operating system only. Releases up to 0.42.1 are the exception: their Windows installer and macOS app hold only the parts of the standard library the platform itself uses, and not the same parts (the macOS app has `plistlib`, the Windows installer does not), so the community library holds each driver to what every release it is offered to holds.

### Minimal Example: Simple TCP Device

If your device uses a text protocol over TCP with `\r` delimiters, you can rely on the auto-transport system and only implement `send_command()`:

```python
# openavc/drivers/my_switcher.py

from openavc.drivers.base import BaseDriver
from typing import Any


class MySwitcherDriver(BaseDriver):
    """Controls my custom video switcher."""

    DRIVER_INFO = {
        "id": "my_switcher",
        "name": "My Video Switcher",
        "manufacturer": "Custom",
        "category": "switcher",
        "version": "1.0.0",
        "author": "Your Name",
        "description": "Controls my custom switcher via TCP.",
        "transport": "tcp",
        "default_config": {
            "host": "",
            "port": 23,
            "poll_interval": 15,
        },
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 23, "label": "Port"},
            "poll_interval": {"type": "integer", "default": 15, "label": "Poll Interval (sec)"},
        },
        "state_variables": {
            "input": {"type": "integer", "label": "Current Input"},
        },
        "commands": {
            "set_input": {
                "label": "Set Input",
                "params": {
                    "input": {"type": "integer", "required": True},
                },
            },
            "query_input": {"label": "Query Input", "params": {}},
        },
    }

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> Any:
        params = params or {}
        if not self.transport or not self.transport.connected:
            raise ConnectionError(f"[{self.device_id}] Not connected")

        match command:
            case "set_input":
                input_num = params.get("input", 1)
                await self.transport.send(f"{input_num}!\r".encode())
            case "query_input":
                await self.transport.send(b"!\r")

    async def on_data_received(self, data: bytes) -> None:
        text = data.decode("ascii", errors="ignore").strip()
        # Parse "In3 All" style responses
        if text.startswith("In") and "All" in text:
            try:
                input_num = int(text[2:].split()[0])
                self.set_state("input", input_num)
            except ValueError:
                pass

    async def poll(self) -> None:
        if self.transport and self.transport.connected:
            await self.transport.send(b"!\r")
```

**What's happening here**:
- `connect()` and `disconnect()` are **not defined**. The base class handles them automatically using `DRIVER_INFO["transport"]` and the device config.
- The default delimiter (`\r`) is used for message framing.
- Polling is started automatically if `poll_interval > 0` in the device config.
- `on_data_received()` is called with complete, delimiter-stripped messages, one at a time and in the order they arrived: the next message waits until the call before it returns, even when that call awaits a send (an acknowledgement, a telnet option refusal). So never await, inside `on_data_received`, something that only a later message would bring, such as a reply your own receive path resolves; that later message waits behind the call and never arrives. Await replies in your command code instead (see "What `send_and_wait` actually gives you" below). When the connection closes (the device drops, is disconnected or removed, or its settings change), the messages still waiting are dropped, and a call still awaiting is cancelled there: what it would have written after that await is not written. A call that closes the connection itself (it calls `disconnect()`) is left to finish.
- `set_state("input", 3)` writes to `device.<device_id>.input` in the state store.
- **All sent and received data is automatically logged** in the device log. No logging code needed. See "Device Log" below.

**One driver class to a file.** The driver is the class that derives from `BaseDriver` (directly or through another class in the file) and whose `DRIVER_INFO` has an `id`. When a file defines more than one such class, the first by class name is the driver, and a subclass that sets no `DRIVER_INFO` of its own uses its parent's. The server, `python -m openavc.drivers.check`, the catalog and the Code view all read the same class, so keep shared code in a base class with no `id` or in a module-level helper.

The class must define `send_command`. OpenAVC does not load one that leaves it out: the file's row in the Code view names the missing method, and an import or an install is refused with the same message. `python -m openavc.drivers.check` reads the file without running it, so it does not report this.

### SSH Drivers (Python)

A device whose control surface is a command line reached over **SSH** (a managed switch, some video bars and headends) uses `"transport": "ssh"` in a Python driver's `DRIVER_INFO`. Like MQTT and SNMP it is Python-only. The platform opens the session with the computer's own OpenSSH client and hands the driver a byte stream: bytes from the device arrive at `on_data_received()`, and `self.transport.send()` writes to the session, the same as a TCP connection. Framing on the device's prompt, paging and any enable step are the driver's job, usually in `_post_connect()`.

The connection reads these keys from the device's config (declare the ones the integrator should see in `CONFIG_SCHEMA`):

| Key | Meaning |
|---|---|
| `host`, `port` | The device's address; `port` defaults to 22. |
| `username` | The account to sign in with. Required. |
| `ssh_auth_method` | `"key"` (the default) or `"password"`. |
| `password` | The account's password, for password sign-in. |
| `key_path` | A private key file on the OpenAVC server. Leave it blank to sign in with OpenAVC's own key, which the device page shows under **OpenAVC SSH key** for the integrator to add to the device's account. |
| `host_key_policy` | `"accept-new"` (the default: remember a device's host key the first time, refuse a changed one), `"strict"`, or `"off"`. |
| `extra_ssh_options` | Further OpenSSH `-o` options for this device as `Key=Value`: a list, or text with one per line. Connection settings only (the algorithm lists, timeouts, keep-alives and sign-in choices); any other keyword, such as `ProxyCommand`, stops the connection with an `invalid_config` reason. Every SSH device is offered an **SSH options** field for it in Edit Device, so declare it only to word it differently. |
| `ssh_legacy_algorithms` | `true` (the default) also offers the older algorithms some AV gear still requires. |

### MQTT Drivers (Python)

Some devices are controlled over **MQTT** — they run (or connect to) an MQTT broker, and you control them by publishing to command topics and subscribing to status topics. Examples: TVs with an embedded broker, building-management gateways, IoT bridges.

MQTT is a **Python-only transport** (like SSH). It isn't offered in the Driver Builder or `.avcdriver` files, because topic-based pub/sub doesn't map onto the request/response shape those use. Set `"transport": "mqtt"` in a Python driver's `DRIVER_INFO` and the platform builds the connection for you.

Because MQTT is pub/sub rather than a single byte stream, inbound messages arrive **topic-tagged**: override `on_mqtt_message(topic, payload)` instead of `on_data_received(data)`, and subscribe to the topics you care about in `_post_connect()` (which also runs again after a reconnect).

```python
from openavc.drivers.base import BaseDriver


class MyMqttDeviceDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "my_mqtt_device",
        "name": "My MQTT Device",
        "manufacturer": "Custom",
        "category": "display",
        "version": "1.0.0",
        "author": "Your Name",
        "description": "Controls a device over MQTT.",
        "transport": "mqtt",
        "default_config": {
            "host": "",
            "port": 1883,
            "username": "",
            "password": "",
            # TLS (optional): ssl + verify_ssl mirror the TCP/HTTP transports.
            # client_cert / client_key are paths for devices that require a
            # client certificate. mqtt_version defaults to "3.1.1" ("5.0" opt-in).
            "ssl": False,
            "verify_ssl": True,
        },
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 1883, "label": "Port"},
        },
        "state_variables": {"power": {"type": "boolean", "label": "Power"}},
        "commands": {"power_on": {"label": "Power On", "params": {}}},
    }

    async def _post_connect(self) -> None:
        # Transport is open here. Subscribe to status topics.
        await self.transport.subscribe("device/+/status")

    async def on_mqtt_message(self, topic: str, payload: bytes) -> None:
        if topic.endswith("/status"):
            self.set_state("power", payload == b"on")

    async def send_command(self, command, params=None):
        if command == "power_on":
            await self.transport.publish("device/cmd/power", "on")
```

The transport exposes `await self.transport.publish(topic, payload)`, `await self.transport.subscribe(topic)`, and `await self.transport.unsubscribe(topic)`. Recognized config keys: `host`, `port`, `username`, `password`, `client_id`, `ssl` (alias `use_tls`), `verify_ssl`, `client_cert`, `client_key`, `ca_cert`, `ciphers`, `keepalive`, and `mqtt_version`. When `verify_ssl` is off, the transport also relaxes the cipher level so devices with old or weak self-signed broker certificates still connect.

`on_mqtt_message()` is called one message at a time, in the order they arrived, and ends when the connection closes: the rules for `on_data_received()` above hold for it too, so never await in it something only a later message would bring.

To test an MQTT driver without hardware, pair it with a `_sim.py` that subclasses `MQTTSimulator` (a minimal broker) — see the simulator guide.

### SNMP Drivers (Python)

Rack and infrastructure gear usually speaks **SNMP** instead of a control protocol: switched PDUs, UPSes, managed switches, environmental sensors, and some projectors and displays. Rather than sending command strings, you read and write numbered values called OIDs, which the manufacturer lists in a MIB file.

SNMP is a **Python-only transport** (like SSH and MQTT). A request is a list of OIDs, not a send string, so there is nothing for the Driver Builder or an `.avcdriver` file to substitute into. Set `"transport": "snmp"` in a Python driver's `DRIVER_INFO` and the platform builds the connection for you.

**SNMP v2c only.** Version 3, which adds authentication and encryption, is not supported.

```python
from openavc.drivers.base import BaseDriver

OUTLET_STATE = "1.3.6.1.4.1.99999.2.1.3"   # <outlet index> appended
LOAD_TENTHS = "1.3.6.1.4.1.99999.3.1.0"


class MyPduDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "my_pdu",
        "name": "My Rack PDU",
        "manufacturer": "Example",
        "category": "power",
        "version": "1.0.0",
        "description": "Controls a switched rack PDU over SNMP.",
        "transport": "snmp",
        "default_config": {
            "port": 161,
            "community": "public",
            "write_community": "private",
        },
    }

    async def _post_connect(self) -> None:
        # Enumerate the outlet table instead of assuming a count.
        self._outlets = [
            row.oid.rsplit(".", 1)[-1]
            for row in await self.transport.walk(OUTLET_STATE)
        ]

    async def poll(self) -> None:
        answered = await self.transport.get([LOAD_TENTHS])
        load = answered[LOAD_TENTHS]
        if not load.is_exception:
            self.set_state("load_amps", load.value / 10)

    async def send_command(self, command, params=None):
        params = params or {}
        if command == "outlet_on":
            await self.transport.set(
                [(f"{OUTLET_STATE}.{params['outlet']}", "integer", 1)]
            )
```

Recognized config keys: `host`, `port` (161 unless the device was moved), `community`, `write_community`, `timeout`, `retries`, and `inter_command_delay`. Most devices ship a **separate write community** and refuse writes under the read one, so declare `write_community` in `default_config` for any driver that writes. When it is left out, writes go under the read community.

The transport exposes:

| Method | What it does |
|--------|--------------|
| `await self.transport.get(oids)` | Read one OID or a list. Returns varbinds keyed by OID. |
| `await self.transport.get_value(oid)` | Read one OID and return just its value, or `None` if the device has no such object. |
| `await self.transport.get_next(oids)` | One step past the given OID — the building block of a walk. |
| `await self.transport.walk(root_oid)` | Enumerate a whole subtree, in device order. This is how you read a table of outlets, ports or sensors without hard-coding how many there are. |
| `await self.transport.set(bindings)` | Write `(oid, type, value)` triples. A write carrying several values is applied all-or-nothing by the device. |

Values keep their type. Each varbind carries `.oid`, `.type` and `.value`, where the type is the MIB spelling: `integer`, `string`, `oid`, `gauge32`, `counter32`, `counter64`, `timeticks` or `ip_address`. Counters and gauges are unsigned, so a byte counter past 2.1 billion reads as the number it is.

An OID the device does not have is **not an error** — MIBs vary between models in a family, and asking for five values and getting four is a normal result. Those come back as varbinds with `.is_exception` set and `.value` of `None`; `get_value()` returns `None` for them. Check `.is_exception` before using a value if the OID is one an older model might lack.

Two failures are worth handling differently:

- **The device refuses.** A read-only OID, a value of the wrong type, a community string without write access. This raises `SnmpError`, and `str(error)` is a sentence you can show the user. The device is healthy; the request was wrong.
- **Nothing answers.** The device is unreachable, the datagram was lost, or the community string is wrong — SNMP agents ignore a request with a bad community rather than refusing it, so a wrong community and an unplugged device look identical. After its retries the transport raises the platform's standard no-response fault and the device goes offline.

To test an SNMP driver without hardware, pair it with a `_sim.py` that subclasses `SNMPSimulator` and declares a MIB — see the simulator guide.

### GPIO Drivers (Python)

The computer OpenAVC runs on can have digital inputs and outputs of its own: a Raspberry Pi's 40-pin header, or an industrial computer's contact-closure inputs and relay outputs. A Python driver reaches them with `"transport": "gpio"`, and the device works like any other: each input is a state value a trigger can watch, and each output is a command a macro can call.

The **Local GPIO** driver in the driver library already does this for contact inputs, relays and other on/off outputs, with no code. Write a driver of your own for a board that needs more than that.

GPIO is a **Python-only transport**, and it works only when OpenAVC runs on Linux. The connection opens one GPIO chip, `/dev/gpiochip0` unless the device's `chip` setting names another. The driver then claims the lines it uses, usually in `_post_connect()`, which runs again after a reconnect:

```python
from openavc.drivers.base import BaseDriver


class MyIODriver(BaseDriver):
    DRIVER_INFO = {
        "id": "my_io",
        "name": "My IO",
        "manufacturer": "Custom",
        "category": "utility",
        "version": "1.0.0",
        "description": "A door contact and a relay on the server's own GPIO pins.",
        "transport": "gpio",
        "default_config": {"chip": "/dev/gpiochip0", "door_line": 17, "relay_line": 27},
        "config_schema": {
            "chip": {"type": "string", "label": "GPIO chip"},
            "door_line": {"type": "integer", "label": "Door contact line"},
            "relay_line": {"type": "integer", "label": "Relay line"},
        },
        "state_variables": {"door": {"type": "boolean", "label": "Door closed"}},
        "commands": {
            "relay_on": {"label": "Relay On", "params": {}},
            "relay_off": {"label": "Relay Off", "params": {}},
            "relay_pulse": {"label": "Pulse Relay", "params": {"seconds": {"type": "number", "default": 0.5}}},
        },
    }

    async def _post_connect(self) -> None:
        # A contact that closes to ground: pulled up, and closed reads True.
        closed = await self.transport.watch_input(
            self.config["door_line"], self._door_changed,
            bias="pull_up", active_low=True, debounce=0.02,
        )
        self.set_state("door", closed)
        await self.transport.claim_output(self.config["relay_line"], initial=False)

    def _door_changed(self, line: int, closed: bool) -> None:
        self.set_state("door", closed)

    async def send_command(self, command, params=None):
        line = self.config["relay_line"]
        if command == "relay_on":
            await self.transport.set(line, True)
        elif command == "relay_off":
            await self.transport.set(line, False)
        elif command == "relay_pulse":
            await self.transport.pulse(line, (params or {}).get("seconds", 0.5))
```

A line is the chip's own line number. On the server, `gpioinfo` (from the `gpiod` tools) lists each chip with its lines and their names.

| Method | What it does |
|--------|--------------|
| `await self.transport.watch_input(line, on_change, bias=, active_low=, debounce=)` | Claim an input and return its value now. `on_change(line, value)` is called each time the line settles on a new value. |
| `await self.transport.claim_output(line, initial=False, active_low=False)` | Claim an output, set to `initial` from the moment it is claimed. |
| `await self.transport.set(line, value)` | Set an output on or off. |
| `await self.transport.pulse(line, seconds, value=True)` | Set an output to `value` for `seconds`, then back. It returns once the output has changed. A `set` or `pulse` of the same line during a pulse replaces it. |
| `self.transport.read(line)` | The value a claimed line reads now. |
| `await self.transport.release(line)` | Give up a line. |

- `bias` is an input's pull setting: `default`, `pull_up`, `pull_down` or `disable`.
- `active_low` reads a low level as on. On an output it drives the line low for on, for a relay board whose inputs switch at ground.
- `debounce` is how many seconds a change must hold before it is reported. Each further change restarts the wait, so a bouncing contact is reported once.
- An input is reported only when its value changes, never twice in a row with the same value. Handlers run one at a time, in order, and may be coroutines.
- Some chips cannot report an input's changes, such as an IO expander whose interrupt is not wired. From OpenAVC 0.43.0, an input on one is read 20 times a second instead, so a change shorter than 50 ms can be missed. Earlier releases take the device offline and say the chip is not there.
- Every line is released when the device disconnects. A pulse still running ends first, its line set back. What a released output does is up to the board: on a Raspberry Pi it stays at its last level (a relay that was on stays on), including while OpenAVC is stopped or restarting, until the device connects again and `claim_output` sets it to `initial`. Don't count on an output turning off when OpenAVC stops.

A line setting the chip cannot use takes the device offline with the reason on its card: a line the chip does not have, a line another program or device holds, a chip that is not there, or a computer that is not running Linux. When OpenAVC's account may not use the chip, the card says so. On Linux, the account joins the `gpio` group each time the service starts, on systems that have one. On a system without one, give the account access to `/dev/gpiochip*` (a udev rule), then restart OpenAVC. In Docker, pass the chip into the container with its group: `--device /dev/gpiochip0 --group-add $(stat -c %g /dev/gpiochip0)`.

To test a GPIO driver without hardware, pair it with a `_sim.py` that subclasses `GPIOSimulator`. Each line appears on the simulated device's card as the driver claims it: an input as a switch you turn on and off, an output as a light. See the simulator guide.

### Creating Python Drivers in the Code View

The easiest way to create a Python driver is in the Programmer IDE:

1. Click **Code** in the sidebar
2. Under **Python Drivers**, click **+**
3. Fill in the driver ID, name, manufacturer, category, and transport
4. Select a template (TCP, HTTP, Serial, Polling, or Minimal)
5. Click **Create Driver**

The editor opens with a pre-filled template. Edit the code, then click **Save & Reload Driver** (or press Ctrl+Shift+R) to hot-reload the driver without restarting the server. If the code has errors, the old driver stays active and the error is shown in the console.

**The two save buttons differ on purpose.**

- **Save & Reload Driver** makes the edit the live driver, so it won't write a file that can't be parsed, or one the driver check refuses (the same check `python -m openavc.drivers.check` runs, described under [Checking the file against the driver contract](#checking-the-file-against-the-driver-contract)). If your code has a syntax error, nothing is written, the copy on disk is left alone, and the message tells you which line stopped the parser. If the check finds something in your `DRIVER_INFO`, nothing is written either, and the message lists each problem and what to write instead. That matters because the running driver would go on working either way — the damage shows up at the next restart, when a file that can't load takes its devices offline with it.
- **Save** keeps whatever you've got, finished or not, because a half-written edit is the normal state of an editor and losing it would be worse. If what it kept won't parse, it says so and marks the line, so you know the file on disk no longer loads even though the device in the room is still responding. If the driver check finds something, it keeps the file and lists each problem.

In the code itself, only a syntax error or the driver check stops Save & Reload. Either button also stops when someone else saved the driver after you opened it, and offers Reload Theirs, Save Mine Over It or Keep Editing ([When someone else changes the driver you have open](#when-someone-else-changes-the-driver-you-have-open)). Either button refuses a character that the encoding named on the file's coding line cannot hold: it names the line and writes nothing. Delete the coding line to save the file as UTF-8. Code that parses but can't import yet — a package you haven't installed, a module you're about to write — saves normally; that's ordinary work in progress, and the reload is where you'll hear about it. A driver that reloads with something the check refuses still loads, and the reload lists the same problems.

### A Python driver is a bundle

A Python driver is usually more than one file. Alongside the main `<driver>.py` you may have:

- `<driver>_discovery.py` — an optional discovery companion that helps the network scan identify the device.
- `<driver>_sim.py` — an optional simulator so the device can be tested without hardware.

These companions sit next to the main file in `driver_repo/`. They don't appear in the **Python Drivers** list (only the driver itself does), but they travel with it: exporting, installing, and deleting the driver all act on the whole set. A driver a device in the project uses is not deleted: the delete button lists those devices instead, each with **Open Device** ([Uninstalling Drivers](devices-and-drivers.md#uninstalling-drivers)).

### Importing and Exporting Python Drivers

In the **Code** view, the **Python Drivers** section header has an **Import** button (the upload icon), and each driver row has an **Export** button (the download icon):

- **Export** downloads the driver and any companions as a single `.zip` bundle, so you can hand the whole driver to someone else in one file. If it has [collections](collections.md#collections-in-a-driver), you are asked whether they go with it.
- **Import** accepts either a single `.py` file or a `.zip` bundle. A bundle is unpacked into `driver_repo/`, the main driver is loaded, and the companions come along with it. The driver is saved under the `id` in its `DRIVER_INFO`, whatever the file was called, so a renamed copy or a second browser download (`my_driver (2).py`) imports like the original. Importing a driver that is already installed replaces it, once the new copy has loaded, whichever format the installed one is in: a Python driver imported over an `.avcdriver` with the same ID takes its place. An import that is refused (a mistake in the file, a missing companion, a newer OpenAVC needed) leaves the installed copy exactly as it was.

A single `.py` file is enough to control hardware on its own; importing the bundle is what brings the simulator and the discovery companion too.

A bundle can be up to 25 MB, or 12 MB when you import it through Remote Access.

> A Python driver is executable code. Importing one runs it inside the OpenAVC server, so only import drivers from a source you trust.

### Installing Python Drivers

You can also install Python drivers from other sources:
- **Browse Community** tab: click Install on any Python driver. Companions (`_discovery.py` / `_sim.py`) are pulled in automatically.
- **Manual:** place the `.py` file (and any companions) directly in `driver_repo/`.

OpenAVC scans `driver_repo/` at startup and dynamically loads any Python file that contains a `BaseDriver` subclass with a valid `DRIVER_INFO` dict. Drivers created in the Code view are also saved to `driver_repo/`.

After installation, the driver appears in the "Add Device" dialog.

### Full Example: Binary Protocol (Display)

For binary protocols, you override `_create_frame_parser()` and `_resolve_delimiter()` to tell the transport how to split the byte stream into messages. The example below is written against an invented display protocol (a start byte, a command, the display's ID, a data length, the data, a checksum) to show the shape.

```python
# displays/acme_display.py — a Python driver in your driver library

from openavc.drivers.base import BaseDriver
from openavc.transport.binary_helpers import checksum_sum
from openavc.transport.frame_parsers import CallableFrameParser, FrameParser
from typing import Any, Optional

# Command constants
CMD_POWER = 0x11
CMD_VOLUME = 0x12

# Frame builder helper
def _build_frame(cmd: int, display_id: int, data: bytes = b"") -> bytes:
    frame = bytes([cmd, display_id, len(data)]) + data
    cs = checksum_sum(frame)
    return bytes([0xAA]) + frame + bytes([cs])

# Frame parser helper
#
# The buffer you return is always what the parser keeps, including when you
# return no message. That is how a binary driver recovers from a bad packet:
# return less buffer than you were given to throw bytes away, or the buffer
# unchanged to wait for more data. Note both kinds of return below.
def _parse_frame(buffer: bytes) -> tuple[bytes | None, bytes]:
    start = buffer.find(0xAA)
    if start == -1:
        return None, b""      # no start byte at all: discard, nothing here is a frame
    if start > 0:
        buffer = buffer[start:]   # drop the garbage before the start byte
    if len(buffer) < 4:
        return None, buffer   # unchanged: a partial frame, wait for the rest
    data_len = buffer[3]
    total_len = 4 + data_len + 1
    if len(buffer) < total_len:
        return None, buffer
    frame = buffer[1 : total_len - 1]
    return frame, buffer[total_len:]


class AcmeDisplayDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "acme_display",
        "name": "Acme Display",
        "manufacturer": "Acme",
        "category": "display",
        "transport": "tcp",
        "default_config": {"host": "", "port": 5000, "display_id": 1, "poll_interval": 15},
        "config_schema": {
            "host": {"type": "string", "required": True, "label": "IP Address"},
            "port": {"type": "integer", "default": 5000, "label": "Port"},
            "display_id": {"type": "integer", "default": 1, "label": "Display ID"},
        },
        "state_variables": {
            "power": {"type": "enum", "values": ["off", "on"], "label": "Power"},
            "volume": {"type": "integer", "label": "Volume"},
        },
        "commands": {
            "power_on": {"label": "Power On", "params": {}},
            "set_volume": {"label": "Set Volume", "params": {"level": {"type": "integer"}}},
        },
    }

    def _create_frame_parser(self) -> Optional[FrameParser]:
        # Use a callable parser for custom binary framing
        return CallableFrameParser(_parse_frame)

    def _resolve_delimiter(self) -> Optional[bytes]:
        # Binary protocol -- no delimiter
        return None

    async def send_command(self, command: str, params: dict[str, Any] | None = None) -> Any:
        params = params or {}
        if not self.transport or not self.transport.connected:
            raise ConnectionError(f"[{self.device_id}] Not connected")

        display_id = self.config.get("display_id", 1)

        match command:
            case "power_on":
                await self.transport.send(_build_frame(CMD_POWER, display_id, bytes([1])))
            case "set_volume":
                level = max(0, min(100, int(params.get("level", 0))))
                await self.transport.send(_build_frame(CMD_VOLUME, display_id, bytes([level])))

    async def on_data_received(self, data: bytes) -> None:
        if len(data) < 3:
            return
        cmd = data[0]
        payload = data[3:] if len(data) > 3 else b""

        if cmd == CMD_POWER and payload:
            self.set_state("power", "on" if payload[0] else "off")
        elif cmd == CMD_VOLUME and payload:
            self.set_state("volume", payload[0])
```

**Key differences from the text-protocol example**:
- `_create_frame_parser()` returns a `CallableFrameParser` with a custom function that knows how to find message boundaries in the binary stream. Your function returns `(message, remaining)`, or `(None, remaining)` when it has no complete message yet — and **the buffer you return is kept in both cases**. Returning a shorter buffer with no message is how the driver resyncs after a corrupt frame; returning the buffer unchanged means "wait for more data". A parser that could not drop bytes would stay stuck on the first bad packet until the 64 KB overflow guard cleared it.
- `_resolve_delimiter()` returns `None` because there's no text delimiter.
- `on_data_received()` gets complete binary frames (header and checksum already stripped by the parser).

### Customizing the connection: lifecycle hooks

`BaseDriver.connect()` runs the whole connection lifecycle in a fixed order: reset the previous attempt's fault state, build the transport, run the handshake, declare the device connected (state key + `device.connected.<id>` event), subscribe push, run the initial sync, then start polling and the liveness watchdog. **Don't override `connect()` to customize one stage** — a copy has to reproduce every other stage by hand, and the ones that quietly go missing (the fault reset, the watchdog restart) only show up as misclassified offline reasons or devices that never notice a dead link. Override the hook for the stage you need instead:

| Hook | When it runs | Typical use |
|------|--------------|-------------|
| `_pre_connect()` | After the clean-slate reset, before the transport exists | Arm a buffer for a login prompt that arrives the instant the socket opens |
| `_transport_kwargs(type, kwargs)` | As the platform builds the transport | Drop the delimiter for a raw byte stream, raise a timeout, force a frame parser |
| `_create_transport(type)` | Builds `self.transport` | Override wholesale only for a driver-owned session (see below) |
| `_post_connect()` | Transport up, device **not yet** marked connected | Login / greeting handshakes, protocol negotiation; raise to fail the attempt |
| `_initial_sync()` | Marked connected, before polling starts | Identity reads, child-roster registration, an initial `poll()`, starting keep-alive loops |
| `_liveness_probe()` | Every `HEALTH_INTERVAL_S` while connected | Awaited "are you there?" for links that die silently ([The liveness probe](#the-liveness-probe)) |
| `_close_session()` | Every teardown path | Close driver-owned clients/sockets that live outside `self.transport` |
| `_link_alive()` | Whenever `connected` is evaluated | Report a driver-owned session's health instead of the transport's |

A greeting/authentication handshake (like PJLink's) belongs in `_post_connect()` — the transport is up, but `connected` isn't declared until the hook returns, so a wrong password fails the connect attempt instead of flapping the device online and off:

```python
async def _post_connect(self) -> None:
    # Wait for the device's greeting message
    await asyncio.sleep(0.1)

    password = self.config.get("password", "")
    if password:
        await self.transport.send(f"AUTH {password}\r".encode())
        await asyncio.sleep(0.1)
```

If the connection closes while `_post_connect()` is still waiting (an SSH device's port refused it, or the device hung up before its greeting), the platform cancels the hook and fails the attempt at once with the transport's own error, so a handshake needs no check of its own for a dropped link. One connect runs at a time: Reconnect, a pause or a disconnect during the handshake cancels it the same way. Let `asyncio.CancelledError` pass through rather than catching it.

A protocol that needs different transport settings keeps the platform's construction (log naming, disconnect wiring, the Reach devices through binding) and adjusts only what differs:

```python
def _transport_kwargs(self, transport_type, kwargs):
    kwargs["delimiter"] = None   # raw byte stream — no line framing
    return kwargs
```

Initialization that must run *after* the device is connected but *before* the first poll — reading a serial number, registering child entities, starting a keep-alive loop — goes in `_initial_sync()`:

```python
async def _initial_sync(self) -> None:
    await self._identify()      # model / firmware / serial reads
    await self.poll()           # seed state before the first poll interval
```

A `poll()` that returns from `_initial_sync()` counts as the first poll cycle: the poll loop polls next one full interval later. Leave it out and the loop polls as soon as it starts instead, so state is read at connect either way.

### Work the driver starts and does not wait for: `spawn_task`

A read-back a moment after a write, a resubscribe loop, an event fired from inside `on_data_received()`: work a driver starts and does not wait for belongs to the connection it was started on. Start it with `self.spawn_task(coro)`. The platform holds the task while it runs and cancels it when that connection closes, whether the device dropped, was disconnected, or connects again. An exception the task does not handle is logged against the device. It returns the task, so a driver that runs one loop at a time can keep it and check `task.done()` before starting another.

```python
async def on_data_received(self, data: bytes) -> None:
    if data.startswith(b"PWR=ON"):
        # The input reads back wrong until the device has settled.
        self.spawn_task(self._read_input_later(2.0))
```

By the time `_close_session()` runs these tasks are already cancelled, so it has nothing to cancel for them. Never cancel a task you did not start: the platform's own work for the device (polling, the liveness probe, the cleanup after a drop) is not the driver's to end, and on OpenAVC 0.40.0 and earlier a driver that cancels the cleanup leaves the device offline after a drop until someone presses Reconnect.

`spawn_task` arrived in OpenAVC 0.41.0, and the check that computes `min_platform_version` reads only what a driver declares, not the methods it calls. A driver that should still install on 0.40.0 or earlier asks for it, and there falls back to a set of its own that its `_close_session()` cancels:

```python
def _spawn(self, coro):
    spawn_task = getattr(self, "spawn_task", None)
    if spawn_task is not None:
        return spawn_task(coro)
    task = asyncio.ensure_future(coro)
    self._own_tasks.add(task)          # a set made in __init__
    task.add_done_callback(self._own_tasks.discard)
    return task

async def _close_session(self) -> None:
    for task in list(self._own_tasks):  # empty where spawn_task exists
        task.cancel()
```

### Driver-owned HTTP sessions (httpx)

REST devices with real session semantics (cookies, tokens, digest auth, connection pooling quirks) are best served by the driver owning an `httpx.AsyncClient` directly — this is the standard pattern for Python HTTP drivers. Build the client in `_create_transport()` and leave `self.transport` as `None`, then give the platform the three pieces it can't infer:

```python
class RestDeviceDriver(BaseDriver):
    _client: httpx.AsyncClient | None = None   # _close_session runs before
                                               # the first connect, so it
                                               # must find something to read

    async def _create_transport(self, transport_type: str) -> None:
        host = self.config.get("host", "")
        # Fail fast against an unreachable host instead of declaring a
        # phantom connection the watchdog has to time out.
        if not await self._verify_reachable(host, self.config.get("port", 443)):
            raise ConnectionError(f"{host} is not responding")
        self._client = httpx.AsyncClient(base_url=f"https://{host}", verify=False)

    async def _post_connect(self) -> None:
        # Authenticate and prove the device answers before `connected`
        # is declared — a rejected login fails the attempt with a clean error.
        await self._login()

    def _link_alive(self) -> bool:
        return self._client is not None

    async def _close_session(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()
```

Everything else — the clean-slate reset, the connected declare and event, polling, the liveness watchdog, teardown on every failure path — comes from the base class. Your `poll()` must propagate `httpx` errors (see [The `poll()` contract](#the-poll-contract)); the platform counts them toward the missed-poll watchdog. `HTTPClientTransport` (`transport: "http"` with no overrides) remains the engine for YAML drivers and is fine for simple Python drivers that just GET a status page.

**Important**: If you do build a platform transport by hand anywhere, always pass `name=self.device_id` so sent and received data appears in the device log under the right device.

**The traffic of a session you own.** Every platform transport records what it sends and receives for its device, and a device audit reports that record.

- **An `httpx` client** your driver creates is recorded too, with nothing to add: every request and response goes into the device's record exactly as the platform's HTTP transport records its own (method, target, headers with an `Authorization` header masked, status and body). Each request is recorded as it leaves, with the sign-in the client added to it, so a digest sign-in shows both of its requests and the refusal between them. An `http` driver's record also has the connection check (`HEAD /`) each connect sends, once the device answers it.
- **Anything else** (a websocket library, a socket of its own) is invisible to that record unless you report it: call `self.record_traffic("tx", data)` as you hand each send over, before awaiting it, so a fast reply is never recorded ahead of the request it answers, and `self.record_traffic("rx", data)` for each message you receive. `data` is bytes or text; an optional `meta` dict says what the bytes do not, such as a message type. A device audit of a driver that never reports such a session says so in its report rather than showing an empty record.

The device's credentials are masked when the traffic is shown, as on every other channel.

**A proxy set for OpenAVC.** Where a site sets `HTTPS_PROXY` on the OpenAVC service (the [Network & Security Cut Sheet](it-network-guide.md#behind-a-proxy-or-a-firewall-that-inspects-encrypted-traffic) says how), an `httpx` client your driver creates and a `websockets` connection it opens reach a device at a private, loopback or link-local address, or with a `.local` or single-label name, directly. Anything else (a manufacturer's cloud API) goes through the proxy, as `HTTPS_PROXY` and `NO_PROXY` say. A client built with `trust_env=False` or with its own `transport=`, `mounts=` or `proxy=`, and a connection given its own `proxy=`, are left as you built them. With no proxy set, nothing changes.

**The network adapter a session you own leaves through.** On a computer connected to more than one network, Settings > Network > **Reach devices through** can send all device traffic out through one adapter. Every platform transport follows it.

- **An `httpx` client** your driver creates follows it too, with nothing to add, and keeps the `verify`, `cert`, `limits` and other settings you gave it, so a device with a self-signed certificate still connects with `verify=False`. A client you give your own `transport=`, `mounts=` or `proxy=` is left exactly as you built it. That is also how a client that reaches a service on the internet rather than a device (a manufacturer's cloud API) stays off the chosen adapter, which may have no route to the internet. While the chosen adapter has no address, each request fails with `httpx.ConnectError` naming the adapter.
- **Anything else** (a socket, a websocket library, a datagram endpoint, a platform transport you build by hand) asks `self.local_address()` and binds to the answer. It returns the chosen adapter's address, or `None` when no adapter is chosen and for a device on this computer (a simulator, a local service), which a socket bound to an adapter cannot reach. For a device at a 169.254 address it returns the adapter's own 169.254 address when the adapter has one, and for a device at an IPv6 address one of the adapter's IPv6 addresses (in OpenAVC releases after 0.42.1), so open a raw socket for the kind of address you were given. A device entered by a name is looked up before each connect, so the answer suits a name that has only an IPv6 address too. Pass a host when the driver also talks to an address other than the device's own; `await self._verify_reachable(host, port)` looks a second name up. `local_address()` is new in OpenAVC 0.37.0, and the check that computes `min_platform_version` reads only what a driver declares, not the methods it calls, so set `min_platform_version` to at least `"0.37.0"` yourself. While the chosen adapter has no address at all, or no IPv6 address for a device at one, it raises `ConnectionFaultError` (`unreachable`) naming the adapter, so the connection is refused rather than sent through another network; let it fail the connect, and the device card says which adapter and where to change it.

```python
ip = self.local_address()
local_addr = (ip, 0) if ip else None
reader, writer = await asyncio.open_connection(host, port, local_addr=local_addr)
ws = await websockets.connect(url, local_addr=local_addr)
await loop.create_datagram_endpoint(factory, remote_addr=(host, port), local_addr=local_addr)
await udp.open(local_addr=ip)  # a UDPTransport you built yourself
```

`_verify_reachable`, `send_udp` and `wake_on_lan` already follow it. A datagram to a multicast group from a `UDPTransport` opened with no address, which is what `local_address()` gives when no adapter is chosen, goes out once through each connected adapter (since 0.37.0), so a driver that streams to a group (sACN, say) reaches every network the computer is on. With an adapter chosen it goes out through that adapter only, even on a socket opened before the choice was made (from its 169.254 address on a network with no DHCP server), and while that adapter isn't connected it is not sent (logged once, not raised).

```python
async def _send_message(self, message: dict) -> None:
    frame = json.dumps(message)
    self.record_traffic("tx", frame)
    await self._ws.send(frame)

async def _on_frame(self, frame: str) -> None:
    self.record_traffic("rx", frame)
    self.set_state("power", json.loads(frame).get("power") == "on")
```

### A datagram beside the transport: `send_udp` and `wake_on_lan`

A Python driver that has to send one UDP datagram somewhere other than its control link, a Wake-on-LAN packet or a message to a presentation's UDP receiver, calls the two `BaseDriver` helpers instead of opening a socket of its own. Both open a socket for the send and close it after, need no connection, and put the bytes in the device log; while the device is simulated the platform points them at the simulator, so the datagram shows in the protocol log instead of leaving the box.

```python
class MyDisplayDriver(BaseDriver):
    DRIVER_INFO = {
        # ...
        "commands": {
            # Runs while the display is off the network: that is what a wake is for.
            "power_on": {"label": "Power On", "available_offline": True},
            "send_udp_message": {
                "label": "Send UDP Message",
                "params": {"message": {"type": "string", "required": True}},
            },
        },
    }

    async def send_command(self, command: str, params=None) -> Any:
        params = params or {}
        if command == "power_on":
            # Six 0xFF bytes then the MAC sixteen times, to the broadcast address
            # and directly to the host. Raises ValueError for a MAC that is not one;
            # returns the MAC normalized to aa:bb:cc:dd:ee:ff.
            mac = self.get_state("mac_address") or self.config.get("mac_address", "")
            return await self.wake_on_lan(mac)
        if command == "send_udp_message":
            # One datagram to host:port (host defaults to the device's own).
            await self.send_udp(
                str(params["message"]).encode("utf-8"),
                port=int(self.config.get("udp_port", 0)),
            )
            return True
        ...
```

`send_udp(payload, host=None, port=None, broadcast=False)` sends `payload` to `host:port`, or to 255.255.255.255 with `broadcast=True`; a missing port or host is a `ValueError`. A datagram to 255.255.255.255, whether `broadcast=True` or a `host` of 255.255.255.255, goes out through the adapter chosen under Reach devices through, or once through each connected adapter when none is chosen (since 0.37.0), so open no socket of your own for a broadcast. With an adapter chosen, a broadcast goes from its self-assigned 169.254 address on a network with no DHCP server, and while the adapter isn't connected (unplugged, say) it is not sent: `send_udp` raises `ConnectionError`. `wake_on_lan(mac, host=None, port=9)` builds the magic packet and sends it twice, broadcast and direct; the direct send is best effort, so an unroutable host is logged, not raised. `openavc.drivers.base.magic_packet(mac)` and `normalize_mac(value)` are the pieces, importable when a driver wants the bytes or the normalized address on its own. `wake_on_lan` and `magic_packet` refuse a value that is not a MAC address with `WakeAddressError`, a `ValueError`. Raise it yourself, with your own sentence, when a wake has no MAC to send to: `raise WakeAddressError("The TV cannot be woken: no MAC address is set. Enter it under Edit Device.")`. The Programmer shows your sentence, and a panel says the device can't be turned on until its setup is finished. `WakeAddressError` is new in OpenAVC 0.37.1; a driver that also installs on an older server imports it inside `try` / `except ImportError` and raises a `ValueError` with the same sentence there.

A driver whose *whole* protocol is datagrams (a video wall splicer, some lighting) uses the `udp` transport instead, where `self.transport` is a `UDPTransport` with a persistent target and `send_and_wait`. For a device with no persistent connection at all, override both `connect()` and `disconnect()`:

```python
class BeaconDriver(BaseDriver):
    DRIVER_INFO = {
        "id": "beacon",
        "transport": "udp",
        # ...
    }

    async def connect(self) -> None:
        # No persistent connection needed
        self._connected = True
        self.set_state("connected", True)
        await self.events.emit(f"device.connected.{self.device_id}")

    async def disconnect(self) -> None:
        self._connected = False
        self.set_state("connected", False)
        await self.events.emit(f"device.disconnected.{self.device_id}")
```

**Reachability for UDP drivers.** UDP is purely connectionless — there's no `verify()` probe and no socket-level disconnect signal. If your device is meant to be bidirectional (i.e., you poll status, not just fire-and-forget like Wake-on-LAN), declare a positive `poll_interval` in `default_config` and implement `poll()` to send a status query, with the reply handled in `on_data_received`. A reply keeps `connected: True`; three polls in a row with no reply flip it to `False` and start auto-reconnect, whether `poll()` awaits the reply or not, and the reconnects keep it offline until it answers (see [The `poll()` contract](#the-poll-contract)). Without polling, the platform has no way to know the device went away and `connected` stays `True` against a dead host. The Wake-on-LAN example above is the rare case where omitting polling is correct, because there's nothing to read back.

### Controller drivers: managing many child entities

Some devices are really a controller for many sub-units — a video matrix with hundreds of encoders and decoders, a DSP with dozens of zones, a presentation switcher with video-wall presets. Declare those sub-units as **child entities** (the [`child_entity_types`](#child_entity_types-entry) block in `DRIVER_INFO`) and the platform gives each one its own state, a row in the device's Child Entities tab, and addressable keys (`device.<id>.<type>.<local_id>.<property>`) — you never assemble those key strings yourself.

Only Python drivers can register children at runtime (a YAML driver just declares the types). Every controller driver follows the same pattern, worked end-to-end in `chazy_control_pro.py`:

1. **On connect, enumerate the roster.** Run one cheap "list everything" command, parse it, and register each unit. `register_child` is idempotent, so calling it again on every poll is safe. Call it for every unit in the list, not only for units you have not registered yet: stopping a simulation clears everything the simulator reported, and the next `register_child` puts a unit's `initial_state` back.
2. **Fill in detail** with `poll_children`, which batches the registered IDs (50 at a time) instead of firing one request per unit.
3. **On poll, reconcile** — register units that appeared, deregister ones the controller no longer reports. Keep the roster query on the normal poll interval and run the heavier per-unit detail refresh on a slower cadence (a separate `detail_poll_interval`) so a large controller doesn't flood the network every cycle.
4. **Set `online` to match the unit's nature, and say why when it is down.** Physical endpoints (encoders/decoders) that come and go derive `online` from their link state and stay registered while offline; virtual objects (groups, walls, presets) are online whenever the controller lists them, and only disappear when deleted on the device. Where you can tell one kind of trouble from another, use `child_fault()` rather than flattening it into the boolean — see [Saying what is wrong with a sub-unit](#saying-what-is-wrong-with-a-sub-unit) below.
5. **Support "Refresh from Device"** by overriding `refresh_children`.

```python
class MatrixControllerDriver(BaseDriver):
    DRIVER_INFO = {
        # …identity, connection, default_config (poll_interval, detail_poll_interval)…
        "child_entity_types": {
            "encoder": {
                "label": "Encoder", "label_plural": "Encoders",
                "id_format": {"type": "integer", "min": 1, "max": 256, "pad_width": 3},
                "state_variables": {
                    "name": {"type": "string"},
                    "ip": {"type": "string"},
                    "signal_present": {"type": "boolean"},
                },
                "summary_fields": ["name", "ip", "signal_present"],
                "label_field": "name",
            },
            # decoder, video_wall, …
        },
    }

    async def _initial_sync(self) -> None:
        # Marked connected, before polling starts — the roster is in place
        # before the first poll runs against it. Don't override connect() for
        # this: super().connect() has already started polling by the time the
        # line after it runs.
        await self._reconcile_roster()                      # register from the roster
        await self.poll_children("encoder", self._fetch_encoder_detail)

    async def poll(self) -> None:
        await self._reconcile_roster()                      # add new / drop gone
        if self._detail_due():                              # slower cadence
            await self.poll_children("encoder", self._fetch_encoder_detail)

    async def _reconcile_roster(self) -> None:
        roster = self._parse_status(await self._send("GET STATUS"))
        seen = set()
        for unit in roster:
            seen.add(unit.id)
            self.register_child(
                "encoder", unit.id,
                initial_state={"name": unit.name, "online": unit.linked},
            )
        for stale in set(self.list_children("encoder")) - seen:
            self.deregister_child("encoder", stale)

    async def refresh_children(self) -> dict:               # IDE "Refresh from Device"
        await self._reconcile_roster()
        return {"encoders": len(self.list_children("encoder"))}

    async def _fetch_encoder_detail(self, ids: list[int]) -> dict[int, dict]:
        ...                                                 # return {id: {prop: value}}
```

Commands that act on a specific child take a `child_id` parameter (see the [`commands`](#commands-entry) reference) — the platform substitutes the integer local ID into the wire template, so there's no separate per-child command surface.

### Setup actions: provisioning wizards

Some devices will not connect until somebody has set them up, and some
connections are worth proving before a room is built on them. A **setup
action** is a Quick Action with `kind: "setup"` — a wizard that runs *while the
device is offline*, over a connection the handler opens itself, and that may
rewrite the device's config and reconnect when it succeeds. Python drivers
only; a YAML driver has nowhere to put the handler.

Declare it beside your other actions, then implement `run_setup_action`:

```python
DRIVER_INFO = {
    ...
    "actions": [
        {
            "id": "test_connection",
            "kind": "setup",
            "label": "Test Connection",
            "icon": "search",
            "availability": "always",   # this one is worth running online too
        },
    ],
}
```

```python
async def run_setup_action(self, action_id, params, progress) -> dict:
    if action_id != "test_connection":
        raise ValueError(f"Unknown setup action: {action_id}")

    host = str(self.config.get("host", "")).strip()
    await progress(f"Connecting to {host}…", 20)          # a live line in the wizard
    ...
    return {"success": True, "message": f"Reached {model} with {n} inputs."}
```

`progress(step, pct=None)` is awaitable and writes one line to the wizard's
step log; `pct` is an optional 0–100. Inside a run — and only inside one — you
can also `await self.request_config_update({...})` to persist new connection
settings and `await self.request_reconnect()` to bring the device up on them.
From OpenAVC 0.42.0, a device whose login was refused is not
retried when a run ends without bringing it up, so a run that saves a new
login calls `request_reconnect()` to try it. From OpenAVC
0.42.0, settings changed while the device was offline are sent once
`request_reconnect()` brings it up, before your handler goes on, and it
raises when the connection closes again before the device comes up (a login
refused during start-up, for example): a `ConnectionFaultError` with the
reason the device card shows.
From OpenAVC 0.41.0, a login among the saved settings is masked in
the device's log from then on, and a roster your `child_entity_types` declares
with `instances` `count_from` or `ids_from` naming one of them is rebuilt
through your `refresh_children()`, as **Refresh from Device** does, when the
device is connected.

From OpenAVC 0.41.0, a run is stopped when its device is removed,
when an edit or a driver update replaces the device, and when the system shuts
down. Your handler is cancelled (`asyncio.CancelledError` arrives at whatever it
is awaiting), the wizard says why the setup stopped, and anything the handler
still tries afterwards (`progress`, `request_config_update`,
`request_reconnect`) is refused. A `request_config_update` that is already
saving finishes first, so the settings it wrote are kept. Let the cancel through: close your own connection in a `finally`,
and do not catch `CancelledError` to carry on.

From OpenAVC 0.41.0, a setup action can also declare a `type: "file"`
parameter, with `accept`, `max_bytes` and `required` just like a file command.
The wizard uploads the selected file before starting the action. The handler
receives a `CommandFile` in `params`, with `.name`, `.size`, `await file.read()`
and `file.chunks()`; it never receives a browser path. The upload is tied to
that device, action and parameter and is deleted when the run finishes,
fails or is cancelled. Copy only the information the device needs into its
configuration. A password used only to decode an import should be a secret
action parameter, not a saved device setting. From OpenAVC 0.42.0,
the value of a parameter your action marks `secret` (or names `password`) is
masked from the moment the run starts: a step, a message or a result that
quotes it shows `***` in the wizard and in the log, whether or not the run
saves it. Values shorter than four characters are not masked. Setup files require
`min_platform_version: "0.41.0"`; ordinary file commands retain their 0.37.2 floor.

**Write the message for the person who pressed the button.** It is the whole
report: what you reached, and any count they should sanity-check before they
build a room on it ("Found 5 endpoints — 2 encoders, 3 decoders"). The wizard
shows it under the step log when the run finishes. A result with no `"message"`
is allowed; the operator then has only the step log to go on.

**Two ways to report failure, and they are not interchangeable:**

| How | Use it when | What the operator sees |
|---|---|---|
| `raise` | The action could not run: the host was unreachable, a transport blew up, the action id means nothing to this driver. | The exception text, as a failure. A traceback goes in the log. |
| `return {"success": False, "message": ...}` | The action ran and the answer is no: a community string the device ignores, a model this driver does not drive, a value the device has no answer for. | Your message, as a failure. No traceback — somebody typing the wrong address is not a crash. |

Either way the wizard renders a failure, so pick by whether a traceback in the
log would help anyone. What you must **not** do is return `{"success": True}`
for a run that did not work: `success` is what the platform reads to decide
whether the wizard shows a green check.

Since the message is the whole report, say what to check next rather than just
what went wrong:

```python
return {
    "success": False,
    "message": (
        "No answer. Check the IP address, that SNMP is enabled on the "
        "device, and that the read community string is correct — a device "
        "ignores a request whose community it does not recognise."
    ),
}
```

### Saying what is wrong with a sub-unit

A sub-unit that is not working gets more than a boolean. `online` alone cannot
tell an endpoint somebody unplugged and carried out of the rack from one
sitting right there, answering, whose streaming service has hung. The remedy
for the two is nothing alike: go and find it, versus power-cycle it.

So the platform gives every child two more keys beside `online`, mirroring the
`offline_reason` / `offline_detail` pair a whole device already gets:

| Key | What it holds |
|---|---|
| `offline_reason` | A stable code automation can match on, or `null` when nothing is claimed |
| `offline_detail` | The sentence a person reads on the device page |

Three codes you can set, each earning its place by having a different remedy:

| Code | Means | What someone does about it |
|---|---|---|
| `not_responding` | The device lists it and it is not answering | Go and find it. Power, cabling, network. |
| `service_fault` | It is answering, but the function it exists to perform is not running | Power-cycle it, or restart it from the controller. |
| `not_fitted` | The slot is empty — nothing is connected in this position | Nothing. This is not a fault, and the IDE does not count it as one. |

There is a fourth code, **`parent_offline`**, that the platform writes and a
driver cannot: when the connection to the device drops, every child that was in
service is marked with it, and every one of them is put back as it was when the
device returns. A child you register while the device reads offline (before
its first connection, or while a reconnect waits for the device to answer)
starts with `parent_offline` too, unless your `initial_state` sets `online`,
`offline_reason` or `offline_detail`, and comes into service with the others.
You do not have to do anything for that to happen, and `child_fault()` refuses
the code — your transport is gone, so it is not something you can still see.
Written any other way (`set_child_state`, a value the device reports through
`child_set:`) it is dropped, and the child keeps the reason it already had.
Children are never de-registered for it either: a panel bound to
`input.1.level` keeps working and goes quiet, rather than pointing at a key
that no longer exists.

Build the fragment with `child_fault()` and merge it into whatever you were
already writing for that child, so presence lands in the same batch as
everything else and a panel never flickers through a half-applied state:

```python
from openavc.core.connection_fault import CHILD_NOT_RESPONDING

updates = []
for endpoint in roster:
    common = {"name": endpoint.name, "ip": endpoint.ip}
    if endpoint.reachable:
        common.update(self.child_fault())                     # in service
    else:
        common.update(self.child_fault(CHILD_NOT_RESPONDING))  # and why
    updates.append(("encoder", endpoint.mac, common))

self.set_children_state_batch(updates)
```

Three things to know:

- **`online` goes down with any code.** That coupling is deliberate. `online`
  is the one glanceable signal in the IDE (the dot on each row, the count on
  the tab, the line on the device page), so a wedged endpoint has to read as
  not-in-service rather than as green with the answer hidden in a column
  somebody has to know to read. *Which* kind of trouble is the reason's job.
- **Clearing matters as much as setting.** `child_fault()` with no arguments
  restores presence and clears both keys to `null` — the same value they hold
  at registration and the same one a whole device uses, so a trigger comparing
  against "no fault" reads the same at both levels and after a recovery. A
  fault nothing ever clears makes one transient outage look permanent for as
  long as the system stays up.
- **Say nothing rather than guess.** If you can tell that something is wrong
  but not what kind, set `online` to `False` and leave the reason empty. That
  is what every driver written before these keys does, and it is fine —
  `online` is what tells a child with no fault from a child that is down for a
  reason nobody can name. A code
  that fires on a healthy state is worse than no code: an AV-over-IP encoder
  with nothing plugged into it can sit in a "not streaming" state forever
  while being perfectly reachable, and reporting that as a fault puts a red
  mark on a frame with nothing wrong with it.

You can write these from a YAML driver too, through `child_set:` like any
other property. Write `""` to clear a reason — a mapped value is always a
string, so that is how the declarative surface says "nothing claimed", and the
platform stores it as `null` like every other clear:

```yaml
responses:
  - match: "ENDPOINT (\\d+) (UP|DOWN)"
    child_set:
      - type: output
        id: "$1"
        state:
          online: {group: 2, map: {UP: "true", DOWN: "false"}}
          offline_reason: {group: 2, map: {UP: "", DOWN: "not_responding"}}
```

A reason the file itself writes, as a literal or a `map:` value, has to be one
of the three codes or `""`. The Driver Builder's Validate and save,
`python -m openavc.drivers.check` and the community catalog refuse `parent_offline`
and a misspelled code, naming the three; a driver already installed with one
keeps loading, and its entry on the Installed list says what to fix. A reason
the device reports through a capture is stored as it arrives, except
`parent_offline`, which is dropped.

### BaseDriver Hooks Reference

These methods can be overridden in your driver subclass:

| Method | Required | Default Behavior |
|--------|----------|-----------------|
| `send_command(command, params)` | **Yes** | (abstract, must implement) |
| `connect()` | No | Auto-creates TCP or serial transport from DRIVER_INFO and config |
| `disconnect()` | No | Stops polling, closes transport, updates state |
| `on_data_received(data)` | No | No-op. Override to parse device responses. |
| `poll()` | No | No-op. Override to send status queries. |
| `_create_frame_parser()` | No | Returns `None` (uses delimiter framing). Override for binary protocols. |
| `_resolve_delimiter()` | No | Checks DRIVER_INFO, then config, then defaults to `b"\r"`. |
| `_handle_transport_disconnect()` | No | Sets connected=False, emits disconnect event. A drop before `connect()` finishes its handshake (`_post_connect()`) ends that connect instead, with no event. |

### When the device says no: `CommandRefusedError`

When the device refuses a command, raise `CommandRefusedError` from `openavc.drivers.base` with the device's reason, or a sentence of your own about the refusal:

```python
for line in reply.splitlines():
    if line.startswith("[ERROR]"):
        raise CommandRefusedError(line[len("[ERROR]"):].strip())
```

Send Command on the device page and a Quick Action button show that sentence, and so do a panel, a macro and every other place a command is sent from. Any other exception your `send_command` raises is shown nowhere: Send Command says "<device> couldn't run <command>. The Device Log on its page has the details.", a panel "<device> couldn't run <command>. Contact support.", and the exception, with its text, goes to that Device Log. A timeout reads "<device> did not respond in time." Write the refusal for the person on the device page, and keep passwords, tokens and file paths out of it.

`CommandRefusedError` is a `RuntimeError`, new in OpenAVC 0.37.1. A driver that also installs on an older server imports it this way, and raises a plain `RuntimeError` there:

```python
try:
    from openavc.drivers.base import CommandRefusedError
except ImportError:  # OpenAVC before 0.37.1
    CommandRefusedError = RuntimeError
```

### A value that must stay on its line

A name, a message or a path can hold a line break: a script, a variable or another device's text can put one there. On a protocol that ends a command at a line break, whatever follows it reaches the device as a second command. A YAML driver's `send` lines are checked for this by the platform. A Python driver builds its own lines, so check them in the one method that sends, before the line is queued for its reply and before the first of several lines goes out:

```python
from openavc.drivers.base import CommandParamError


def one_line(line: str) -> str:
    if "\r" in line or "\n" in line:
        raise CommandParamError("A name or value must be on one line. Take out the line break.")
    return line


async def _send_line(self, line: str) -> None:
    await self.transport.send((one_line(line) + "\r").encode("ascii"))
```

`CommandParamError` is for a value the driver will not send, and its sentence is shown wherever the command was run. A protocol that carries text inside a frame with a length, in JSON or in OSC does not need this: a line break there is part of the text.

### A command that can cut its own connection

Some commands change the network the driver is talking over: a switch's PoE off or port shutdown, a power-cycle of a port or an outlet, a change to the device's own address. Sent to the port or outlet that carries the server's own path to the device, the command cuts the connection it was sent over, and whatever the driver sends after it never arrives: a port meant to come back on stays off until somebody reaches the device another way. Handle each kind this way:

- **A cycle the device runs itself** (a power strip's outlet reboot, a switch's own timed PoE reset): send that. The power comes back on its own, whatever happens to the connection. Check on the equipment that the device really cycles: some firmware accepts a PoE reset and does nothing.
- **A cut the driver restores itself** (off, wait, on): refuse it before the cut when the port carries the server's path, and give the command a boolean `force` parameter that overrides the refusal. Read the switch's MAC address table. A port with more than one device behind it is an uplink. A port with one device is the server's own when that device's address is one of this computer's network adapters, or the one the switch lists for this session's address in its session and ARP tables (which also covers a server in a container). Send the restore from the cut's `finally` block, so it goes out whatever happened to the cut or the wait, and when it cannot be delivered raise `CommandPartialError` from `openavc.drivers.base` with a sentence saying what was left off and how to turn it back on. That sentence is shown as written, on the device page and on a panel.
- **A cut nothing restores** (PoE off, a port shutdown): the same refusal and `force` parameter.
- **A command meant to drop the connection** (a reboot, a reload, a change to the device's own address, a firmware update): no refusal. Declare `restarts_device_for` on it, so the drop reads as the device restarting rather than as a fault.

Refuse with `CommandRefusedError`, above, so whoever pressed the command reads why. When the table cannot be read, either let the command run and log a warning, as the example does, or refuse and say the table could not be read.

```python
import psutil


def this_computers_macs() -> set[str]:
    return {
        entry.address.replace("-", ":").upper()
        for entries in psutil.net_if_addrs().values()
        for entry in entries if entry.family == psutil.AF_LINK
    }


async def _refuse_if_own_path(self, port: str, params: dict, what: str) -> None:
    if params.get("force"):
        return
    try:
        macs = parse_mac_table(await self._send_request(f"show mac-addr-table interface {port}"))
    except Exception as exc:
        log.warning("[%s] Could not read the MAC table before %s on %s: %s", self.device_id, what, port, exc)
        return
    if len(macs) == 1 and macs[0] in this_computers_macs():
        raise CommandRefusedError(
            f"OpenAVC reaches this switch through port {port}. {what} there can disconnect "
            f"OpenAVC or power it off, and nothing would be able to undo it remotely. "
            f"Set Force to do it anyway."
        )
    if len(macs) > 1:
        raise CommandRefusedError(
            f"Port {port} has {len(macs)} devices behind it, so it is an uplink. {what} there "
            f"can cut this switch's own path back to OpenAVC. Pick the port the device is on, "
            f"or set Force to do it anyway."
        )
```

`CommandPartialError` is new in OpenAVC 0.32.0. In the community library, the NETGEAR M4250/M4350 driver's Disable PoE and Disable Port are the guard, and the AVPro Edge MXnet switch driver's Power-Cycle PoE Port is a cycle the driver restores.

### A command that takes a file, or hands one back

A Python driver's command can take a file the person picks, such as a firmware image or a certificate, and can hand a file back, such as a configuration backup. Declare a parameter of type `file`, and `returns_file: true` on a command that hands one back:

```python
DRIVER_INFO = {
    ...
    "commands": {
        "update_firmware": {
            "label": "Update Firmware From a File",
            "params": {
                "image": {"type": "file", "label": "Firmware", "required": True,
                          "accept": [".bin"], "max_bytes": 16_000_000},
            },
            "restarts_device_for": 120,
        },
        "back_up": {"label": "Back Up Configuration", "returns_file": True},
    },
}
```

`accept` lists the file-name endings the picker offers (case is ignored), and `max_bytes` is the largest file the parameter takes (leave it off for the platform's limit, 1 GiB). A file that does not fit is refused before it is uploaded. A file parameter takes none of the keys that shape a typed value (`default`, `values`, `min`, `max`, `pattern` and the rest).

Your `send_command` receives a `CommandFile` for the parameter: `.name`, `.size`, `await file.read()` for the whole file, or `async for chunk in file.chunks(65536)` for a large one, which is read off the server's disk a piece at a time. The device page's progress bar is how much of the file your driver has read, so read it in pieces as you send them. Return a `DeviceFile` to hand a file back:

```python
from openavc.drivers.command_files import DeviceFile

async def _back_up(self, params):
    data = await self._read_configuration()
    return DeviceFile("unit-config.json", data, "application/json")
```

These commands run only from Send Command on the device page and from a device audit, where a person can choose the file or save the one handed back. A macro, a trigger, a panel button, a script, a plugin, the cloud and the AI assistant are refused with "'Update Firmware From a File' takes a file, so it runs from Send Command on the device's page.", and none of them offers the command; it cannot be a Quick Action either. On the device page the command runs in the background, so a long one keeps going if the page is closed: the page shows the upload, then the driver taking the file, with a Stop button. Nothing is kept. The file is deleted when the command ends, and a file handed back once it has been downloaded. While the command runs, the device's traffic in the file's direction is recorded and logged as sizes, never bytes, so the Device Log and a device audit report show the file's name and size only. Declare `restarts_device_for` as on any command that restarts the device.

`file`, `accept`, `max_bytes` and `returns_file` are new in OpenAVC 0.37.2, and a server older than that does not install a driver that declares them.

### The `poll()` contract

Python drivers that override `poll()` **must propagate transport-level errors**. The polling loop catches `ConnectionError`, `TimeoutError`, `OSError`, and any `httpx.HTTPError` and counts them toward the missed-poll watchdog. After 3 consecutive dry polls, the platform flips `device.<id>.connected` to `False` and emits `device.disconnected.<id>`. When they failed for want of an answer (a timeout, not a refused port), the card reads *Not responding*, and the reconnects keep the device offline until it answers a poll or the liveness probe, as they do after the silence described next. For a driver on `http` or `serial`, or one with its own session, and no liveness probe, that answer is the first poll that raises none of those errors, so a `poll()` that catches a timeout and returns brings a silent device back online. A typed `auth_failed` is the exception: the device answered by refusing the credential, so the connection drops on the first one instead of sending it again on two more polls (below).

A poll that sends its queries and returns without awaiting the replies is watched too, when the driver uses the platform's `tcp`, `udp` or `osc` transport, overrides `on_data_received`, and has no liveness probe: three polls in a row that send something and get nothing back before the next poll take the device offline with `no_response`, and the reconnects keep it offline until it answers a poll. Anything that arrives counts, so poll something the device answers in every state it can be in. While held offline like that, the device still takes commands, since its connection is open: a Power On reaches a display that went quiet in standby. When the device may legitimately answer nothing in some state your driver can see (a display it knows is off, whose manual only promises replies when it is on), override `_silence_expected()` to return `True` while it is in that state: a poll that draws no reply then does not count. When your `poll()` sends nothing because the device's own state holds it back (a unit in standby that any command would wake), override `_poll_waits_on_device()` to return `True` after such a poll: a reconnect held offline then comes online once the device has answered anything on the new connection, instead of waiting for a poll that is not going to be sent. A driver that owns its session (its own socket or client) is not watched; its `poll()` has to notice silence itself.

Swallowing transport errors here causes `device.<id>.connected` to lie when the device is unreachable. **Do this:**

```python
async def poll(self) -> None:
    try:
        await self._refresh_state()
    except (httpx.ConnectError, httpx.TimeoutException) as exc:
        raise ConnectionError(f"Device not responding: {exc}") from exc
```

**Not this:**

```python
async def poll(self) -> None:
    try:
        await self._refresh_state()
    except (httpx.ConnectError, httpx.TimeoutException):
        log.warning("Poll failed — device not responding")
        # WRONG: device.<id>.connected will stay True forever
```

Protocol-level errors (unexpected response shape, expected device states like "in standby") may be handled inside `poll()` — those indicate the device is reachable but not in a queryable state, so they should not penalize the watchdog. If you raise `ValueError` or any non-transport exception, the platform logs it via `device.error.<id>` and continues polling.

If your driver doesn't use one of the platform transport classes (`TCPTransport`, `HTTPClientTransport`, `UDPTransport`, `OSCTransport`), use `_verify_reachable(host, port, timeout)` in `connect()` to confirm the device is alive before setting `connected=True`:

```python
async def connect(self) -> None:
    host = self.config.get("host", "")
    port = self.config.get("port", 1400)
    if not await self._verify_reachable(host, port, timeout=3.0):
        raise ConnectionError(f"Device at {host}:{port} not responding")
    # ...rest of setup, then set_state("connected", True)
```

**Declaring the offline reason.** When a device is offline, the platform publishes `device.<id>.offline_reason` (a stable code: `auth_failed`, `connection_refused`, `unreachable`, `no_response`, ...) and `device.<id>.offline_detail` (the sentence shown on the device card). Standard transport failures classify automatically. When your driver detects a failure the transport can't see — a rejected login, a device that accepts the socket but never speaks your protocol — raise a typed fault so the reason is exact:

```python
from openavc.drivers.base import BaseDriver, ConnectionFaultError

raise ConnectionFaultError(
    f"The device at {host}:{port} refused the username and password.",
    code="auth_failed",
)
```

The code becomes `offline_reason` verbatim and the message becomes `offline_detail`, with this device's passwords and other secrets of four characters or more shown as `***`, as in the log, so a message can quote what the device sent. Unknown codes raise immediately so a typo can't silently misclassify. Don't re-wrap transport errors that already carry their cause (a refused socket, a DNS failure) — re-raise those unchanged.

For a failure with no exception to carry it — a keep-alive loop that stopped hearing replies — there is nothing for the classifier to read, so hand it the reason and tear the link down in one call:

```python
self._force_disconnect("no_response", "The device stopped answering status queries.")
```

**Type the fault in *both* paths, or you lose the good reason on the next retry.** This is the mistake worth spelling out, because half of it is easy to miss. A driver typically notices a dead device two different ways, and authors reliably handle the first and forget the second:

```python
async def poll(self) -> None:
    try:
        reply = await self.transport.send_and_wait(b"STATUS?\r", timeout=3.0)
    except asyncio.TimeoutError:
        # (1) The reply never came. Easy to forget, because nothing threw
        #     until the timeout — and this is the common real-world failure.
        self._force_disconnect("no_response", "The device stopped answering status queries.")
        return

    if not reply.startswith(b"STATUS="):
        # (2) Something answered, but not this protocol. The path most
        #     drivers do type, because there is an obvious place to put it.
        raise ConnectionFaultError(
            "The device answered in a format this driver does not recognise.",
            code="no_response",
        )
```

Why both matter: the stashed reason is **cleared at the start of every `connect()` attempt**, on purpose, so one attempt's failure can't be blamed on the previous one. `no_response` is therefore accurate for exactly as long as it takes auto-reconnect to try again, which is now a matter of seconds. If the retry fails without a typed fault of its own, the platform falls back to classifying the raw transport error and the card changes to the generic `transport_disconnected` — "the connection dropped, retrying", when the truth is "the device is up and has stopped answering". So raise the typed fault from your handshake too (`_post_connect`), and the accurate reason survives every retry instead of one window.

**`auth_failed` also changes the retry policy.** The platform treats a credential rejection as non-transient: it tries once per user action, then pauses auto-reconnect until the credentials change (editing the device or pressing Reconnect tries again). That holds once connected too: a typed `auth_failed` raised from `poll()` or from your liveness probe takes the device offline on the first one, without counting toward the missed-poll or missed-probe limit, and a driver that logs in again on its connection and is refused can raise it, or call `self._force_disconnect("auth_failed", message)` from a background task. Text that merely reads like a refusal (a raw `401 Unauthorized`) is still counted as a missed poll, because an expired session looks the same; if your device's refusal is certain, raise the typed fault. This protects devices with brute-force lockouts, where every failed login counts toward blocking the controller's IP address. So classify precisely — raise `auth_failed` only for a genuine credential rejection, never a transport failure — and never send a login you know can't succeed: if the config has no password and the device requires one, raise the typed fault before contacting the device at all.

**What an `auth_failed` sentence says.** The device page adds the next step under it ("Fix the cause above, then press Reconnect", with a note that the sign-in details are under Edit when the driver has a `secret` config field), so the sentence says what the device refused, or which credential is missing: "The projector refused the PJLink password (PJLINK ERRA).", "The camera needs a username and password and none is entered." Don't say where to fix a credential ("in this device's settings", "under Edit Device", "check the username and password", "press Reconnect"): the card would give two instructions. A fix the device page cannot know still belongs: a fact about the device ("ONVIF users are created in the camera's web interface."), or a step that is not a credential, such as a pairing prompt to accept on the TV or a setup action to run.

**Other reasons that stop the retry loop.** `host_key_rejected`, `tls_cert_untrusted`, `invalid_config`, and `client_missing` are treated the same way, just less strictly: they get a couple of attempts (a device rebooting mid-scan can briefly present one) and then auto-reconnect stops, because nothing about retrying can clear them — someone has to change a setting, trust a certificate, or install a client. The device card says so, and Reconnect starts a fresh attempt.

**You never raise `write_stalled` yourself.** The platform raises it when a device keeps its connection open but stops reading it, so a send that can never land fails in seconds instead of parking the command forever. Your driver sees an ordinary `ConnectionError` from `transport.send()`, and the device goes offline and reconnects the way it does for any other drop — there is nothing to handle and nothing to declare.

**Nor `login_missing`.** The platform raises it before dialing when one of the device's settings holds `<saved on this system>`, the marker a project keeps where a login saved on that system goes, and the system has no login saved for that device. The device stops retrying at once, as it does with no address, and your driver is never sent the marker as a login.

**Network reasons never stop retrying.** `unreachable`, `connection_refused`, `no_response`, `write_stalled`, `bridge_offline` and `transport_disconnected` heal on their own, so the platform keeps trying for as long as the device is in the project, roughly every 5 seconds. There is no attempt limit and no give-up state: a device that is switched off overnight reconnects by itself when it comes back, with nobody opening the Programmer. This is why classifying precisely matters in both directions. Reporting a network condition as one of the permanent codes above strands a device that would have recovered on its own, and reporting a genuinely permanent fault as a network one means retrying something that can never work.

Two things follow for a driver author. A `connect()` that is expensive (spawning a process, a TLS handshake, a login round trip) will be attempted repeatedly against an absent device, so keep failure cheap and fast rather than doing work before the transport is known to be up. And a command sent to an offline device now triggers an immediate reconnect attempt as a side effect, which is how a panel button press brings a device back for someone who has no access to the Programmer.

### The liveness probe

Override `_liveness_probe()` when the link can die without the transport noticing and polling cannot tell: a push-mostly device you don't poll, a serial device, or one that streams data on its own so steadily that silence on the control channel never shows. A driver with a probe is not watched by the poll loop's silence check; the probe decides. The platform calls it every `HEALTH_INTERVAL_S` seconds (default 30) under a `HEALTH_TIMEOUT_S` deadline (default 5). Returning means the device answered; any exception is a miss. After `HEALTH_MAX_FAILURES` misses in a row (default 2) the platform drops the connection with `no_response` and `HEALTH_FAULT_MESSAGE`, then reconnects, and keeps the device offline until the probe returns. A reconnect is probed as soon as it opens, so return only when the device has answered, never because too little time has passed to call it silent. On that reconnect the deadline is `HEALTH_INTERVAL_S` instead, so a unit still starting up comes online when its late answer arrives; a probe that gives up on its own shorter deadline ends that wait early, so leave the deadline to the platform. Where the protocol needs a request timeout of its own (an HTTP client's), `self.held_offline` is `True` while the connection is waiting this way, so give the request at least `HEALTH_INTERVAL_S` while it is. `held_offline` is new in OpenAVC 0.42.0. On 0.41.0 and earlier, reading `self.held_offline` raises, which counts as a missed probe, so read it as `getattr(self, "held_offline", False)`: those releases then keep the probe's own deadline. A typed `auth_failed` is not a miss: it drops the connection at once and stops the retries. All four are class attributes you can override. `HEALTH_FAULT_MESSAGE` is shown under the device's **Offline** heading, so say what the device stopped doing ("The projector stopped answering status queries.") rather than opening with "Connected".

```python
async def _liveness_probe(self) -> None:
    try:
        await self._request("VERSION?")
    except DeviceRefused:
        return  # the device answered with an error: the link is up
```

- **Ask something every unit answers however it is set up**: a version or model query, a no-op, the protocol's own keep-alive. Never a zone, register, object or display ID from the device's configuration. Report a wrong setting where it shows: a sub-unit's fault, `last_error`, or a typed `invalid_config`.
- **Any reply counts, an error included.** Catch your protocol's error reply (a NAK, an exception response, an error frame) and return.
- **When every message is addressed to something configured**, as on a bus of displays that each answer only their own ID, ask the address that answered most recently on this connection, then the others, and raise only when none answers.
- **Never log back in from the probe.** Log in again on the connection you have when the device's refusal arrives. A rejected password is `auth_failed`, which stops the retries.
- **When the device's own state means the probe must not go out** (a unit in standby that any message would wake), override `async def _liveness_held(self) -> bool` to return `True` while it is in that state (platform 0.38.0). It is asked just before each probe: a held probe is not sent and not counted as missed, and a reconnect held offline comes online once the device has answered anything on the new connection (on the platform's `tcp`, `udp` and `osc` transports). An older platform never asks and sends the probe, so declare `min_platform_version` 0.38.0 in a driver that relies on it.

### Convenience Methods

These are available on every driver via the `BaseDriver` base class:

| Method | Description |
|--------|-------------|
| `self.set_state("power", "on")` | Sets `device.<device_id>.power` in the state store. Use a name you declared in `DRIVER_INFO["state_variables"]` — see "Declare every state variable you write" below |
| `self.get_state("power")` | Gets the current value of `device.<device_id>.power` |
| `self.delete_state("power")` | Removes `device.<device_id>.power` from the store entirely (for drivers that narrow their declared surface at runtime) |
| `await self.start_polling(15)` | Starts calling `self.poll()` every 15 seconds |
| `await self.stop_polling()` | Stops the polling loop |
| `await self._verify_reachable(host, port)` | Returns True if a TCP connection opens within the timeout |
| `self.local_address(host=None)` | The local address a connection your driver opens itself binds to (Settings > Network > Reach devices through), or `None` — see "The network adapter a session you own leaves through" above |
| `await self.transport.send(data)` | Send raw bytes to the device |
| `await self.transport.send_and_wait(data, timeout=5)` | Send and wait for the next response — see below |
| `await self.send_udp(payload, host=None, port=None, broadcast=False)` | One UDP datagram beside the transport, from a socket opened for the send; needs no connection — see "A datagram beside the transport" above |
| `await self.wake_on_lan(mac, host=None, port=9)` | The Wake-on-LAN magic packet for `mac`, to the broadcast address and to the host; returns the MAC normalized |
| `self.device_id` | The device's ID (e.g., `"projector1"`) |
| `self.config` | The device's config dict from project.avc |
| `self.events` | The EventBus instance (for emitting custom events) |

#### What `send_and_wait` actually gives you

Four things about it that decide how you write a driver, and none of them are guessable from the signature:

- **It returns `bytes`, and it returns exactly one message** — one complete frame as your frame parser delimited it, not "everything that arrived". On UDP that is one datagram; on HTTP, where every request is already a round trip, it is the whole response body encoded UTF-8.
- **`on_data_received` still fires for that same message.** The reply goes to the waiter *and* to your callback — the transport does both, always. So a driver that awaits a reply here and also parses in `on_data_received` will handle that frame twice. Pick one: either await replies and keep `on_data_received` for unsolicited pushes only, or ignore the return value and do all parsing in the callback.
- **Concurrent callers are already serialized for you.** TCP, serial and UDP hold the send lock across the whole send-and-wait, so a poll and a command can't interleave on one connection, and the response queue is drained before the send so a stale unsolicited frame can't be mistaken for your reply. You do not need a lock of your own. The flip side: an *unsolicited* message that arrives between your send and the device's answer is returned as the answer, so check the reply's shape before trusting it.
- **A timeout raises `asyncio.TimeoutError`; a link that drops mid-wait raises `ConnectionError`.** Neither returns `b""`, so `if not reply:` is not how you detect either one. See "Declaring the offline reason" above for typing these into a `no_response` the device card can show.

### If you declare `last_error`, the platform clears it

Plenty of drivers keep a `last_error` string for the things a device says
about itself: a rejected command, a response the driver could not parse. If
you declare one in `state_variables`, you write it and the platform clears
it — a poll that finishes cleanly, and that writes nothing to `last_error`
itself, resets it to empty. Empty rather than blank-because-unreported: the
device just answered, so "no error" is something the platform knows.

That means you do not need a clearing rule of your own, and you should not
add one. Rewrite the value each time the fault recurs and it stays on screen;
stop rewriting it and it goes away on the next good poll.

The reason for the rule is what the field is worth without it. Nothing used
to clear these, so a failure from three weeks ago and one happening right now
looked identical for as long as the device stayed connected — and a field
that cannot tell those apart is one people learn to skip past.

### Declare every state variable you write

`set_state()` accepts any name, but only the ones you list in
`DRIVER_INFO["state_variables"]` are real. A declared variable has a type, a
label, and a place in every binding picker, the Live State table and the
trigger editor. An undeclared one is a value in the store that nothing offers
you and nothing knows the type of — so a panel button cannot bind to it and a
trigger cannot watch it, even though the value is correct and updating.

Watch for the case where the name is built at runtime:

```python
# Wrong: writes lamp1_hours, lamp2_hours ... and declares none of them
for i, hours in enumerate(lamp_hours, start=1):
    self.set_state(f"lamp{i}_hours", hours)
```

Declare each name the loop can produce (`lamp1_hours` through `lamp8_hours`
here), or use a **child entity type** if the count is genuinely open-ended —
that is what child entities are for.

The platform tells you when this happens:

- **In the server log**, once per key, the first time the driver writes it:

  ```
  [projector_1] driver 'acme_projector' wrote state 'lamp2_hours', which it
  does not declare in DRIVER_INFO["state_variables"] — the value is live, but
  nothing knows its type and no binding picker will offer it
  ```

  It stays a warning at runtime on purpose: the value is correct and the
  device is working, and taking a room offline over a missing declaration
  would punish the user for an authoring slip.

- **In your tests**, as a hard failure. Set `OPENAVC_STRICT_DRIVER_STATE=1`
  and the same condition raises instead of warning:

  ```bash
  OPENAVC_STRICT_DRIVER_STATE=1 python -m pytest tests/
  ```

  Set it in your test harness so an undeclared write fails the suite you
  already run. OpenAVC's own test suite runs with it on.

The child-entity half of the API has always been strict: writing a property a
child type does not declare raises immediately, because that key would be an
orphan nothing lists.

### Device Log

All transport types (TCP, serial, HTTP, UDP) automatically log every send and receive at INFO level, tagged with the device ID. This means:

- **You do not need to add any logging code** for protocol traffic. It's built into the transport layer. (One exception, below: a secret the *device* hands you at runtime.)
- Every `TX` (sent) and `RX` (received) message appears in the Programmer IDE's device log, filterable by device.
- Text data is shown decoded. Binary data is shown as hex.
- Credentials are masked. Any config field you mark `secret: true`, and any field named like a credential (`password`, `token`, `api_key`, `passphrase`, `username`), has its **value** replaced with `***` wherever it appears in the log. So does a command parameter marked `secret: true` or named `password`, from the first time a command carries it. As with `redact_in_log` below, a value shorter than four characters is not masked in the log.

**Example log output** (automatic, no code needed):
```
[my_projector] TX: %1POWR 1
[my_projector] RX: %1POWR=OK
[my_projector] TX: %1POWR ?
[my_projector] RX: %1POWR=3
```

**When to add your own logging**: Use `log.info(f"[{self.device_id}] ...")` for semantic events that add meaning beyond the raw protocol. For example, interpreting a power state code into a human-readable value:

```python
from openavc.utils.logger import get_logger
log = get_logger(__name__)

async def on_data_received(self, data: bytes) -> None:
    # The transport already logged: [my_projector] RX: %1POWR=3
    # Add a semantic log for the interpreted meaning:
    if code == "POWR":
        state = {"0": "off", "1": "on", "2": "cooling", "3": "warming"}[value]
        self.set_state("power", state)
        log.info(f"[{self.device_id}] Power: {state}")
```

**If you build a transport yourself** — in `_create_transport()`, or in a driver that replaces `connect()` wholesale because it has no persistent connection — always pass `name=self.device_id`. If you forget, the log will show the IP address instead of the device name, device log filtering won't work, **and this device's credentials won't be masked** — the transport identifies whose secrets to mask by that name.

#### Secrets the device gives you: `self.redact_in_log()`

The automatic masking covers the credentials in the device's **config**, because those are the values the platform already knows are secret. It cannot know about a value the *device* invents at runtime — a session token returned by a login, a nonce. Your driver is the only thing that knows that value is a credential, so tell the platform once, as soon as you have it:

```python
async def _post_connect(self) -> None:
    # Transport up, device not yet declared connected — a login belongs here,
    # not in an override of connect(): raising fails the attempt cleanly
    # instead of flapping the device online and straight back off.
    reply = await self.transport.send_and_wait(b'{"method":"session.login", ...}')
    token = json.loads(reply)["result"]["session"]

    self.redact_in_log(token)   # <- from here on, the token reads as ***

    self._token = token
```

From that call on, the token is masked in TX/RX traffic **and** in any line your driver logs itself. Values shorter than four characters are ignored, so a trivial value can't blank unrelated log text.

Call it before you use the token, not after. The reply that *delivered* it was already logged by the transport before your code ran — the log the Programmer serves catches up (it re-masks on the way out), but the live log stream does not.

The download in the Log view and `GET /api/logs/recent` both apply this masking, so a log file you send to a manufacturer for support doesn't carry the site's passwords.

### Available Frame Parsers

Import from `openavc.transport.frame_parsers`:

| Parser | Use Case |
|--------|----------|
| `DelimiterFrameParser(b"\r")` | Text protocols with a line ending |
| `LengthPrefixFrameParser(header_size=2)` | Protocols with a length byte/word before the payload |
| `FixedLengthFrameParser(length=8)` | Protocols where every message is exactly N bytes |
| `CallableFrameParser(your_function)` | Custom protocols where you write the parsing logic |

`CallableFrameParser` calls your function with the current buffer and expects `(message, remaining)` or `(None, remaining)`. **The buffer you return is always what the parser keeps.** Return it unchanged to wait for more data, or return less of it to discard bytes that can never form a frame — leading garbage, or a frame whose checksum failed. Dropping bytes with no message is how a binary protocol resyncs, so write that branch rather than holding the bad bytes.

The first three never hand your driver an empty message. Two delimiters in a row, or a length of zero, are read past: `on_data_received()` is not called, and `send_and_wait()` keeps waiting for the reply. If a length of zero means something on your device, use `LengthPrefixFrameParser(header_size=2, include_header=True)`, which delivers the header.

`CallableFrameParser` delivers what your function returns, an empty message included. Return `(b"", remaining)` only when the device really answered with nothing but its terminator (a bare prompt that means "done"), since it also answers a waiting `send_and_wait()`. To drop bytes, return `(None, remaining)`.

All frame parsers accept an optional `max_buffer` parameter (default: 65536 bytes / 64 KB). If the internal buffer exceeds this limit (for example, when a device sends garbage data without proper delimiters), the buffer is automatically cleared to prevent unbounded memory growth and a warning naming the device is logged. A message that ends in a delimiter (the `delimiter`, or SLIP on OSC over TCP) is then dropped to its end, so its last part never reaches your driver as a reply.

### Available Binary Helpers

Import from `openavc.transport.binary_helpers`:

| Function | Description |
|----------|-------------|
| `checksum_xor(data)` | XOR all bytes together |
| `checksum_sum(data)` | Sum all bytes, masked to 0xFF |
| `crc16_ccitt(data)` | CRC-16/CCITT-FALSE |
| `hex_dump(data)` | Format bytes as a hex dump string for logging |
| `escape_bytes(data, escape_char, special)` | Escape special bytes |
| `unescape_bytes(data, escape_char, special)` | Reverse escape |
| `pack_length_prefix(value, size, endian="big")` | Encode a length header — `size` bytes, big or little endian |
| `encode_escape_sequences(s)` | Turn the escapes in a text string (`\r`, `\n`, `\t`, `\\`, `\xHH`) into the bytes they name; everything else goes out as UTF-8 |

`encode_escape_sequences` is the one to reach for when a delimiter or a command
suffix comes from a config field: a user types `\r` in a text box and means one
carriage return, not a backslash and an `r`. Unknown backslash sequences pass
through literally rather than raising, so a Windows path in a message body
survives.

---

## DRIVER_INFO Reference

Every driver, whether Python, YAML, or Driver Builder, defines the same metadata structure. Here's the complete reference:

### Required to load vs. required to publish

Two different bars, and mixing them up is the usual reason a finished driver
gets bounced from the catalog:

- **To load** — for a driver you drop into your own `driver_repo/` and use on
  your own system — the platform needs `id`, `name` and `transport`. Everything
  else is optional; a driver missing `manufacturer` still connects and works.
- **To publish** — to submit the driver to the community library — the
  published contract (`pythondriver.schema.json`) requires **nine** fields:
  `id`, `name`, `manufacturer`, `category`, `version`, `author`, `transport`,
  `description`, `source_url`. It also refuses any key it does not declare, so
  a stray typo'd key is an error rather than a shrug.

The example below shows the load bar, so the "Optional metadata" block is
optional *for you* and mandatory *for a submission*. Run
`python -m openavc.drivers.check <path>` (see [Checking the file against the
driver contract](#checking-the-file-against-the-driver-contract)) to be told
which bar a file currently clears, and see
[contributing-drivers.md](https://github.com/open-avc/openavc-drivers/blob/main/docs/contributing-drivers.md)
for the rest of the submission checklist.

```python
DRIVER_INFO = {
    # --- Required to load ---
    "id": "unique_driver_id",        # Lowercase, underscores only
    "name": "Human-Readable Name",
    "transport": "tcp",              # "tcp", "serial", "http", "udp", or "osc"

    # --- Optional to load, REQUIRED to publish ---
    "manufacturer": "Generic",
    "category": "utility",           # projector, display, switcher, etc.
    "version": "1.0.0",
    "author": "Your Name",
    "description": "What this driver does.",
    "source_url": "https://github.com/you/your-repo",   # where the driver lives

    # --- Help text (shown in UI and used by AI assistant) ---
    "help": {
        "overview": "Brief description of what this driver controls.",
        "setup": "Step-by-step setup instructions for connecting the device.",
        # Optional third key: shown on the device's page when it is offline.
        "connection": "Check that Network Control is on in the on-screen menu.",
    },

    # --- Connection defaults ---
    "default_config": {
        "host": "",
        "port": 23,
        "poll_interval": 15,
    },

    # --- Config fields shown in "Add Device" dialog ---
    "config_schema": {
        "host": {
            "type": "string",
            "required": True,
            "label": "IP Address",
        },
        "port": {
            "type": "integer",
            "default": 23,
            "label": "Port",
        },
    },

    # --- State properties this driver exposes ---
    "state_variables": {
        "power": {
            "type": "enum",
            "values": ["off", "on"],
            "label": "Power State",
            "help": "Current power state of the device.",
        },
        "volume": {
            "type": "integer",
            "label": "Volume",
            "help": "Current volume level (0-100).",
        },
    },

    # --- Commands this driver accepts ---
    "commands": {
        "power_on": {
            "label": "Power On",
            "params": {},
            "help": "Turn on the device.",
        },
        "set_volume": {
            "label": "Set Volume",
            "params": {
                "level": {
                    "type": "integer",
                    "min": 0,
                    "max": 100,
                    "required": True,
                    "help": "Volume level 0-100.",
                },
            },
            "help": "Set the audio volume level.",
        },
    },

    # --- Protocol declarations (catalog metadata) ---
    "protocols": ["acme_text"],

    # --- Discovery declarations (optional — fingerprints + hints) ---
    "discovery": {
        "tcp_probe": {
            "port": 23,
            "send_ascii": "VERSION?\r\n",
            "expect": "ACME",
            "extract_manufacturer": "Acme",
        },
        "oui": ["aa:bb:cc"],            # hint; produces "possible" state
    },

    # --- Where routing lives (optional — only for devices that switch) ---
    # Same shape as the YAML block; see the `routing` section above for when
    # it is worth declaring and when the platform works it out on its own.
    "routing": {
        "destination_child_type": "output",
        "source_child_type": "input",
        "command": "route",
        "planes": [
            {"label": "Video", "route_property": "input"},
        ],
    },
}
```

---

## Testing Your Driver

### Checking the file against the driver contract

Before you run anything, check the file itself:

```bash
python -m openavc.drivers.check path/to/my_driver.py
python -m openavc.drivers.check path/to/my_driver.avcdriver
python -m openavc.drivers.check data/driver_repo/          # a whole folder
```

It reads the file without running it and reports keys the contract does not
declare, along with a spelling suggestion where there is an obvious one:

```
my_driver.py: error: commands.power_on: unknown key 'labl' (did you mean 'label'?)
```

A misspelled key is the failure worth catching here. It does not raise
anything — the section it belongs to simply never takes effect, so the driver
loads and the feature is quietly missing. That matters more for a Python driver
than a YAML one: a `.avcdriver` gets live feedback in an editor from its
`# yaml-language-server:` schema line, and there is no equivalent for a
`DRIVER_INFO` dict.

It also checks that each value is the kind the contract declares, naming the
field and what it must be:

```
my_driver.avcdriver: error: on_connect: must be a list; write a single entry as a one-item list
my_driver.avcdriver: error: version: must be a string; put it in quotes
```

The second is the YAML trap: `version: 1.0` is a number until it is quoted.

Where a field takes a number, the number must be finite. YAML reads `.inf` and
`.nan` as numbers, and the check refuses both, as it does a number past about
1.8e308:

```
my_driver.avcdriver: error: state_variables.level.max: must be a finite number, not .inf
```

From OpenAVC 0.42.1 each value is also checked against the form, range and
length the community catalog requires. A text is held to its form (a `version`
written as three numbers, a `source_url` that starts with `http://` or
`https://`, a lowercase `tags` entry, an OSC `address` that starts with `/`), a
number to its range (a port from 1 to 65535), and a text or list that must not
be empty to having something in it (an `enum` state variable, a child type's
included, lists at least one value, each a bare value or a `{value, label}`
pair):

```
my_driver.avcdriver: error: ports[0]: must be from 1 to 65535, not 70000
my_driver.avcdriver: error: commands.volume.address: must start with /
my_driver.avcdriver: error: state_variables.scene.values: must list at least one entry
```

A response rule writes, and gates its `only_when:` on, the state variables the
driver declares, so a misspelled name is caught here rather than on the device:

```
my_driver.avcdriver: error: Response Rule 3: set 'powr' writes a state variable this driver does not declare (did you mean 'power'?); declare it under state_variables
```

A sub-unit's fault reason is one of the codes a driver may write:

```
my_driver.avcdriver: error: Response Rule 4: child_set[0]: state 'offline_reason' maps 'DOWN' to 'not_respondng', which is not a child fault code (did you mean 'not_responding'?); write not_fitted, not_responding or service_fault, or "" for none
```

The same checks run in the Driver Builder's Validate and save and in the
community catalog. A driver already installed that has one of these mistakes
keeps loading: its entry on the Installed list, and the answer to an upload,
say what to fix.

A Python file is read the way Python reads it when the driver loads. The
invisible byte-order mark some editors put at the start is ignored, and a
coding line such as `# -*- coding: latin-1 -*-` names the encoding the rest of
the file is in. A file Python cannot read at all, such as one whose coding line
names an encoding Python does not know, is an error here, in the community
catalog and in the Code view, which says why it cannot open the file. When the
Code view saves a file with a coding line, it writes the file in that encoding.
If a character cannot be written in that encoding, it refuses the save and
names the line.

A Python driver's `DRIVER_INFO` is held to the same rules as a `.avcdriver`
for the sections both kinds of driver declare: each state variable, each child
type, each command's parameter aids (`pattern`, `min`/`max`, the pickers)
and what its `sets:` and `query_for:` name, the `push:` block and the
`routing:` block. The message names what to write instead where there is one:

```
my_driver.py: error: State variable 'relay_1': unknown type 'bool'; use 'boolean'
my_driver.py: error: push: missing or unknown 'type' (supported: multicast, sse, tcp_listener, http_listener, udp_listener)
```

How a YAML command sends (`send`, `path`, `address`) and a device setting's
`write` block are YAML rules, and a Python driver is never held to them. Its
`transports` list is checked against every transport a Python driver can use. A `map` on a command's parameter is applied only for a YAML
driver, so a Python driver is told to remove it. The checker, the community catalog and the Code view's
Save & Reload refuse these mistakes. A Python driver already installed that
has one keeps loading, and its entry on the Installed list says what to fix.
A product with OpenAVC built in that describes itself with one still connects,
and its device page names it.

A Python driver's simulator (`my_driver_sim.py`, beside the driver) is checked
with it. Its `SIMULATOR_INFO` takes the keys a `simulator:` section takes, plus
`driver_id`, `name`, `transport`, `default_port`, `category`, `delimiter` and
`tls`. A value of the wrong kind is an error. A key the simulator never reads is
a warning naming the key you probably meant:

```
my_driver.py: warning: my_driver_sim.py: SIMULATOR_INFO: unknown key 'errors' (did you mean 'error_modes'?); the simulator does not read it
```

A section left empty (`polling:` with nothing under it) loads as if it were not
there, and so does a simulator setting left empty (`initial_state:` with
nothing under it, or `"initial_state": None`). Leave it out of a driver you
publish all the same: older OpenAVC releases refuse a driver with an empty
section, so the community catalog asks you to remove it.

The command exits non-zero when anything is wrong and prints nothing when a
single file is clean. It needs no project, no server and no particular folder
layout, so it works on a driver you will never publish. `python -m
openavc.simulator.validate` runs the same check before its own, so you get it either
way.

It also checks that the parts of your driver agree with each other. Several
things in a driver are references to something else in the same file, and a
reference pointing at nothing used to load cleanly and fail only when somebody
pressed the button:

```
my_driver.py: error: commands.set_zone_level.params.zone: child_type 'zne' is not a declared child_entity_type (declared: zone)
my_driver.py: error: actions[3]: command 'query_evrything' is not a declared command
my_driver.py: error: commands.set_zone_level.params.zone: max 99 is above child_entity_types.zone.id_format.max (32) — the gate would accept an id the child type cannot have
```

Each of those is worth knowing about because none of them announces itself:

- A **`child_type` naming no declared type** falls back to plain integer
  handling when the command runs, so the error blames the value the user typed
  rather than the driver that misspelled the type.
- An **`actions` entry naming a command that does not exist** still renders a
  live button on the device page. Pressing it fails.
- A **`child_id` parameter whose `min`/`max` disagree with the child type's
  `id_format`** lets an id through that the type cannot have.

It also says what it could **not** check. A `DRIVER_INFO` value built by code
rather than written out as a literal cannot be read from the source, and the
keys nested under it go unchecked — the command names those spots rather than
passing over them:

```
my_driver.py: note: 1 value(s) could not be read from the source (built from a
constant, a call or a comprehension); keys nested under them are unchecked:
commands.set_input.params.input.values
```

Nothing that holds such a value is judged, so a label read from a table is
never reported as a missing label. The checker names each part it left
unchecked:

```
my_driver.py: note: not checked: state_variables.power (holds a value that
could not be read from the source)
```

The same applies to a reference whose *target* is built at runtime. If your
driver fills in `commands` in code — a legitimate pattern when the device
tells you what it supports — the checker cannot know whether an action's
command exists, so it skips that reference and says so rather than guessing:

```
my_driver.py: note: not checked: 6 action/quick_action reference(s) into
commands, because commands is only partly visible (15 key(s) read, the rest
merged or built at runtime)
```

A skip is never a pass. It is the command telling you which of your
declarations it had no way to verify.

For a `.avcdriver` it also prints the warnings the Driver Builder shows. A
warning never changes the exit code and never stops the driver from saving or
loading. Two of them describe how the driver will behave against a device:

```
my_driver.avcdriver: warning: At the largest roster this driver accepts (Output Count 128), each poll sends 257 lines, 25.7 s at 100 ms apart, longer than the 10 s poll interval: the device answers polls more than half the time, and each reading refreshes every 35.7 s. Poll less per child, set a longer poll_interval, or lower the roster's max to the largest unit the driver supports.
my_driver.avcdriver: warning: Nothing notices if the device stops answering over serial: polls over serial are not checked for a reply, and there is no liveness block, so the device reads connected for as long as the connection stays open. Add a liveness block that asks something the device answers in every state.
```

- **A poll longer than its interval.** Each poll line waits the
  `inter_command_delay` after it, or 50 ms over TCP or serial when none is set,
  so a poll's length is its line count times that spacing. The check counts the
  lines at the driver's default config, and again with each child roster that a
  config field sizes at the largest value the driver accepts (the field's `max`,
  else the child id's `max`).
- **A device that could stop answering unnoticed.** A driver that reads replies
  over TCP, UDP or OSC and polls is taken offline when its polls stop drawing
  replies. Over serial, or with no poll, nothing does that unless the driver has
  a `liveness` block.

### Without hardware (simulation mode)

Use the built-in device simulator, for a serial driver as for a network one. Save the driver, add a device that uses it, then click **Simulate Devices** (the play button at the bottom of the sidebar) and **Start Simulation**. The simulator also runs as a standalone process:

```bash
python -m openavc.simulator --config sim_config.json
```

The simulator auto-generates behavior for all YAML drivers. For more realistic simulation, add a `simulator:` section to your driver (see "Adding Simulation Support" above).

### With the server

```bash
python -m openavc.main
```

Then open the Programmer UI at `http://localhost:8080/programmer`:

1. Go to **Devices** > **Add Device**.
2. Select your new driver from the dropdown.
3. Enter the connection details.
4. Use the **Command Testing** section to send commands and see state updates.

### Checks that run automatically

A driver is proven on the equipment it controls. Run it against a real unit, and use a [Device Audit](device-audit.md) to record what the unit actually did with it. While you have no unit, running it against its simulator checks that it loads, connects and parses the replies it expects. The simulator is built from the same reading of the protocol as the driver, so that run proves nothing about the device: the driver stays `verified: false`, with its models `untested`, until it runs on the real thing.

You do not write tests for a driver you contribute to the [community driver repository](https://github.com/open-avc/openavc-drivers). Its CI checks every driver the same way: the driver file against the contract, the catalog entry, and, for a Python driver that ships a simulator, a connect, one command and a disconnect on the real platform. Its [contributing guide](https://github.com/open-avc/openavc-drivers/blob/main/docs/contributing-drivers.md#what-ci-checks) lists every check and how to run them yourself.

The one test that repository keeps for a single driver is protocol math in a Python driver: a checksum, a binary frame or a level encoding, checked against the manufacturer's own worked example.

## Adding Simulation Support

The OpenAVC Simulator (included with OpenAVC at `openavc/simulator/`) lets your driver work without real hardware by running a fake protocol server. YAML drivers get basic simulation automatically. Python drivers need a companion `_sim.py` file.

### YAML Drivers: Add a `simulator` Section

All YAML drivers auto-generate basic simulation from their commands and responses. For more realistic behavior, add a `simulator:` section to your `.avcdriver` file:

```yaml
simulator:
  initial_state:
    input: 1
    volume: 50
    mute: false

  delays:
    command_response: 0.03   # seconds before responding

  controls:
    - type: slider
      key: volume
      label: Volume
      min: 0
      max: 100
      step: 1
    - type: toggle
      key: mute
      label: Mute
    - type: select
      key: input
      label: Input
      options: ["1", "2", "3", "4"]

  command_handlers:
    # Simple template: match a pattern, set state, respond
    - receive: '(\d+)!'
      set_state: { input: "{1}" }
      respond: "In{1} All\r\n"

    # Script handler: inline Python for complex logic
    - match: '(\d+)V'
      handler: |
        level = int(match.group(1))
        level = max(0, min(100, level))
        state["volume"] = level
        respond(f"Vol{level}\r\n")

  # Enable push: state changes are pushed to connected drivers
  push_state: true

  # Optional: override push format for specific variables
  notifications:
    mute:
      'true': 'Amt1'
      'false': 'Amt0'

  error_modes:
    garbled_response:
      behavior: corrupt_response
      description: "Corrupted data on the wire"

  # Optional: how much the device can take in (off until switched on in the Simulator UI)
  capacity:
    rx_buffer: 64       # bytes it holds before it reads them
    process_ms: 20      # milliseconds per message before it takes the next
    on_overflow: discard

  # Optional: the device serves one control connection at a time (TCP devices)
  single_client: newest
```

**Key sections:**

| Section | Purpose |
|---------|---------|
| `initial_state` | Default values when simulation starts |
| `delays` | Response timing: `command_response` is how many seconds the device waits before each reply (0 answers at once). Left out, it waits 0.005 seconds. Set it to how fast the device answers: the device answers one line at a time, so a slow reply holds up the lines behind it. The driver's `inter_command_delay` spaces what the driver sends and does not change it. An MQTT or SNMP device answers at once. |
| `controls` | UI controls in the Simulator dashboard (sliders, toggles, buttons) |
| `push_state` | Enable push behavior (state changes sent to connected drivers) |
| `notifications` | Optional overrides for the push format on state changes |
| `command_handlers` | How the simulator responds to commands |
| `state_machines` | Devices that take time to change state (projector warm-up, cooldown) |
| `error_modes` | Failure scenarios for testing error handling. Every simulator already offers `communication_timeout` ("Device stops responding"); declare the ones particular to the device |
| `capacity` | How much the device can take in at once, for the Simulator UI's **Capacity** setting (requires OpenAVC 0.37.0) |
| `single_client` | What a device that serves one TCP control connection at a time does when another arrives: `newest`, `oldest` or `reject` (takes effect on OpenAVC 0.38.0; an older release ignores it) |

**Escapes.** `respond` and `notifications` take the escapes a command's `send` does: in single quotes, `'\x02PWR 1\x03\r'` and `'PWR 1\xFE'` go out as the bytes they name. An HTTP reply and an event-stream or webhook message go out as written. In a script handler, `respond("...")` sends the text your Python says; for a byte above 7F, pass bytes: `respond(b"PWR 1\xfe")`. The simulator recognizes a command written with escapes the same way, by the bytes the driver sends. Before OpenAVC 0.43.0, the simulator sent an escape typed in single quotes as the characters you typed, `\x03`.

**Capacity.** A device reads what it receives into a buffer of fixed size and works through it one message at a time; what arrives while the buffer is full is lost. The simulator models this when **Capacity** is switched on for a device in the Simulator UI, so a driver that sends faster than the device can take in fails in the simulator the way it fails on the device. Declare the device's numbers here: `rx_buffer` (bytes it holds before it reads them; what arrives beyond that is lost) and `process_ms` (milliseconds it spends on each message before it takes the next), both required, and `on_overflow`: `discard` (the default; it carries on with what it kept) or `silence` (it stops answering until the connection closes; over UDP or OSC, until Capacity is switched off). `process_ms` is not `delays.command_response`, which is how long a reply takes; the simulator answers one message at a time, so a message takes the longer of the two. A driver that declares nothing gets the simulator's own numbers. The setting covers TCP, serial, UDP and OSC devices; HTTP devices have none.

**One connection at a time.** Many displays and projectors serve one TCP control connection and no more, and what they do when a second one arrives decides whether anything else that connects (a scan, a connection test, a second controller) takes the device from its controller. `single_client` says which: `newest` (the new connection takes over; the one already open gets no more answers and is not closed, so its controller hears nothing until it reconnects), `oldest` (the connection already open keeps the device; the new one stays open and gets no answers, not even a greeting) or `reject` (the new one is closed as soon as it opens). The simulated device behaves this way from the start, and the Simulator UI's **Connections** setting changes it per device. A connection that stops getting answers gets none until it reconnects. Leave it out for a device that answers every connection, and declare what the device was seen to do, not what its manual implies.

**Controls.** A `controls` list replaces the controls the Simulator UI builds from the state variables with the ones you list. Each entry names its `type`; the fields in bold are the ones the control cannot be drawn without:

| Type | What it draws | Fields |
|------|---------------|--------|
| `power` | A power button with a light | **`key`**, `label` |
| `select` | A row of buttons, one per option | **`key`**, **`options`** (the values the buttons set, each as the state key holds it: text, a number or true/false), `labels` (the text on an option's button, keyed by the option), `label` |
| `slider` | A slider with its value beside it | **`key`**, **`min`**, **`max`**, `step`, `unit`, `label` |
| `toggle` | An on/off button that shows its label with ON or OFF | **`key`**, `on_value` and `off_value` (what the state key holds when it is on and off, such as `1` and `0` or `"ON"` and `"OFF"`; true and false when left out), `label` |
| `matrix` | An input by output routing grid | **`inputs`**, **`outputs`**, **`state_pattern`** (the state key holding an output's input, with `{output}` for its number), `input_labels`, `output_labels`, `label` |
| `meters` | Level bars, one per channel | **`channels`**, **`key_pattern`** (with `{ch}` for the channel's number), `mute_pattern`, `label` |
| `presets` | Preset buttons | **`key`**, `count` (numbered buttons) or `names` (named ones), `label` |
| `group` | Other controls under one label | **`controls`** (a list of controls), `label` |
| `indicator` | A read-only display of the key's value | **`key`**, `label`, `color_map` (the color shown for a value, keyed by the value) |

Validate, the Builder's save, `python -m openavc.drivers.check` and the community catalog refuse a control of any other type and name the nine; they also refuse one missing a field in bold, and a value of the wrong kind, such as an option written as a mapping. A driver that already holds one still loads, with the problem shown on its entry under Installed, and the Simulator UI shows "Unknown control type" in the place of a control whose type it does not draw. A toggle, group or indicator with no `label` shows "undefined" where its label goes. A key a control does not list is left alone.

**Push behavior** is opt-in. Set `push_state: true` to enable it. When enabled, state changes from the simulator UI are pushed to connected drivers using the driver's existing response format. When more than one response rule sets the same value (a rule for the device's special codes ahead of the general one), a push takes the form of the first rule that reads the value back, so 400 goes out as `00400` when the general rule reads five digits. Only set this for devices that actually send unsolicited updates (e.g., Extron verbose mode, Shure subscriptions). Without it, the simulator is poll-only unless it has `notifications`, which are sent with or without `push_state`. **Notifications** are optional overrides for the push format. If your device uses a different format for unsolicited messages (for example, value-specific strings like `Amt1`/`Amt0` instead of `Amt{value}`), add a `notifications` section to override the format. With `push_state: true`, a change a notification covers goes out as that notification alone, not the standard push followed by it; a value with no notification still gets the standard push. Use `'*'` as the key to match any value with `{value}` as a placeholder, or use specific values like `'true'`/`'false'`, matched the way a value map matches (see [Value maps](#value-maps)). A notice that reports several fields at once fills the others with `{state.<key>}`, the current value of another simulator state key (in the device's own numbers when it declares `scale` or `offset`), and takes the same format specs (`{state.in1_mute:d}`). The catalog build does not raise `min_platform_version` for it, so set `min_platform_version: "0.37.0"` yourself.

**State machines** model a device that takes time to change state, so your driver meets the same waiting and refusing a real one does. Add a `state_machines:` block; each machine declares its `states`, the `initial` one, and the `transitions` between them:

```yaml
  state_machines:
    power_state:
      # Quote "off" and "on". YAML reads them bare as booleans, so an
      # unquoted list becomes [false, "warming", true, "cooling"] and the
      # machine publishes True/False where your response patterns expect
      # the words — a state variable that silently never updates again.
      states: ["off", warming, "on", cooling]
      initial: "off"
      transitions:
        - { from: "off",   trigger: power_on,  to: warming }
        - { from: warming, after_seconds: 30,  to: "on" }     # timed, no command
        - { from: "on",    trigger: power_off, to: cooling }
        - { from: cooling, after_seconds: 90,  to: "off" }
        - { from: cooling, trigger: "*", reject: true }       # ignore everything while cooling
```

A `trigger` names one of your `commands`; `after_seconds` fires on a timer instead, which is how warm-up and cooldown run without anyone sending anything. `reject: true` makes the simulator swallow the command and answer nothing, the way a projector ignores input changes mid-cooldown — the case that catches a driver assuming every command gets a reply. The machine publishes its current state under its own name (`power_state` above), so responses and controls can read it like any other state variable. A transition naming a trigger exactly always beats a `"*"` catch-all, so the order you list them in doesn't change behavior.

For the complete simulator guide with all control types, state machines, and Python simulators, see the Writing Simulators documentation in the driver repository.

---

## Troubleshooting

### State variables not updating

**Symptom:** Commands send successfully but state variables stay at their default values.

**Common causes:**

1. **Wrong delimiter.** If the delimiter doesn't match what the device sends, messages are never split correctly and response patterns never see a complete line. Check your device's protocol manual. Try `\r\n`, `\r`, and `\n`. Use the Test tab to see raw responses.

2. **Response pattern doesn't match.** Open the device log in the Programmer IDE and look at the `RX` lines. Copy the exact text and test your regex pattern against it. Common mistakes:
   - Forgetting to escape special regex characters (`.`, `(`, `)`, `+`, `*`)
   - Pattern expects `"Vol45"` but device sends `"Vol 45"` (extra space)
   - Pattern is case-sensitive but device sends mixed case

3. **Wrong capture group number.** `$1` refers to the first set of parentheses in the pattern. If your pattern is `Vol(\d+)\s+(\w+)` and you want the second group, use `$2`.

4. **Type coercion mismatch.** If the type is `integer` but the captured value is `"abc"`, it falls back to storing the raw string and logs a warning. Check that the captured text is actually numeric.

5. **Config placeholders in patterns.** If your response pattern uses config values like `{level_control}`, make sure the config field exists and has a value. These are substituted before the regex is compiled, as plain text: a value's `.` matches a dot, not any character.
6. **Wrong port or wrong driver.** When three polls in a row bring replies that no response rule reads, the device log has a warning naming the last reply, or saying that none of them ends the way the driver expects.

### Commands not sending or silently failing

**Symptom:** Clicking a command in the UI does nothing, or the device doesn't respond.

**Common causes:**

1. **Device not connected.** Check the connection status in the Devices view. If it shows disconnected, verify the IP address and port.

2. **Missing parameter.** If a command uses `{input}` but the parameter isn't provided, the command may fail silently. Check that all required parameters are filled in.

3. **Wrong escape sequences.** The command string `{input}!\r` needs the `\r` to be inside quotes in YAML. In the Driver Builder UI, escape sequences are handled automatically.

4. **Inter-command delay too high.** If you set a long delay (e.g., 5 seconds), commands queue and appear unresponsive.

### Driver doesn't appear in the Add Device dialog

**Symptom:** You saved a driver but it doesn't show up when adding a device.

**Common causes:**

1. **Validation error on save.** The Driver Builder names the tab that holds the error, and the error is listed at the top of that tab. Common issues: missing `id` or `name`, invalid transport type, malformed regex in a response pattern.

2. **Duplicate driver ID.** A save that gives a driver another driver's ID, new or renamed, is refused, and the General tab says `Another driver named "acme_sw4" already exists. Choose a different ID.` Driver IDs must be unique across all sources (built-in, community, user-created).

3. **An ID with other characters.** A new driver, a rename, an import, the Code view's **New Driver** and `python -m openavc.drivers.check` refuse an ID with anything but lowercase letters, digits and underscores: `id: 'acme.widget' can use only lowercase letters, digits and underscores`. A driver already installed under such an ID keeps working under it: it opens, saves, exports, imports and deletes as before, and the devices that use it are not affected. Its page under **Installed** says a new driver's ID cannot use those characters.

4. **The file already holds another driver.** A save never writes over a driver file that holds a different driver. A new driver or a rename is refused with `The file acme_widget.avcdriver already holds another driver, "acme.widget". Choose a different ID.`; a save that keeps its ID says to rename or delete the other driver first.

5. **Python driver missing DRIVER_INFO.** For Python drivers, the file must contain a class that inherits from `BaseDriver` and has a `DRIVER_INFO` dict with at least `id`, `name`, and `transport`.

6. **File not in the right directory.** Drivers must be in `driver_repo/` (or `openavc/drivers/definitions/` for built-in drivers). The directory is scanned at startup.

### Device reconnects constantly

**Symptom:** The device connects, then immediately disconnects and reconnects in a loop.

**Common causes:**

1. **Authentication failing.** Some devices close the connection if authentication fails. Check if the device requires a password or API key.

2. **Wrong protocol.** If you connect a text-protocol driver to a binary-protocol device (or vice versa), the device may reject the malformed data and close the connection.

3. **Firewall or network issue.** The device may be accepting the TCP connection but dropping it due to a firewall rule or access list.

---

## Using AI Assistants

If you use an AI coding assistant (Claude, ChatGPT, Copilot, etc.), point it at this page and at the `AGENTS.md` file in the [community driver repository](https://github.com/open-avc/openavc-drivers/blob/main/AGENTS.md). This page is the reference for the driver formats themselves; `AGENTS.md` covers what that repository expects of a submission — naming, layout, driver metadata, validation, worked examples, and the runtime behaviors that are easy to get wrong. Alongside it are two generated JSON Schemas, [`avcdriver.schema.json`](https://github.com/open-avc/openavc-drivers/blob/main/avcdriver.schema.json) and [`pythondriver.schema.json`](https://github.com/open-avc/openavc-drivers/blob/main/pythondriver.schema.json), which give an assistant the machine-readable field list. The repository also includes `scripts/build_index.py` (run with `--check` to validate without writing) that your assistant can use to verify its work — it validates the schema, regex patterns, and catalog consistency.
