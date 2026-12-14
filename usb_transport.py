import array
import os
import struct
import sys
import time
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Tuple

import usb.core
import usb.util
import libusb_package

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding


class DeviceMode(Enum):
    DISCONNECTED = "DISCONNECTED"
    BOOTLOADER = "BOOTLOADER"
    FASTBOOTD = "FASTBOOTD"
    ADB = "ADB"
    ADB_RECOVERY = "ADB_RECOVERY"
    ADB_SIDELOAD = "ADB_SIDELOAD"
    ADB_UNAUTHORIZED = "ADB_UNAUTHORIZED"
    OS_MTP = "OS_MTP"
    RECONNECTING = "RECONNECTING"

    @property
    def is_fastboot(self) -> bool:
        return self in (DeviceMode.BOOTLOADER, DeviceMode.FASTBOOTD)

    @property
    def is_adb(self) -> bool:
        return self in (DeviceMode.ADB, DeviceMode.ADB_RECOVERY, DeviceMode.ADB_SIDELOAD)


@dataclass
class DeviceInfo:
    product: str = "Unknown"
    current_slot: str = ""
    is_userspace: bool = False
    max_download_size: int = 256 * 1024 * 1024
    unlocked: str = ""
    vid: int = 0
    pid: int = 0
    serial: str = ""


MTK_IGNORED_PIDS = {0x0003, 0x2000, 0x2001}
FASTBOOT_CLASS = (255, 66, 3)
ADB_CLASS = (255, 66, 1)


def _get_backend():
    return libusb_package.get_libusb1_backend()


ANDROID_VENDOR_IDS = {
    0x18D1,  # Google
    0x2717,  # Xiaomi / Redmi / POCO
    0x04E8,  # Samsung
    0x2A70,  # OnePlus
    0x22D9,  # OPPO / Realme
    0x22B8,  # Motorola
    0x0FCE,  # Sony
    0x0B05,  # ASUS
    0x0BB4,  # HTC
    0x2D95,  # Vivo
    0x0E8D,  # MediaTek
    0x05C6,  # Qualcomm
    0x19D2,  # ZTE
    0x12D1,  # Huawei / Honor
    0x2A45,  # Meizu
    0x1782,  # Unisoc
    0x2AE5,  # Nothing
    0x3201,  # Nothing
}


def find_android_usb_interface(target_proto: Optional[int] = None) -> Optional[Tuple[usb.core.Device, int, int, int, int]]:
    """
    Returns (device, interface_number, ep_in_addr, ep_out_addr, protocol) or None.
    protocol: 3 = Fastboot, 1 = ADB.
    Strictly skips MediaTek BROM/Preloader and MTP interfaces.
    """
    try:
        backend = _get_backend()
        devices = usb.core.find(find_all=True, backend=backend) or []
    except Exception:
        return None
    for dev in devices:
        try:
            if dev.idVendor == 0x0E8D and dev.idProduct in MTK_IGNORED_PIDS:
                continue
            for cfg in dev:
                for intf in cfg:
                    cls = (intf.bInterfaceClass, intf.bInterfaceSubClass, intf.bInterfaceProtocol)
                    if cls != FASTBOOT_CLASS and cls != ADB_CLASS:
                        continue
                    if target_proto is not None and intf.bInterfaceProtocol != target_proto:
                        continue
                    ep_in = None
                    ep_out = None
                    for ep in intf:
                        if usb.util.endpoint_type(ep.bmAttributes) == usb.util.ENDPOINT_TYPE_BULK:
                            if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_IN:
                                ep_in = ep.bEndpointAddress
                            else:
                                ep_out = ep.bEndpointAddress
                    if ep_in is not None and ep_out is not None:
                        return dev, intf.bInterfaceNumber, ep_in, ep_out, intf.bInterfaceProtocol
        except Exception:
            continue
    return None


