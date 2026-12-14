import bz2
import gzip
import hashlib
import io
import lzma
import os
import shutil
import struct
import tarfile
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set, Tuple

import zstandard as zstd

try:
    import py7zr
except ImportError:
    py7zr = None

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


def _open_tar_reader(archive_path: str, kind: str):
    if kind == "tar.zst":
        if zstd is None:
            raise RuntimeError("zstandard is required for .tar.zst archives")
        raw = open(archive_path, "rb")
        zr = zstd.ZstdDecompressor().stream_reader(raw)
        tf = tarfile.open(fileobj=zr, mode="r|*")
        return tf, (zr, raw)
    mode_map = {"tar": "r:", "tar.gz": "r:gz", "tar.xz": "r:xz", "tar.bz2": "r:bz2"}
    tf = tarfile.open(archive_path, mode_map.get(kind, "r:*"))
    return tf, ()


def inspect_rom_archive(archive_path: str) -> List[ZipPartitionEntry]:
    entries: List[ZipPartitionEntry] = []
    kind = _detect_archive_kind(archive_path)
    if kind == "payload":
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
    elif kind == "zip":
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
    elif kind == "7z":
        if py7zr is None:
            raise RuntimeError("py7zr is required to inspect .7z archives")
        payload_member = None
        with py7zr.SevenZipFile(archive_path, mode="r") as z7:
            for info in z7.list():
                if info.is_directory:
                    continue
                clean = info.filename.replace("\\", "/").split("/")[-1]
                if clean.lower() == "payload.bin":
                    payload_member = info.filename
                elif clean.lower().endswith((".img", ".bin", ".raw")):
                    stem = normalize_stem(clean)
                    entries.append(ZipPartitionEntry(
                        id=f"SEVENZ:{info.filename}",
                        name=os.path.splitext(clean)[0],
                        output_file_name=clean,
                        size_bytes=max(0, int(info.uncompressed or 0)),
                        origin="ARCHIVE_CONTAINER",
                        category=classify_category(stem),
                        zip_entry_path=info.filename,
                    ))
        if payload_member and not any(e.origin == "PAYLOAD_BIN" for e in entries):
            import tempfile
            tmp_dir = tempfile.mkdtemp(prefix="leaf_7z_inspect_")
            try:
                with py7zr.SevenZipFile(archive_path, mode="r") as z7:
                    z7.extract(path=tmp_dir, targets=[payload_member])
                pfile = os.path.join(tmp_dir, payload_member.replace("/", os.sep))
                if os.path.isfile(pfile):
                    entries.extend(inspect_rom_archive(pfile))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)
    elif kind.startswith("tar"):
        tf, extras = _open_tar_reader(archive_path, kind)
        try:
            for m in tf:
                if not m.isfile():
                    continue
                clean = m.name.replace("\\", "/").split("/")[-1]
                if clean.lower() == "payload.bin":
                    pf = tf.extractfile(m)
                    if pf is not None:
                        with pf:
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
                        id=f"TAR:{m.name}",
                        name=os.path.splitext(clean)[0],
                        output_file_name=clean,
                        size_bytes=max(0, int(m.size or 0)),
                        origin="ARCHIVE_CONTAINER",
                        category=classify_category(stem),
                        zip_entry_path=m.name,
                    ))
        finally:
            tf.close()
            for h in extras:
                try:
                    h.close()
                except Exception:
                    pass
    elif kind in ("gz", "xz", "bz2", "zst"):
        inner_name = _strip_single_comp_ext(os.path.basename(archive_path))
        if inner_name.lower().endswith((".img", ".bin", ".raw")):
            stem = normalize_stem(inner_name)
            entries.append(ZipPartitionEntry(
                id=f"STREAM:{inner_name}",
                name=os.path.splitext(inner_name)[0],
                output_file_name=inner_name,
                size_bytes=max(0, os.path.getsize(archive_path)),
                origin="ARCHIVE_CONTAINER",
                category=classify_category(stem),
                zip_entry_path=inner_name,
            ))
    else:
        raise ValueError(f"Unsupported archive format: {os.path.basename(archive_path)}")

    entries.sort(key=lambda e: (_sort_priority(normalize_stem(e.name)), e.output_file_name.lower(), e.id))
    return entries


_TLS = threading.local()


def _get_zstd_decompressor():
    if zstd is None:
        raise RuntimeError("zstandard is required for zstd payload operations")
    dctx = getattr(_TLS, "zstd_dctx", None)
    if dctx is None:
        dctx = zstd.ZstdDecompressor()
        _TLS.zstd_dctx = dctx
    return dctx


