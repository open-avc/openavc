# OpenAVC v0.42.0

This release adds sub-pages and a Web Page element to the UI Builder, lets a condition compare with another key's value, and gives every device one `presence` word for its connection state. Device settings can be changed while the device is offline. An update or rollback that can't back up the project stops before anything changes, Rollback keeps a copy of the running project, and Update History says how each one ended. A plugin that cannot install a package, load or start now says why and keeps the version that worked. The Dashboard has a Services section. Alerts raised while OpenAVC Cloud can't be reached are kept and sent when the connection is back, and cloud backups can include a system's logins, sealed with a passphrase set on the system. Panels opened through Remote Access load faster.

## UI Builder

* New: **Sub-pages.** One area of a page changes while the rest of the page stays. Add a Sub-page from Add above the canvas, place a Sub-page Container, set its Default Sub-page, and give buttons a Show Sub-page action; a macro's Show Sub-page step does the same. The switch reaches every panel showing the container, and each switch raises the event `ui.subpage.<element_id>`. An idle panel returns every container to its Default Sub-page.
* New: **Web Page** shows a page from another address in a box on the panel, such as a camera's viewer or a device's settings page. Page Width, Page Height, Zoom, From Left and From Top choose the part of the page shown, and Scrolling can be locked. **Forms**, **Dialogs**, **Pop-ups** and **Sign-in** each let the page do one more thing. `ui.<id>.url` changes the page while the program runs. A site that refuses to be shown inside another page stays blank, and so does an `http://` page on a panel opened in a browser over `https://`. The UI Builder guide says which device sign-ins stay signed in.
* Deleting a control or a page lists the controls, macros, triggers, variables and scripts that still name it, in a message that stays until you close it.
* Validate reports more: a binding left half set up, two controls or two pages with the same id, arrangements that clash or loop, a control inside something that is not a group, a Select option written as a list of actions, a control ID that is not lowercase letters, digits and underscores, and a `$var.` reference to a variable the project does not define. The AI assistant's panel review reports the same things.
* Size warnings measure a control on a dialog, a sidebar or a sub-page against that box. The canvas of an overlay or a sidebar shows its own controls only.
* In the built-in themes, a gauge's fill, a list's selected row and a matrix's routed crosspoint follow the accent color. Saving or importing a theme redraws the panels showing it without a reload. The icon picker offers Lucide's newer icon set, and icons saved under a renamed name still draw.
* Fixed: Preview draws the page in Safari; buttons with an Appearance binding stay where you put them; an ID typed in the properties panel is no longer given to the next control clicked; the Value list names a device's channels as the Devices view does.

## Programmer

* New: a condition's value starting with `$`, such as `$var.wanted_input`, compares with that key's current value, in macro steps, trigger guards, State Change triggers, a control's Visible when and Stream Deck rules. A Wait Until finishes, and a control shows or hides, when either key changes.
* A trigger guard can check what fired it with `trigger.<field>`, for example to run only when an event's `source` is `hdmi1`. A State Change trigger with a Delay can compare with `$trigger.old_value`. Fire now gives the macro the `$trigger.*` values its trigger can supply.
* A trigger or macro that did not run says why. The trigger card and the macro editor show "Skipped:" with the reason, and Test and Fire now say why a macro did not start. `trigger.skipped` and `macro.skipped` include a `code` and a `message`.
* A fire waiting in a trigger's delay, debounce or queue now survives a project save. A trigger's Cooldown starts only when its macro starts.
* Scripts: `await macros.execute(...)` returns `"completed"`, `"failed"`, `"cancelled"` or `"skipped"`. A `ui.<id>.<property>` write that changes nothing on the panel is answered with a warning that says why, and the script and macro editors mark it.
* Deleting a macro or a device lists what still uses it, Stream Deck keys and MQTT Bridge rules included. Delete Unused keeps a variable that a control's visibility reads.
* Ask for Help's Urgency list offers Something has stopped working. The schedule editor no longer rewrites a schedule its quick controls can't show, and reads a cron the way the scheduler does.
* Fixed: a failure inside a Conditional or a called macro shows on the step that holds it; Convert to Script keeps the trigger's values; a trigger that shares its id with another trigger is marked; scrolling over a number box leaves its number alone.

## Panel

