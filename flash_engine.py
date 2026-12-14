import os
import re
import shlex
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from payload_dumper import classify_category, normalize_stem
from pt_bridge import (
    fastboot_command,
    fastboot_flash_file,
    fastboot_getvar,
    fastboot_getvars,
    run_tool,
)
from usb_transport import DeviceInfo, DeviceMode

LOGICAL_PARTITIONS = {
    "system", "vendor", "product", "system_ext", "odm",
    "system_dlkm", "vendor_dlkm", "odm_dlkm",
    "mi_ext", "odm_ext", "oem_dlkm", "vendor_custom",
    "my_product", "my_stock", "my_heytap", "my_bigball",
    "my_manifest", "my_region", "my_company", "my_carrier",
    "my_engineering", "my_preload", "my_version", "my_custom", "special_preload",
    "super", "super_empty"
}

SINGLE_SLOT_ONLY = {
    "userdata", "metadata", "cache", "super", "super_empty",
    "persist", "cust", "splash", "misc", "frp",
}

CORE_ORDER = [
    # Google Pixel bootloader/baseband first
    "bootloader", "radio",
    # Qualcomm early boot & firmware (Nothing / OnePlus / Xiaomi / Motorola / Sony)
    "xbl", "xbl_config", "xbl_ramdump", "abl", "aop", "aop_config", "tz", "hyp",
    "keymaster", "devcfg", "featenabler", "shrm", "qupfw", "uefi", "uefisecapp",
    "cpucp", "cpucp_dtb", "dsp", "bluetooth", "modem", "imagefv",
    "multiimgoem", "multiimgqti", "pdp", "pdp_unbacked", "spunvm", "vm-bootsys", "pvmfw",
    # AOSP & MediaTek core/firmware
    "boot", "dtbo", "init_boot", "vendor_boot", "vendor_kernel_boot", "recovery",
    "apusys", "ccu", "connsys_bt", "connsys_gnss", "connsys_wifi", "dpm",
    "gpueb", "gz", "lk", "logo", "mcf_ota", "mcupm", "pi_img",
    "scp", "spmfw", "sspm", "tee", "vcp",
    "vbmeta", "preloader", "vbmeta_system", "vbmeta_vendor"
]
VBMETA_ORDER = []
LOGICAL_ORDER = [
    "odm_dlkm", "odm_ext", "odm", "vendor_dlkm", "oem_dlkm", "vendor_custom",
    "product", "vendor", "system_dlkm", "system_ext", "mi_ext",
    "my_product", "my_stock", "my_heytap", "my_bigball", "my_manifest",
    "my_region", "my_company", "my_carrier", "my_engineering", "my_preload",
    "my_version", "my_custom", "special_preload", "system"
]

COMMON_PARTITIONS = [
    "super_empty", "boot", "init_boot", "vendor_boot", "vendor_kernel_boot", "recovery",
    "dtbo", "vbmeta_system", "vbmeta_vendor", "vbmeta", "pvmfw",
    "bootloader", "radio", "xbl", "xbl_config", "abl", "aop", "tz", "hyp",
    "modem", "dsp", "keymaster", "devcfg", "bluetooth", "uefi", "uefisecapp",
    "preloader", "lk", "tee", "scp", "logo",
    "super", "system_dlkm", "vendor_dlkm", "odm_dlkm", "system_ext",
    "system", "vendor", "product", "odm", "mi_ext", "my_product", "my_stock",
    "userdata", "metadata", "cache", "persist", "cust"
]


@dataclass
class RomPartitionItem:
    stem: str
    file_path: str
    size_bytes: int
    category: str
    flash_in_fastbootd: bool


@dataclass
class ExtraOverride:
    file_path: str
    target_stem: str


@dataclass
class FlashPlanOptions:
    slot_mode: str = "a"  # "a", "b", "ab"
    reboot_after: str = "system"  # "system", "bootloader", "recovery"
    wipe_data: bool = False
    extra_files: List[ExtraOverride] = field(default_factory=list)
    disable_verity: bool = False
    excluded_stems: set = field(default_factory=set)
    delete_logical_partitions: List[str] = field(default_factory=list)


COMMON_DELETABLE_LOGICAL_PARTITIONS = [
    "product", "system_ext", "odm", "odm_dlkm", "vendor_dlkm",
    "system_dlkm", "mi_ext", "my_product", "my_heytap",
    "my_stock", "my_preload", "my_bigball", "my_carrier", "my_region",
]


def is_known_partition_filename(filename: str) -> bool:
    stem = normalize_stem(filename)
    if not stem:
        return False
    known_pool = set(COMMON_PARTITIONS) | set(CORE_ORDER) | set(LOGICAL_ORDER) | LOGICAL_PARTITIONS | SINGLE_SLOT_ONLY
    if stem in known_pool or stem.startswith("vbmeta_") or stem.startswith("my_") or stem.startswith("preloader"):
        return True
    for known in known_pool:
        if stem.startswith(known + "_"):
            return True
    return False


def guess_partition_from_filename(filename: str) -> str:
    stem = normalize_stem(filename)
    if stem == "super_empty" or "super_empty" in stem:
        return "super_empty"
    for known in sorted(COMMON_PARTITIONS, key=len, reverse=True):
        if stem == known or stem.startswith(known + "_"):
            return known
    return stem or "boot"


def index_rom_folder(folder_path: str) -> List[RomPartitionItem]:
    items: List[RomPartitionItem] = []
    seen: Dict[str, RomPartitionItem] = {}
    for root, _, files in os.walk(folder_path):
        for f in files:
            low = f.lower()
            if not low.endswith((".img", ".bin", ".raw")):
                continue
            if low in ("payload.bin", "metadata.pb"):
                continue
            full = os.path.join(root, f)
            stem = normalize_stem(f)
            if not stem:
                continue
            if stem == "preloader_raw" or stem.startswith("preloader"):
                stem = "preloader"
            cat = classify_category(stem)
            in_fastbootd = (
                stem in LOGICAL_PARTITIONS
                or stem.endswith("_dlkm")
                or stem.startswith("my_")
            )
            item = RomPartitionItem(
                stem=stem,
                file_path=full,
                size_bytes=os.path.getsize(full),
                category=cat,
                flash_in_fastbootd=in_fastbootd,
            )
            if stem not in seen:
                seen[stem] = item
                items.append(item)

    order_map = {"Core": 0, "VBMeta": 1, "Firmware": 2, "Super Wipe": 3, "Logical": 4}
    items.sort(key=lambda x: (order_map.get(x.category, 5), x.stem))
    return items


