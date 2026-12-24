# Programmer IDE Overview

A tour of the OpenAVC Programmer IDE: what each section does and how to approach building a room control system.

> The Programmer IDE is at http://localhost:8080/programmer (or https://localhost:8443/programmer when HTTPS is enabled in Settings > Security). See [Getting Started](getting-started.md) if you haven't installed OpenAVC yet.

## Overview

The Programmer IDE is a web-based design environment with these sidebar sections:
- **Dashboard**: System status at a glance, panel access URLs, panels waiting for approval, monitored readings
- **Program**: Create and manage projects, backups, import/export
- **Devices**: Add equipment, test commands, browse drivers, device groups, and network discovery
- **State**: Variables, device states, and activity feed
- **UI Builder**: Visual drag-and-drop panel designer
- **Macros**: Build command sequences and triggers without code
- **Code**: Python scripting, driver editing, and the custom controls you write yourself
- **Plugins**: Install, enable, and configure plugins (MQTT, Stream Deck, etc.)
- **Inter-System**: Communication between OpenAVC instances
- **AI Assistant**: Build and troubleshoot a space from a description ([AI Assistant](cloud-ai-assistant.md); requires a cloud connection)
- **Cloud**: Cloud platform connection and monitoring
- **Log**: Real-time system log and state changes
- **Settings**: Server configuration (port, who can connect, panel access, logging)
- **Updates**: Check for and install OpenAVC updates

At the bottom of the sidebar, **Simulate Devices** (play icon) lets you choose which devices to simulate. All are checked by default; uncheck devices you want to keep on real equipment. See [Device Simulator](simulator.md) for details.

If you have used Crestron SIMPL or Extron Global Configurator, the workflow will feel familiar: add hardware, define logic, build a touch panel, and test it live. The difference is that everything runs in a browser and there is no proprietary hardware required.

## Understanding State, Variables, and Events

Before diving into the IDE features, it helps to understand three core concepts:

**Device States** are live values reported by your hardware: power status, input selection, volume levels, lamp hours. These update automatically as devices send data. You never set these yourself. State keys look like `device.projector.power` or `device.dsp.level`. You can bind UI elements directly to device states.

**Variables** are values you create for your program logic. Things like room mode, system status text, or custom flags. Use variables when you need to track something no device reports. State keys look like `var.room_active` or `var.current_source`. Variables can optionally be *bound* to a device state key with a value map, so they auto-sync without writing code. Variables can be marked as persistent so their values survive server restarts.

**Events** are one-shot notifications. A button was pressed, a schedule fired, the system started. Events trigger actions but don't store a value. If nothing is listening when an event fires, it's lost. State changes (both device and variable) are durable. You can always read the current value.

**The reactive rule:** Every state change automatically notifies everything that depends on it. No polling, no loops, no "watching" in the traditional AV sense. If a projector turns on, every macro trigger, UI binding, and script listening for that change fires instantly.

### When to use what

1. **Need to show a device value on the panel?** Bind the UI element directly to the device state key (e.g., `device.projector.power`).
2. **Need a friendly version of a device value?** Create a variable bound to the device state with a value map (e.g., `on` → `Ready`).
3. **Need to track something no device reports?** Create a manual variable (e.g., `var.room_mode`).
4. **Need to react when something happens?** Use a macro trigger on the state change, or an event trigger for button presses and schedules.
5. **Need to control multiple similar devices together?** Create a device group and use a Group Command macro step to send commands to all of them at once.
6. **Need different behavior depending on system state?** Use conditional macro steps (if/else branching) or skip-if guards on individual steps.

## Dashboard

The Dashboard is the landing page of the Programmer IDE, giving you a system status overview at a glance.

