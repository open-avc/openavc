# Security Overview

**Audience:** security teams evaluating OpenAVC, and the integrators who answer their questions.

**Scope:** What OpenAVC is made of, what each part is trusted with, and what runs code on the server. Each section links to the document that covers it in full.

| Document | What it covers |
|---|---|
| [Data Flows and Trust Boundaries](security-diagrams.md) | Diagrams of a system with no cloud connection, a system paired with OpenAVC Cloud, and remote access |
| [Network & Security Cut Sheet](it-network-guide.md) | Ports and traffic, sign-in, what is stored on the host, the cloud connection |
| [Hardened Deployment Profile](hardened-deployment.md) | The settings, firewall rules and checklist for a managed network |
| [OpenAVC Cloud Security and Data Handling](cloud-security-and-data.md) | Hosting, account separation, encryption, staff access, how long data is kept |
| [AI Assistant: What Is Sent and Kept](ai-assistant-data.md) | What is sent to the AI provider, and what OpenAVC stores |
| [Logging, Telemetry and Backups](logging-and-backups.md) | What is logged and where, that no telemetry is sent, and how backups are made, kept and restored |
| [System Updates](updates.md#checking-a-download) | How an update is checked before it is installed, and how to check a download yourself |
| [Security policy](https://github.com/open-avc/openavc/security/policy) | How to report a vulnerability, response times, supported versions, how a fix is announced, and what counts as a security incident and who is told |

---

## The parts and what each is trusted with

| Part | Where it runs | How it is let in | What it can do |
|---|---|---|---|
| OpenAVC server | The host: a PC, server, VM, Docker container or Raspberry Pi | Not applicable | Holds the project, the saved device logins (encrypted) and the system settings. Connects out to the AV equipment. |
| Programmer | A browser | The admin password, exchanged for a session token | Everything, including adding drivers, plugins and scripts |
| Integrations | Any computer that can reach the host | The admin password or the API key | The same as the Programmer |
| Room panel | A browser, the OpenAVC Panel app, or the host's own screen | Approved once by an administrator. The host's own screen and Remote Panel through OpenAVC Cloud need no approval. A page from another address gets in only with the admin password or API key, whatever browser shows it ([Who can access the web interface](it-network-guide.md#who-can-access-the-web-interface)). | Send any device command the system knows, run any macro, and set variables and plugin values |
| Peer OpenAVC systems | Other OpenAVC hosts | The shared inter-system key ([Inter-System Communication](it-network-guide.md#inter-system-communication-isc)) | Share the state the project chooses to share, send events, and run the device commands on this system's allow list (none until you add them) |
| AV equipment | The AV network | Not let in: OpenAVC connects to it. A device that reports its changes back is accepted only from the addresses its driver registered. | Update its own state |
| OpenAVC Cloud | `cloud.openavc.com`, only on a paired system | The system's own key, on a connection the system opens | What an administrator can do in the Programmer ([What the cloud can do](it-network-guide.md#what-the-cloud-can-do)) |

Where each credential and secret is stored, and in what form, is in [What is stored locally](it-network-guide.md#what-is-stored-locally).

---

## What runs code on the server

| What | Where it runs | Who can add or change it |
|---|---|---|
| Python drivers (`.py`) | Inside the server process, with the server's account | An administrator: from the driver catalog, an upload, the Code view, or a project package that includes it |
| Plugins | Inside the server process, with the server's account. A plugin can also install the Python packages and system libraries it lists. | An administrator: from the two OpenAVC catalogs, or a project package that includes it |
| Scripts | Inside the server process, with the server's account | An administrator: in the Programmer, or a project package that includes them |
| YAML drivers (`.avcdriver`) | Not code: a description of a device's commands and replies | An administrator |
| Macros and triggers | Not code: a fixed set of steps, such as sending a command or setting a variable | An administrator |
| Custom controls | In the panel's browser, in a sandboxed frame, reaching only the devices, variables, macros and page changes granted to that element. A connection it opens to the system itself is refused ([What it is allowed to reach](custom-controls.md#what-it-is-allowed-to-reach)). | An administrator |

On a paired system, the same changes can come through OpenAVC Cloud: the AI assistant writes scripts and drivers and installs drivers and plugins, a configuration push replaces the project file, and remote access opens the Programmer itself.

A plugin's card in Browse lists what its author declares it does. That list is not enforced: a plugin runs with the same access as the server itself ([Integrity of downloaded code](it-network-guide.md#integrity-of-downloaded-code)).

The account the server runs as:

| Install | Account |
|---|---|
| Linux, Raspberry Pi | `openavc`, an unprivileged account |
| Docker | An unprivileged user inside the container |
| Windows | Local System |
| macOS | root |

---

## Limits to plan around

- **An approved panel can send any device command and run any macro**, not only the ones on its pages. Approve only the tablets and browsers that belong in the space, and keep the web port reachable only from the networks they are on ([Restrict the web ports](hardened-deployment.md#restrict-the-web-ports-to-the-av-network)).
- **AV equipment does not authenticate.** Device control and the changes devices report back carry no credentials. Keep the equipment and the OpenAVC host on an AV network you trust.
- **The shared inter-system key is the only check between peer systems.** Set a distinct, strong key, and keep peers on a network you trust.
- **Catalog checksums cover the download, not who wrote it**, and a driver or plugin in a project package is not checked against a catalog at all. Read a driver or plugin before installing it, as you would any software.
- **On Windows and macOS, a plugin, Python driver or script has administrator rights on the host.** Install only code you trust, and give the Programmer password only to people you would trust with the host.
- **With HTTPS on, the OpenAVC Panel app pins the certificate it is shown when it is paired** (for OpenAVC's own certificate, the certificate authority that signs it). A server presenting a different one is refused until the panel is paired again. Pair it on a network you trust.
- **HTTPS is off by default.** Turn it on in Settings > Security where panel or Programmer traffic crosses a network you do not control ([TLS/HTTPS](it-network-guide.md#tlshttps)).
- **An instance opened to anonymous access gives full control to everyone who can reach it** ([Opening an instance](it-network-guide.md#web-interface-and-api)).
- **A paired system can be managed from OpenAVC Cloud as fully as from the Programmer.** Leave it unpaired if your policy does not allow that.

---

## Updates and releases

- Releases are signed. On a Linux install, the Raspberry Pi and macOS, an update is installed only when its signature matches the key shipped with the system (v0.32.1 and later). On Windows, the installer must carry OpenAVC LLC's code signature (v0.39.0 and later). A Docker system is updated by pulling the new image ([Installing an Update](updates.md#installing-an-update)).
- From v0.42.0, every release file has a build provenance record from GitHub, and each release includes a software bill of materials ([Checking a Download](updates.md#checking-a-download)).
- Report a vulnerability privately through GitHub, as the [security policy](https://github.com/open-avc/openavc/security/policy) describes.
