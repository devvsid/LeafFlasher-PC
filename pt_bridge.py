import os
import re
import subprocess
import sys
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

from usb_transport import (
    DeviceInfo,
    DeviceMode,
    find_android_mtp_usb_interface,
    find_android_usb_interface,
    find_any_android_usb_device,
)

CREATE_NO_WINDOW = 0x08000000


def get_platform_tools_dir() -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    cand = os.path.join(base, "platform-tools")
    if os.path.isdir(cand):
        return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "platform-tools")


def fastboot_exe() -> str:
    exe = "fastboot.exe" if os.name == "nt" else "fastboot"
    p = os.path.join(get_platform_tools_dir(), exe)
    return p if os.path.isfile(p) else exe


def adb_exe() -> str:
    exe = "adb.exe" if os.name == "nt" else "adb"
    p = os.path.join(get_platform_tools_dir(), exe)
    return p if os.path.isfile(p) else exe


def _tool_env() -> dict:
    env = os.environ.copy()
    pt = get_platform_tools_dir()
    if os.path.isdir(pt):
        env["PATH"] = pt + os.pathsep + env.get("PATH", "")
    return env


def run_tool(
    tool: str,
    args: List[str],
    timeout: float = 120.0,
    line_cb: Optional[Callable[[str], None]] = None,
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
    abort_waiting_sec: float = 6.0,
) -> Tuple[int, str]:
    """Runs bundled platform-tools fastboot/adb cleanly with hidden console, line streaming & cancellation."""
    if cancel_flag and cancel_flag():
        return -2, "Cancelled"
    bin_path = adb_exe() if tool == "adb" else fastboot_exe()
    pt_dir = get_platform_tools_dir()
    cmd = [bin_path] + args
    popen_kwargs = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "cwd": pt_dir if os.path.isdir(pt_dir) else None,
        "env": _tool_env(),
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = CREATE_NO_WINDOW
    proc = subprocess.Popen(cmd, **popen_kwargs)
    if proc_holder is not None:
        proc_holder[0] = proc

    lines: List[str] = []
    timed_out = [False]
    cancelled = [False]
    waiting_since = [0.0]

    def _emit_str(s: str):
        lines.append(s)
        low = s.lower()
        if "waiting for" in low:
            if waiting_since[0] <= 0.0:
                waiting_since[0] = time.monotonic()
        else:
            waiting_since[0] = 0.0
        if line_cb:
            line_cb(s)

    def _reader():
        buf = bytearray()
        stream = proc.stdout
        if stream is None:
            return
        while True:
            ch = stream.read(1)
            if not ch:
                if buf:
                    s = buf.decode("utf-8", errors="replace").strip()
                    if s:
                        _emit_str(s)
                break
            if ch in (b"\n", b"\r"):
                if buf:
                    s = buf.decode("utf-8", errors="replace").strip()
                    buf.clear()
                    if s:
                        _emit_str(s)
            else:
                buf.extend(ch)
                # Flush fastboot's promptless "Sending '...' (N KB)" lines immediately when ')' closes KB
                if ch == b")" and (buf.startswith(b"Sending") or b"waiting for" in buf.lower()):
                    s = buf.decode("utf-8", errors="replace").strip()
                    buf.clear()
                    if s:
                        _emit_str(s)

    t_read = threading.Thread(target=_reader, daemon=True)
    t_read.start()

    deadline = time.monotonic() + timeout if timeout else None
    lost_device = [False]
    while proc.poll() is None:
        if cancel_flag and cancel_flag():
            cancelled[0] = True
            try:
                proc.terminate()
            except Exception:
                pass
            time.sleep(0.25)
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass
            break
        if abort_waiting_sec > 0 and waiting_since[0] > 0.0 and (time.monotonic() - waiting_since[0]) >= abort_waiting_sec:
            lost_device[0] = True
            try:
                proc.kill()
            except Exception:
                pass
            break
        if deadline and time.monotonic() > deadline:
            timed_out[0] = True
            try:
                proc.kill()
            except Exception:
                pass
            break
        time.sleep(0.05)

    t_read.join(timeout=1.5)
    if proc_holder is not None and proc_holder[0] is proc:
        proc_holder[0] = None

    rc = proc.returncode if proc.returncode is not None else -1
    out = "\n".join(lines)
    if cancelled[0]:
        return -2, "Cancelled"
    if lost_device[0]:
        return -4, "Device disconnected or waiting for device"
    if timed_out[0]:
        return -3, f"Command timed out after {int(timeout)}s\n{out}".strip()
    return rc, out


