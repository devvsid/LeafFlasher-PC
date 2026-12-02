import bz2
import hashlib
import io
import lzma
import os
import struct
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set, Tuple

import zstandard as zstd

PAYLOAD_MAGIC = 0x43724155  # "CrAU"

CORE_STEMS = {
    "boot", "init_boot", "vendor_boot", "vendor_kernel_boot", "pvmfw",
    "recovery", "dtbo", "vbmeta", "bootloader", "radio",
    "system", "vendor", "product", "system_ext", "odm", "super", "userdata", "metadata"
}
VBMETA_PREFIX = "vbmeta"
LOGICAL_STEMS = {
    "system", "vendor", "product", "system_ext", "odm",
    "system_dlkm", "vendor_dlkm", "odm_dlkm",
    "mi_ext", "odm_ext", "oem_dlkm", "vendor_custom",
    "my_product", "my_stock", "my_heytap", "my_bigball",
    "my_manifest", "my_region", "my_company", "my_carrier",
    "my_engineering", "my_preload", "my_version", "my_custom", "special_preload"
}


def normalize_stem(name: str) -> str:
    base = os.path.basename(name).lower()
    for ext in (".img", ".bin", ".raw"):
        if base.endswith(ext):
            base = base[:-len(ext)]
            break
    if base.startswith("bootloader-"):
        return "bootloader"
    if base.startswith("radio-"):
        return "radio"
    if "super_empty" in base:
        return "super_empty"
    if base.endswith("_a") or base.endswith("_b"):
        base = base[:-2]
    return base


def classify_category(name: str) -> str:
    stem = normalize_stem(name)
    if stem == "super_empty" or stem == "super":
        return "Super Wipe" if "empty" in stem else "Logical"
    if stem.startswith(VBMETA_PREFIX):
        return "VBMeta"
    if stem in LOGICAL_STEMS or stem.endswith("_dlkm") or stem.startswith("my_"):
        return "Logical"
    if stem in CORE_STEMS:
        return "Core"
    return "Firmware"


@dataclass
class Extent:
    start_block: int
    num_blocks: int


@dataclass
class InstallOperation:
    op_type: int  # 0=REPLACE, 1=REPLACE_BZ, 6=ZERO, 7=DISCARD, 8=REPLACE_XZ, 11=ZSTD
    data_offset: int
    data_length: int
    dst_extents: List[Extent]
    data_sha256: bytes = b""


@dataclass
class PartitionInfo:
    name: str
    size: int
    operations: List[InstallOperation]
    expected_sha256: bytes = b""


@dataclass
class ZipPartitionEntry:
    id: str
    name: str
    output_file_name: str
    size_bytes: int
    origin: str  # "PAYLOAD_BIN" or "DIRECT_ZIP_ENTRY"
    category: str
    zip_entry_path: str = ""


class _ProtoReader:
    def __init__(self, buf: bytes):
        self.buf = buf
        self.pos = 0
        self.n = len(buf)

    def has_more(self) -> bool:
        return self.pos < self.n

    def read_varint(self) -> int:
        res = 0
        shift = 0
        while self.pos < self.n and shift < 64:
            b = self.buf[self.pos]
            self.pos += 1
            res |= (b & 0x7F) << shift
            if not (b & 0x80):
                return res
            shift += 7
        return res

    def read_bytes(self) -> bytes:
        ln = self.read_varint()
        if ln < 0 or self.pos + ln > self.n:
            return b""
        out = self.buf[self.pos:self.pos + ln]
        self.pos += ln
        return out

    def skip_field(self, wire: int):
        if wire == 0:
            self.read_varint()
        elif wire == 1:
            self.pos = min(self.n, self.pos + 8)
        elif wire == 2:
            ln = self.read_varint()
            self.pos = min(self.n, self.pos + max(0, ln))
        elif wire == 5:
            self.pos = min(self.n, self.pos + 4)
        else:
            self.pos = self.n


def _parse_extent(buf: bytes) -> Extent:
    r = _ProtoReader(buf)
    start_b = 0
    num_b = 0
    while r.has_more():
        tag = r.read_varint()
        fn, wt = tag >> 3, tag & 7
        if fn == 1 and wt == 0:
            start_b = r.read_varint()
        elif fn == 2 and wt == 0:
            num_b = r.read_varint()
        else:
            r.skip_field(wt)
    return Extent(start_b, num_b)


