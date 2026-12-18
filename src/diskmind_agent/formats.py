"""Conservative file identification from complete bytes. No paths are opened.

A verified label means this module found matching structure, not that the file
is harmless, belongs to the user, or may be moved. Unknown and damaged formats
are expected. The application must make a separate location and ownership check.
"""

from __future__ import annotations

import ast
import io
import json
import re
import stat
import struct
import wave
import zipfile
from collections.abc import Iterator
from xml.etree.ElementTree import Element

import filetype
import imagesize
from defusedxml import ElementTree
from PIL import Image

_MAX_BYTES = 16 << 20
_MAX_PIXELS = 12_000_000
_UNKNOWN = ("unknown", "unknown")
_ALIASES = {
    "jpg": "jpeg", "jpe": "jpeg", "jfif": "jpeg", "apng": "png", "tif": "tiff",
    "wave": "wav", "m4v": "mp4", "qt": "mov", "py": "python", "pyi": "python",
    "pyw": "python", "exe": "pe", "pyd": "dll", "sqlite3": "sqlite", "db": "sqlite",
    "htm": "html", "text": "txt",
}
_IMAGES = {
    "png": b"\x89PNG\r\n\x1a\n", "jpeg": b"\xff\xd8\xff", "gif": b"GIF8",
    "bmp": b"BM", "tiff": (b"II*\0", b"MM\0*"),
}
_OFFICE = {
    "docx": ("word/document.xml", "wordprocessingml.document", "document"),
    "xlsx": ("xl/workbook.xml", "spreadsheetml.sheet", "workbook"),
    "pptx": ("ppt/presentation.xml", "presentationml.presentation", "presentation"),
}
_CONTENT_NS = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_REL_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_DOC_REL = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
    "http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
}
_OFFICE_MIME = "application/vnd.openxmlformats-officedocument."
_MEDIA_BRANDS = {
    b"isom", b"iso2", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ",
}
_BINARY_NAMES = {
    *_IMAGES, *_OFFICE, "webp", "zip", "wav", "mp4", "mov", "pdf", "flac",
    "mp3", "pe", "dll", "sqlite", "doc", "xls", "ppt", "docm", "xlsm", "pptm",
}
_OTHER_HINTS = {"7z", "gz", "rar", "tar", "bz2", "xz", "ogg", "avi", "mkv", "heic", "m4a"}
_LINKED_PART = re.compile(r"(?:^|/)(?:vba[^/]*|activex|embeddings|externallinks|macros)(?:/|$)")


def _image(data: bytes, kind: str) -> bool:
    # A decoder may accept a missing trailer. Check the framing independently.
    if len(data) < 24:
        return False
    if kind == "tiff":
        order = "little" if data[:2] == b"II" else "big"
        offset = int.from_bytes(data[4:8], order)
        entries = int.from_bytes(data[offset:offset + 2], order)
        if offset < 8 or not 1 <= entries <= 1024 or offset + 6 + 12 * entries > len(data):
            return False
    if kind == "png" and not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        return False
    if kind == "jpeg" and not data.endswith(b"\xff\xd9"):
        return False
    if kind == "gif" and not data.endswith(b";"):
        return False
    if kind == "bmp" and int.from_bytes(data[2:6], "little") != len(data):
        return False
    if kind == "webp" and int.from_bytes(data[4:8], "little") != len(data) - 8:
        return False

    expected = None
    if kind in ("png", "jpeg"):
        expected = imagesize.get(io.BytesIO(data), exif_rotation=False)
        w, h = expected
        if min(w, h) < 1 or w * h > _MAX_PIXELS:
            return False
    # Limit Pillow to the matching raster decoder. Do not use external renderers.
    formats = [kind.upper()]
    with Image.open(io.BytesIO(data), formats=formats) as image:
        if image.width * image.height > _MAX_PIXELS or max(image.size) > 16384:
            return False
        if expected and expected != image.size:
            return False
        if getattr(image, "is_animated", False):
            return False
        image.verify()
    with Image.open(io.BytesIO(data), formats=formats) as image:
        image.load()
    return True