* Buttons and faders follow the finger that pressed them. Lifting one finger lets go only what that finger held, and two faders dragged at once each follow their own finger. A routing matrix routes one crosspoint at a time and ignores a palm on the grid.
* Panels opened through Remote Access load the first time in about 1.5 to 2.5 seconds, where they took about 6, and in about 1 second when opened again in the same session. On a Raspberry Pi the first load takes about 3 seconds, and about 1.4 when opened again. A Remote Access session that nobody uses for an hour ends.
* A panel left open through an update loads its page again when the update brings new panel code.
* A toggle whose device is offline shows neither state, and a press sends its On Action. A Power On button whose device is paused, turned off in the project or waiting for its driver is marked as a press that will be refused.
* A button stays busy while its Off or Long Press action runs a macro, so the macro can't be started twice from that button.
* Fixed: a fader or camera preset lets go when the tablet interrupts the touch; a list lights no row while its device is offline; an overlay chosen as the Idle Page opens as a dialog over the home page; changing themes shows the new theme whole; a button with a damaged press mode no longer stops every panel loading.

## Devices and drivers

* New: every device has `device.<id>.presence`, one of `online`, `restarting`, `asleep`, `paused`, `waiting_for_driver`, `disabled`, `offline` or `connecting`. The device list, the Dashboard and the device's page agree on it, and the device list has Paused, Restarting and Disabled filters.
* New: a device setting can be changed while the device is offline. The value shows "Queued: sent when the device reconnects" and goes out when the device comes back. A login such as an admin PIN still waits until the device is online. A queued value that did not land says why, and can be removed.
* A TCP device that is only sent commands goes offline about 90 seconds after its network dies. A TCP, UDP or OSC device whose polls time out stays offline until it answers again, and its Connected and Disconnected triggers no longer fire on every retry.
* A serial device wired through a bridge goes offline with the bridge's reason when the bridge's port can't take its settings. Installing a bridge's missing driver brings the devices on it online.
* An IR code's repeat is a whole number from 1 to 50, and a Driver Builder command can send an IR code. A command that asks before it is sent asks the same question everywhere.
* Commands, responses or IR codes saved on a device whose driver does not take them are listed at the top of its page with a **Remove them** button. Commands & Responses saves only the rows you change.
* Device Audit: Full support is suggested only when every command was tried and confirmed, and a status query counts as answered only when the driver read a value from the device's reply.
* Driver authors: an HTTP poll, start-up or read-back line can name its method (`POST /api/status`). `enabled` and `disabled` mean true and false. A device setting can be marked `secret: true`. The driver checks refuse more mistakes, such as an unquoted `on` where the driver means a word, and an installed driver with one keeps loading with the problem named on its Installed entry. Simulated devices answer more commands the way the equipment does.

## Plugins

* A plugin whose Python package or library could not be installed is installed and listed with "(needs attention)". Its page names each package and why, and **Retry** installs them again. A plugin whose code did not load is listed with "(did not load)" and the reason.
* A plugin update that does not install, load or start puts the previous version back and starts it again.
* A plugin's page says which required settings are still empty ("Needs: Host"), and a setting a plugin update adds shows its default.
* Browse says what a plugin does before you install it, and greys **Install** on a plugin built for other platforms. **Uninstall** says why it is held back. A plugin is updated only from the catalog it was installed from, which its page names beside the version.
* On Windows and macOS, a plugin's Python packages are chosen the way Linux and Docker choose them, and a community Python driver can use every library OpenAVC ships.
* Plugin authors: a plugin can include its own drivers and add devices with `api.add_device()`, have a page of its own in the Programmer (`renderer: "page"`), and be told why it is being stopped. Creating Plugins has the details.
* Stream Deck (plugin 1.39.0 to 1.48.0): a key runs every action in its list, conditions compare the way a touch panel does, a key on a device OpenAVC cannot reach shows `--`, and **Shown decimals** rounds a reading.
* Fixed: a plugin whose port or short guest address is taken says so on its page; Present's ports are opened in the server's firewall; Present and Video Panel start again after the server ended without stopping them.

## Projects, backups and updates