def _decompress_bytes(comp_data: bytes, op_type: int) -> bytes:
    if len(comp_data) >= 6 and comp_data[:6] == b"\xfd7zXZ\x00":
        return lzma.decompress(comp_data)
    if len(comp_data) >= 4 and comp_data[:4] == b"\x28\xb5\x2f\xfd":
        return _get_zstd_decompressor().decompress(comp_data)
    if len(comp_data) >= 3 and comp_data[:3] == b"BZh":
        return bz2.decompress(comp_data)
    if op_type == 1:
        return bz2.decompress(comp_data)
    if op_type == 8:
        return lzma.decompress(comp_data)
    if op_type == 11:
        return _get_zstd_decompressor().decompress(comp_data)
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
        with open(src_path, "rb", buffering=4 * 1024 * 1024) as rf, open(out_path, "wb", buffering=4 * 1024 * 1024) as wf:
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
                    blk = vf.read(4 * 1024 * 1024)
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

    workers = max(4, min(10, (os.cpu_count() or 4)))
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
    archive_sels = [e for e in selected if e.origin == "ARCHIVE_CONTAINER"]
    kind = _detect_archive_kind(archive_path)

    if payload_sels:
        targets = {e.name for e in payload_sels}
        if kind == "payload":
            out_files.extend(_extract_payload_from_seekable(archive_path, 0, output_dir, targets, progress_cb, cancel_flag))
        elif kind == "zip":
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
                    tmp_payload = os.path.join(output_dir, ".tmp_payload.bin")
                    try:
                        with zipfile.ZipFile(archive_path, "r") as zf, zf.open(payload_member, "r") as src, open(tmp_payload, "wb", buffering=4 * 1024 * 1024) as dst:
                            while True:
                                if cancel_flag and cancel_flag():
                                    raise InterruptedError("Cancelled")
                                chunk = src.read(4 * 1024 * 1024)
                                if not chunk:
                                    break
                                dst.write(chunk)
                        out_files.extend(_extract_payload_from_seekable(tmp_payload, 0, output_dir, targets, progress_cb, cancel_flag))
                    finally:
                        if os.path.exists(tmp_payload):
                            os.remove(tmp_payload)
        else:
            import tempfile
            tmp_payload_dir = tempfile.mkdtemp(prefix="leaf_payload_ext_")
            try:
                tmp_payload = os.path.join(tmp_payload_dir, "payload.bin")
                if kind == "7z":
                    with py7zr.SevenZipFile(archive_path, mode="r") as z7:
                        pm = next((i.filename for i in z7.list() if not i.is_directory and i.filename.replace("\\", "/").split("/")[-1].lower() == "payload.bin"), None)
                        if pm:
                            z7.extract(path=tmp_payload_dir, targets=[pm])
                            tmp_payload = os.path.join(tmp_payload_dir, pm.replace("/", os.sep))
                elif kind.startswith("tar"):
                    tf, extras = _open_tar_reader(archive_path, kind)
                    try:
                        for m in tf:
                            if m.isfile() and m.name.replace("\\", "/").split("/")[-1].lower() == "payload.bin":
                                src = tf.extractfile(m)
                                if src is not None:
                                    with src, open(tmp_payload, "wb") as dst:
                                        shutil.copyfileobj(src, dst, 1024 * 1024)
                                break
                    finally:
                        tf.close()
                        for h in extras:
                            try:
                                h.close()
                            except Exception:
                                pass
                if os.path.isfile(tmp_payload):
                    out_files.extend(_extract_payload_from_seekable(tmp_payload, 0, output_dir, targets, progress_cb, cancel_flag))
            finally:
                shutil.rmtree(tmp_payload_dir, ignore_errors=True)

    if archive_sels:
        if kind == "7z":
            import tempfile
            tmp_7z = tempfile.mkdtemp(prefix="leaf_7z_sel_")
            try:
                targets_7z = [e.zip_entry_path for e in archive_sels]
                with py7zr.SevenZipFile(archive_path, mode="r") as z7:
                    z7.extract(path=tmp_7z, targets=targets_7z)
                for idx, e in enumerate(archive_sels, 1):
                    src_f = os.path.join(tmp_7z, e.zip_entry_path.replace("/", os.sep))
                    dst_f = os.path.join(output_dir, e.output_file_name)
                    if os.path.isfile(src_f):
                        shutil.move(src_f, dst_f)
                        out_files.append(dst_f)
                    if progress_cb:
                        progress_cb(idx, len(archive_sels), 0.0, e.output_file_name)
            finally:
                shutil.rmtree(tmp_7z, ignore_errors=True)
        elif kind.startswith("tar"):
            wanted = {e.zip_entry_path: e.output_file_name for e in archive_sels}
            total_d = max(1, sum(max(0, e.size_bytes) for e in archive_sels))
            done_d = 0
            t0 = time.time()
            tf, extras = _open_tar_reader(archive_path, kind)
            try:
                for m in tf:
                    if m.isfile() and m.name in wanted:
                        if cancel_flag and cancel_flag():
                            raise InterruptedError("Cancelled")
                        out_name = wanted[m.name]
                        out_path = os.path.join(output_dir, out_name)
                        src = tf.extractfile(m)
                        if src is None:
                            continue
                        with src, open(out_path, "wb") as dst:
                            while True:
                                if cancel_flag and cancel_flag():
                                    raise InterruptedError("Cancelled")
                                buf = src.read(4 * 1024 * 1024)
                                if not buf:
                                    break
                                dst.write(buf)
                                done_d += len(buf)
                                if progress_cb:
                                    elapsed = max(0.1, time.time() - t0)
                                    progress_cb(min(total_d, done_d), total_d, (done_d / (1024 * 1024)) / elapsed, out_name)
                        out_files.append(out_path)
            finally:
                tf.close()
                for h in extras:
                    try:
                        h.close()
                    except Exception:
                        pass
        elif kind in ("gz", "xz", "bz2", "zst"):
            for e in archive_sels:
                out_path = os.path.join(output_dir, e.output_file_name)
                _decompress_single_stream(archive_path, out_path, kind, progress_cb, cancel_flag)
                out_files.append(out_path)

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
                        buf = src.read(4 * 1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                        done_d += len(buf)
                        if progress_cb:
                            elapsed = max(0.1, time.time() - t0)
                            progress_cb(min(total_d, done_d), total_d, (done_d / (1024 * 1024)) / elapsed, e.output_file_name)
                out_files.append(out_path)

    return out_files


_NESTED_ARCHIVE_EXTS = (
    ".zip", ".7z", ".tar", ".tgz", ".tbz2", ".txz", ".tzst",
    ".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst",
    ".gz", ".xz", ".bz2", ".zst",
)


def is_archive_filename(name: str) -> bool:
    low = os.path.basename(name).lower()
    return low.endswith(_NESTED_ARCHIVE_EXTS)


def _strip_single_comp_ext(name: str) -> str:
    low = name.lower()
    for ext in (".zst", ".xz", ".gz", ".bz2"):
        if low.endswith(ext):
            return name[:-len(ext)]
    return name


def _detect_archive_kind(path: str) -> str:
    low = path.lower()
    try:
        with open(path, "rb") as f:
            sig = f.read(8)
    except OSError:
        sig = b""
    if len(sig) >= 4 and struct.unpack(">I", sig[:4])[0] == PAYLOAD_MAGIC:
        return "payload"
    if len(sig) >= 6 and sig[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if len(sig) >= 4 and sig[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "zip"
    if len(sig) >= 4 and sig[:4] == b"\x28\xb5\x2f\xfd":
        if low.endswith((".tar.zst", ".tzst")):
            return "tar.zst"
        return "zst"
    if len(sig) >= 6 and sig[:6] == b"\xfd7zXZ\x00":
        if low.endswith((".tar.xz", ".txz")):
            return "tar.xz"
        return "xz"
    if len(sig) >= 3 and sig[:3] == b"BZh":
        if low.endswith((".tar.bz2", ".tbz2")):
            return "tar.bz2"
        return "bz2"
    if len(sig) >= 2 and sig[:2] == b"\x1f\x8b":
        if low.endswith((".tar.gz", ".tgz")):
            return "tar.gz"
        return "gz"
    if low.endswith((".tar.zst", ".tzst")):
        return "tar.zst"
    if low.endswith((".tar.xz", ".txz")):
        return "tar.xz"
    if low.endswith((".tar.bz2", ".tbz2")):
        return "tar.bz2"
    if low.endswith((".tar.gz", ".tgz")):
        return "tar.gz"
    if low.endswith(".tar") or tarfile.is_tarfile(path):
        return "tar"
    if low.endswith(".7z"):
        return "7z"
    if low.endswith(".zip"):
        return "zip"
    return "unknown"


def _decompress_single_stream(
    src_path: str,
    dest_path: str,
    kind: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]],
    cancel_flag: Optional[Callable[[], bool]],
) -> str:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    total = max(1, os.path.getsize(src_path))
    t0 = time.time()
    done = 0

    def _copy_reader(reader):
        nonlocal done
        with open(dest_path, "wb") as dst:
            while True:
                if cancel_flag and cancel_flag():
                    raise InterruptedError("Extraction cancelled")
                buf = reader.read(1024 * 1024)
                if not buf:
                    break
                dst.write(buf)
                done += len(buf)
                if progress_cb:
                    elapsed = max(0.1, time.time() - t0)
                    progress_cb(min(total, done), total, (done / (1024 * 1024)) / elapsed, os.path.basename(dest_path))

    if kind == "gz":
        with gzip.open(src_path, "rb") as rf:
            _copy_reader(rf)
    elif kind == "xz":
        with lzma.open(src_path, "rb") as rf:
            _copy_reader(rf)
    elif kind == "bz2":
        with bz2.open(src_path, "rb") as rf:
            _copy_reader(rf)
    elif kind == "zst":
        dctx = zstd.ZstdDecompressor()
        with open(src_path, "rb") as raw, dctx.stream_reader(raw) as rf:
            _copy_reader(rf)
    return dest_path


def _extract_tar_file(
    archive_path: str,
    output_dir: str,
    kind: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]],
    cancel_flag: Optional[Callable[[], bool]],
) -> List[str]:
    os.makedirs(output_dir, exist_ok=True)
    out_files: List[str] = []
    t0 = time.time()

    def _extract_members(tf: tarfile.TarFile):
        members = [m for m in tf.getmembers() if m.isfile()]
        total = max(1, sum(max(0, m.size) for m in members))
        done = 0
        for m in members:
            if cancel_flag and cancel_flag():
                raise InterruptedError("Extraction cancelled")
            rel = os.path.normpath(m.name.lstrip("/\\"))
            if rel.startswith(".."):
                continue
            dest = os.path.join(output_dir, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            src = tf.extractfile(m)
            if src is None:
                continue
            with src, open(dest, "wb") as dst:
                while True:
                    if cancel_flag and cancel_flag():
                        raise InterruptedError("Extraction cancelled")
                    buf = src.read(1024 * 1024)
                    if not buf:
                        break
                    dst.write(buf)
                    done += len(buf)
                    if progress_cb:
                        elapsed = max(0.1, time.time() - t0)
                        progress_cb(min(total, done), total, (done / (1024 * 1024)) / elapsed, os.path.basename(dest))
            out_files.append(dest)

    if kind == "tar.zst":
        dctx = zstd.ZstdDecompressor()
        with open(archive_path, "rb") as raw, dctx.stream_reader(raw) as zr, tarfile.open(fileobj=zr, mode="r|*") as tf:
            for m in tf:
                if not m.isfile():
                    continue
                if cancel_flag and cancel_flag():
                    raise InterruptedError("Extraction cancelled")
                rel = os.path.normpath(m.name.lstrip("/\\"))
                if rel.startswith(".."):
                    continue
                dest = os.path.join(output_dir, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                src = tf.extractfile(m)
                if src is None:
                    continue
                with src, open(dest, "wb") as dst:
                    while True:
                        buf = src.read(4 * 1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                out_files.append(dest)
                if progress_cb:
                    progress_cb(len(out_files), max(len(out_files), 10), 10.0, os.path.basename(dest))
    else:
        mode_map = {"tar": "r:", "tar.gz": "r:gz", "tar.xz": "r:xz", "tar.bz2": "r:bz2"}
        with tarfile.open(archive_path, mode_map.get(kind, "r:*")) as tf:
            _extract_members(tf)
    return out_files


def _extract_7z_file(
    archive_path: str,
    output_dir: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]],
    cancel_flag: Optional[Callable[[], bool]],
) -> List[str]:
    if py7zr is None:
        raise RuntimeError("py7zr is required to extract .7z archives")
    if cancel_flag and cancel_flag():
        raise InterruptedError("Extraction cancelled")
    os.makedirs(output_dir, exist_ok=True)
    if progress_cb:
        progress_cb(10, 100, 0.0, f"Extracting {os.path.basename(archive_path)}…")
    out_files: List[str] = []
    with py7zr.SevenZipFile(archive_path, mode="r") as z7:
        names = [n for n in z7.getnames() if not n.endswith("/")]
        z7.extractall(path=output_dir)
        for idx, n in enumerate(names, 1):
            p = os.path.join(output_dir, n.replace("/", os.sep))
            if os.path.isfile(p):
                out_files.append(p)
            if progress_cb:
                progress_cb(idx, max(1, len(names)), 0.0, os.path.basename(p))
    return out_files


def _unpack_single_container(
    archive_path: str,
    output_dir: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]],
    cancel_flag: Optional[Callable[[], bool]],
) -> List[str]:
    kind = _detect_archive_kind(archive_path)
    if kind == "payload":
        return _extract_payload_from_seekable(archive_path, 0, output_dir, None, progress_cb, cancel_flag)
    if kind == "zip":
        entries = inspect_rom_archive(archive_path)
        payload_entries = [e for e in entries if e.origin == "PAYLOAD_BIN"]
        if payload_entries:
            out_files = extract_selected_partitions(archive_path, payload_entries, output_dir, progress_cb, cancel_flag)
            # Also extract scripts / any direct non-payload archives/images alongside payload
            with zipfile.ZipFile(archive_path, "r") as zf:
                for m in zf.infolist():
                    if m.is_dir():
                        continue
                    base_low = os.path.basename(m.filename).lower()
                    if base_low == "payload.bin":
                        continue
                    if is_archive_filename(base_low) or base_low.endswith((".img", ".bin", ".raw", ".bat", ".sh")):
                        dest = os.path.join(output_dir, m.filename.replace("/", os.sep))
                        os.makedirs(os.path.dirname(dest), exist_ok=True)
                        with zf.open(m, "r") as src, open(dest, "wb") as dst:
                            while True:
                                buf = src.read(4 * 1024 * 1024)
                                if not buf:
                                    break
                                dst.write(buf)
                        out_files.append(dest)
            return out_files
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
                        buf = src.read(4 * 1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                        done += len(buf)
                        if progress_cb:
                            elapsed = max(0.1, time.time() - t0)
                            progress_cb(min(total, done), total, (done / (1024 * 1024)) / elapsed, os.path.basename(dest))
                out.append(dest)
            return out
    if kind == "7z":
        return _extract_7z_file(archive_path, output_dir, progress_cb, cancel_flag)
    if kind.startswith("tar"):
        return _extract_tar_file(archive_path, output_dir, kind, progress_cb, cancel_flag)
    if kind in ("gz", "xz", "bz2", "zst"):
        inner_name = _strip_single_comp_ext(os.path.basename(archive_path))
        dest_file = os.path.join(output_dir, inner_name)
        _decompress_single_stream(archive_path, dest_file, kind, progress_cb, cancel_flag)
        if _detect_archive_kind(dest_file) in ("tar", "zip", "7z", "payload"):
            nested_out = _unpack_single_container(dest_file, output_dir, progress_cb, cancel_flag)
            try:
                os.remove(dest_file)
            except OSError:
                pass
            return nested_out
        return [dest_file]
    raise ValueError(f"Unsupported archive format: {os.path.basename(archive_path)}")


def extract_full_rom_zip(
    archive_path: str,
    output_dir: str,
    progress_cb: Optional[Callable[[int, int, float, str], None]] = None,
    cancel_flag: Optional[Callable[[], bool]] = None,
    _depth: int = 0,
) -> List[str]:
    """
    Extract .zip, .7z, .tar, .tar.gz/.tgz, .tar.xz/.txz, .tar.bz2, .tar.zst,
    single compressed streams (.gz/.xz/.bz2/.zst), or raw payload.bin,
    including any nested archives or payload.bin discovered inside (up to depth 2).
    """
    os.makedirs(output_dir, exist_ok=True)
    out = _unpack_single_container(archive_path, output_dir, progress_cb, cancel_flag)

    if _depth < 2:
        final_out: List[str] = []
        for fpath in out:
            if not os.path.isfile(fpath):
                continue
            low_name = os.path.basename(fpath).lower()
            is_nested_payload = (low_name == "payload.bin")
            if is_nested_payload or is_archive_filename(low_name):
                nested_kind = _detect_archive_kind(fpath)
                if nested_kind != "unknown":
                    sub_dir = os.path.dirname(fpath) or output_dir
                    nested_files = extract_full_rom_zip(
                        fpath,
                        sub_dir,
                        progress_cb=progress_cb,
                        cancel_flag=cancel_flag,
                        _depth=_depth + 1,
                    )
                    final_out.extend(nested_files)
                    try:
                        os.remove(fpath)
                    except OSError:
                        pass
                    continue
            final_out.append(fpath)
        out = final_out

    return out
