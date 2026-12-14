"""
Leaf Flasher PC — OS File Transfer (MTP / WPD) File Explorer Bridge
Enables browsing, copying, moving, renaming, creating folders, reading/writing text,
uploading, and downloading files on target devices connected in File Transfer (MTP)
mode without requiring USB Debugging to be enabled.

- Windows: Windows Portable Devices (WPD) via Shell.Application COM (zero extra deps)
- Linux: GVFS `gio` MTP backend with pure-PyUSB PTP/MTP bulk protocol fallback
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Tuple

CREATE_NO_WINDOW = 0x08000000
_FOF_SILENT_FLAGS = 4 | 16 | 512 | 1024  # FOF_SILENT | FOF_NOCONFIRMATION | FOF_NOCONFIRMMKDIR | FOF_NOERRORUI


# ---------------------------------------------------------------------------
# Windows WPD (Shell.Application COM) Backend
# ---------------------------------------------------------------------------

_PS_COMMON_HELPERS = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$sh = New-Object -ComObject Shell.Application
$pc = $sh.NameSpace(17)

function Get-MtpDevices {
    $devs = @()
    foreach ($it in $pc.Items()) {
        $p = [string]$it.Path
        if ($it.IsFolder -and $p -like '*::{*' -and $p -notmatch '^[A-Za-z]:\\') {
            $t = ([string]$it.Type).ToLowerInvariant()
            if ($t -notlike '*recycle*' -and $t -notlike '*control*' -and $t -notlike '*printer*') {
                $devs += $it
            }
        }
    }
    return $devs
}

function Resolve-MtpFolder($parts) {
    $devs = Get-MtpDevices
    if (-not $devs -or $devs.Count -eq 0) { return $null }
    $curItem = $null
    foreach ($d in $devs) {
        if ($d.Name -eq $parts[0]) { $curItem = $d; break }
    }
    if ($null -eq $curItem) { return $null }
    $curFolder = $curItem.GetFolder
    for ($i = 1; $i -lt $parts.Count; $i++) {
        if ($null -eq $curFolder) { return $null }
        $seg = $parts[$i]
        $found = $null
        foreach ($c in $curFolder.Items()) {
            if ($c.Name -eq $seg) { $found = $c; break }
        }
        if ($null -eq $found) { return $null }
        $curItem = $found
        $curFolder = $found.GetFolder
    }
    return @{ Item = $curItem; Folder = $curFolder }
}

function Get-ItemSizeSafe($item) {
    try {
        $sz = $item.Size
        if ($sz -is [int64] -or $sz -is [int32] -or $sz -is [double]) { return [int64]$sz }
    } catch {}
    try {
        $ext = $item.ExtendedProperty('System.Size')
        if ($null -ne $ext) { return [int64]$ext }
    } catch {}
    return 0
}
"""


def _run_ps_json(script_body: str, env_payload: dict, timeout: float = 45.0) -> Tuple[bool, object, str]:
    full = _PS_COMMON_HELPERS + "\n" + script_body
    env = os.environ.copy()
    env["LEAF_MTP_PAYLOAD"] = json.dumps(env_payload)
    startupinfo = None
    flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
    if sys.platform == "win32":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", full],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            startupinfo=startupinfo,
            creationflags=flags,
        )
    except Exception as exc:
        return False, None, str(exc)
    out = (res.stdout or "").strip()
    err = (res.stderr or "").strip()
    if res.returncode != 0:
        return False, None, err or out or f"PowerShell error ({res.returncode})"
    if not out:
        return True, {}, ""
    try:
        return True, json.loads(out), ""
    except Exception:
        return True, {"raw": out}, ""


def _split_mtp_path(path: str) -> List[str]:
    clean = (path or "/").strip().strip("/")
    if clean.startswith("mtp/"):
        clean = clean[4:].strip("/")
    elif clean == "mtp":
        clean = ""
    if not clean:
        return []
    return [seg for seg in clean.split("/") if seg]


