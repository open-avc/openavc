# OpenAVC v0.42.0

New in this release: sub-pages and a Web Page control in the UI Builder, `$` values in conditions for comparing against another key, a `presence` state on every device, and device settings that can be changed while the device is offline. If the backup taken before an update or rollback fails, nothing is changed. There is a new Services section on the Dashboard, and panels opened through Remote Access load faster.

## UI Builder

* New **Sub-page** page type and **Sub-page Container** control. One area of a page switches between sub-pages while the rest of the page stays the same. Buttons switch it with a **Show Sub-page** action, and macros with a Show Sub-page step. The switch applies to every panel showing the container, and each container goes back to its Default Sub-page when the panel goes idle.
* New **Web Page** control for showing a page from another address on the panel, such as a camera's viewer or a device's settings page. Page Width, Page Height, Zoom, From Left and From Top set the part of the page shown. Forms, Dialogs, Pop-ups and Sign-in are allowed per control. The URL can be changed at runtime with `ui.<id>.url`. Sites that block being shown inside another page stay blank, and so does an `http://` page on a panel opened in a browser over `https://`.
* Deleting a control or a page now lists the controls, macros, triggers, variables and scripts that still reference it.
* Validate now checks for duplicate control and page IDs, bindings left half set up, control IDs that aren't lowercase letters, digits and underscores, and `$var.` references to variables that don't exist.
* In the built-in themes, gauges, selected list rows and routed matrix crosspoints now use the accent color. The icon picker has Lucide's newer icon set.

## Macros, triggers and scripts

* New: a condition's value can be another key, written with `$`, such as `$var.wanted_input`. This works in Skip If, Conditional and Wait Until steps, trigger guards, State Change triggers and a control's Visible when.
* New: trigger guards can use `trigger.<field>`, the values from the event or state change that fired the trigger, such as an event's `source`.
* When a trigger or macro doesn't run, the reason is shown on the trigger card and in the macro editor, for example the Cooldown or the macro already running. The `trigger.skipped` and `macro.skipped` events include a `code` and a `message`.
* Trigger fires waiting in a delay, debounce or queue are no longer dropped when the project is saved.
* `await macros.execute()` now returns `"completed"`, `"failed"`, `"cancelled"` or `"skipped"`.
* Deleting a macro or a device now lists everything that uses it, including Stream Deck keys and MQTT Bridge rules.

## Panel

* Buttons and faders are now tracked per finger. Two faders can be moved at once, and lifting one finger no longer releases a button held with another. On the routing matrix, a second finger or a palm is ignored.
* Panels opened through Remote Access now load in about 1.5 to 2.5 seconds the first time, down from about 6, and in about 1 second when opened again in the same session. On a Raspberry Pi: about 3 seconds the first time and 1.4 seconds after. Remote Access sessions end after an hour with no use.
* Panels left open through an update are reloaded when the update includes new panel code.
* A toggle whose device is offline shows neither state, and pressing it sends its On Action.

## Devices and drivers

* New `device.<id>.presence` state on every device: `online`, `restarting`, `asleep`, `paused`, `waiting_for_driver`, `disabled`, `offline` or `connecting`. The device list, the Dashboard and the device page all use it, and the device list has new Paused, Restarting and Disabled filters.
* Device settings can now be changed while the device is offline. The value is queued and sent when the device reconnects. Login settings, such as an admin PIN, still have to be entered while the device is online.
* TCP devices that are only sent commands now go offline about 90 seconds after their network connection is lost. Devices with timed-out polls stay offline until they respond again, instead of showing Connected on every retry.
* Serial devices connected through a bridge now go offline, with the reason shown, when the bridge port can't use the device's serial settings.
* Driver authors: HTTP poll lines can include a method (`POST /api/status`), device settings can be marked `secret: true`, and commands can send an IR code through an IR bridge. The driver check covers more mistakes. Installed drivers with these mistakes still load, and the problem is shown in the Installed list.

