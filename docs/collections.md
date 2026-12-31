# Collections

A collection is a set of controls you save once and add to any project, with the macros, scripts, variables and images they use. It can also be a whole page, a macro or a script on its own.

Collections are on the **Collections** tab of the UI Builder's left panel. They are kept on the system, not in the project, so every project opened on that system can use them.

## Save a Collection

| To save | Do this |
|---|---|
| Controls | Select them on the page, right-click and choose **Save as Collection**, or press **Save selection** on the Collections tab |
| A whole page | Right-click its page tab and choose **Save as collection**, or press **Save this page** with nothing selected |
| A macro | Open it in **Macros** and press **Save as Collection** |
| A script | Open it in the **Code** view, save it, and press **Save as Collection** |

Give it a name and press **Save**. Everything the controls use is found and saved with them: a macro a button runs, a script function it calls, a variable a label shows, an image. Selecting a container saves what is inside it.

Before you save, the window shows:

- **Save these too?** Things that belong with the collection but that nothing in it needs, such as the page a button goes to. Tick the ones to include.
- **Not saved with it.** What has to stay behind and why, such as a plugin's own control, a value from a plugin or another system, or a look that comes from the project's stylesheet. Click a control's name to go to it.
- **Check after adding it.** What a script always uses as it is written. See [Scripts](#scripts).
- **Also saved with it.** The macros, scripts, variables and images the controls use, and what uses each one.
- **What it asks when it is added.** What each device is called in the question. Tick a zone or channel that is the same in every space, and it is not asked about.

A device's address, its settings and its login are never saved in a collection. Neither is a password or other private value that a control or macro sends: enter it again after adding. A web address is saved without any login, password or key in it. A script is saved as it is written, so take any password out of it before you save it.

## Add a Collection

Drag it onto the page, or press **Add**. Dropped inside a container, it goes into that container. The controls keep their sizes and arrangement, and they are added in both Landscape and Portrait when the page has both.

Each device the collection uses is matched to one in your project. If only one fits, it is used. Otherwise you are asked, once, for each device and each zone or channel:

![The window that asks which mixer and which zone a collection works with](images/collection-add.png)

What you choose is used everywhere in the collection: its controls, its macros, its scripts and the rows of a matrix.

Choose **Connect later** for anything the project does not have yet.

Add the same collection again for another zone and the two are separate: each has its own controls, macros and variables, and each controls the zone you chose for it. A matrix or a dropdown that only lists zones or channels keeps the same list.

**Undo** takes out everything an add brought, its scripts and images included. **Redo** puts it back on the same devices and zones. If you have changed the collection since, **Redo** adds it as it is now.

### Scripts

You build controls and macros as usual, and every device and zone in them is connected for you. In a script, OpenAVC connects a name it can read there:

| In the script | What happens |
|---|---|
| `devices.send("amp", "set_level", {"zone": 2})` | The device and the zone are asked and changed |
| `AMP = "amp"` once at the top, then `devices.send(AMP, ...)` | The same |
| `async def set_level(device, zone):`, with the device and zone filled in on the button | The same, and each button can use another zone |
| `for zone in [1, 2, 3]:` | The device is changed. The zones stay 1, 2 and 3 |
| `devices.send("amp_" + number, ...)` | Nothing is changed |

The last two are listed under **Check after adding it** when you save, and again when you add the collection. Open the script in the **Code** view and change them there if the new space needs something else.

### Connect something later

What is still not connected is listed at the top of the Collections tab under **Not connected yet**. Add the device to the project, choose it there and press **Connect**. Every control, macro and script in that collection is then set to it.

## Remove What a Collection Added

Open **Added to this project** at the bottom of the Collections tab. Each entry shows the page it is on and the devices it uses, which tells two copies apart. Click it to go to it.

**Remove** shows what goes and what stays before anything changes. A part you have changed stays, and so does anything something else in the project uses, or that one of your scripts may use. You cannot undo a removal, or the changes you made before it.

What a collection added belongs to the project. Edit it like anything else you made. Changing or deleting the collection afterwards does not change any project.

## Move a Collection to Another System

Open the **...** menu on a collection and choose **Download**. On the other system, press **Open a file** on the Collections tab.

A script in a collection runs as soon as it is added. The first time you add one that came from a file, its scripts are shown so you can read them, with what runs each one.

The same menu has **Rename or describe** and **Delete**.

## Limits

A collection can be up to 4 MB and hold up to 512 controls. Each image in it can be up to 2 MB, and about 4096 by 4096 pixels. Together, its matrices can be as large as one with 128 sources and 128 outputs.

A collection saved in a newer version of OpenAVC does not open in an older one. The message says which version it needs.

Collections are in the backup taken before each update. They are not in a project backup or an **Export**, since they are not part of the project: download the ones you want to keep somewhere else.

## See Also

- [UI Builder](ui-builder.md): pages, controls and bindings
- [Macros and Triggers](macros-and-triggers.md): what a control can run
- [Updates](updates.md#what-each-backup-holds): what each backup holds