def find_any_android_usb_device() -> bool:
    """Fast check for any attached Android / OEM composite USB device (even if WinUSB isn't bound)."""
    try:
        backend = _get_backend()
        devices = usb.core.find(find_all=True, backend=backend) or []
    except Exception:
        devices = []
    for dev in devices:
        try:
            if dev.idVendor == 0x0E8D and dev.idProduct in MTK_IGNORED_PIDS:
                continue
            if dev.idVendor in ANDROID_VENDOR_IDS:
                return True
            for cfg in dev:
                for intf in cfg:
                    if intf.bInterfaceClass == 255 and intf.bInterfaceSubClass == 66:
                        return True
        except Exception:
            continue
    if sys.platform == "win32":
        try:
            import driver_check
            if driver_check.has_windows_android_usb_pnp():
                return True
        except Exception:
            pass
    return False


def _safe_usb_product_label(dev: usb.core.Device, fallback: str = "Android File Transfer (MTP)") -> str:
    try:
        prod = getattr(dev, "product", None)
        if prod and str(prod).strip():
            return str(prod).strip()
    except Exception:
        pass
    return fallback


def find_android_mtp_usb_interface() -> Optional[str]:
    """Detects an Android phone connected in OS File Transfer (MTP / PTP) mode."""
    try:
        backend = _get_backend()
        devices = usb.core.find(find_all=True, backend=backend) or []
    except Exception:
        devices = []
    for dev in devices:
        try:
            if dev.idVendor == 0x0E8D and dev.idProduct in MTK_IGNORED_PIDS:
                continue
            for cfg in dev:
                for intf in cfg:
                    # Standard Still Image MTP (6/1/x) or Vendor-Specific Microsoft OS MTP (255/255/0)
                    is_std_mtp = intf.bInterfaceClass == 6 and intf.bInterfaceSubClass == 1
                    is_vendor_mtp = (
                        intf.bInterfaceClass == 255
                        and intf.bInterfaceSubClass == 255
                        and intf.bInterfaceProtocol == 0
                        and dev.idVendor in ANDROID_VENDOR_IDS
                    )
                    if is_std_mtp or is_vendor_mtp:
                        return _safe_usb_product_label(dev)
        except Exception:
            continue
    if sys.platform == "win32":
        try:
            import driver_check
            pnp_mtp = driver_check.find_windows_android_mtp_name()
            if pnp_mtp:
                return pnp_mtp
        except Exception:
            pass
    return None


class UsbEndpointTransport:
    def __init__(self, dev: usb.core.Device, intf_num: int, ep_in: int, ep_out: int):
        self.dev = dev
        self.intf_num = intf_num
        self.ep_in = ep_in
        self.ep_out = ep_out
        self._lock = threading.Lock()
        # AOSP fastboot Windows WinUSB max bulk URB is 1 MB; Linux USBDEVFS supports larger 2 MB transfers
        self.chunk_size = (2 * 1024 * 1024) if sys.platform != "win32" else (1024 * 1024)
        try:
            if dev.is_kernel_driver_active(intf_num):
                dev.detach_kernel_driver(intf_num)
        except Exception:
            pass
        try:
            usb.util.claim_interface(dev, intf_num)
        except Exception:
            pass

    def close(self):
        try:
            usb.util.release_interface(self.dev, self.intf_num)
        except Exception:
            pass
        try:
            usb.util.dispose_resources(self.dev)
        except Exception:
            pass

    def write(self, data: bytes, timeout_ms: int = 15000) -> int:
        mv = memoryview(data)
        total = len(mv)
        sent = 0
        while sent < total:
            step = min(self.chunk_size, total - sent)
            # pyusb converts array('B') zero-copy vs iterating memoryview byte-by-byte in Python
            buf = array.array("B")
            buf.frombytes(mv[sent:sent + step])
            try:
                w = self.dev.write(self.ep_out, buf, timeout=timeout_ms)
                sent += w if w > 0 else step
            except usb.core.USBError:
                # Only down-step USB transfer size before partial payload corruption occurs
                if sent == 0 and total <= 1024 * 1024:
                    for nxt in (262144, 65536, 16384, 4096):
                        if self.chunk_size > nxt:
                            self.chunk_size = nxt
                            sub = min(self.chunk_size, total)
                            sbuf = array.array("B")
                            sbuf.frombytes(mv[:sub])
                            w = self.dev.write(self.ep_out, sbuf, timeout=timeout_ms)
                            sent += w if w > 0 else sub
                            break
                    else:
                        raise
                else:
                    raise
        return sent

    def read(self, size: int = 4096, timeout_ms: int = 10000) -> bytes:
        data = self.dev.read(self.ep_in, size, timeout=timeout_ms)
        return bytes(data)


