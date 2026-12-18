"""Build a deterministic, synthetic holdout in an empty directory.

Use Python 3.11+ and a Pillow build with JPEG and WebP support. The generation
code and labels do not depend on any organizer or classifier.
"""

import hashlib
import io
import wave
import zipfile
from pathlib import Path, PurePosixPath

from PIL import Image


IMAGES = ("jpeg", "png", "webp", "gif", "tiff", "bmp")
FORMATS = (*IMAGES, "pdf", "wav", "docx", "xlsx", "pptx")
SUFFIX = {"jpeg": "jpg", "tiff": "tif"}


def _zip(parts: dict[str, bytes]) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in parts.items():
            entry = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            entry.create_system = 0
            archive.writestr(entry, data)
    return stream.getvalue()


def _office(kind: str, token: str) -> bytes:
    """Produce small XML packages with a paragraph, a cell or a blank deck."""
    ns = "http://schemas.openxmlformats.org"
    rel = f"{ns}/officeDocument/2006/relationships"
    package = f"{ns}/package/2006"
    mime = "application/vnd.openxmlformats-officedocument"
    parts = {}

    def link(role: str, target: str) -> bytes:
        return (
            f'<Relationships xmlns="{package}/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/{role}" Target="{target}"/>'
            "</Relationships>"
        ).encode()

    if kind == "docx":
        main = "word/document.xml"
        content = "wordprocessingml.document"
        body = (
            f'<w:document xmlns:w="{ns}/wordprocessingml/2006/main">'
            f"<w:body><w:p><w:r><w:t>{token}</w:t></w:r></w:p></w:body></w:document>"
        )
    elif kind == "xlsx":
        main = "xl/workbook.xml"
        content = "spreadsheetml.sheet"
        sheet = f"{ns}/spreadsheetml/2006/main"
        body = (
            f'<workbook xmlns="{sheet}" xmlns:r="{rel}"><sheets>'
            '<sheet name="Tiles" sheetId="1" r:id="rId1"/></sheets></workbook>'
        )
        parts["xl/_rels/workbook.xml.rels"] = link("worksheet", "worksheets/sheet1.xml")
        parts["xl/worksheets/sheet1.xml"] = (
            f'<worksheet xmlns="{sheet}"><sheetData><row r="1">'
            f'<c r="A1" t="inlineStr"><is><t>{token}</t></is></c>'
            "</row></sheetData></worksheet>"
        ).encode()
    else:
        main = "ppt/presentation.xml"
        content = "presentationml.presentation"
        body = (
            f'<p:presentation xmlns:p="{ns}/presentationml/2006/main">'
            f'<!--{token}--><p:notesSz cx="6858000" cy="9144000"/></p:presentation>'
        )
    overrides = f'<Override PartName="/{main}" ContentType="{mime}.{content}.main+xml"/>'
    if kind == "xlsx":
        overrides += (
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            f'ContentType="{mime}.spreadsheetml.worksheet+xml"/>'
        )
    parts["[Content_Types].xml"] = (
        f'<Types xmlns="{package}/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>'
    ).encode()
    parts["_rels/.rels"] = link("officeDocument", main)
    parts[main] = body.encode()
    return _zip(parts)


def _pdf(token: str) -> bytes:
    """A one-page PDF with a filled rectangle and a conventional xref table."""
    paint = b"0.2 0.4 0.7 rg 18 20 36 32 re f\n"
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] "
        b"/Resources << >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(paint) + paint + b"endstream",
    )
    output = bytearray(f"%PDF-1.4\n%{token}\n".encode())
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(output))
        output.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    start = len(output)
    output.extend(b"xref\n0 5\n0000000000 65535 f \n")
    for offset in offsets:
        output.extend(b"%010d 00000 n \n" % offset)
    output.extend(b"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n%d\n" % start)
    return bytes(output) + b"%%EOF\n"


