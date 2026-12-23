# Templates

A template is a finished project saved in OpenAVC Cloud, ready to deploy to other systems. Build one
space, make a template from it, and deploy it to every space that has the same equipment, each with
its own addresses and name. When the design changes, add a new version and update them all. This
page covers making a template, its variables, deploying it, updating the systems that run it, and
undoing a deploy.

Open **Templates** in the portal's menu.

## Make a template

1. Click **Create Template** and enter a **Name**.
2. Under **Source**, choose **From a running system** and pick the system. It must be online.
3. Click **Next: Configure Variables**. The cloud backs up the system, then lists the values that
   may belong to that system alone, such as each device's IP address.
4. Leave a value checked to fill it in separately for each system you deploy to
   ([Variables](#variables)). Click **Accept**.
5. Check the variables, wait until the system's files have reached the cloud, and click
   **Create Template**.

The backup is also listed under the system's **Project Backups**, marked **Taken to make a
template**. Cancel before the last step and no template is made.

From OpenAVC 0.43.0, a template made from a running system holds the whole project: the project file,
scripts, images, audio, custom controls and themes, and the files of its drivers and plugins. On an
earlier version, or with **Include project files in cloud backups** switched off on the system, the
template holds the project file alone. Each version's row on the template's page shows which it holds.

A template never holds a login. It holds which devices need one, and you can enter them when you
deploy ([Logins](#logins)).

**From JSON** makes a template from the text of a project file (`.avc`) instead. It holds the project
file alone.

## Variables

A variable is a value that differs from system to system. Each has a **Default**, which is the value
in the template's project. When you deploy, everything in the project that is exactly the default is
replaced with the value you enter for that system.

For example, `projector1_ip` has the default `192.168.10.100`. Deploy the template with
`192.168.20.100` for the Huddle Room, and its projector is set up at that address.

To change a template's variables, open the template, click the **Variables** tab, then
**Edit Variables**. To add one, click **+ Add Variable** and enter as its **Default Value** the text
that is in the project now.

Under each variable is where it is used, such as "Used in: Main Projector, host". A variable that
says **Not used** is still asked for when you deploy, and what you enter changes nothing. The line
says why, such as a default that is not exactly what the project has.

- **The default has to match the whole value**, capital letters included. A default of `Board Room`
  replaces a project name of "Board Room" and leaves a label of "Welcome to the Board Room" as it is.
- **Every match is replaced.** Don't use a short word such as `off` as a default: other parts of the
  project use it too. The **Used in** line shows them.
- **Only text is replaced.** A number, such as a TCP port, stays as the template has it, and so does
  the code of a script.
- **Different on every system** leaves the field empty when you deploy, so one system's address is
  not sent to another. Turn it off for a value most systems share, and the default is filled in for
  you to change.

Add a variable for the project's name. A full deploy replaces the name too, so without one every
system ends up with the name of the system the template came from.

## Deploy a template

Open the template and click **Deploy to Systems**, or tick systems on **Systems** and click
**Deploy Template**.

![The Deploy Template dialog with two systems: each has its own projector, DSP, camera and lift addresses and room name, then the projector's password, and the Full configuration and Update template content only options](images/cloud-template-deploy.png)

1. **Which systems?** Choose **All systems**, **By organization** or **Manual selection**.
2. **Fill in variables.** Enter each system's values. A field marked * is required. A system that has
   had this template before shows the values it was given last time.
3. **Logins.** Shown when the template has devices with a login ([Logins](#logins)).
4. **Options.** Choose what to replace:

   - **Full configuration** replaces the system's whole project with the template. Use it for a new
     system.
   - **Update template content only** replaces the macros, scripts, panel pages, variables, monitors
     and panel display settings. The system's own devices, with their addresses and logins, its
     plugins and its project name stay. A device it does not have is not added, and the results list
     it.

5. Click **Deploy**. The space changes over to the new project when it arrives, so deploy when the
   space is not in use.

Before the change, each system saves the project it was running in its own **Backups** list. It keeps
its saved variable values, and its own logins.

A system on OpenAVC 0.43.0 or later takes the template's files too. A full deploy also installs the
drivers and plugins it does not have. An earlier system takes the project file only, and is listed
in the dialog: update it first ([Cloud Updates](cloud-updates.md)), or add the drivers,
images and other files in its Programmer afterwards.

Update a system first, too, when it runs an older version than the system the template came from:
anything in the template that is newer than its version does nothing there. The dialog names those
systems and the version they need. You can still deploy to them.

### Many systems at once

Click **Import from CSV** to paste the values from a spreadsheet, one row for each system:

```
system_name,projector1_ip,room_name
Huddle Room,192.168.20.100,Huddle Room
Training Room,192.168.30.100,Training Room
```

The dialog lists the columns this template takes. Use `system_id` in place of `system_name` when two
systems have the same name. A paste holds up to 500 rows.

**Phased rollout** deploys to about a tenth of the systems first, at least one, then pauses. Check
those spaces, then open the deploy under **Activity** and click **Continue to Phase 2**, or
**Cancel Operation** to leave the rest as they are.

**Schedule for later** starts the deploy at a time you pick. A system that is offline at that time is
skipped.

### Logins

Enter a login once under **Every system**, or check **Different on some systems** to enter one for
each. It is saved on every system that does not have that login yet. A system that already has one
keeps its own. A login you leave empty shows **Needs login** on the system until it is entered in its
Programmer.

Logins are sent to the systems and are not kept in the cloud, so they go only with a deploy that
starts now and is not phased. A system needs OpenAVC 0.42.1 or later to take them.

## See how a deploy went

Open **Activity** and click the **Deploy Configuration** entry. Each system has its own row:

| Status | What it means |
|--------|---------------|
| **succeeded** | The system is running the project. The row lists what was installed, any device that was not added, and any login still needed. |
| **skipped**, "System not connected" | The system was offline and nothing changed. Deploy to it again when it is online. |
| **failed** | The row shows why. |

The template's **Deployments** tab lists the systems that run it, the version each has, and whether
that is the newest. A change made on a system afterwards, in its Programmer, is not shown there.

## Update the systems that run a template

1. Make the change on one system and test it there.
2. Open the template and click **New Version**. Pick that system, click **Back up this system**,
   enter what changed, and click **Create Version**. The template's variables apply to the new
   version by their defaults, so take it from the system the template was made from.
3. Click **Update to v2**, which shows how many systems are on an older version. The dialog lists
   what changed and the systems, and names any whose OpenAVC version is older than the template needs.
4. Choose **Update template content only**, or **Full configuration** when the devices or plugins
   changed too. Click **Update**.

Each system's variables are filled in with the values it was given last time. A variable added since
then gets its default, so when a new device needs an address of its own, use **Deploy to Systems**
instead and enter it. An update does not send logins.

The newest 20 versions are kept, and any older one a system still runs.

## Undo a deploy

Open the deploy under **Activity** and click **Rollback**. Each system it changed goes back to the
project it was running before. Systems must be online.

- A system that took the template's files restores the backup it saved just before the deploy, so any
  change made on it since is lost. **Rollback** works for as long as the system has that backup.
- Drivers and plugins the deploy installed stay installed.

An entry stays under **Activity** for 90 days. After that, restore a copy from the system's
[Project Backups](cloud-backups.md) or from **Backups** in its Programmer.

Deleting a template does not change the systems that run it.

## Who can use them

| Who | Sees templates | Creates, edits, deploys and deletes |
|-----|----------------|-------------------------------------|
| An owner or admin on your account | Yes | Yes |
| A viewer on your account | Yes | No |
| A client organization's people | No | No |

## More about the cloud

- [Project Backups](cloud-backups.md): the copies of each project, restoring one, and setting up a
  replacement system
- [Dashboard and Monitoring](cloud-monitoring.md): the Dashboard, the Systems list and a system's
  page
- [Organizations and Teams](cloud-organizations.md): clients, buildings, people and permissions
- [Cloud Updates](cloud-updates.md): updating the systems themselves
- [Cloud Security and Data Handling](cloud-security-and-data.md): where the cloud runs, encryption,
  and how long each kind of data is kept
