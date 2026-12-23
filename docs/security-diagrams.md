# Data Flows and Trust Boundaries

**Audience:** security teams evaluating OpenAVC, and the integrators who answer their questions.

**Scope:** Three diagrams: a system with no cloud connection, a system paired with OpenAVC Cloud, and remote access to a system. Under each, a numbered list gives each connection's port, who opens it, and what is sent over it. What each part is trusted with is in the [Security Overview](security-overview.md), and every port is in the [Network & Security Cut Sheet](it-network-guide.md).

---

## Diagram 1: A system with no cloud connection

![Diagram: room panels, the Programmer and integrations on the user network connect to the OpenAVC system's web port. On the AV network, the system controls the AV equipment, accepts the changes devices report, scans only when someone starts a discovery scan, and talks to peer OpenAVC systems when that is turned on. Optional HTTPS connections go out to GitHub, PyPI, cdn.jsdelivr.net and cloud.openavc.com. The numbered list below describes each connection.](images/security-local.svg)

1. **Room panels.** A browser, the OpenAVC Panel app or the screen on the system itself, to the web port: 8080, or 8443 with HTTPS. With **Approved panels only**, the default on a new install, a new tablet or browser is approved once by an administrator. The system's own screen needs no approval; a page from another address, in any browser, is not the system's own screen. An approved panel can send any device command the system knows and run any macro ([Who can access the web interface](it-network-guide.md#who-can-access-the-web-interface)).
2. **The Programmer.** A browser, to the web port, signed in with the admin password. It can change everything, including adding drivers, plugins and scripts, which run on the system.
3. **Integrations.** REST and WebSocket clients such as Node-RED, to the web port, with the API key or the admin password. They can do what the Programmer can.
4. **Device control.** From the system to each device in the project, on that device's own port: TCP, UDP, serial, HTTP and others ([AV device control](it-network-guide.md#av-device-control)). Most AV control protocols carry no credentials. A device that has its own login is sent the login saved for it.
5. **Device reports.** Some devices send their changes to the system: by multicast, by connecting to a port the driver opened, by UDP, or by an HTTP request to the web port. Each is accepted only from the addresses of the devices that use it, and only updates that device's state ([Listening ports](it-network-guide.md#listening-ports-inbound-to-the-openavc-host)).
6. **Discovery scan.** Only when someone starts one, in the Programmer or through the API: ping, a port scan, SNMP, mDNS, SSDP, WS-Discovery, NetBIOS and driver probes. It covers the subnets of the system's own network connections, or of the one adapter chosen under **Reach devices through** ([Device discovery](it-network-guide.md#device-discovery-on-demand-only)).
7. **Peer OpenAVC systems.** Off until a project turns inter-system communication on. Beacons on UDP 19872, and a WebSocket on each system's web port. Each side proves it holds the shared key before either acts on the other ([Inter-System Communication](it-network-guide.md#inter-system-communication-isc)).
8. **mDNS announcement.** UDP 5353, on by default, so the OpenAVC Panel app can find the system. Nothing can be controlled through it.
9. **The internet, optional.** HTTPS on port 443 to the destinations in the diagram. The update check is on by default, and on appliance hardware it also asks `cloud.openavc.com` for new panel software. The rest happen only when someone browses or installs drivers and plugins, installs an update, runs a discovery scan or a device audit, searches IR codes, or sends a report. With outbound HTTPS blocked, everything else still works ([Internet access](it-network-guide.md#internet-access-optional)).

The listeners that are off unless turned on or installed, the port 80 redirect, the media plugins' ports and SSH on the Raspberry Pi image, are in the cut sheet's [Listening ports](it-network-guide.md#listening-ports-inbound-to-the-openavc-host) table.

---

## Diagram 2: A system paired with OpenAVC Cloud

![Diagram: the OpenAVC system on your network opens one encrypted connection to OpenAVC Cloud on port 443, and one more for each Remote Access session. Pairing, reports and a Project Backup's files go to OpenAVC Cloud over HTTPS on the same port. Updates download from GitHub. The cloud sends AI assistant requests to Anthropic only while someone is using the assistant. The numbered list below describes each connection.](images/security-cloud-paired.svg)

Everything in diagram 1 stays as it is. Pairing adds these connections:

1. **The cloud connection.** The system opens it to `cloud.openavc.com` on port 443 (WebSocket over TLS) and holds it open while the system is paired. The two lists in the diagram are sent over it, with the messages that keep the connection running: the sign-in handshake, acknowledgements and pings. Each connection is authenticated with the system's own key, and every message on it is signed ([Authentication](it-network-guide.md#authentication)). What each item holds: [What data is sent to the cloud](it-network-guide.md#what-data-is-sent-to-the-cloud) and [What the cloud can do](it-network-guide.md#what-the-cloud-can-do).
2. **A Remote Access session.** The system opens one more connection to `cloud.openavc.com` on port 443 for each session, and closes it when the session ends. The pages of the system's own web interface go over it, to and from the browser of the person in the session (diagram 3).
3. **Pairing, reports and backup files.** HTTPS to `cloud.openavc.com`. Pairing happens once: the system sends its pairing token and gets its cloud key back. A report is one zip file, sent only when someone presses **Send to OpenAVC**. When the system cannot connect, the browser of the person who pressed it sends the file instead ([Internet access](it-network-guide.md#internet-access-optional)). From OpenAVC 0.43.0, each Project Backup sends the whole project this way, the project file with its scripts, images, audio, custom controls, themes, and the drivers and plugins it uses: the list of them, then each file the cloud does not hold yet, in the background at up to 2 Mbit/s, each request signed with the system's key. **Include project files in cloud backups** on the system's Cloud Connection page leaves all but the project file out ([What data is sent to the cloud](it-network-guide.md#what-data-is-sent-to-the-cloud)). When someone restores such a backup, the system fetches its files back the same way, each request signed.
4. **Updates.** HTTPS from `github.com`, and from `release-assets.githubusercontent.com`, where GitHub's downloads are served: the release file and its signature, for an update started from the cloud as well as one started in the Programmer. Only a release signed by OpenAVC is installed ([Installing an Update](updates.md#installing-an-update)).
5. **The AI assistant.** Only while someone is using the assistant, OpenAVC Cloud sends Anthropic the conversation, an overview of the project, and what is read from the system while answering ([AI Assistant: What Is Sent and Kept](ai-assistant-data.md)).
6. **The portal.** People on your cloud account sign in from a browser anywhere. They see what the system sent, and take the actions in the "Sent to the system" list that their role allows ([How accounts are kept apart](cloud-security-and-data.md#how-accounts-are-kept-apart)).

The system never sends its cloud key, the Programmer password or API key, device logins unless a backup passphrase seals them, or the backup passphrase. A password someone types into the Programmer in a Remote Programming session passes through the cloud's encrypted connection to the system and is not kept.

What the system sends is seen by the people on your cloud account, by role, and by OpenAVC staff in the staff console, where each time they open a customer's data is recorded. Staff reach the system itself only in a support session (diagram 3). Where the data is stored, how it is encrypted and how long each kind is kept: [OpenAVC Cloud Security and Data Handling](cloud-security-and-data.md).

With the cloud-issued certificate turned on (**Settings > Security**), panels and browsers on your network look up the system's name under `i.openavc.net` in public DNS. Only the lookup leaves your network ([Trusted certificates](it-network-guide.md#trusted-certificates-cloud-issued-optional)).

---

## Diagram 3: Remote Access and support sessions

![Diagram: account owners and admins, and a client organization's people when their integrator allows it, open Remote Access sessions through OpenAVC Cloud. OpenAVC support staff reach a system only under a support session an account owner or admin grants. The system opens each session's connection out to port 443. Remote Panel needs no panel approval, Remote Programming needs the system's password except in a support session or with password-free programming, and network settings always need the system's own password. The numbered list below describes each connection.](images/security-remote-access.svg)

Every session is started by a person. Nothing opens one on its own.

1. **A person's Remote Access session.** Opened from the cloud portal, at an address of its own, `https://<session>.t.openavc.net/`, on port 443. Who may open one:
   - an account owner or admin: Remote Panel and Remote Programming
   - a client organization's people: Remote Panel when their integrator allows it, and Remote Programming for their admins when that is also allowed
   - a full-access API key: what the person who made it may open
   - an account viewer: none

   A Remote Panel session can do what a room panel does. It cannot open the Programmer, and any web request that would write is refused. It can read what the panel needs to draw itself, the project included. Whether the person may still use a session is checked again while it runs.
2. **The session's connection.** Opened by the system to `cloud.openavc.com` on port 443 when the session starts, one for each session, and closed when it ends. The session reaches the system's own web port from inside the system. A request through it is still treated as a remote request: it needs the Programmer sign-in, except as the system's box in the diagram shows ([Remote access tunnels](it-network-guide.md#remote-access-tunnels)). A password typed into the Programmer passes through the cloud's encrypted connection to the system and is not kept.
3. **The cloud connection** (diagram 2). The request that starts or ends a session goes over it, and in a support session, so do the network diagnostic and the project file staff read.
4. **OpenAVC support staff.** They sign in to a separate staff console with two-step verification. Only under a live grant, they open Remote Programming on the granted system, run its network diagnostic and read its project file. A support session needs no Programmer password. What staff change, and each time they open the Programmer, run a diagnostic or read the project, is recorded and shown in your portal ([Who at OpenAVC can reach your data](cloud-security-and-data.md#who-at-openavc-can-reach-your-data)).
5. **The grant.** An account owner or admin grants it from the portal, on a support request OpenAVC is part of, for one named system, for one, four or 24 hours. Ending it, which can be done at any time, closes any session open under it, and closing the support request ends it too. A client organization's people cannot grant one.

**Password-free programming** is off unless it is turned on in the cloud portal. On an integrator-managed organization, both the integrator and the organization have to turn it on, and turning either off ends the sessions open under it. In every remote session, password-free or support, changing the system's network settings still needs the system's own password.
