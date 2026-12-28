# OpenAVC v0.43.0

New in this release: a Color Picker control in the UI Builder, an Automatic behavior tab for turning off what a panel does on its own, and state keys for a macro's progress. On systems paired with OpenAVC Cloud, project backups and templates now include scripts, images, drivers and plugins. There are also security fixes (see Security) and a few things to check after updating (see Updating).

## UI Builder

* New **Color Picker** control: a color wheel, up to 16 swatches, and a brightness bar. The color is sent while the finger moves. Choose the light from the **Light** list, or set up any other light under Bindings. Macro steps that set a color have a color box.
* New **Panel Settings > Automatic behavior** tab: a list of what a panel does on its own, such as greying out a control whose device is offline or showing a message when a press doesn't work. Each one can be turned off for the whole panel or for one control. Everything is on by default, so existing panels look the same.
* A button can show a loading wheel or a progress bar while its macro runs.
* When a save is refused because the project was changed somewhere else, your edit is kept, with a choice of **Reload Theirs**, **Save Mine Over It** or **Keep Editing**.
* Theme color overrides now apply to every control. Labels, inputs, lists, matrices and camera presets were left in the theme's own colors.
* Smaller fixes: Undo after a plugin or device saves its own settings, state key search with words in any order, and matrix labels lost when Sources or Destinations changed.

## Macros, triggers and scripts

* New state keys for every macro: `system.macro.<macro_id>.running`, `.progress` (0 to 100) and `.step`.
* New `system.panel_connected` and `device.<id>.restart_seconds` state keys, and a `ui.failed.<element_id>` event for a press that didn't work.
* Editing a device or updating its driver no longer runs the State Change triggers on its readings.
* Fixed: Set Variable steps stored a number as text.
* Fixed: a schedule set for an hour skipped by daylight saving time ran every 30 seconds.

## Panel

* If a panel's page doesn't finish loading, it is loaded again automatically.
* A panel that connects while a macro is running now shows it as running.
* Fixed: one bad value from a device, such as a level of minus infinity, could stop every panel from opening.

## Devices and drivers

* Discovery is much faster on large networks. On Linux with a firewall turned on, the ports a scan needs are now opened.
* Fixed: devices that weren't responding showed Connected on each retry.
* Fixed: a UDP, OSC or SNMP device entered by name could hold up every other device while it was off.
* The Windows and macOS apps now include all of Python's standard library, so Python drivers that load on Linux load there too.
* Driver authors: `color_form` for how a device takes a color, `query_for` for a zone or channel's name and online state, IR codes in the Driver Builder, and more mistakes covered by the driver check. Installed drivers with these mistakes still load.

## Network, updates and logs

* The HTTPS certificate is now updated automatically when the system's address or name changes, with no restart. Tablets and browsers that trust it don't have to be set up again.
* The Panel Access address, its QR code and the panel app's server list now follow a computer moved to another network.
* A static address set from the Programmer is undone after 10 minutes unless the Programmer is opened at the new address. For the Raspberry Pi image, and Linux with NetworkManager.
* If the power is cut during an update, the previous version is restored at the next start, and the update is installed at the start after that. For updates from this version on.
* Fixed: on Windows, macOS and Docker, a second log file grew with no size limit. It now has only warnings and errors.
* Exports of any size can be imported.
* Touch panels that run OpenAVC themselves: new panel software is listed on the **Updates** page of a paired panel, with an **Install** button.

## OpenAVC Cloud

* Project backups now include the scripts, images, audio, custom controls, themes, drivers and plugins a project uses. **Restore** brings all of it back.
* Templates made from a system include the same files. A system on an earlier version gets the project file only.
* An update sent to an offline system is now installed after it reconnects.
* **Undo** in the AI Assistant now also restores scripts, custom controls and deleted images.
* The reason a device is offline is shown under its name.
* An organization's Viewers can now only view. Make someone an Admin if they need the other tools.
* The Deploy Templates permission is now named **Restore Projects**.

## Security

* A web page at another address could set the first password on a system not yet set up, or change a system with no password, through the browser of someone on its network. Versions 0.42.1 and earlier. See the [security advisory](https://github.com/open-avc/openavc/security/advisories/GHSA-5xjc-rx3g-62c2).
* The Programmer, the Simulator and first-run setup can no longer be shown inside another site's page.
* On Linux and the Raspberry Pi, the update, firewall and password steps that run as root could be used by a plugin or script to reach files outside OpenAVC.
* A line break in text typed on a panel could send a device a second command. The value is now refused.
* Passwords typed into a device's address, or reported back by a device, are now hidden in the log, in problem reports and from the AI Assistant.
* If `system.json` couldn't be read, OpenAVC started with no password. The last saved settings are now used.

## Updating

* On Linux and the Raspberry Pi, this update restarts the server a second time, about 90 seconds after the first.
* On Windows, event names and `*` patterns in triggers, scripts and alert rules now have to match capital letters, as on Linux and macOS. If a trigger stops running after the update, check its capitals.
* An HTTPS certificate made by 0.42 or earlier is replaced at the first restart after the system's address changes. Tablets and browsers have to be set up again that one time.
* A countdown with a Timezone set now counts to that timezone's time. The panel's own time was used before.
* A level meter with a range such as 0 to 100 is now one color. Set **Green to** and **Yellow to** for color changes.
* Ask for Help: `system.help_state` is now `sending` until the request has arrived. If a page shows text for each state, add text for `sending`.
* Paired systems now send a project's files with each cloud backup. To keep them on site, turn off **Include project files in cloud backups** on the Cloud Connection page.
* Linux with firewalld: ports are now opened in each zone that has a network adapter. If you limited OpenAVC to certain addresses by hand, do the same in the other zones.
* On Linux, `journalctl -u openavc` now has only starts, stops, warnings and errors. Everything else is in `/var/log/openavc/openavc.log`.
