# Leaf Flasher — Android USB OTG Guide (Phone-to-Phone)

Flash Android ROMs, `payload.bin` OTAs, `.img` partitions, and Recovery `.zip` packages directly from one Android phone to another over a USB OTG cable — no PC required.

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

**Most unlockable Android devices are supported** on Leaf Flasher for Android (`OS ADB`, `Recovery ADB`, `Recovery Sideload`, `Bootloader`, and `FastbootD`). Check the [Supported Devices & Custom ROM Partitions Guide](SUPPORTED_DEVICES.md) for your device family and partition layout.

---

## Step-by-Step Guide (Connection to Flashing Done)

### 1. What You Need
- **Host Phone:** Android 7.0+ (API 24+) with USB OTG / USB Host support.
- **Target Phone:** Any unlockable Android phone (bootloader unlocked for Fastboot/FastbootD; or custom/stock Recovery for ADB Sideload).
- **Cable:** A reliable USB-C to USB-C **data cable** or USB OTG adapter + data cable.
- **ROM / Image Files:** Downloaded to Internal Storage, SD Card, or a USB OTG drive attached to the host phone.

---

### 2. Install Leaf Flasher on Your Host Phone
- Download the latest signed APK from [**Leaf Flasher Releases**](https://github.com/devvsid/LeafFlasher/releases/latest).
- *(Optional)* Install via [**Obtainium**](https://apps.obtainium.imranr.dev/redirect?r=obtainium://app/%7B%22id%22%3A%22com.sid_imp.leaf%22%2C%22url%22%3A%22https%3A%2F%2Fgithub.com%2Fdevvsid%2FLeafFlasher%22%2C%22author%22%3A%22sid_imp%22%2C%22name%22%3A%22Leaf%20Flasher%22%7D) for automatic updates.
- Grant file access when prompted so the app can read ROM `.zip` / `.img` files and save extracted images and logs to `Downloads/LeafFlasher`.

---

### 3. Put the Target Phone in the Right Mode & Connect
- **For ROM & Partition Flashing:** Boot target phone into **Bootloader / Fastboot** (`Power + Volume Down`, varies by brand).
- **For Sideloading GApps / Magisk / OTA ZIPs:** Boot target phone into **Recovery → Apply update → Apply from ADB**.
- **For Collecting Logs or Rebooting:** You can also plug in while booted in **Android OS** *(enable USB Debugging and tap Always Allow)* or **Custom Recovery ADB**.
- Plug the USB OTG cable between both phones and tap **OK** on Android's **"Allow Leaf Flasher to access USB device?"** prompt.
- Check the top **Status Card**:
  - **Green (`Bootloader Ready` / `Fastbootd Ready` / `ADB Connected` / `Recovery ADB Ready`)** → Ready.
  - **Blue (`ADB Sideload Ready`)** → Ready for ZIP sideloading.
  - Tap the **Refresh (`↻`)** button in the top-right header if it does not update immediately.

---

### 4. Option A — Flash a Full ROM (`Flasher` Tab)
- Open the **Flasher** tab and tap **Choose ROM**.
- Pick your ROM package (`.zip`, `.7z`, `.tar`, `.tar.gz`/`.tgz`, `.tar.xz`/`.txz`, `.tar.bz2`, `.tar.zst`, `.gz`/`.xz`/`.bz2`/`.zst` — including nested archives inside archives!), standalone `payload.bin`, or extracted ROM folder.
- Wait for automatic extraction and image indexing (**Files** button turns emerald green; tap **Files** anytime to toggle **Flash ✓ / Skipped** on individual images).
- Complete the **4-Step Wizard**:
  1. **Boot & Restart:** Choose **Slot A** *(recommended)*, **Slot B**, or **A + B**, and whether to **Restart Phone**, go to **Bootloader**, or **Reboot Recovery** when finished.
  2. **Erase Data:** Pick **Yes • Clean Flash** when switching ROMs (wipes `userdata` + `metadata`), or **No • Dirty Flash** when updating the same ROM.
  3. **Extra Files & Port Cleanup:** *(Optional)* Attach `super_empty.img` or a rooted **Magisk / KernelSU** `boot.img` / `init_boot.img` (unrecognized `.img` filenames automatically ask you which partition to flash them to). Optionally select unused logical partitions (`product`, `system_ext`, `odm`, `mi_ext`, etc.) to delete in FastbootD for Port ROM space.
  4. **dm-verity:** Keep **Keep Default** for normal ROMs, or select **Yes** to pass `--disable-verity --disable-verification` for GSIs and port ROMs.
- Review your choices on **Step 5 (Summary)** and tap **Start Flashing**.
- Live hints above the progress bar remind you not to unplug USB and explain Bootloader → **FastbootD** screen switches so you never panic during dynamic partition flashing.
- If stopped or an error occurs (such as out of `super` space), use the **Fix This Error** suggestion (**Auto-Free Logical Space & Continue** or **Switch to FastbootD & Continue**) or tap **Continue Flashing** to resume safely within the current phase (no unnecessary Bootloader re-flashes).
- A high-visibility upper **Success / Failed** banner appears across tabs and automatically fades out after 5 seconds. Tap anywhere outside popups to dismiss them.

---

### 5. Option B — Flash Single `.img` or Extract Root Images (`Partition` Tab)
- **Flash One Image:**
  - Open **Partition**, pick your `.img` file (`boot.img`, `init_boot.img`, `recovery.img`, `vendor_boot.img`, `dtbo.img`, `vbmeta.img`, `super_empty.img`).
  - Leaf Flasher auto-guesses the partition name; tap **Change** if you need a custom target.
  - *(Optional)* Enable **Disable AVB** if flashing patched `vbmeta.img`.
  - Tap **Start Flashing**.
- **Extract 1 or More `.img` from ROM `.zip` / `payload.bin`:**
  - Tap **Extract 1 or more img from zip**, pick the ROM package, check `boot` / `init_boot` / `vendor_boot` / `dtbo`, and extract straight to `Downloads/LeafFlasher` for KernelSU/Magisk patching.

---

### 6. Option C — ADB Sideload (`Sideload` Tab)
- Switch the target phone into **Recovery → Apply from ADB** (or use **Enter Sideload** if connected via Recovery ADB).
- Pick your recovery `.zip` package (GApps, Magisk, OTA update, or custom ZIP mod).
- Tap **Start ADB Sideload** and wait for **100%** completion on both phones.

---

### 7. Grab Full Debug Logs & Extra Tools (`Tools` Tab)
- Open the **Tools** tab for:
  - **Command Runner:** Run any custom `fastboot` or `adb shell` command, and attach `.img`/`.zip` files directly from your storage.
  - **Reboot Controls:** One-tap reboot to **System**, **Bootloader**, **Fastbootd**, or **Recovery**.
  - **Set Active Slot:** Switch between **Slot A** and **Slot B** on A/B devices.
  - **Grab Device Logs:** Connect in **OS ADB**, **Recovery ADB**, **Bootloader**, or **FastbootD** and tap **Grab Logs** to save a complete `.zip` bundle (`logcat`, `dmesg`, `last_boot`, `recovery.log`, `props`, `ps`, `mount`, `df`, `lsof`, `lsmod`, `selinux`, `tombstones`, `block_devices`, `blkid`, `fs_errors`, `kernel_issues`, `init_status`, `crashdumps`, `getvar:all`, `oem dmesg`) to `Downloads/LeafFlasher/logs/` with one-tap **Share ZIP**.
  - **Format Data:** Emergency wipe for `userdata`, `metadata`, and `cache` in Bootloader mode.
