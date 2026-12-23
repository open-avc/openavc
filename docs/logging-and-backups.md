# Logging, Telemetry and Backups

**Audience:** security teams evaluating OpenAVC, and the integrators who answer their questions.

**Scope:** What an OpenAVC system writes to its logs and keeps on disk, what it sends out on its own, and how its backups are made, kept and restored. What each part is trusted with is in the [Security Overview](security-overview.md).

---

## Logs

An OpenAVC system keeps one log file, with a size limit. The service manager also saves the server's console output, which holds only warnings and errors. This describes a version later than v0.42.1; for what differs before it, see [Logs on v0.42.1 and earlier](#logs-on-v0421-and-earlier).

| Install | Log file | Console output |
|---|---|---|
| Windows | `C:\ProgramData\OpenAVC\logs\openavc.log` | `service-stdout.log` and `service-stderr.log` in the same folder |
| Linux, Raspberry Pi | `/var/log/openavc/openavc.log` | The systemd journal: `journalctl -u openavc` |
| macOS | `/Library/Logs/OpenAVC/openavc.log` | `server.out.log` and `server.err.log` in the same folder |
| Docker | `/data/logs/openavc.log`, in the data volume | The container's log: `docker logs <container>` |
| Appliance hardware | Kept on the device | Kept on the device |

**The log file** holds every message at the level set in **Settings > Logging > Log level** (Info by default) and above. At Info that is devices connecting and disconnecting, connection errors and other errors, panel approvals, denials and removals (with who approved), sign-ins throttled after repeated failures (with the address they came from), project saves, updates, driver and plugin installs, and the request log below. It starts a new file at 50 MB and keeps the five before it, then deletes the oldest. Change the size and the count under **Settings > Logging**, where **File logging** also turns the file off; the console output is then the only log kept.

At **Debug**, the log file adds the system's own detail: each value that changes, readings from devices included, each event and macro step, and the lines a script writes with `log.debug`. What a device sends and receives is not written to it at any level ([Device traffic](#device-traffic)).

**Sign-ins and changes in the log file.** The log file also records the following at any level, each line with the address it came from, or OpenAVC Cloud remote access:

- Each sign-in to the Programmer.
- A sign-in with the Programmer password or the API key to the REST API or a WebSocket, when an address starts using it, and again once it has gone unused from that address for 15 minutes.
- A failed sign-in to any of the three: a password or API key that was wrong. More from the same address within a minute are counted and written as one line when the minute ends. A request with no password or key, and a Programmer session that has ended, are not failed sign-ins.
- The Programmer password set at first-run setup, a change of the Programmer password, the API key or **Panel access**, the name of every other setting a Settings save changed, and a server certificate uploaded.

No line holds a username, password or key that someone typed, or a setting's new value.

**The request log** is in the log file at Info and Debug. For each request to the web server it has the address it came from, the page or API address asked for, and the result code. A failed sign-in to the Programmer or the REST API appears there as a `401` result. A value in a web address that unlocks something, a plugin page's token or a panel approval's one-time code, is replaced with `REDACTED`. Two kinds of request are left out: an update a device sends to OpenAVC, which is in that device's traffic, and the checks the system makes of itself every few seconds, when they are answered.

**The console output** holds warnings and errors. How long it is kept depends on the install:

- **Windows:** when the service starts, a file over 50 MB is renamed with its date and a new one begins. The renamed copies are kept until they are deleted.
- **Linux and the Raspberry Pi:** the journal's own size and age limits apply.
- **macOS:** the files are kept until they are deleted.
- **Appliance hardware:** both logs are kept to a fixed size.
- **Docker:** Docker's logging settings for the container apply. The whole log is kept unless a size limit is set, such as `--log-opt max-size=50m --log-opt max-file=5`.

**Logins in logs.** Each login the system holds, four characters or longer, is replaced with `***` wherever it appears in a line OpenAVC writes: device and plugin logins, the inter-system key and the cloud key. A device's username is hidden in that device's own traffic only. The Programmer password and the API key are saved as hashes; one set in the service's environment is replaced with `***` too. In releases after 0.42.1, so is the password in a login typed into a device's address, such as `admin:password@10.0.0.5`. No login travels in a web address apart from the two values replaced with `REDACTED` above, so the request log holds none.