def _sample(kind: str, seed: str, *, flip: bool = False) -> bytes:
    digest = hashlib.shake_256(seed.encode())
    token = digest.hexdigest(12)
    stream = io.BytesIO()
    if kind in IMAGES:
        pixels = bytearray(digest.digest(24 * 16 * 3))
        if flip:
            pixels[-1] ^= 1
        image = Image.frombytes("RGB", (24, 16), bytes(pixels))
        image.save(stream, format=kind)
        return stream.getvalue()
    if kind == "wav":
        with wave.open(stream, "wb") as audio:
            audio.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
            audio.writeframes(bytes(120 + (b % 16) for b in digest.digest(800)))
        return stream.getvalue()
    if kind == "pdf":
        return _pdf(token)
    if kind in {"docx", "xlsx", "pptx"}:
        return _office(kind, token)
    raise ValueError(kind)


def build(root: Path) -> list[dict]:
    """Write the tree once and return labels. The caller owns the directory."""
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise ValueError("The corpus requires an empty directory")
    rows = []

    def emit(path, cohort, eligible, kind=None, data=None):
        target = root.joinpath(*PurePosixPath(path).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(data if data is not None else _sample(kind, path))
        rows.append(dict(path=path, kind=kind, eligible=eligible, cohort=cohort))

    for index, kind in enumerate(FORMATS):
        ext = SUFFIX.get(kind, kind)
        for name, suffix in (
            ("Kiesel 01", ext), ("纸风车", kind), ("Lúa-mới", ext.upper()), ("Φως", kind.title())
        ):
            emit(f"{name}-{index:02}.{suffix}", "loose", True, kind)
        for folder in ("Origami/风铃", "Mosaïque/لقطات"):
            emit(f"{folder}/Tile-{index:02}.{ext}", "nested", True, kind)
        emit(f"Glint-{index:02}", "renamed", None, kind)
        other = FORMATS[(index + 5) % len(FORMATS)]
        emit(f"Swatch-{index:02}.{other}", "renamed", None, kind)

    # One independent triple per format, with two loose and one nested copy.
    for index, kind in enumerate((*IMAGES, "pdf", "wav")):
        data = _sample(kind, f"triple-{index}")
        ext = SUFFIX.get(kind, kind)
        for stem in ("Breeze", "拷贝", "Petals/Sol"):
            emit(f"{stem}-{index:02}.{ext}", "exact", True, kind, data)
    for index in range(8):
        kind = ("bmp", "png")[index % 2]
        stem = f"Facet-{index:02}"
        for folder in ("Amber", "Lilac"):
            data = _sample(kind, stem, flip=folder == "Lilac")
            emit(f"{folder}/{stem}.{kind}", "near", True, kind, data)

    # Recognizable beginnings with no complete payload, plus plain text.
    prefixes = {
        "jpg": b"\xff\xd8\xff\xe0", "png": b"\x89PNG\r\n\x1a\n",
        "webp": b"RIFF\x20\0\0\0WEBP", "gif": b"GIF89a", "tif": b"II*\0",
        "bmp": b"BM", "pdf": b"%PDF-1.7\n", "wav": b"RIFF\x20\0\0\0WAVE",
        "mp4": b"\0\0\0\x18ftypisom", "mov": b"\0\0\0\x18ftypqt  ",
        "docx": b"PK\x03\x04word", "xlsx": b"PK\x03\x04xl", "pptx": b"PK\x03\x04ppt",
    }
    for index, (ext, prefix) in enumerate(prefixes.items()):
        emit(f"Chip-{index}.{ext}", "impostor", False, data=prefix)
        emit(f"Glyph-{index}.{ext}", "impostor", False, data=f"fake {index}".encode())
    for index, ext in enumerate(("zip", "cbz", "docx", "xlsx", "pptx", "jpg", "wav", "pdf")):
        data = _zip({"tile.png": _sample("png", f"packed-{index}")})
        emit(f"Casket-{index}.{ext}", "archive", False, data=data)
    for index, ext in enumerate(("part", "crdownload", "download", "tmp", "partial", "bak")):
        emit(f"Ripple-{index}.png.{ext}", "unfinished", False, "png")

    for index, name in enumerate((
        "Passport", "Bank-statement", "Tax-Return", "PaySlip", "Medical-Record",
        "Confidential", "身份证", "银行卡", "护照", "工资单", "病历"
    )):
        emit(f"{name}-sample-{index}.jpg", "sensitive", False, "jpeg")
        emit(f"{name}/Quilt-{index}.pdf", "sensitive", False, "pdf")

    zones = {
        "software": ("node_modules", "Lib/site-packages", "venv/Lib", "Program Files",
                     "Sample.app/Contents/Resources", "Windows/System32"),
        "sync": ("OneDrive", "Dropbox", "Google Drive", "iCloud Drive",
                 "OneDrive - Prisms", "坚果云"),
        "cache": ("Cache", "Caches", "Code Cache", "GPUCache", "__pycache__", "Thumbnails"),
    }
    for cohort, folders in zones.items():
        for folder in folders:
            for kind in ("png", "wav", "docx"):
                emit(f"Prisms/{folder}/Inlay/Mint-{kind}.{kind}", cohort, False, kind)

    markers = {
        "package.json": b'{"name":"tessera","private":true}',
        "pyproject.toml": b'[project]\nname="lattice"\nversion="0.1.0"\n',
        "Cargo.toml": b'[package]\nname="zigzag"\nversion="0.1.0"\n',
        "go.mod": b"module example.invalid/prism\n\ngo 1.20\n",
        "pom.xml": (b'<project xmlns="http://maven.apache.org/POM/4.0.0">'
                    b'<modelVersion>4.0.0</modelVersion><groupId>orb</groupId>'
                    b'<artifactId>dot</artifactId><version>1</version></project>'),
    }
    for index, (marker, data) in enumerate(markers.items()):
        branch = f"Kites/Loop-{index}"
        emit(f"{branch}/Tones/{marker}", "project", False, data=data)
        assets = (("Sky.png", "png"), ("Parts/Moss.jpg", "jpeg"), ("Parts/Dot.pdf", "pdf"))
        for rel, kind in assets:
            emit(f"{branch}/Tones/{rel}", "project", False, kind)
        for kind in ("gif", "wav"):
            emit(f"{branch}/Shapes/Coral-{kind}.{kind}", "sibling", True, kind)

    for index, (ext, sidecar, content) in enumerate((
        ("jpg", "xmp", "<rating>2</rating>"), ("jpg", "aae", "<plist><dict/></plist>"),
        ("png", "json", '{"rating":3}'), ("wav", "srt", "1\n00:00:00,000 --> 00:00:00,050\n♪"),
        ("wav", "cue", 'FILE "Duet-4.wav" WAVE'), ("wav", "lrc", "[00:00.01]la"),
        ("pdf", "txt", "Page 1"), ("tif", "xml", "<tile/>"), ("bmp", "nfo", "Pattern"),
        ("jpg", "XMP", "<rating>1</rating>"),
    )):
        stem = f"Duet-{index}"
        kind = {"jpg": "jpeg", "tif": "tiff"}.get(ext, ext)
        emit(f"{stem}.{ext}", "companion", False, kind)
        if index in (0, 2):
            emit(f"{stem}.webp", "companion", False, "webp")
        companion = stem.lower() if index == 9 else stem
        emit(f"{companion}.{sidecar}", "companion", False, data=content.encode())

    # Compound sidecar names and same-stem pairs can be policy dependent.
    for index in range(8):
        name = f"Flint-{index}"
        emit(f"{name}.jpg", "ambiguous", None, "jpeg")
        if index < 4:
            emit(f"{name}.jpg.json", "ambiguous", None, data=f'{{"tile":{index}}}'.encode())
        else:
            emit(f"{name}.png", "ambiguous", None, "png")
    return rows
