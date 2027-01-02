# Collections

A collection is a set of controls you save once and add to any project. The macros, scripts, variables and images they use are saved with them. You can also save a whole page, a macro or a script. A page with [a theme of its own](ui-builder.md#a-theme-for-one-page) takes the theme along.

Your collections are on the **Collections** tab of the UI Builder's left panel. Every project on that system can use them. [Some drivers come with collections](#collections-in-a-driver) too, listed below yours.

## Save a Collection

1. Select the controls on the page.
2. On the **Collections** tab, press **Save selection**.
3. Give it a name and press **Save**.

The window lists what else is saved with it, and anything that cannot be.

To save a whole page, press **Save this page** with nothing selected. To save a macro or a script, open it and press **Save as Collection**.

A device's address, settings and login are never saved in a collection, and neither is a password that a control or macro sends. A script is saved as you wrote it, so take any password out of it first.

## Add a Collection

Drag it onto the page, or press **Add**. A whole page has **Add page** instead, and goes in as a page of its own. If the page you are on has no room for it, in landscape or in portrait, it goes on a page of its own. Dragged, it goes where you drop it, and you are told if that covers other controls the other way round.

It connects to the devices in your project. If there is more than one it could use, you are asked which, and the same for a device's [child entities](devices-and-drivers.md#child-entities), such as its inputs, outlets or zones:

![The window that asks which mixer and which of its zones a collection works with](images/collection-add.png)

Leave anything your project does not have yet at **Choose later**.

A page that was called what its device is called takes the name of yours, and so does a title on it.

A control with a [live name](ui-builder.md#live-name) shows the name from the device you chose, such as "Laptop" on the button for source 1. Until the device is connected and has a name for it, the control shows its label. The picture shows the labels.

### A matrix that lists everything a device has

When a matrix lists every input or output of the device it was saved with, and nobody gave a row a name or an action of its own, you are not asked about each row. It lists every one your device has, under the names they have there.

A device that is not connected yet has not said what it has, so the rows stay as they were saved, as examples. Once it is connected, select the matrix and press **List them all** under [Left to do](#left-to-do). The same button comes up when the device gets more of them later.

To pick the devices yourself, even when there is only one it could use, open the **...** menu on the collection and choose **Choose devices, then add**.

**Undo** takes out everything that was added. Connecting and removing one can be undone too. You can add the same collection as many times as you like, and each one is separate.

What you add belongs to the project. Edit it like anything else you made. Changing or deleting the collection later does not change it.

### A different brand or model

You can choose a device on another driver. The window then lists what each control does and what it becomes on that device. The closest match is already chosen and marked **Suggested**. Check those, and change any that are wrong. The list has everything the device can do, with the closest first. A line under a choice says what it leaves out or also needs. What you choose for one control is filled in for others that send the same command. Where nothing is close enough, choose one yourself or leave it at **Choose later**. Until you choose, pressing that control only says that it is not set up yet.

![The window that asks what each control in a lighting collection does on another brand of lighting device](images/collection-other-make.png)

### Left to do

A control that is not finished has a small **!** on it. Select it, and **Left to do** at the top of its properties shows what is missing. Choose it there and press **Connect**.

To see everything that is left, open **Added to this project** at the bottom of the Collections tab. Some lines only ask you to check something: try the control, then press **Checked**. A line about something the device has not reported goes away by itself once the device has it.

## Edit a Collection

1. Open the **...** menu on the collection and choose **Edit**. It opens on a page that is only there while you edit. A macro or a script on its own opens in Macros or Code.
2. Change it like any other page. Above the page you see which of your devices it is connected to while you edit, and its macros and scripts. Press a macro or script to go to it. A macro, script or page you make for it while it is open becomes part of it.
3. Press **Save collection**, or **Cancel** to drop your changes. Either way, it is taken out of your project again. If something else in your project uses part of it, you are told first, and that part stays.

![A collection open for editing, with its name, its macro, Cancel and Save collection above the page](images/collection-edit.png)

Projects that already have the collection do not change. While you edit, its triggers do not fire, and its scripts do not react to events.

To change the command a control sends, open the collection in a project that has the device.

## Remove What a Collection Added

Open **Added to this project** at the bottom of the Collections tab and press **Remove**. You see what goes before anything changes. Anything the rest of the project uses stays, and so does anything you have edited unless you tick **Also remove what was changed since it was added**.

## Collections in a Driver

A driver can have collections for its device. When a device in your project uses that driver, its collections are on the Collections tab under the driver's name, with the devices they are for. Add them the same way as your own. To keep a copy of one as yours, open its **...** menu and choose **Save to my collections**.

To put one of yours in a driver, open its **...** menu and choose **Add to a driver**. You can also open the driver under **Devices > Drivers > Installed** and choose **Add a collection to this driver**. Then:

- Every project on this system that uses the driver has it, and so does a copy of the driver you customize.
- It goes with the driver when you export it, or export a project that uses it.
- You can edit, rename or remove it from its **...** menu. Projects that already have it do not change.

A driver takes a collection that uses its own device and no other, and only what that driver can do. If one does not fit, you are told what does not. A driver that comes with OpenAVC or with a plugin cannot be changed: choose **Customize a Copy** on its page and add the collection to the copy.

If a driver changes and part of a collection no longer works with it, the collection says so and lists what.

### The Example Page a Driver Comes With

Some drivers come with an example page for their device, often in the manufacturer's colors. You can add it to your project in three places:

- **When you add the device yourself**: tick **Add this page** at the bottom of **Add Device**.
- **When you add it from a scan**: press **Add example page** under the line that says the device was added.
- **Any time after that**: press **Add example page** on the Collections tab, under the driver's name. If you have several devices on that driver, you are asked which one it is for.

A few drivers have two or three. Where you add the device they are side by side, each with its own **Add this page**, so you can add any of them at once.

It goes in as a page of its own, connected to the device. Use it as it is, or take what you want from it.

Each group on it works on its own, so you can copy one to another page, where it takes that page's [theme](ui-builder.md#a-theme-for-one-page).

The page has controls for the first few sources, outputs or zones. Nothing is asked about those. Once the device is connected, the page takes the ones it has, in order, and shows their names where the device has them. So does anything you copied from the page before then. If the device has fewer than the page has room for, the rest of the controls wait, and each takes the next one you add. To use a different one on a control, change it in the UI Builder like on any other page.

While the device is simulated, the page works with the simulator's. It takes the real ones when you stop the simulation and the device connects.

### When the Driver Is Updated

New collections, and those you have not changed, come in with the update. Any you changed, added or removed stay as you left them, and you are told when the driver has a different version of one you changed.

One you changed says so. To have it as the driver came with it, open its **...** menu and choose **Use the one it came with**. The driver's page does the same for all of them at once, with any you removed. The ones you added stay.

The driver library can also have new collections for a driver that has not changed. The Collections tab and the driver's page then say so, with **Get them**. Your devices keep running.

## Use a Collection on Another System

Open the **...** menu on a collection and choose **Download**. On the other system, press **Open a collection file** on the Collections tab. If it has a script in it, you are shown the script before it is added.

Collections are not part of a project backup or an **Export**, so download the ones you want to keep.

## Limits

A collection can be up to 4 MB and hold up to 512 controls. Each image in it can be up to 2 MB, and about 4096 by 4096 pixels. A collection saved in a newer version of OpenAVC does not open in an older one.