def fastboot_command(
    args: List[str],
    timeout: float = 30.0,
    log_cb: Optional[Callable[[str], None]] = None,
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
    abort_waiting_sec: float = 5.0,
) -> Tuple[bool, str]:
    """Executes a fastboot CLI subcommand and returns (ok, output)."""
    def _on_line(s: str):
        if log_cb and s.startswith("(bootloader)"):
            log_cb(s)

    rc, out = run_tool(
        "fastboot",
        args,
        timeout=timeout,
        line_cb=_on_line,
        proc_holder=proc_holder,
        cancel_flag=cancel_flag,
        abort_waiting_sec=abort_waiting_sec,
    )
    ok = (rc == 0) and ("failed" not in out.lower())
    return ok, out


def fastboot_has_device(cancel_flag: Optional[Callable[[], bool]] = None) -> bool:
    """Fast non-blocking check whether any device is visible to fastboot."""
    rc, out = run_tool("fastboot", ["devices"], timeout=2.0, cancel_flag=cancel_flag, abort_waiting_sec=0.0)
    return rc == 0 and any("fastboot" in ln.lower() for ln in out.splitlines() if ln.strip())


def adb_has_device(cancel_flag: Optional[Callable[[], bool]] = None) -> bool:
    """Fast check whether any ADB / recovery / sideload device is visible."""
    if find_android_usb_interface(target_proto=1) is None and not find_any_android_usb_device():
        return False
    rc, out = run_tool("adb", ["devices"], timeout=2.5, cancel_flag=cancel_flag, abort_waiting_sec=0.0)
    return rc == 0 and len([ln for ln in out.splitlines()[1:] if ln.strip()]) > 0


def fastboot_getvars(
    cancel_flag: Optional[Callable[[], bool]] = None,
    proc_holder: Optional[list] = None,
) -> Dict[str, str]:
    """Queries fastboot getvar all cleanly in one pass, returning immediately if no device is present."""
    rc_dev, out_dev = run_tool(
        "fastboot", ["devices"], timeout=2.0, proc_holder=proc_holder, cancel_flag=cancel_flag, abort_waiting_sec=0.0
    )
    if rc_dev != 0 or not out_dev.strip():
        return {}

    vars_map: Dict[str, str] = {}
    rc, out = run_tool(
        "fastboot", ["getvar", "all"], timeout=8.0, proc_holder=proc_holder, cancel_flag=cancel_flag, abort_waiting_sec=2.0
    )
    if rc in (-2, -4):
        return vars_map
    for raw in out.splitlines():
        line = raw.strip()
        if line.startswith("(bootloader)"):
            line = line[len("(bootloader)"):].strip()
        if ":" in line and not line.lower().startswith(("finished", "getvar:", "total time")):
            k, v = line.split(":", 1)
            k = k.strip().lower()
            v = v.strip()
            if k:
                vars_map[k] = v

    for key in ("product", "current-slot", "is-userspace", "slot-count", "max-download-size"):
        if cancel_flag and cancel_flag():
            break
        if key not in vars_map:
            rc2, out2 = run_tool(
                "fastboot", ["getvar", key], timeout=2.5, proc_holder=proc_holder, cancel_flag=cancel_flag, abort_waiting_sec=1.5
            )
            if rc2 in (-2, -4):
                break
            for raw in out2.splitlines():
                line = raw.strip()
                if line.startswith(f"{key}:"):
                    vars_map[key] = line.split(":", 1)[1].strip()
                elif line.startswith(f"(bootloader) {key}:"):
                    vars_map[key] = line.split(":", 1)[1].strip()
    return vars_map