- **Summary cards**: connected device count, active triggers, enabled scripts, and cloud connection status
- **Device grid**: shows all configured devices with color-coded connection indicators (green = connected, red = disconnected, amber = paused, restarting or waiting for its driver, gray = asleep or disabled). A disconnected device is also listed in the red **disconnected** card at the top; a paused or restarting one is not. Click a device to open it in the Devices view
- **Active triggers**: lists triggers that are currently enabled so you can see what automation is running
- **Cloud status**: shows whether the system is paired to OpenAVC Cloud and the connection state. If the cloud stops accepting this system's key (it was unpaired in the cloud portal, its account was closed, or its space was paired to another system), the system is no longer paired: the card reads **Not paired** and says why, and the Cloud Connection page offers the pair form again. To keep the space's history, pair it with a reconnect token for that space
- **Uptime**: how long the server has been running since last restart
- **Panel Access**: shows the URLs you can use to open the Panel UI on tablets, phones, or other devices on the network (e.g., `http://192.168.1.100:8080/panel`). With one adapter chosen under Accept connections from, it shows only that adapter's addresses; with This computer only, it tells you where to change that in Settings. In a cloud remote session those addresses are on the space's network and cannot reach you, so the card points you to Remote Panel in the cloud portal instead.
- **Panels**: every tablet, phone or browser that has asked to open the panel. A device waiting for approval shows its code, the kind of device it is, its address and, when it was opened at a name that is not one of the system's own, that name (`opened at av-room1.example.edu`), with **Approve** and **Deny**; an approved panel shows its name and when it was last seen, with **Rename** and **Revoke**. A tablet in the OpenAVC Panel app also shows the app's version, and an Android tablet its make and model. While a panel is waiting, a notice with the same **Approve** and **Deny** appears at the top of every view. With Panel access set to **Anyone on the network** (Settings > Access), the card says so, and lists only the panels opened at a name that is not the system's own, which wait for approval. To let panels in at a name without approval, add it under **Names for this system**: a panel already waiting at that name is let in, and its request is removed. See [Approve the Panel](panel-app.md#4-approve-the-panel)
- **Monitored readings**: anything you tagged with **Monitor** shows its live value here — a variable, or a reading off a device such as lamp hours, a DSP temperature, or a fault flag. Where you set limits, a reading outside them is flagged; where you did not, the value is shown without any judgement. See [Variables and State](variables-and-state.md#monitor-a-reading)
- **Services**: one line for each service that runs beside the project and is switched on: Inter-System, Advertise on the network, the cloud connection, the trusted certificate, Check for updates and panel software updates. Each says **Running**, **Retrying**, **Stopped trying** or **Did not start**, and when it is not running, why. Inter-System also shows how many manual peers and shared patterns the project has, and reads **Off** when the project turns it on but it is switched off for the whole system. The same lines are on the space's page in the cloud portal. See [Is each service running?](variables-and-state.md#is-each-service-running)
- **Recent activity**: a feed of recent system log entries so you can spot errors or confirm actions without switching to the Log view
- **Update notification**: when a new version of OpenAVC is available, a card appears with a link to the Updates view
- **Cloud needs a newer release**: when OpenAVC Cloud needs a newer version of OpenAVC than this system runs, a notice reads "Cloud features need OpenAVC vX or later. Update this system." Click it to open the Updates view. The system stays connected and keeps every cloud feature it still supports. The same notice appears on the Cloud Connection page
- **Project updated**: when loading a project saved by an earlier release changed a setting to one this release takes, a notice lists each change and where it is, along with anything the update left for you to check. Click a change to go to its control, or **Open Validate** to see every issue left in the project. The notice stays through restarts until you dismiss it. See [System Updates](updates.md#what-gets-updated)
- **Getting Started guide**: when the project is empty, the Dashboard shows a quick-start guide to help you begin

## Program

A project is a single `.avc` file (JSON format) that defines everything about a room: devices, UI layout, macros, scripts, variables, and triggers. The active project is stored at `projects/default/project.avc`, and saved copies in your project library live under `saved_projects/<id>/project.avc`.

The Program view shows:
- Project name and description
- Import/export project files
- System settings (theme, accent color)

To start a new room, click **Program** in the sidebar, give it a name (e.g., "Board Room 201"), and save. This creates the `.avc` file and a `scripts/` folder for any Python automation you add later.

If a save does not go through, for example because the OpenAVC server is stopped or still starting, the Programmer tries it again on its own. While it waits, an amber line across the top of every view says **Not saved yet** and when it will try again, and the UI Builder's toolbar says **Retrying...**. If the save still does not go through, a red line says **Save failed** and why, with **Retry** and **Dismiss**. A save the server refuses, such as one with a value out of range, is not tried again: the red line says why straight away. Your changes stay in the page until a save succeeds, and through a page reload: if the page is reloaded before they are saved, the Programmer asks whether to **Restore** them or **Discard** them. Restore puts them back and saves them. A login typed into a device's settings is not kept with them, so the question names the devices whose login has to be entered again. A restart of the system in between does not change this, as long as the project file was not changed while the system was stopped. If the project on the system has been saved from somewhere else, or its file was changed while the system was stopped, since the changes were made, the question offers **Open them** instead: they are put back with the three choices below, and nothing is saved until you choose. A change the running system could not take, such as one saved while the server's disk is full, is not saved on the server: the reason starts with **Not applied** and says why, and the project as it was before keeps running. If the project could not be loaded, a red line says so instead, with **Retry**. Retry saves any changes you made first, then loads the project.

Another Programmer, a second browser tab, or the AI assistant can save the project while you have changes that are not saved yet. The next save of your changes then stops with **Project Not Saved** and three choices:

- **Reload Theirs** opens the project as it is saved now. Your unsaved changes are discarded.
- **Save Mine Over It** saves your changes. Their change is replaced.
- **Keep Editing** closes the message and leaves your changes in the page, not saved. Nothing is saved on its own until you choose: a red line across the top says **Not saved**, with Reload Theirs and Save Mine Over It, and the next save you ask for (**Save**, or **Test** on a macro) shows the three choices again.

The **Project Library** (visible at the bottom of the Program view) stores saved project files for reuse. OpenAVC ships with four starter projects (Simple Projector, Conference Room, Classroom, Advanced AV Suite) that you can open, modify, or delete like any other project.

- **New**: start with a blank project. It starts empty: the previous project's scripts, assets, custom controls and custom themes are all cleared, and the backup taken just before has them if you need one back
- **Save As**: save the current project to the library for later reuse, with its scripts, assets, custom controls and custom themes; saved variable values stay with the running project and are not in the copy. If the ID already belongs to a saved project, the dialog says which one and the button becomes **Replace**, so saving a room you saved earlier overwrites it instead of asking for a second copy
- **Open**: load a saved project (replaces the running one); its variables start from their defaults
- **Duplicate**: copy a saved project under a new name
- **Import/Export**: download project files as `.avc` or `.zip`, upload files from other instances
- **Delete**: remove a saved project from the library

**Export** in the Program header downloads the running project as a `.zip` that carries everything it needs to come up somewhere else: the project file, its scripts, any drivers and plugins it uses, its assets, custom themes, and any custom controls. Driver files include their installed simulator and discovery companions. Save first, because the bundle is built from the saved project. **Import** takes that `.zip` back, adds it to the library and opens it, and it still accepts a plain `.avc` file on its own. A `.zip` as large as a project can be imports, images and sounds included, as long as the system's disk has room for it; when it does not, the import is refused with that reason before anything is copied. Through Remote Access, files over 12 MB can't be imported: import a larger one from a computer on the system's own network. A plain `.avc` brings only the project file. If it is the project already running (a copy of this room's own project file, edited by hand or kept somewhere else), the running project's scripts, images, custom controls, custom themes and saved variable values stay. If it is another project, those are set aside in the backup taken before the import, and the message after the import says which happened. A plain `.avc` saved by an earlier release of OpenAVC is matched to the running project by its project ID and the time the project was created. Every new system starts on the same first project, so a file from a room whose project began as that one is treated as another project: export a fresh `.avc` or `.zip` from the running room before you edit it. A driver in the `.zip` that does not load on this system, or that needs a newer OpenAVC, is left out, and a warning names it, says why and lists the devices that use it. When a backup's `.zip` is imported, a warning names what was left out: a project backup's saved variable values and device logins (restore it from Backups, on the system that took it, to keep them), or the saved variable values and the system's device logins of the backup taken before an update, whose project comes with its scripts, images, custom controls and custom themes. The warning stays until you dismiss it. Save As and Duplicate also carry the project's custom themes.

Logins saved on this system (devices', plugins', the Inter-System key, and the stream keys and passwords saved in macro steps and controls) stay out of an export unless you ask for them. When the project has any, **Export** asks first: tick **Include logins** and enter a passphrase twice (at least 8 characters), and the logins go into the `.zip` sealed with it. Anyone with the file and the passphrase can read them, and a forgotten passphrase can't be recovered. **Import** of that file asks for the passphrase before the project opens. **Skip**, or a passphrase that does not open them, opens the project with those devices on **Needs login** and those plugins asking for their login in their settings, and names everything else that still needs one: the Inter-System key, and each macro and control whose saved stream key or password did not come with it. A device or plugin this system already has a login for keeps its own. **Export** on a Project Library row works the same way.

**Project files in cloud backups.** From OpenAVC 0.43.0, on a system paired with OpenAVC Cloud, the cloud's Project Backups hold the whole project, as an Export does: its scripts, images, audio, custom controls, themes, and the drivers and plugins it uses, beside the project file. The Cloud Connection page's **Project Files in Cloud Backups** card says what backups hold. Switch off **Include project files in cloud backups** to keep those files on this system: backups then hold the project file only. Turning it on or off takes a fresh backup at once ([Project files in a copy](cloud-backups.md#project-files-in-a-copy)).

**Logins in cloud backups.** From OpenAVC 0.42.0, on a system paired with OpenAVC Cloud, the Cloud Connection page's **Logins in Cloud Backups** card includes the same logins in the cloud's Project Backups: enter a passphrase twice (at least 8 characters) and choose **Include logins**. Each backup then carries them sealed with that passphrase, which this system never sends to OpenAVC Cloud, so OpenAVC Cloud can't open them. Restore a backup onto a replacement system and its Programmer asks for the passphrase on whatever page is open: the right one brings every login back and turns on including logins in that system's backups with the same passphrase. **Later** keeps them waiting on the system: the Programmer asks again the next time it opens, and the card offers **Enter passphrase** until then. **Skip**, or a forgotten passphrase, leaves those logins to be entered again, as a backup without them does. **Change passphrase** applies to backups taken from then on; **Stop including logins** leaves them out of the next backup. Backups already in the cloud keep the logins they were taken with until they age out.

OpenAVC automatically creates a backup before important operations like opening a different project, importing a project, creating a blank project, restoring a backup, AI changes, cloud config pushes, and rolling back to an earlier version. If that backup cannot be saved (the disk is full, for example), the operation stops with a message saying why and the current project stays as it was. AI changes are the exception: the change is made and the assistant is told that no backup was saved. Backups are ZIP files that include the project file, scripts, assets, custom controls, custom themes, persisted variable state, and the project's logins, locked with this system's own key. Restoring replaces these files with the saved snapshot and brings back any device login this system no longer has; a login it has stays as it is. A backup that is not a valid project is refused before anything changes. Opening a different project, creating a blank one, importing another project's plain `.avc` and restoring each replace the project's files in one go, saved variable values included: nothing of the previous project's carries over, and if the new project cannot start, the previous one and its files are put back. The logins in a backup open only on the system that took it. An older bundle or backup that did not include its custom theme cannot recover that theme; import the original `.avctheme` file through Theme Studio.

The Assets and Backups lists refresh when a project is opened, imported or restored, including another copy with the same project ID. Creating a blank project also shows the backup of the preceding project.

### Backups

The **Backups** section at the bottom of the Program view lists your backup history with the reason each was created. Click **Restore** on any backup to replace the current project with that snapshot. You can also click **Create Backup** to save a manual checkpoint at any time. A periodic auto-backup runs every 30 minutes if the project has been modified. [What each backup holds](updates.md#what-each-backup-holds) compares a project backup with an export and with the backup taken before an update.

The list keeps the newest 15 automatic backups (the 30-minute ones and those taken before an AI assistant change, a configuration push or a rollback), and apart from them the newest 15 made with **Create Backup** or taken before another project replaced the running one. Each group removes its oldest to make room for a new one. Restoring first backs up the current project as "Before restore", and that never removes the backup you are restoring, even when it is the oldest.

If the power is cut while a project is being opened or restored, OpenAVC starts on the project it was replacing, from the backup taken just before, and the Dashboard says so. If that backup cannot be opened, OpenAVC keeps the files it had already moved out in the Backups list, as "Before recovery (opening or restoring a project did not finish)", starts on the project files as they were left, and the Dashboard says so. If the project file cannot be read when OpenAVC starts, usually after a power cut during a save, it keeps that file in the Backups list, as "Before recovery (the project file would not load)", and loads the most recent backup of that project that opens. If the project file is missing, it does the same, and any scripts, files or saved values left beside the missing file are kept in the Backups list first. Only the backups taken since the project was last opened, imported, started blank or restored are used; one of those that did not go through, because it failed or the power was cut, does not count. The Dashboard then shows a notice naming that backup and the time it was taken: anything saved after that time is not in the restored project, so check the Backups list before carrying on. If no backup of the project opens, OpenAVC starts the starter project for a missing file, or an empty project for one that cannot be read, and the notice says so and names the backups that would not open. None of them is removed to make room for the backup of the file that would not load. A new installation, with no backups at all, starts the starter project with no notice. Whichever project starts, none of the replaced project's scripts, files or saved values are left beside it. The notice stays through restarts until you dismiss it or open or restore another project.

## Log View

Two tabs for monitoring and debugging:

### System Log

Real-time log stream filterable by:
- **Level**: debug, info, warning, error
- **Source**: device, script, macro, trigger, system

The log shows timestamped entries as they happen. Filter to "error" level to quickly find problems. Filter to a specific device name to see all communication with that device.

### State Changes

Timestamped list of all state changes showing:
- **Key**: the state variable that changed (e.g., `device.projector_main.power`)
- **Old value**: previous value
- **New value**: current value
- **Source**: what caused the change (device poll, macro, script, UI)

This tab is essential for debugging bindings and triggers. If a button feedback is not updating, check here to see if the variable is actually changing. If a trigger is not firing, verify that the state change you expect is actually happening.

## Settings

The Settings view configures the server itself: networking, authentication, and logging. Changes here are saved to `system.json` in the data directory and persist across restarts and updates.

- **Accept connections from**: who can open the panel and the Programmer. **Any network** (the default on an installed system), one network adapter, listed by address and by the name the computer's own network settings show (**Wi-Fi**, not `en0`), or **This computer only** (the default on an install from source). The lines under it say who can connect and the addresses panels open at. A change takes a restart. If it would cut off the browser you are using, a warning shows the address to open the Programmer at instead, and OpenAVC goes back to the previous choice if nobody opens the Programmer that way within 10 minutes. In Docker it is set in the compose file and shown here locked.
- **Reach devices through**: on a computer connected to more than one network, the adapter that device connections (Wake-on-LAN and sACN included) and discovery scans use, listed by name as above. **Every connected adapter** by default. A device at an IPv6 address, or at a name that has only one, is reached from the chosen adapter's own IPv6 address; if the adapter has none, the device card says so. A change applies to the next connection or scan, with no restart.
- **HTTP port**: default 8080
- **Programmer login** (under Access): the admin username and password for the Programmer IDE and the API. The password needs at least 8 characters.
- **API key**: for third-party integrations connecting via REST or WebSocket
- A setting held by the server's environment (an `OPENAVC_` variable) shows locked, with the variable's name.
- **Panel access**: **Approved panels only** (the default on a fresh install) makes a new tablet or browser wait until you approve it once, from the notice or the Dashboard's **Panels** card; **Anyone on the network** lets any device that can reach the port open the panel and control the space. A system updated from a version without this setting starts as Anyone on the network so its panels stay connected, and a notice says so once. Applies as soon as you save
- **Names for this system** (with Anyone on the network, or with no Programmer login): names your network's DNS gives this system, such as `av-room1.example.edu`, separated by commas. A panel opened at the system's address or its own name connects; a browser at any other name waits for approval unless the name is listed here. With no Programmer login, the Programmer opens only at the system's address, its own name or a name listed here. Applies as soon as you save
- **Advertise on the network**: lets the OpenAVC Panel app find this system in its list. Turned off, devices still connect by address
- **Log level**: debug, info, warning, or error, for the log file and the Log view. Applies as soon as you save. Device traffic is never saved to the log file, at any level. On v0.42.1 and earlier it sets the service's console output instead, and Debug saves device traffic there ([Logging, Telemetry and Backups](logging-and-backups.md#logs))

A saved change that takes a restart (who can connect, the HTTP port, Short URLs, the HTTPS settings, and a setting saved through the API such as the trusted proxies) is not in use until the server restarts. Until it does, a line at the top of Settings says so, with **Restart now**, each time Settings is opened. This holds on a system running a version later than v0.41.0; on v0.41.0 or earlier, only a change of who can connect is said again once Settings is closed.

See the [Deployment Guide](deployment.md) for the full configuration reference and environment variable overrides.

## Updates

The Updates view shows the currently installed version and checks for new releases.

- **Check for updates**: queries GitHub Releases for new versions
- **Install**: downloads and applies the update with automatic backup
- **Rollback**: reverts to the previous version if an update causes problems
- **Update channel**: switch between Stable (final releases only) and Beta (includes pre-releases)

An update indicator appears in the sidebar when a new version is available. See [System Updates](updates.md) for details.

## Typical Workflow

Here is the recommended order for building a new room:

1. **Create a project** in the Program view with a descriptive name
2. **Add all devices** and test commands individually to confirm connectivity
3. **Create variables** for tracking room state (active, current source, etc.)
4. **Build macros** for system on, system off, and each source selection
5. **Add triggers** for automatic behaviors (scheduled shutdown, auto-off)
6. **Design the UI** with pages, buttons, labels, and status indicators
7. **Wire bindings** connecting UI elements to macros, commands, and state
8. **Test in preview mode** with live equipment
9. **Export the project** as a backup

Steps 4-7 are iterative. You will go back and forth between macros, variables, and UI bindings as you refine the system.

[Tutorial: Your First Space](tutorial-first-space.md) is the short version of this order on a starter project. The Associate course at [OpenAVC Academy](academy.md) walks it in full on a complete space.

## See Also

- [OpenAVC Academy](academy.md). Self-paced courses: Foundations, then the Associate certification.
- [Devices and Drivers](devices-and-drivers.md). Adding equipment, testing commands, driver library, device discovery.
- [UI Builder](ui-builder.md). Visual panel designer for touch panels.
- [Macros and Triggers](macros-and-triggers.md). Command sequences and automation conditions.
- [Variables and State](variables-and-state.md). User variables, device states, and activity monitoring.
- [Scripting Guide](scripting-guide.md). Complete Python scripting API.
- [Device Simulator](simulator.md). Test without real hardware.
- [Plugins](plugins.md). Install and configure system plugins.
- [Deployment Guide](deployment.md). Production deployment and configuration.
- [System Updates](updates.md). Update management and rollback.
