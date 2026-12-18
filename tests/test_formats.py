"""Only generated, in-memory containers are used. Nothing is extracted or executed."""

import io
import struct
import unittest
import wave
import zipfile
from unittest.mock import patch

from PIL import Image, features

from diskmind_agent.formats import detect


def raster(kind="png"):
    out = io.BytesIO()
    with Image.new("RGB", (7, 5), (9, 30, 51)) as image:
        image.save(out, format=kind)
    return out.getvalue()


def archive(parts, compression=zipfile.ZIP_DEFLATED):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=compression) as z:
        for name, value in parts.items():
            z.writestr(name, value)
    return out.getvalue()


def office(kind):
    main, ns, variant, root = {
        "docx": ("word/document.xml", "wordprocessingml", "document", "document"),
        "xlsx": ("xl/workbook.xml", "spreadsheetml", "sheet", "workbook"),
        "pptx": ("ppt/presentation.xml", "presentationml", "presentation", "presentation"),
    }[kind]
    return {
        "[Content_Types].xml": (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            f'<Override PartName="/{main}" ContentType="application/vnd.openxmlformats-'
            f'officedocument.{ns}.{variant}.main+xml"/></Types>'
        ),
        "_rels/.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
            f'officeDocument/2006/relationships/officeDocument" Target="{main}"/>'
            '</Relationships>'
        ),
        main: f'<{root} xmlns="http://schemas.openxmlformats.org/{ns}/2006/main"/>',
    }


def pdf(extra=b""):
    doc = bytearray(b"%PDF-1.4\n")
    entries = [b"0000000000 65535 f \n"]
    for i, part in enumerate((
        b"/Type /Catalog /Pages 2 0 R " + extra,
        b"/Type /Pages /Kids [3 0 R] /Count 1",
        b"/Type /Page /Parent 2 0 R /MediaBox [0 0 1 1]",
    ), start=1):
        entries.append(b"%010d 00000 n \n" % len(doc))
        doc += b"%d 0 obj\n<< " % i + part + b" >>\nendobj\n"
    offset = len(doc)
    doc += b"xref\n0 4\n" + b"".join(entries)
    doc += b"trailer\n<< /Root 1 0 R /Size 4 >>\nstartxref\n%d\n%%%%EOF\n" % offset
    return bytes(doc)


def wav():
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(8000)
        f.writeframes(bytes(80))
    return out.getvalue()


def box(kind, value):
    return struct.pack(">I4s", len(value) + 8, kind) + value


def movie(brand=b"isom", handler=b"vide"):
    versioned_header = bytes(12) + struct.pack(">II", 10, 20)
    media = box(b"mdhd", versioned_header) + box(b"hdlr", bytes(8) + handler)
    track = box(b"tkhd", versioned_header) + box(b"mdia", media)
    metadata = box(b"mvhd", versioned_header) + box(b"trak", track)
    return box(b"ftyp", brand + bytes(4)) + box(b"moov", metadata) + box(b"mdat", b"frame")


class RasterTests(unittest.TestCase):
    def test_formats_suffixes_and_extensionless_input(self):
        for kind, suffix in [
            ("jpeg", "JPG"), ("png", "PNG"), ("gif", "gif"), ("bmp", "bmp"),
            ("tiff", "tif"), ("webp", "webp"),
        ]:
            if kind == "webp" and not features.check("webp"):
                continue
            with self.subTest(kind=kind):
                data = raster(kind)
                self.assertEqual(detect("item." + suffix, data), (kind, "verified"))
                self.assertEqual(detect("no_extension", data), (kind, "verified"))
                self.assertEqual(detect("wrong.exe", data), (kind, "conflict"))
                self.assertNotEqual(detect("item." + suffix, data[:20])[1], "verified")

    def test_corruption_and_trailing_payload(self):
        data = raster()
        invalid = data[:-16] + bytes([data[-16] ^ 1]) + data[-15:]
        for candidate in (invalid, data + b"trailing", data[:-1]):
            self.assertNotEqual(detect("x.png", candidate)[1], "verified")
        self.assertNotEqual(detect("x.jpg", raster("jpeg")[:-2])[1], "verified")

    def test_large_dimensions_are_rejected_before_decoding(self):
        data = raster()
        with patch("diskmind_agent.formats.imagesize.get", return_value=(8000, 8000)):
            with patch.object(Image, "open") as decoder:
                self.assertNotEqual(detect("too-big.png", data)[1], "verified")
                decoder.assert_not_called()

    def test_animation_not_reduced_to_a_verified_still(self):
        output = io.BytesIO()
        with Image.new("RGB", (4, 4), "green") as a, Image.new("RGB", (4, 4), "red") as b:
            a.save(output, format="PNG", save_all=True, append_images=[b], duration=100)
        self.assertEqual(detect("frames.png", output.getvalue()), ("png", "probable"))