def _wait_for_fastboot(
    expected_fastbootd: Optional[bool],
    timeout_sec: float = 45.0,
    log_cb: Optional[Callable[[str], None]] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> Tuple[DeviceInfo, Dict[str, str]]:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if cancel_flag and cancel_flag():
            raise InterruptedError("Flashing cancelled while waiting for device")
        rc, out = run_tool("fastboot", ["devices"], timeout=2.5, cancel_flag=cancel_flag, abort_waiting_sec=0)
        has_fb = any("fastboot" in ln.lower() for ln in out.splitlines() if ln.strip())
        if rc == 0 and has_fb:
            vmap = fastboot_getvars(cancel_flag=cancel_flag)
            userspace = vmap.get("is-userspace", "").lower() == "yes"
            if expected_fastbootd is None or userspace == expected_fastbootd:
                mdl_raw = vmap.get("max-download-size", "")
                max_dl = 256 * 1024 * 1024
                if mdl_raw:
                    try:
                        max_dl = int(mdl_raw, 16) if mdl_raw.startswith("0x") else int(mdl_raw)
                    except Exception:
                        pass
                info = DeviceInfo(
                    product=vmap.get("product", "") or "Unknown",
                    current_slot=vmap.get("current-slot", ""),
                    is_userspace=userspace,
                    max_download_size=max_dl,
                    unlocked=vmap.get("unlocked", ""),
                )
                return info, vmap
        time.sleep(0.75)
    mode_name = "FastbootD" if expected_fastbootd else "Bootloader"
    if expected_fastbootd:
        try:
            import driver_check
            rep = driver_check.check_usb_drivers()
            if not rep.ok and rep.issue_type == "missing_driver":
                raise TimeoutError(
                    f"Timed out waiting for FastbootD — Windows is missing the WinUSB driver ({rep.details}). "
                    "Click 'Fix USB Driver' in the sidebar and retry."
                )
        except TimeoutError:
            raise
        except Exception:
            pass
    raise TimeoutError(f"Timed out waiting for device to reconnect in {mode_name}")


def _compute_target_partition_size(file_path: str) -> int:
    """Matches Android SparseChunkHelper.computeTargetPartitionSize."""
    raw_size = os.path.getsize(file_path)
    try:
        with open(file_path, "rb") as f:
            hdr = f.read(28)
        if len(hdr) >= 28:
            magic, maj, min_, file_hdr_sz, chunk_hdr_sz, blk_sz, total_blks, _, _ = struct.unpack("<IHHHHIIII", hdr)
            if magic == 0xED26FF3A and blk_sz > 0 and total_blks > 0:
                return blk_sz * total_blks
    except Exception:
        pass
    return raw_size


def _prepare_logical_partition(
    target_part: str,
    target_size: int,
    active_slot: str,
    log_cb: Callable[[str], None],
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
):
    """Prepares dynamic logical partitions in FastbootD via resize/create/delete commands."""
    opp_slot = "b" if active_slot == "a" else "a"
    fastboot_command(["snapshot-update", "cancel"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    ok, msg = fastboot_command(
        ["resize-logical-partition", target_part, str(target_size)],
        timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag,
    )
    if ok:
        return
    low = msg.lower()
    if any(k in low for k in ("not found", "does not exist", "no such", "unknown partition", "failed to find")):
        ok2, msg2 = fastboot_command(
            ["create-logical-partition", target_part, str(target_size)],
            timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag,
        )
        if not ok2 and any(k in msg2.lower() for k in ("no space", "not enough space")):
            for lstem in LOGICAL_ORDER:
                fastboot_command(["delete-logical-partition", f"{lstem}_{opp_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            ok2, msg2 = fastboot_command(
                ["create-logical-partition", target_part, str(target_size)],
                timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag,
            )
        if not ok2:
            raise RuntimeError(f"Failed creating {target_part}: {msg2}")
    elif any(k in low for k in ("no space", "not enough space")):
        for lstem in LOGICAL_ORDER:
            fastboot_command(["delete-logical-partition", f"{lstem}_{opp_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        ok2, msg2 = fastboot_command(
            ["resize-logical-partition", target_part, str(target_size)],
            timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag,
        )
        if not ok2:
            fastboot_command(["delete-logical-partition", target_part], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            ok2, msg2 = fastboot_command(
                ["create-logical-partition", target_part, str(target_size)],
                timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag,
            )
        if not ok2:
            raise RuntimeError(f"Failed resizing {target_part}: {msg2}")
    else:
        raise RuntimeError(f"Failed sizing {target_part}: {msg}")


def _wipe_super_fastbootd(
    file_path: str,
    log_cb: Callable[[str], None],
    progress_cb: Optional[Callable[[int, int], None]] = None,
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Wipes and resets super partition metadata in FastbootD."""
    fastboot_command(["snapshot-update", "cancel"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    size = max(1, os.path.getsize(file_path))
    ok, msg = fastboot_command(["wipe-super", file_path], timeout=60.0, log_cb=log_cb, proc_holder=proc_holder, cancel_flag=cancel_flag)
    if ok:
        if progress_cb:
            progress_cb(size, size)
        log_cb("✓ Super partition wiped (wipe-super)")
        return True, "OK"
    if "lock" in msg.lower() or "not allowed" in msg.lower():
        return False, msg

    ok2, msg2 = fastboot_flash_file("super", file_path, log_cb=log_cb, progress_cb=progress_cb, proc_holder=proc_holder, cancel_flag=cancel_flag)
    if ok2:
        log_cb("✓ Super partition flashed (super_empty)")
        return True, "OK"

    log_cb("• wipe-super fallback: resetting logical partitions in FastbootD…")
    for lp in LOGICAL_ORDER:
        for s in ("a", "b"):
            fastboot_command(["delete-logical-partition", f"{lp}_{s}-cow"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            fastboot_command(["delete-logical-partition", f"{lp}_{s}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            fastboot_command(["create-logical-partition", f"{lp}_{s}", "1"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    return True, "OK"


def merge_rom_items_with_overrides(
    rom_items: List[RomPartitionItem],
    options: FlashPlanOptions,
) -> Dict[str, RomPartitionItem]:
    excluded = {s.lower().strip() for s in (options.excluded_stems or set()) if s}
    item_map: Dict[str, RomPartitionItem] = {i.stem: i for i in rom_items if i.stem.lower() not in excluded}
    for ov in options.extra_files:
        stem = ov.target_stem
        if stem == "super_empty" or "super_empty" in os.path.basename(ov.file_path).lower():
            stem = "super_empty"
        if stem.lower() in excluded:
            continue
        item_map[stem] = RomPartitionItem(
            stem=stem,
            file_path=ov.file_path,
            size_bytes=os.path.getsize(ov.file_path) if os.path.isfile(ov.file_path) else 0,
            category=classify_category(stem),
            flash_in_fastbootd=(stem in LOGICAL_PARTITIONS or stem.endswith("_dlkm") or stem.startswith("my_")),
        )
    return item_map


def plan_rom_flash_steps(
    item_map: Dict[str, RomPartitionItem],
    options: FlashPlanOptions,
    legacy_non_dynamic: bool = False,
    is_ab: bool = True,
    slotted_override: Optional[Dict[str, bool]] = None,
) -> Tuple[List[RomPartitionItem], List[Tuple[str, RomPartitionItem, bool, bool]]]:
    """Builds the ordered (target_partition, item, need_fastbootd, is_wipe_super) list."""
    active_slot = "b" if options.slot_mode == "b" else "a"
    target_slots = ["a", "b"] if (is_ab and options.slot_mode == "ab") else ([active_slot] if is_ab else [""])

    all_items = list(item_map.values())
    fastbootd_items = [i for i in all_items if i.flash_in_fastbootd]
    bootloader_items = [i for i in all_items if not i.flash_in_fastbootd]
    if legacy_non_dynamic and fastbootd_items:
        bootloader_items.extend(fastbootd_items)
        fastbootd_items = []

    bl_map = {i.stem: i for i in bootloader_items}
    ordered_bl: List[RomPartitionItem] = []
    seen_bl = set()
    for s in CORE_ORDER + VBMETA_ORDER:
        if s in bl_map and s not in seen_bl:
            ordered_bl.append(bl_map[s])
            seen_bl.add(s)
    for it in bootloader_items:
        if it.stem not in seen_bl:
            ordered_bl.append(it)
            seen_bl.add(it.stem)

    def _has_slot(stem: str) -> bool:
        if not is_ab or stem in SINGLE_SLOT_ONLY:
            return False
        if slotted_override is not None and stem in slotted_override:
            return slotted_override[stem]
        return True

    steps: List[Tuple[str, RomPartitionItem, bool, bool]] = []
    for it in ordered_bl:
        if not _has_slot(it.stem):
            steps.append((it.stem, it, False, False))
        elif it.stem == "preloader":
            steps.append((f"preloader_{active_slot}", it, False, False))
        elif len(target_slots) == 2:
            for s in target_slots:
                steps.append((f"{it.stem}_{s}", it, False, False))
        else:
            steps.append((f"{it.stem}_{active_slot}", it, False, False))

    fd_map = {i.stem: i for i in fastbootd_items}
    if "super_empty" in fd_map and "super" not in fd_map:
        steps.append(("super_empty", fd_map["super_empty"], True, True))
    if "super" in fd_map:
        steps.append(("super", fd_map["super"], True, False))
    else:
        seen_fd = {"super_empty", "super"}
        for s in LOGICAL_ORDER:
            if s in fd_map:
                tgt = f"{s}_{active_slot}" if is_ab else s
                steps.append((tgt, fd_map[s], True, False))
                seen_fd.add(s)
        for it in fastbootd_items:
            if it.stem not in seen_fd:
                tgt = f"{it.stem}_{active_slot}" if is_ab else it.stem
                steps.append((tgt, it, True, False))
    return ordered_bl, steps


def auto_free_logical_space(
    rom_items: List[RomPartitionItem],
    options: FlashPlanOptions,
    log_cb: Callable[[str], None],
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Delete unused/opposite-slot logical partitions inside FastbootD to free space in super."""
    if proc_holder is None:
        proc_holder = [None]
    info, _ = _wait_for_fastboot(expected_fastbootd=None, timeout_sec=10.0, log_cb=log_cb, cancel_flag=cancel_flag)
    if not info.is_userspace:
        log_cb("↻ Rebooting device to FastbootD to free dynamic partition space…")
        fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        time.sleep(2.0)
        info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
        if not info.is_userspace:
            return False, "Could not enter FastbootD mode"

    active_slot = "b" if options.slot_mode == "b" else "a"
    opp_slot = "a" if active_slot == "b" else "b"
    item_map = merge_rom_items_with_overrides(rom_items, options)
    present_stems = {s.lower() for s in item_map.keys()}

    fastboot_command(["snapshot-update", "cancel"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    for lstem in ("system", "system_ext", "product", "vendor", "vendor_dlkm", "odm_dlkm", "odm", "system_dlkm"):
        fastboot_command(["delete-logical-partition", f"{lstem}_{opp_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)

    for unused in COMMON_DELETABLE_LOGICAL_PARTITIONS:
        if unused not in present_stems:
            fastboot_command(["delete-logical-partition", f"{unused}_{active_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            fastboot_command(["delete-logical-partition", f"{unused}_{opp_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            fastboot_command(["delete-logical-partition", unused], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)

    log_cb("✓ Dynamic logical space freed inside FastbootD")
    return True, "OK"


def execute_rom_flash(
    rom_items: List[RomPartitionItem],
    options: FlashPlanOptions,
    log_cb: Callable[[str], None],
    progress_cb: Callable[[int, int, str, int, int], None],
    pause_flag: Callable[[], bool],
    cancel_flag: Callable[[], bool],
    proc_holder: Optional[list] = None,
    status_cb: Optional[Callable[[DeviceMode, Optional[DeviceInfo]], None]] = None,
    failure_info_out: Optional[dict] = None,
):
    # Apply extra overrides & exclusions
    item_map = merge_rom_items_with_overrides(rom_items, options)

    all_items = list(item_map.values())
    if not all_items:
        raise ValueError("No partition images found to flash (check image exclusions)")
    for it in all_items:
        if not os.path.isfile(it.file_path) or os.path.getsize(it.file_path) <= 0:
            raise FileNotFoundError(f"Missing or empty partition image: {it.file_path}")
    log_cb(f"✓ Verified {len(all_items)} partition image(s) before flashing (platform-tools 34.0.5)")

    info, vmap = _wait_for_fastboot(expected_fastbootd=None, timeout_sec=10.0, log_cb=log_cb, cancel_flag=cancel_flag)
    if proc_holder is None:
        proc_holder = [None]
    if status_cb:
        status_cb(DeviceMode.FASTBOOTD if info.is_userspace else DeviceMode.BOOTLOADER, info)

    active_slot = "b" if options.slot_mode == "b" else "a"
    fastbootd_items = [i for i in all_items if i.flash_in_fastbootd]

    slot_count_raw = vmap.get("slot-count", "").strip()
    is_ab = bool(info.current_slot) or (slot_count_raw.isdigit() and int(slot_count_raw) >= 2)
    if not is_ab:
        log_cb("• Non-A/B (A-only) device detected; flashing unslotted partition names")

    is_userspace_raw = vmap.get("is-userspace", "").lower()
    super_name = vmap.get("super-partition-name", "")
    has_dlkm_or_ext = any(
        i.stem.endswith("_dlkm") or i.stem in ("product", "system_ext", "odm", "super", "super_empty", "mi_ext")
        for i in fastbootd_items
    )
    has_dynamic = (is_userspace_raw in ("yes", "no")) or bool(super_name) or has_dlkm_or_ext
    legacy_non_dynamic = (not has_dynamic and bool(fastbootd_items) and not info.is_userspace)
    if legacy_non_dynamic:
        log_cb("• Legacy non-dynamic device detected; flashing all partitions in Bootloader")

    slotted_override: Dict[str, bool] = {}
    if is_ab:
        vmap_has_slot_keys = any(k.startswith("has-slot:") for k in vmap.keys())
        for it in all_items:
            if it.stem not in SINGLE_SLOT_ONLY and not it.flash_in_fastbootd:
                hs = vmap.get(f"has-slot:{it.stem}", "").lower()
                if not hs and not vmap_has_slot_keys:
                    hs = fastboot_getvar(f"has-slot:{it.stem}", timeout=2.0, cancel_flag=cancel_flag).lower()
                if hs in ("yes", "no"):
                    slotted_override[it.stem] = (hs == "yes")

    ordered_bl, steps = plan_rom_flash_steps(
        item_map,
        options,
        legacy_non_dynamic=legacy_non_dynamic,
        is_ab=is_ab,
        slotted_override=slotted_override,
    )

    total_steps = max(1, len(steps))
    in_fastbootd = info.is_userspace
    logical_pre_reset_done = False
    user_logical_deletes_done = False

    if ordered_bl and in_fastbootd:
        log_cb("↻ Rebooting from FastbootD to Bootloader…")
        if status_cb:
            status_cb(DeviceMode.RECONNECTING, DeviceInfo(product="Switching to Bootloader…"))
        fastboot_command(["reboot", "bootloader"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        time.sleep(1.5)
        info, _ = _wait_for_fastboot(expected_fastbootd=False, timeout_sec=45.0, log_cb=log_cb, cancel_flag=cancel_flag)
        in_fastbootd = info.is_userspace
        if status_cb:
            status_cb(DeviceMode.FASTBOOTD if in_fastbootd else DeviceMode.BOOTLOADER, info)

    if info.current_slot and not in_fastbootd:
        log_cb(f"• Setting initial active slot to {active_slot.upper()}…")
        fastboot_command(["set_active", active_slot], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)

    def _run_user_logical_deletes():
        nonlocal user_logical_deletes_done
        if user_logical_deletes_done:
            return
        user_logical_deletes_done = True
        deletes = [d.strip().lower() for d in (options.delete_logical_partitions or []) if d and d.strip()]
        if not deletes:
            return
        log_cb(f"• Deleting user-selected logical partitions ({', '.join(deletes)})…")
        fastboot_command(["snapshot-update", "cancel"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        for p in deletes:
            targets = [p] if (p.endswith("_a") or p.endswith("_b")) else [f"{p}_a", f"{p}_b", p]
            for dt in targets:
                fastboot_command(["delete-logical-partition", dt], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)

    try:
        for idx, (target_part, item, need_fd, is_wipe_super) in enumerate(steps):
            while pause_flag():
                if cancel_flag():
                    raise InterruptedError("Flashing cancelled")
                time.sleep(0.25)
            if cancel_flag():
                raise InterruptedError("Flashing cancelled")

            if need_fd and not in_fastbootd:
                log_cb("↻ Rebooting to FastbootD for dynamic partitions…")
                if status_cb:
                    status_cb(DeviceMode.RECONNECTING, DeviceInfo(product="Switching to FastbootD…"))
                fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                time.sleep(2.0)
                info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
                if not info.is_userspace:
                    raise RuntimeError("Device reconnected in Bootloader instead of userspace FastbootD.")
                in_fastbootd = True
                if status_cb:
                    status_cb(DeviceMode.FASTBOOTD, info)
                _run_user_logical_deletes()
            elif need_fd and in_fastbootd and not user_logical_deletes_done:
                _run_user_logical_deletes()

            if is_wipe_super:
                log_cb(f"🍃 [{idx + 1}/{total_steps}] Wipe super ({os.path.basename(item.file_path)})")
                ok, msg = _wipe_super_fastbootd(
                    item.file_path, log_cb,
                    progress_cb=lambda d, t, i=idx: progress_cb(i, total_steps, "wipe-super", d, t),
                    proc_holder=proc_holder,
                    cancel_flag=cancel_flag,
                )
                if not ok:
                    raise RuntimeError(f"Failed wiping super: {msg}")
                logical_pre_reset_done = True
                continue

            if need_fd and item.stem != "super":
                if not logical_pre_reset_done:
                    logical_pre_reset_done = True
                    opp_slot = "b" if active_slot == "a" else "a"
                    fastboot_command(["snapshot-update", "cancel"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                    for lstem in LOGICAL_ORDER:
                        fastboot_command(["delete-logical-partition", f"{lstem}_{opp_slot}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                target_sz = _compute_target_partition_size(item.file_path)
                _prepare_logical_partition(target_part, target_sz, active_slot, log_cb, proc_holder=proc_holder, cancel_flag=cancel_flag)

            log_cb(f"🍃 [{idx + 1}/{total_steps}] Flash {target_part}")
            ok, msg = fastboot_flash_file(
                partition=target_part,
                file_path=item.file_path,
                disable_verity=options.disable_verity,
                log_cb=log_cb,
                progress_cb=lambda d, t, i=idx, lbl=target_part: progress_cb(i, total_steps, lbl, d, t),
                proc_holder=proc_holder,
                cancel_flag=cancel_flag,
            )

            # Dynamic partition space recovery in FastbootD
            if not ok and need_fd and any(k in msg.lower() for k in ("no space", "not enough space")):
                opp = "b" if active_slot == "a" else "a"
                log_cb(f"  ↻ Freeing opposite slot ({opp.upper()}) space in FastbootD…")
                for lstem in ("product", "system_ext", "system", "vendor", "vendor_dlkm", "odm_dlkm", "odm"):
                    fastboot_command(["delete-logical-partition", f"{lstem}_{opp}"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                target_sz = _compute_target_partition_size(item.file_path)
                fastboot_command(["resize-logical-partition", target_part, str(target_sz)], timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                ok, msg = fastboot_flash_file(
                    partition=target_part,
                    file_path=item.file_path,
                    disable_verity=options.disable_verity,
                    log_cb=log_cb,
                    progress_cb=lambda d, t, i=idx, lbl=target_part: progress_cb(i, total_steps, lbl, d, t),
                    proc_holder=proc_holder,
                    cancel_flag=cancel_flag,
                )

            if not ok and not need_fd and any(k in msg.lower() for k in ("fastbootd", "is logical", "not allowed in lock")):
                log_cb(f"  ↻ {target_part} requires FastbootD; switching to FastbootD…")
                if status_cb:
                    status_cb(DeviceMode.RECONNECTING, DeviceInfo(product="Switching to FastbootD…"))
                fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                time.sleep(2.0)
                info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
                if not info.is_userspace:
                    raise RuntimeError("Device reconnected in Bootloader instead of userspace FastbootD.")
                in_fastbootd = True
                if status_cb:
                    status_cb(DeviceMode.FASTBOOTD, info)
                target_sz = _compute_target_partition_size(item.file_path)
                _prepare_logical_partition(target_part, target_sz, active_slot, log_cb, proc_holder=proc_holder, cancel_flag=cancel_flag)
                ok, msg = fastboot_flash_file(
                    partition=target_part,
                    file_path=item.file_path,
                    disable_verity=options.disable_verity,
                    log_cb=log_cb,
                    progress_cb=lambda d, t, i=idx, lbl=target_part: progress_cb(i, total_steps, lbl, d, t),
                    proc_holder=proc_holder,
                    cancel_flag=cancel_flag,
                )

            if not ok:
                raise RuntimeError(f"Failed flashing {target_part}: {msg}")
            log_cb(f"✓ Flashed {target_part}")

            # Pixel bootloader / radio reload before OS partitions
            if item.stem in ("bootloader", "radio") and idx + 1 < len(steps):
                nxt_stem = steps[idx + 1][1].stem
                if nxt_stem not in ("bootloader", "radio") and not steps[idx + 1][2]:
                    log_cb("↻ Reloading bootloader after firmware update…")
                    if status_cb:
                        status_cb(DeviceMode.RECONNECTING, DeviceInfo(product="Reloading Bootloader…"))
                    fastboot_command(["reboot", "bootloader"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                    time.sleep(2.0)
                    info, _ = _wait_for_fastboot(expected_fastbootd=False, timeout_sec=45.0, log_cb=log_cb, cancel_flag=cancel_flag)
                    in_fastbootd = False
                    if status_cb:
                        status_cb(DeviceMode.BOOTLOADER, info)

        # If options.delete_logical_partitions was set without dynamic flash steps, ensure deletion still runs cleanly
        if not user_logical_deletes_done and (options.delete_logical_partitions or []):
            if not in_fastbootd:
                fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                time.sleep(2.0)
                info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
                in_fastbootd = info.is_userspace
            _run_user_logical_deletes()
    except Exception as exc:
        if failure_info_out is not None and not isinstance(exc, InterruptedError):
            low_err = str(exc).lower()
            if any(k in low_err for k in ("no space", "not enough space", "resize")):
                diag = {
                    "kind": "NO_SPACE",
                    "title": "Not Enough Dynamic Partition Space",
                    "explanation": "Super ran out of space. Custom ROM: attach super_empty.img. Port ROM: use Auto-Free Logical Space or select unused logical partitions to remove before flashing again.",
                    "can_auto_fix_space": True,
                    "can_switch_fastbootd": False,
                }
            elif any(k in low_err for k in ("not found", "does not exist", "is logical", "fastbootd")):
                diag = {
                    "kind": "PARTITION_NOT_FOUND",
                    "title": "Partition Not Found / FastbootD Required",
                    "explanation": "Switch to FastbootD mode or verify target partition mapping in Extra Files, then start flashing again.",
                    "can_auto_fix_space": False,
                    "can_switch_fastbootd": not in_fastbootd,
                }
            elif "lock" in low_err or "not allowed" in low_err:
                diag = {
                    "kind": "LOCKED",
                    "title": "Bootloader Locked / Write Blocked",
                    "explanation": "Unlock the bootloader first before flashing images.",
                    "can_auto_fix_space": False,
                    "can_switch_fastbootd": False,
                }
            else:
                diag = {
                    "kind": "ERROR",
                    "title": "Flashing Failed",
                    "explanation": str(exc),
                    "can_auto_fix_space": False,
                    "can_switch_fastbootd": False,
                }
            failure_info_out.clear()
            failure_info_out.update(diag)
        raise

    # Set active slot
    if info.current_slot:
        log_cb(f"• Setting active slot to {active_slot.upper()}…")
        ok, msg = fastboot_command(["set_active", active_slot], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        log_cb(f"✓ Active slot {active_slot.upper()} set" if ok else f"! Slot switch notice: {msg}")

    # Wipe data if Clean Flash selected
    if options.wipe_data:
        log_cb("• Wiping userdata & metadata (Clean Flash)…")
        for p in ("userdata", "metadata", "cache"):
            ok, msg = fastboot_command(["erase", p], timeout=60.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            log_cb(f"  erase {p} -> {'OK' if ok else msg}")

    # Post-flash reboot
    if options.reboot_after == "system":
        log_cb("↻ Rebooting phone to System…")
        fastboot_command(["reboot"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    elif options.reboot_after == "bootloader":
        log_cb("↻ Rebooting phone to Bootloader…")
        fastboot_command(["reboot", "bootloader"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    else:
        log_cb("↻ Rebooting phone to Recovery…")
        fastboot_command(["reboot", "recovery"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)


@dataclass
class ScriptStep:
    action: str  # flash, erase, delete_logical, create_logical, resize_logical, wipe_super, set_active, reboot_fastboot, reboot_bootloader, reboot_recovery, reboot, wipe
    partition: str = ""
    file_name: str = ""
    size_arg: str = "0"
    slot: str = ""
    raw_line: str = ""
    phase: str = "bootloader"  # bootloader, fastbootd, final


def detect_rom_script(folder_path: str) -> Optional[str]:
    """Finds the primary .bat / .cmd / .sh flashing script inside an unpacked ROM directory."""
    candidates: List[str] = []
    for root, _, files in os.walk(folder_path):
        for f in files:
            low = f.lower()
            if low.endswith((".bat", ".cmd", ".sh")):
                candidates.append(os.path.join(root, f))
    if not candidates:
        return None
    for priority in ("flash_all.bat", "flash_all.sh", "install.bat", "flash.bat", "flash.sh"):
        for c in candidates:
            if os.path.basename(c).lower() == priority:
                return c
    for c in candidates:
        b = os.path.basename(c).lower()
        if "flash" in b or "install" in b:
            return c
    return candidates[0]


def parse_rom_script(script_text: str) -> Tuple[List[ScriptStep], Dict[str, bool]]:
    """Parses Windows .bat/.cmd and Linux/Termux .sh ROM scripts into ordered ScriptStep items."""
    lines = script_text.splitlines()
    variables: Dict[str, str] = {}

    def _sub(s: str) -> str:
        for k, v in variables.items():
            s = s.replace(f"${{{k}}}", v).replace(f"${k}", v).replace(f"%{k}%", v).replace(f"!{k}!", v)
        return s

    re_bash_var = re.compile(r'^([a-zA-Z_][a-zA-Z0-9_]*)=["\']?(.*?)["\']?$')
    re_bat_qvar = re.compile(r'^set\s+"([a-zA-Z_][a-zA-Z0-9_]*)=(.*)"\s*$', re.IGNORECASE)
    re_bat_var = re.compile(r'^set\s+([a-zA-Z_][a-zA-Z0-9_]*)=(.*)$', re.IGNORECASE)

    for raw in lines:
        t = raw.strip()
        if not t or t.startswith(("#", "::")) or t.lower().startswith("rem"):
            continue
        m_bash = re_bash_var.match(t)
        if m_bash and not t.startswith(("export ", "if ")):
            k, v = m_bash.group(1), _sub(m_bash.group(2))
            if not v.startswith(("!", "%")):
                variables[k] = v
            continue
        m_bq = re_bat_qvar.match(t)
        if m_bq:
            k, v = m_bq.group(1), _sub(m_bq.group(2).strip())
            if v and v.lower() != "!v!":
                variables[k] = v
            continue
        m_b = re_bat_var.match(t)
        if m_b:
            k, v = m_b.group(1), _sub(m_b.group(2).strip().strip('"'))
            if v and v.lower() != "!v!":
                variables[k] = v
            continue

    variables.setdefault("OTH", "a")
    variables.setdefault("CUR", "b")

    re_bash_single = re.compile(r'for\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+in\s+([^;]+);\s*do\s+(.*?)(?:;\s*done|$)')
    re_bash_multi = re.compile(r'for\s+([a-zA-Z_][a-zA-Z0-9_]*)\s+in\s+([^;]+);\s*do\s*$')
    re_bat_single = re.compile(r'for\s+%%([a-zA-Z0-9_]+)\s+in\s+\((.*?)\)\s+do\s+(.*)', re.IGNORECASE)
    re_bat_multi = re.compile(r'for\s+%%([a-zA-Z0-9_]+)\s+in\s+\((.*?)\)\s+do\s*\(\s*$', re.IGNORECASE)

    def _resolve_items(raw_list: str) -> List[str]:
        sub = _sub(raw_list.strip())
        if sub.startswith("$"):
            vn = sub.lstrip("$").strip("{}")
            sub = variables.get(vn, "")
        return [x for x in sub.replace(",", " ").split() if x.strip()]

    expanded: List[str] = []
    in_fn = False
    i = 0
    while i < len(lines):
        t = lines[i].strip()
        i += 1
        if not t:
            continue
        if "() {" in t or t.endswith("()"):
            in_fn = True
            continue
        if in_fn:
            if t == "}":
                in_fn = False
            continue
        if t.lower().startswith("for /f"):
            if t.endswith("("):
                while i < len(lines) and lines[i].strip() != ")":
                    i += 1
                i += 1
            continue
        m_bm = re_bat_multi.match(t)
        if m_bm:
            ivar, items = m_bm.group(1), _resolve_items(m_bm.group(2))
            block: List[str] = []
            depth = 1
            while i < len(lines) and depth > 0:
                bl = lines[i].strip()
                i += 1
                if bl == ")":
                    depth -= 1
                    if depth == 0:
                        break
                else:
                    if bl.endswith("("):
                        depth += 1
                    block.append(bl)
            for it in items:
                for bl in block:
                    expanded.append(bl.replace(f"%%{ivar}", it))
            continue
        m_bs = re_bat_single.match(t)
        if m_bs:
            ivar, items, body = m_bs.group(1), _resolve_items(m_bs.group(2)), m_bs.group(3).strip()
            for it in items:
                expanded.append(body.replace(f"%%{ivar}", it))
            continue
        m_shm = re_bash_multi.match(t)
        if m_shm:
            ivar, items = m_shm.group(1), _resolve_items(m_shm.group(2))
            block = []
            while i < len(lines):
                bl = lines[i].strip()
                i += 1
                if bl == "done":
                    break
                block.append(bl)
            for it in items:
                for bl in block:
                    expanded.append(bl.replace(f"${{{ivar}}}", it).replace(f"${ivar}", it))
            continue
        m_shs = re_bash_single.match(t)
        if m_shs:
            ivar, items, body = m_shs.group(1), _resolve_items(m_shs.group(2)), m_shs.group(3).strip()
            for it in items:
                expanded.append(body.replace(f"${{{ivar}}}", it).replace(f"${ivar}", it))
            continue
        expanded.append(t)

    re_flash_fn = re.compile(r'FlashImage(?:Silent|Verbose)\s+["\']?([^"\'\s]+)["\']?\s+["\']?([^"\'\s]+)["\']?')
    prefixes = (
        "./platform-tools/fastboot", ".\\platform-tools\\fastboot",
        "platform-tools/fastboot", "platform-tools\\fastboot",
        "./termux-fastboot", "termux-fastboot", "./fastboot", ".\\fastboot",
        "fastboot.exe", "fastboot", '"%fastboot%"', "%fastboot%",
        '"!fb!"', "!fb!", '"%fb%"', "%fb%",
        '"$fastboot_cmd"', "$fastboot_cmd", '"$fastboot"', "$fastboot", '"$fb"', "$fb",
    )
    verbs = {
        "flash", "erase", "reboot", "reboot-fastboot", "reboot-bootloader",
        "reboot-recovery", "wipe-super", "set_active", "--set-active",
        "delete-logical-partition", "create-logical-partition", "resize-logical-partition", "-w"
    }

    steps: List[ScriptStep] = []
    for raw_ln in expanded:
        t = _sub(raw_ln.strip())
        if not t or "%%" in t:
            continue
        m_fn = re_flash_fn.search(t)
        if m_fn:
            part, img = m_fn.group(1), m_fn.group(2)
            if part.lower() in ("preloader_a", "preloader_b"):
                part = "preloader"
            steps.append(ScriptStep("flash", partition=part, file_name=os.path.basename(img), raw_line=t))
            continue
        if t.lower() in ("rebootfastbootd", "rebootfastbootd()"):
            steps.append(ScriptStep("reboot_fastboot", raw_line=t))
            continue
        low = t.lower()
        if low.startswith(("#", "::", "rem", "@rem", "@echo", "echo.", "echo ", "pause", "cls", "clear", "title ", "color ", "if ", "goto ", ":", "exit", "set ", "setlocal", "endlocal", "cd ", "pkg ", "apt ", "git ", "chmod ", "read ", "cat ")) or low == "echo":
            continue
        if "fastboot devices" in low or "getvar max-download-size" in low:
            continue
        clean = re.sub(r'\s*\d*>>?\s*("[^"]*"|\'[^\']*\'|\S+)', " ", t.replace("2>&1", " "))
        if "|" in clean:
            clean = clean.split("|", 1)[0]
        clean = clean.lstrip("@").strip()
        clow = clean.lower()
        matched = False
        for px in prefixes:
            if clow.startswith(px):
                clean = clean[len(px):].strip()
                matched = True
                break
        if not matched:
            if clean.startswith('"'):
                q_end = clean.find('"', 1)
                first_tok_end = (q_end + 1) if q_end > 0 else -1
            else:
                sp = clean.find(" ")
                first_tok_end = sp if sp > 0 else len(clean)
            if first_tok_end > 0 and "fastboot" in clow[:first_tok_end]:
                clean = clean[first_tok_end:].strip()
                matched = True
        if not matched and not any(clow.startswith(v) for v in verbs):
            continue
        try:
            toks = shlex.split(clean, posix=False)
        except Exception:
            toks = clean.split()
        toks = [x.strip('"\'') for x in toks if x.strip()]
        if not toks:
            continue
        verb_idx = -1
        verb = ""
        for idx_t, tok in enumerate(toks):
            tl = tok.lower()
            if tl in verbs or tl.startswith("--set-active="):
                verb_idx = idx_t
                if tl.startswith("--set-active="):
                    verb = "--set-active"
                    slot_opt = tok.split("=", 1)[1].strip()
                else:
                    verb = tl
                break
        if verb_idx < 0:
            continue
        slot_opt = ""
        args: List[str] = []
        j = 0
        while j < len(toks):
            if j == verb_idx:
                j += 1
                continue
            tk = toks[j]
            if tk.startswith("--set-active="):
                slot_opt = tk.split("=", 1)[1].strip()
            elif tk in ("-s", "-S", "--slot") and j + 1 < len(toks):
                if tk == "--slot":
                    slot_opt = toks[j + 1].strip()
                j += 1
            elif tk not in ("--disable-verity", "--disable-verification", "-u", "--skip-secondary", "%*", "%1", "%2"):
                args.append(tk)
            j += 1
        if verb == "flash" and args:
            part = args[0]
            fn = os.path.basename((args[1] if len(args) > 1 else "").replace("\\", "/"))
            steps.append(ScriptStep("flash", partition=part, file_name=fn, raw_line=t))
        elif verb == "erase" and args:
            steps.append(ScriptStep("erase", partition=args[0], raw_line=t))
        elif verb == "wipe-super":
            fn = os.path.basename((args[0] if args else "super_empty.img").replace("\\", "/"))
            steps.append(ScriptStep("wipe_super", partition="super", file_name=fn, raw_line=t))
        elif verb == "-w":
            steps.append(ScriptStep("wipe", raw_line=t))
        elif verb in ("reboot-fastboot", "reboot") and (verb == "reboot-fastboot" or (args and args[0].lower() in ("fastboot", "fastbootd"))):
            steps.append(ScriptStep("reboot_fastboot", raw_line=t))
        elif verb in ("reboot-bootloader", "reboot") and (verb == "reboot-bootloader" or (args and args[0].lower() == "bootloader")):
            steps.append(ScriptStep("reboot_bootloader", raw_line=t))
        elif verb in ("reboot-recovery", "reboot") and (verb == "reboot-recovery" or (args and args[0].lower() == "recovery")):
            steps.append(ScriptStep("reboot_recovery", raw_line=t))
        elif verb == "reboot":
            steps.append(ScriptStep("reboot", raw_line=t))
        elif verb in ("set_active", "--set-active"):
            steps.append(ScriptStep("set_active", slot=(args[0] if args else slot_opt or "a"), raw_line=t))
        elif verb == "delete-logical-partition" and args:
            steps.append(ScriptStep("delete_logical", partition=args[0], raw_line=t))
        elif verb == "create-logical-partition" and args:
            steps.append(ScriptStep("create_logical", partition=args[0], size_arg=(args[1] if len(args) > 1 else "0"), raw_line=t))
        elif verb == "resize-logical-partition" and args:
            steps.append(ScriptStep("resize_logical", partition=args[0], size_arg=(args[1] if len(args) > 1 else "0"), raw_line=t))

    reboot_fb_idx = next((idx_s for idx_s, st in enumerate(steps) if st.action == "reboot_fastboot"), -1)
    for idx_s, st in enumerate(steps):
        if st.action in ("reboot", "wipe") or (st.action == "erase" and st.partition.lower() in ("userdata", "metadata", "cache")):
            st.phase = "final"
        elif st.action in ("delete_logical", "create_logical", "resize_logical", "wipe_super", "reboot_fastboot"):
            st.phase = "fastbootd"
        elif reboot_fb_idx >= 0:
            st.phase = "fastbootd" if idx_s >= reboot_fb_idx else "bootloader"
        else:
            st.phase = "fastbootd" if normalize_stem(st.partition) in LOGICAL_PARTITIONS else "bootloader"

    has_slot = any(st.action == "set_active" or st.partition.lower().endswith(("_a", "_b")) for st in steps) or ("--set-active" in script_text.lower() or "set_active" in script_text.lower())
    has_format = any(st.action == "wipe" or (st.action == "erase" and st.partition.lower() in ("userdata", "metadata")) for st in steps) or ("format_data" in script_text.lower())
    prefers_fd = any(st.phase == "fastbootd" for st in steps) and not any(st.action == "flash" and st.phase == "bootloader" for st in steps)
    caps = {
        "has_slot_selection": has_slot,
        "has_format_command": has_format,
        "prefers_direct_fastbootd": prefers_fd,
        "hides_four_way_wizard": has_slot and has_format,
    }
    return steps, caps


def execute_parsed_script(
    steps: List[ScriptStep],
    items: List[RomPartitionItem],
    log_cb: Callable[[str], None],
    progress_cb: Callable[[int, int, str], None],
    cancel_flag: Callable[[], bool],
    proc_holder: Optional[list] = None,
):
    """Executes parsed .bat/.sh script steps faithfully, preserving exact sequence and FastbootD behavior."""
    by_name: Dict[str, RomPartitionItem] = {}
    for it in items:
        by_name[os.path.basename(it.file_path).lower()] = it
        by_name[it.stem.lower()] = it

    info, _ = _wait_for_fastboot(expected_fastbootd=None, timeout_sec=35.0, log_cb=log_cb, cancel_flag=cancel_flag)
    in_fastbootd = info.is_userspace
    total = max(1, len(steps))

    for idx, st in enumerate(steps):
        if cancel_flag():
            raise InterruptedError("Cancelled")
        progress_cb(int((idx * 100) / total), 0, f"Step {idx + 1}/{total}: {st.action} {st.partition or st.slot}".strip())

        if st.action in ("delete_logical", "create_logical", "resize_logical", "wipe_super") and not in_fastbootd:
            log_cb("↻ Switching to FastbootD…")
            fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            time.sleep(2.0)
            info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
            in_fastbootd = info.is_userspace

        if st.action == "reboot_fastboot":
            if in_fastbootd:
                log_cb("✓ Already in FastbootD")
            else:
                log_cb("↻ Rebooting to FastbootD…")
                fastboot_command(["reboot", "fastboot"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                time.sleep(2.0)
                info, _ = _wait_for_fastboot(expected_fastbootd=True, timeout_sec=50.0, log_cb=log_cb, cancel_flag=cancel_flag)
                in_fastbootd = info.is_userspace
        elif st.action == "reboot_bootloader":
            log_cb("↻ Rebooting to Bootloader…")
            fastboot_command(["reboot", "bootloader"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            time.sleep(2.0)
            info, _ = _wait_for_fastboot(expected_fastbootd=False, timeout_sec=40.0, log_cb=log_cb, cancel_flag=cancel_flag)
            in_fastbootd = info.is_userspace
        elif st.action == "delete_logical":
            fastboot_command(["delete-logical-partition", st.partition], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            log_cb(f"• delete-logical-partition {st.partition}")
        elif st.action == "create_logical":
            ok, msg = fastboot_command(["create-logical-partition", st.partition, st.size_arg or "0"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            if not ok and "already exists" in msg.lower():
                ok, msg = fastboot_command(["resize-logical-partition", st.partition, st.size_arg or "0"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            if not ok:
                raise RuntimeError(f"create-logical-partition {st.partition} failed: {msg}")
            log_cb(f"✓ create-logical-partition {st.partition}")
        elif st.action == "resize_logical":
            ok, msg = fastboot_command(["resize-logical-partition", st.partition, st.size_arg or "0"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            if not ok:
                raise RuntimeError(f"resize-logical-partition {st.partition} failed: {msg}")
        elif st.action == "wipe_super":
            it = by_name.get(st.file_name.lower()) or by_name.get("super_empty")
            if it:
                ok, msg = fastboot_command(["wipe-super", it.file_path], timeout=35.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                log_cb("✓ Super wiped" if ok else f"! wipe-super notice: {msg}")
        elif st.action == "flash":
            it = by_name.get(st.file_name.lower()) or by_name.get(normalize_stem(st.partition))
            if not it:
                log_cb(f"! Skipping {st.partition}: {st.file_name or st.partition} not found in folder")
                continue
            log_cb(f"▶ Flashing {st.partition} ({os.path.basename(it.file_path)})…")
            ok, msg = fastboot_flash_file(
                st.partition, it.file_path,
                progress_cb=lambda s, tot: progress_cb(int((idx * 100) / total), int((s * 100) / max(1, tot)), f"Flashing {st.partition}…"),
                proc_holder=proc_holder, cancel_flag=cancel_flag,
            )
            if not ok:
                raise RuntimeError(f"Flashing {st.partition} failed: {msg}")
            log_cb(f"✓ Flashed {st.partition}")
        elif st.action == "erase":
            ok, msg = fastboot_command(["erase", st.partition], timeout=45.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            log_cb(f"• erase {st.partition} -> {'OK' if ok else msg}")
        elif st.action == "wipe":
            for p in ("userdata", "metadata", "cache"):
                fastboot_command(["erase", p], timeout=45.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        elif st.action == "set_active":
            ok, msg = fastboot_command(["set_active", st.slot or "a"], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            log_cb(f"✓ Active slot {st.slot.upper()} set" if ok else f"! set_active notice: {msg}")
        elif st.action == "reboot_recovery":
            fastboot_command(["reboot", "recovery"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
        elif st.action == "reboot":
            fastboot_command(["reboot"], timeout=10.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
    progress_cb(100, 100, "Script flashing completed!")
