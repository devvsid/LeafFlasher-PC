<p align="center">
  <img src="assets/banner.png" alt="Leaf Flasher PC Banner" />
</p>

<h1 align="center">Leaf Flasher PC</h1>

<p align="center">
  <b>Cross-platform desktop flasher for Android ROMs, <code>payload.bin</code> OTAs, <code>.img</code> partitions, Recovery ADB Sideload, and full developer log capture on Windows &amp; Linux.</b><br />
  by <b>sid_imp</b> (<a href="https://github.com/devvsid">@devvsid</a> · <a href="https://t.me/leafflashersupport">Telegram Support</a>)
</p>

<p align="center">
  <a href="https://github.com/devvsid/LeafFlasher-PC/releases/latest">
    <img src="https://img.shields.io/github/v/release/devvsid/LeafFlasher-PC?style=for-the-badge&label=Release&logo=github&logoColor=white&color=10B981" alt="Latest Release" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher-PC/actions/workflows/release.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/devvsid/LeafFlasher-PC/release.yml?style=for-the-badge&label=CI%20Build&logo=githubactions&logoColor=white&color=22C55E" alt="GitHub Actions Build" />
  </a>
  <a href="https://github.com/devvsid/LeafFlasher">
    <img src="https://img.shields.io/badge/Android%20App-LeafFlasher-3DDC84?style=for-the-badge&logo=android&logoColor=black" alt="Leaf Flasher for Android" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-Apache--2.0-0EA5E9?style=for-the-badge&logo=open-source-initiative&logoColor=white" alt="Apache-2.0 License" />
  </a>
</p>

<p align="center">
  <a href="#download">Download</a> •
  <a href="#guides">All Guides</a> •
  <a href="#features">Features</a> •
  <a href="#supported-devices--partitions">Supported Devices</a> •
  <a href="#screenshots">Screenshots</a> •
  <a href="#build-from-source">Build</a> •
  <a href="#credits">Credits</a>
</p>

---

**Leaf Flasher PC** brings a fast, guided, AMOLED desktop experience to **Windows** and **Linux**. Bundled **Google Platform Tools (`r34.0.5`)**, multi-threaded **`payload.bin` unpacking**, **Windows WinUSB driver self-checkup**, **OS ADB / Recovery ADB / Bootloader / FastbootD detection**, and **1-click developer log capture** work right out of the box with zero command-line setup.

---

## Download

