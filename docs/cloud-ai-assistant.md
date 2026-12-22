# AI Assistant

The AI Assistant builds and troubleshoots a space from a description. It is in the Programmer of a
system connected to OpenAVC Cloud, and it works on that system: it reads the project, adds devices,
writes macros, builds panel pages and sends commands to the equipment. This page covers opening it,
what to ask, what it can change, and undoing a change.

## Open it

In the Programmer, click **AI Assistant** in the sidebar. The Programmer can be open on site or
through [Remote Access](cloud-remote-access.md). Anyone who can open a system's Programmer can use
its assistant.

![The AI Assistant before a first message: the conversation list on the left, suggested requests in the middle, and the message box at the bottom](images/cloud-ai-assistant.png)

When the assistant cannot be used, the page says why in place of the message box:

| What it says | What to do |
|--------------|------------|
| "AI features require a cloud connection." | Pair the system ([Getting Started with OpenAVC Cloud](cloud-getting-started.md)). |
| "This system is paired but not connected to OpenAVC Cloud right now." | See [A system shows offline](cloud-troubleshooting.md#a-system-shows-offline). |
| "Update to v… to use the assistant." | Install that release. The assistant works on the newest OpenAVC release only ([System Updates](updates.md#from-the-ai-assistant)). |
| The free account's allowance is used | Add a paid space ([Billing](cloud-billing.md)), or contact OpenAVC. |
| "The AI assistant is not available right now." | Try again later. Everything else in the Programmer works without it. |

## Ask for something

Type what you want and press Enter. Shift+Enter starts a new line. Before the first message, the
page suggests requests that suit the project, such as **Scan my network** when it has no devices.

Some requests to start from:

- "Scan the network and add the devices you recognize."
- "Create a System On macro: projector on, wait until it is warm, select HDMI 1, set the volume to 40."
- "Build a page with source buttons, volume and a mute button that shows when it is muted."
- "Turn everything off at 10 PM on weekdays."
- "The projector shows offline. Find out why."
- "The mute button does nothing. Check the button, the macro and the script behind it."
- "Explain what happens when someone presses System Off."

Each thing it reads or does appears in the reply as a line with the action's name and a check mark,
or a cross if it failed. Click a line to see what was sent. The line above the message box shows
what is running now.

For better results:

- **Give the make and model** of the equipment, its address, and which input or output is which.
- **Describe what people in the space do**, not only the controls to draw.
- **Enter device logins first**, so it can test what it builds.
- **Ask for a plan** before a large change: "Tell me what you would change. Don't change anything yet."

## What it can do

| Area | What the assistant can do |
|------|---------------------------|
| Devices | Scan the network, add, edit and remove devices and device groups, change device settings, send commands, test a connection |
| Drivers | Find and install drivers from the community library, and write or edit YAML drivers |
| Macros and triggers | Create, edit, run and stop macros, and set up and test their triggers and schedules |
| Touch panels | Create and edit pages and controls, apply a theme, write a custom control or stylesheet, press a control to test it |
| Variables and scripts | Create and edit variables and Python scripts, and read a script's errors |
| Plugins | Install, update, set up, switch on or off, and uninstall plugins |
| Troubleshooting | Read device states, recent changes and the log |

It cannot:

- **Read or enter a login.** Enter device passwords on the device's page and plugin passwords in the
  plugin's settings. Don't type one into the chat: the conversation is kept as typed.
- **Edit a Python driver.** It can read what the driver offers. Edit the code in the **Code** view.
- **Upload an image or sound.** Add the file in the Programmer first, then ask the assistant to use
  it.
- **Change the system itself**, such as its network and security settings, OpenAVC updates, or which
  panels are approved.

## It works on the live system

The assistant makes changes as it goes, with no confirmation step. A change is in the project as
soon as its line shows a check mark, and connected panels show it. A command it sends, a macro it
runs or a control it presses reaches the equipment. Its reply explains what it did.

When a space is in use, wait, or [simulate the devices](simulator.md) first so commands go to the
simulator.

## Undo a change

| To go back to | Use | What it puts back |
|---------------|-----|-------------------|
| Before one reply | **Undo** under that reply | The project: devices, macros, pages, variables, plugin settings, script code and custom controls, and any image or sound it deleted. Later replies are removed from the chat too. |
| Before this chat's changes | **Revert all** at the top | The same, back to the oldest reply that still has **Undo** |
| Before the assistant started | The **Before AI changes** backup, in **Backups** at the bottom of the **Program** view | The project and its files, and the saved variable values |

**Undo** and **Revert all**:

- Do not reverse what was sent to equipment. A projector it turned on stays on.
- Do not change the value a variable has now.
- Do not remove a driver or plugin it installed.
- Also remove any change someone else saved after that message, except an image, sound or theme they
  added or changed. The project as it was is kept in **Backups** as **Before undoing AI changes**.
- Cover the last 10 replies, until you open another conversation, start a new one or reload the page.
- Are not offered while a reply is running. Stop it first, or wait for it to finish.

Before OpenAVC 0.43.0, **Undo** and **Revert all** do not restore the code of a script or a custom
control the assistant edited or deleted. Restore the **Before AI changes** backup for those.

A **Before AI changes** backup is taken before the assistant's first change, and again when it makes
a change after five minutes without one. Restoring a backup replaces the whole project, so changes
made since then by anyone are removed. The current project is backed up first.

## Stop a reply

Click the square button beside the message box. An action that is already running finishes, no
more are started, and what it had already changed stays. Click **Undo** under the reply to put it back.
Before OpenAVC 0.43.0, a reply stopped while its text was arriving could go on in the background and
make more changes. Wait a minute, then check the project.

A reply can also end early when the connection drops. From OpenAVC 0.43.0, the reply stays in the
chat with the reason, and **Undo** if it changed something. On an earlier release the message is
marked **Not sent** even if the assistant had started. Check the project before you click **Retry**,
and restore the **Before AI changes** backup if you want its changes gone.

A very large request can reach the assistant's limit for one reply. It says what is left, and
**Continue where you left off** appears above the message box.

## Conversations

**New Chat** starts a new conversation. Start one for each job: the assistant looks at the project
again each time, so nothing is lost. The list on the left holds the system's 50 most recent
conversations. Everyone who opens this system's Programmer sees the same list. Click one to
continue it, or its trash icon to delete it.

## Usage and data

- [How AI Usage Works](how-ai-usage-works.md): what is included on free and paid accounts
- [AI Assistant: What Is Sent and Kept](ai-assistant-data.md): what goes to the AI provider, what
  OpenAVC keeps, and for how long