def _xml(data: bytes) -> Element:
    if len(data) > 2 << 20:
        raise ValueError("oversized XML")
    depth = nodes = 0
    parser = ElementTree.iterparse(
        io.BytesIO(data), events=("start", "end"), forbid_dtd=True,
        forbid_entities=True, forbid_external=True,
    )
    for event, _ in parser:
        if event == "start":
            depth += 1
            nodes += 1
            if depth > 80 or nodes > 40_000:
                raise ValueError("complex XML")
        else:
            depth -= 1
    return parser.root


def _bounded_zip(data: bytes) -> bool:
    # Cap the central directory before asking zipfile to allocate entry objects.
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if end < 0 or len(data) - end < 22:
        return False
    disk, start_disk, count, total, size, start, comment = struct.unpack_from(
        "<4H2IH", data, end + 4
    )
    return (
        disk == start_disk == 0 and count == total <= 2048
        and count * 46 <= size <= 512 * 1024 and start + size == end
        and end + 22 + comment == len(data)
    )


def _members(archive: zipfile.ZipFile) -> set[str]:
    names: set[str] = set()
    folded = set()
    total = 0
    for info in archive.infolist():
        name = info.filename
        key = name.casefold()
        total += info.file_size
        if (
            info.orig_filename != name or len(name) > 512 or key in folded
            or any(p in ("", ".", "..") for p in name.removesuffix("/").split("/"))
            or "\\" in name or ":" in name or stat.S_ISLNK(info.external_attr >> 16)
            or info.flag_bits & 1
            or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or total > 32 << 20 or info.file_size > 200 * max(1, info.compress_size)
        ):
            raise ValueError("unsupported archive")
        folded.add(key)
        names.add(name)
    return names


def _office_ok(archive: zipfile.ZipFile, names: set[str], kind: str) -> bool:
    if not {"[Content_Types].xml", "_rels/.rels"}.issubset(names):
        return False
    if any(_LINKED_PART.search(p.casefold()) for p in names):
        return False
    manifest = archive.getinfo("[Content_Types].xml")
    if manifest.file_size > 256 * 1024:
        return False
    types = _xml(archive.read(manifest))
    main, family, root = _OFFICE[kind]
    if types.tag != _CONTENT_NS + "Types" or archive.getinfo(main).file_size > 2 << 20:
        return False
    matches = []
    for node in types:
        mime = node.get("ContentType", "")
        if any(s in mime.casefold() for s in ("macroenabled", "vba", "activex", "oleobject")):
            return False
        if node.tag == _CONTENT_NS + "Override" and node.get("PartName") == "/" + main:
            matches.append(mime)
    if matches != [_OFFICE_MIME + family + ".main+xml"]:
        return False
    body = _xml(archive.read(main))
    group = family.split(".")[0]
    if body.tag not in {
        f"{{http://schemas.openxmlformats.org/{group}/2006/main}}{root}",
        f"{{http://purl.oclc.org/ooxml/{group}/main}}{root}",
    }:
        return False
    # A linked document may depend on its current location. Inspect the
    # relationship metadata but never follow a referenced path or URI.
    targets = []
    budget = 1 << 20
    for name in sorted(names):
        if not name.lower().endswith(".rels"):
            continue
        budget -= archive.getinfo(name).file_size
        if budget < 0:
            return False
        relationships = _xml(archive.read(name))
        if relationships.tag != _REL_NS + "Relationships":
            return False
        for item in relationships:
            if item.tag != _REL_NS + "Relationship":
                return False
            if item.get("TargetMode", "Internal") != "Internal":
                return False
            if name == "_rels/.rels" and item.get("Type") in _DOC_REL:
                targets.append(item.get("Target", "").removeprefix("/"))
    return targets == [main]


def _archive(data: bytes) -> tuple[str, bool]:
    if not _bounded_zip(data):
        return "zip", False
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = _members(archive)
        matches = [k for k, (part, _, _) in _OFFICE.items() if part in names]
        if len(matches) == 1:
            kind = matches[0]
            return kind, _office_ok(archive, names, kind) and archive.testzip() is None
        if matches or "[Content_Types].xml" in names or not names:
            return "zip", False
        return "zip", archive.testzip() is None


