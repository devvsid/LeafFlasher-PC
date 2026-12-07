# Leaf Flasher PC — Linux Guide

Flash Android ROMs, `payload.bin` OTAs, `.img` partitions, and ADB Sideload ZIPs on Linux (`AppImage`, `.deb`, `.rpm`, and portable `.tar.gz`) with bundled Google Platform Tools (`r34.0.5`) — zero external driver installers required.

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

**Most unlockable Android devices are supported** on Leaf Flasher for Linux (`OS ADB`, `Recovery ADB`, `Recovery Sideload`, `Bootloader`, and `FastbootD`). See the [Supported Devices & Custom ROM Partitions Guide](SUPPORTED_DEVICES.md) for partition layouts and brand details.

---

## Step-by-Step Guide (Connection to Flashing Done)

### 1. Download & Install Leaf Flasher PC on Linux
Download the format matching your distro from [**Leaf Flasher PC Releases**](https://github.com/devvsid/LeafFlasher-PC/releases/latest):

- **AppImage (Any Distro):**
  ```bash
  chmod +x LeafFlasher-PC-*-x86_64.AppImage
  ./LeafFlasher-PC-*-x86_64.AppImage
  ```
- **Debian / Ubuntu / Mint (`.deb`):**
  ```bash
  sudo apt install ./LeafFlasher-PC-*-linux-amd64.deb
  ```
- **Fedora / RHEL / openSUSE (`.rpm`):**
  ```bash
  sudo dnf install ./LeafFlasher-PC-*-linux-x86_64.rpm
  ```
- **Portable Binary (`.tar.gz`):**
  ```bash
  tar -xzf LeafFlasher-PC-*-linux-x86_64.tar.gz
  ./LeafFlasher-PC/LeafFlasher
  ```

---

### 2. Configure USB `udev` Rules (One-Time Setup)
Linux kernels already include WinUSB/libusb support natively — you only need non-root USB permission (`udev` rules):

```bash
# Arch / Ubuntu / Debian / Fedora quick package (if available):
sudo apt install android-sdk-platform-tools-common   # Debian / Ubuntu

# Or add universal Fastboot & ADB rules manually:
sudo tee /etc/udev/rules.d/51-android.rules > /dev/null <<'EOF'
SUBSYSTEM=="usb", ATTR{idVendor}=="18d1", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="0e8d", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="2717", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="2a70", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="2b0e", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="05c6", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="22b8", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="0fce", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ATTR{idVendor}=="04e8", MODE="0666", GROUP="plugdev"
SUBSYSTEM=="usb", ENV{ID_MM_DEVICE_IGNORE}="1"
EOF
sudo udevadm control --reload-rules && sudo udevadm trigger
```
Unplug and replug your phone after reloading `udev`.

---

### 3. Connect Your Phone in the Required Mode
- **ROM / Partition Flashing:** Reboot target phone to **Bootloader / Fastboot** (`Power + Volume Down`; unlocked bootloader required).
- **Recovery Sideload:** Boot target phone to **Recovery → Apply update → Apply from ADB**.
- **Debugging / OS & Recovery Logs:** Connect while booted in **Android OS** *(USB Debugging enabled & trusted)* or **Recovery ADB**.
- Verify the green/cyan status pill in Leaf Flasher (`Bootloader Ready`, `Fastbootd Ready`, `ADB Sideload Ready`, `Recovery ADB Ready`, or `ADB Connected`).

---

### 4. Flash a Full ROM (`Flasher` Tab)
1. Click **ROM Archive / payload.bin** (supports `.zip`, `.7z`, `.tar`, `.tar.gz`/`.tgz`, `.tar.xz`/`.txz`, `.tar.bz2`, `.tar.zst`, `.gz`/`.xz`/`.bz2`/`.zst` including nested archives) or **ROM Folder**.
2. Wait for automatic multi-core `payload.bin` / archive unpacking and SHA verification. Click **Files** anytime to toggle **✓ Flash / ✕ Skip** per partition.
3. Step through the 4 wizard cards (window resizes & maximizes freely across Linux desktop environments):
   - **Boot (`1`):** Select **Slot A** *(recommended)*, **Slot B**, or **A + B**, plus reboot target (**Restart Phone**, **Bootloader**, or **Reboot Recovery**).
   - **Wipe (`2`):** Choose **Yes • Clean Flash** when changing ROMs, or **No • Dirty Flash** for same-ROM updates.
   - **Files (`3`):** *(Optional)* Attach `super_empty.img` or a patched Magisk / KernelSU `boot.img` / `init_boot.img` (unrecognized filenames prompt you to pick the partition), or choose unused Port ROM logical partitions to remove in FastbootD.
   - **Verity (`4`):** Keep **Default** unless a GSI or port ROM requires disabling `dm-verity`.
4. Review choices on **Summary (`5`)** and click **Start Flashing**.
5. Non-panic hints explain Bootloader vs **FastbootD** screen switches; if a failure happens, 1-click **Fix This Error** helpers clean logical space or switch to FastbootD cleanly. Upper banners automatically fade after 5 seconds and popups dismiss when clicking anywhere outside.

---

### 5. Single Partitions & OTA Image Extraction (`Partition` Tab)
- **Flash One Image:** Choose `.img` (`boot.img`, `init_boot.img`, `recovery.img`, `vendor_boot.img`, `dtbo.img`, `vbmeta.img`, `super_empty.img`), verify or change partition target, and click **Flash Partition**.
- **Extract Root Images:** Use **Pick ROM .zip Archive** under **Extract 1 or more img from zip** to save `boot.img` / `init_boot.img` / `dtbo.img` into `~/Downloads/LeafFlasher/`.

---

### 6. ADB Sideload (`Sideload` Tab)
- Enter **Recovery → Apply from ADB** on the phone, pick your GApps / Magisk / OTA `.zip`, and click **Start ADB Sideload**.

---

### 7. Command Runner & Full Diagnostic Log Capture (`Tools` Tab)
- **Command Runner:** Run `fastboot` or `adb` commands directly, with file attach support and live expanding output.
- **Reboot Controls & Active Slot:** One-click reboot to **System**, **Bootloader**, **Fastbootd**, or **Recovery**, and **Slot A / Slot B** switching.
- **Grab Device Logs:** Capture a full compressed ZIP log bundle (`logcat.log`, `dmesg.log`, `last_boot.log`, `recovery.log`, `props.log`, `ps.log`, `mount.log`, `df.log`, `lsof.log`, `lsmod.log`, `selinux.log`, `tombstones/`, `block_devices.log`, `blkid.log`, `fs_errors.log`, `kernel_issues.log`, `init_status.log`, `crashdumps.log`, `getvar:all`, `oem dmesg`) across **OS ADB**, **Recovery ADB**, **Bootloader**, and **FastbootD** into `~/Downloads/LeafFlasher/logs/`.
- **Format Data:** Emergency `userdata` + `metadata` + `cache` erase in Bootloader mode.