* An update or rollback whose backup can't be written, for example on a full disk, stops before anything changes and says why. On Linux and the Raspberry Pi an update is unpacked and checked before it replaces anything, so a damaged download leaves the system as it was. Running the Linux install script again upgrades the way an update does.
* **Rollback** goes back only to an earlier version. It keeps a copy of the running project under Backups as "Before rolling back to v0.41.0", and no longer deletes the backups taken before updates. On Windows, Rollback runs the kept installer only when it is signed by OpenAVC LLC.
* An automatic rollback happens only when there is an earlier version to go back to, and stops with the reason if the projects can't be put back. Update History says how each update and rollback ended.
* On Windows, an update now moves aside a file another program has open, where it used to stop halfway and leave the server stopped. The tray now opens your browser without OpenAVC's libraries, so the browser no longer keeps an OpenAVC file open. An installer that could not set up the OpenAVC service says so, and an unattended install ends with exit code 9.
* On a Raspberry Pi flashed from the OpenAVC image, an update also brings the files the image put outside the application up to date, and on a Mac the launch settings, from the next time the Mac restarts. A file you changed is left as it is, with OpenAVC's version saved beside it as `.new`, and the Updates view lists it.
* Opening another project, starting a blank one or restoring a backup replaces the whole project: scripts, images, custom controls, themes and saved values. A system whose project file is missing or will not load starts on that project's newest backup, and the Dashboard says so.
* The Dashboard's Services section shows Inter-System, the network announcement, the cloud connection, the trusted certificate, update checks and panel software updates as Running, Retrying, Stopped trying or Did not start, with the reason. Scripts and panels can read them from `system.service.<name>.state`.
* Fixed: the tray, the menu bar, the Raspberry Pi's screen and the Windows installer's Finish page open the address the server is serving, HTTPS included; Settings keeps saying a restart is needed until it happens; joining Wi-Fi on a Raspberry Pi works after a wrong password.

## Cloud

* Alerts raised while OpenAVC Cloud can't be reached are kept and sent when the connection is back, marked "Raised while this space was offline". **Mark resolved** makes the space raise the alert again if its reading is still outside its limits.
* **Logins in Cloud Backups**, on the Cloud Connection page, includes the project's logins in its cloud backups, sealed with a passphrase set on that system. OpenAVC Cloud never receives the passphrase. Restoring onto a replacement system asks for it.
* A device command sent from OpenAVC Cloud answers with what the device said. A slow command, ping, push or update no longer drops the system's connection. The Devices card shows each device as the Programmer does: Connected, Offline, Restarting, Asleep, Paused, Disabled or Driver not installed.
* Alert rules compare the way a macro condition does, words in any case and 1 the same as 1.0, and offer contains, matches (regex), is one of and isn't one of. The built-in CPU and memory alerts wait five minutes, and a device paused by Live Test or a Device Audit raises no offline alert for its first hour.
* The Cloud Connection page and the Dashboard's Cloud tile say why a connection stopped: Needs pairing, Needs update, Not encrypted or Not running.
* The AI assistant names the release it needs, with a button to install it. It can set a macro's own Overlap and Cooldown, and update a plugin in place, keeping its settings.

## IT and security

* Each release publishes a software bill of materials (`openavc-<version>.cdx.json`), and every release file, the Docker image and the Raspberry Pi image can be checked with `gh attestation verify <file> -R open-avc/openavc`.
* Logins and keys are masked wherever the cloud, the AI assistant, the Device Audit or an error would repeat them, including keys typed into a device's setup wizard and errors shown again after the screen is reopened.
* Pairing with an `http://` cloud address on another computer is refused, and a Remote Access session whose data address is not encrypted ends at once.

## Updating

* The project format is now 0.19.0.
* This update is installed by the version you are running now, so the new way an update is checked and put in place takes effect from the next update. The Windows installer's changes apply to this one.
* Linux, Raspberry Pi and appliance hardware systems need the internet for this update, which installs new packages. A system that can't reach it puts the update off and stays on its current version.
* A panel that is open while this update installs needs to be opened again once by hand (close and reopen the panel app, or refresh the browser). Until then, a Sub-page Container or Web Page added afterwards is a blank space on it.
* Behavior changes: a toggle on an offline device sends its On Action; a condition value starting with `$` compares with that key, where it compared the text; a Visible when with an empty all-of group now hides the control; going back or closing an overlay no longer sends `ui.page.$back` or `ui.page.$dismiss`; flows and scripts that read the `reason` of `macro.skipped` should match on `code`; an HTTP driver line that starts with a method now sends that method; a device login setting is never queued; the Dashboard's Cloud tile reads Connected and Disconnected.
* The First Monday schedule example is now `0 8 * * 1#1`. A trigger made from the old one also ran on the 1st through the 7th, so change it to the new cron.
* Importing a plain `.avc` exported before this update can count as another project, and the space's scripts, images, themes and saved values then go to the "Before importing" backup. Export a fresh `.avc` or `.zip` from the running space before editing it.
* A custom theme copied from a built-in theme keeps the colors it was saved with. Type `var(accent)` in its Theme Studio fields to make them follow the accent.
* After a rollback to 0.41.0, Show Sub-page steps fail with "Unknown macro action", and a condition value starting with `$` is compared as text.

## Thanks

Special thanks to Ziki, who wrote the code sub-pages and the Web Page element are built from.
