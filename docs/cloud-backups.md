# Project Backups

OpenAVC Cloud stores copies of each paired system's project. Use them to put a space back the way
it was on an earlier day, or to set up a replacement system after the original fails. This page
covers when a copy is stored, how long copies are kept, downloading and restoring a copy, setting
up a replacement system, and what a copy holds.

The copies are on the system's page in the portal: open **Systems**, click the system, and scroll
to **Project Backups**.

![The Project Backups card with six copies: one taken when Logins in Cloud Backups changed, two taken before a config push, two taken by hand and a daily copy, each with Download and Restore](images/cloud-backups.png)

## When a copy is stored

Once a day the cloud checks each connected system and stores a copy when the project has changed
since the newest copy. When it has not changed, no copy is added, and the newest copy's row shows
the day it was last seen on the system. A system that is offline when the check runs gets no new
copy until it is online for a later check. Its copies stay as they are.

Each row shows why its copy was stored:

| Row | When it was stored |
|-----|--------------------|
| **Daily copy** | The daily check found a changed project. |
| **Taken by hand** | Someone clicked **Back up now**. |
| **Taken before a config push** | Before the cloud changed the project: a restore, a template deploy, or a project sent under **Advanced**. The copy holds the project that was replaced. |
| **Taken when Logins in Cloud Backups changed** | Someone turned **Logins in Cloud Backups** on or off on the system, or changed its passphrase ([Logins in a copy](#logins-in-a-copy)). |

**Back up now** stores a copy at once. The system must be online. When the project has not
changed since the newest copy, no new copy is added.

## How long copies are kept

- The newest copy is kept for as long as the system is paired.
- An older copy is deleted 90 days after a newer one replaced it.
- At most 30 copies are kept for each system. When a new copy would be the 31st, the copy seen
  on the system longest ago is deleted.

Each row ends with the day its copy is deleted, or "kept while this system is paired".

When a system is unpaired, its copies stay with it, and the card gives the day a year after the
unpairing when the system is deleted with them. Reconnect the system before then to keep them
([Set up a replacement system](#set-up-a-replacement-system)), or download the copies you want.
How long the cloud holds each kind of data is in
[How long data is kept](cloud-security-and-data.md#how-long-data-is-kept).

## Download a copy

**Download** on a row saves that copy as a `.avc` file named for the system and the day, such as
`Board-Room-2026-12-19.avc`. **Download all**, shown when there are two or more copies, saves
every copy in one `.zip`, each file named for the date and time it was taken, in UTC.

To open a downloaded copy on any OpenAVC system, use **Import** in the Program view of its
Programmer ([Program](programmer-overview.md#program)).

## Restore a copy

1. On the copy's row, click **Restore**. The system must be online.
2. The confirmation shows the copy's date and the system. Click **Send it back**.
3. The card shows **Restore started.** Click **Watch it run** to follow the restore on its own
   page.

The copy replaces the project the system is running. Before it does, the system saves its running
project in its own Backups list in the Programmer, and the cloud stores it as a copy marked
**Taken before a config push**, so a restore can be undone by restoring that copy. Your account's
people also find each restore under **Activity**.

## Set up a replacement system

When a system fails, a new one can take its place in the portal, with the old system's copies,
uptime, alerts and reports.

1. Install OpenAVC on the new system.
2. On the old system's page, under **Danger Zone**, click **Unpair System**.
3. The page now shows **Reconnect**. Click **Review Cloud cost**. When reconnecting adds to the
   bill, the added cost is shown first: click **Approve cost and get pairing code**
   ([Billing](cloud-billing.md#approve-the-cost-of-a-new-space)). Copy the token.
4. In the new system's Programmer, click the cloud icon in the left menu to open
   **Cloud Connection**, paste the token into **Pairing Token**, and pair it
   ([Pair the system in the Programmer](cloud-getting-started.md#4-pair-the-system-in-the-programmer)).
5. Once the system is online, find the last copy from the old system by its date and click
   **Restore**. A copy of the new system's own project may already be listed above it.
6. In the new system's Programmer:
   - If the copy includes logins, a **Logins** prompt opens. Enter the backup passphrase and click
     **Bring them in**. Without it, enter each device's login again on its page.
   - **Missing drivers** lists the community drivers the project uses that are not installed.
     Click its **Install** button.
7. Put back the project's scripts, images, audio, custom controls and custom themes from an
   [Export](programmer-overview.md#program) of the old system, if it has any. A cloud copy does
   not hold them.

## What a copy holds

A copy is the system's project file: its devices and connections, pages, macros and triggers,
variables, monitors, and plugin settings.

A copy does not hold:

- the project's script files, images, audio, custom controls or custom themes
- the community drivers and plugins the project uses (after a restore, the Programmer's
  **Missing drivers** prompt installs them)
- saved variable values, system settings, or the cloud pairing
- the device logins, unless the system includes them with a passphrase

For a copy of the whole project, use **Export** in the Program view of the Programmer. Every
backup a system makes, and where each is kept, is in
[Logging, Telemetry and Backups](logging-and-backups.md#backups).

## Logins in a copy

From OpenAVC 0.42.0, a system can include its device logins in its copies, sealed with a
passphrase set on the system. In the system's Programmer, open **Cloud Connection** and use the
**Logins in Cloud Backups** card ([Program](programmer-overview.md#program) has the steps). Each copy
taken after that is marked **logins included**. OpenAVC Cloud cannot open them.

When the project holds logins and its copies leave them out, the card shows "These copies leave
out the system's logins, so a system restored from one waits for each login to be entered
again." Someone who can open the system's Programmer from the portal also sees **Remote
Programming** there, to turn the setting on.

When a copy with logins is restored onto a system that does not have them, the system's
Programmer prompts for the passphrase. On a system running a version older than 0.42.0, the logins cannot be
opened: update OpenAVC on that system first, or enter the logins on it after the restore.

## Who can use them

| Who | Sees the copies | Back up now and Download | Restore |
|-----|-----------------|--------------------------|---------|
| An owner or admin on your account | Yes | Yes | Yes |
| A viewer on your account | Yes | No | No |
| A client organization's people | Yes | With **Programming UI** | With **Deploy Templates** |

A client organization's switches are set on its permissions page
([What a client's people can do](cloud-organizations.md#what-a-clients-people-can-do)).

## More about the cloud

- [Dashboard and Monitoring](cloud-monitoring.md): the Dashboard, the Systems list and a system's
  page
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Organizations and Teams](cloud-organizations.md): clients, buildings, people and permissions
- [Billing](cloud-billing.md): what Cloud costs, approving a paid space, support, payment and
  invoices
- [Cloud Security and Data Handling](cloud-security-and-data.md): where the cloud runs, encryption,
  and how long each kind of data is kept
