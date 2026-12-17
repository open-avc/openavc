# OpenAVC v0.42.1

This release fixes the Windows installer on PCs with Smart App Control turned on, and includes security fixes (see Security). New: Go to Page and Show Sub-page can move only some panels, panels can show values shared by another OpenAVC system, automatic commands in Device Audit, and GPIO devices.

## New

* Go to Page and Show Sub-page have a new **Panels** setting: **All panels** (the default), **The panel that was pressed**, or **Panels by name**.
* A control can be bound to a value another OpenAVC system shares through Inter-System. Those values are listed under **Peer** in the state key picker.
* Device Audit: automatic commands. Each command that can be checked and put back is sent one at a time, and the earlier value is sent back before the next one.
* GPIO devices, for the digital inputs and relay outputs of the computer OpenAVC runs on, such as a Raspberry Pi's header pins. For Python drivers, with OpenAVC on Linux.
* Discovery: WS-Discovery, for finding network cameras and encoders. A scan uses UDP 3702 for it, and only when a driver has a WS-Discovery type.
* Present, Video Panel and Stream Deck can be installed on a Mac. Needs Present 0.8.0, Video Panel 0.24.0 and Stream Deck 1.49.0.
* Settings > Network lists each network adapter by the name the computer's own network settings use, such as Wi-Fi or Ethernet.
* A template deployed from OpenAVC Cloud can bring its logins, entered once in the Deploy to Systems dialog. OpenAVC Cloud does not store them.

## Fixes

* The Windows installer runs on a PC with Smart App Control turned on. Before, it could stop with "Unable to execute file in the temporary directory. Setup aborted. Error 4551".
* Windows: after a project holding a read-only file was opened, every later Open from the library, restore and new blank project failed.
* Turning on HTTPS with a trusted certificate left tablets offline or waiting for approval again.
* Linux: a device on a USB-to-serial adapter could not connect.
* A command that needs a value with no default was sent without it.
* A plugin installed while another plugin was running the same helper did not start.
* MQTT Bridge connected and dropped several times a second after its settings were saved. Needs MQTT Bridge 1.4.3.
* After the connection to OpenAVC Cloud dropped and came back, readings not yet acknowledged were lost.
* Raspberry Pi: the kiosk screen kept opening port 8080 after the HTTP port was changed.
* Smaller fixes: slider Orientation in the UI Builder, the Project Library on a full disk, a panel's accent color after an update from 0.41.0, Discovery's driver order for a PJLink projector, and driver files the community library turned away after they passed Validate.

## Security

* A web page from another address could act as a panel, on versions 0.36.0 through 0.42.0. A page open in a browser on the OpenAVC computer could send device commands, run macros and set variables, and with Panel access set to Anyone on the network so could a page in any browser on the network. Only the system's own pages are accepted now. Advisory: [GHSA-wpfh-24jm-7xv3](https://github.com/open-avc/openavc/security/advisories/GHSA-wpfh-24jm-7xv3)
* A website could reach the panel of a system with Panel access set to Anyone on the network, or the Programmer of a system with no password or not yet set up, by pointing its own name at the system. These are now accepted only at the system's address, its computer name, a name on its certificate or a name listed under Settings > Access > **Names for this system**.
* Each request a paired system sends OpenAVC Cloud is now signed for the one action it is for.
* Wrong passwords are now limited on live connections too, and the log file records sign-ins and administrator changes.

## Updating

* A panel opened at a name of your own, such as one from your DNS, shows the approval screen once after this update. Approve it, or add the name under Settings > Access > **Names for this system** (`OPENAVC_HOST_NAMES` for Docker). Panels opened by address or by the computer's name are not affected.
* Behind a reverse proxy, pass on the address the browser opened, port included (in nginx, `proxy_set_header Host $http_host;`), or panels show **Address not accepted**.
* On a system with no password, a script or REST client that uses a name of your own is refused with 403 until the name is listed. On a new install, open the Programmer at the system's address the first time.
* Docker with a USB-to-serial adapter: add `group_add: dialout` beside `devices:` in the compose file.