## Plugins

* If a plugin's Python package or library can't be installed, the plugin is still installed and listed as "(needs attention)", with the reason and a **Retry** button. A plugin whose code doesn't load is listed as "(did not load)" with the reason.
* If a plugin update fails to install, load or start, the previous version is restored.
* Empty required settings are listed at the top of the plugin's page.
* Browse now shows what each plugin does before it is installed, and **Install** is disabled for plugins that don't support the system's platform.
* Plugin authors: plugins can include their own drivers, add devices with `api.add_device()`, and have their own page in the Programmer.

## Updates and backups

* If the backup taken before an update or rollback fails, for example on a full disk, nothing is changed and the reason is shown.
* Linux and Raspberry Pi updates are unpacked and verified before anything is replaced, so a damaged download leaves the system unchanged.
* Rollback now only goes to an earlier version, and a copy of the running project is saved to Backups first. On Windows, the kept installer is only run if it is signed by OpenAVC LLC. Update History shows the result of every update and rollback.
* Windows: a file held open by another program is now moved aside during an update. Before, the update stopped halfway with the server stopped. The tray now opens the browser without OpenAVC's libraries, so the browser doesn't hold an OpenAVC file open.
* Raspberry Pi: updates now also update the files the OpenAVC image installed outside the application. A file you changed is left as is, with OpenAVC's version saved next to it as `.new`.
* Opening another project, starting a blank project or restoring a backup now replaces the whole project, including scripts, images, custom controls, themes and saved values. If the project file is missing or won't load, the newest backup of that project is opened.
* New Services section on the Dashboard: Inter-System, network announcement, cloud connection, trusted certificate, update checks and panel software updates, each with its status and the reason when it isn't running. The same status is in `system.service.<name>.state`.

## Cloud

* Alerts raised while the cloud connection is down are now stored and sent when the connection is back.
* New **Logins in Cloud Backups** on the Cloud Connection page. Device and plugin logins are included in cloud backups, encrypted with a passphrase set on the system. The passphrase is never sent to OpenAVC Cloud.
* The device's response to a command sent from OpenAVC Cloud is now shown in the portal. The cloud connection no longer drops during slow commands, pings, pushes or updates.
* Alert rule comparisons now ignore case and treat 1 and 1.0 as equal. New comparisons: contains, matches (regex), is one of and isn't one of.

## IT and security

* Each release now includes a software bill of materials (`openavc-<version>.cdx.json`). Release files can be verified with `gh attestation verify <file> -R open-avc/openavc`.
* Passwords and keys are now masked in more places, including errors, setup wizard steps, the Device Audit and data sent to OpenAVC Cloud.

## Updating

* The project format is now 0.19.0.
* Linux, Raspberry Pi and appliance hardware systems need an internet connection for this update, which installs new packages. Without one, the update is postponed and the system stays on its current version.
* Panels that are open during this update need to be reopened once by hand (close and reopen the panel app, or refresh the browser).
* This update is installed by the version currently running, so the new update steps take effect from the next update. Changes to the Windows installer apply to this update.
* Behavior changes: a toggle on an offline device sends its On Action; a condition value starting with `$` is compared with that key instead of as text; a control whose Visible when is an empty all-of group is now hidden; `ui.page.$back` and `ui.page.$dismiss` are no longer sent; scripts and flows that check the `reason` of `macro.skipped` should use `code`; device login settings are never queued; the First Monday schedule example is now `0 8 * * 1#1` (triggers made from the old one also ran on the 1st through the 7th).
* A plain `.avc` exported before this update may import as a different project, which moves the space's scripts, images, themes and saved values to the "Before importing" backup. Export a fresh `.avc` or `.zip` from the running space before editing it.
* After rolling back to 0.41.0, Show Sub-page steps fail and `$` condition values are compared as text.

## Thanks

Special thanks to Ziki, who wrote the code sub-pages and the Web Page element are built from.