class ContainerTests(unittest.TestCase):
    def test_office_families(self):
        for kind in ("docx", "xlsx", "pptx"):
            with self.subTest(kind=kind):
                data = archive(office(kind))
                self.assertEqual(detect("report." + kind, data), (kind, "verified"))
                self.assertEqual(detect("file.pdf", data), (kind, "conflict"))
                self.assertNotEqual(detect("file." + kind, data[:-6])[1], "verified")
        self.assertEqual(detect("wrong.docx", archive({"a": b"a"})), ("zip", "conflict"))

    def test_macros_and_links_do_not_pass(self):
        doc = office("docx")
        rel = doc["_rels/.rels"].replace('Id="rId1"', 'Id="rId1" TargetMode="External"')
        manifest = doc["[Content_Types].xml"].replace("document.main", "document.macroEnabled.main")
        for extra in [
            {"word/vbaProject.bin": b"x"}, {"word/activeX/part.bin": b"x"},
            {"[Content_Types].xml": manifest}, {"word/_rels/document.xml.rels": rel},
            {"_rels/.rels": rel}, {"word/document.xml": b"<wrong/>"},
            {"xl/workbook.xml": b"<other/>"}, {"word/document.xml": b"<!DOCTYPE doc><doc/>"},
            {"Word/DOCUMENT.XML": b"other"}, {"word/embeddings/package.bin": b"embedded"},
        ]:
            with self.subTest(part=next(iter(extra))):
                self.assertNotEqual(detect("report.docx", archive(doc | extra))[1], "verified")
        del doc["_rels/.rels"]
        self.assertNotEqual(detect("unlinked.docx", archive(doc))[1], "verified")

    def test_zip_budget_and_member_validation(self):
        ok = archive({"notes.txt": b"ordinary"}, zipfile.ZIP_STORED)
        self.assertEqual(detect("set.zip", ok), ("zip", "verified"))
        for payload in (
            ok.replace(b"ordinary", b"modified"),
            archive({"../path": b"x"}),
            archive({"f": b"x", "F": b"y"}),
            archive({"a": bytes(512 * 1024)}),
            ok[:-18], b"PK\x03\x04",
        ):
            self.assertNotEqual(detect("set.zip", payload)[1], "verified")

    def test_pdf_structure_and_active_features(self):
        doc = pdf()
        self.assertEqual(detect("read.pdf", doc), ("pdf", "verified"))
        for payload in (
            b"%PDF-1.7\nstartxref\n42\n%%EOF", doc[:-7], doc + b"more",
            doc.replace(b"0000000009 00000 n", b"0000000008 00000 n"),
            pdf(b"/Encrypt 9 0 R"), pdf(b"/OpenAction 4 0 R"), pdf(b"/JS (action)"),
        ):
            self.assertNotEqual(detect("read.pdf", payload)[1], "verified")


class MediaTests(unittest.TestCase):
    def test_audio(self):
        data = wav()
        self.assertEqual(detect("tone.wav", data), ("wav", "verified"))
        self.assertNotEqual(detect("tone.wav", data[:-1])[1], "verified")
        self.assertEqual(detect("x.flac", b"fLaC" + bytes(42)), ("flac", "probable"))
        self.assertEqual(detect("x.mp3", b"ID3" + bytes(32)), ("mp3", "probable"))

    def test_movie_metadata_and_track_boundaries(self):
        self.assertEqual(detect("x.mp4", movie()), ("mp4", "verified"))
        self.assertEqual(detect("x.mov", movie(b"qt  ")), ("mov", "verified"))
        for data in [
            box(b"ftyp", b"isom" + bytes(4)), movie()[:-1], movie(handler=b"soun"),
            movie().replace(b"mvhd", b"free"), movie() + b"short",
            box(b"ftyp", b"mp42" + bytes(4)) + struct.pack(">I4s", 1, b"moov"),
        ]:
            self.assertNotEqual(detect("x.mp4", data)[1], "verified")


class TextAndSafetyTests(unittest.TestCase):
    def test_text_and_data(self):
        self.assertEqual(detect("README", "纯文本".encode()), ("txt", "probable"))
        self.assertEqual(detect("raw", b'{"items": [1,2]}'), ("json", "verified"))
        self.assertEqual(detect("items.json", "[1,2]".encode("utf-16")), ("json", "verified"))
        self.assertEqual(detect("doc.xml", b"<a><b/></a>"), ("xml", "verified"))
        self.assertEqual(detect("pic.jpg", b"not a picture"), ("txt", "conflict"))
        for xml in [
            b"<unclosed>",
            b'<a>' * 200 + b"</a>" * 200,
            b'<!DOCTYPE a [<!ENTITY b SYSTEM "urn:sample">]><a>&b;</a>',
        ]:
            self.assertNotEqual(detect("bad.xml", xml)[1], "verified")
        for data in (b"{", b'{"a": NaN}', b"[" * 8192 + b"]" * 8192):
            self.assertNotEqual(detect("bad.json", data)[1], "verified")

    def test_sources_and_binaries_are_not_run(self):
        code = b"import os\nraise AssertionError('input was executed')\n"
        self.assertEqual(detect("module.py", code), ("python", "verified"))
        pe = bytearray(128)
        pe[:2] = b"MZ"
        struct.pack_into("<I", pe, 60, 64)
        pe[64:68] = b"PE\0\0"
        self.assertEqual(detect("bad.pdf", bytes(pe)), ("pe", "conflict"))
        struct.pack_into("<H", pe, 86, 0x2000)
        self.assertEqual(detect("mod.dll", bytes(pe)), ("dll", "probable"))
        db = bytearray(512)
        db[:16] = b"SQLite format 3\0"
        db[16:20] = bytes((2, 0, 1, 1))
        db[100] = 13
        self.assertEqual(detect("store.db", bytes(db)), ("sqlite", "verified"))
        self.assertNotEqual(detect("store.db", bytes(db[:-1]))[1], "verified")

    def test_non_disclosure_and_no_path_access(self):
        value = b"example text"
        with patch("builtins.open", side_effect=AssertionError("unexpected path open")) as opened:
            self.assertEqual(detect("never-read.txt", value), ("txt", "probable"))
            opened.assert_not_called()
        with patch("diskmind_agent.formats.filetype.guess", side_effect=ValueError("private marker")):
            self.assertEqual(detect("marker", value), ("unknown", "unknown"))
        for payload in (b"", b"\x00\x01\x02", bytes((16 << 20) + 1)):
            self.assertEqual(detect("example.png", payload), ("unknown", "unknown"))


if __name__ == "__main__":
    unittest.main()