def _win_mtp_list_dir(remote_dir: str) -> Tuple[bool, List[Dict[str, object]], str]:
    parts = _split_mtp_path(remote_dir)
    script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$parts = @($payload.parts)
$itemsOut = @()
if ($parts.Count -eq 0) {
    $devs = Get-MtpDevices
    foreach ($d in $devs) {
        $f = $d.GetFolder
        $addedStorage = $false
        if ($null -ne $f) {
            foreach ($s in $f.Items()) {
                $itemsOut += [PSCustomObject]@{
                    name = "$($d.Name) / $($s.Name)"
                    full_path = "/mtp/$($d.Name)/$($s.Name)"
                    is_dir = $true
                    size = 0
                }
                $addedStorage = $true
            }
        }
        if (-not $addedStorage) {
            $itemsOut += [PSCustomObject]@{
                name = $d.Name
                full_path = "/mtp/$($d.Name)"
                is_dir = $true
                size = 0
            }
        }
    }
    @{ ok = $true; items = $itemsOut } | ConvertTo-Json -Depth 4 -Compress
    exit 0
}
$res = Resolve-MtpFolder $parts
if ($null -eq $res -or $null -eq $res.Folder) {
    @{ ok = $false; error = "MTP folder not accessible (unlock phone or switch to File Transfer)" } | ConvertTo-Json -Compress
    exit 0
}
$prefix = "/mtp/" + ($parts -join "/")
foreach ($c in $res.Folder.Items()) {
    $isDir = [bool]$c.IsFolder
    $sz = if ($isDir) { 0 } else { Get-ItemSizeSafe $c }
    $itemsOut += [PSCustomObject]@{
        name = $c.Name
        full_path = "$prefix/$($c.Name)"
        is_dir = $isDir
        size = $sz
    }
}
@{ ok = $true; items = $itemsOut } | ConvertTo-Json -Depth 4 -Compress
"""
    ok, data, err = _run_ps_json(script, {"parts": parts}, timeout=15.0)
    if not ok:
        return False, [], err
    if isinstance(data, dict) and not data.get("ok", True):
        return False, [], str(data.get("error") or "MTP folder not accessible")
    raw_items = data.get("items", []) if isinstance(data, dict) else []
    if isinstance(raw_items, dict):
        raw_items = [raw_items]
    entries = [
        {
            "name": str(it["name"]),
            "full_path": str(it["full_path"]),
            "is_dir": bool(it.get("is_dir", True)),
            "size": int(it.get("size", 0) or 0),
        }
        for it in raw_items
        if isinstance(it, dict) and it.get("name")
    ]
    entries.sort(key=lambda e: (not bool(e["is_dir"]), str(e["name"]).lower()))
    return True, entries, ""


def _win_mtp_pull(remote_path: str, local_path: str) -> Tuple[bool, str]:
    parts = _split_mtp_path(remote_path)
    if len(parts) < 2:
        return False, "Select an MTP file or folder inside storage"
    local_dir = os.path.dirname(os.path.abspath(local_path))
    target_name = os.path.basename(os.path.abspath(local_path))
    tmp_dir = tempfile.mkdtemp(prefix="leaf_mtp_pull_")
    try:
        script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$res = Resolve-MtpFolder @($payload.parts)
if ($null -eq $res -or $null -eq $res.Item) {
    @{ ok = $false; error = "Source MTP item not found" } | ConvertTo-Json -Compress
    exit 0
}
$dstFolder = $sh.NameSpace([string]$payload.tmpDir)
if ($null -eq $dstFolder) {
    @{ ok = $false; error = "Cannot open temp destination" } | ConvertTo-Json -Compress
    exit 0
}
$dstFolder.CopyHere($res.Item, 1556)
$deadline = [DateTime]::UtcNow.AddSeconds(240)
$expected = Join-Path ([string]$payload.tmpDir) ([string]$res.Item.Name)
while (-not (Test-Path -LiteralPath $expected) -and [DateTime]::UtcNow -lt $deadline) {
    Start-Sleep -Milliseconds 120
}
Start-Sleep -Milliseconds 150
if (Test-Path -LiteralPath $expected) {
    @{ ok = $true; path = $expected } | ConvertTo-Json -Compress
} else {
    @{ ok = $false; error = "MTP transfer did not complete" } | ConvertTo-Json -Compress
}
"""
        ok, data, err = _run_ps_json(script, {"parts": parts, "tmpDir": tmp_dir}, timeout=250.0)
        if not ok or not isinstance(data, dict) or not data.get("ok"):
            msg = data.get("error") if isinstance(data, dict) else err
            return False, str(msg or "MTP download failed")
        staged = str(data.get("path") or "")
        if not os.path.exists(staged):
            return False, "Copied file missing from staging folder"
        os.makedirs(local_dir, exist_ok=True)
        final_dst = os.path.join(local_dir, target_name)
        if os.path.exists(final_dst):
            if os.path.isdir(final_dst):
                shutil.rmtree(final_dst, ignore_errors=True)
            else:
                os.remove(final_dst)
        shutil.move(staged, final_dst)
        return True, f"Pulled {target_name}"
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _win_mtp_push(local_path: str, remote_dir: str) -> Tuple[bool, str]:
    if not os.path.exists(local_path):
        return False, f"Source not found: {local_path}"
    parts = _split_mtp_path(remote_dir)
    if len(parts) < 2:
        return False, "Open target phone storage folder (e.g. Internal shared storage) first"
    script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$res = Resolve-MtpFolder @($payload.parts)