def fastboot_getvar(name: str, timeout: float = 3.0, cancel_flag: Optional[Callable[[], bool]] = None) -> str:
    rc, out = run_tool("fastboot", ["getvar", name], timeout=timeout, cancel_flag=cancel_flag)
    for raw in out.splitlines():
        line = raw.strip()
        if line.lower().startswith(f"{name.lower()}:"):
            return line.split(":", 1)[1].strip()
        if line.lower().startswith(f"(bootloader) {name.lower()}:"):
            return line.split(":", 1)[1].strip()
    return ""


def detect_connected_device() -> Tuple[DeviceMode, Optional[DeviceInfo]]:
    """Detects Fastboot / FastbootD / ADB / Recovery / Sideload cleanly via platform-tools 34.0.5."""
    rc, out = run_tool("fastboot", ["devices"], timeout=2.5)
    fb_serial = ""
    if rc == 0 and out.strip():
        for line in out.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and "fastboot" in parts[1].lower():
                fb_serial = parts[0]
                break
    if fb_serial:
        vmap = fastboot_getvars()
        userspace = vmap.get("is-userspace", "").lower() == "yes"
        product = vmap.get("product", "") or fb_serial
        slot = vmap.get("current-slot", "")
        unlocked = vmap.get("unlocked", "")
        max_dl = 256 * 1024 * 1024
        mdl_raw = vmap.get("max-download-size", "")
        if mdl_raw:
            try:
                max_dl = int(mdl_raw, 16) if mdl_raw.startswith("0x") else int(mdl_raw)
            except Exception:
                pass
        mode = DeviceMode.FASTBOOTD if userspace else DeviceMode.BOOTLOADER
        return mode, DeviceInfo(
            product=product,
            current_slot=slot,
            is_userspace=userspace,
            max_download_size=max_dl,
            unlocked=unlocked,
            serial=fb_serial,
        )

    # Run ADB check whenever libusb or Windows PnP sees any Android / OEM ADB device;
    # otherwise check OS File Transfer (MTP) directly without waking adb.exe unnecessarily.
    has_adb_candidate = find_android_usb_interface(target_proto=1) is not None or find_any_android_usb_device()
    if has_adb_candidate:
        rc_a, out_a = run_tool("adb", ["devices", "-l"], timeout=3.0)
        if rc_a == 0 and out_a:
            for line in out_a.splitlines()[1:]:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                if len(parts) < 2:
                    continue
                serial = parts[0]
                state = parts[1].lower()
                model = serial
                for tok in parts[2:]:
                    if tok.startswith("model:") or tok.startswith("device:"):
                        model = tok.split(":", 1)[1]
                        break
                if state == "unauthorized":
                    return DeviceMode.ADB_UNAUTHORIZED, DeviceInfo(product=model, serial=serial)
                if state == "sideload":
                    return DeviceMode.ADB_SIDELOAD, DeviceInfo(product=model, serial=serial)
                if state in ("recovery", "rescue"):
                    return DeviceMode.ADB_RECOVERY, DeviceInfo(product=model, serial=serial)
                if state == "device":
                    return DeviceMode.ADB, DeviceInfo(product=model, serial=serial)

    mtp_name = find_android_mtp_usb_interface()
    if mtp_name:
        return DeviceMode.OS_MTP, DeviceInfo(product=mtp_name, serial="MTP")

    return DeviceMode.DISCONNECTED, None


_RE_SPARSE = re.compile(r"Sending sparse '[^']+'\s+(\d+)/(\d+)\s+\((\d+)\s+KB\)", re.IGNORECASE)
_RE_SEND = re.compile(r"Sending '[^']+'\s+\((\d+)\s+KB\)", re.IGNORECASE)


