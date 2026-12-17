# OpenAVC v0.42.1-rc1

A release candidate for 0.42.1, offered only to systems on the Beta channel. It includes everything since 0.42.0; the full notes come with 0.42.1.

* Go to Page and Show Sub-page can move only some panels. On a control's action and as a macro step, the new **Panels** setting is All panels, The panel that was pressed, or Panels by name.
* A control can be bound to a value another OpenAVC system shares through Inter-System. Those values are listed under **Peer** in the UI Builder's state key picker.
* New in Device Audit: automatic commands. On the Commands step, each command that can be checked and put back is sent one at a time, and the earlier value is sent back before the next one.
* New: GPIO devices, for the digital inputs and relay outputs of the computer OpenAVC runs on, such as a Raspberry Pi's header pins. Each input is a state value for a trigger, and each output is a command for a macro. For Python drivers, with OpenAVC on Linux.
* In Settings > Network, each network adapter is listed by the name the computer's own network settings use, such as Wi-Fi or Ethernet.
* Fixed: the Windows installer runs on a PC with Smart App Control turned on.
* Fixed on Windows: after a project holding a read-only file was opened, every later Open from the library, restore and new blank project failed.
* Fixed: on a Linux install, a device on a USB-to-serial adapter could not connect.
