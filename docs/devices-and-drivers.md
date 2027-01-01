# Devices and Drivers

How to add AV equipment to your project, test connectivity, and manage drivers.

> See [Getting Started](getting-started.md) if you haven't installed OpenAVC yet.

## Adding a Device

Use the search box at the top of the device list to filter by name, ID, or driver.

1. Click **Devices** in the sidebar
2. Click **Add Device**
3. Select a driver from the dropdown (e.g., "PJLink Class 1 Projector"). Type in it to search by name, manufacturer or category. Several words narrow it down: a driver is listed when it has every word, in any order
4. Enter a Device ID (e.g., `projector_main`). This is the name used in macros and scripts, so keep it short and descriptive.
5. Enter a display name (e.g., "Main Projector"). This is what appears in the UI.
6. Configure connection settings (host, port, etc.). Defaults are pre-filled from the driver. A device that supports serial shows a connection picker with three choices: **Network (IP)**, **Direct serial** (pick a serial port detected on this server, including USB-to-serial adapters), or **Through a bridge** (route it over a serial-to-Ethernet bridge such as a Global Cache iTach). See [Connecting Devices Through a Bridge](connecting-through-a-bridge.md). A field marked with a red asterisk is required: the device is not added until it is filled in, and the message names the field.
7. Click **Add Device**. The device's page opens

Some drivers come with a ready-made panel page for the device. The device's page then shows a picture of it, and **Add this page** puts it in your project, connected to the device. See [The Page a Driver Comes With](collections.md#the-page-a-driver-comes-with).

The Device ID is permanent and referenced everywhere. Choose a convention and stick with it. Common patterns:

| Convention | Example |
|-----------|---------|
| `type_location` | `projector_main`, `display_lobby` |
| `type_number` | `projector_1`, `switcher_1` |
| `room_type` | `br201_projector`, `br201_switcher` |

## Serial and USB-to-Serial Connections

A driver that speaks RS-232 can connect either directly to a serial port on the machine running OpenAVC or [through a bridge](connecting-through-a-bridge.md). For a direct connection, choose **Direct serial** in the connection picker and pick the port from the list.

Inexpensive USB-to-serial adapters show up here automatically. Plug one into the OpenAVC server and it appears as a selectable port, named like `COM3` on Windows or `/dev/ttyUSB0` on Linux. The list shows the server's own ports, so the adapter must be plugged into the machine running OpenAVC, not the computer you are browsing from. Click **Refresh** after plugging one in, or choose **Enter path manually** for a port that is not attached yet. On Linux, a serial port belongs to the `dialout` group, and the account OpenAVC runs as joins it each time the service starts; in Docker, the compose file's `group_add` lines give it the group ([Deployment](deployment.md)).

When you pick a USB adapter that reports a serial number, OpenAVC saves that serial number and reconnects to the adapter even if the operating system assigns a different port name after a reboot or replug. While that adapter is unplugged, the device stays offline and its card says the adapter is not plugged in, even if another adapter now has its old port name, and it reconnects once the adapter is plugged back in. If you replace the adapter, choose the new one under **Edit**. Some low-cost adapters all report the same serial number. When two attached adapters do, OpenAVC tells them apart by port instead, and the picker says so: if you move one of their cables to another USB socket, choose its port again under **Edit**. The baud rate, parity, data bits, stop bits and flow control start at the driver's own settings (9600 8N1 with no flow control when the driver has none). Change any that the device's manual gives differently.

## SSH Connections

Some devices, such as managed network switches, some audio DSPs and some video bars, are controlled over SSH. OpenAVC connects to them with the SSH client of the computer it runs on. Windows, macOS, the Raspberry Pi image, the Docker image and the Linux installer all include one. Appliance hardware installs it by itself once it can reach the internet.

Some drivers offer both SSH and telnet under **Connection**. When you change it in **Add Device** or **Edit**, a **Port** still on the standard port (22 for SSH, 23 for telnet) changes with it. A port you typed yourself stays as it is. If Connection and Port still disagree when the device connects, the device page names both settings.

A device signs in with a password or with a key, chosen in **Edit** (some drivers offer only a password):

