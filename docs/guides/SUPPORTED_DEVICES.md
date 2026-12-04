# Supported Devices & Custom ROM Partitions Matrix

**Most unlockable Android devices work seamlessly with Leaf Flasher across Android (USB OTG), Windows PC, and Linux PC.**

Leaf Flasher is built directly around standard **AOSP Fastboot**, **Userspace FastbootD**, **Virtual A/B Dynamic (`super`) layouts**, **OTA `payload.bin` unpacking**, **Legacy A-only partition layouts**, and **Recovery ADB / Sideload** — making it compatible with nearly any phone or tablet whose bootloader supports Fastboot or Recovery ADB.

---

## Navigation & All Guides

| Guide | Platform | Download |
| :--- | :--- | :--- |
| [**Android OTG Guide**](ANDROID_GUIDE.md) | Android Host Phone (`USB OTG`) | [Download Leaf Flasher APK](https://github.com/devvsid/LeafFlasher/releases/latest) |
| [**Windows PC Guide**](WINDOWS_GUIDE.md) | Windows 10 / 11 (x64) | [Download Windows Setup / Portable](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| [**Linux PC Guide**](LINUX_GUIDE.md) | Linux (`AppImage`, `.deb`, `.rpm`, `.tar.gz`) | [Download Linux Packages](https://github.com/devvsid/LeafFlasher-PC/releases/latest) |
| [**Supported Devices & Partitions**](SUPPORTED_DEVICES.md) | All Platforms | [You Are Here](SUPPORTED_DEVICES.md) |

---

## Supported Devices Table

| Brand / Device Series | Example Models & Chipsets | Partition Architecture | Custom ROM Format Support | Supported Leaf Flasher Modes | Notes & Requirements |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Google Pixel** | Pixel 4 / 5 / 6 / 7 / 8 / 9 series, Tablet, Fold (Snapdragon & Tensor) | A/B & Virtual A/B Dynamic (`super`, `boot`, `init_boot`, `vendor_kernel_boot`, `dtbo`, `vbmeta`) | Factory image `.zip`, OTA `payload.bin`, extracted `.img`s, Recovery OTA `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Automatically reloads `bootloader` / `radio` before OS partitions and switches cleanly to FastbootD. |
| **Nothing & CMF** | Phone (1), Phone (2), Phone (2a), Phone (2a) Plus, CMF Phone 1 | Virtual A/B Dynamic (`super`, `boot`, `init_boot`, `vendor_boot`, `*_dlkm`, `vbmeta`) | NothingOS / Custom ROM `payload.bin` `.zip`, unpacked folders, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Supports auto logical partition resizing, opposite-slot space recovery, and optional `super_empty.img`. |
| **Xiaomi / Redmi / POCO** | Xiaomi 11–15, POCO F/X/M series, Redmi Note series (Snapdragon & Dimensity) | Virtual A/B, A/B Dynamic (`super`, `cust`, `mi_ext`, `*_dlkm`), and Legacy A-only | Fastboot ROM archives, `payload.bin` custom ROMs, HyperOS / MIUI / AOSP `.img` folders, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Requires unlocked Mi Bootloader (`Mi Unlock`). Supports `preloader`, `lk`, `vendor_dlkm`, `odm_dlkm`, `mi_ext`. |
| **OnePlus** | OnePlus 6–13, Nord series, Ace / R series | A/B & Virtual A/B Dynamic (`super`, `my_*` logical partitions, `boot`, `init_boot`, `recovery`) | OxygenOS / ColorOS `payload.bin` OTAs, MSM/Fastboot `.img` dumps, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Automatically handles `my_product`, `my_stock`, `my_system`, `odm`, `vendor_dlkm`, and sparse chunking. |
| **Motorola** | Edge series, Moto G series, Razr (Snapdragon & MediaTek) | A/B & Virtual A/B Dynamic, Legacy A-only (older models) | Factory firmware folders, `payload.bin` ROM `.zip`s, GSI `.img`s, Recovery `.zip` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Unlocked Motorola bootloader required (`fastboot oem get_unlock_data`). |
| **MediaTek Devices (Generic / OEM)** | Dimensity & Helio devices (Infinix, Tecno, Nothing 2a, POCO X6/X7 Pro, Redmi Note 11–14 MTK, Motorola MTK) | A/B Dynamic (`super`, `lk`, `preloader`, `tee`, `scp`, `sspm`, `spmfw`, `mcf_ota`, `*_dlkm`) & A-only | Custom AOSP `payload.bin`, SP/Fastboot `.img` sets, GSI `.img`s, Recovery `.zip`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | **Windows:** If `Code 28` appears when entering FastbootD or Preloader appears, use **Fix USB Driver** in Leaf Flasher PC. |
| **Sony Xperia** | Xperia 1 / 5 / 10 series | A/B & Virtual A/B Dynamic (`boot`, `init_boot`, `vendor_boot`, `super` partitions) | AOSP Open Devices `.img`s, `payload.bin` custom ROMs, Recovery `.zip`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Standard open bootloader (`Allow OEM unlocking` + Sony unlock key). |
| **ASUS Zenfone / ROG** | Zenfone 8 / 9 / 10 / 11 Ultra, ROG Phone series (unlockable units) | A/B Dynamic (`super`, `boot`, `vendor_boot`, `dtbo`) | Raw/Fastboot `.img`s, `payload.bin` custom ROMs, Recovery `.zip`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Standard fastboot + FastbootD + Recovery Sideload. |
| **Fairphone & Pine / Custom AOSP** | Fairphone 3 / 4 / 5, Shiftphone, Volla, Reference Android boards | A/B & Virtual A/B Dynamic (`super`) | CalyxOS, LineageOS, /e/OS, Graphene-style `.zip` / `.img` packs, `payload.bin` | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Supports unslotted/slotted firmware + verified boot flags. |
| **Generic Project Treble / GSI Phones** | Any Treble-compliant Android 9–16 phone with unlocked bootloader (`system.img` / `system_ext`) | VNDK / A-only / A/B / Virtual A/B (`system`, `product`, `vbmeta`) | Generic System Images (`GSI` `.img`s), AOSP Ports, Custom Recoveries (`TWRP` / `OrangeFox`) | Bootloader, FastbootD, Recovery ADB, Sideload | Use Step 4 (**Disable dm-verity**) or **Disable AVB** on `vbmeta.img` when booting unsigned GSIs / Port ROMs. |
| **Realme / OPPO** *(Unlockable units)* | GT / Narzo / Number series with unlocked bootloader | Virtual A/B (`super`, `my_*`, `boot`, `init_boot`, `vendor_boot`) | Extracted firmware `.img`s, `payload.bin` custom ROMs, Recovery `.zip`s | Bootloader, FastbootD, OS ADB, Recovery ADB, Sideload | Models with Fastboot blocked by region/OEM cannot use Fastboot until unlocked via OEM method. |
| **Custom Recoveries (All Brands)** | TWRP, OrangeFox, PitchBlack, SHRP, Lineage Recovery, Pixel Recovery | Any (A-only, A/B, Virtual A/B) | GApps, Magisk, KernelSU, Custom ROM `.zip`s, AnyKernel3 `.zip`s | Recovery ADB, ADB Sideload, OS ADB | Works even if Fastboot is not used — ideal for Recovery `.zip` flashing and grabbing `/tmp/recovery.log`. |

> **Exceptions (Devices without AOSP Fastboot):** Stock **Samsung Galaxy** phones use Samsung **Odin / Download Mode** rather than AOSP Fastboot, so Bootloader/Fastboot flashing does not apply unless running an unlocked custom Recovery (`TWRP` / `Lineage Recovery`) in **ADB / Sideload** mode. **Locked-bootloader** devices also reject unsigned writes until bootloader unlock is performed.

---

## Custom ROM Partition Layouts Explained

Leaf Flasher classifies every image inside a ROM `.zip`, `payload.bin`, or folder automatically and flashes it in the exact safe phase:

### 1. Bootloader Phase Partitions *(Physical Hardware & Firmware)*
Flashed while connected in **Bootloader (`fastboot`)** before entering userspace FastbootD:
- **Core Boot & Kernel:** `boot`, `init_boot` *(Android 13+ GKI)*, `vendor_boot`, `vendor_kernel_boot`, `dtbo`, `recovery`, `vbmeta`, `vbmeta_system`, `vbmeta_vendor`, `vbmeta_odm`
- **Firmware / SoC Images:**
  - *MediaTek:* `preloader`, `lk`, `lk2`, `tee`, `scp`, `sspm`, `spmfw`, `gz`, `dpm`, `mcupm`, `mcf_ota`, `apusys`, `ccu`, `gpueb`, `vcp`, `pi_img`, `md1img`, `cam_vpu1`, `cam_vpu2`, `cam_vpu3`, `logo`
  - *Qualcomm / Tensor:* `bootloader`, `radio`, `modem`, `abl`, `xbl`, `xbl_config`, `tz`, `aop`, `dsp`, `hyp`, `devcfg`, `keymaster`, `featenabler`, `imagefv`, `uefisecapp`, `qupfw`, `shrm`, `cpucp`, `storsec`, `multiimgoem`

### 2. FastbootD Phase Partitions *(Dynamic Logical `super` Partitions)*
Leaf Flasher automatically runs `reboot fastboot`, cancels pending `snapshot-update` merges, deletes opposite-slot stale logical partitions if `super` runs out of space, resizes/creates logical targets, and flashes:
- **Standard Logical:** `system`, `system_ext`, `vendor`, `product`, `odm`, `system_dlkm`, `vendor_dlkm`, `odm_dlkm`
- **OEM Logical:** `mi_ext` *(Xiaomi)*, `my_product`, `my_stock`, `my_system`, `my_region`, `my_carrier`, `my_company`, `my_engineering`, `my_preload`, `my_bigball`, `my_manifest`, `my_heytap` *(OPPO / OnePlus / Realme)*
- **Super Reset:** `super` or `super_empty` (`wipe-super` + re-partitioning for custom ROM ports)

### 3. Legacy A-Only Devices *(Non-Dynamic)*
On older single-slot / non-dynamic devices where `is-userspace` and `super-partition-name` do not exist, Leaf Flasher automatically skips FastbootD switching and flashes unslotted partitions (`boot`, `recovery`, `system`, `vendor`, `userdata`) directly in **Bootloader** mode.

### 4. Recovery & Sideload Packages
- Any flashable `.zip` built for custom/AOSP recoveries (**LineageOS OTA**, **GApps**, **Magisk**, **KernelSU**, **AnyKernel3**, **microG**) is sent cleanly over **ADB Sideload** on Android, Windows, and Linux.
