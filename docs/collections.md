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
- **What it asks when it is added.** What each device is called in the question. If a device has [child entities](devices-and-drivers.md#child-entities), you can tick a type of them that is the same in every space, and it is not asked about.

A device's address, its settings and its login are never saved in a collection. Neither is a password or other private value that a control or macro sends: enter it again after adding. A web address is saved without any login, password or key in it. A script is saved as it is written, so take any password out of it before you save it.

## Add a Collection

Drag it onto the page, or press **Add**. Dropped inside a container, it goes into that container. The controls keep their sizes and arrangement, and they are added in both Landscape and Portrait when the page has both.

### What it asks

A collection is connected to your project as it is added, and you are asked only what cannot be known:

- **Which device.** If your project has one device on the same driver, it is used. If it has several, you choose.
- **Which child entity.** This is asked when a control uses one of a device's [child entities](devices-and-drivers.md#child-entities) and the device has more than one of that type. They are called what the device's driver calls them: an input, an output, an outlet, a camera, a zone.
- **Which page, device group or other control,** when the collection points to one that was not saved in it.

A collection that uses no device asks about none.

![The window that asks which mixer and which of its zones a collection works with](images/collection-add.png)

What you choose is used everywhere in the collection: its controls, its macros, its scripts and the rows of a matrix.

Choose **Connect later** for anything the project does not have yet.

### A different make of device

If no device in your project is on the same driver, you can choose one on another driver that has every command and value the collection uses. Two drivers can have a command of the same name that takes different settings, so press **Validate** and try each control after adding it.

### Add it more than once

Add the same collection again for another device or child entity, and the two are separate. Each has its own controls, macros and variables. A matrix or a dropdown that only lists child entities keeps the same list.

**Undo** takes out everything an add brought, its scripts and images included. **Redo** puts it back with the same choices. If you have changed the collection since, **Redo** adds it as it is now.

### Scripts

Write a script the way you normally do. It is saved as it is, and the devices, child entities, macros and variables it names are changed to the ones in your project.

Some things in a script stay as you wrote them, such as a list of inputs it goes through one by one, or a name it puts together as it runs. Those are listed under **Check after adding it** when you save, and again when you add the collection. If the new space needs something different, change it in the **Code** view.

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
