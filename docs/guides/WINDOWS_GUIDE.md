# Leaf Flasher PC — Windows Guide

Flash Android ROMs, `payload.bin` OTAs, `.img` partitions, and ADB Sideload ZIPs from Windows 10 / 11 with bundled Google Platform Tools (`r34.0.5`), automatic WinUSB driver self-checkup, and zero command-line setup.

---

## Navigation & All Guides

| Guide | Platform | Download |
| :--- | :--- | :--- |
| [**Android OTG Guide**](ANDROID_GUIDE.md) | Android Host Phone (`USB OTG`) | [Download Leaf Flasher APK](https://github.com/devvsid/LeafFlasher/releases/latest) |
| [**Windows PC Guide**](WINDOWS_GUIDE.md) | Windows 10 / 11 (x64) | [Download Windows Setup / Portable](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| [**Linux PC Guide**](LINUX_GUIDE.md) | Linux (`AppImage`, `.deb`, `.rpm`, `.tar.gz`) | [Download Linux Packages](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| [**Supported Devices & Partitions**](SUPPORTED_DEVICES.md) | All Platforms | [Full Compatibility Matrix](SUPPORTED_DEVICES.md) |

---

## Compatibility Note

**Most unlockable Android devices are supported** on Leaf Flasher for Windows (`OS ADB`, `Recovery ADB`, `Recovery Sideload`, `Bootloader`, and `FastbootD`). See the [Supported Devices & Custom ROM Partitions Guide](SUPPORTED_DEVICES.md) for partition layouts and brand notes.

---

## Step-by-Step Guide (Connection to Flashing Done)

### 1. Download & Install Leaf Flasher PC
- Download either package from [**Leaf Flasher PC Releases**](https://github.com/devvsid/LeafFlasher-PC/releases/latest):
  - **Setup Installer (`LeafFlasher-PC-Setup-*-windows-x64.exe`)** — *(Recommended)* Creates Start Menu + Desktop shortcuts cleanly.
  - **Portable (`LeafFlasher-PC-*-windows-x64.exe`)** — Run directly without installation.
- **SmartScreen Notice:** If Microsoft Defender SmartScreen prompts *"Windows protected your PC"*, click **More info → Run anyway** (open-source releases are unsigned).

---

### 2. Automatic USB Driver Self-Checkup & Fix
Windows sometimes fails to load a WinUSB driver automatically when a phone switches between **Bootloader**, **FastbootD**, and **Recovery ADB** (showing **Code 28** or `Android` yellow triangle in Device Manager).

Leaf Flasher includes a built-in **USB Driver Self-Checkup**:
- If your phone connects without a Windows driver (Code 28), the sidebar card turns **amber** and displays **"Windows USB Driver Missing"**.
- Click the **"Fix USB Driver"** button right in the sidebar and accept the Windows **UAC** administrator prompt.
- Leaf Flasher installs its bundled universal Android WinUSB driver (`leaf_android_winusb.inf`, covering Bootloader, FastbootD, and ADB interfaces) and rescans USB devices automatically.
- *(Alternative)* If Windows Update offers **Optional Updates → Driver updates → LeMobile / Google Android Bootloader Interface**, installing that also resolves FastbootD Code 28.

---

### 3. Put Your Phone in the Right Mode & Connect
- Use a high-quality **USB data cable** plugged directly into a rear/motherboard USB port (avoid loose unpowered USB hubs).
- **ROM / Partition Flashing:** Boot phone to **Bootloader / Fastboot** (`Power + Volume Down` on most devices; unlocked bootloader required).
- **Sideloading ZIPs:** Boot phone to **Recovery → Apply update → Apply from ADB**.
- **Grabbing OS / Recovery Logs:** Plug in while booted into **Android OS** *(enable USB Debugging and tap Always Allow)* or **Custom Recovery ADB**.
- Confirm the sidebar shows **Bootloader Ready**, **Fastbootd Ready**, **ADB Sideload Ready**, **Recovery ADB Ready**, or **ADB Connected**.

---

### 4. Flash a Full ROM (`Flasher` Tab)
1. Click **ROM Archive / payload.bin** (supports `.zip`, `.7z`, `.tar`, `.tar.gz`/`.tgz`, `.tar.xz`/`.txz`, `.tar.bz2`, `.tar.zst`, `.gz`/`.xz`/`.bz2`/`.zst` including nested archives) or **ROM Folder**.
2. Leaf Flasher unpacks archives and `payload.bin` across multiple CPU threads and verifies every image automatically. Click **Files** anytime to toggle **✓ Flash / ✕ Skip** on any extracted partition.
3. Step through the 4 wizard stages (freely resize or maximize the window anytime):
   - **Boot (`1`):** Pick **Slot A** *(recommended)*, **Slot B**, or **A + B**, plus post-flash action (**Restart Phone**, **Bootloader**, or **Reboot Recovery**).
   - **Wipe (`2`):** Choose **Yes • Clean Flash** when switching ROMs (formats `userdata` + `metadata`) or **No • Dirty Flash** for same-ROM updates.
   - **Files (`3`):** *(Optional)* Attach custom `super_empty.img` or KernelSU / Magisk patched `boot.img` / `init_boot.img` (unrecognized `.img` names prompt you to choose the target partition). Optionally mark unused logical partitions to delete inside FastbootD for Port ROMs.
   - **Verity (`4`):** Pick **Keep Default** for standard ROMs, or **Yes** for custom GSIs / port ROMs needing disabled dm-verity.
4. Confirm everything on **Summary (`5`)** and click **Start Flashing**.
5. Clear non-panic hints above progress explain Bootloader firmware vs **FastbootD** dynamic partitions (`system`, `vendor`, `product`, `odm`, `*_dlkm`). Keep USB plugged in until complete.
6. If paused/failed, click **Continue Flashing** to resume safely inside the stopped phase (without re-flashing Bootloader), or use **Fix This Error** (**Auto-Free Space & Continue** / **Switch to FastbootD & Continue**). Upper **Success / Failed** banners auto-fade after 5 seconds, and clicking anywhere outside a popup dismisses it.
7. After flashing finishes cleanly, you can optionally delete the unpacked temporary folder to free disk space.

---

### 5. Single Partitions & OTA Image Extraction (`Partition` Tab)
- **Flash One Image:** Click **Pick .img File**, verify the auto-detected target (**boot**, **init_boot**, **recovery**, **vendor_boot**, **dtbo**, **vbmeta**, **super_empty** — click **Change** if needed), and click **Flash Partition**.
- **Extract Root Images from ZIP:** Click **Pick ROM .zip Archive** under **Extract 1 or more img from zip**, pick only `boot`/`init_boot`/`dtbo`, and extract to `~/Downloads/LeafFlasher/`.

---

### 6. ADB Sideload (`Sideload` Tab)
- Put your phone in **Recovery → Apply from ADB** (or click **Enter Sideload** if connected via Recovery ADB).
- Click **Pick .zip Package** (GApps, Magisk, OTA `.zip`, or recovery mod) and click **Start ADB Sideload**.

---

### 7. Command Runner & Grab Device Logs (`Tools` Tab)
- **Command Runner:** Type any `fastboot` or `adb` command, attach `.img`/`.zip` files via the paperclip button, and click **Run** (or press **Enter**).
- **Reboot Controls / Slot Switcher:** Reboot straight to **System**, **Bootloader**, **Fastbootd**, or **Recovery**, or switch active **Slot A / Slot B**.
- **Grab Device Logs:** Connect in **OS ADB**, **Recovery ADB**, **Bootloader**, or **FastbootD** and click **Grab Logs** to export a full debugging ZIP archive (`logcat.log`, `dmesg.log`, `last_boot.log`, `recovery.log`, `props.log`, `ps.log`, `mount.log`, `df.log`, `lsof.log`, `lsmod.log`, `selinux.log`, `tombstones/`, `block_devices.log`, `blkid.log`, `fs_errors.log`, `kernel_issues.log`, `init_status.log`, `crashdumps.log`, `getvar:all`, `oem dmesg`, and USB driver health) into `~/Downloads/LeafFlasher/logs/`.
- **Format Data:** Emergency wipe of `userdata`, `metadata`, and `cache`.
