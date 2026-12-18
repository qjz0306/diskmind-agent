"""In-memory fixtures for optional signals. Do not depend on a particular OS."""

import importlib.util
import io
import json
import struct
import sys
import unittest
import zipfile
from unittest.mock import patch

from PIL import Image

from diskmind_agent.evidence import signals


def package(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as stream:
        for path, value in files.items():
            stream.writestr(path, value)
    return out.getvalue()


def windows(library):
    # Headers and an empty data section only, no instructions.
    data = bytearray(1024)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 60, 128)
    struct.pack_into("<4sHHIIIHH", data, 128, b"PE\0\0", 332, 1, 0, 0, 0, 224,
                     0x2102 if library else 0x102)
    struct.pack_into("<H", data, 152, 267)
    struct.pack_into("<III", data, 180, 0x400000, 4096, 512)
    struct.pack_into("<II", data, 208, 8192, 512)
    struct.pack_into("<I", data, 244, 16)
    struct.pack_into("<8sIIII", data, 376, b".data", 1, 4096, 512, 512)
    struct.pack_into("<I", data, 412, 0x40000040)
    return bytes(data)


def photo(date=b"2024:12:01 11:23:00"):
    # A small TIFF header and two directories in a JPEG EXIF segment.
    make = b"ExampleCamera\0"
    tags = b"II*\0" + struct.pack("<IH", 8, 2)
    tags += struct.pack("<HHII", 0x110, 2, len(make), 56)
    tags += struct.pack("<HHIII", 0x8769, 4, 1, 38, 0)
    tags += struct.pack("<HHHIII", 1, 0x9003, 2, len(date) + 1, 56 + len(make), 0)
    out = io.BytesIO()
    with Image.new("RGB", (2, 2), "blue") as image:
        image.save(out, format="JPEG", exif=b"Exif\0\0" + tags + make + date + b"\0")
    return out.getvalue()


def tagged_audio():
    text = b"\x03ExampleTrack"
    tag = b"TIT2" + struct.pack(">I", len(text)) + b"\0\0" + text
    return b"ID3\x04\0\0" + struct.pack(">I", len(tag)) + tag + b"\xff\xfb\x90\x64" + bytes(413)


class StandardEvidenceTests(unittest.TestCase):
    def test_only_metadata_presence_is_reported(self):
        parts = {
            "[Content_Types].xml": b"<Types/>",
            "word/document.xml": b"<document/>",
            "docProps/core.xml": (
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
                'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                '<dc:creator>Private Example</dc:creator></cp:coreProperties>'
            ),
        }
        self.assertEqual(signals("x.docx", package(parts), "docx"), ["office_author"])
        parts["docProps/core.xml"] = b"<!DOCTYPE foo><foo/>"
        self.assertEqual(signals("x.docx", package(parts), "docx"), [])

    def test_wheel_structure_and_unsafe_paths(self):
        files = {"sample-1.0.dist-info/" + leaf: b"a" for leaf in ("RECORD", "WHEEL", "METADATA")}
        name = "sample-1.0-py3-none-any.whl"
        with patch.object(zipfile.ZipFile, "extractall") as extract:
            self.assertEqual(signals(name, package(files), "zip"), ["wheel_layout"])
            extract.assert_not_called()
        self.assertEqual(signals(name, package(files | {"../invalid": b"z"}), "zip"), [])
        del files["sample-1.0.dist-info/WHEEL"]
        self.assertEqual(signals(name, package(files), "zip"), [])

    def test_record_rows(self):
        record = (
            b"sample-1.0.dist-info/METADATA,sha256=" + b"A" * 43
            + b",208\nsample-1.0.dist-info/RECORD,,\n"
        )
        self.assertEqual(signals("RECORD", record, "txt"), ["python_record"])
        self.assertEqual(signals("record.csv", record, "txt"), [])
        self.assertEqual(signals("RECORD", record.replace(b"sha256", b"bad"), "txt"), [])

    def test_conda_package(self):
        obj = {"name": "sample", "version": "1", "build": "a", "build_number": 0,
               "files": ["share/example"]}
        raw = json.dumps(obj).encode()
        self.assertEqual(signals("sample-1-a.json", raw, "json"), ["conda_manifest"])
        self.assertEqual(signals("other.json", raw, "json"), [])
        obj["files"] = ["../wrong"]
        self.assertEqual(signals("sample-1-a.json", json.dumps(obj).encode(), "json"), [])

    def test_id3_tag_not_its_value(self):
        data = tagged_audio()
        self.assertEqual(signals("x.mp3", data, "mp3"), ["audio_tags"])
        self.assertEqual(signals("x.mp3", data[:16], "mp3"), [])
        self.assertEqual(signals("x.mp3", data.replace(b"TIT2", b"APIC"), "mp3"), [])
        self.assertEqual(signals("x.mp3", data[:6] + b"\x80" + data[7:], "mp3"), [])

    def test_bounds_and_no_side_effects(self):
        data = tagged_audio()
        with patch("builtins.open") as opened:
            self.assertEqual(signals("private.mp3", data, "mp3"), ["audio_tags"])
            self.assertEqual(signals("../name.mp3", data, "mp3"), [])
            self.assertEqual(signals("large", bytes((16 << 20) + 1), "mp3"), [])
            self.assertEqual(signals("bad.docx", b"PK\x03\x04", "docx"), [])
            opened.assert_not_called()

    def test_missing_optional_readers_return_no_signal(self):
        with patch.dict(sys.modules, {"tinycss2": None, "pefile": None, "exifread": None}):
            self.assertEqual(signals("app.exe", windows(False), "pe"), [])
            self.assertEqual(signals("picture.jpg", photo(), "jpeg"), [])
            self.assertEqual(signals("test.css", b"body { color: red; }", "txt"), [])


class OptionalEvidenceTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("tinycss2"), "tinycss2 missing")
    def test_stylesheet(self):
        style = b"body { color: red; }"
        self.assertEqual(signals("file.css", style, "txt"), ["stylesheet_rules"])
        self.assertEqual(signals("file.css", style[:-1], "txt"), [])
        self.assertEqual(signals("file.css", b"body { broken }", "txt"), [])
        self.assertEqual(signals("file.css", b" " * 65536 + style, "txt"), [])

    @unittest.skipUnless(importlib.util.find_spec("pefile"), "pefile missing")
    def test_windows_headers(self):
        exe = windows(False)
        self.assertEqual(signals("app.exe", exe, "pe"), ["windows_executable"])
        self.assertEqual(signals("part.dll", windows(True), "dll"), ["windows_library"])
        self.assertEqual(signals("part.dll", exe[:300], "dll"), [])

    @unittest.skipUnless(importlib.util.find_spec("exifread"), "ExifRead missing")
    def test_camera_metadata_and_invalid_timestamp(self):
        self.assertEqual(signals("x.jpg", photo(), "jpeg"), ["camera_exif"])
        self.assertEqual(signals("x.jpg", photo(b"2024:15:01 01:02:03"), "jpeg"), [])
        self.assertEqual(signals("x.jpg", photo()[:50], "jpeg"), [])


if __name__ == "__main__":
    unittest.main()