# ---------------------------------------------------------------------------
# Fastboot Protocol (Native USB, no fastboot.exe required)
# ---------------------------------------------------------------------------

SPARSE_MAGIC = 0xED26FF3A


def patch_vbmeta_disable_flags(data: bytearray) -> bool:
    """Patches AVB 2.0 vbmeta header flags at offset 123 to disable verity + verification."""
    if len(data) >= 128 and data[:4] == b"AVB0":
        data[123] = (data[123] | 0x03) & 0xFF
        return True
    return False


def is_sparse_image(file_path: str) -> bool:
    try:
        with open(file_path, "rb") as f:
            hdr = f.read(4)
            return len(hdr) == 4 and struct.unpack("<I", hdr)[0] == SPARSE_MAGIC
    except Exception:
        return False


def split_sparse_if_needed(file_path: str, max_download: int):
    """
    Yields (chunk_bytes, raw_bytes_covered) ready for Fastboot download.
    - Sparse images > max_download are resparse-split at chunk boundaries with
      CHUNK_TYPE_DONT_CARE (0xCAC3) preserving the exact block offset for each slice.
    - Raw images > max_download are converted into Android sparse slices with
      CHUNK_TYPE_DONT_CARE (0xCAC3) offset headers and CHUNK_TYPE_FILL (0xCAC2)
      zero-block compression for fast flashing.
    """
    file_size = os.path.getsize(file_path)
    if file_size <= max_download:
        with open(file_path, "rb") as f:
            yield f.read(), file_size
        return

    CHUNK_RAW = 0xCAC1
    CHUNK_FILL = 0xCAC2
    CHUNK_DONT_CARE = 0xCAC3

    if is_sparse_image(file_path):
        with open(file_path, "rb") as f:
            hdr = f.read(28)
            magic, maj, min_, file_hdr_sz, chunk_hdr_sz, blk_sz, total_blks, total_chunks, img_csum = struct.unpack("<IHHHHIIII", hdr)
            if file_hdr_sz > 28:
                f.read(file_hdr_sz - 28)

            slice_start_blk = 0
            cur_chunks = []
            cur_bytes = 28 + 12  # reserve space for DONT_CARE when slice_start_blk > 0
            cur_blks = 0

            def _emit_sparse_slice(start_blk: int, chunks: list, n_blks: int):
                if start_blk > 0:
                    dc = struct.pack("<HHII", CHUNK_DONT_CARE, 0, start_blk, 12)
                    out_chunks = [dc] + chunks
                else:
                    out_chunks = chunks
                new_hdr = struct.pack(
                    "<IHHHHIIII",
                    SPARSE_MAGIC, 1, 0, 28, 12, blk_sz,
                    start_blk + n_blks, len(out_chunks), 0,
                )
                return new_hdr + b"".join(out_chunks)

            max_payload_per_slice = max(blk_sz, ((max_download - 40 - 12) // blk_sz) * blk_sz)

            for _ in range(total_chunks):
                chdr = f.read(chunk_hdr_sz)
                if len(chdr) < 12:
                    break
                ctype, resv, c_blks, c_total_sz = struct.unpack("<HHII", chdr[:12])
                payload_sz = max(0, c_total_sz - chunk_hdr_sz)
                payload = f.read(payload_sz) if payload_sz > 0 else b""

                # Split oversized CHUNK_RAW (e.g. > max-download-size) on block boundaries per AOSP libsparse
                if ctype == CHUNK_RAW and 12 + len(payload) > (max_download - 40):
                    if cur_chunks:
                        blob = _emit_sparse_slice(slice_start_blk, cur_chunks, cur_blks)
                        yield blob, cur_blks * blk_sz
                        slice_start_blk += cur_blks
                        cur_chunks = []
                        cur_bytes = 28 + 12
                        cur_blks = 0
                    mv_p = memoryview(payload)
                    p_off = 0
                    while p_off < len(payload):
                        take = min(max_payload_per_slice, len(payload) - p_off)
                        sub_blks = (take + blk_sz - 1) // blk_sz
                        sub_pay = bytes(mv_p[p_off:p_off + take])
                        if len(sub_pay) < sub_blks * blk_sz:
                            sub_pay = sub_pay + (b"\x00" * (sub_blks * blk_sz - len(sub_pay)))
                        sub_entry = struct.pack("<HHII", CHUNK_RAW, 0, sub_blks, 12 + len(sub_pay)) + sub_pay
                        blob = _emit_sparse_slice(slice_start_blk, [sub_entry], sub_blks)
                        yield blob, sub_blks * blk_sz
                        slice_start_blk += sub_blks
                        p_off += take
                    continue

                entry = chdr[:12] + payload
                if cur_chunks and cur_bytes + len(entry) > max_download:
                    blob = _emit_sparse_slice(slice_start_blk, cur_chunks, cur_blks)
                    yield blob, cur_blks * blk_sz
                    slice_start_blk += cur_blks
                    cur_chunks = []
                    cur_bytes = 28 + 12
                    cur_blks = 0
                cur_chunks.append(entry)
                cur_bytes += len(entry)
                cur_blks += c_blks
            if cur_chunks:
                blob = _emit_sparse_slice(slice_start_blk, cur_chunks, cur_blks)
                yield blob, cur_blks * blk_sz
        return

    # Raw image > max_download -> stream into 4096-byte Android sparse slices with
    # CHUNK_TYPE_DONT_CARE for slice offset and CHUNK_TYPE_FILL(0) for empty 64KB runs.
    blk_sz = 4096
    unit_sz = 65536  # 16 blocks = 64 KB scan unit
    zero_unit = b"\x00" * unit_sz
    safety_margin = max(512 * 1024, max_download // 512)
    max_wire = max(blk_sz * 16, max_download - safety_margin)
    max_raw_read = max(unit_sz, (max_wire // blk_sz) * blk_sz)

    with open(file_path, "rb") as f:
        slice_start_blk = 0
        while True:
            raw = f.read(max_raw_read)
            if not raw:
                break
            raw_read_len = len(raw)
            pad = (-raw_read_len) % blk_sz
            if pad:
                raw = raw + (b"\x00" * pad)

            slice_blks = len(raw) // blk_sz
            chunks = []
            if slice_start_blk > 0:
                chunks.append(struct.pack("<HHII", CHUNK_DONT_CARE, 0, slice_start_blk, 12))

            pos = 0
            n_len = len(raw)
            # C-speed SIMD zero-run detection via bytes.find(zero_unit)
            first_z = raw.find(zero_unit)
            if first_z == -1:
                chunks.append(struct.pack("<HHII", CHUNK_RAW, 0, slice_blks, 12 + n_len) + raw)
            else:
                mv = memoryview(raw)
                while pos < n_len:
                    z_pos = raw.find(zero_unit, pos)
                    if z_pos == -1:
                        seg = mv[pos:n_len]
                        r_blks = len(seg) // blk_sz
                        chunks.append(struct.pack("<HHII", CHUNK_RAW, 0, r_blks, 12 + len(seg)) + seg.tobytes())
                        break
                    # Align z_pos up to block boundary cleanly
                    rem = (z_pos - pos) % blk_sz
                    if rem:
                        z_pos += (blk_sz - rem)
                        if z_pos + unit_sz > n_len or mv[z_pos:z_pos + unit_sz] != zero_unit:
                            advance_to = min(n_len, pos + unit_sz)
                            seg = mv[pos:advance_to]
                            r_blks = len(seg) // blk_sz
                            chunks.append(struct.pack("<HHII", CHUNK_RAW, 0, r_blks, 12 + len(seg)) + seg.tobytes())
                            pos = advance_to
                            continue
                    if z_pos > pos:
                        seg = mv[pos:z_pos]
                        r_blks = len(seg) // blk_sz
                        chunks.append(struct.pack("<HHII", CHUNK_RAW, 0, r_blks, 12 + len(seg)) + seg.tobytes())
                        pos = z_pos
                    z_start = pos
                    while pos + unit_sz <= n_len and mv[pos:pos + unit_sz] == zero_unit:
                        pos += unit_sz
                    z_blks = (pos - z_start) // blk_sz
                    if z_blks > 0:
                        chunks.append(struct.pack("<HHIII", CHUNK_FILL, 0, z_blks, 16, 0))

            s_hdr = struct.pack(
                "<IHHHHIIII",
                SPARSE_MAGIC, 1, 0, 28, 12, blk_sz,
                slice_start_blk + slice_blks, len(chunks), 0,
            )
            blob = s_hdr + b"".join(chunks)
            yield blob, raw_read_len
            slice_start_blk += slice_blks


class FastbootClient:
    def __init__(self, transport: UsbEndpointTransport, log_cb: Optional[Callable[[str], None]] = None):
        self.t = transport
        self.log = log_cb or (lambda _: None)

    def _read_response(self, timeout_ms: int = 30000) -> Tuple[str, str]:
        infos = []
        while True:
            raw = self.t.read(4096, timeout_ms=timeout_ms)
            if not raw:
                return "FAIL", "Empty USB response"
            msg = raw.decode("utf-8", errors="replace")
            code = msg[:4]
            payload = msg[4:]
            if code == "INFO":
                infos.append(payload)
                self.log(f"(bootloader) {payload}")
            elif code in ("OKAY", "FAIL", "DATA"):
                if infos and payload:
                    return code, payload
                if infos and not payload:
                    return code, "\n".join(infos)
                return code, payload
            else:
                return "FAIL", msg

    def command(self, cmd: str, timeout_ms: int = 30000) -> Tuple[bool, str]:
        self.t.write(cmd.encode("utf-8"), timeout_ms=timeout_ms)
        code, payload = self._read_response(timeout_ms=timeout_ms)
        return code == "OKAY", payload

    def getvar(self, var_name: str) -> str:
        ok, payload = self.command(f"getvar:{var_name}", timeout_ms=5000)
        return payload.strip() if ok else ""

    def read_device_info(self) -> DeviceInfo:
        product = self.getvar("product") or "Unknown"
        slot = self.getvar("current-slot")
        userspace = self.getvar("is-userspace").lower() == "yes"
        unlocked = self.getvar("unlocked")
        max_dl_str = self.getvar("max-download-size")
        max_dl = 256 * 1024 * 1024
        if max_dl_str:
            try:
                max_dl = int(max_dl_str, 16) if max_dl_str.startswith("0x") else int(max_dl_str)
                max_dl = max(4 * 1024 * 1024, min(max_dl, 256 * 1024 * 1024))
            except Exception:
                pass
        return DeviceInfo(
            product=product,
            current_slot=slot,
            is_userspace=userspace,
            max_download_size=max_dl,
            unlocked=unlocked,
            vid=self.t.dev.idVendor,
            pid=self.t.dev.idProduct,
        )

    def flash_file(
        self,
        partition: str,
        file_path: str,
        max_download_size: int = 256 * 1024 * 1024,
        patch_vbmeta: bool = False,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_flag: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str]:
        total_size = os.path.getsize(file_path)
        if total_size <= 0:
            return False, f"Empty image file: {file_path}"

        # Small vbmeta patching in memory if requested
        if patch_vbmeta and "vbmeta" in partition.lower() and total_size <= 16 * 1024 * 1024:
            buf = bytearray(open(file_path, "rb").read())
            patch_vbmeta_disable_flags(buf)
            return self._send_and_flash_bytes(partition, bytes(buf), progress_cb, cancel_flag=cancel_flag)

        import queue
        q: queue.Queue = queue.Queue(maxsize=1)
        _SENTINEL = object()

        def _producer():
            try:
                for item in split_sparse_if_needed(file_path, max_download_size):
                    while not (cancel_flag and cancel_flag()):
                        try:
                            q.put((item, None), timeout=0.25)
                            break
                        except queue.Full:
                            continue
                    if cancel_flag and cancel_flag():
                        break
            except Exception as exc:
                while not (cancel_flag and cancel_flag()):
                    try:
                        q.put((None, exc), timeout=0.25)
                        break
                    except queue.Full:
                        continue
            finally:
                while not (cancel_flag and cancel_flag()):
                    try:
                        q.put((_SENTINEL, None), timeout=0.25)
                        break
                    except queue.Full:
                        continue

        threading.Thread(target=_producer, daemon=True).start()
        sent_total = 0
        while True:
            while True:
                if cancel_flag and cancel_flag():
                    return False, "Cancelled"
                try:
                    item, exc = q.get(timeout=0.5)
                    break
                except queue.Empty:
                    continue
            if item is _SENTINEL:
                break
            if exc is not None:
                return False, str(exc)
            chunk_bytes, chunk_len = item
            if cancel_flag and cancel_flag():
                return False, "Cancelled"
            wire_len = max(1, len(chunk_bytes))
            ok, err = self._send_and_flash_bytes(
                partition,
                chunk_bytes,
                lambda c, t, st=sent_total, cl=chunk_len, wl=wire_len: (
                    progress_cb(min(total_size, st + int((c * cl) / wl)), total_size)
                    if progress_cb else None
                ),
                cancel_flag=cancel_flag,
            )
            if not ok:
                return False, err
            sent_total += chunk_len
        if progress_cb:
            progress_cb(total_size, total_size)
        return True, "OK"

    def _send_and_flash_bytes(
        self,
        partition: str,
        data: bytes,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_flag: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str]:
        size = len(data)
        self.t.write(f"download:{size:08x}".encode("utf-8"), timeout_ms=15000)
        code, payload = self._read_response(timeout_ms=15000)
        if code != "DATA":
            return False, f"Download rejected: {code} {payload}"

        # Stream in 1MB WinUSB-safe chunks via zero-copy array('B')
        mv = memoryview(data)
        step = 1024 * 1024
        pos = 0
        while pos < size:
            if cancel_flag and cancel_flag():
                return False, "Cancelled"
            end = min(size, pos + step)
            self.t.write(mv[pos:end], timeout_ms=30000)
            pos = end
            if progress_cb:
                progress_cb(pos, size)

        code, payload = self._read_response(timeout_ms=60000)
        if code != "OKAY":
            return False, f"Download failed: {code} {payload}"

        self.t.write(f"flash:{partition}".encode("utf-8"), timeout_ms=30000)
        code, payload = self._read_response(timeout_ms=180000)
        if code != "OKAY":
            return False, f"Flash failed: {code} {payload}"
        return True, payload


# ---------------------------------------------------------------------------
# Native ADB + Sideload-Host Protocol (Pure Python, no adb.exe required)
# ---------------------------------------------------------------------------

A_SYNC = 0x434E5953
A_CNXN = 0x4E584E43
A_OPEN = 0x4E45504F
A_OKAY = 0x59414B4F
A_CLSE = 0x45534C43
A_WRTE = 0x45545257
A_AUTH = 0x48545541

ADB_VERSION = 0x01000000
MAX_PAYLOAD = 256 * 1024
AUTH_TOKEN = 1
AUTH_SIGNATURE = 2
AUTH_RSAPUBLICKEY = 3


def _adb_key_dir() -> str:
    if os.name == "nt":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
        return os.path.join(base, "LeafFlasher")
    return os.path.join(os.path.expanduser("~"), ".android")


def _load_or_create_adb_key():
    key_dir = _adb_key_dir()
    os.makedirs(key_dir, exist_ok=True)
    priv_path = os.path.join(key_dir, "adbkey")
    if os.path.exists(priv_path):
        with open(priv_path, "rb") as f:
            priv = serialization.load_pem_private_key(f.read(), password=None)
    else:
        priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = priv.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        with open(priv_path, "wb") as f:
            f.write(pem)
    return priv


def _aosp_pubkey_bytes(priv) -> bytes:
    pub = priv.public_key()
    nums = pub.public_numbers()
    n = nums.n
    # 2048-bit = 64 32-bit words
    words = 64
    r32 = 1 << 32
    n0inv = (-pow(n, -1, r32)) & 0xFFFFFFFF
    r = 1 << (words * 32)
    rr = pow(r, 2, n)

    def to_le_words(val: int) -> bytes:
        out = bytearray()
        for _ in range(words):
            out += struct.pack("<I", val & 0xFFFFFFFF)
            val >>= 32
        return bytes(out)

    struct_bytes = struct.pack("<II", words, n0inv) + to_le_words(n) + to_le_words(rr) + struct.pack("<I", nums.e)
    import base64
    b64 = base64.b64encode(struct_bytes).decode("ascii")
    return f"{b64} leaf@leafflasher\x00".encode("ascii")


class AdbClient:
    def __init__(self, transport: UsbEndpointTransport):
        self.t = transport
        self.maxdata = MAX_PAYLOAD
        self.banner = ""
        self._priv = _load_or_create_adb_key()

    def _send_packet(self, cmd: int, arg0: int, arg1: int, payload: bytes = b""):
        csum = sum(payload) & 0xFFFFFFFF
        magic = cmd ^ 0xFFFFFFFF
        hdr = struct.pack("<IIIIII", cmd, arg0, arg1, len(payload), csum, magic)
        self.t.write(hdr, timeout_ms=10000)
        if payload:
            self.t.write(payload, timeout_ms=15000)

    def _recv_packet(self, timeout_ms: int = 10000) -> Tuple[int, int, int, bytes]:
        hdr = b""
        while len(hdr) < 24:
            chunk = self.t.read(24 - len(hdr), timeout_ms=timeout_ms)
            if not chunk:
                raise TimeoutError("ADB USB read timeout")
            hdr += chunk
        cmd, arg0, arg1, length, csum, magic = struct.unpack("<IIIIII", hdr)
        payload = b""
        while len(payload) < length:
            chunk = self.t.read(length - len(payload), timeout_ms=timeout_ms)
            if not chunk:
                raise TimeoutError("ADB payload read timeout")
            payload += chunk
        return cmd, arg0, arg1, payload

    def connect(self) -> DeviceMode:
        self._send_packet(A_CNXN, ADB_VERSION, MAX_PAYLOAD, b"host::features=shell_v2,cmd\x00")
        sent_sig = False
        deadline = time.time() + 8.0
        while time.time() < deadline:
            cmd, arg0, arg1, payload = self._recv_packet(timeout_ms=5000)
            if cmd == A_CNXN:
                self.maxdata = min(MAX_PAYLOAD, arg1 or MAX_PAYLOAD)
                self.banner = payload.decode("utf-8", errors="replace").rstrip("\x00")
                if self.banner.startswith("sideload::"):
                    return DeviceMode.ADB_SIDELOAD
                if self.banner.startswith("recovery::"):
                    return DeviceMode.ADB_RECOVERY
                return DeviceMode.ADB
            elif cmd == A_AUTH and arg0 == AUTH_TOKEN:
                if not sent_sig:
                    sig = self._priv.sign(
                        payload,
                        padding.PKCS1v15(),
                        hashes.SHA1(),
                    )
                    self._send_packet(A_AUTH, AUTH_SIGNATURE, 0, sig)
                    sent_sig = True
                else:
                    self._send_packet(A_AUTH, AUTH_RSAPUBLICKEY, 0, _aosp_pubkey_bytes(self._priv))
        raise TimeoutError("Awaiting USB debugging authorization on target phone")

    def open_service(self, service: str) -> int:
        local_id = 1
        self._send_packet(A_OPEN, local_id, 0, service.encode("utf-8") + b"\x00")
        while True:
            cmd, arg0, arg1, payload = self._recv_packet(timeout_ms=10000)
            if cmd == A_OKAY and arg1 == local_id:
                return arg0
            if cmd == A_CLSE:
                raise RuntimeError(f"Service '{service}' closed by device")

    def shell_or_reboot(self, service: str) -> str:
        remote_id = self.open_service(service)
        out = bytearray()
        deadline = time.time() + 6.0
        while time.time() < deadline:
            try:
                cmd, arg0, arg1, payload = self._recv_packet(timeout_ms=1500)
                if cmd == A_WRTE and arg1 == 1:
                    out += payload
                    self._send_packet(A_OKAY, 1, remote_id)
                elif cmd == A_CLSE:
                    self._send_packet(A_CLSE, 1, remote_id)
                    break
            except Exception:
                break
        return out.decode("utf-8", errors="replace")

    def sideload_zip(
        self,
        zip_path: str,
        progress_cb: Optional[Callable[[int, int], None]] = None,
        cancel_flag: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, str]:
        total_size = os.path.getsize(zip_path)
        block_size = 65536
        remote_id = self.open_service(f"sideload-host:{total_size}:{block_size}")
        local_id = 1
        with open(zip_path, "rb") as f:
            while True:
                if cancel_flag and cancel_flag():
                    self._send_packet(A_CLSE, local_id, remote_id)
                    return False, "Sideload cancelled"
                cmd, arg0, arg1, payload = self._recv_packet(timeout_ms=60000)
                if cmd == A_WRTE and arg1 == local_id:
                    self._send_packet(A_OKAY, local_id, remote_id)
                    req = payload.decode("ascii", errors="ignore").strip("\x00")
                    if req.startswith("DONEDONE") or req == "DONEDONE":
                        if progress_cb:
                            progress_cb(total_size, total_size)
                        return True, "Sideload complete"
                    if req.startswith("FAIL"):
                        return False, f"Device reported failure: {req}"
                    try:
                        blk_idx = int(req)
                    except ValueError:
                        continue
                    offset = blk_idx * block_size
                    f.seek(offset)
                    chunk = f.read(block_size)
                    if not chunk:
                        continue
                    self._send_packet(A_WRTE, local_id, remote_id, chunk)
                    # Wait for OKAY ack
                    while True:
                        c2, a0, a1, _ = self._recv_packet(timeout_ms=30000)
                        if c2 == A_OKAY and a1 == local_id:
                            break
                        if c2 == A_CLSE:
                            return True, "Sideload stream finished"
                    if progress_cb:
                        progress_cb(min(total_size, offset + len(chunk)), total_size)
                elif cmd == A_CLSE:
                    return True, "Sideload finished"