- **Password.** Enter the account's username and password.
- **Key.** OpenAVC has an SSH key of its own. The page of an SSH device that can sign in with a key shows it under **OpenAVC SSH key**, with a **Copy** button and its fingerprint. Add that key to the account OpenAVC signs in with on the device (the device's manual says where: often a "public key" or "authorized keys" setting for the user). Then choose key sign-in and leave the private key path blank. All SSH devices use the same OpenAVC key.

To sign in with a key file of your own instead, enter its path on the OpenAVC server in the private key path setting. The file must be readable by the account the OpenAVC service runs as.

The first time OpenAVC connects to an SSH device it remembers the device's host key. If that key changes later (the device was replaced or reset), OpenAVC refuses the connection and the device page says the host key changed.

Some older devices offer only encryption settings that current SSH clients no longer use by default. OpenAVC offers the ones such devices most often need. When a device needs another, its page names it and gives the line to add to **SSH options** (in **Edit**, under **Advanced**), such as `Ciphers=+aes128-cbc`. That box takes OpenSSH connection settings, one per line: the encryption lists, timeouts, keep-alives and sign-in choices. Any other setting, such as `ProxyCommand`, is refused, and the device page names it.

## Testing Commands

After adding a device, click it in the device list to open the detail panel:

- **Connection status**: green dot = connected, red dot = disconnected, amber dot = paused or restarting (hover for which), grey dot = asleep (put to sleep on purpose; its wake command brings it back) or turned off in the project. A device paused for a Device Audit or for Live Test in the Driver Builder says so on its page, with **Resume** to reconnect it. The dot, the device list's filters (Online, Offline, Restarting, Paused, Asleep, Disabled, Orphaned) and the Dashboard all show the device's [`presence` word](variables-and-state.md#is-the-device-there).
- **Live state**: real-time values for all state variables (power, input, etc.). A fractional reading is rounded to the precision its driver declares; hover it for the full value. A reading the device has not reported yet is shown as **—** and can be monitored before its first value arrives, on a disabled device too.
- **Command testing**: select a command from the dropdown, fill any parameters, click **Send**. The line below says it was sent, and shows the device's answer when the driver returns one.
- **Raw log**: see the bytes sent and received for debugging
- **State Changes**: the device's recent changes, old and new value, including the ones made before you opened the tab

Always test commands here before using them in macros. This confirms the device is responding and the driver is parsing responses correctly.

## No-Code Commands and Responses

Some devices don't have a dedicated driver yet but speak a simple text protocol you can read from their manual. For these, add one of the **Generic** devices and define its commands and responses right on the device page. No driver file required.

The Generic devices are:

- **Generic TCP Device**: any networked device with a text protocol.
- **Generic Serial Device**: any RS-232/RS-485 device, directly on a serial port or [through a bridge](connecting-through-a-bridge.md).
- **Generic HTTP/REST Device**: any device with an HTTP API.
- **IR Device**: anything driven by an infrared remote (a TV, cable box, or AVR), through an IR bridge. Instead of commands and responses, you build a set of IR codes: learn them from the remote, paste Pronto hex, or search a database. See [Connecting Devices Through a Bridge](connecting-through-a-bridge.md#controlling-an-ir-device-through-a-bridge).

After adding a Generic device, open it and find the **Commands & Responses** section.

### Commands

Each command is a button you can fire from the device, use in a macro, or call from a script. Add a row for each one:

- **Label**: the friendly name (for example, "Power On").
- **ID**: the short name used in macros and scripts. It fills in automatically from the label.
- **Send**: the exact string the device expects (for example, `PWR ON`).

Set the **Line ending** once (CR, LF, or CRLF). It is added to every command, so you don't type it on each row, and it is used to split incoming replies.

To enter a value when you fire a command, put a placeholder in curly braces. `VOL {level}` creates a command that asks for a level and sends `VOL 42`. Use only letters, digits and underscores in the name, starting with a letter or underscore: `{level1}` works, `{1}` is marked in red. To send the braces themselves, type `\x7B` for `{`.

Commands are sent as text, but you can include raw bytes with `\xHH` escapes: `\x1B` sends the ESC byte (0x1B), `\xFF` sends 0xFF, and `\r` `\n` `\t` send carriage return, line feed, and tab. This covers text protocols and fixed binary commands. Protocols that need a value computed from the message (a checksum, CRC, or length prefix) aren't a fit for a Generic device. Build a driver for those.

For HTTP devices, a command is a method, a path, and an optional JSON body instead of a single string.

**Pasting a list**: click **Paste** and enter one command per line as `Label = string to send`. This fills the table quickly when you're copying a handful of commands out of a manual.

### Responses

A response turns a reply from the device into a live value you can show on a panel or react to in a macro or trigger. Add a row, pick what the reply looks like, and name the variable to set:

- **Contains text**: when the reply contains a fixed string, set the variable to a fixed value. A reply containing `PWR ON` sets `power` to `on`. Add one row per state.
- **Has a number after**: grab the number that follows a prefix. `VOL=42` sets `volume` to `42`.
- **Has text after**: grab the rest of the line after a prefix. `NAME=Main Stage` sets `name` to `Main Stage`.
- **Has a JSON field**: for a JSON reply, read one field by name. A dot reaches inside: `status.power` reads `power` from `{"status": {"power": "on"}}` and sets the variable to `on`.
- **Matches (advanced)**: for anything else, write a regular expression and pick the capture group.

The variable appears on the device right away and is usable everywhere as `$device.<id>.<name>`: in macro steps, in triggers, and in UI Builder bindings (pick it from the `$` picker on a command parameter or a control's **Value** binding). See [Variables and State](variables-and-state.md) for how `$` references work.

### Rows written outside the table

Commands and responses written in the project file or by the AI can hold more than the table shows, such as a command's parameter limits or a response's value map. Saving keeps all of it: a row you did not change is saved exactly as it was, and a row you edit keeps everything the table does not show. A response written in the driver format appears as written, with only a remove button.

A row the device cannot use is marked in red with the reason, for example a command with nothing to send, a response with no variable to set, or a pattern that is not a valid regular expression. The top of the device page lists it until it is corrected or removed. Saving a new row the device cannot use is refused, and the message names the row.

In simulation, a command with a value changes the simulated device when its ID or its placeholder names a response's variable, and the simulator answers with that response's reply. With the `volume` response above, `VOL {level}` with the ID `set_volume`, or `VOL {volume}`, sets `volume` to 42 and gets back `VOL=42`.

### Polling for live status

Most devices don't announce changes on their own. To keep a status value live (for example, the projector's real power state), you poll it: send a "get status" command on a timer and let its response rule update the variable.

1. Set a **Poll Interval** (in seconds) when you add or edit the device, alongside the connection settings. 0 turns polling off.
2. In the Commands table, check **Poll** on the commands you want sent on that interval (typically your status queries).

For example, a "Get Power Status" command checked for polling, with an interval of 15, asks the device for its power state every 15 seconds, and your power response rule keeps the variable current. Leave Poll unchecked on action commands like Power On.

In simulation, an HTTP device answers each command checked for Poll with the current values of its **Has a JSON field** rows, so a value you change in the Simulator reaches the device at the next poll.

### Send raw

Use the **Send raw** box to type a string and send it immediately, without saving it as a command. This is handy for trying a command from the manual before you add it, or for one-off diagnostics. The line ending is added automatically.

### Testing with the simulator

A Generic device works with the [Device Simulator](simulator.md): start simulation and the simulator stands in for the real device using the commands and responses you defined. Drive a variable from the simulator's controls and your panel and macros react to it. Commands that echo a status string (for example, a device that replies `PWR ON` to confirm power) round-trip automatically. Commands that trigger some other reply on the real device won't be answered by the simulator, since the device-side behavior isn't part of what you defined. Drive those values from the simulator controls instead.

### A device on another driver

Only the Generic devices take commands and responses of their own, and only the IR Device takes IR codes of its own. To add a command to a device whose driver is listed in the Driver Library's **Create** tab, duplicate that driver there (the copy icon in its driver list), add the command to the copy, and set the device to the copy. The AI Assistant does the same with its driver tools; it is refused if it tries to write commands into a device whose driver does not take them.

A project saved by an earlier release may hold commands, responses, state values or IR codes of a device's own on a driver that does not take them. They keep working: a command of the device's own replaces the driver's command with the same ID, and one with a new ID is added. The top of the device's page lists which of the driver's commands and state values they replace and which they add. **Remove them** there takes them out of the device, which then uses its driver as written.

## Quick Actions

Some drivers promote the commands you reach for most to a row of **Quick Action** buttons at the top of the device detail panel, so you don't have to hunt through the full Send Command list. A button either fires its command immediately, opens a short dialog when the command needs values, or asks you to confirm first (for anything disruptive, like a reboot). The full Send Command list below still contains everything.

Which buttons appear is up to the driver. A button may also be hidden until it's relevant — for example, only showing while the device is offline. If a driver doesn't declare any, there's simply no strip. Driver authors add them with `quick_actions` / `actions` (see [Creating Drivers](creating-drivers.md)).

A setup button may ask you to choose a file, such as a building-control project
or an encrypted key export. Choose the file on your computer, enter any password
the driver requests, and press **Start**. The wizard shows upload and setup
progress, then the driver's result. OpenAVC removes the uploaded file when the
run ends; the driver keeps the configuration or credentials needed to operate.
Setup file imports require OpenAVC 0.41.0 or newer.

If the page reloads while a setup runs, or OpenAVC restarts and asks you to sign
in again, the device and its wizard open again afterwards in the same browser
tab and show how the setup ended.

One button shows up on its own: if the device has its own web page (it answers on a standard web port), an **Open Web UI** button appears and opens that page in a new browser tab. No driver setup is needed for most equipment.

## Configuration Tables

Some drivers provide editable tables for points, scenes or other device settings.
Rows saved by a setup action appear automatically. If you have unsaved table edits,
they stay visible and **Save** is disabled when the saved rows have changed. Copy
any edits you want to keep, then choose **Discard my edits and load updated rows**
and apply those edits to the updated table.

## Commands That Take a File

Some drivers have commands that send a file to the device or bring one back: a firmware update, a security certificate, a configuration backup. In **Send Command**, such a command has a **Choose file** button for each file it takes. The button offers only the kinds of file the command accepts, and the page says so before sending if a file is too large or the wrong kind. Press **Send** and the page shows the file uploading to OpenAVC, then the device taking it, with a **Stop** button. The command keeps running if you close the page; open the device again to see how it ended. A command that brings a file back ends with a **Download** button. If you change the device while the command runs (its settings, or an update to its driver), the change is saved at once and takes effect when the command finishes, and the page says so. Removing the device, or stopping OpenAVC, stops the command, and the page says why.

These commands run only from Send Command and from a [device audit](device-audit.md), so macros, triggers, panel buttons and Quick Actions do not offer them. OpenAVC keeps no copy: the file you send is deleted when the command ends, and a file brought back is deleted once you download it, or 10 minutes after the command finished. The Device Log shows the file's name and size, never its contents.

## Device State

Every device exposes state variables at `device.<id>.<property>`. Examples:

- `device.projector_main.power`: "off", "on", "warming", "cooling"
- `device.projector_main.input`: "hdmi1", "hdmi2", "vga1"
- `device.projector_main.lamp_hours`: integer
- `device.switcher_1.input_1_output`: "1", "2", "3"
- `device.dsp_1.mic_1_mute`: true, false

These state keys are the building blocks of your system. They appear in UI bindings, macros, triggers, and scripts. You do not need to memorize them. The IDE provides autocomplete and pickers everywhere a state key is needed. The Programmer shows true and false as Yes and No; the stored value does not change.

## Child Entities

Some devices are really a controller for many sub-units. An AV-over-IP matrix manages hundreds of encoders and decoders, a DSP has dozens of zones, a presentation switcher has video-wall presets. When a device's driver supports this, its detail panel gains a **Child Entities** tab. Devices without sub-units don't show the tab.

The tab groups the sub-units by type (Encoders, Decoders, Zones, and so on), each in its own list with a live count. For each type you get:

- **A searchable, scrollable list.** Filter by ID, label, or the device-reported name. The list stays fast even with thousands of entries.
- **Summary columns** chosen by the driver, plus an online indicator, so you can scan status at a glance.
- **Inline labels.** Click a row's label to give the sub-unit a friendly name ("Lobby TV", "Stage Camera"). Your label is saved in the project and is separate from the name the device reports for itself. Where a device names its own sub-units -- AV-over-IP endpoints, DSP blocks -- that name is what the row shows, in grey, until you type one of your own over it. Either way it is the name that shows up in pickers when you build panels, macros, and routing.
- **Refresh from Device.** Re-poll the controller so newly added or removed sub-units appear without reloading. It tells you what it found, including when the answer is nothing.
- **Monitor on any reading.** Expand a row and every reading the sub-unit publishes carries the same **Monitor** tag as a device's own state, with the label, unit and range the driver declares already filled in. That is how a per-channel level or a per-zone fault gets onto the Dashboard and the cloud health card. See [Monitor a reading](variables-and-state.md#monitor-a-reading).

### Reading the status mark

Every row carries one mark, and it has three states:

- **Filled green** — in service.
- **A red ring** — something is wrong. Hover it for the reason: not answering (go and find it), or answering but not running (power-cycle it). Rows in this state are lifted to the top of the list, counted on the type's tab as "N down", and named on the device page above.
- **A grey ring** — nothing is connected in this position. Some drivers model slots rather than channels: the extension positions on a chained mixer, the card slots on a frame. An empty one is not a fault, so it is not counted, not lifted, and never in the banner.

While a device itself is offline, every sub-unit under it reads as unavailable and says so. They come back as the device does. The sub-units stay listed throughout — panels and macros bound to them keep working and go quiet, instead of pointing at something that has vanished.

The readings stay too, marked **last heard** rather than left looking current. A panel blanks a reading it cannot trust, because a control in a room must not assert a number that is no longer true; this page is where you work out what happened, and "it was 511 when we lost it" is usually the thing you came for. The same mark appears on the device's own Live State list. What is *not* marked is everything the platform knows regardless — whether the device is connected, the fault reason, a sub-unit's online state, the name you gave it — because those are true right now, and are how you know the rest is stale.

A device's sub-units are listed as soon as the driver knows how many there are, which for most drivers is before the device has ever been reached. You can build panels and macros against a room's equipment before any of it is racked.

**Some settings fill themselves in.** A setting marked **From the device** in the device form (a model, a channel count, a MAC address) is what you pick while the equipment is not there yet, and what the simulator plays. When the real device connects, what it reports is saved into that setting, so a wrong pick is corrected and the value is kept after a restart. Simulation never changes it.

Some drivers cover a whole family of frames, so how many sub-units *this* one has is a setting on the device rather than something it reports — a matrix switcher with an **Input Count** and an **Output Count**, for example. Until you fill those in there are no sub-units to list, and no amount of connecting or refreshing will produce any. The empty list names the setting to fill in when that is the case, and the sub-units appear as soon as you save it.

Each sub-unit's state is addressable everywhere a state key is, using the pattern `device.<id>.<type>.<local_id>.<property>` (for example `device.matrix_main.encoder.005.signal_present`). You rarely type these by hand. The pickers in UI bindings, macros, triggers, and scripts surface them for you.

Commands that act on a specific sub-unit (route this decoder to that encoder, recall this preset) take the sub-unit as a parameter and present a dropdown of the available children when you run them.

## Device Management

The device detail panel includes several management actions:

- **Edit.** Change the device's name, driver, or settings. A password or other login saved on this system shows as **Saved on this system**, never as the login itself: **Change** opens an empty box, and what you type there replaces the saved login when you save. Left empty, the saved login stays. Picking another driver keeps the device's IP address (or the serial port or bridge port it is connected through) and its username, and fills in the rest from the new driver's defaults; enter the password again for the new driver. Picking the device's own driver again brings back its saved settings. What you save is what the form shows: a connection setting you clear, or leave behind by switching to another connection type, is removed. A required setting (red asterisk) left blank is refused, as in Add Device.
- **Enable/Disable.** Temporarily disable a device without removing it from the project. Disabled devices do not connect or poll.
- **Test.** Opens a connection to the address and port the device connects to, without using the driver (a TCP connection, an HTTP request, or the serial port), and shows that address, such as "Connected to 10.0.0.5:4000 (3 ms)". A success means something answered at that address, not that it is the right device: whether the device itself replies shows on its card. A UDP device has no connection to open, so the test only checks that its address has a route. While the device is connected, the test opens no second connection: it shows the address the device is connected to, with no time, and a note saying so. An address another connected device is using, such as the bridge an IR device sends through, is reported the same way and names that device. For a device selected for simulation, the test reaches the simulator; an unselected device still reaches the real equipment.
- **Reconnect.** Force an immediate reconnect attempt on a disconnected device.
- **Duplicate.** Create a copy of the device with a new ID, pre-filled with the same driver and settings. Its password and other logins start empty: enter them for the copy.
- **Device Log.** Filtered log view showing only activity for the selected device (commands sent, responses received, errors). It opens with the device's most recent lines, including ones from before the page was opened: OpenAVC keeps the last 100 lines of each device while it runs, apart from the other devices' lines.

A panel command aimed at disabled equipment reports that the equipment is
unavailable, using its configured display name. If the device has been removed,
the panel uses a general equipment message. Technical device IDs remain in the
Programmer's logs for diagnosis.

### When a device won't connect

An offline device shows the reason on its card and detail view (can't reach it, connection refused, not responding, and so on). For a network fault OpenAVC keeps retrying in the background for as long as the device is in the project. There is no cut-off: a display unplugged on Friday comes back by itself on Monday without anyone opening the Programmer. The first couple of attempts are a second or two apart and it then settles to one every five seconds. When the device rejects its username or password, the retries stop until the login is changed under **Edit** or **Reconnect** is pressed.

**A device that never answers is offline too.** A connection that opens does not prove the device is there: something else can be listening on that address and port. When a driver polls a device over TCP, UDP or OSC and nothing comes back from three polls in a row, the card shows the device as not responding, and says when nothing has answered at all, which usually means the wrong address or port, or a driver that does not match the device. A driver with its own keep-alive check takes the device offline the same way when the check goes unanswered, on any connection; over serial, only that check does. Either way, OpenAVC keeps retrying, and the device stays offline until it answers again, rather than showing connected again on every retry. While its connection is open it still takes commands, so a display that goes quiet in standby can still be switched on from a panel or a macro, and a macro step set to skip when the device is offline still sends it.

**A device whose replies the driver cannot read stays connected, and the log says so.** When three polls in a row bring replies and the driver reads none of them, the log shows a warning with the last reply, or says that none of the replies ends the way the driver expects. That is usually the wrong port (a telnet login prompt, a web server) or a driver that does not match the device. If the driver's own keep-alive check then takes the device offline, the card says the same.

**A device with no IP address is not dialed.** Its card says "No address is set for this device. Enter its IP address or hostname in the device's Connection Settings." and it is not retried until the address is added (adding it under **Edit** connects it).

**A device whose login is not saved on this system says "Needs login".** Device logins are kept on the system they were entered on, and a copy of the project (a backup, an export, a template) only says which devices have one, unless it is an export with its logins sealed with a passphrase. On a system without a device's login, such as a replacement restored from a backup, the device is not dialed. Its row in the device list says **Needs login**, and its page has a box for each login it is missing; saving them there connects it. Where the driver ships the manufacturer's default login, **Use the driver's default** saves that instead. Restoring a backup, or opening or importing a project, names the devices and plugins that need their login entered, the Inter-System shared auth key when this system does not have it, and the macros and controls holding a saved stream key or password this system does not have. A template deployed from OpenAVC Cloud can bring these logins with it: each one entered in the deploy dialog is saved on every room that does not have it yet, and a room that already has one keeps its own. A system on an older release of OpenAVC deploys without them. The AI Assistant does not enter or change device logins and points you to the device's page instead; a device it adds whose driver requires a login says **Needs login** until you enter it there.

**A device that was told to restart is not reported as a fault.** Some equipment drops off the network when you power it on, reboot it or reset it, and a driver can declare how long that takes. For that long the card says the device is restarting and counts down instead of showing an offline reason, nothing counts it as an error, and no alert fires. It clears the moment the device answers again. If the device does not come back, the countdown ends and the real reason appears; if something turns up that a person has to fix, like a rejected login, that appears immediately.

**A device that was put to sleep is not reported as a fault either.** A display whose standby turns its network off, or a computer that was shut down, cannot be reached until it is woken, and a driver can say which command sends it to sleep and which wakes it. After that command, the card reads "Asleep. Power On wakes it." instead of an offline reason, nothing counts it as an error, and no alert fires. Power On still works. It clears when the device is back. After Power On the card says the device is waking up, and if it does not come back in the time its driver gives, the real reason appears. A device that stays reachable after the sleep command is not marked asleep, so a fault later still reads as one.

The exception is a **rejected login**: retrying the same credentials can't succeed, and many devices lock out the controller's IP address after a few failed attempts, so after one failed try OpenAVC stops and waits instead of retrying. The same happens when the password is changed on a device that is already connected: the first refused login or status check takes it offline. Fix what the card names: a username or password is changed under **Edit** (saving it triggers a fresh attempt), and a device that pairs instead, such as a TV that shows a prompt, names its own step. Running one of the device's setup actions does not start the retries again: an action that signs the device in connects it when it finishes. **Reconnect** tries once more. Drivers that ship with a vendor's default credentials still get that first try automatically.

## Reporting a Problem

When a device does not work the way it should, **Report a problem** sends the OpenAVC team what OpenAVC recorded about it, so the driver can be fixed. It is on the line under the device's name on its page, at the end of the **Offline** banner when the driver could be the cause, and after a command that failed in the driver.

The report is built from what OpenAVC has already recorded: building it sends nothing to the device and does not pause it. It holds:

- what you write under **What happened?**, and your name and email if you leave them (both optional; this browser remembers them for the next report)
- the error the page showed, and for a failed command, the command and the values you sent
- the driver, its file, and whether the file matches the driver library's copy (or, for an older version than the library has, which version the library has)
- the device's settings with passwords hidden, and its address
- the device's current values and their recent changes, its recent messages, and OpenAVC's recent log lines about it, since the device last started (saving a settings change starts it again)
- the OpenAVC version, the operating system and how OpenAVC was installed

Nothing about your other devices or the rest of the project is in it. **What's included** in the dialog lists the actual counts before you send. When the device reported a serial number, **Leave the serial number out of the report** removes it.

**Send to OpenAVC** sends the report over the internet and shows its reference, such as `R-7K3QXM`. Quote it if you write to support@openavc.com about the same problem. No cloud account or pairing is needed, and nothing is sent until you press it. The OpenAVC server sends the report; when it cannot reach the internet, your browser sends the same file instead (not through Remote Access). When neither can, or the report is refused, the dialog says why: download it and email it to support@openavc.com.

**Download** saves the report as a zip file (`openavc-problem-report-<driver>-<date>.zip`). OpenAVC keeps the ten newest. On a version later than v0.42.0, only the account the OpenAVC service runs as, and an administrator, can open the saved reports on the host.

Once a report is sent, **Run a Device Audit** opens a [Device Audit](device-audit.md) of the same device, which tests it for a few minutes and gives the OpenAVC team much more to go on. The device is paused while it runs. It is not offered for a device running on the simulator.

## Device Groups

The **Groups** tab in the Devices view lets you create named groups of devices. Groups serve two purposes:

1. **Macro commands.** Use a "Group Command" macro step to send a command to every device in the group at once. For example, power on all projectors with a single step instead of one step per projector. Commands are sent concurrently, and offline devices are skipped automatically.

2. **Organization.** Devices in the same group are visually grouped together in the device list.

A device can belong to multiple groups (e.g., a display might be in both "All Displays" and "Conference Room A").

## Device Settings

Some devices have configurable values that live on the hardware itself, things like NDI source name, device hostname, tally mode, or video format. These are different from connection config (which is stored in the project file).

If a driver defines device settings, they appear in a **Device Settings** section in the device detail panel:

- Each setting shows its current value (read from the device via polling), label, and help text
- Click a setting's edit button to change it. The new value is pushed directly to the device.
- You can change a setting while the device is offline: the value is queued, the setting says "Queued: sent when the device reconnects", and it is marked "pending" until the device has it. The Device Setup dialog and the AI Assistant queue a setting for an offline device the same way. A pending setting stays pending until the device reports the new value back, so a write that never reached the hardware is sent again on the next connection instead of being dropped. A pending setting the device's driver does not accept (a setting it does not have, or a value outside what it allows) is not sent: it leaves the pending list and the device reports an error naming why
- A pending value that was sent and did not land says why under the setting: what the device reported instead, that it reported nothing back, or why the send failed. It is sent again on the next connection. To stop it, click the remove button beside "pending": the value is taken off the queue, saved to the project without it, and never sent. The same button takes back any value still waiting
- A setting the driver marks as a login, such as an admin PIN, reads masked and is never queued: its edit button waits until the device is online
- Settings marked as `setup` in the driver are prompted when you first add the device to the project

## Deleting a Device

Deleting a device asks first and lists what still uses it: device groups that list it, macro steps and triggers that use it, panel controls that show or control it, custom controls and pages allowed to reach it, and plugin settings that name it, such as an MQTT Bridge row that sends it a command or a Stream Deck key that does. Each of those does nothing once the device is gone, so point them at another device first, or delete and fix them afterwards. The device is taken out of its groups for you.

## Bulk Operations

Select multiple devices using the checkboxes in the device list to perform batch operations: enable, disable, or delete several devices at once.

## Driver Library

The Driver Library is inside the **Devices** view. Click **Devices** in the sidebar, then select the **Drivers** tab at the top. It has three sub-tabs: **Installed**, **Create**, and **Browse Community**.

### Installed Tab

The Installed tab shows all drivers available on this system. This includes default drivers that ship with OpenAVC and any community or custom drivers you have installed.

The left panel lists all registered drivers. Click a driver to see its details. The detail header carries the per-driver actions:

- **Open in Builder** — open a YAML driver in the Driver Builder for editing.
- **Customize a Copy** — built-in drivers are read-only; this clones one into your library so you can edit the copy.
- **Open in Code Editor** — open a Python driver in the script editor.
- **Export** — save an installed driver as a file for another system. If it has collections, you choose whether they go with it.
- **Uninstall** — remove the driver from the system. The button is disabled while a device in the current project uses it; the detail panel lists those devices, each with **Open Device**, so you can move them to another driver first.

A driver that came with a plugin shows **Part of the &lt;name&gt; plugin** in place of those actions, and the Add Device driver list names the plugin beside it. It is updated and uninstalled with the plugin, in the [Plugins](plugins.md) view.

A driver with a newer version in the community library shows **Update to v&lt;version&gt;** on its row, and the top of the list counts the updates available. See [Updating Drivers](#updating-drivers).

An installed driver that did not load (one written for an older OpenAVC, or a file with a mistake in it) is listed too, marked **Did not load**, and its page says why: the problems the driver check found, the Python error, or the file it names that is missing. Devices can't use it until it loads: update it, or uninstall it and install it again from Browse Community. A file changed on disk since OpenAVC last read it has no reason on the page; the Log has it.

A driver that loaded but has a value of the wrong kind in its file (a number where text goes, one entry written where a list belongs), or a Python driver with a mistake the driver check finds (a reading typed `bool` instead of `boolean`), works, and its page lists each mistake to fix. The Driver Builder, the Code view and the community library would not accept the file as it is, so fix it there, or send the list to whoever wrote the driver.

The body of the detail panel shows:

- **Overview.** What the driver controls and which devices it supports.
- **Collections.** Ready-made controls and pages that come with the driver, and **Add a collection to this driver** to put one of yours in it. See [Collections in a Driver](collections.md#collections-in-a-driver).
- **Setup instructions.** Step-by-step guide for connecting and configuring the device.
- **Configuration.** The settings you need to provide (IP address, port, display ID, etc.).
- **Commands.** All available commands with descriptions.
- **State variables.** What state the driver exposes (power, volume, input, etc.).

### Create Tab

Build custom drivers without code using the visual editor:

1. **General.** Name, manufacturer, category, description and setup help.
2. **Connection.** The transport (TCP, serial, UDP, OSC, HTTP) and its settings, sign-in, and what is sent on connect.
3. **Behavior.** State variables, commands, responses, polling and device settings.
4. **Discovery.** How a network scan recognizes the device.
5. **Simulation.** Simulated behavior for testing without real hardware.
6. **Test.** Send the driver's commands to a device and read what comes back.

For most IP-controlled devices with a documented protocol, the Driver Builder can produce a working driver in 15-30 minutes. For serial devices, set the transport to serial and choose Serial under Transport on the Connection tab and set the baud rate, parity, data bits and stop bits there.

See [Creating Drivers](creating-drivers.md) for the complete driver development guide covering all three methods: no-code YAML definitions, the visual Driver Builder, and Python driver classes.

### Browse Community Tab

Search and install drivers from the [community driver library](https://github.com/open-avc/openavc-drivers):

1. Click the **Browse Community** tab
2. Search by manufacturer, model, or category. Several words narrow it down: a driver is listed when it has every word, in any order
3. Click a driver card to see full details (description, protocols, ports, transport)
4. Click **Install** for one-click download and installation
5. The driver is immediately available in the Installed tab and the Add Device dropdown

A driver that has ready-made controls and pages says **Comes with** and their names. Once it is installed, they are on the UI Builder's [Collections](collections.md#collections-in-a-driver) tab, and a device on it is offered [the page it comes with](collections.md#the-page-a-driver-comes-with).

Available categories include projectors, displays, matrix switchers, DSPs, cameras, lighting, and more. If a driver does not exist for your equipment, you can build one.

Installs come from the official driver library and nowhere else, and the download is checked against the SHA-256 the library publishes for each file before anything is written to disk. A driver whose contents don't match is refused with an error on its card rather than installed. See the [network and security guide](it-network-guide.md) for what this check does and does not prove.

The refresh button beside the search box fetches the library's list from GitHub again, so a driver published or updated in the last few minutes appears at its new version.

The library is fetched from `raw.githubusercontent.com`. When the system cannot reach it, the tab says so, with **Retry**. On a system with no internet access, a driver (an `.avcdriver` file, or the `.zip` of one exported from another system) can be added with **Import from File** on the **Create** tab.

### Updating Drivers

Installed drivers stay at the version you installed until you update them. When the community library has a newer version, **Update** appears in three places:

- On the driver's row in the **Installed** tab, as **Update to v&lt;version&gt;**, with a count of the updates available at the top of the list. The driver's detail header shows the installed and available versions with an **Update** button.
- On the page of each device that uses the driver, under the driver name, for example "Driver update available: v1.5.0 (installed v1.4.3)".
- On the driver's card in **Browse Community**.

A newer version that needs a later release of OpenAVC shows **Needs OpenAVC v&lt;version&gt;** instead of the button. Update OpenAVC first, then update the driver.

Updating a driver replaces its companion files too, so a driver's simulator and discovery logic stay in step with the driver itself. If a newer version stops shipping one, the old copy is removed rather than left behind.

An update that fails (the download breaks off, a file doesn't match the library, or the new version doesn't load) changes nothing: the version you had, its companion files and the devices using it carry on as before. The same goes for installing a driver over one you already have.

Devices already using the driver are rebuilt on the new version as part of the update, so there is no need to restart the server to pick it up. Their readings are kept, the same as when a device's settings are edited (see [Triggers](macros-and-triggers.md#triggers)). If a device does not come back, its name appears in a message and you can reconnect it from Devices.

For a few minutes after a driver is updated in the library, GitHub can serve the new file alongside the previous list of hashes, or the other way around. OpenAVC checks a download that doesn't match against a fresh copy of the list before refusing it. If they still disagree, the update is refused with "This driver was updated a few minutes ago and cannot be installed yet. Try again in five minutes."

A driver's [collections](collections.md#when-the-driver-is-updated) are updated with it, except the ones you changed.

### Uninstalling Drivers

To remove a driver you no longer need:

1. Open the **Installed** tab in Driver Library
2. Click the driver in the left panel
3. Click **Uninstall** in the detail header, then confirm

You cannot uninstall or delete a driver while a device in the project uses it. The Uninstall button is disabled in that case, and the detail panel lists the devices that use the driver, each with **Open Device**. Open each one and choose another driver in **Edit Device** (or delete the device), then uninstall. The delete buttons in the Driver Builder and the Code view show the same list instead of deleting the driver. You can always reinstall from Browse Community. A driver's collections are removed with it, and the confirmation says how many. Projects keep what they already added.

### Drivers a Project Needs

When you open a project, OpenAVC checks every device's driver against the registered drivers on this system. Devices whose driver isn't installed are marked **orphaned** — they appear in the device list grayed out, with a yellow status dot and "(not installed)" next to the driver name.

If any orphaned devices are found and their drivers are available in the community catalog, a **Missing Drivers** prompt appears. It lists each missing driver with the device count it affects, separated into two groups:

- **Available from community** — checked by default. Click **Install N drivers** to download them all from the community library in one step. As soon as each driver is registered, every device waiting on it activates and starts connecting.
- **Not in community catalog** — drivers the project references that aren't in the public library (private drivers, typos, drivers from another source). These need to be reassigned to a different driver, or the driver file uploaded manually from the Drivers tab.

Click **Skip** to dismiss without installing — the orphaned devices stay marked, and you can install their drivers later from Browse Community or the per-device banner.

Each orphaned device also shows a **Driver Not Installed** banner in its detail panel with two actions:

- **Install from Community** — installs that single driver directly. The device activates as soon as the install completes.
- **Reassign Driver** — opens the device editor so you can switch to a driver that is installed.

If the driver isn't in the community catalog, the banner says so and offers **Browse Drivers** (to upload manually) plus **Reassign Driver** instead of the install button.

When the driver's file is installed but did not load, the banner reads **Driver Did Not Load** and says why, and its install button reads **Install Again from Community**. The device list reads "(did not load)" next to the driver name instead of "(not installed)". A project import names such a driver the same way in its warnings: installed but did not load, with the reason, rather than not installed.

A driver that came inside a project `.zip`, or with a starter project, is checked before it is installed: it must load on this system, and it must not need a newer OpenAVC than this one. One that fails is left out. The import or open then says which driver it was and why, and names the devices that use it. A driver this system already has keeps its installed copy, with its collections, and is not replaced by the project's.

A driver can load and still fail to set up one device, for example when it cannot read part of its own definition or one of the device's settings. That device stays in the project and in the device counts, and its **Offline** banner names the driver and the error. It does not retry on its own. Saving a fixed version of the driver (or updating it from Browse Community) sets the device up again, and so do editing the device and pressing **Reconnect**. Its `device.<id>.offline_reason` is `driver_failed`.

## Device Discovery

The Discovery panel is inside the **Devices** view. Click **Devices** in the sidebar, then select the **Discovery** tab. It scans your network for AV devices and helps you add them to your project without manually entering IP addresses and driver settings.

### Running a Scan

1. Click **Devices** in the sidebar, then select the **Discovery** tab
2. Select the subnet(s) to scan (auto-detected from every network adapter that has a link; an unplugged adapter is left out even if it keeps a fixed address. With an adapter chosen under **Reach devices through** in **Settings > Network**, only that adapter's subnet)
3. Click **Scan**

The scan runs through several phases: ping sweep, port scanning, device probes (TCP/UDP), passive discovery (mDNS/SSDP), a WS-Discovery question when a driver names a camera or encoder type to ask for, SNMP queries, and hostname resolution. Progress is shown in real time.

A scan never connects to a port that a device in your project is connected to, so scanning a space in use does not take a display or projector away from its driver. When nothing else identifies that device, the scan identifies it by the driver your project connects to it with. Each port gets one probe at a time. A port that asks for a user name or password gets only the probes written for that prompt; no other driver's query is typed into it.

### Working with Results

Each discovered device lands in one of three states:

- **Identified**: a fingerprint matched a driver. The device card shows the driver and a one-line evidence string (e.g. "mDNS announcement on `_pjlink._tcp.local.`"). Click **Add to Project** to add it with a pre-filled config: its address, and, when the driver has a MAC Address setting (the ones that wake a display or projector with Wake-on-LAN), the MAC the scan read. A device across a router from this server shows no MAC in the scan; enter that one under Edit Device. When the driver needs a setting the scan cannot read, such as a username and password, the card shows that field and the button reads **Confirm & Add**; the device is added once it is filled in. When more than one driver fits the same device (two drivers' fingerprints both matched, or a cross-vendor probe matched alongside a vendor-specific driver), each of them is in the card's dropdown, a manufacturer's own driver ahead of a generic one such as PJLink, and the line above it ends "(also matches ...)". When only a generic protocol such as PJLink recognized the device and the scan also read who made it (the manufacturer name in its answer, its MAC address, its host name), that manufacturer's driver is in the dropdown too: ahead of the generic driver when it has no fingerprint of its own, after it when the device did not answer that driver's own fingerprint, and never first when it is for another kind of equipment than the device (the kind it reported, or, when it reported none, the kind the generic protocol's driver is for). Between two of one manufacturer's drivers that recognize the device equally well, the one that lists the model the device reported comes first, then the one for the kind of equipment it reported (a projector, a display). An identified device's card is headed by its driver's name, such as "Apple TV", whatever model code the device announced. The model is shown on the card's Model line: the one in the mDNS announcement the device was recognized by, when that announcement gives one. Otherwise the card takes the maker and model from the device's UPnP description first, then its AMX beacon, its SNMP agent and its mDNS announcements, and the driver's manufacturer fills in when the scan read none. A device recognized only through a generic protocol such as PJLink is headed by the manufacturer and model it reported instead. Within each group the cards are listed by that heading, and **Add to Project** gives the device the same name. A device the project already has shows **In the project as** with **Go to Device** instead.
- **Possible**: hints (MAC address prefix, hostname pattern, open port, manufacturer alias) narrowed the device to a candidate list, but no fingerprint identified it outright. Confirm the right driver and add.
- **Unknown**: the device is on the network but no driver matched. The card shows what we know (IP, MAC, OUI vendor, open ports). Pick a driver manually or hide the device.

A device whose address starts with 169.254 gave itself that address because the network did not give it one, and its card says so. OpenAVC may not be able to reach it there: check the device's network settings, or restart it, and scan again.

Each card also shows IP / hostname, manufacturer, category (the identifying driver's category, or the one its MAC address prefix suggests), **Open Ports** (each named by the driver the device was identified as when that driver uses the port, else by what usually listens there, such as SSH, HTTP or VNC, or not named; a port a device in your project is connected to is listed too, marked in use by that device, and the scan never connects to it), model and firmware (when the device reports them), **Probes** (for each port, how many TCP probes read its greeting, connected, or were not sent, and whether it asked for a login or is in use by a device in your project; hover a line for the drivers), and **Why this match?**, which lists every signal observed during the scan (mDNS announcement, SSDP announcement, TCP/UDP probe response, MAC address prefix, hostname match, SNMP enterprise number, manufacturer name, open port, a device in your project connected to it). **Audit this device** on a result opens a [device audit](device-audit.md) of it.

If the suggested driver isn't installed yet, click **Install & Add**: OpenAVC installs it from the community driver library and adds the device in one step. A driver the library doesn't list can't be installed from the card: the card says so and adds nothing, so import the driver's file first or choose another driver. If that driver needs a setting the scan can't find (a password or an API key), the card installs the driver, then shows that setting with **Confirm & Add**: fill it in and press **Confirm & Add** to add the device. A driver you already have asks the same way when you press **Add to Project**. A community driver that needs a later release of OpenAVC shows **Needs OpenAVC v&lt;version&gt;** beside a greyed **Install & Add**: update OpenAVC first, then add the device.

### Scan Options

- **Scan Depth.** Choose how thorough the scan is. This sets what the scanner
  *does*, not how long it runs — a scan takes as long as your network needs,
  and each stage gets its own time from the number of addresses to sweep and
  how many devices answer. A small network finishes quickly at any depth.
  - **Quick.** Fast re-scan. Ping sweep, port scanning, device probes, and short passive listening window. Skips NetBIOS name resolution and SNMP Entity MIB.
  - **Standard** (recommended). Full scan including NetBIOS/SMB for Windows device names and SNMP Entity MIB for detailed hardware info. Longer passive listening window for mDNS and SSDP devices.
  - **Thorough.** Extended port range, longest passive listening window. Finds the most, and is worth using on an unfamiliar network.

  On a very large subnet a stage may not be able to cover everything in the
  time available. When that happens the scan covers what it can, tells you
  exactly what it skipped, and labels the results incomplete rather than
  quietly reporting a full sweep. Scanning a smaller subnet is usually the
  better answer than re-running the same scan.
- **SNMP.** Enable SNMP v2c queries for richer device identification (community string configurable).
- **Reduce network load.** Slows down the scan to reduce traffic. Use this on networks with strict IDS/IPS policies or where IT has asked you to scan carefully.
- **Extra Subnets.** Add subnets beyond the auto-detected ones.
- **Max subnet size.** The largest subnet a scan covers: /20 (about 4,000
  addresses) unless you change it. A scan asked for a larger subnet, here or
  by the AI assistant, does not start, and says so. When this computer's own
  network is larger, the scan skips it, still lists the devices that announce
  themselves, and names the subnet it skipped: enter a smaller range under
  **Extra Subnets**, or raise the limit.
- **Export.** Download scan results as a text report.

### Devices that need configuration before they show up

Some devices ship with their network control surface disabled by default. If the scan doesn't find a device you know is on the network, check whether it needs to be enabled in the device's setup software:

- **Biamp Tesira / TesiraFORTÉ.** In Tesira software, open **Tools > Device Maintenance > Network Settings** and turn on *Discovery Service*, plus *Telnet* or *SSH*. All three default to off. Telnet needs *System Security* off. SSH works with it on or off: without System Security the user is `default`; with it, sign in as a Tesira user of Controller level or higher.
- **QSC Q-SYS Core.** External control is on by default on TCP 1702. If the design has been hardened with a username/password, enter those in the driver config.
- **Yamaha MTX/MRX.** RCP must be enabled in MTX-MRX Editor under System → Remote Control. The device allows up to 8 simultaneous network sessions.
- **Symetrix Composer DSPs.** Ensure the controller numbers you want to drive have the *Push* checkbox enabled in Tools → Controller Manager, then compile and push the design to the unit.

After enabling the relevant network feature on the device, re-run the scan. If the device still doesn't appear, you can always click **Add Device** and enter the IP, port, and driver manually.

## Device Audit

To test one device and its driver in detail and write a report you can send to OpenAVC or to the driver's author, use **Audit a Device** on the **Drivers** tab, or **Audit this device** on a device's page. See [Device Audit](device-audit.md).

## See Also

- [Device Audit](device-audit.md). Test one device and its driver, and write a report about it

- [Programmer IDE Overview](programmer-overview.md). IDE layout, state concepts, and typical workflow
- [UI Builder](ui-builder.md). Visual panel designer for touch panels
- [Creating Drivers](creating-drivers.md). Build device drivers (YAML, Driver Builder, and Python)
- [Connecting Devices Through a Bridge](connecting-through-a-bridge.md). Route serial devices over an IP-to-serial bridge
- [OpenAVC Built Into Equipment](manufacturer-equipment.md). Add a product with OpenAVC built in, and product hardware
