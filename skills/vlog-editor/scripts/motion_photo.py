"""Read a JPEG's appended ISO BMFF video without changing the original."""
from __future__ import annotations

import os
import re
import stat
import struct
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

MOTION_SCAN_VERSION = 1
JPEG_EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".jfif"}
MOTION_SUFFIX = "#motion.mp4"
BLOCK_SIZE = 1024 * 1024
ENTROPY_MARKER = re.compile(rb"\xff+([^\xff])")
TOP_LEVEL_BOXES = {
    b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"uuid", b"meta",
    b"mfra", b"moof", b"sidx", b"styp", b"prft", b"pdin", b"emsg", b"ssix",
    b"udta", b"junk", b"bloc", b"ipro",
}


def _entropy_marker(handle):
    """Find the next JPEG marker, respecting stuffed FF bytes and restart markers."""
    carry = b""
    while block := handle.read(BLOCK_SIZE):
        start = handle.tell() - len(block) - len(carry)
        data = carry + block
        for match in ENTROPY_MARKER.finditer(data):
            marker = match[1][0]
            if marker == 0 or 0xD0 <= marker <= 0xD7:
                continue
            handle.seek(start + match.end())
            return marker
        carry = b"\xff" if data.endswith(b"\xff") else b""
    raise ValueError("JPEG scan has no terminating marker")


def _jpeg_marker(handle):
    if handle.read(1) != b"\xff":
        raise ValueError("Expected a JPEG segment marker")
    while (marker := handle.read(1)) == b"\xff":
        pass
    if not marker or marker == b"\0":
        raise ValueError("Invalid JPEG segment marker")
    return marker[0]


def jpeg_end(handle, size):
    """Return the byte just after the primary JPEG image's EOI.

    Parsing lengths avoids confusing an EXIF thumbnail's EOI or an arbitrary
    APP segment containing 'ftyp' with the real end of the still image.
    """
    if handle.read(2) != b"\xff\xd8":
        raise ValueError("Missing JPEG SOI")
    marker = _jpeg_marker(handle)
    while True:
        if marker == 0xD9:
            return handle.tell()
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            marker = _jpeg_marker(handle)
            continue
        raw_length = handle.read(2)
        if len(raw_length) != 2:
            raise ValueError("Truncated JPEG segment")
        length = int.from_bytes(raw_length, "big")
        if length < 2 or handle.tell() + length - 2 > size:
            raise ValueError("Invalid JPEG segment length")
        handle.seek(length - 2, os.SEEK_CUR)
        marker = _entropy_marker(handle) if marker == 0xDA else _jpeg_marker(handle)


def _ftyp_offsets(handle, start, size):
    position = start
    carry = b""
    last = start - 1
    while position < size:
        handle.seek(position)
        block = handle.read(min(BLOCK_SIZE, size - position))
        if not block:
            raise ValueError("JPEG changed while scanning its tail")
        data = carry + block
        base = position - len(carry)
        index = data.find(b"ftyp")
        while index >= 0:
            offset = base + index - 4
            if offset > last:
                yield offset
                last = offset
            index = data.find(b"ftyp", index + 4)
        position += len(block)
        carry = data[-7:]


def _box_header(handle, start, size):
    handle.seek(start)
    raw = handle.read(8)
    if len(raw) != 8:
        return None
    length, box_type = struct.unpack(">I4s", raw)
    header_size = 8
    if length == 1:
        raw_size = handle.read(8)
        if len(raw_size) != 8:
            return None
        length = int.from_bytes(raw_size, "big")
        header_size = 16
    elif length == 0:
        length = size - start
    if box_type == b"uuid":
        header_size += 16
    if length < header_size or not all(32 <= b <= 126 for b in box_type):
        return None
    return box_type, header_size, start + length


