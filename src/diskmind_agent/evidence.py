"""Optional file evidence from memory.

The result describes the existence of a structure or tag. It contains no parsed
values and cannot grant permission to move a file. Optional readers are loaded
on demand only for qualified inputs.
"""

from __future__ import annotations

import csv
import io
import json
import re
import struct
import zipfile
from datetime import datetime

_MAX_BYTES = 16 << 20
_MAX_MANIFEST = 512 << 10
_MAIN_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
_CORE_NS = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
_DIST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]*-[A-Za-z0-9_.!+]+\.dist-info")


def _relative(value: object) -> bool:
    return (
        isinstance(value, str) and 0 < len(value) <= 1024
        and not any(c in value for c in (":", "\\", "\0"))
        and all(part not in ("", ".", "..") for part in value.split("/"))
    )


def _record(data: bytes) -> bool:
    if len(data) > _MAX_MANIFEST or data.count(b"\n") > 4096:
        return False
    record = None
    entries = set()
    stream = io.StringIO(data.decode("utf-8-sig"), newline="")
    for path, digest, size in csv.reader(stream, strict=True):
        if len(entries) >= 4096 or not _relative(path) or path in entries:
            return False
        entries.add(path)
        base, _, leaf = path.rpartition("/")
        if leaf == "RECORD" and _DIST.fullmatch(base):
            if record or digest or size:
                return False
            record = base
        elif not (re.fullmatch(r"sha256=[A-Za-z0-9_-]{43}", digest)
                  and re.fullmatch(r"[0-9]{1,12}", size)):
            return False
    return record is not None and record + "/METADATA" in entries


def _conda(name: str, data: bytes) -> bool:
    if len(data) > _MAX_MANIFEST or data.count(b"{") + data.count(b"[") > 5000:
        return False
    obj = json.loads(data.decode("utf-8-sig"))
    if not isinstance(obj, dict):
        return False
    parts = [obj.get(field) for field in ("name", "version", "build")]
    if not all(isinstance(p, str) and re.fullmatch(r"[\w.!+-]{1,160}", p) for p in parts):
        return False
    if name != "-".join(parts) + ".json":
        return False
    files = obj.get("files")
    return (
        isinstance(files, list) and 0 < len(files) <= 4096
        and all(_relative(path) for path in files)
        and type(obj.get("build_number")) is int
    )


def _container(data: bytes, kind: str) -> list[str]:
    from .formats import _bounded_zip, _members, _xml

    if not data.startswith(b"PK\x03\x04") or not _bounded_zip(data):
        return []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = _members(archive)
        if kind == "zip":
            roots = {p.partition("/")[0] for p in names if p.endswith(".dist-info/WHEEL")}
            if len(roots) != 1:
                return []
            root, = roots
            if _DIST.fullmatch(root) and {root + "/METADATA", root + "/RECORD"} <= names:
                return ["wheel_layout"]
            return []
        if not {_MAIN_PART[kind], "[Content_Types].xml", "docProps/core.xml"} <= names:
            return []
        info = archive.getinfo("docProps/core.xml")
        if info.file_size > 64 * 1024:
            return []
        xml = _xml(archive.read(info))
        if xml.tag == _CORE_NS + "coreProperties" and any(
            el.tag in (_CREATOR, _CORE_NS + "lastModifiedBy") and (el.text or "").strip()
            for el in xml
        ):
            return ["office_author"]
    return []


def _windows(data: bytes) -> list[str]:
    # Constrain section tables first. No imports, resource trees or overlays
    # need to be followed to distinguish executable and library characteristics.
    if not 128 <= len(data) <= 8 << 20 or not data.startswith(b"MZ"):
        return []
    start, = struct.unpack_from("<I", data, 60)
    if not 64 <= start <= 65536 or not data.startswith(b"PE\0\0", start):
        return []
    count, = struct.unpack_from("<H", data, start + 6)
    size, flags, magic = struct.unpack_from("<3H", data, start + 20)
    if not 1 <= count <= 96 or not flags & 2 or (size, magic) not in ((224, 267), (240, 523)):
        return []
    end = start + 24 + size + 40 * count
    if end > len(data):
        return []
    import pefile

    image = pefile.PE(data=data, fast_load=True)
    try:
        if len(image.sections) != count or not end <= image.OPTIONAL_HEADER.SizeOfHeaders <= len(data):
            return []
        for section in image.sections:
            pos, n = section.PointerToRawData, section.SizeOfRawData
            if n and (pos < end or pos + n > len(data)):
                return []
        return ["windows_library" if image.FILE_HEADER.Characteristics & 0x2000 else "windows_executable"]
    finally:
        image.close()


def _stylesheet(data: bytes) -> bool:
    if len(data) > 64 * 1024:
        return False
    text = data.decode("utf-8-sig").strip()
    if not text.endswith("}") or not 0 < text.count("{") == text.count("}") <= 256:
        return False
    if sum(text.count(ch) for ch in ("[", "(")) > 512:
        return False
    import tinycss2

    rules = tinycss2.parse_stylesheet(text, skip_whitespace=True, skip_comments=True)
    found = False
    for rule in rules:
        if rule.type == "error":
            return False
        if rule.type == "qualified-rule" and rule.prelude:
            nodes = tinycss2.parse_blocks_contents(rule.content, skip_whitespace=True, skip_comments=True)
            for node in nodes:
                if node.type == "error":
                    return False
                if node.type == "declaration" and any(t.type != "whitespace" for t in node.value):
                    found = True
    return found


