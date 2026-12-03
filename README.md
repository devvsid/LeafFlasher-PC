<div align="center">

<img src="assets/banner.png" width="760" alt="Leaf Flasher PC Banner" />

# Leaf Flasher PC

**Flash Android ROMs, `payload.bin` OTAs, `.img` partitions, and ADB Sideload ZIPs from Windows or Linux PC with bundled official Platform Tools.**

by **sid_imp** ([GitHub `@devvsid`](https://github.com/devvsid) · [Telegram `@sid_imp`](https://t.me/sid_imp))

<p>
  <a href="https://github.com/devvsid/LeafFlasher-PC/releases/latest">
    <img src="https://img.shields.io/github/v/release/devvsid/LeafFlasher-PC?style=for-the-badge&label=Release&logo=github&logoColor=white&color=10B981" alt="Latest Release" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher-PC/actions/workflows/release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/devvsid/LeafFlasher-PC/release.yml?style=for-the-badge&label=Build&logo=githubactions&logoColor=white&color=22C55E" alt="GitHub Actions Build" />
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
  <a href="#quick-guide">Quick Guide</a> •
  <a href="#build-from-source">Build</a> •
  <a href="#credits">Credits</a>
</p>

</div>

---

**Leaf Flasher PC** brings the clean workflow of Leaf Flasher to **Windows** and **Linux** desktops. Built with PySide6 AMOLED UI, bundled Google `platform-tools` (`r34.0.5`), multi-threaded `payload.bin` unpacking, and **35 languages**, it handles full ROM flashes, Bootloader-to-FastbootD transitions, single-partition flashing, and ADB Sideload without requiring manual PATH setup or terminal scripts.

---

## Download

Leaf Flasher is available across **Android**, **Windows PC**, and **Linux PC**:

| Platform | Edition | Package / Link |
| --- | --- | --- |
| **Android** (Phone / USB OTG) | Leaf Flasher Android | [GitHub Releases](https://github.com/devvsid/LeafFlasher/releases/latest) · [Obtainium](https://apps.obtainium.imranr.dev/redirect?r=obtainium://app/%7B%22id%22%3A%22com.sid_imp.leaf%22%2C%22url%22%3A%22https%3A%2F%2Fgithub.com%2Fdevvsid%2FLeafFlasher%22%2C%22author%22%3A%22sid_imp%22%2C%22name%22%3A%22Leaf%20Flasher%22%7D) |
| **Windows PC** (x64) | Leaf Flasher PC | [Setup Installer & Portable `.exe`](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| **Linux PC** (x86_64) | Leaf Flasher PC | [AppImage · `.deb` · `.rpm` · `.tar.gz`](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |

All Windows and Linux binaries are built and published automatically from source via [GitHub Actions](.github/workflows/release.yml).

### Windows Packages
- **`LeafFlasher-PC-Setup-*-windows-x64.exe`**: Installs into `%LOCALAPPDATA%\Programs\LeafFlasher`, creates Desktop & Start Menu shortcuts, and adds clean Uninstall support.
- **`LeafFlasher-PC-*-windows-x64.exe`**: Standalone single-file executable.

### Linux Packages
- **`.AppImage`**: `chmod +x LeafFlasher-PC-*-linux-x86_64.AppImage && ./LeafFlasher-PC-*-linux-x86_64.AppImage`
- **Debian / Ubuntu (`.deb`)**: `sudo apt install ./LeafFlasher-PC-*-linux-amd64.deb`
- **Fedora / RHEL (`.rpm`)**: `sudo dnf install ./LeafFlasher-PC-*-linux-x86_64.rpm`
- **Portable Binary (`.tar.gz`)**: `tar -xzf LeafFlasher-PC-*-linux-x86_64.tar.gz && ./leafflasher`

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
   - Pick any ROM `.zip`, standalone `payload.bin`, or extracted images folder.
   - Multi-worker `payload.bin` unpacking (`RAW`, `XZ`, `BZ2`, `ZSTD`, `ZERO`, `DISCARD`, `REPLACE`) with per-worker bars and SHA-256 verification.
   - Guided 4-step choices (**Boot & Restart**, **Erase Data / Wipe**, **Extra Rooted Images**, **dm-verity** flags) and a final **Summary** confirmation view.
   - Live file byte bar + sequence progress bar with MB/s speed, **Pause / Resume**, **Cancel**, and an **optional post-flash storage cleanup prompt** so temporary unpacked files are only deleted if you allow it.
2. **Partition**
   - Flash individual `.img` files (`boot`, `init_boot`, `vendor_boot`, `recovery`, `dtbo`, `vbmeta`, or custom partition target) or selectively extract images out of massive OTA ZIPs for KernelSU / Magisk patching.
3. **Sideload**
   - Flash recovery `.zip` packages over **ADB Sideload** with quick buttons (**Enter Sideload**, **Reboot Recovery**, **Reboot System**).
4. **Tools**
   - Interactive **Command Runner** supporting `fastboot` / `adb` commands with `.img` / `.zip` file attachment, **Reboot Controls**, **Set Active Slot**, and guarded **Format Data**.

---

## Features

- **Cross-Platform Desktop (Windows & Linux)**: Same clean interface and bundled Google Platform Tools (`r34.0.5`) across both OSes.
- **35 Languages Supported**: Switch languages live anytime from the sidebar header globe button (`🌐`) with persistent preference and RTL layout support.
- **Ask-Before-Clean Storage Prompt**: Automatically offers to free disk space by removing temporary `unpacked_*` files only after flashing succeeds and only with your explicit confirmation.
- **Automatic Bootloader ↔ FastbootD Transition & Hang Protection**: Aborts `< waiting for any device >` cleanly on USB disconnects and restores live detection immediately.
- **Single-Line `Leaves Log` & 100% Offline**: Zero telemetry, no ads, Apache-2.0 open source.

---

## Quick Guide

- **Windows PC:** Install **Google USB Driver** (or OEM Fastboot/ADB drivers), connect your phone in Fastboot / Recovery Sideload, launch **Leaf Flasher**, and pick your ROM or task.
- **Linux PC:** Ensure `udev` rules grant USB access to Android devices (`plugdev` / `android-sdk-platform-tools-common`), launch the AppImage / package, and connect your phone.
- **Android (No PC):** Install [**Leaf Flasher for Android**](https://github.com/devvsid/LeafFlasher/releases/latest) and flash phone-to-phone over USB OTG.

> **Important:** Make sure your bootloader is unlocked before flashing custom ROMs or unsigned images, and never unplug the USB cable mid-write.

---

## Build from Source

Requires **Python 3.12+** (Windows or Linux).

```bash
# 1. Clone the repository
git clone https://github.com/devvsid/LeafFlasher-PC.git
cd LeafFlasher-PC

# 2. Install Python dependencies
pip install -r requirements.txt

# 3. Download Google Platform Tools r34.0.5 for your OS
python scripts/download_platform_tools.py

# 4. Run from source
python main.py
```

### Build Executable & Packages

```bash
# Build single-file executable (Windows or Linux)
python -m PyInstaller --noconfirm LeafFlasher.spec
```

On Windows, optionally wrap `dist\LeafFlasher.exe` with the setup installer:

```powershell
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe `
  /nologo /optimize /target:winexe /win32icon:assets\icon.ico `
  /out:dist\LeafFlasherSetup.exe `
  /resource:dist\LeafFlasher.exe,LeafFlasher.exe `
  /resource:assets\icon.ico,icon.ico `
  /r:System.Drawing.dll /r:System.Windows.Forms.dll `
  installer\LeafFlasherSetup.cs
```

---

## Credits

- **[Android SDK Platform-Tools (`r34.0.5`) & AOSP `update_engine` / `libsparse`](https://developer.android.com/tools/releases/platform-tools)** (`Apache-2.0`)
- **[Leaf Flasher (Android)](https://github.com/devvsid/LeafFlasher)** (`Apache-2.0`) by `sid_imp` — Original Android architecture, workflow, UI, and 35-language localizations
- **[samakshkambxj](https://github.com/samakshkambxj)** — Linux platform support & packaging contribution
- **[otaripper](https://github.com/syedinsaf/otaripper)** (`syedinsaf`) & **[payload_dumper](https://github.com/vm03/payload_dumper)** (`vm03`) — OTA `payload.bin` unpacking references
- **[nothing_flasher](https://github.com/spike0en/nothing_flasher)** (`spike0en`) — FastbootD logical-partition sequence reference
- **[PySide6](https://www.qt.io/qt-for-python)** (`LGPL-3.0`), **[PyUSB](https://github.com/pyusb/pyusb)** (`BSD-3-Clause`), **[libusb](https://libusb.info/)** (`LGPL-2.1`), **[zstandard](https://github.com/indygreg/python-zstandard)** (`BSD-3-Clause`), **[protobuf](https://protobuf.dev/)** (`BSD-3-Clause`), **[cryptography](https://cryptography.io/)** (`Apache-2.0`/`BSD-3-Clause`), **[Pillow](https://python-pillow.org/)** (`HPND`), and **[Nunito](https://fonts.google.com/specimen/Nunito)** (`SIL OFL 1.1`).

---

## License

Copyright © 2026 **sid_imp**

Licensed under the **Apache License, Version 2.0**. See [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).