| Your device | Download |
| :--- | :--- |
| **Android** (Phone / USB OTG) | [Download APK](https://github.com/devvsid/LeafFlasher/releases/latest) |
| **Windows PC** (64-bit Installer & Portable) | [Download Windows](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| **Linux PC** (AppImage · .deb · .rpm · .tar.gz) | [Download Linux](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |

All binaries are compiled cleanly from source via [GitHub Actions](.github/workflows/release.yml).

- **Windows note:** If Microsoft Defender SmartScreen shows *"Unknown publisher"*, click **More info → Run anyway**. If Windows misses Fastboot/FastbootD drivers (`Code 28`), Leaf Flasher detects it in the sidebar and offers a **1-click Fix USB Driver** repair button.
- **Linux note:** Run the AppImage (`chmod +x *.AppImage && ./LeafFlasher-PC-*.AppImage`) or install natively via `.deb` (`sudo apt install ./LeafFlasher-PC-*.deb`) / `.rpm` (`sudo dnf install ./LeafFlasher-PC-*.rpm`).

---

## Guides

Step-by-step zero-to-done instructions for every platform (each guide links to all other guides and its respected downloads):

| Guide | Covers | Direct Link |
| :--- | :--- | :--- |
| **Windows PC Setup & Flashing** | Driver self-checkup & repair, Bootloader ↔ FastbootD, full ROMs, `.img`, sideload & logs | [**Open Windows Guide →**](docs/guides/WINDOWS_GUIDE.md) |
| **Linux PC Setup & Flashing** | AppImage / `.deb` / `.rpm`, `udev` rules, full ROMs, `.img`, sideload & logs | [**Open Linux Guide →**](docs/guides/LINUX_GUIDE.md) |
| **Android OTG Guide** | Flash phone-to-phone cleanly via USB OTG using Leaf Flasher Android | [**Open Android Guide →**](docs/guides/ANDROID_GUIDE.md) |
| **Supported Devices & Custom ROM Partitions** | Compatible brands/chipsets, A/B `super`, `*_dlkm`, legacy A-only & custom ROM partition matrix | [**Open Device & Partition Matrix →**](docs/guides/SUPPORTED_DEVICES.md) |

---

## Features

- **4-Step Guided Full ROM Flasher:** Flash compressed ROM archives (`.zip`, `.7z`, `.tar`, `.tar.gz`, `.tgz`, `.tar.xz`, `.txz`, `.tar.bz2`, `.tar.zst`, single-file `.gz`/`.xz`/`.bz2`/`.zst`, and nested archives inside archives!), A/B OTA `payload.bin`s, or extracted folders with clear choices for **Slot A / B / A+B**, **Restart Phone / Bootloader / Reboot Recovery**, **Clean Wipe vs. Dirty Update**, **per-image Flash/Skip exclusions** inside `Files`, **extra Magisk / KernelSU `.img` overrides** (with automatic partition target prompt for unrecognized filenames), **Port ROM logical partition cleanup** on user selection, and **dm-verity disable**.
- **Non-Panic Flashing Hints & Interactive Error Fixes:** Displays live USB & Bootloader → FastbootD instructions above progress so screen reboots never confuse you, and **Fix This Error** helpers diagnose failures with 1-click **Auto-Free Logical Space** (`super_empty.img` / logical cleanup) or **Switch to FastbootD** repair actions.
- **Developer `.bat` / `.sh` Script Compatibility:** Detects and executes developer `.bat` / `.cmd` / `.sh` flashing scripts (including multi-line loops, variable expansion, `delete-logical-partition`, `create-logical-partition`, `resize-logical-partition`, and direct-FastbootD sequences) with full **Flash Order** sequence inspection and a choice between **Use Provided Script** and the **Built-in 4-Way** wizard.
- **Native ADB / Recovery / MTP File Manager (`Files` Tab):** Automatically enables when connected via **OS File Transfer (MTP)**, **Recovery ADB**, or **OS USB Debugging** — browse **Host Device (PC)** ↔ **Target Device (Phone)** in Leaf Flasher's native Choose-ROM-styled browser, view/edit text files, **Copy / Cut / Paste Here** across host and phone (files & folders), create folders, write files, rename, delete, upload, and download directly.
- **Automatic Bootloader ↔ FastbootD Switching:** Automatically flashes firmware partitions in **Bootloader**, reboots into **FastbootD** for dynamic logical partitions (`system`, `vendor`, `product`, `odm`, `*_dlkm`), cancels stuck snapshots, and reclaims opposite-slot `super` space when needed.
- **Windows USB Driver Self-Checkup & Repair:** Instant PnP USB scan alerts you when Windows hits a **Code 28 / missing WinUSB driver** during Bootloader or FastbootD transitions, with a built-in universal **Fix USB Driver** installer.
- **Universal Connection Detection & Cross-Mode Reboot Controls:** Detects **OS File Transfer (MTP)**, **OS ADB**, **ADB Unauthorized**, **Recovery ADB**, **Recovery ADB Sideload**, **Bootloader**, and **FastbootD** smoothly across Windows & Linux, with **Reboot Controls** working across all ADB and Fastboot modes.
- **1-Click Grab Device Logs (`Tools` Tab):** Collects a full compressed `.zip` diagnostic bundle (`recovery.log`, `logcat.log`, `dmesg.log`, `last_boot.log` + `pstore`, `props.log`, `ps.log`, `mount.log`, `df.log`, `lsof.log`, `lsmod.log`, `selinux.log`, `tombstones/`, `block_devices.log`, `blkid.log`, `fs_errors.log`, `kernel_issues.log`, `init_status.log`, `crashdumps.log`, `zygote_pid.log`, `surfaceflinger_pid.log`, `debuggerd`, `getvar all`, `oem dmesg`) saved in `~/Downloads/LeafFlasher/logs/`.
- **Single `.img` Flasher & OTA Extractor:** Flash `boot`, `init_boot`, `recovery`, `vendor_boot`, `dtbo`, `vbmeta`, or `super_empty` — or pull specific `.img`s straight out of a multi-GB ROM archive without unpacking everything.
- **ADB Sideload & Live Command Runner:** Flash GApps / Magisk / OTA `.zip`s cleanly over Recovery Sideload, run custom `fastboot`/`adb` commands with `.img`/`.zip` attach, Pause/Cancel mid-task, and view high-visibility upper Success/Failed banners that automatically fade after 5 seconds.
- **35 Languages & Resizable Desktop UX:** Freely resize or maximize the window on Windows & Linux, click anywhere outside popups to dismiss them, instant live switching across **35 languages** (including RTL layouts), smooth startup/closing animations, and optional post-flash storage cleanup.

---

## Supported Devices & Partitions

**Most unlockable Android phones and tablets work with Leaf Flasher** across **Windows, Linux, and Android OTG** using standard Fastboot, FastbootD, `payload.bin`, dynamic `super`, legacy A-only, or Recovery ADB/Sideload protocols.

| Brand / Series | Architecture & Partitions | Supported Custom ROM Formats | Supported Modes |
| :--- | :--- | :--- | :--- |
| **Google Pixel** *(4 – 9, Fold, Tablet)* | A/B & Virtual A/B Dynamic (`super`, `init_boot`, `vendor_kernel_boot`, `dtbo`) | Factory `.zip`, OTA `payload.bin`, extracted `.img`s, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **Nothing & CMF** *(Phone 1 / 2 / 2a / Plus / CMF 1)* | Virtual A/B Dynamic (`super`, `boot`, `init_boot`, `vendor_boot`, `*_dlkm`) | NothingOS & Custom ROM `payload.bin` `.zip`, `.img` folders | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **Xiaomi / Redmi / POCO** *(Snapdragon & Dimensity)* | Virtual A/B Dynamic (`super`, `mi_ext`, `cust`, `*_dlkm`) & A-only | Fastboot bundles, HyperOS / AOSP `payload.bin`, `.img` sets | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **OnePlus / Realme / OPPO** *(Unlocked bootloaders)* | Virtual A/B Dynamic (`super`, `my_product`, `my_stock`, `odm`, `vendor_dlkm`) | OxygenOS / ColorOS `payload.bin`, `.img` dumps, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **Motorola & Sony Xperia** | A/B & Virtual A/B Dynamic (`boot`, `init_boot`, `dtbo`, `super`) | Factory `.zip`, AOSP / Open Devices `payload.bin`, `.img`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **MediaTek Dimensity / Helio & Treble GSIs** | Dynamic (`preloader`, `lk`, `scp`, `tee`, `super`) & Legacy A-only | Custom ROM ports, `system.img` GSIs, `super_empty.img`, `.zip`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload |
| **Custom Recoveries** *(TWRP / OrangeFox / Lineage / PitchBlack)* | All A-only, A/B & Virtual A/B layouts | Magisk, KernelSU, GApps, AnyKernel3, OTA `.zip`s | Recovery ADB, ADB Sideload, OS ADB |

> Full chipset notes, partition phase tables, and exceptions (e.g., stock Samsung Download Mode) are detailed in [**Supported Devices & Custom ROM Partitions →**](docs/guides/SUPPORTED_DEVICES.md).

---

## Screenshots

<p align="center">
  <img src="docs/screenshots/flasher.png" alt="Flasher Wizard & Live Progress" /><br />
  <b>Flasher</b> — Guided 4-step ROM setup &amp; live flashing progress
</p>

<p align="center">
  <img src="docs/screenshots/partition.png" alt="Partition Flasher & OTA Extractor" /><br />
  <b>Partition</b> — Flash single <code>.img</code> files or pull root images out of ROM ZIPs
</p>

<p align="center">
  <img src="docs/screenshots/sideload.png" alt="ADB Sideload" /><br />
  <b>Sideload</b> — Install recovery ZIPs over ADB Sideload
</p>

<p align="center">
  <img src="docs/screenshots/tools.png" alt="Tools, Command Runner & Grab Device Logs" /><br />
  <b>Tools</b> — Command Runner, Reboot Controls, Slot switcher, Grab Device Logs &amp; Format Data
</p>

<p align="center">
  <img src="docs/screenshots/files.png" alt="Dual Host & Target Native File Browser (MTP & ADB)" /><br />
  <b>Files</b> — ZArchiver-style Host PC &amp; Target Phone explorer across OS File Transfer (MTP), Recovery ADB, and USB Debugging
</p>

---

## Build from Source

Requires **Python 3.12+** (Windows or Linux):

```bash
git clone https://github.com/devvsid/LeafFlasher-PC.git
cd LeafFlasher-PC

pip install -r requirements.txt
python scripts/download_platform_tools.py
python main.py
```

Package standalone executable:

```bash
python -m PyInstaller --noconfirm LeafFlasher.spec
```

*(On Windows, compile the setup wrapper around `dist\LeafFlasher.exe` using `csc.exe` on `installer\LeafFlasherSetup.cs`.)*

---

## Credits

- **[Leaf Flasher (Android)](https://github.com/devvsid/LeafFlasher)** (`Apache-2.0`) by `sid_imp` — Original Android USB OTG architecture, workflow, UI, and 35-language localizations
- **[Android SDK Platform-Tools & AOSP `libsparse` / `update_engine`](https://developer.android.com/tools/releases/platform-tools)** (`Apache-2.0`)
- **[samakshkambxj](https://github.com/samakshkambxj)** — Linux platform support & packaging
- **[otaripper](https://github.com/syedinsaf/otaripper)** (`syedinsaf`) & **[payload_dumper](https://github.com/vm03/payload_dumper)** (`vm03`) — OTA `payload.bin` extraction references
- **[nothing_flasher](https://github.com/spike0en/nothing_flasher)** (`spike0en`) — FastbootD logical-partition flashing references
- **[PySide6](https://www.qt.io/qt-for-python)** (`LGPL-3.0`), **[PyUSB](https://github.com/pyusb/pyusb)** (`BSD-3-Clause`), **[libusb](https://libusb.info/)** (`LGPL-2.1`), **[zstandard](https://github.com/indygreg/python-zstandard)** (`BSD-3-Clause`), **[protobuf](https://protobuf.dev/)** (`BSD-3-Clause`), **[cryptography](https://cryptography.io/)** (`Apache-2.0`/`BSD-3-Clause`), **[Pillow](https://python-pillow.org/)** (`HPND`), and **[Nunito](https://fonts.google.com/specimen/Nunito)** (`SIL OFL 1.1`)

---

## License & Support

Copyright © 2026 **sid_imp** — Licensed under the [**Apache License, Version 2.0**](LICENSE) (see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE)).

- **GitHub:** [@devvsid](https://github.com/devvsid)
- **Telegram Support Channel:** [@leafflashersupport](https://t.me/leafflashersupport)
