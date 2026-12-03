<div align="center">

<img src="assets/icon.png" width="96" height="96" alt="Leaf Flasher PC icon" />

# Leaf Flasher PC

**Flash Android ROMs, `payload.bin` OTAs, `.img` partitions, and ADB Sideload ZIPs from your PC with bundled official Platform Tools.**

by **sid_imp** ([GitHub `@devvsid`](https://github.com/devvsid) · [Telegram `@sid_imp`](https://t.me/sid_imp))

<p>
  <a href="https://github.com/devvsid/LeafFlasher-PC/releases/latest">
    <img src="https://img.shields.io/github/v/release/devvsid/LeafFlasher-PC?style=for-the-badge&label=Release&logo=github&logoColor=white&color=10B981" alt="Latest Release" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher">
    <img src="https://img.shields.io/badge/Android%20Edition-LeafFlasher-3DDC84?style=for-the-badge&logo=android&logoColor=black" alt="Leaf Flasher for Android" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-Apache--2.0-0EA5E9?style=for-the-badge&logo=open-source-initiative&logoColor=white" alt="Apache-2.0 License" />
  </a>
  <a href="https://t.me/sid_imp">
    <img src="https://img.shields.io/badge/Telegram-%40sid__imp-26A5E4?style=for-the-badge&logo=telegram&logoColor=white" alt="Telegram" />
  </a>
</p>

<p>
  <a href="#download">Download</a> •
  <a href="#screenshots">Screenshots</a> •
  <a href="#tabs-overview">Overview</a> •
  <a href="#features">Features</a> •
  <a href="#how-to-use">How to Use</a> •
  <a href="#build-from-source">Build</a> •
  <a href="#credits">Credits</a>
</p>

</div>

---

**Leaf Flasher PC** brings the clean workflow of Leaf Flasher to desktop. Designed with a fast PySide6 AMOLED UI and powered by bundled official Google `platform-tools` (`r34.0.5`), multi-threaded `payload.bin` unpacking, and native USB device detection, it handles full ROM flashes, bootloader-to-FastbootD transitions, single-partition flashing, and ADB Sideload without requiring manual PATH setup or shell commands.

> **Prefer flashing phone-to-phone without a PC?** Check out **[Leaf Flasher for Android](https://github.com/devvsid/LeafFlasher)** — the mobile companion app for Android over USB OTG!

---

## Download

Grab the latest Windows binaries directly from **[GitHub Releases](https://github.com/devvsid/LeafFlasher-PC/releases/latest)**:

| Package | Description |
| --- | --- |
| **`LeafFlasher-PC-Setup-v1.0.0.exe`** | Recommended Windows installer — installs to `%LOCALAPPDATA%\Programs\LeafFlasher`, creates Desktop & Start Menu shortcuts, and registers clean Add/Remove Programs uninstall support. |
| **`LeafFlasher-PC-v1.0.0.exe`** | Standalone Windows portable executable — zero installation required, bundled with Google Platform Tools `34.0.5`. |

On Linux, run Leaf Flasher from source for now (see [Build from Source](#build-from-source)). Make sure your user has USB access to Android devices (udev rules) and that `adb`/`fastboot` are available through bundled platform-tools or your system PATH.

Verify file integrity against the published `.sha256` checksums on each release.

---

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/flasher.png" alt="Flasher Wizard & Live Progress" />
      <br />
      <sub><b>Flasher Tab</b> — Guided 4-Step Wizard &amp; Live Transfer Progress</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/partition.png" alt="Partition Flasher & OTA Extractor" />
      <br />
      <sub><b>Partition Tab</b> — Single .img Flash &amp; Multi-Image OTA Extractor</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/sideload.png" alt="ADB Sideload" />
      <br />
      <sub><b>Sideload Tab</b> — Recovery ADB Sideload &amp; Quick Recovery Controls</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/tools.png" alt="Command Runner & Utilities" />
      <br />
      <sub><b>Tools Tab</b> — Interactive Fastboot/ADB Command Runner &amp; Slot Controls</sub>
    </td>
  </tr>
</table>

---

## Tabs Overview

1. **Flasher**
   - Pick any ROM `.zip` (OTA `payload.bin` or Fastboot image archive), standalone `payload.bin`, or extracted images folder.
   - Multi-worker `payload.bin` unpacking (`RAW`, `XZ`, `BZ2`, `ZSTD`, `ZERO`, `DISCARD`, `REPLACE`) with per-worker progress bars and SHA-256 verification.
   - Guided 4-step configuration wizard (**Boot & Restart**, **Erase Data / Wipe**, **Extra Rooted Images**, **dm-verity** flags) plus a final **Summary** confirmation view.
   - Smooth per-file byte progress bar + overall sequence progress bar with real-time MB/s throughput, **Pause / Resume**, and instant **Cancel**.

2. **Partition**
   - Flash an individual partition `.img` directly to `boot`, `init_boot`, `vendor_boot`, `recovery`, `dtbo`, `vbmeta`, or any custom partition target.
   - Extract specific images (e.g. `boot.img`, `init_boot.img`, `dtbo.img`) straight out of massive OTA ROM archives without unpacking the whole ZIP — ideal for KernelSU / Magisk patching.

3. **Sideload**
   - Send recovery `.zip` packages cleanly over **ADB Sideload** with live percentage telemetry and quick buttons (**Enter Sideload**, **Reboot Recovery**, **Reboot System**).

4. **Tools**
   - Interactive **Command Runner** supporting `fastboot` and `adb` commands (with `.img` / `.zip` file attachment button and command output terminal).
   - One-click **Reboot Controls** (`System`, `Bootloader`, `FastbootD`, `Recovery`), **Set Active Slot** (`Slot A` / `Slot B`), and guarded **Format Userdata**.

---

## Features

- **Bundled Official Google Platform Tools (`r34.0.5`)**: Uses proven, battle-tested `fastboot`/`adb` binaries out of the box, with hidden console execution on Windows and native platform-tools support on Linux.
- **Automatic Bootloader & FastbootD Transitions**: Automatically distinguishes physical partitions (flashed in Bootloader) from dynamic/logical partitions (`system`, `product`, `vendor`, `odm`, `my_*`, flashed in `fastbootd`) and seamlessly reboots and waits for FastbootD reconnection mid-flash.
- **Disconnect & Hang Protection**: Aborts `< waiting for any device >` cleanly if the USB cable drops instead of freezing, and restores live detection immediately.
- **AOSP Sparse & Direct USB Fallback Engine**: Built-in AOSP sparse chunking (`libsparse` format), `super` / logical partition helpers, and direct `pyusb`/`libusb` detection alongside `pt_bridge`.
- **Single-Line `Leaves Log` & Clean Desktop UX**: Copyable one-line-per-event status console in a fixed full-screen dark AMOLED OneUI layout.
- **Zero Telemetry & 100% Offline**: No analytics, no ads, no tracking, and open-source under the Apache-2.0 License.

---

## How to Use

1. Make sure your PC can talk to Android devices over USB.
   - **Windows:** Install the **Google USB Driver** / OEM Fastboot & ADB drivers.
   - **Linux:** Install `android-udev` rules (or your distro's equivalent) and make sure your user has access to USB devices. A reboot or re-login may be needed after changing udev rules.
2. Launch **Leaf Flasher PC** and connect your phone via USB.
   - **Windows:** `LeafFlasher.exe` or the installed **Leaf Flasher** shortcut.
   - **Linux:** run from source with `python main.py`, or launch the built binary.
3. Wait for the sidebar status card to turn **Bootloader Ready**, **Fastbootd Ready**, or **ADB Sideload Ready**.
4. Choose your tab (**Flasher**, **Partition**, **Sideload**, or **Tools**), verify your selections, and start flashing.

> **Important Note on Flashing:** Make sure your bootloader is unlocked before flashing custom ROMs or unsigned images, and avoid unplugging the USB cable mid-write.

---

## Build from Source

Requires **Python 3.12+**.

- **Windows:** optional **.NET Framework 4** `csc.exe` (included on Windows 10/11) if compiling the setup installer.
- **Linux:** make sure USB device access is configured (udev rules). You may also want system `adb`/`fastboot` packages as a fallback, but Leaf Flasher can download and use bundled platform-tools.

```bash
# 1. Clone the repository
git clone https://github.com/devvsid/LeafFlasher-PC.git
cd LeafFlasher-PC

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Download Google Platform Tools r34.0.5 into ./platform-tools
python scripts/download_platform_tools.py

# 4. Run directly from source
python main.py
```

### Build Standalone Binary (Linux)

```bash
# Build single-file LeafFlasher binary
python -m PyInstaller --noconfirm --onefile --windowed \
  --name "LeafFlasher" \
  --icon "assets/icon.png" \
  --add-data "assets:assets" \
  --add-data "platform-tools:platform-tools" \
  --collect-all libusb_package \
  main.py
```

The output binary will be at `dist/LeafFlasher`. Make sure the bundled `platform-tools` binaries are executable if you package them manually.

### Build Standalone EXE & Windows Installer

```powershell
# Build single-file LeafFlasher.exe
python -m PyInstaller --noconfirm --onefile --windowed `
  --name "LeafFlasher" `
  --icon "assets\icon.ico" `
  --add-data "assets;assets" `
  --add-data "platform-tools;platform-tools" `
  --collect-all libusb_package `
  main.py

# Build LeafFlasherSetup.exe wrapping dist\LeafFlasher.exe
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe `
  /nologo /optimize /target:winexe /win32icon:assets\icon.ico `
  /out:dist\LeafFlasherSetup.exe `
  /resource:dist\LeafFlasher.exe,LeafFlasher.exe `
  /resource:assets\icon.ico,icon.ico `
  /r:System.Drawing.dll /r:System.Windows.Forms.dll `
  installer\LeafFlasherSetup.cs
```

---

## Companion Android App

Also available for mobile-to-mobile USB OTG flashing:
- **[devvsid/LeafFlasher](https://github.com/devvsid/LeafFlasher)** — Native Kotlin Android edition using `UsbManager` (supports full ROMs, `payload.bin`, `.img` partitions, ADB Sideload, and F-Droid open-source standards).

---

## Credits

Leaf Flasher PC builds on top of great open-source projects and references from the Android community:

- **[Android SDK Platform-Tools (`r34.0.5`) & AOSP `update_engine` / `libsparse`](https://developer.android.com/tools/releases/platform-tools)** (`Apache-2.0`) — Official `fastboot`, `adb`, WinUSB bindings, protobuf OTA metadata definitions, and sparse image format specification.
- **[Leaf Flasher (Android)](https://github.com/devvsid/LeafFlasher)** (`Apache-2.0`) — Companion Android app architecture and UI workflow design by `sid_imp`.
- **[otaripper](https://github.com/syedinsaf/otaripper)** by Syed Insaf & **[payload_dumper](https://github.com/vm03/payload_dumper)** by vm03 — Reference inspirations for `payload.bin` manifest parsing and multi-threaded decompression.
- **[nothing_flasher](https://github.com/spike0en/nothing_flasher)** by spike0en — Reference inspiration for A/B and FastbootD logical-partition flashing sequences.
- **[PySide6 / Qt for Python](https://www.qt.io/qt-for-python)** (`LGPL-3.0`), **[PyUSB](https://github.com/pyusb/pyusb)** (`BSD-3-Clause`), **[libusb / libusb-package](https://libusb.info/)** (`LGPL-2.1`), **[zstandard](https://github.com/indygreg/python-zstandard)** (`BSD-3-Clause`), **[protobuf](https://protobuf.dev/)** (`BSD-3-Clause`), **[cryptography](https://cryptography.io/)** (`Apache-2.0` / `BSD-3-Clause`), **[Pillow](https://python-pillow.org/)** (`HPND`), and **[Nunito](https://fonts.google.com/specimen/Nunito)** (`SIL OFL 1.1`).

---

## License

Copyright © 2026 **sid_imp**

Licensed under the **Apache License, Version 2.0**. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE) for full details.