def _parse_op(buf: bytes) -> InstallOperation:
    r = _ProtoReader(buf)
    op_type = 0
    data_off = 0
    data_len = 0
    extents = []
    data_sha256 = b""
    while r.has_more():
        tag = r.read_varint()
        fn, wt = tag >> 3, tag & 7
        if fn == 1 and wt == 0:
            op_type = r.read_varint()
        elif fn == 2 and wt == 0:
            data_off = r.read_varint()
        elif fn == 3 and wt == 0:
            data_len = r.read_varint()
        elif fn == 6 and wt == 2:
            extents.append(_parse_extent(r.read_bytes()))
        elif fn == 7 and wt == 2:
            data_sha256 = r.read_bytes()
        else:
            r.skip_field(wt)
    return InstallOperation(op_type, data_off, data_len, extents, data_sha256)


def _parse_partition(buf: bytes, summary_only: bool = False) -> PartitionInfo:
    r = _ProtoReader(buf)
    name = ""
    size = 0
    ops = []
    expected_sha = b""
    while r.has_more():
        tag = r.read_varint()
        fn, wt = tag >> 3, tag & 7
        if fn == 1 and wt == 2:
            name = r.read_bytes().decode("utf-8", errors="replace")
        elif fn == 7 and wt == 2:
            sub = _ProtoReader(r.read_bytes())
            while sub.has_more():
                st = sub.read_varint()
                sfn, swt = st >> 3, st & 7
                if sfn == 1 and swt == 0:
                    size = sub.read_varint()
                elif sfn == 2 and swt == 2:
                    expected_sha = sub.read_bytes()
                else:
                    sub.skip_field(swt)
        elif fn == 8 and wt == 2 and not summary_only:
            ops.append(_parse_op(r.read_bytes()))
        else:
            r.skip_field(wt)
    return PartitionInfo(name, size, ops, expected_sha)


def parse_manifest(manifest_bytes: bytes, summary_only: bool = False) -> Tuple[int, List[PartitionInfo]]:
    r = _ProtoReader(manifest_bytes)
    block_size = 4096
    parts = []
    while r.has_more():
        tag = r.read_varint()
        fn, wt = tag >> 3, tag & 7
        if fn == 3 and wt == 0:
            block_size = r.read_varint() or 4096
        elif fn == 13 and wt == 2:
            p = _parse_partition(r.read_bytes(), summary_only=summary_only)
            if p.name:
                parts.append(p)
        else:
            r.skip_field(wt)
    return block_size, parts


def _read_payload_header(f) -> Tuple[int, int, int, int]:
    hdr = f.read(20)
    if len(hdr) < 20:
        raise ValueError("Truncated payload header")
    magic, fmt_ver, manifest_sz = struct.unpack(">IQQ", hdr)
    if magic != PAYLOAD_MAGIC:
        raise ValueError(f"Invalid payload magic: 0x{magic:08x}")
    sig_sz = 0
    manifest_off = 20
    if fmt_ver >= 2:
        sig_bytes = f.read(4)
        if len(sig_bytes) < 4:
            raise ValueError("Truncated v2 header")
        sig_sz = struct.unpack(">I", sig_bytes)[0]
        manifest_off = 24
    if manifest_sz <= 0 or manifest_sz > 64 * 1024 * 1024:
        raise ValueError(f"Invalid manifest size: {manifest_sz}")
    data_start = manifest_off + manifest_sz + sig_sz
    return fmt_ver, manifest_sz, manifest_off, data_start