**Not in the log file:** a setting's new value, and what a project save changed (a project save is logged, not its content). The Programmer has one account, so the logs record the address a change came from, not the person who made it.

OpenAVC has no syslog output of its own. To collect its logs centrally, point your log agent at the log file, or on Linux forward the systemd journal.

### Device traffic

Everything each device sends and receives is kept in memory, and is gone when OpenAVC restarts:

- the newest 500 messages for each device, up to 512 KB, shown in the device page's communication monitor;
- the newest 500 log lines across the system, shown in the Programmer's **Log** view, which also downloads them as a file;
- the newest 100 log lines for each device, shown on its page.

Each login the system holds is shown as `***` in this traffic, and a file sent to or brought back from a device is recorded by its name and size only.

Device traffic is written to disk only in the reports below, whatever the **Log level**. On v0.42.1 and earlier, Debug writes it to disk too.

### Logs on v0.42.1 and earlier

- **Log level** sets the console output, which holds every message at that level and the request log. The log file is always at Info and has no request log.
- At **Debug**, the console output includes device traffic, with logins hidden, and the console output is saved to disk. Use Debug only while diagnosing a problem, and set it back to Info afterwards.
- On Windows and macOS, the console output files grow while the service runs, mostly with the request log. They can be deleted while the service is stopped.
- With HTTPS or **Short URLs** on, no request log is written.
- On v0.42.0 and earlier, the log file has no record of sign-ins and changes. The request behind each is in the request log.

### Reports kept on the system

Two reports a person builds by hand are saved on the system, the newest ten of each, in the data folder:

