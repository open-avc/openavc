# Project Backups

OpenAVC Cloud stores copies of each paired system's project. Use them to put a space back the way
it was on an earlier day, or to set up a replacement system after the original fails. This page
covers when a copy is stored, how long copies are kept, downloading and restoring a copy, setting
up a replacement system, what a copy holds, and the project files and logins in a copy.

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
| **Taken to make a template** | Someone made a [template](cloud-templates.md), or a new version of one, from this system. The template keeps its own copy of the files, so it does not change when this copy is deleted. |
| **Taken before a config push** | Before the cloud changed the project: a restore of a copy of the project file alone, a template deploy that brought the project file only, or a project sent under **Advanced**. The copy holds the project that was replaced. A restore of a whole copy, or a template deploy that brought its files, stores no copy here: the system keeps the project it replaced in its own Backups list. |
| **Taken when Logins in Cloud Backups changed** | Someone turned **Logins in Cloud Backups** on or off on the system, or changed its passphrase ([Logins in a copy](#logins-in-a-copy)). |
| **Taken when Project Files in Cloud Backups changed** | Someone turned **Include project files in cloud backups** on or off on the system ([Project files in a copy](#project-files-in-a-copy)). |

**Back up now** stores a copy at once. The system must be online. When the project has not
changed since the newest copy, no new copy is added.

From OpenAVC 0.43.0, a copy holds the whole project ([What a copy holds](#what-a-copy-holds)). The
system sends only the files the cloud does not hold yet, in the background at up to 2 Mbit/s, so
the first copy of a project with large images or audio takes a while and later copies send only
what changed. While it does, the card shows **Backing up: N of M files sent**, and the copy is
listed once every file is in. A copy whose files stop arriving, because the system went offline,
is finished by the next daily check.

When a backup fails, the card says when and why under its heading until a later one works. A
system that is offline is not a failure.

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

**Download** on a row saves that copy, named for the system and the day. A copy that holds the
whole project saves as a `.zip`, such as `Board-Room-2026-12-19.zip`, holding everything an Export
holds; a copy of the project file alone saves as a `.avc` file. The browser shows the download's
progress, so a large copy can be left to finish.

To open a downloaded copy on any OpenAVC system, use **Import** in the Program view of its
Programmer ([Program](programmer-overview.md#program)). A `.zip` copy that includes logins asks for
the backup passphrase as it opens.

**Download all project files**, shown when there are two or more copies, saves every copy's project
file in one `.zip`, each named for the date and time it was taken, in UTC. It holds the project
files alone: download a copy from its own row for its scripts, images and other files.

## Restore a copy

1. On the copy's row, click **Restore**. The system must be online.
2. The confirmation shows the copy's date, the system and what comes back. Click **Send it back**.
3. The card shows **Restore started.** Click **Watch it run** to follow the restore on its own
   page. A copy with large images or audio takes a few minutes to arrive.

A copy that holds the whole project replaces the project the system is running with all of it: the
project file, scripts, images, audio, custom controls and themes. The drivers and plugins it uses
are installed where the system does not have them; one the system has already stays as it is. The
system keeps its saved variable values. A file the copy's row names as left out stays as it is on the
system; a system that does not have it, such as a replacement, does not get it back. A system running a version older than
0.43.0 puts back the project file alone, and the confirmation says so first.

A copy of the project file alone replaces the project file, and the system keeps its other files
as they are.

A copy made on a newer version of OpenAVC than the system runs, such as one restored to a replacement
installed from an older download, can still be restored, but anything newer in it does nothing there.
The confirmation says so and names the version to update the system to first.

Before a restore, the system saves the project it was running in its own Backups list in the
Programmer. To undo a restore, restore that backup there, or restore an earlier copy here. When a
copy of the project file alone is restored, the project it replaced is also stored here, marked
**Taken before a config push**. Your account's people find each restore under **Activity**.

## Set up a replacement system

When a system fails, a new one can take its place in the portal, with the old system's copies,
uptime, alerts and reports.

1. Install OpenAVC on the new system. To bring back the whole project, install 0.43.0 or later.
2. On the old system's page, under **Danger Zone**, click **Unpair System**.
3. The page now shows **Reconnect**. Click **Review Cloud cost**. When reconnecting adds to the
   bill, the added cost is shown first: click **Approve cost and get pairing code**
   ([Billing](cloud-billing.md#approve-the-cost-of-a-new-space)). Copy the token.
4. In the new system's Programmer, click the cloud icon in the left menu to open
   **Cloud Connection**, paste the token into **Pairing Token**, and pair it
   ([Pair the system in the Programmer](cloud-getting-started.md#4-pair-the-system-in-the-programmer)).
5. Once the system is online, find the last copy from the old system by its date and click
   **Restore**. A copy of the new system's own project may already be listed above it.
6. If the copy includes logins, the new system's Programmer opens a **Logins** prompt. Enter the
   backup passphrase and click **Bring them in**. Without it, enter each device's login again on
   its page.
7. A whole copy brings back the drivers and plugins the project uses. After a copy of the project
   file alone, open the new system's Programmer: **Missing drivers** lists the community drivers the
   project uses that are not installed (click its **Install** button), and the project's scripts,
   images, audio, custom controls and custom themes come back from an
   [Export](programmer-overview.md#program) of the old system, if it has one.

## What a copy holds

From OpenAVC 0.43.0, a copy holds the whole project, as an Export does:

- the project file: its devices and connections, pages, macros and triggers, variables, monitors,
  and plugin settings
- its script files, images, audio, custom controls and custom themes
- the files of the drivers and plugins it uses, apart from those built into OpenAVC

On an earlier version, or with project files switched off, a copy is the project file alone.
A script goes as written: a password typed into a script's code goes with it.

A copy does not hold saved variable values, system settings or the cloud pairing, and holds the
device logins only when the system includes them with a passphrase
([Logins in a copy](#logins-in-a-copy)).

Each row says what its copy holds:

| Row | What it means |
|-----|---------------|
| **Whole project**, with its number of files and their size | Every file above. |
| **Project file only: taken from an OpenAVC version that backs up the project file alone** | The system ran a version older than 0.43.0. The card says to update the system to 0.43.0 or later. |
| **Project file only: project files are switched off on this system** | **Include project files in cloud backups** was off ([Project files in a copy](#project-files-in-a-copy)). |
| **Project file only: the project a config push replaced** | The copy taken before a config push, from the project the push replaced. A push changes the project file alone, so the system's other files stayed as they were. |
| **Project file only: the cloud could not hold project files when it was taken** | The cloud's file storage was unavailable. |
| **Project file only** | Taken before copies could hold the whole project. |

Each file is stored once, however many copies hold it. A system's copies hold at most 2 GB of
files between them. When a new copy needs more room, the files that only older copies hold are let
go first, starting with the oldest; those copies keep their project file. When the newest copy is
still over, its project file, scripts, drivers, plugins, custom controls and themes always go in,
then its images and audio, smallest first, while they fit. A row names each file its copy leaves
out, with its size and why: over the 2 GB, let go to make room for a newer copy, or changed on the
system while the copy was taken (the next copy takes it).

Every backup a system makes, and where each is kept, is in
[Logging, Telemetry and Backups](logging-and-backups.md#backups).

## Project files in a copy

From OpenAVC 0.43.0, a system sends its project files to the cloud with each copy, unless someone
turns that off. In the system's Programmer, open **Cloud Connection** and use the **Project Files
in Cloud Backups** card: switch off **Include project files in cloud backups** to keep the files
on site, and its copies hold the project file alone. Copies already stored keep what they hold
until they are deleted. Turning it on or off takes a fresh copy at once. What leaves the site, and
where the cloud keeps it, is in [What data is sent to the cloud](it-network-guide.md#what-data-is-sent-to-the-cloud)
and [Where it runs](cloud-security-and-data.md#where-it-runs).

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
| A client organization's admin | Yes | With **Programming UI** | With **Deploy Templates** |
| A client organization's viewer | Yes | No | No |

A client organization's switches are set on its permissions page
([What a client's people can do](cloud-organizations.md#what-a-clients-people-can-do)).

## More about the cloud

- [Dashboard and Monitoring](cloud-monitoring.md): the Dashboard, the Systems list and a system's
  page
- [Templates](cloud-templates.md): deploying one project to many systems, updating them, and undoing a
  deploy
- [Remote Access](cloud-remote-access.md): opening a system's panel or Programmer from the portal
- [Organizations and Teams](cloud-organizations.md): clients, buildings, people and permissions
- [Billing](cloud-billing.md): what Cloud costs, approving a paid space, support, payment and
  invoices
- [Cloud Security and Data Handling](cloud-security-and-data.md): where the cloud runs, encryption,
  and how long each kind of data is kept