def _pdf(data: bytes) -> bool:
    # Only recognize a conventional cross-reference table. Streams, encrypted
    # documents, active content and incremental updates stay outside this check.
    if not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)[\r\n]", data):
        return False
    if re.search(rb"/(?:Encrypt|JavaScript|JS|OpenAction|AA|Launch|EmbeddedFile|XFA|Prev)\b", data):
        return False
    end = re.search(rb"startxref\s{1,32}(\d{1,10})\s{1,32}%%EOF\s{0,64}\Z", data[-1024:])
    if not end:
        return False
    offset = int(end[1])
    if not data.startswith(b"xref", offset) or len(data) - offset > 1 << 20:
        return False
    trailer = data.rfind(b"trailer", offset)
    if trailer < offset or len(data) - trailer > 8192:
        return False
    root = re.search(rb"/Root\s+(\d{1,9})\s+(\d{1,5})\s+R\b", data[trailer:])
    if not root:
        return False
    ref = re.escape(root[1]) + rb"\s+" + re.escape(root[2]) + rb"\s+obj\b"
    obj = re.compile(rb"(?m)^" + ref).search(data, 0, offset)
    if not obj or not re.search(rb"/Type\s*/Catalog\b", data[obj.end():obj.end() + 2048]):
        return False
    # The catalog must actually be pointed to by an in-use xref entry.
    entry = b"%010d %05d n" % (obj.start(), int(root[2]))
    return entry in data[offset:trailer] and bool(re.search(rb"/Type\s*/Page\b", data))