| Report | Folder | Made by |
|---|---|---|
| [Problem report](devices-and-drivers.md#reporting-a-problem) | `problem_reports/` | **Report a problem** on a device's page |
| [Device audit](device-audit.md) | `audit_reports/` | A Device Audit, started in the Programmer |

Each holds one device's settings with its logins hidden, its address, its recent messages and log lines, and its driver file. A report leaves the system only when someone downloads it or presses **Send to OpenAVC**. Setting `OPENAVC_REPORT_URL` to an empty value in the service's environment turns sending off; **Download** still works. On a version later than v0.42.0, only the account the OpenAVC service runs as, and an administrator, can open the saved reports on the host.

---

## What OpenAVC sends on its own

The OpenAVC server sends no usage analytics, crash reports or telemetry. The Programmer and the panel it serves load nothing from other servers; a custom control or a plugin's page loads what its author wrote into it.

On a system that is not paired with OpenAVC Cloud, the one connection OpenAVC makes to the internet without someone asking for it is the update check: 30 seconds after the server starts, then once a day, a request to `api.github.com` for the list of OpenAVC releases. GitHub sees the system's public address and, in the request's `User-Agent`, its OpenAVC version. Turn it off with **Settings > Updates > Check for updates**.

Appliance hardware makes one more from OpenAVC 0.43.0, at the same times and with the same switch: a request to `cloud.openavc.com` for the newest version of its panel software. It carries the key the panel shipped with, which says only that it is an OpenAVC panel. OpenAVC Cloud sees the panel's public address, which stays in its request log for 30 days, and keeps no other record of the request. A panel shipped without a key does not make it.

Everything else goes out only when someone uses the feature: browsing or installing drivers and plugins, installing an update, a discovery scan or device audit refreshing the driver catalog, searching IR codes, and sending a report ([Internet access](it-network-guide.md#internet-access-optional)). On the local network, the system announces itself over mDNS so the OpenAVC Panel app can find it; turn that off with **Settings > Network > Advertise on the network**.

A plugin is code that runs on the server, and can open connections of its own. Its card in **Browse** lists what its author declares it does ([Integrity of downloaded code](it-network-guide.md#integrity-of-downloaded-code)).

### On a system paired with OpenAVC Cloud

| What | When |
|---|---|
| Health readings: CPU, memory, disk, uptime, device counts, error count | Every 30 seconds |
| Changes to device, variable, system, panel and plugin values | As they happen, sent in batches a few seconds apart |
| Alerts | As they are raised and resolved |
| The readings chosen for watching in the project | On connecting, and each time the project changes |
| A copy of the project file | Once a day; before each change pushed from the portal; and when someone backs it up, makes a template, uses the AI assistant or opens a support session |
| The project's other files: scripts, images, audio, custom controls, themes, and the drivers and plugins it uses | From OpenAVC 0.43.0, with each Project Backup: only the files the cloud does not hold yet, in the background at up to 2 Mbit/s. **Include project files in cloud backups** on the Cloud Connection page leaves them out |
| Recent log lines | Only while someone uses the AI assistant, when it needs them |

On OpenAVC 0.41.0 and later, the logins the system holds are not in any of it, unless a backup passphrase seals them into the daily copy. A script goes as written, so a password typed into a script's code goes with the backup's files. What each item holds is in [What data is sent to the cloud](it-network-guide.md#what-data-is-sent-to-the-cloud), every connection is drawn in [Data Flows and Trust Boundaries](security-diagrams.md#diagram-2-a-system-paired-with-openavc-cloud), and how long the cloud keeps each kind of data is in [How long data is kept](cloud-security-and-data.md#how-long-data-is-kept).

---

## Backups

All of these are kept on the system's own disk, except a cloud Project Backup. For a copy somewhere else, use **Export**, pair the system with OpenAVC Cloud (from OpenAVC 0.43.0 its copies hold the whole project, as an Export does; before that, the project file only), or copy the backup folders with your own backup tool.

| Backup | Where | When it is taken | How many are kept |
|---|---|---|---|
| Project backup | `backups/` beside the project file | Every 30 minutes if the project has changed since the last one; before another project replaces it, an AI assistant change or its **Undo**, a configuration push or a Project Backup restored from the cloud, or a rollback; and on **Create Backup** | The newest 15 automatic ones, and apart from them the newest 15 made with **Create Backup** or before another project replaced it |
| Copies for the AI Assistant's **Undo** | `backups/ai_undo/` beside the project file | Before each message to the AI Assistant | The newest 20. They are not in the **Backups** list |
| Before an update or rollback | `backups/` in the data folder, as `pre-update-v<version>-<date>.zip` or `pre-rollback-v<version>-<date>.zip` | Before every update and every rollback | The newest five of each kind |
| Export | Downloaded by the person who presses **Export** in the Program view | On request | Not kept on the system |
| Cloud Project Backup | OpenAVC Cloud, on a paired system | Once a day if the project has changed; before the cloud changes the project; and on **Back up now** | Up to 30 for each system, each older copy for 90 days ([Project Backups](cloud-backups.md#how-long-copies-are-kept)) |

What each holds, item by item, is in [What each backup holds](updates.md#what-each-backup-holds). In short: a project backup holds the project with its scripts, images, custom controls, themes and saved variable values, and its device logins sealed with this system's own key, so they open only on this system. A backup taken before an update or rollback holds the system's login file instead, and also `system.json`, the approved panels, the cloud pairing, and the installed drivers and plugins. No backup holds the key that seals the device logins, the HTTPS certificate or plugin data.

On Linux, the Raspberry Pi, macOS and Docker, each backup is readable only by the account the OpenAVC service runs as. On Windows the data folder is limited to the service and administrators.

### Restoring

- **A project backup:** in the Program view, **Backups**, press **Restore** beside it. The running project is backed up first, as "Before restore" ([Backups](programmer-overview.md#backups)).
- **After a failed update:** when the new version cannot start, the version before it is put back with the projects as they were, from the backup taken before the update ([Rollback](updates.md#rollback)).
- **From an update's backup, without rolling back:** copy the zip off the system and import it with **Import to Library** in the Program view ([What each backup holds](updates.md#what-each-backup-holds)).
- **Onto a replacement system:** import an export, or restore a cloud Project Backup ([Set up a replacement system](cloud-backups.md#set-up-a-replacement-system)). From OpenAVC 0.43.0, restoring a cloud Project Backup that holds the whole project puts back all of it, and installs the drivers and plugins it uses that the system does not have; a copy of the project file alone puts back the project file, and the scripts, assets, custom controls and custom themes come from an export. The device logins come back when they were included with a passphrase and the same passphrase is entered; otherwise each device's login is entered again on its page ([Program](programmer-overview.md#program)).
- **After a power cut during a save:** OpenAVC starts on the most recent backup of the project that opens, and the Dashboard shows which one ([Backups](programmer-overview.md#backups)).
