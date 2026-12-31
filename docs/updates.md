# System Updates

OpenAVC checks for updates automatically and can install them from the Programmer IDE. This guide covers how updates work, how to install them, and what to do if something goes wrong.

## How Updates Are Discovered

OpenAVC checks for new releases once a day by querying GitHub Releases. No cloud connection is needed. The interval is set in **Settings > Updates** (`updates.auto_check_interval_hours` in `system.json`) if you want it more or less often, and the checks can be switched off there. A change to either applies as soon as it is saved. This holds on a system running a version later than v0.41.0; on v0.41.0 or earlier it applies at the next restart. If a newer version is found, you'll see:

- An **update indicator** in the Programmer IDE sidebar (an upward arrow icon above the connection dot)
- An **update card** on the Dashboard: "OpenAVC vX.Y.Z available"

Both link to the Update view where you can see details and install.

## Checking Manually

Open the Programmer IDE and navigate to the **Updates** view (click the sidebar indicator, or click the dashboard card). Click **Check for Updates** to query GitHub immediately instead of waiting for the next automatic check.

## Installing an Update

From the Updates view, click **Install vX.Y.Z**. A progress dialog walks through each step:

1. **Creating backup** of your projects, drivers, and configuration
2. **Downloading** the update from GitHub (with a progress bar)
3. **Verifying** the download's SHA256 checksum
4. **Applying** the update to your system
5. **Restarting** the server

The restart stops the system the way any other restart does: **System Stopping** triggers run, persisted variables are saved, plugins stop and every device is disconnected before the new version starts. A rollback stops the same way. This holds for an update or rollback from a version later than v0.40.0.

While an update or rollback is being installed, the system takes no other. Another Install, a rollback, or an update sent or staged from OpenAVC Cloud is refused with a message naming the version being installed, until the new version starts or the update fails. A restart is refused the same way until the update restarts the server itself, whether it is asked for from Settings or from OpenAVC Cloud. A restart a change of network adapter needs waits for the update and then goes ahead if the update failed. This holds on a system running a version later than v0.41.0-rc1.

Verification is mandatory. If a download cannot be checked against a published SHA256 checksum, the update is refused and nothing is applied, leaving your current version untouched.

On Linux, the Raspberry Pi appliance, and macOS, updates are also **cryptographically signed**. Each release artifact carries a detached signature, and a privileged pre-start step verifies that signature against a trusted key shipped with your installation before extracting anything. A tampered or unsigned artifact is refused, so a compromised download or release asset cannot be applied. This is what makes the automatic-update path safe to run unattended.

Signature checking is active on systems running v0.32.1 or later, the first release to carry the trusted key. The update onto v0.32.1 itself is checked against its published checksum, the same way earlier updates were.

On Windows, the downloaded installer's digital signature is checked before it runs. Windows must confirm the signature and that the file is unchanged since it was signed, and the signer must be OpenAVC LLC. An unsigned installer, one signed by anyone else, or one with a single byte changed is refused and nothing runs. The Updates view says why, and where to download the installer to run it yourself. This check is active on systems running v0.39.0 or later. A rollback checks the installer it runs the same way (see Manual Rollback).