if ($null -eq $res -or $null -eq $res.Folder) {
    @{ ok = $false; error = "Destination MTP folder not found" } | ConvertTo-Json -Compress
    exit 0
}
$srcPath = [string]$payload.localPath
$parentDir = [System.IO.Path]::GetDirectoryName($srcPath)
$leafName = [System.IO.Path]::GetFileName($srcPath)
$srcShell = $sh.NameSpace($parentDir)
$srcItem = $srcShell.ParseName($leafName)
if ($null -eq $srcItem) {
    @{ ok = $false; error = "Cannot bind local file for MTP transfer" } | ConvertTo-Json -Compress
    exit 0
}
$res.Folder.CopyHere($srcItem, 1556)
$deadline = [DateTime]::UtcNow.AddSeconds(240)
$found = $false
while (-not $found -and [DateTime]::UtcNow -lt $deadline) {
    foreach ($c in $res.Folder.Items()) {
        if ($c.Name -eq $leafName) { $found = $true; break }
    }
    if (-not $found) { Start-Sleep -Milliseconds 150 }
}
@{ ok = $found; error = $(if ($found) { "" } else { "MTP upload timed out" }) } | ConvertTo-Json -Compress
"""
    ok, data, err = _run_ps_json(script, {"parts": parts, "localPath": os.path.abspath(local_path)}, timeout=250.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        msg = data.get("error") if isinstance(data, dict) else err
        return False, str(msg or "MTP upload failed")
    return True, f"Copied {os.path.basename(local_path)} via MTP"


def _win_mtp_mkdir(remote_dir_path: str) -> Tuple[bool, str]:
    parts = _split_mtp_path(remote_dir_path)
    if len(parts) < 3:
        return False, "Open phone storage folder first"
    parent_parts, new_name = parts[:-1], parts[-1]
    script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$res = Resolve-MtpFolder @($payload.parentParts)
if ($null -eq $res -or $null -eq $res.Folder) {
    @{ ok = $false; error = "Parent MTP folder not found" } | ConvertTo-Json -Compress
    exit 0
}
$res.Folder.NewFolder([string]$payload.name)
@{ ok = $true } | ConvertTo-Json -Compress
"""
    ok, data, err = _run_ps_json(script, {"parentParts": parent_parts, "name": new_name}, timeout=15.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        msg = data.get("error") if isinstance(data, dict) else err
        return False, str(msg or "Failed creating MTP folder")
    return True, f"Created {new_name}"


def _win_mtp_rename(remote_path: str, new_name: str) -> Tuple[bool, str]:
    parts = _split_mtp_path(remote_path)
    if len(parts) < 3:
        return False, "Cannot rename root storage"
    script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$res = Resolve-MtpFolder @($payload.parts)
if ($null -eq $res -or $null -eq $res.Item) {
    @{ ok = $false; error = "MTP item not found" } | ConvertTo-Json -Compress
    exit 0
}
$res.Item.Name = [string]$payload.newName
@{ ok = $true } | ConvertTo-Json -Compress
"""
    ok, data, err = _run_ps_json(script, {"parts": parts, "newName": new_name}, timeout=15.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        msg = data.get("error") if isinstance(data, dict) else err
        return False, str(msg or "Rename failed")
    return True, f"Renamed to {new_name}"


def _win_mtp_delete(paths: List[str]) -> Tuple[bool, str]:
    if not paths:
        return True, "Nothing to delete"
    split_list = [_split_mtp_path(p) for p in paths if len(_split_mtp_path(p)) >= 3]
    if not split_list:
        return False, "Cannot delete MTP storage root"
    # Stage deletion cleanly by invoking shell verb or moving to temp delete folder failsafe
    script = r"""
$payload = ConvertFrom-Json $env:LEAF_MTP_PAYLOAD
$deleted = 0
foreach ($parts in $payload.paths) {
    $res = Resolve-MtpFolder @($parts)
    if ($null -eq $res -or $null -eq $res.Item) { continue }
    try {
        # Shell MoveHere into temp directory deletes from MTP cleanly without Explorer confirmation modal
        $trashTmp = Join-Path ([System.IO.Path]::GetTempPath()) ("leaf_mtp_del_" + [guid]::NewGuid().ToString("N"))
        New-Item -ItemType Directory -Force -Path $trashTmp | Out-Null
        $tf = $sh.NameSpace($trashTmp)
        $tf.MoveHere($res.Item, 1556)
        Start-Sleep -Milliseconds 180
        Remove-Item -LiteralPath $trashTmp -Recurse -Force -ErrorAction SilentlyContinue
        $deleted++
    } catch {
        try {
            $res.Item.InvokeVerb("delete")
            $deleted++
        } catch {}
    }
}
@{ ok = ($deleted -gt 0); deleted = $deleted } | ConvertTo-Json -Compress
"""
    ok, data, err = _run_ps_json(script, {"paths": split_list}, timeout=60.0)
    if not ok or not isinstance(data, dict) or not data.get("ok"):
        msg = data.get("error") if isinstance(data, dict) else err
        return False, str(msg or "Delete failed on MTP device")
    cnt = int(data.get("deleted", 0))
    return True, f"Deleted {cnt} item(s)"


# ---------------------------------------------------------------------------
# Linux GIO / PyUSB PTP-MTP Backend
# ---------------------------------------------------------------------------

def _linux_find_gio_mtp_base() -> Optional[str]:
    if not shutil.which("gio"):
        return None
    try:
        res = subprocess.run(["gio", "mount", "-l"], capture_output=True, text=True, timeout=4.0)
        for ln in (res.stdout or "").splitlines():
            if "mtp://" in ln:
                idx = ln.find("mtp://")
                uri = ln[idx:].strip().split()[0].rstrip("/")
                return uri
    except Exception:
        pass
    return None


def _linux_to_gio_uri(base_uri: str, remote_path: str) -> str:
    parts = _split_mtp_path(remote_path)
    if not parts:
        return base_uri + "/"
    # Skip virtual device prefix if user navigated from "/"
    clean_parts = parts[1:] if len(parts) >= 1 and parts[0].startswith("mtp:") else parts
    from urllib.parse import quote
    encoded = "/".join(quote(p, safe="") for p in clean_parts)
    return f"{base_uri}/{encoded}" if encoded else f"{base_uri}/"


class _UsbMtpSession:
    """Minimal pure-PyUSB PIMA 15740 MTP bulk initiator for Linux hosts without gvfs-mtp."""

    def __init__(self):
        import libusb_package
        import usb.core
        import usb.util

        self.dev = None
        self.intf_num = 0
        self.ep_in = 0
        self.ep_out = 0
        self.tx_id = 0
        backend = libusb_package.get_libusb1_backend()
        for d in (usb.core.find(find_all=True, backend=backend) or []):
            try:
                for cfg in d:
                    for intf in cfg:
                        if intf.bInterfaceClass == 6 and intf.bInterfaceSubClass == 1:
                            ein = eout = None
                            for ep in intf:
                                if usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK:
                                    if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN:
                                        ein = ep.bEndpointAddress
                                    else:
                                        eout = ep.bEndpointAddress
                            if ein is not None and eout is not None:
                                self.dev = d
                                self.intf_num = intf.bInterfaceNumber
                                self.ep_in = ein
                                self.ep_out = eout
                                break
                    if self.dev is not None:
                        break
                if self.dev is not None:
                    break
            except Exception:
                continue
        if self.dev is None:
            raise RuntimeError("No raw USB MTP interface available")
        try:
            if self.dev.is_kernel_driver_active(self.intf_num):
                self.dev.detach_kernel_driver(self.intf_num)
        except Exception:
            pass
        usb.util.claim_interface(self.dev, self.intf_num)
        self._cmd(0x1002, [1])  # OpenSession(1)

    def close(self):
        import usb.util
        try:
            self._cmd(0x1003, [])  # CloseSession
        except Exception:
            pass
        try:
            usb.util.release_interface(self.dev, self.intf_num)
        except Exception:
            pass
        try:
            usb.util.dispose_resources(self.dev)
        except Exception:
            pass

    def _cmd(self, code: int, params: List[int], out_data: Optional[bytes] = None) -> Tuple[int, bytes]:
        self.tx_id += 1
        tid = self.tx_id
        pkt = struct.pack("<IHHI", 12 + 4 * len(params), 1, code, tid) + b"".join(struct.pack("<I", p) for p in params)
        self.dev.write(self.ep_out, pkt, timeout=8000)
        if out_data is not None:
            dpkt = struct.pack("<IHHI", 12 + len(out_data), 2, code, tid) + out_data
            self.dev.write(self.ep_out, dpkt, timeout=60000)
        payload = bytearray()
        resp_code = 0x2000
        while True:
            raw = bytes(self.dev.read(self.ep_in, 512 * 1024, timeout=15000))
            if len(raw) < 12:
                break
            c_len, c_type, c_code, _ = struct.unpack("<IHHI", raw[:12])
            if c_type == 2:
                payload.extend(raw[12:])
                while len(payload) + 12 < c_len:
                    more = bytes(self.dev.read(self.ep_in, 512 * 1024, timeout=15000))
                    if not more:
                        break
                    payload.extend(more)
                continue
            if c_type == 3:
                resp_code = c_code
                break
        return resp_code, bytes(payload)

    @staticmethod
    def _read_u32_array(blob: bytes) -> List[int]:
        if len(blob) < 4:
            return []
        cnt = struct.unpack("<I", blob[:4])[0]
        return [struct.unpack("<I", blob[4 + i * 4:8 + i * 4])[0] for i in range(min(cnt, (len(blob) - 4) // 4))]

    @staticmethod
    def _read_ptp_str(blob: bytes, offset: int) -> Tuple[str, int]:
        if offset >= len(blob):
            return "", offset
        n = blob[offset]
        offset += 1
        if n == 0:
            return "", offset
        end = offset + n * 2
        raw = blob[offset:end]
        return raw.decode("utf-16le", errors="replace").rstrip("\x00"), end

    def get_storages(self) -> List[Tuple[int, str]]:
        rc, data = self._cmd(0x1004, [])
        if rc != 0x2001:
            return []
        out = []
        for sid in self._read_u32_array(data):
            rc2, info = self._cmd(0x1005, [sid])
            label = f"Storage_{sid}"
            if rc2 == 0x2001 and len(info) > 26:
                desc, _ = self._read_ptp_str(info, 26)
                if desc:
                    label = desc
            out.append((sid, label))
        return out

    def get_object_info(self, handle: int) -> Optional[Tuple[str, bool, int]]:
        rc, data = self._cmd(0x1008, [handle])
        if rc != 0x2001 or len(data) < 52:
            return None
        fmt = struct.unpack("<H", data[4:6])[0]
        sz = struct.unpack("<I", data[8:12])[0]
        name, _ = self._read_ptp_str(data, 52)
        return name or f"item_{handle}", fmt == 0x3001, sz

    def list_handles(self, sid: int, parent: int) -> List[int]:
        rc, data = self._cmd(0x1007, [sid, 0, parent])
        if rc != 0x2001:
            return []
        return self._read_u32_array(data)


def _linux_mtp_list_dir(remote_dir: str) -> Tuple[bool, List[Dict[str, object]], str]:
    base = _linux_find_gio_mtp_base()
    if base:
        uri = _linux_to_gio_uri(base, remote_dir)
        try:
            res = subprocess.run(
                ["gio", "list", "-a", "standard::type,standard::size", uri],
                capture_output=True, text=True, timeout=12.0,
            )
            if res.returncode == 0:
                norm = "/" if not remote_dir.strip() or remote_dir.strip() == "/" else remote_dir.rstrip("/")
                entries = []
                for ln in (res.stdout or "").splitlines():
                    cols = ln.split("\t")
                    if not cols or not cols[0].strip():
                        continue
                    name = cols[0].strip()
                    sz = int(cols[1]) if len(cols) > 1 and cols[1].isdigit() else 0
                    meta = " ".join(cols[2:]).lower()
                    is_dir = "directory" in meta or "type=2" in meta
                    entries.append({
                        "name": name,
                        "full_path": f"/mtp/{name}" if norm == "/" else f"{norm}/{name}",
                        "is_dir": is_dir,
                        "size": 0 if is_dir else sz,
                    })
                entries.sort(key=lambda e: (not bool(e["is_dir"]), str(e["name"]).lower()))
                return True, entries, ""
        except Exception:
            pass
    # Pure PyUSB fallback
    try:
        sess = _UsbMtpSession()
        try:
            parts = _split_mtp_path(remote_dir)
            if not parts:
                storages = sess.get_storages()
                return True, [
                    {"name": lbl, "full_path": f"/mtp/{sid}", "is_dir": True, "size": 0}
                    for sid, lbl in storages
                ], ""
            sid = int(parts[0])
            parent = int(parts[1]) if len(parts) >= 2 else 0xFFFFFFFF
            entries = []
            for h in sess.list_handles(sid, parent):
                info = sess.get_object_info(h)
                if info:
                    nm, is_d, sz = info
                    entries.append({"name": nm, "full_path": f"/mtp/{sid}/{h}", "is_dir": is_d, "size": 0 if is_d else sz})
            entries.sort(key=lambda e: (not bool(e["is_dir"]), str(e["name"]).lower()))
            return True, entries, ""
        finally:
            sess.close()
    except Exception as exc:
        return False, [], str(exc)


# ---------------------------------------------------------------------------
# Public Cross-Platform API
# ---------------------------------------------------------------------------

def mtp_list_dir(remote_dir: str) -> Tuple[bool, List[Dict[str, object]], str]:
    if sys.platform == "win32":
        return _win_mtp_list_dir(remote_dir)
    return _linux_mtp_list_dir(remote_dir)


def mtp_pull_file(remote_path: str, local_path: str) -> Tuple[bool, str]:
    if sys.platform == "win32":
        return _win_mtp_pull(remote_path, local_path)
    base = _linux_find_gio_mtp_base()
    if base:
        uri = _linux_to_gio_uri(base, remote_path)
        os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
        res = subprocess.run(["gio", "copy", uri, local_path], capture_output=True, text=True, timeout=240.0)
        return (res.returncode == 0, (res.stderr or res.stdout).strip() or f"Pulled {os.path.basename(local_path)}")
    try:
        parts = _split_mtp_path(remote_path)
        handle = int(parts[-1])
        sess = _UsbMtpSession()
        try:
            rc, blob = sess._cmd(0x1009, [handle])
            if rc != 0x2001:
                return False, f"MTP GetObject failed (0x{rc:04x})"
            os.makedirs(os.path.dirname(os.path.abspath(local_path)), exist_ok=True)
            with open(local_path, "wb") as fh:
                fh.write(blob)
            return True, f"Pulled {os.path.basename(local_path)}"
        finally:
            sess.close()
    except Exception as exc:
        return False, str(exc)


def mtp_push_file(local_path: str, remote_dir: str) -> Tuple[bool, str]:
    if sys.platform == "win32":
        return _win_mtp_push(local_path, remote_dir)
    base = _linux_find_gio_mtp_base()
    if base:
        uri = _linux_to_gio_uri(base, remote_dir).rstrip("/") + "/" + os.path.basename(local_path)
        res = subprocess.run(["gio", "copy", local_path, uri], capture_output=True, text=True, timeout=240.0)
        return (res.returncode == 0, (res.stderr or res.stdout).strip() or f"Pushed {os.path.basename(local_path)}")
    return False, "Mount phone via GVFS MTP (gio) or enable USB Debugging for USB upload on Linux"


def mtp_mkdir(remote_dir_path: str) -> Tuple[bool, str]:
    if sys.platform == "win32":
        return _win_mtp_mkdir(remote_dir_path)
    base = _linux_find_gio_mtp_base()
    if base:
        uri = _linux_to_gio_uri(base, remote_dir_path)
        res = subprocess.run(["gio", "mkdir", "-p", uri], capture_output=True, text=True, timeout=15.0)
        return (res.returncode == 0, (res.stderr or res.stdout).strip() or "Created folder")
    return False, "Enable USB Debugging or mount MTP via desktop file manager on Linux"


def mtp_rename(remote_path: str, new_name: str) -> Tuple[bool, str]:
    if sys.platform == "win32":
        return _win_mtp_rename(remote_path, new_name)
    base = _linux_find_gio_mtp_base()
    if base:
        uri = _linux_to_gio_uri(base, remote_path)
        res = subprocess.run(["gio", "rename", uri, new_name], capture_output=True, text=True, timeout=15.0)
        return (res.returncode == 0, (res.stderr or res.stdout).strip() or f"Renamed to {new_name}")
    return False, "MTP rename requires desktop GVFS mount on Linux"


def mtp_delete(paths: List[str]) -> Tuple[bool, str]:
    if sys.platform == "win32":
        return _win_mtp_delete(paths)
    base = _linux_find_gio_mtp_base()
    if base:
        for p in paths:
            subprocess.run(["gio", "remove", _linux_to_gio_uri(base, p)], capture_output=True, text=True, timeout=30.0)
        return True, f"Deleted {len(paths)} item(s)"
    try:
        sess = _UsbMtpSession()
        try:
            for p in paths:
                h = int(_split_mtp_path(p)[-1])
                sess._cmd(0x100B, [h, 0])
            return True, f"Deleted {len(paths)} item(s)"
        finally:
            sess.close()
    except Exception as exc:
        return False, str(exc)


def mtp_read_text_file(remote_path: str) -> Tuple[bool, str]:
    fd, tmp_p = tempfile.mkstemp(prefix="leaf_mtp_txt_")
    os.close(fd)
    try:
        ok, msg = mtp_pull_file(remote_path, tmp_p)
        if not ok:
            return False, msg
        if os.path.getsize(tmp_p) > 512 * 1024:
            return False, "File too large to edit in-app (> 512 KB)"
        with open(tmp_p, "r", encoding="utf-8", errors="replace") as fh:
            return True, fh.read()
    except Exception as exc:
        return False, str(exc)
    finally:
        try:
            if os.path.exists(tmp_p):
                os.remove(tmp_p)
        except Exception:
            pass
