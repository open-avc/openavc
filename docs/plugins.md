# Plugins

Plugins extend OpenAVC with system-wide integrations, control surfaces, sensors, and utility services. Unlike drivers (which translate a single device protocol), plugins operate across the entire system, connecting to external platforms, adding physical control surfaces, or bridging other ecosystems.

## Plugins vs Drivers

| | Drivers | Plugins |
|---|---------|---------|
| **Scope** | One device, one protocol | System-wide |
| **Purpose** | Translate commands and state for a specific piece of hardware | Add capabilities that span devices, connect external systems, or add physical interfaces |
| **Examples** | PJLink projector, Extron switcher, Samsung display | MQTT bridge, Elgato Stream Deck, Dante DDM, occupancy analytics |

**Rule of thumb:** If it talks to one device over TCP/serial/HTTP, it's a driver. If it bridges systems, adds a control surface, or provides a service, it's a plugin.

---

## Installing Plugins

### From a Plugin Catalog

1. Open the **Plugins** view in the Programmer IDE sidebar
2. Click the **Browse** tab
3. Find the plugin you want (use search or filter by category)
4. Click **Install**

Browse lists the plugins of two catalogs. When both have plugins to show, each catalog's plugins are listed under its name:

| Catalog | What It Contains |
|---------|-----------------|
| Community | Open-source plugins from the OpenAVC community library |
| OpenAVC | Plugins published by OpenAVC |