def _movie_extent(handle, start, size):
    """Walk top-level boxes, stopping before unrelated appended metadata."""
    ftyp = _box_header(handle, start, size)
    if ftyp is None:
        return None
    kind, header_size, end = ftyp
    payload_size = end - start - header_size
    if kind != b"ftyp" or end > size or payload_size < 8 or payload_size % 4:
        return None
    handle.seek(start + header_size)
    if not all(32 <= b <= 126 for b in handle.read(4)):
        return None
    saw = set()
    position = end
    while position < size:
        header = _box_header(handle, position, size)
        if header is None:
            break
        kind, _, box_end = header
        if kind == b"ftyp":
            break
        if {b"moov", b"mdat"} <= saw and kind not in TOP_LEVEL_BOXES:
            break
        if box_end > size:
            if kind in {b"moov", b"mdat"}:
                saw.add(kind)
                return size, "Truncated appended MP4 box"
            break
        saw.add(kind)
        position = box_end
    if {b"moov", b"mdat"} <= saw:
        return position, None
    if b"moov" in saw or b"mdat" in saw:
        return position, "Appended MP4 is missing moov or mdat"
    return None


def motion_fingerprint(parent_fingerprint, byte_start, byte_end):
    return f"{parent_fingerprint}@{byte_start}:{byte_end}"


def detect_motion(source: Path, attributes: dict):
    """Return (motion metadata or None, scan error or None) for one JPEG."""
    size = attributes["file_size"]
    if source.resolve(strict=True) != source:
        raise ValueError("Expected a physical JPEG source")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        opened = os.fstat(handle.fileno())
        if not stat.S_ISREG(opened.st_mode) or _fingerprint(opened) != attributes["fingerprint"]:
            raise ValueError("JPEG changed before motion scan")
        try:
            start = jpeg_end(handle, size)
            incomplete = None
            for offset in _ftyp_offsets(handle, start, size):
                candidate = _movie_extent(handle, offset, size)
                if candidate is None:
                    continue
                end, error = candidate
                if error is None:
                    break
                if incomplete is None:
                    incomplete = offset, end, error
            else:
                if incomplete is None:
                    return None, None
                offset, end, error = incomplete
        except ValueError as exc:
            return None, str(exc)
    relative = attributes["relative_path"]
    parent_fingerprint = attributes["fingerprint"]
    return {
        "relative_path": relative + MOTION_SUFFIX,
        "parent_relative_path": relative,
        "parent_fingerprint": parent_fingerprint,
        "fingerprint": motion_fingerprint(parent_fingerprint, offset, end),
        "byte_start": offset,
        "byte_end": end,
        "probe_status": "error" if error else "pending",
        "probe_error": error,
    }, None


def _fingerprint(attributes):
    return f"{attributes.st_size}:{attributes.st_mtime_ns}"


@contextmanager
def materialize_motion(project: Path, media_root: Path, motion: dict):
    """Yield a temporary project-local MP4 containing exactly the recorded byte range."""
    project = Path(project).resolve(strict=True)
    root = Path(media_root).resolve(strict=True)
    if project == root or project.is_relative_to(root) or root.is_relative_to(project):
        raise ValueError("Project directory must be separate from the media root")
    relative = motion["parent_relative_path"]
    relpath = Path(relative)
    if not relative or relpath.is_absolute() or relpath.as_posix() != relative or ".." in relpath.parts:
        raise ValueError("Invalid motion-photo parent path")
    source = root / relpath
    if source.resolve(strict=True) != source or source.suffix.lower() not in JPEG_EXTENSIONS:
        raise ValueError("Expected a physical JPEG parent")
    parent_fingerprint = motion["parent_fingerprint"]
    start, end = motion["byte_start"], motion["byte_end"]
    if (type(start) is not int or type(end) is not int or not 0 < start < end
            or motion["relative_path"] != relative + MOTION_SUFFIX
            or motion["fingerprint"] != motion_fingerprint(parent_fingerprint, start, end)):
        raise ValueError("Invalid motion-photo identity or byte range")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or _fingerprint(before) != parent_fingerprint or end > before.st_size:
            raise ValueError("Stale motion-photo parent or byte range")
        with TemporaryDirectory(prefix=".motion-photo-", dir=project) as temporary:
            output = Path(temporary) / "motion.mp4"
            handle.seek(start)
            remaining = end - start
            with output.open("xb") as writer:
                while remaining:
                    block = handle.read(min(BLOCK_SIZE, remaining))
                    if not block:
                        raise ValueError("Incomplete motion-photo byte range")
                    writer.write(block)
                    remaining -= len(block)
            if (_fingerprint(os.fstat(handle.fileno())) != parent_fingerprint
                    or source.resolve(strict=True) != source
                    or _fingerprint(source.stat()) != parent_fingerprint):
                raise ValueError("Motion-photo parent changed during extraction")
            yield output
