"""
Leaf Flasher PC — Full Device Diagnostic Log Grabber
Collects developer-grade diagnostic logs across OS ADB, Recovery ADB, Bootloader,
and FastbootD into a folder + ZIP archive under ~/Downloads/LeafFlasher/logs/:
- Core: recovery.log, logcat.log, dmesg.log, last_boot.log (+ pstore)
- System: props.log, ps.log, mount.log, df.log, lsof.log, lsmod.log, selinux.log
- Tombstones: tombstones/ (/data/tombstones/)
- Storage / Block: block_devices.log, blkid.log
- Scans: fs_errors.log, kernel_issues.log
- Init / Processes: init_status.log, crashdumps.log, zygote_pid.log, surfaceflinger_pid.log
- Optional Advanced: debuggerd_surfaceflinger.log, surfaceflinger_strace.txt (2s safe capture)
- Fastboot / FastbootD: fastboot_getvar_all.log, fastboot_oem_dmesg.log, fastboot_oem_device_info.log
"""

from __future__ import annotations

import os
import platform
import re
import zipfile
from datetime import datetime
from typing import Callable, List, Optional, Tuple

import driver_check
import pt_bridge
from pt_bridge import DeviceInfo, DeviceMode


def get_logs_output_dir() -> str:
    """Return ~/Downloads/LeafFlasher/logs and ensure it exists."""
    home = os.path.expanduser("~")
    downloads = os.path.join(home, "Downloads")
    base = downloads if os.path.isdir(downloads) else home
    target = os.path.join(base, "LeafFlasher", "logs")
    os.makedirs(target, exist_ok=True)
    return target


def _run_to_file(
    tool: str,
    args: List[str],
    out_file: str,
    timeout: float = 12.0,
    proc_holder=None,
    cancel_flag=None,
    fallback_header: str = "",
) -> Tuple[bool, str]:
    rc, out = pt_bridge.run_tool(
        tool,
        args,
        timeout=timeout,
        proc_holder=proc_holder,
        cancel_flag=cancel_flag,
    )
    body = (out or "").strip()
    if body:
        cleaned_lines = [ln for ln in body.splitlines() if "inaccessible or not found" not in ln.lower()]
        body_clean = "\n".join(cleaned_lines).strip()
        if body_clean:
            with open(out_file, "w", encoding="utf-8") as fh:
                if fallback_header:
                    fh.write(fallback_header + "\n")
                fh.write(body_clean + "\n")
            return rc == 0, body_clean
    return False, ""


def _write_grep_log(source_text: str, pattern: str, out_file: str) -> bool:
    rx = re.compile(pattern, re.IGNORECASE)
    matches = [ln for ln in source_text.splitlines() if rx.search(ln)]
    content = "\n".join(matches) if matches else "(no matching lines found in dmesg)"
    with open(out_file, "w", encoding="utf-8") as fh:
        fh.write(content + "\n")
    return bool(matches)