The plugin is downloaded and saved to `plugin_repo/`. It appears in the Installed tab as disabled. If a package or library the plugin needs could not be installed, the plugin is still installed and its card says **Needs attention** (see [Plugins That Need Attention](#plugins-that-need-attention)). A plugin that needs a newer OpenAVC shows **Needs OpenAVC v&lt;version&gt;** over a greyed **Install**: update OpenAVC, then install it. A refused update leaves the installed version in place.

An install from Browse comes from these two catalogs and nowhere else. A plugin installs as a directory, and every file is checked against the SHA-256 its own catalog publishes for it before being written: a file that doesn't match, one the catalog doesn't publish, and one it publishes that never arrives all stop the install, leaving nothing behind. A plugin runs as code on this server. Each card in Browse lists in words what the plugin declares it does, such as sending commands to devices or using USB devices, and the plugin's **Plugin Details** list the same after install. Read them before installing: they are what the plugin's author declared, not a limit the server holds it to. The [network and security guide](it-network-guide.md) says what the check does and does not prove.

### Category Filters

| Category | What It Contains |
|----------|-----------------|
| Control Surfaces | Physical button panels, fader banks, keypads (Stream Deck, X-Keys, MIDI) |
| Integrations | Protocol bridges and external platform connections (MQTT, Dante, Home Assistant) |
| Sensors | Environmental inputs (occupancy, temperature, ambient light) |
| Utility | Analytics, voice control bridges, logging services |

### Platform Compatibility

Each plugin declares the platforms it runs on. A plugin for another platform says so on its card in **Browse**, for example "Runs on Windows and Linux; this system is macOS", and its **Install** is greyed. The AI assistant cannot install one either.

| Platform | Description |
|----------|-------------|
| Windows x64 | Windows development machines, AV rack PCs |
| Linux x64 | Docker, VM, rack servers |
| Linux ARM64 | Raspberry Pi 4/5, ARM servers |
| macOS (Apple silicon) | Macs with an M-series chip |
| macOS (Intel) | Intel Macs |
| All | Pure Python plugins with no platform-specific dependencies |

---

## Enabling and Configuring Plugins

### Enable a Plugin

1. Go to the **Plugins** view, **Installed** tab
2. Click the plugin in the list, then click **Enable** in the detail view

If the plugin needs settings that have no default (for example, an MQTT broker URL), its detail view names them above its settings, as in "Needs: Broker URL", until each one has a value. A required setting is marked with a red `*`.

If the plugin has sensible defaults for all settings, it starts immediately.

A plugin that needs a port of its own, such as the Video Panel's UDP 8189, has that port opened in the host firewall while it runs; on Windows the rule is named like `OpenAVC plugin UDP 8189`. The [Network and Security Cut Sheet](it-network-guide.md) covers the cases where the port cannot be opened automatically. A port that OpenAVC's own web server, a device's updates or a plugin that started earlier already uses is not given to the plugin, and the plugin's page says which port and what to do (see [Problems While Running](#problems-while-running)).

### Configure a Plugin

Click a plugin in the Installed list to open its detail view. The **Configuration** section shows all available settings, auto-rendered from the plugin's configuration schema.

Settings include standard field types (text, numbers, toggles, dropdowns) and OpenAVC-specific types:

| Field Type | Schema Type | Description |
|------------|-------------|-------------|
| Text | `string` | Free-form string input |
| Integer | `integer` | Whole number with optional min/max |
| Decimal | `float` | Decimal number with optional min/max/step |
| Toggle | `boolean` | On/off boolean |
| Dropdown | `select` | Select from a list of options |
| State Key | `state_key` | Pick a state key from the system (e.g., `device.projector.power`) |
| Macro | `macro_ref` | Pick a macro from the project |
| Device | `device_ref` | Pick a device from the project |

Configuration changes are auto-saved. A running plugin takes each change as it is saved, restarting if it has to, and a plugin that is turned on but stopped starts with it. A change that could not be saved leaves the plugin on its saved settings.

A password, API key or other login is kept on this system rather than in the project, so a backup, an export or a template made from the project does not contain it. A saved login shows as **Saved on this system**, never as the login itself. **Change** opens an empty box, and what you type there is saved when you press **Save** beside it, not as you type; **Cancel**, or **Save** with the box left empty, keeps the saved login. A login that is not saved on this system, such as on a replacement restored from a backup or after importing a project without its logins, shows an empty box with **Save** and the words "Not saved on this system". Restoring a backup, or opening or importing a project, names the plugins that need their login entered, beside the devices. A template deployed from OpenAVC Cloud can bring a plugin's login with it, entered once in the deploy dialog; a system that already has one keeps its own. A login a plugin keeps for each entry of a list, such as a stream's password, is not in the dialog and is entered on each system. A plugin that makes its own keys, such as Present's display addresses, makes new ones there instead, and each display then has to be pointed at its new address. The AI Assistant does not enter or change a plugin's logins and points you to the plugin's settings instead.

Some plugins check a change before it is saved. A change the plugin could not use is not saved, and the message names the part and what is wrong with it. If the plugin finds a problem in settings saved earlier (in an older project, for example), your change is still saved, and the message names that part the first time.

### Run a Plugin's Actions

A running plugin can add buttons under **Actions** on its detail view, such as **Refresh Domains** for a Dante plugin, and buttons for a device on that device's page. Click one to run it. Some actions ask before they run, for example "Clear every route?". If an action can't run, the reason appears below the buttons.

### Disable a Plugin

Select the plugin in the list and click **Disable**. The plugin stops and all its runtime effects (state keys, event subscriptions, background tasks) are cleaned up automatically. State keys under `plugin.<id>.*` are fully deleted from the state store (not just set to `None`), so they will not appear in state snapshots while the plugin is stopped. Configuration is preserved, and re-enabling restores everything.

---

## Plugin Status

Each plugin shows a status indicator:

| Status | Icon | Meaning |
|--------|------|---------|
| Running | Green circle | Plugin is active and healthy |
| Stopped | Gray circle | Plugin is disabled (config preserved) |
| Error | Red circle | Plugin crashed or failed its health check |
| Missing | Yellow triangle | Project references a plugin that isn't installed |
| Did not load | Red triangle | Plugin is installed but its code did not load |
| Incompatible | Orange triangle | Plugin is installed but doesn't support the current platform |

### Error Recovery

If a plugin crashes or repeatedly fails its health check, OpenAVC automatically disables it after 10 consecutive callback failures to protect system stability. The plugin shows an "Error" status with a description of the failure. You can view the error details in the plugin's detail view and re-enable the plugin after addressing the issue.

### Problems While Running

A plugin can run while part of its setup did not work. Its page then shows a yellow note saying what did not work and what to do. For example, a plugin's short guest address (such as `/present`) is not set up when another plugin with the same short address started first. Guests can still use the longer address the note gives, and the plugin's **Guest URL** under **Plugin Details** shows that address until the short one is set up. Likewise, a port the plugin needs is not given to it when something on this server already uses that port: OpenAVC's HTTP or HTTPS port, the port Short URLs use, the port a device sends its updates to, or a port a plugin that started earlier has. The note names the port and what uses it.

### Missing Plugins

When you open a project that uses a plugin you don't have installed, the plugin list shows it with a yellow warning icon and "(not installed)" label. The detail view shows a banner:

> **Plugin Required.** This project uses "MQTT Bridge" which is not installed.

Two options:
- **Browse Plugins.** Opens the Browse tab to find and install the plugin.
- **Remove Plugin Config.** Removes the plugin reference from the project.

After installing a missing plugin, click **Activate** to start it without restarting the server.

### Plugins That Did Not Load

A plugin whose files are installed but whose code did not load is listed with "(did not load)" and a red warning icon, whichever way it arrived: installed from Browse, updated, brought by a project, or copied into the plugin folder by hand and found when the server started. Its page shows a **Did Not Load** banner with the reason, usually the Python error its code raised, and its card in **Browse** says the same. It cannot be enabled. Update it when a newer version is listed, or uninstall it; if the project turns it on, **Disable** it first. Each time the server starts it tries the plugin's code again, so a plugin that loads after a fix (a library installed, a file corrected) is listed as usual.

If the server stops partway through a plugin's update, the previous version is put back the next time it starts, and the update can be run again.

### Plugins That Need Attention

A plugin can need Python packages or a system library, such as FFmpeg or HIDAPI, which OpenAVC installs with it. When one of them cannot be installed (no internet connection, PyPI cannot be reached, a download fails, or there is no download for this system), the plugin is still installed. It is listed with "(needs attention)", and its page shows a **Needs Attention** banner naming each package and why, for example:

> acme-sdk>=1.0 could not be installed (its download from PyPI failed)

Its card in **Browse** says **Needs attention** with the same lines. The plugin can be enabled, but the parts of it that use a missing package may not work. Click **Retry** to install the missing packages again once the cause is fixed; nothing else about the plugin is downloaded again. The notice stays, across restarts, until a retry installs everything.

Plugins share one folder of Python packages. When a plugin needs a version of a package that does not match the copy already there (another plugin may use it), or a different version of a package OpenAVC comes with, that copy is kept and the line says so. Retry does not change that, so it is not offered for that line.

---

## Surface Configurator

Control surface plugins (Stream Deck, MIDI controllers, X-Keys) include a visual Surface Configurator. This is a graphical editor that mirrors the physical layout of your hardware.

### Grid Surfaces

For button grids like the Elgato Stream Deck. The configurator shows the exact layout (e.g., 4 columns x 2 rows for Neo). Click any button to configure it:

- **Label.** Text shown on the button.
- **Button Mode.** How the button behaves (see below).
- **Press Action.** What happens when pressed (macro, device command, set variable, navigate page).
- **Visual Feedback.** State-driven appearance changes: pick a state key, set a condition, and choose active/inactive colors and labels.

Grid surfaces support **pages**. Tab through multiple pages of button assignments using the page tabs at the top.

#### Button Modes

| Mode | Behavior | Use Case |
|------|----------|----------|
| Tap | Fires action on press (default) | Most buttons |
| Toggle | Fires On or Off action based on current state | Power on/off, mute/unmute |
| Hold Repeat | Fires action repeatedly while held (configurable interval) | Volume ramp, camera pan/tilt |
| Tap / Hold | Short press = tap action, long press = long press action | Quick vs advanced action |

**Toggle** is state-aware. You pick a state key to watch, set the value that means "on," and configure separate On and Off actions. The button reads the state to decide which action to fire. You can also set On Label and Off Label so the button text changes automatically (e.g., "ON" when active, "OFF" when inactive).

#### Conditional Labels

The Visual Feedback section supports separate label text for active and inactive states. Toggle mode also has its own On/Off labels built in. Both update the physical button display in real time as state changes.

### Strip Surfaces

For linear controllers like MIDI fader banks. Shows a horizontal row of faders. Each fader can be bound to a state key for position feedback.

### Custom Surfaces

For controllers with mixed control types (buttons, faders, encoders). Controls are positioned freely on a canvas. Each control type has its own configuration:

| Control | Configuration |
|---------|--------------|
| Button | Press action, label, button mode, visual feedback (colors + conditional labels) |
| Fader | State key binding, min/max range, label |
| Encoder | Increment/decrement macros, label |
| Indicator | State key binding, color map, label (read-only) |

### Routing Matrices

For audio/video routing plugins (Dante, NDI). Shows a grid of inputs (columns) and outputs (rows). Click a crosspoint to route or unroute. Rows and columns are populated dynamically from live state.

---

## Updating Plugins

When a plugin's catalog has a newer version of it, its row in the **Installed** tab shows **Update to v&lt;version&gt;**, the top of the list counts the updates available, and the plugin's page shows the installed and available versions with an **Update** button. The plugin's card in the **Browse** tab shows **Update** too. A newer version that needs a later release of OpenAVC shows **Needs OpenAVC v&lt;version&gt;** instead of the button, and one that does not run on this system says so instead of the button. A plugin that does not run on this system is offered a newer version that does.

Updating keeps the plugin's settings. A setting the new version adds shows its default on the plugin's page, and the plugin uses that default until you change it. A running plugin is stopped, updated and started again. A new version whose packages could not all be installed is kept as long as it starts, and says what needs attention. If the new version cannot be installed, does not load or does not start, the previous version is put back and started again, and the update's error says what happened to each version. If the previous version does not start again either, the plugin is turned off in the project; turn it on from its page once the problem is fixed.

A plugin is updated only from the catalog it was installed from, which its page names beside the version. A plugin with the same ID in the other catalog is a different plugin: its card in **Browse** reads **A different plugin with this ID is installed** and offers no Install or Update. To change to it, uninstall the installed one first.

For a few minutes after a plugin is updated in its catalog, GitHub can serve the new files alongside the previous list of hashes, or the other way around. OpenAVC checks a download that doesn't match against a fresh copy of the list before refusing it. If they still disagree, the update is refused with "This plugin was updated a few minutes ago and cannot be installed yet. Try again in five minutes." The refresh button at the top of the Plugins view fetches each catalog's list from GitHub again.

## Uninstalling Plugins

1. Open the plugin's page in the **Installed** tab, or find its card in the **Browse** tab
2. Click **Uninstall** (the trash icon on a Browse card), then **Yes, Uninstall**

The plugin files are removed from `plugin_repo/` and its configuration is removed from the project.

**Uninstall** is dimmed while the plugin cannot be uninstalled. Point at it or click it to see why:

- Disable the plugin first: a plugin that is enabled in the project is not uninstalled, and stays running.
- A plugin that includes drivers takes them with it. It is not uninstalled while a device in the project uses one of them: open each device and choose another driver, or delete the device, first.

A plugin that came with the system shows **Part of this system** in place of Uninstall. It stays installed, is updated only from the catalog it came from, and keeps its settings when you load a project that does not include it. Disable it to stop it. On Windows its firewall rule is removed too, and uninstalling OpenAVC removes any that are left.

---

## Project Portability

Plugins are tracked in the project file just like drivers. When you export a project, installed plugins are bundled in the export. When you import a project on another machine:

- Bundled plugins are installed automatically from the project package, with the drivers they include, without the catalog check above, otherwise the same way an install from Browse is: the packages each one needs are installed first, and one that needs a newer version of OpenAVC, or that does not run on this platform, is left out. A bundled plugin that was left out, or whose packages could not all be installed, is named in the import's warnings with what to do next. One whose code does not load is named there too, and listed as [did not load](#plugins-that-did-not-load). A project with a device on a plugin's driver bundles that plugin. A bundled plugin keeps the catalog it was installed from, so its updates come from the same catalog on the other machine
- A plugin already installed on the other machine is kept as it is. When the project came with a different version, the import's warnings say which version was kept
- Plugins not bundled show as "Missing" with a button that opens the Browse tab
- A plugin installed here already that does not run on this platform shows a warning (e.g., "Plugin 'Stream Deck' is not compatible with Linux ARM64"). Disable or uninstall it from its page
- A plugin's logins stay on the system they were entered on. An export carries them only when **Include logins** is ticked, sealed with a passphrase; imported without them, each plugin shows "Not saved on this system" in its settings until the login is entered again

---

## Using AI Assistants

If you use an AI coding assistant (Claude, ChatGPT, Copilot, etc.), you can point it to the `AGENTS.md` file in the [community plugin repository](https://github.com/open-avc/openavc-plugins/blob/main/AGENTS.md). It contains the complete Plugin API, manifest format, configuration schema, and examples in a format optimized for LLM agents. The repository also includes a `validate.py` script that your assistant can use to check its work.

---

## See Also

- [Creating Plugins](creating-plugins.md). Developer guide for building your own plugins
- [Devices and Drivers](devices-and-drivers.md). Adding and managing hardware
- [Creating Drivers](creating-drivers.md). Building device drivers
