# OpenAVC v0.43.0-rc1

A release candidate for 0.43.0, offered only to systems on the Beta channel. It includes everything since 0.42.1; the full notes come with 0.43.0.

* New in the UI Builder: a Color Picker. Drag on a color wheel or tap a swatch, and the light follows while the finger moves.
* **Settings > Automatic behavior** in the UI Builder lists what a panel does on its own, such as greying out a control whose device is away, and turns each one off.
* A button can show a loading wheel or a progress bar while its macro runs.
* Every macro has state keys for whether it is running, how far along it is, and which step it is on.
* Discovery identifies devices much faster on a large network.
* Fixed: an update cut off by a power cut. The next start puts back the version that was running, and the start after that tries the update again. This holds for updates from this version to a later one.
* On Linux and the Raspberry Pi, this update restarts the server a second time, about 90 seconds after the first.
