"""
Leaf Flasher PC — Windows USB Driver Self-Checkup & Repair
Fast PnP SetupAPI + CfgMgr32 scanner detecting Code 28 / missing WinUSB
drivers for Android Bootloader, FastbootD, OS ADB, and Recovery ADB.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass
class DriverReport:
    """Result of scanning connected USB devices for Android driver health."""

    ok: bool = True
    issue_type: str = "ok"  # ok | missing_driver | mtk_preloader | unsupported_mode | permission
    device_name: str = ""
    hardware_id: str = ""
    problem_code: int = 0
    service_name: str = ""
    details: str = ""


def get_bundled_inf_path() -> str:
    """Return path to the bundled leaf_android_winusb.inf driver file."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(base, "assets", "drivers", "leaf_android_winusb.inf")
    if os.path.isfile(candidate):
        return candidate
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "drivers", "leaf_android_winusb.inf")
    return local


def _looks_like_android_usb(desc: str, hwid_text: str, compat_text: str) -> Tuple[bool, str]:
    """Identify Android Fastboot/ADB or MediaTek/Samsung flashing interfaces."""
    combined = f"{desc} {hwid_text} {compat_text}".lower()

    # Exact USB Class/SubClass/Protocol for Google ADB (Prot 01) and Fastboot (Prot 03)
    is_fastboot_class = "class_ff&subclass_42&prot_03" in combined
    is_adb_class = "class_ff&subclass_42&prot_01" in combined
    is_mtk_preloader = (
        "vid_0e8d&pid_2000" in combined
        or "vid_0e8d&pid_0003" in combined
        or "preloader" in combined
    )
    is_android_keyword = any(
        kw in combined
        for kw in (
            "fastboot",
            "android",
            "adb interface",
            "kedacom",
            "lephone",
            "vid_18d1&pid_4ee0",
            "vid_18d1&pid_4ee2",
            "vid_18d1&pid_4ee7",
            "vid_18d1&pid_d001",
            "vid_2717&pid_ff40",
            "vid_2717&pid_ff48",
            "vid_2a70&pid_9011",
            "vid_2b0e&pid_1700",
        )
    )

    if is_mtk_preloader:
        return True, "mtk_preloader"
    if is_fastboot_class:
        return True, "fastboot"
    if is_adb_class:
        return True, "adb"
    if is_android_keyword:
        return True, "android"
    return False, ""