def grab_device_logs(
    mode: DeviceMode,
    info: Optional[DeviceInfo],
    leaves_log_text: str = "",
    out_dir: Optional[str] = None,
    progress_cb: Optional[Callable[[str, int], None]] = None,
    proc_holder=None,
    cancel_flag=None,
) -> Tuple[bool, str, str]:
    """
    Collect full diagnostic logs into a bundle directory and ZIP archive under
    ~/Downloads/LeafFlasher/logs/.

    Returns (success, status_message, saved_zip_path).
    """
    if progress_cb:
        progress_cb("Detecting connected phone…", 4)

    active_mode = mode
    active_info = info
    if active_mode in (DeviceMode.DISCONNECTED, DeviceMode.RECONNECTING, DeviceMode.ADB_UNAUTHORIZED):
        active_mode, active_info = pt_bridge.detect_connected_device()

    if active_mode == DeviceMode.ADB_UNAUTHORIZED:
        return (
            False,
            "Phone USB debugging is unauthorized. Unlock screen and tap Allow USB Debugging, then retry.",
            "",
        )

    if active_mode in (DeviceMode.DISCONNECTED, DeviceMode.RECONNECTING):
        rep = driver_check.check_usb_drivers()
        if not rep.ok and rep.issue_type == "missing_driver":
            return (
                False,
                f"No active connection — {rep.details} Click 'Fix USB Driver' in sidebar.",
                "",
            )
        return (
            False,
            "No phone connected in OS ADB, Recovery ADB, Bootloader, or FastbootD.",
            "",
        )

    if active_mode == DeviceMode.ADB_SIDELOAD:
        return (
            False,
            "Device is in ADB Sideload mode (shell unavailable). Switch to Recovery ADB, Bootloader, FastbootD, or Android OS.",
            "",
        )

    target_root = out_dir or get_logs_output_dir()
    os.makedirs(target_root, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    mode_tag = active_mode.name.lower()
    bundle_name = f"LeafFlasher_Logs_{mode_tag}_{ts}"
    bundle_dir = os.path.join(target_root, bundle_name)
    os.makedirs(bundle_dir, exist_ok=True)
    zip_path = os.path.join(target_root, f"{bundle_name}.zip")

    driver_summary = "\n".join(driver_check.check_udev_or_summary())
    collected_files: List[str] = []
    collected_ok = 0

    def _check_cancel():
        if cancel_flag and cancel_flag():
            raise InterruptedError("Log capture cancelled.")

    try:
        if active_mode in (DeviceMode.ADB, DeviceMode.ADB_RECOVERY):
            s_args = ["-s", active_info.serial] if active_info and active_info.serial else []

            # Probe working root su binary once (avoid "sh: su: inaccessible or not found" spam)
            _rc_su, _out_su = pt_bridge.run_tool(
                "adb",
                s_args + ["shell", "for p in su /debug_ramdisk/su /sbin/su /system/bin/su /system/xbin/su /data/adb/ksu/bin/su /data/adb/ap/bin/su /data/adb/magisk/su; do if command -v \"$p\" >/dev/null 2>&1 || [ -x \"$p\" ]; then if \"$p\" -c id 2>/dev/null | grep -q 'uid=0'; then echo \"$p\"; break; fi; fi; done"],
                timeout=6.0,
            )
            su_bin = ""
            if _rc_su == 0 and _out_su:
                for _ln in _out_su.splitlines():
                    _t = _ln.strip()
                    if _t and "inaccessible" not in _t.lower():
                        su_bin = _t
                        break

            def _with_su(cmd: str) -> str:
                if su_bin:
                    return f"{cmd} 2>/dev/null || {su_bin} -c '{cmd}' 2>/dev/null"
                return f"{cmd} 2>/dev/null"

            # 1. Core recovery.log (pull /tmp/recovery.log + recovery backups)
            _check_cancel()
            if progress_cb:
                progress_cb("Pulling recovery logs & core buffers…", 10)
            rec_file = os.path.join(bundle_dir, "recovery.log")
            rc_pull, _ = pt_bridge.run_tool(
                "adb",
                s_args + ["pull", "/tmp/recovery.log", rec_file],
                timeout=10.0,
                proc_holder=proc_holder,
                cancel_flag=cancel_flag,
            )
            if os.path.isfile(rec_file) and os.path.getsize(rec_file) > 0:
                collected_ok += 1
                collected_files.append("recovery.log")
            else:
                ok_rec, _ = _run_to_file(
                    "adb",
                    s_args + ["shell", "for p in /tmp/recovery.log /cache/recovery/last_log /cache/recovery/last_kmsg; do [ -r \"$p\" ] && echo \"=== $p ===\" && cat \"$p\"; done"],
                    rec_file,
                    timeout=10.0,
                    proc_holder=proc_holder,
                    cancel_flag=cancel_flag,
                )
                if ok_rec:
                    collected_ok += 1
                    collected_files.append("recovery.log")

            # 2. Logcat, dmesg, last_boot.log
            dmesg_sh = f"{_with_su('dmesg')} || logcat -b kernel -d -v threadtime -t 3000 2>/dev/null"
            last_boot_sh = f"{_with_su('cat /proc/last_kmsg')}; echo '--- PSTORE ---'; {_with_su('cat /sys/fs/pstore/*')}; echo '--- CMDLINE & VERSION ---'; cat /proc/cmdline /proc/version 2>/dev/null"
            core_cmds = [
                ("logcat.log", ["logcat", "-b", "main,system,crash,events,kernel", "-d", "-v", "threadtime"], 20.0, "Capturing logcat…", 18),
                ("dmesg.log", ["shell", dmesg_sh], 14.0, "Capturing kernel dmesg…", 26),
                ("last_boot.log", ["shell", last_boot_sh], 12.0, "Capturing last_kmsg & pstore…", 34),
            ]
            dmesg_text = ""
            for fname, args, to_s, msg, pct in core_cmds:
                _check_cancel()
                if progress_cb:
                    progress_cb(msg, pct)
                fpath = os.path.join(bundle_dir, fname)
                ok, body = _run_to_file("adb", s_args + args, fpath, timeout=to_s, proc_holder=proc_holder, cancel_flag=cancel_flag)
                if not body and fname == "logcat.log":
                    ok, body = _run_to_file("adb", s_args + ["logcat", "-d"], fpath, timeout=15.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
                if body:
                    collected_ok += 1
                    collected_files.append(fname)
                    if fname == "dmesg.log":
                        dmesg_text = body

            # Derived filesystem & kernel issue scans from dmesg
            if dmesg_text:
                _write_grep_log(dmesg_text, r"ext4|f2fs|vfat|fat|erofs", os.path.join(bundle_dir, "fs_errors.log"))
                _write_grep_log(dmesg_text, r"panic|error|fail|oops|bug:", os.path.join(bundle_dir, "kernel_issues.log"))
                collected_files.extend(["fs_errors.log", "kernel_issues.log"])

            # 3. System info, block devices, init/process states
            sys_cmds = [
                ("props.log", "getprop", 8.0, "Reading system properties…", 42),
                ("ps.log", "ps -A 2>/dev/null || ps -ef 2>/dev/null || ps", 8.0, "Reading running processes…", 48),
                ("mount.log", "mount", 8.0, "Reading mount table…", 52),
                ("df.log", "df -h", 8.0, "Reading filesystem usage…", 56),
                ("lsof.log", _with_su("lsof"), 10.0, "Reading open files (lsof)…", 60),
                ("lsmod.log", _with_su("lsmod"), 8.0, "Reading kernel modules…", 64),
                ("selinux.log", "getenforce 2>/dev/null || cat /sys/fs/selinux/enforce 2>/dev/null", 6.0, "Checking SELinux mode…", 67),
                ("block_devices.log", "ls -la /dev/block/ 2>/dev/null; echo '--- by-name ---'; ls -la /dev/block/by-name/ /dev/block/bootdevice/by-name/ 2>/dev/null", 8.0, "Inspecting block devices…", 71),
                ("blkid.log", _with_su("blkid"), 8.0, "Reading block UUIDs (blkid)…", 74),
                ("init_status.log", "(ps -A 2>/dev/null || ps) | grep -i init", 6.0, "Checking init state…", 77),
                ("crashdumps.log", "(ps -A 2>/dev/null || ps) | grep -i crash_dump", 6.0, "Checking crash_dump processes…", 80),
                ("zygote_pid.log", "pidof zygote zygote64 2>/dev/null", 6.0, "Checking zygote PIDs…", 82),
                ("surfaceflinger_pid.log", "pidof surfaceflinger 2>/dev/null", 6.0, "Checking surfaceflinger PID…", 84),
                ("dumpsys_summary.log", "dumpsys -l 2>/dev/null; echo '--- BATTERY ---'; dumpsys battery 2>/dev/null", 10.0, "Reading dumpsys summary…", 85),
            ]
            sf_pid_text = ""
            for fname, sh_cmd, to_s, msg, pct in sys_cmds:
                _check_cancel()
                if progress_cb:
                    progress_cb(msg, pct)
                fpath = os.path.join(bundle_dir, fname)
                ok, body = _run_to_file("adb", s_args + ["shell", sh_cmd], fpath, timeout=to_s, proc_holder=proc_holder, cancel_flag=cancel_flag)
                if body:
                    collected_ok += 1
                    collected_files.append(fname)
                    if fname == "surfaceflinger_pid.log":
                        sf_pid_text = body.strip()

            # 4. Tombstones pull
            _check_cancel()
            if progress_cb:
                progress_cb("Pulling tombstones (/data/tombstones)…", 88)
            tomb_dir = os.path.join(bundle_dir, "tombstones")
            os.makedirs(tomb_dir, exist_ok=True)
            pt_bridge.run_tool("adb", s_args + ["pull", "/data/tombstones/.", tomb_dir], timeout=12.0, proc_holder=proc_holder, cancel_flag=cancel_flag)
            if os.listdir(tomb_dir):
                collected_files.append("tombstones/")
            else:
                try:
                    os.rmdir(tomb_dir)
                except OSError:
                    pass

            # 5. Optional Advanced: debuggerd if rooted and surfaceflinger PID exists
            m_pid = re.search(r"\b(\d+)\b", sf_pid_text)
            if m_pid and active_mode == DeviceMode.ADB and su_bin:
                sf_pid = m_pid.group(1)
                _check_cancel()
                if progress_cb:
                    progress_cb(f"Collecting SurfaceFlinger trace (PID {sf_pid})…", 92)
                dbg_file = os.path.join(bundle_dir, "debuggerd_surfaceflinger.log")
                ok_dbg, _ = _run_to_file(
                    "adb",
                    s_args + ["shell", f"debuggerd {sf_pid} 2>/dev/null || {su_bin} -c 'debuggerd {sf_pid}' 2>/dev/null"],
                    dbg_file,
                    timeout=10.0,
                    proc_holder=proc_holder,
                    cancel_flag=cancel_flag,
                )
                if ok_dbg:
                    collected_files.append("debuggerd_surfaceflinger.log")

        elif active_mode in (DeviceMode.BOOTLOADER, DeviceMode.FASTBOOTD):
            s_args = ["-s", active_info.serial] if active_info and active_info.serial else []
            fb_steps = [
                ("fastboot_getvar_all.log", ["getvar", "all"], 14.0, "Reading fastboot getvar all…", 20),
                ("fastboot_userspace_snapshot.log", ["getvar", "is-userspace"], 6.0, "Checking FastbootD state…", 40),
                ("fastboot_snapshot_status.log", ["getvar", "snapshot-update-status"], 6.0, "Checking snapshot-update-status…", 55),
                ("fastboot_oem_device_info.log", ["oem", "device-info"], 8.0, "Reading OEM device-info…", 70),
                ("fastboot_oem_dmesg.log", ["oem", "dmesg"], 10.0, "Reading bootloader OEM dmesg…", 82),
                ("fastboot_oem_last_dmesg.log", ["oem", "last_dmesg"], 10.0, "Reading bootloader last_dmesg…", 90),
            ]
            for fname, args, to_s, msg, pct in fb_steps:
                _check_cancel()
                if progress_cb:
                    progress_cb(msg, pct)
                fpath = os.path.join(bundle_dir, fname)
                ok, body = _run_to_file("fastboot", s_args + args, fpath, timeout=to_s, proc_holder=proc_holder, cancel_flag=cancel_flag)
                if body:
                    collected_ok += 1
                    collected_files.append(fname)

        # Host summary & Leaves session transcript
        with open(os.path.join(bundle_dir, "00_summary.txt"), "w", encoding="utf-8") as fh:
            fh.write(
                "Leaf Flasher PC — Diagnostic Log Bundle\n"
                f"Timestamp: {datetime.now().isoformat()}\n"
                f"Host OS: {platform.platform()} ({platform.machine()})\n"
                f"Mode: {active_mode.value}\n"
                f"Device: {active_info.product if active_info else 'Unknown'}\n"
                f"Serial: {active_info.serial if active_info else ''}\n\n"
                "===== USB Driver Checkup =====\n"
                f"{driver_summary}\n\n"
                "===== Collected Files =====\n"
                + ("\n".join(collected_files) if collected_files else "(none)")
                + "\n"
            )
        if leaves_log_text.strip():
            with open(os.path.join(bundle_dir, "leaves_session.log"), "w", encoding="utf-8") as fh:
                fh.write(leaves_log_text.strip() + "\n")

        if progress_cb:
            progress_cb("Packing ZIP bundle…", 96)

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for root, _, files in os.walk(bundle_dir):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, bundle_dir)
                    zf.write(full, arcname=os.path.join(bundle_name, rel))

        if progress_cb:
            progress_cb("Log bundle saved", 100)

        if collected_ok == 0:
            return (
                False,
                f"Connected in {active_mode.value}, but device blocked all log queries. Saved host report -> {os.path.basename(zip_path)}",
                zip_path,
            )

        return (
            True,
            f"Saved {active_mode.value} logs ({collected_ok} logs) -> {os.path.basename(zip_path)}",
            zip_path,
        )
    except InterruptedError:
        return False, "Log capture cancelled.", ""