def _syncsafe(value: bytes) -> int:
    if len(value) != 4 or max(value) >= 128:
        raise ValueError("invalid ID3 size")
    return value[0] << 21 | value[1] << 14 | value[2] << 7 | value[3]


def _audio_tags(data: bytes) -> bool:
    # Only ordinary uncompressed ID3v2.3/4 frames. Do not load album art.
    if not data.startswith((b"ID3\x03\0\0", b"ID3\x04\0\0")):
        return False
    end = 10 + _syncsafe(data[6:10])
    if end > 256 * 1024 or end + 4 > len(data) or data[end] != 255 or data[end + 1] < 224:
        return False
    pos = 10
    found = False
    for _ in range(128):
        if pos == end or data[pos] == 0:
            return found and not any(data[pos:end])
        if pos + 10 > end or data[pos + 8:pos + 10] != b"\0\0":
            return False
        tag, length = data[pos:pos + 4], data[pos + 4:pos + 8]
        count = _syncsafe(length) if data[3] == 4 else int.from_bytes(length, "big")
        pos += 10
        if not re.fullmatch(b"[A-Z0-9]{4}", tag) or not 0 < count <= end - pos:
            return False
        if tag in (b"TIT2", b"TPE1", b"TALB") and count <= 4096:
            encoding = ("latin-1", "utf-16", "utf-16-be", "utf-8")[data[pos]]
            if data[pos + 1:pos + count].decode(encoding).strip("\0 \t"):
                found = True
        pos += count
    return False


def _bounded_exif(raw: bytes) -> bytes:
    if raw[:4] not in (b"II*\0", b"MM\0*"):
        return b""
    order = "<" if raw[:2] == b"II" else ">"
    first, = struct.unpack_from(order + "I", raw, 4)
    view = bytearray(raw)
    widths = (0, 1, 1, 2, 4, 8, 1, 1, 2, 4, 8, 4, 8)

    def directory(pos: int) -> tuple[dict[int, int], int]:
        n, = struct.unpack_from(order + "H", raw, pos)
        end = pos + 2 + 12 * n
        if pos < 8 or not 0 < n <= 256 or end + 4 > len(raw):
            raise ValueError("invalid EXIF table")
        # Do not let the reader follow thumbnail chains, GPS, or nested IFDs.
        view[end:end + 4] = bytes(4)
        fields = {}
        budget = 128 * 1024
        for offset in range(pos + 2, end, 12):
            tag, field, count, pointer = struct.unpack_from(order + "HHII", raw, offset)
            if tag in fields or not 1 <= field <= 12 or tag in (0x14A, 0x8825, 0xA005):
                raise ValueError("unsupported EXIF entry")
            length = count * widths[field]
            budget -= length
            if budget < 0 or (length > 4 and pointer + length > len(raw)):
                raise ValueError("oversized EXIF field")
            if tag == 0x8769 and (pos != first or field != 4 or count != 1):
                raise ValueError("invalid EXIF pointer")
            if tag in (0x110, 0x9003) and (field != 2 or not 1 <= count <= 256):
                raise ValueError("invalid EXIF string")
            fields[tag] = pointer
        return fields, end + 4

    tags, end = directory(first)
    if 0x110 not in tags or tags.get(0x8769, 0) < end:
        return b""
    exif, _ = directory(tags[0x8769])
    return bytes(view) if 0x9003 in exif else b""


def _camera(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    pos = 2
    for _ in range(64):
        if pos + 4 > len(data) or data[pos] != 255 or data[pos + 1] == 0xDA:
            break
        size = int.from_bytes(data[pos + 2:pos + 4], "big")
        end = pos + 2 + size
        if size < 2 or end > len(data):
            return False
        if data[pos + 1] == 0xE1 and data[pos + 4:pos + 10] == b"Exif\0\0":
            raw = _bounded_exif(data[pos + 10:end])
            if not raw:
                return False
            import exifread

            tags = exifread.process_file(
                io.BytesIO(raw), details=False, strict=True, extract_thumbnail=False,
                stop_tag="DateTimeOriginal",
            )
            if "Image Model" not in tags or "EXIF DateTimeOriginal" not in tags:
                return False
            datetime.strptime(str(tags["EXIF DateTimeOriginal"]), "%Y:%m:%d %H:%M:%S")
            return bool(str(tags["Image Model"]).strip())
        pos = end
    return False


def signals(name: str, data: bytes, kind: str) -> list[str]:
    """Report only fixed signal codes. No result implies a file action."""
    if not isinstance(data, bytes) or not 0 < len(data) <= _MAX_BYTES:
        return []
    if not isinstance(name, str) or not 0 < len(name) <= 512 or any(c in name for c in "/\\\0"):
        return []
    try:
        lower = name.casefold()
        if kind in ("pe", "dll"):
            return _windows(data)
        if kind == "jpeg" and _camera(data):
            return ["camera_exif"]
        if kind == "mp3" and _audio_tags(data):
            return ["audio_tags"]
        if kind in _MAIN_PART or (kind == "zip" and lower.endswith(".whl")):
            return _container(data, kind)
        if kind in ("txt", "css", "unknown") and lower.endswith(".css") and _stylesheet(data):
            return ["stylesheet_rules"]
        if name == "RECORD" and _record(data):
            return ["python_record"]
        if kind == "json" and lower.endswith(".json") and _conda(name, data):
            return ["conda_manifest"]
    except Exception:
        # Missing optional module or malformed input. Parser errors may quote data.
        return []
    return []