def _find_stored_zip_entry_offset(zip_path: str, member_name: str) -> Optional[Tuple[int, int]]:
    """Returns (data_offset, uncompressed_size) if member is STORED (method 0) in zip."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        info = zf.getinfo(member_name)
        if info.compress_type != zipfile.ZIP_STORED:
            return None
        with open(zip_path, "rb") as raw:
            raw.seek(info.header_offset)
            loc = raw.read(30)
            if len(loc) < 30 or loc[:4] != b"PK\x03\x04":
                return None
            name_len, extra_len = struct.unpack("<HH", loc[26:30])
            return info.header_offset + 30 + name_len + extra_len, info.file_size


def _sort_priority(stem: str) -> int:
    order = {
        "init_boot": 0, "boot": 1, "vendor_boot": 2, "vendor_kernel_boot": 3,
        "recovery": 4, "dtbo": 5, "vbmeta": 6, "vbmeta_system": 7, "vbmeta_vendor": 7
    }
    if stem in order:
        return order[stem]
    cat = classify_category(stem)
    return {"Core": 8, "VBMeta": 9, "Firmware": 10, "Extra": 11, "Super Wipe": 12}.get(cat, 13)


def inspect_rom_archive(archive_path: str) -> List[ZipPartitionEntry]:
    entries: List[ZipPartitionEntry] = []
    with open(archive_path, "rb") as f:
        magic = f.read(4)
    if len(magic) == 4 and struct.unpack(">I", magic)[0] == PAYLOAD_MAGIC:
        with open(archive_path, "rb") as f:
            _, manifest_sz, _, _ = _read_payload_header(f)
            mbytes = f.read(manifest_sz)
        _, parts = parse_manifest(mbytes, summary_only=True)
        for p in parts:
            entries.append(ZipPartitionEntry(
                id=f"PAYLOAD:{p.name}",
                name=p.name,
                output_file_name=f"{p.name}.img",
                size_bytes=max(0, p.size),
                origin="PAYLOAD_BIN",
                category=classify_category(p.name),
            ))
    else:
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                clean = info.filename.replace("\\", "/").split("/")[-1]
                if clean.lower() == "payload.bin":
                    with zf.open(info, "r") as pf:
                        _, manifest_sz, _, _ = _read_payload_header(pf)
                        mbytes = pf.read(manifest_sz)
                    _, parts = parse_manifest(mbytes, summary_only=True)
                    for p in parts:
                        entries.append(ZipPartitionEntry(
                            id=f"PAYLOAD:{p.name}",
                            name=p.name,
                            output_file_name=f"{p.name}.img",
                            size_bytes=max(0, p.size),
                            origin="PAYLOAD_BIN",
                            category=classify_category(p.name),
                        ))
                elif clean.lower().endswith((".img", ".bin", ".raw")):
                    stem = normalize_stem(clean)
                    entries.append(ZipPartitionEntry(
                        id=f"ZIP:{info.filename}",
                        name=os.path.splitext(clean)[0],
                        output_file_name=clean,
                        size_bytes=max(0, info.file_size),
                        origin="DIRECT_ZIP_ENTRY",
                        category=classify_category(stem),
                        zip_entry_path=info.filename,
                    ))

    entries.sort(key=lambda e: (_sort_priority(normalize_stem(e.name)), e.output_file_name.lower(), e.id))
    return entries


def _decompress_bytes(comp_data: bytes, op_type: int) -> bytes:
    if len(comp_data) >= 6 and comp_data[:6] == b"\xfd7zXZ\x00":
        return lzma.decompress(comp_data)
    if len(comp_data) >= 4 and comp_data[:4] == b"\x28\xb5\x2f\xfd":
        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(comp_data)) as r:
            return r.read()
    if len(comp_data) >= 3 and comp_data[:3] == b"BZh":
        return bz2.decompress(comp_data)
    if op_type == 1:
        return bz2.decompress(comp_data)
    if op_type == 8:
        return lzma.decompress(comp_data)
    if op_type == 11:
        dctx = zstd.ZstdDecompressor()
        with dctx.stream_reader(io.BytesIO(comp_data)) as r:
            return r.read()
    return comp_data


def _extract_payload_from_seekable(
    src_path: str,
    base_offset: int,
    output_dir: str,
    target_names: Optional[Set[str]],
    progress_cb: Optional[Callable[[int, int, float, str], None]],
    cancel_flag: Optional[Callable[[], bool]],
) -> List[str]:
    os.makedirs(output_dir, exist_ok=True)
    with open(src_path, "rb") as f:
        f.seek(base_offset)
        _, manifest_sz, _, data_start = _read_payload_header(f)
        mbytes = f.read(manifest_sz)
    block_size, parts = parse_manifest(mbytes, summary_only=False)
    if target_names is not None:
        lower_targets = {t.lower() for t in target_names}
        parts = [p for p in parts if p.name.lower() in lower_targets]

    total_bytes = max(1, sum(max(0, p.size) for p in parts))
    total_count = len(parts)
    written_lock = threading.Lock()
    written_total = 0
    done_count = 0
    active_workers: Dict[str, Tuple[int, int]] = {}  # name -> (bytes_done, total_bytes)
    start_ts = time.time()

    def _emit(label: str):
        if progress_cb:
            elapsed = max(0.1, time.time() - start_ts)
            speed = (written_total / (1024 * 1024)) / elapsed
            # Attach active worker list as a formatted summary on label if needed, or callback
            workers_snap = [(k, v[0], v[1]) for k, v in list(active_workers.items())[:4]]
            progress_cb(written_total, total_bytes, speed, f"{label}|{done_count}/{total_count}|" + ";".join(f"{n}:{int((d*100)/max(1,t))}" for n, d, t in workers_snap))

    def worker(part: PartitionInfo) -> str:
        nonlocal written_total, done_count
        out_path = os.path.join(output_dir, f"{part.name}.img")
        with written_lock:
            active_workers[part.name] = (0, max(1, part.size))
        with open(src_path, "rb") as rf, open(out_path, "wb") as wf:
            if part.size > 0:
                wf.truncate(part.size)
            last_report = 0.0
            part_written = 0
            part_cov = 0
            for op in part.operations:
                if cancel_flag and cancel_flag():
                    raise InterruptedError("Extraction cancelled")
                op_bytes = sum(e.num_blocks * block_size for e in op.dst_extents)
                if op.op_type not in (6, 7) and op.data_length > 0:
                    rf.seek(base_offset + data_start + op.data_offset)
                    comp = rf.read(op.data_length)
                    if len(comp) != op.data_length:
                        raise IOError(f"Short read on {part.name} op ({len(comp)} / {op.data_length})")
                    if op.data_sha256 and hashlib.sha256(comp).digest() != op.data_sha256:
                        raise ValueError(f"Operation SHA-256 mismatch in {part.name}.img")
                    raw = comp if op.op_type == 0 else _decompress_bytes(comp, op.op_type)
                    pos = 0
                    for ext in op.dst_extents:
                        n = min(ext.num_blocks * block_size, len(raw) - pos)
                        if n > 0:
                            wf.seek(ext.start_block * block_size)
                            wf.write(raw[pos:pos + n])
                            pos += n
                part_written += op_bytes
                part_cov += op_bytes
                now = time.time()
                if now - last_report >= 0.12:
                    last_report = now
                    with written_lock:
                        written_total = min(total_bytes, written_total + part_written)
                        part_written = 0
                        active_workers[part.name] = (min(part.size, part_cov), max(1, part.size))
                        _emit(f"{part.name}.img")
            if part_written > 0:
                with written_lock:
                    written_total = min(total_bytes, written_total + part_written)
                    active_workers[part.name] = (part.size, max(1, part.size))
                    _emit(f"{part.name}.img")
        # Full output partition SHA-256 verification (matches Android / otaripper)
        if part.expected_sha256:
            h = hashlib.sha256()
            with open(out_path, "rb") as vf:
                while True:
                    blk = vf.read(1024 * 1024)
                    if not blk:
                        break
                    h.update(blk)
            if h.digest() != part.expected_sha256:
                try:
                    os.remove(out_path)
                except Exception:
                    pass
                raise ValueError(f"SHA-256 verification failed for {part.name}.img")
        with written_lock:
            active_workers.pop(part.name, None)
            done_count += 1
            _emit(f"{part.name}.img")
        return out_path

    workers = max(2, min(6, (os.cpu_count() or 4)))
    out_files = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(worker, p) for p in parts]
        for fut in as_completed(futs):
            out_files.append(fut.result())
    if progress_cb:
        elapsed = max(0.1, time.time() - start_ts)
        progress_cb(total_bytes, total_bytes, (total_bytes / (1024 * 1024)) / elapsed, "Complete")
    return out_files


def extract_selected_partitions(
    archive_path: str,
    selected: List[ZipPartitionEntry],
    output_dir: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> List[str]:
    os.makedirs(output_dir, exist_ok=True)
    out_files: List[str] = []

    payload_sels = [e for e in selected if e.origin == "PAYLOAD_BIN"]
    direct_sels = [e for e in selected if e.origin == "DIRECT_ZIP_ENTRY"]

    if payload_sels:
        targets = {e.name for e in payload_sels}
        with open(archive_path, "rb") as f:
            magic = f.read(4)
        if len(magic) == 4 and struct.unpack(">I", magic)[0] == PAYLOAD_MAGIC:
            out_files.extend(_extract_payload_from_seekable(archive_path, 0, output_dir, targets, progress_cb, cancel_flag))
        else:
            # Find payload.bin in zip
            payload_member = None
            with zipfile.ZipFile(archive_path, "r") as zf:
                for info in zf.infolist():
                    if not info.is_dir() and info.filename.replace("\\", "/").split("/")[-1].lower() == "payload.bin":
                        payload_member = info.filename
                        break
            if payload_member:
                loc = _find_stored_zip_entry_offset(archive_path, payload_member)
                if loc is not None:
                    out_files.extend(_extract_payload_from_seekable(archive_path, loc[0], output_dir, targets, progress_cb, cancel_flag))
                else:
                    # Extract compressed payload.bin to temp file then dump
                    tmp_payload = os.path.join(output_dir, ".tmp_payload.bin")
                    try:
                        with zipfile.ZipFile(archive_path, "r") as zf, zf.open(payload_member, "r") as src, open(tmp_payload, "wb") as dst:
                            while True:
                                if cancel_flag and cancel_flag():
                                    raise InterruptedError("Cancelled")
                                chunk = src.read(1024 * 1024)
                                if not chunk:
                                    break
                                dst.write(chunk)
                        out_files.extend(_extract_payload_from_seekable(tmp_payload, 0, output_dir, targets, progress_cb, cancel_flag))
                    finally:
                        if os.path.exists(tmp_payload):
                            os.remove(tmp_payload)

    if direct_sels:
        total_d = max(1, sum(max(0, e.size_bytes) for e in direct_sels))
        done_d = 0
        t0 = time.time()
        with zipfile.ZipFile(archive_path, "r") as zf:
            for e in direct_sels:
                if cancel_flag and cancel_flag():
                    raise InterruptedError("Cancelled")
                out_path = os.path.join(output_dir, e.output_file_name)
                with zf.open(e.zip_entry_path, "r") as src, open(out_path, "wb") as dst:
                    while True:
                        if cancel_flag and cancel_flag():
                            raise InterruptedError("Cancelled")
                        buf = src.read(1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                        done_d += len(buf)
                        if progress_cb:
                            elapsed = max(0.1, time.time() - t0)
                            progress_cb(min(total_d, done_d), total_d, (done_d / (1024 * 1024)) / elapsed, e.output_file_name)
                out_files.append(out_path)

    return out_files


def extract_full_rom_zip(
    archive_path: str,
    output_dir: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
) -> List[str]:
    entries = inspect_rom_archive(archive_path)
    if any(e.origin == "PAYLOAD_BIN" for e in entries):
        payload_entries = [e for e in entries if e.origin == "PAYLOAD_BIN"]
        return extract_selected_partitions(archive_path, payload_entries, output_dir, progress_cb, cancel_flag)
    # Standard Fastboot ZIP: extract all files
    os.makedirs(output_dir, exist_ok=True)
    with zipfile.ZipFile(archive_path, "r") as zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        total = max(1, sum(max(0, m.file_size) for m in members))
        done = 0
        t0 = time.time()
        out = []
        for m in members:
            if cancel_flag and cancel_flag():
                raise InterruptedError("Cancelled")
            dest = os.path.join(output_dir, m.filename.replace("/", os.sep))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(m, "r") as src, open(dest, "wb") as dst:
                while True:
                    buf = src.read(1024 * 1024)
                    if not buf:
                        break
                    dst.write(buf)
                    done += len(buf)
                    if progress_cb:
                        elapsed = max(0.1, time.time() - t0)
                        progress_cb(min(total, done), total, (done / (1024 * 1024)) / elapsed, os.path.basename(dest))
            out.append(dest)
        return out