def _boxes(data: bytes, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    for _ in range(2048):
        if start == end:
            return
        if start + 8 > end:
            break
        size, tag = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            size, = struct.unpack_from(">Q", data, start + 8)
            header = 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            break
        yield tag, start + header, start + size
        start += size
    raise ValueError("invalid media box sequence")


def _movie(data: bytes) -> bool:
    remaining = 4096

    def read_boxes(start: int, end: int) -> list[tuple[bytes, int, int]]:
        nonlocal remaining
        blocks = list(_boxes(data, start, end))
        remaining -= len(blocks)
        if remaining < 0:
            raise ValueError("too many media boxes")
        return blocks

    boxes = read_boxes(0, len(data))
    if not boxes or boxes[0][0] != b"ftyp" or boxes[0][2] - boxes[0][1] < 8:
        return False
    if not any(k == b"mdat" and end > start for k, start, end in boxes):
        return False
    movies = [(s, e) for k, s, e in boxes if k == b"moov"]
    if len(movies) != 1:
        return False
    parts = read_boxes(*movies[0])

    def has_field(k: bytes, fields: list[tuple[bytes, int, int]]) -> bool:
        for tag, s, e in fields:
            if k != tag or e - s < 20 or data[s] not in (0, 1):
                continue
            pos = s + (20 if data[s] else 12)
            if pos + 4 <= e and int.from_bytes(data[pos:pos + 4], "big"):
                return True
        return False

    if not has_field(b"mvhd", parts):  # movie time scale
        return False
    video = False
    for tag, start, end in parts:
        if tag != b"trak":
            continue
        track = read_boxes(start, end)
        if not has_field(b"tkhd", track):  # track ID
            return False
        for child, s, e in track:
            if child != b"mdia":
                continue
            media = read_boxes(s, e)
            if not has_field(b"mdhd", media):  # media time scale
                return False
            for label, a, b in media:
                if label == b"hdlr" and b - a >= 12 and data[a + 8:a + 12] == b"vide":
                    video = True
    return video


def _wave(data: bytes) -> bool:
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        return False
    with wave.open(io.BytesIO(data), "rb") as reader:
        if not 0 < reader.getframerate() <= 768_000:
            return False
        frames = reader.getnframes()
        required = frames * reader.getnchannels() * reader.getsampwidth()
        return 0 < required <= len(data) and len(reader.readframes(frames)) == required


def _invalid_constant(_: str) -> None:
    raise ValueError("non-finite JSON number")


def _text(data: bytes, suffix: str) -> tuple[str, bool]:
    if len(data) > 512 * 1024:
        return "unknown", False
    enc = "utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    text = data.decode(enc).strip()
    if not text or any(ord(c) < 32 and c not in "\r\n\t\f" for c in text):
        return "unknown", False
    if text.startswith(("{", "[")):
        if text.count("[") + text.count("{") <= 4096:
            value = json.loads(text, parse_constant=_invalid_constant)
            return "json", isinstance(value, (dict, list))
        return "json", False
    if text.startswith("<"):
        if text.lower().startswith(("<html", "<!doctype html")):
            return "html", False
        tag = _xml(data).tag.rsplit("}", 1)[-1]
        return ("svg" if tag == "svg" else "xml"), True
    python_hint = re.match(r"^(?:#![^\n]*python|from |import |def |class )", text)
    if suffix in {"py", "pyi", "pyw"} or python_hint:
        if len(text) > 65536 or sum(text.count(ch) for ch in "([{+-*&|/%.~^@") > 512:
            return "python", False
        tree = ast.parse(text, filename="<memory>")
        signals = (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        if any(isinstance(node, signals) for node in tree.body):
            return "python", True
        return "python", False
    return "txt", False


def _classify(data: bytes, suffix: str) -> tuple[str, bool]:
    if data.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return _archive(data)
    if data.startswith(b"%PDF-"):
        return "pdf", _pdf(data)
    if data.startswith(b"MZ"):
        pos = int.from_bytes(data[60:64], "little")
        if pos >= 64 and pos + 24 <= len(data) and data.startswith(b"PE\0\0", pos):
            flags = int.from_bytes(data[pos + 22:pos + 24], "little")
            return ("dll" if flags & 0x2000 else "pe"), False
        return "pe", False
    if data.startswith(b"SQLite format 3\0"):
        page = int.from_bytes(data[16:18], "big")
        page = 65536 if page == 1 else page
        valid = (
            512 <= page <= 65536 and page & (page - 1) == 0 and len(data) % page == 0
            and data[18] in (1, 2) and data[19] in (1, 2) and data[100] in (5, 13)
        )
        return "sqlite", valid
    if data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand == b"qt  " or brand in _MEDIA_BRANDS:
            return ("mov" if brand == b"qt  " else "mp4"), _movie(data)
    if data.startswith(b"RIFF"):
        if data[8:12] == b"WAVE":
            return "wav", _wave(data)
        if data[8:12] == b"WEBP":
            return "webp", _image(data, "webp")
    if data.startswith(b"fLaC"):
        return "flac", False
    if data.startswith(b"ID3"):
        return "mp3", False
    for key, magic in _IMAGES.items():
        if data.startswith(magic):
            return key, _image(data, key)

    hint = filetype.guess(data[:8192])
    if hint and hint.extension in _OTHER_HINTS | {"mp3", "flac"}:
        return hint.extension, False
    return _text(data, suffix)


def detect(name: str, data: bytes) -> tuple[str, str]:
    """Return a lowercase kind and verified, probable, conflict, or unknown.

    Only the supplied bytes are inspected. Callers must never pass a prefix as
    a complete file. An extension is a consistency check, never sufficient proof.
    """
    if not isinstance(name, str) or not isinstance(data, bytes) or not 0 < len(data) <= _MAX_BYTES:
        return _UNKNOWN
    stem, _, suffix = name.rpartition(".")
    suffix = suffix.casefold() if stem else ""
    try:
        kind, verified = _classify(data, suffix)
    except Exception:
        # Never propagate a parser's diagnostic (it may quote private input).
        return _UNKNOWN
    if kind == "unknown":
        return _UNKNOWN
    expected = _ALIASES.get(suffix, suffix)
    if expected and expected != kind and (kind != "txt" or expected in _BINARY_NAMES):
        return kind, "conflict"
    return kind, "verified" if verified else "probable"