def _iter_present_usb_pnp_devices():
    """Yield (desc, hwid, compat, service, prob_code) for present Windows USB PnP devices."""
    if sys.platform != "win32":
        return []
    try:
        setupapi = ctypes.windll.setupapi
        cfgmgr32 = ctypes.windll.cfgmgr32
    except Exception:
        return []

    DIGCF_PRESENT = 0x00000002
    DIGCF_ALLCLASSES = 0x00000004
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    SPDRP_DEVICEDESC = 0x00000000
    SPDRP_HARDWAREID = 0x00000001
    SPDRP_COMPATIBLEIDS = 0x00000002
    SPDRP_SERVICE = 0x00000004
    SPDRP_FRIENDLYNAME = 0x0000000C
    DN_HAS_PROBLEM = 0x00000400

    class SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("ClassGuid", ctypes.c_byte * 16),
            ("DevInst", wintypes.DWORD),
            ("Reserved", ctypes.c_void_p),
        ]

    setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
    setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD]
    setupapi.SetupDiEnumDeviceInfo.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)]
    setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(SP_DEVINFO_DATA),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
    cfgmgr32.CM_Get_DevNode_Status.argtypes = [
        ctypes.POINTER(wintypes.ULONG),
        ctypes.POINTER(wintypes.ULONG),
        wintypes.DWORD,
        wintypes.ULONG,
    ]

    hdev = setupapi.SetupDiGetClassDevsW(None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if not hdev or hdev == INVALID_HANDLE_VALUE:
        return []

    def _read_prop(dev_info, prop_id: int) -> str:
        req = wintypes.DWORD(0)
        buf = (wintypes.WCHAR * 1024)()
        ok = setupapi.SetupDiGetDeviceRegistryPropertyW(
            hdev,
            ctypes.byref(dev_info),
            prop_id,
            None,
            buf,
            ctypes.sizeof(buf),
            ctypes.byref(req),
        )
        if not ok:
            return ""
        raw = ctypes.wstring_at(buf, max(0, (req.value // 2) - 1))
        return " | ".join(p for p in raw.split("\x00") if p).strip()

    rows = []
    try:
        idx = 0
        dev_info = SP_DEVINFO_DATA()
        dev_info.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
        while setupapi.SetupDiEnumDeviceInfo(hdev, idx, ctypes.byref(dev_info)):
            idx += 1
            desc = _read_prop(dev_info, SPDRP_FRIENDLYNAME) or _read_prop(dev_info, SPDRP_DEVICEDESC)
            hwid = _read_prop(dev_info, SPDRP_HARDWAREID)
            compat = _read_prop(dev_info, SPDRP_COMPATIBLEIDS)
            service = _read_prop(dev_info, SPDRP_SERVICE)
            status = wintypes.ULONG(0)
            prob = wintypes.ULONG(0)
            cm_rc = cfgmgr32.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(prob), dev_info.DevInst, 0)
            has_problem = cm_rc == 0 and bool(status.value & DN_HAS_PROBLEM)
            prob_code = int(prob.value) if has_problem else 0
            rows.append((desc, hwid, compat, service, prob_code))
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return rows


def has_windows_android_usb_pnp() -> bool:
    """Fast check whether Windows PnP sees any present Android / OEM USB interface."""
    for desc, hwid, compat, _service, _prob in _iter_present_usb_pnp_devices():
        matched, _kind = _looks_like_android_usb(desc, hwid, compat)
        if matched:
            return True
    return False


def find_windows_android_mtp_name() -> Optional[str]:
    """Detect an Android phone in Windows File Transfer (MTP / WPD) mode via SetupAPI."""
    for desc, hwid, compat, service, prob_code in _iter_present_usb_pnp_devices():
        if prob_code != 0:
            continue
        desc_l = desc.lower()
        hwid_l = hwid.lower()
        compat_l = compat.lower()
        svc_l = service.lower()
        combined = f"{desc_l} {hwid_l} {compat_l} {svc_l}"
        if any(x in combined for x in ("camera", "webcam", "fingerprint", "biometric", "sensor", "audio", "smartcard", "synaptics")):
            continue
        is_mtp = (
            "class_06&subclass_01" in compat_l
            or "class_06&subclass_01" in hwid_l
            or "ms_comp_mtp" in hwid_l
            or "ms_comp_mtp" in compat_l
            or "wpdmtp" in svc_l
            or "mtp usb" in desc_l
        )
        if is_mtp:
            return desc.strip() or "Android File Transfer (MTP)"
    return None


def check_usb_drivers() -> DriverReport:
    """
    Scan present USB PnP devices on Windows without spawning subprocesses.
    Returns DriverReport(ok=False, ...) when an Android interface has Code 28
    or no kernel driver bound.
    """
    if sys.platform != "win32":
        return DriverReport(ok=True, issue_type="ok", details="POSIX libusb/udev host")

    first_mtk: Optional[DriverReport] = None
    for desc, hwid, compat, service, prob_code in _iter_present_usb_pnp_devices():
        matched, kind = _looks_like_android_usb(desc, hwid, compat)
        if not matched:
            continue
        if kind == "mtk_preloader" and prob_code != 0:
            if first_mtk is None:
                first_mtk = DriverReport(
                    ok=False,
                    issue_type="mtk_preloader",
                    device_name=desc or "MediaTek Preloader USB",
                    hardware_id=hwid.split(" | ")[0] if hwid else "",
                    problem_code=prob_code,
                    service_name=service,
                    details="Device is in MediaTek Preloader mode rather than Fastboot/ADB.",
                )
            continue

        # Code 28 = CM_PROB_FAILED_INSTALL (no driver), or no WinUSB/usbccgp/android service bound
        no_driver = prob_code in (28, 1, 18) or (not service and kind in ("fastboot", "adb"))
        if no_driver:
            primary_id = (hwid.split(" | ")[0] if hwid else "") or (compat.split(" | ")[0] if compat else "")
            return DriverReport(
                ok=False,
                issue_type="missing_driver",
                device_name=desc or ("Android FastbootD / Bootloader" if kind == "fastboot" else "Android Device"),
                hardware_id=primary_id,
                problem_code=prob_code or 28,
                service_name=service,
                details=(
                    f"{desc or 'Android USB'} has no Windows WinUSB driver "
                    f"(PnP Code {prob_code or 28})."
                ),
            )

    if first_mtk is not None:
        return first_mtk

    return DriverReport(ok=True, issue_type="ok", details="Android USB drivers look healthy")


def install_universal_winusb_driver() -> Tuple[bool, str]:
    """
    Stage bundled leaf_android_winusb.inf and install it with Windows pnputil
    using UAC elevation so Bootloader, FastbootD, and ADB interfaces bind WinUSB.
    """
    if sys.platform != "win32":
        return True, "Linux/macOS uses built-in kernel libusb/udev access."

    src_inf = get_bundled_inf_path()
    if not os.path.isfile(src_inf):
        return False, f"Bundled driver INF not found: {src_inf}"

    # Copy INF to persistent user AppData folder so pnputil path stays accessible to elevated child
    driver_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LeafFlasher", "drivers")
    os.makedirs(driver_dir, exist_ok=True)
    staged_inf = os.path.join(driver_dir, "leaf_android_winusb.inf")
    shutil.copy2(src_inf, staged_inf)

    ps_cmd = (
        f'pnputil /add-driver "{staged_inf}" /install; '
        f'pnputil /scan-devices'
    )
    try:
        # Elevate via ShellExecuteW 'runas' and wait for completion via cmd /c wrapper
        bat_path = os.path.join(driver_dir, "install_driver.cmd")
        done_marker = os.path.join(driver_dir, "driver_install.rc")
        if os.path.exists(done_marker):
            os.remove(done_marker)
        with open(bat_path, "w", encoding="utf-8") as fh:
            fh.write("@echo off\n")
            fh.write(f'pnputil.exe /add-driver "{staged_inf}" /install\n')
            fh.write("set RC=%ERRORLEVEL%\n")
            fh.write("pnputil.exe /scan-devices >nul 2>&1\n")
            fh.write(f"echo %RC%> \"{done_marker}\"\n")

        # Try non-elevated check first; if UAC needed, elevate with runas
        rc = ctypes.windll.shell32.ShellExecuteW(
            None,
            "runas",
            "cmd.exe",
            f'/c "{bat_path}"',
            driver_dir,
            0,
        )
        if rc <= 32:
            return False, "UAC permission was cancelled or declined."

        import time
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline:
            if os.path.isfile(done_marker):
                break
            time.sleep(0.25)

        report = check_usb_drivers()
        if report.ok:
            return True, "Android WinUSB driver installed and device rescanned successfully."
        if os.path.isfile(done_marker):
            with open(done_marker, "r", encoding="utf-8", errors="replace") as fh:
                exit_str = fh.read().strip()
            if exit_str in ("0", "259", "3010"):
                return True, "Driver added to Windows Store. Unplug and replug USB cable if phone does not appear immediately."
            return False, f"Windows pnputil returned exit code {exit_str}. Try Windows Optional Updates -> Android Bootloader Interface."
        return False, "Driver installation timed out waiting for pnputil."
    except Exception as exc:
        return False, f"Driver installation error: {exc}"


def check_udev_or_summary() -> List[str]:
    """Quick human-readable diagnostic lines for log bundles."""
    rep = check_usb_drivers()
    return [
        f"platform={sys.platform}",
        f"driver_ok={rep.ok}",
        f"issue_type={rep.issue_type}",
        f"device_name={rep.device_name or 'none'}",
        f"hardware_id={rep.hardware_id or 'none'}",
        f"problem_code={rep.problem_code}",
        f"service={rep.service_name or 'none'}",
        f"details={rep.details}",
    ]