Do not close the browser or power off the system during this process. After the restart, the Programmer IDE reconnects automatically and shows a confirmation toast. On Linux and the Raspberry Pi, an update to v0.43.0 from an earlier version restarts the server once more, about 90 seconds later. On Windows and macOS, a power cut while the new version is starting, before that toast, rolls the update back (see [Automatic Rollback](#automatic-rollback)).

Any other Programmer tab that was open through the update, or through an update or rollback started from OpenAVC Cloud, reconnects too and keeps the screens it loaded. It shows "OpenAVC is now version X. Reload this page to use it." with a **Reload** button until it is reloaded or the message is dismissed. The tab is not reloaded for you, so unsaved edits stay. A tab opened on v0.42.1 or earlier shows no message: reload it after its first update.

Panels reconnect by themselves after the restart. A panel that stayed open through the update loads its page again when it reconnects, so it runs the new version's panel. A panel that was opened on v0.41.0 or earlier does not do this: open it again after its first update.

The setup screen on a device's own display is loaded again the same way once the device is back on the new version. A setup screen opened on v0.42.0 or earlier shows its earlier page until the device restarts.

If the new version cannot start, the progress dialog says why and what happens next: either OpenAVC tries again by itself, or it waits on its own page for you to fix the problem and press **Start again**. The dialog keeps waiting, so it still closes when a later start succeeds. This holds for an update from a version later than v0.40.0.

On Windows, the OpenAVC icon by the clock closes while the installer runs and comes back when the update is done. If the icon had been quit before the update, it stays closed. This holds for an update onto v0.40.0 or later. After a rollback to an earlier version, the icon comes back at the next sign-in, or from Start menu > **OpenAVC Tray**.

On macOS, the OpenAVC menu bar item restarts on the new version when an update or rollback is applied. If it had been quit, it stays closed. This holds for an update from a version later than v0.40.0; after an update from v0.40.0 or earlier, the menu bar item runs the new version from the next sign-in, or after quitting it and opening OpenAVC from Applications.

### From the AI Assistant

The [AI assistant](cloud-ai-assistant.md) works on the newest OpenAVC release. On a system running an earlier one, the AI Assistant view says which release to install ("Update to vX.Y.Z to use the assistant.") with an **Install vX.Y.Z** button. The button opens the Updates view, checks for updates and installs that release, or a newer one the check finds, the same way **Install** does, so the server restarts. On a deployment that does not update itself, or where the product firmware carries updates, the button reads **Open System Updates** and opens the Updates view, which says how to update the system. This holds on a system running a version later than v0.41.0. On v0.41.0 or earlier, the AI Assistant view names the release to install and has no Install button.

### If an update cannot be installed right now

On Linux, the Raspberry Pi image, appliance hardware and macOS, an update is applied by a privileged step that runs just before the server starts. On Linux, the Pi and appliance hardware, part of that step downloads the new version's Python dependencies, which needs internet access at that moment. If it cannot get them, or the Python environment cannot be rebuilt, the system is put back exactly as it was and keeps running the version it was on. The same happens on all of them, macOS included, when the new version checks out but cannot be put in place, for example because the copy an earlier update kept for Rollback cannot be removed: the system keeps running the version it was on. That holds for an update from a version later than v0.41.0.

That update is not lost. It is set aside and tried again the next time the system restarts, up to three times, so a system that was offline or on a network with blocked DNS at the wrong moment picks it up by itself once the network is working. Until it succeeds, the Updates view says which version has not been installed and what stopped it.

A power cut, or a restart of the service, while an update is being put in place counts as one of the three. The next start puts back the version that was running, and the update is tried again at the start after that. This holds for an update from a version later than v0.42.1.

After the third attempt nothing tries again on its own. The Updates view keeps saying so, and installing the update again from that page starts over.

On Windows, an update runs the new version's installer, which sets up the OpenAVC service at its end. If Windows is still removing the previous service, which an open Services window can cause, the installer waits up to 30 seconds for it. If the service still cannot be set up, OpenAVC is not running: an installer run by hand says so and what to do, and one run silently, by an update or a deployment tool, ends with exit code 9. Run the installer again; after an update it is in `C:\ProgramData\OpenAVC\update-cache`. If an earlier version is started instead, the Updates view says which version has not been installed and why. This holds for an installer later than v0.41.0.

### If updates did not start

From OpenAVC 0.42.0, if OpenAVC could not start its updates, for example because it could not read a file in its data folder, the Updates view says "Updates did not start on this system" in place of its settings, and the Dashboard's Services section shows **Check for updates** as **Did not start**. The server log says what stopped it. OpenAVC keeps trying on its own, after a minute and then up to once an hour, and the Updates view shows its settings again as soon as it starts. An update sent from OpenAVC Cloud meanwhile is refused, and the portal shows it as failed.

### Update History

Every update and rollback has an entry in **Update History** on the Updates view, from the moment it starts. The entry reads **pending** until the update or rollback ends, and is settled when the server next starts, by the version it is running:

- **success**: the update's new version is running, or, for a rollback, the version it went back to.
- **failed**, with the reason: the backup taken first could not be made; the download or its check failed; the system restarted or lost power before the update was applied, naming the step it was on; the update could not be installed after its third attempt (see above); or a rollback did not take effect and the system is still on the version it was leaving.
- **pending**, with the reason, while an update that could not be installed right now waits to be tried again.
- **reverted**: the update was applied, then rolled back (see Automatic Rollback below).

When the server restarts on the version it was already on, the Updates view shows the same reason, and OpenAVC Cloud shows it for an update that failed or was reverted. This holds on a system running a version later than v0.41.0.

## What Gets Updated

Only the application code is updated. Your data is kept:

- Projects and scripts are preserved
- Installed drivers are preserved, at the versions you installed. They do not update with OpenAVC: after an update, open **Devices > Drivers > Installed** and click **Update to v&lt;version&gt;** on each driver that shows it. A device's page shows the same update under its driver name ([Updating Drivers](devices-and-drivers.md#updating-drivers)).
- System configuration (system.json) is preserved
- Cloud pairing credentials are preserved

A project saved by an earlier release is brought up to date the first time it loads. A setting that holds a value this release does not take, such as Shown Decimals above 20 or a trigger Delay that never ends, is changed to the nearest value that works. The Dashboard then lists each change and where it is, with **Open Validate** to review anything left for you to fix, until you dismiss it. It also lists each condition whose value starts with `$` in a project saved by v0.41 or earlier. That value is now read as another key's value, where it used to be compared as text, so check that each one still does what you want. Importing or opening a project saved by an earlier release does the same.

A project saved by a later version loads too, after a rollback or when a project is sent to a system running an older version. A setting that holds a choice this version does not know, such as a trigger type added later, is kept as it is: that trigger does not fire here, and an Overlap, a page's Contents, a background picture's Size or a layout's orientation works as its default. The Dashboard lists each one where it is, once; a save here keeps them, and the later version reads them again. A value an earlier version saved past a range this one keeps is changed to the nearest value that works, whichever version saved the project. This needs the version you go back to to be later than v0.40.0.

### Files outside the application

On a Raspberry Pi flashed from the OpenAVC image, an update also brings the files the image put outside the application up to date: the screen launcher and its desktop settings, the boot information screen, the first-boot setup, the network announcement, the Stream Deck USB rule, the rule that lets Network settings make changes, and the units behind actions such as a reboot. A file the image never had, because it was flashed from an older image, is added. On a Mac, an update does the same for the server's and the menu bar's launch settings, which take effect the next time the Mac restarts or the installer runs.

If one of these files was changed on your system, the update leaves your version in place and saves OpenAVC's beside it, with `.new` added to the name (`/etc/motd.new`, for example). The Updates view lists each file kept this way. Compare the two and copy across what you need, then delete the `.new` file to clear the notice. A later update that brings a different version saves it beside yours again. A file you delete stays deleted. This needs a version later than v0.41.0.

A backup zip is created before every update and every rollback, stored in your data directory under `backups/`. One taken before an update is named `pre-update-v<version>-<date>.zip`, and one taken before a rollback `pre-rollback-v<version>-<date>.zip`, where the version is the one the system was running. The five most recent of each are kept automatically, so rolling back never deletes the backups taken before your updates. This holds on a system running a version later than v0.41.0; earlier versions name both kinds `pre-update-` and keep the five most recent in all. On Linux and macOS the folder and each backup in it are readable only by the account the service runs as, so open one with `sudo` there.

### What each backup holds

A project is copied three ways: the backup taken before an update or rollback, a project backup in the **Backups** list of the Program view, and **Export**. When an update fails to start and is rolled back automatically, the rollback restores what the table marks "put back". The other ways back to an earlier version restore nothing from a backup (see [Rollback](#rollback)).

| | Before an update or rollback | Project backup | Export |
|---|---|---|---|
| Project file | Yes, put back | Yes | Yes |
| Scripts | Yes, put back | Yes | Yes |
| Assets | Yes, put back | Yes | Yes |
| Custom controls | Yes, put back | Yes | Yes |
| Custom themes | Yes, put back | Yes | Yes |
| Saved variable values | Yes, put back | Yes | No |
| Device logins | The system's login file | The project's, sealed with this system's key | The project's, sealed with a passphrase, if you include them |
| Cloud pairing | Yes | No | No |
| System settings (`system.json`) | Yes | No | No |
| Approved panels | Yes | No | No |
| Installed drivers and plugins | Yes | No | The ones the project uses |
| Collections | Yes | No | No |
| Project Library | No | No | No |
| Plugin data | No | No | No |
| The key the device logins are sealed with | No | No | No |
| HTTPS certificate | No | No | No |
| OpenAVC SSH key | No | No | No |
| Time zone | No | No | No |
| Update History | No | No | No |

The Collections row is the ones you saved. A [collection in a driver](collections.md#collections-in-a-driver) goes wherever its driver does.

An automatic rollback of an update to a version later than v0.41.0 leaves the cloud pairing as the system has it. On appliance hardware, it puts the project's themes back when the update started from a version later than v0.41.0.

To get a project back as it was before an update without rolling back, copy that update's backup off the system and import it with **Import to Library** in the Program view. The project comes with its scripts, images, custom controls and custom themes, and on the system that took the backup its devices use the logins saved there. Its saved variable values are left out. Only the account the service runs as can read the backup: copy it with `sudo` on Linux, the Raspberry Pi and macOS, or as an administrator on Windows. Appliance hardware gives no access to its backups. This needs a version later than v0.41.0.

If the backup cannot be made, for example because the disk is full, the update or rollback stops before anything changes and the Updates view says why. Free up disk space and try again. This holds on a system running a version later than v0.41.0.

An update also needs room for its backup and 500 MB more. With less than that free, it stops before making the backup, and the Updates view says how much space to free. This holds on a system running a version later than v0.42.1; an earlier one makes the backup first, then checks for the 500 MB.

If a project is being opened, restored or imported when the update or rollback starts, the backup is taken once that has finished, so it contains one project, never part of each. After a minute it is taken anyway, with a line in the server log noting that a project change was still running. This holds on a system running a version later than v0.42.0.

## Deployment Types

How updates are applied depends on how OpenAVC was installed:

| Deployment | Can self-update? | How it works |
|-----------|-----------------|-------------|
| **Windows Installer** | Yes | Downloads and runs the new installer silently |
| **macOS Installer (.pkg)** | Yes | Downloads the archive, restarts. The launchd wrapper swaps the app bundle on startup. |
| **Linux (install.sh)** | Yes | Downloads the archive, restarts the service. A helper script applies the update on startup. |
| **Docker** | No | Shows instructions: `docker compose pull && docker compose up -d` |
| **Git (development)** | No | Shows a notification to pull the latest code |

Docker and Git deployments still check for updates and show notifications, but you apply them manually using your normal workflow.

An installed system offers the in-app update and Rollback only while OpenAVC runs as its service. A copy started by hand from a terminal says so instead: start the OpenAVC service, then update from there.

Every deployment above can also be updated without an internet connection. See [Updating a System With No Internet Access](#updating-a-system-with-no-internet-access).

## Behind a Proxy or a Firewall That Inspects Encrypted Traffic

Update checks and downloads check certificates against the computer's own certificate store, and take a proxy from the service's environment (`HTTPS_PROXY`). If a check says the connection "was answered with a certificate this computer does not trust", install your organization's certificate authority in that store; if the network only reaches the internet through a proxy, set `HTTPS_PROXY` on the service. The steps for each install type are in the [Network & Security Cut Sheet](it-network-guide.md#behind-a-proxy-or-a-firewall-that-inspects-encrypted-traffic).

## Updating a System With No Internet Access

OpenAVC needs an internet connection to *find* and *download* a new version, not to install one. A system on an isolated network can be updated from files you carry to it.

Download the files on any machine that has internet, from the Assets list of the release at `https://github.com/open-avc/openavc/releases`. Take the file for your deployment, and take the matching `.sig` file listed next to it. The `.sig` is a signature the system uses to confirm the file is genuine before it installs anything.

### Windows

Copy `OpenAVC-Setup-<version>.exe` to the system and run it. It upgrades the existing installation in place. Projects, drivers, plugins and settings live in `C:\ProgramData\OpenAVC` and are not touched.

### macOS

Copy `OpenAVC-<version>-macos-<arch>.pkg` to the system and run it. Use `arm64` for Apple Silicon and `x86_64` for Intel. It upgrades in place and keeps the version it replaces for **Rollback**, and an update or rollback still waiting is dropped. This holds for a `.pkg` of a version later than v0.41.0. Data lives in `/Library/Application Support/OpenAVC` and is not touched.

### Linux and Raspberry Pi

Copy the archive and its signature into the data directory, keeping the two files next to each other, then stage the update and restart the service:

```bash
sudo cp openavc-0.29.0-linux-arm64.tar.gz openavc-0.29.0-linux-arm64.tar.gz.sig /var/lib/openavc/

sudo tee /var/lib/openavc/apply-update.json >/dev/null <<'JSON'
{"artifact": "/var/lib/openavc/openavc-0.29.0-linux-arm64.tar.gz",
 "from_version": "0.28.0",
 "to_version": "0.29.0"}
JSON

sudo systemctl restart openavc
```

Use `arm64` on a Raspberry Pi and `amd64` on a standard PC or server. Set `from_version` to the version currently running and `to_version` to the one you are installing.

A privileged step that runs just before the server starts picks the file up and applies it. This is the same step the in-app update uses. Watch it work with:

```bash
journalctl -u openavc -b | grep update-helper
```

Do not use `install.sh` for this. That script always fetches the release from GitHub and cannot install a file you already have.

Two things to know before you start:

- **Make a backup first.** In the Programmer IDE, open the **Project** view and click **Create Backup**. An update staged by hand does not create the automatic pre-update backup, so this is your copy of the project. For a copy of the system's settings, also copy `system.json` from the data directory. Rolling the application code back afterwards still works normally from the Updates view.
- **Dependencies.** After swapping in the new version, the system re-checks its Python packages. Almost every release uses the packages already installed and needs no internet for this. If a release does change one, the system cannot fetch it, so it rolls itself back and keeps running the version you had. The journal line above names the package it wanted. Install that release with internet available. On a system with no internet at all, expect the next two restarts to be slower: each one tries the update again before giving up, which is what lets a system that was only temporarily offline install it by itself. After the third attempt it stops and the Updates view says so.

### Docker

On a machine with internet, pull the image and write it to a file:

```bash
docker pull ghcr.io/open-avc/openavc:latest
docker save ghcr.io/open-avc/openavc:latest -o openavc.tar
```

Copy `openavc.tar` to the isolated system, then load and restart:

```bash
docker load -i openavc.tar
docker compose up -d
```

### Raspberry Pi image file

The `.img.xz` image writes a fresh card and is for setting up a new system, not for updating one that is already running. A Pi already running OpenAVC updates with the Linux procedure above.

### Appliance hardware

The all-in-one appliance applies updates through its device supervisor, and has no manual file-based procedure. To update one on an isolated network, connect it temporarily to a network that has internet access.

### Development checkouts

Update the source with your normal git workflow and restart the server.


## Checking a Download

Releases later than v0.41.0 also publish a record of where each file was built and a list of what is in it, for anyone who has to show that before a download is installed.

### Where a file was built

Every file in a release, the Docker image and the Raspberry Pi image carry a build provenance record from GitHub: a signed statement that the file was built by OpenAVC's release workflow from a named commit of the `open-avc/openavc` repository. Check a downloaded file with the GitHub CLI (`gh`):

```bash
gh attestation verify openavc-0.42.0-linux-amd64.tar.gz -R open-avc/openavc
```

Check the Docker image by its name and version:

```bash
gh attestation verify oci://ghcr.io/open-avc/openavc:0.42.0 -R open-avc/openavc
```

The check fails for a file changed after it was built, and for one built anywhere else. The `.sig` files beside each download are what an installed system checks before it updates; this check is the one to run by hand.

### What is in a release

`openavc-<version>.cdx.json`, in the release's Assets, is its software bill of materials (SBOM), in the CycloneDX format. It lists every Python package a Linux installation of that version installs, with its version and license, and every JavaScript package the Programmer and the Simulator include. It has its own `.sig` and is listed in `SHA256SUMS.txt`, like the other files.


## Rollback

If an update causes problems, you can roll back to the previous version. A system goes back to an earlier version in one of three ways, and each puts back something different:

- **Automatic Rollback**, when the new version cannot start: the version the update came from, with the projects as they were before the update, restored from the backup taken then.
- **Rollback** in the Updates view: the previous version, with the projects as they are. A copy of the running project is kept in the **Backups** list first.
- **An update to an earlier version sent from OpenAVC Cloud**: that version, with the projects as they are and the same copy kept.

All three write the device logins back into the project files (see [Rolling back to a version older than v0.40.0](#rolling-back-to-a-version-older-than-v0400)), and none of them changes the installed drivers and plugins or the system settings. The copy in the Backups list, and the logins written back for an update from OpenAVC Cloud, need a system running a version later than v0.41.0.

### Automatic Rollback

If the new version fails to start, the server's next start rolls the update back. On every install type this needs no one: a failed start shows its reason for about a minute, then the server starts again by itself. Projects in the normal `projects/` folder keep the replaced files in `projects.pre-rollback`. Projects stored elsewhere, including on appliance hardware, restore their backed-up files in place. Existing project-folder links (symbolic links, or junctions on Windows) are preserved. No action needed.

If the projects cannot all be put back, for example because the disk is full, the previous version is not restored, and the start page says why. Once the problem is fixed, for example by freeing up disk space, press **Start again** and the rollback goes ahead. If the backup taken before the update is missing or cannot be read, the previous version is restored with the projects as the new version left them, as a manual rollback does, and the server log says the projects were not put back.

If the system has no earlier version to go back to, nothing is changed: the projects stay as the new version left them, the start page says so, and the next start runs the new version again. On Windows that is when no installer for an earlier version is kept in `update-cache`, or the kept one does not pass its signature check (see Manual Rollback); on Linux, the Raspberry Pi and macOS, when the copy of the previous version kept beside the installation is missing or could not run (see Manual Rollback). To go back, install the earlier version by hand. If, with the projects put back, the earlier version cannot be handed to its installer, the start page says so and the next start tries the rollback again. Both hold for an update to a version later than v0.41.0.

An update counts as good the moment the new version finishes its first start, which is when the Programmer shows its confirmation toast. From then on, restarting or power-cycling the system never undoes it. One part of starting up counts on its own: if the new version starts without its update checks, it could not take the update that fixes it, so that start counts as failed and the update is rolled back the same way. Any other part that fails to start, such as a plugin or a script, is named by the Programmer when it opens and leaves the update in place.

A first start that is cut short counts as failed too, so the next start rolls the update back. Stopping or restarting the OpenAVC service during that start does this on every install type. Restarting the computer or a power cut does it on Windows and macOS. On Linux, the Raspberry Pi and appliance hardware it does not: the new version starts again as if for the first time. A rolled-back update can be installed again from the Updates view. Automatic updates in a maintenance window (see [Cloud-Managed Updates](#cloud-managed-updates)) do not install it again, and install the next newer release as usual. This holds on a system running a version later than v0.42.1.

When an update is rolled back, its entry in Update History changes to **reverted**. The history always describes the version you are actually on. For an update to a version later than v0.41.0, this holds even when the new version stopped too early in its first start to record anything.

### Manual Rollback

From the Updates view, scroll to the **Rollback** section and click **Rollback to vX.Y.Z**. The server restarts on the previous version, with your projects, drivers and configuration as they are.

Before it changes anything, the rollback keeps a copy of the running project in the **Backups** list of the Program view, as "Before rolling back to vX.Y.Z". If the earlier version cannot open the project, it starts on the newest backup it can open and the Dashboard says so. The copy stays in the Backups list, to restore once you update again, and the backup zip taken before the rollback holds it too. This holds on a system running a version later than v0.41.0.

From OpenAVC 0.42.0, **Rollback** only goes back to a version earlier than the one running. After a rollback, or once OpenAVC Cloud has moved the system back to an earlier version, it does not offer the version left behind: to go forward again, update as usual.

On Windows and macOS, you can also go back by running the earlier version's installer by hand, with your projects, drivers and configuration as they are. On macOS, use a `.pkg` of a version later than v0.42.1. An earlier one leaves the newer version in place, although the installer says the installation was successful.

On Linux, the Raspberry Pi and macOS, **Rollback** is offered only when the copy of the previous version kept beside the installation can be put back: on Linux and the Pi it holds its files and its Python environment runs, and on macOS its server program is there. One an operating system upgrade left without a working Python is not offered. This holds on a system running a version later than v0.41.0. On macOS, a copy changed after it was signed, such as one with a file added to the app, is not offered or put back either: macOS would stop it as damaged, with the server down until someone at the Mac answered. This holds on a system running a version later than v0.42.1.

On Windows, rollback runs an installer kept in `C:\ProgramData\OpenAVC\update-cache`. Once an update has started up, that folder holds two installers: the running version's and the version the update came from, which is the one **Rollback** restores. The rest are deleted.

Before a rollback runs the kept installer, its digital signature is checked the same way an update's is. An installer that is not signed, is signed by anyone else, or was changed after it was signed is refused and deleted, nothing is installed, and the Updates view says where to download that version to run it yourself. Installers for releases before v0.5.14 are not signed, so a rollback to one of them is refused. If the signature could not be checked, the installer is kept and you can try the rollback again. This holds on a system running a version later than v0.41.0.

On Linux, the Raspberry Pi and macOS, an update downloads its archive to the `update-cache` folder in the data folder (`/var/lib/openavc/update-cache` on Linux). Rollback there restores a copy of the previous version kept beside the installation, not an archive, so once an update has started up its archive is deleted. An archive for an update that is still waiting to be retried stays.

When the system is running an older version than its last update installed, for example because an older installer was run by hand or a disk image was restored, the Updates view names both versions. Nothing is blocked, and the notice clears after the next update or rollback. This needs the older version to be later than v0.40.0.

### Rolling back a paired system to v0.42.0 or earlier

From v0.42.1, a system paired with OpenAVC Cloud signs each request it sends the cloud for the one action it is for, and from then on a request from it without that signature is refused for as long as the pairing lasts. Rolled back to v0.42.0 or earlier, the system stays connected, but the AI Assistant shows "This system last connected with a newer release of OpenAVC. Update OpenAVC on this system, or pair it again." Update the system, or pair it again, to use the AI Assistant. A problem report sent from it still arrives, without the link to this system.

### Rolling back to a version older than v0.42.0

Sub-pages, Web Page elements and condition values that start with `$` (another key's value, such as `$var.wanted_input`) arrived in v0.42.0. A project that uses them opens on an earlier version with all of them kept, but they do not work there: a sub-page and a Web Page element draw nothing, a **Show Sub-page** step fails, and a condition value that starts with `$` is compared as that text instead of the key's value. They work again after you update. This is shown in the **Rollback** section when the previous version is earlier than v0.42.0.

### Rolling back to a version older than v0.40.0

From v0.40.0, the logins a project uses (device passwords, plugin logins and the Inter-System key) are kept on the system rather than in the project file, which holds "saved on this system" in their place. **Rollback** in the Updates view, and the automatic rollback, write every saved login back into the project files before the older version starts, so its devices still sign in. The stream keys and passwords saved in macro steps and controls go back into their steps the same way. An update to an earlier version sent from OpenAVC Cloud does the same as the system restarts to install it, on a system running a version later than v0.41.0. One that could not be installed then and is tried again at a later start does the same at that start, on a system running a version later than v0.42.1.

Installing an older version by hand over this one, by running an older installer, does not. That version finds "saved on this system" where each password was, and a device with a login cannot sign in until its login is entered again. Roll back from the Updates view instead.

Docker has no Rollback: going back means changing the image tag. Put the logins back into the project first, with OpenAVC stopped, then change the tag:

```bash
docker compose stop
docker compose run --rm openavc --put-back-logins
# change the image tag in docker-compose.yml to the earlier version, then:
docker compose up -d
```

`--put-back-logins` says how many logins it wrote back, counting the stream keys and passwords saved in macro steps and controls. It refuses while OpenAVC is still running, because a running server would move them out again.

### Rolling back to a version older than v0.29.0

v0.29.0 changed how the admin password is stored, from the password itself to a hash of it. Rolling back to v0.28.0 or earlier works normally, but that older version cannot read the new form, so the Programmer sign-in will reject the password. Everything else, including the room panel, is unaffected.

Two ways to get back in, both needing access to the host's files:

1. Restore the previous `system.json` from the backup taken just before the update. It is in the `backups` folder inside the data directory, named `pre-update-v0.28.0-<date>.zip`, with `system.json` at the top of the archive. This brings back the password you were using. Only the account the service runs as can read the backup, so open it with `sudo` on Linux and macOS, or as an administrator on Windows. On Linux and the Raspberry Pi, give the restored file back to that account before you restart: `sudo chown openavc:openavc /var/lib/openavc/system.json`.
2. Or set `auth.programmer_password` to `""` in `system.json` and restart. The system returns to unclaimed and the next visit to the Programmer offers the "create admin password" screen. Projects, devices and settings are untouched.

This applies only when crossing back over v0.29.0. Rollbacks between v0.29.0 and later versions are not affected.

### Rolling back across the API key change

v0.30.0 does the same thing to the API key: it is stored as a hash instead of the key itself. Rolling back to a version before v0.30.0 leaves integrations getting 401 responses, because the older version compares the key literally against a value that is now a hash. The Programmer sign-in and the room panel are unaffected.

The same two routes apply. Restore `system.json` from the pre-update backup, which brings back the key your integrations are already using. Or set `auth.api_key` to a key of your choosing in `system.json`, restart, and update the integrations to match.

## Update Channels

OpenAVC supports two update channels:

- **Stable** (default): only sees final releases like v1.0.0
- **Beta**: also sees pre-releases like v1.0.0-beta.1

The channel is set in system.json under `updates.channel`, or via the environment variable `OPENAVC_UPDATE_CHANNEL`.

## Cloud-Managed Updates

If your system is connected to OpenAVC Cloud, your integrator may manage updates remotely:

- They can see your system's current version in the cloud portal
- They can trigger updates from the portal without needing local access
- They can stage an update without restarting: it appears in the Programmer IDE's Updates view as "staged from the cloud", ready to install whenever it suits the space. **Install** installs the staged version. On a system running a version later than v0.41.0-rc1, the maintenance window installs the newest release it finds instead, and once another update installs, the staged one is dropped
- The portal counts an update as done once the system comes back on the new version. If it restarts on the version it left, or has not come back within half an hour, the portal says so, with the reason from this system's update history
- They can set an update policy for your organization: manual (an update installs when someone starts one), or auto-update during a maintenance window, which installs whether or not anyone is using the space. A system on v0.42.1 or earlier waits until no touch panel or Programmer is connected to it

[Cloud Updates](cloud-updates.md) covers updating systems from the portal.

The cloud sends an update only to a system that can install it by itself. A Docker container or a development checkout is skipped, and the portal says how it updates instead. From OpenAVC 0.41.0, so is a copy started by hand rather than as its service, and a system whose product firmware carries its updates.

A fleet update installs only a newer version. A system already on the version it names, or on a newer one, is skipped when the update is sent, so one updated by hand while the fleet update waited for its turn is left alone. From OpenAVC 0.41.0 the system refuses such an update itself and the portal shows its answer: "Already on vX; a fleet update installs only a newer version". The exception is a rollback the cloud marks as one. An update staged from the cloud stops showing in the Updates view once the system runs that version or a newer one.

If OpenAVC Cloud needs a newer version of OpenAVC than your system runs, the Programmer IDE's Dashboard and Cloud Connection page say "Cloud features need OpenAVC vX or later. Update this system." The system stays connected and keeps every cloud feature it still supports; click the notice to open the Updates view. Releases before OpenAVC 0.41.0 record this only in the system log.

Even with cloud management, you can always check for and install updates locally from the Programmer IDE.

A single system can opt out of the automatic half: turn on **Notify only** in
Settings > Updates and this system will not install an update on its own, even
inside a maintenance window the cloud has scheduled. It still says when one is
available, and anyone with access can still install it -- from here or from the
cloud portal. A cloud-connected system reports the setting, so the portal shows
which rooms are opted out rather than leaving your integrator to wonder why one
stayed behind.

### Panel software on appliance hardware

Appliance hardware runs its own panel software beside OpenAVC, and it updates
separately. The Updates view shows its version under **Panel Software**, the result
of its last update, and any update waiting on the panel.

From OpenAVC 0.43.0, the panel looks for new panel software each time it checks for
updates. When there is some, click **Install**. The panel downloads it, then installs
it once nobody has touched the panel for ten minutes. The screen restarts for a few
seconds. Panel software cannot be rolled back.

To have new panel software installed without clicking **Install**, turn on
**Install panel software automatically** in **Settings > Updates**. It is off until
you turn it on, and **Notify only** overrides it.

A panel shipped before OpenAVC 0.43.0 looks for new panel software only while it is
paired with OpenAVC Cloud.

You can also send panel software from OpenAVC Cloud
([Panel software on appliance hardware](cloud-updates.md#panel-software-on-appliance-hardware)).
It installs once nobody has touched the panel for ten minutes, or when somebody starts
it at the panel, as you chose there.

While the value chosen in **Settings > Panel Display > Stay bright while** is on, an
update that would install by itself waits until it goes off.

## Disabling Automatic Checks

To disable the background update check (the system will never check GitHub on its own, or OpenAVC Cloud for panel software):

Set `updates.check_enabled` to `false` in system.json, or set the environment variable `OPENAVC_UPDATE_CHECK=false`.

You can still check manually from the Programmer IDE at any time.

## See Also

- [Deployment Guide](deployment.md). Production deployment and system configuration
- [Getting Started](getting-started.md). Installation methods