def fastboot_flash_file(
    partition: str,
    file_path: str,
    disable_verity: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    """Flashes one partition via Google platform-tools fastboot with smooth live byte progress."""
    total_size = max(1, os.path.getsize(file_path))
    args = ["--unbuffered", "flash"]
    if disable_verity and "vbmeta" in partition.lower():
        args += ["--disable-verity", "--disable-verification"]
    args += [partition, file_path]

    lock = threading.Lock()
    state = {
        "sent": 0,
        "slice_idx": 0,
        "slice_total": 1,
        "slice_start_ts": time.monotonic(),
        "writing": False,
        "done": False,
        "est_bps": 32.0 * 1024 * 1024,
    }
    if progress_cb:
        progress_cb(0, total_size)

    def _on_line(line: str):
        now = time.monotonic()
        with lock:
            m_sp = _RE_SPARSE.search(line)
            if m_sp:
                idx_s, tot_s = int(m_sp.group(1)), max(1, int(m_sp.group(2)))
                if state["slice_idx"] > 0 and idx_s > state["slice_idx"]:
                    dt_prev = max(0.15, now - state["slice_start_ts"])
                    slice_bytes = total_size / tot_s
                    state["est_bps"] = max(8.0 * 1024 * 1024, min(250.0 * 1024 * 1024, slice_bytes / dt_prev))
                state["slice_idx"] = idx_s
                state["slice_total"] = tot_s
                state["slice_start_ts"] = now
                state["writing"] = False
                base_sent = int(((idx_s - 1) / tot_s) * total_size)
                state["sent"] = max(state["sent"], base_sent)
            elif _RE_SEND.search(line):
                state["slice_idx"] = 1
                state["slice_total"] = 1
                state["slice_start_ts"] = now
                state["writing"] = False
            elif line.lower().startswith("writing "):
                state["writing"] = True
                tot_s = max(1, state["slice_total"])
                idx_s = max(1, state["slice_idx"])
                w_sent = int(((idx_s - 0.12) / tot_s) * total_size)
                state["sent"] = max(state["sent"], min(int(total_size * 0.96), w_sent))
            elif line.lower().startswith("okay"):
                if state["writing"]:
                    tot_s = max(1, state["slice_total"])
                    idx_s = max(1, state["slice_idx"])
                    ok_sent = int((idx_s / tot_s) * total_size)
                    state["sent"] = max(state["sent"], min(int(total_size * 0.98), ok_sent))
            cur_s = state["sent"]

        if progress_cb:
            progress_cb(cur_s, total_size)

        if log_cb and (
            line.startswith("(bootloader)")
            or line.lower().startswith("sending")
            or line.lower().startswith("writing")
            or "failed" in line.lower()
            or "error" in line.lower()
        ):
            log_cb(f"  {line}")

    def _ticker():
        while True:
            time.sleep(0.06)
            with lock:
                if state["done"]:
                    break
                if cancel_flag and cancel_flag():
                    break
                now = time.monotonic()
                tot_s = max(1, state["slice_total"])
                idx_s = max(1, state["slice_idx"]) if state["slice_idx"] > 0 else 1
                slice_lo = int(((idx_s - 1) / tot_s) * total_size)
                slice_hi = int(((idx_s - (0.04 if state["writing"] else 0.12)) / tot_s) * total_size)
                elapsed = max(0.05, now - state["slice_start_ts"])
                # Smooth byte estimate inside current chunk until fastboot finishes chunk
                est_add = int(elapsed * state["est_bps"])
                next_val = min(slice_hi, slice_lo + est_add)
                if next_val > state["sent"]:
                    state["sent"] = next_val
                    val_to_emit = next_val
                else:
                    val_to_emit = None
            if val_to_emit is not None and progress_cb:
                progress_cb(val_to_emit, total_size)

    t_tick = threading.Thread(target=_ticker, daemon=True)
    t_tick.start()

    try:
        rc, out = run_tool(
            "fastboot",
            args,
            timeout=300.0,
            line_cb=_on_line,
            proc_holder=proc_holder,
            cancel_flag=cancel_flag,
        )
    finally:
        with lock:
            state["done"] = True
        t_tick.join(timeout=0.5)

    if rc == 0 and "failed" not in out.lower():
        if progress_cb:
            progress_cb(total_size, total_size)
        return True, "OK"
    err = out.splitlines()[-1] if out.strip() else f"fastboot exited with code {rc}"
    for ln in reversed(out.splitlines()):
        if "failed" in ln.lower() or "error" in ln.lower():
            err = ln
            break
    return False, err


def adb_sideload_zip(
    zip_path: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
    proc_holder: Optional[list] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> Tuple[bool, str]:
    total_size = max(1, os.path.getsize(zip_path))
    re_pct = re.compile(r"\(~(\d+)%\)")
    if progress_cb:
        progress_cb(0, total_size)

    def _on_line(line: str):
        m = re_pct.search(line)
        if m and progress_cb:
            pct = max(0, min(100, int(m.group(1))))
            progress_cb(int((pct * total_size) / 100), total_size)
        if log_cb:
            log_cb(f"  {line}")

    rc, out = run_tool(
        "adb",
        ["sideload", zip_path],
        timeout=600.0,
        line_cb=_on_line,
        proc_holder=proc_holder,
        cancel_flag=cancel_flag,
    )
    if rc == 0:
        if progress_cb:
            progress_cb(total_size, total_size)
        return True, "ADB Sideload completed"
    return False, (out.splitlines()[-1] if out.strip() else f"adb sideload failed ({rc})")


def _sh_quote(path: str) -> str:
    return "'" + path.replace("'", "'\"'\"'") + "'"


def adb_shell_checked(cmd: str, timeout: float = 15.0) -> Tuple[bool, str]:
    marker = "__LEAF_RC:"
    wrapped = f"({cmd}) 2>&1; echo {marker}$?"
    rc, out = run_tool("adb", ["shell", wrapped], timeout=timeout)
    if rc != 0 and marker not in out:
        return False, out.strip() or f"adb shell failed ({rc})"
    idx = out.rfind(marker)
    if idx < 0:
        return rc == 0, out.strip()
    tail = out[idx + len(marker):].strip().splitlines()
    code_str = tail[0].strip() if tail else ""
    body = out[:idx].strip()
    try:
        exit_code = int(code_str)
    except ValueError:
        exit_code = rc
    if exit_code == 0:
        return True, body or "OK"
    return False, body or f"Command exited with code {exit_code}"


def _parse_ls_output(remote_dir: str, raw: str) -> List[Dict[str, object]]:
    norm = "/" if remote_dir.strip() == "/" else remote_dir.rstrip("/")
    entries: List[Dict[str, object]] = []
    # Matches Toybox/BusyBox `ls -la` / `ls -laL` lines with YYYY-MM-DD HH:MM or Mon DD (HH:MM|YYYY)
    rx_iso = re.compile(r"^\S+\s+\d+\s+\S+\s+\S+\s+(\d+)\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?\s+(.+)$")
    rx_unix = re.compile(r"^\S+\s+\d+\s+\S+\s+\S+\s+(\d+)\s+[A-Za-z]{3}\s+\d{1,2}\s+(?:\d{2}:\d{2}|\d{4})\s+(.+)$")
    for ln in raw.splitlines():
        s = ln.strip()
        if not s or s.startswith("total ") or s.startswith("ls:"):
            continue
        if len(s) < 10 or s[0] not in ("d", "-", "l", "c", "b", "p", "s"):
            continue
        is_dir = s[0] in ("d", "l")
        m = rx_iso.match(s) or rx_unix.match(s)
        if m:
            size_val = int(m.group(1))
            name_part = m.group(2).strip()
        else:
            parts = s.split(None, 8)
            if len(parts) < 6:
                continue
            size_val = 0
            for tok in parts[1:6]:
                if tok.isdigit():
                    size_val = int(tok)
            name_part = ""
            for idx, tok in enumerate(parts):
                if ":" in tok and len(tok) <= 8 and idx + 1 < len(parts):
                    name_part = " ".join(parts[idx + 1:])
                    break
            if not name_part:
                name_part = parts[-1]
        if " -> " in name_part and s[0] == "l":
            name_part = name_part.split(" -> ", 1)[0].strip()
        if not name_part or name_part in (".", ".."):
            continue
        full_path = f"/{name_part}" if norm == "/" else f"{norm}/{name_part}"
        entries.append({
            "name": name_part,
            "full_path": full_path,
            "is_dir": is_dir,
            "size": 0 if is_dir else size_val,
        })
    entries.sort(key=lambda e: (not bool(e["is_dir"]), str(e["name"]).lower()))
    return entries


def adb_list_dir(remote_dir: str) -> Tuple[bool, List[Dict[str, object]], str]:
    norm = "/" if not remote_dir.strip() or remote_dir.strip() == "/" else remote_dir.strip().rstrip("/")
    # Always append trailing '/' so symlinked directories like /sdcard resolve into their contents
    dir_arg = "/" if norm == "/" else f"{norm}/"
    q = _sh_quote(dir_arg)
    ok, out = adb_shell_checked(f"ls -laL {q} 2>/dev/null || ls -la {q}", timeout=12.0)
    if not ok and norm == "/sdcard":
        ok, out = adb_shell_checked("ls -laL /storage/emulated/0/ 2>/dev/null || ls -la /storage/emulated/0/", timeout=12.0)
        if ok:
            norm = "/storage/emulated/0"
    if not ok:
        return False, [], out
    return True, _parse_ls_output(norm, out), ""


def adb_read_text_file(remote_path: str, max_bytes: int = 512 * 1024) -> Tuple[bool, str]:
    ok, out = adb_shell_checked(f"head -c {int(max_bytes)} {_sh_quote(remote_path)}", timeout=12.0)
    return ok, ("" if out == "OK" else out)


def adb_copy(src_path: str, dest_dir: str) -> Tuple[bool, str]:
    d = "/" if not dest_dir.strip() or dest_dir.strip() == "/" else dest_dir.strip().rstrip("/")
    return adb_shell_checked(f"cp -rf {_sh_quote(src_path)} {_sh_quote(d)}/", timeout=45.0)


def adb_move(src_path: str, dest_dir: str) -> Tuple[bool, str]:
    d = "/" if not dest_dir.strip() or dest_dir.strip() == "/" else dest_dir.strip().rstrip("/")
    return adb_shell_checked(f"mv -f {_sh_quote(src_path)} {_sh_quote(d)}/", timeout=45.0)


def adb_rename(src_path: str, new_path: str) -> Tuple[bool, str]:
    return adb_shell_checked(f"mv {_sh_quote(src_path)} {_sh_quote(new_path)}", timeout=15.0)


def adb_delete(paths: List[str]) -> Tuple[bool, str]:
    if not paths:
        return True, "Nothing to delete"
    args = " ".join(_sh_quote(p) for p in paths)
    return adb_shell_checked(f"rm -rf {args}", timeout=25.0)


def adb_mkdir(dir_path: str) -> Tuple[bool, str]:
    return adb_shell_checked(f"mkdir -p {_sh_quote(dir_path)}", timeout=10.0)


def adb_push_file(local_path: str, remote_path: str) -> Tuple[bool, str]:
    rc, out = run_tool("adb", ["push", local_path, remote_path], timeout=300.0)
    if rc == 0:
        return True, out.strip() or f"Pushed {os.path.basename(local_path)}"
    return False, out.strip() or f"adb push failed ({rc})"


def adb_pull_file(remote_path: str, local_path: str) -> Tuple[bool, str]:
    rc, out = run_tool("adb", ["pull", remote_path, local_path], timeout=300.0)
    if rc == 0:
        return True, out.strip() or f"Pulled {os.path.basename(remote_path)}"
    return False, out.strip() or f"adb pull failed ({rc})"
