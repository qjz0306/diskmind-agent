"""Public scan and CLI behavior using only temporary, synthetic files."""

import hashlib
import io
import json
import os
import stat
import tempfile
import unittest
import wave
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from diskmind_agent import Limits, ScopeError, scan
from diskmind_agent import core
from diskmind_agent.__main__ import main


def image(color="blue"):
    out = io.BytesIO()
    with Image.new("RGB", (8, 5), color) as source:
        source.save(out, format="PNG")
    return out.getvalue()


def audio():
    out = io.BytesIO()
    with wave.open(out, "wb") as source:
        source.setnchannels(1)
        source.setsampwidth(1)
        source.setframerate(8000)
        source.writeframes(bytes(64))
    return out.getvalue()


def cli(*options):
    stdout, stderr = io.StringIO(), io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        status = main(["preview", *options])
    return status, stdout.getvalue(), stderr.getvalue()


class FolderCase(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="dmcase")
        self.addCleanup(work.cleanup)
        self.scratch = Path(work.name).resolve()
        self.root = self.scratch / "Selection"
        self.root.mkdir()
        self.png = image()

    def put(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def named(self, mode="source", **options):
        return scan(self.root, include_names=True, **options).view(mode)


class BoundsTests(FolderCase):
    def test_limit_types_and_ranges(self):
        for key, top in (
            ("max_files", 20_000), ("max_bytes", 4 << 30), ("file_bytes", 16 << 20),
            ("max_depth", 48), ("workers", 8),
        ):
            with self.subTest(key=key):
                Limits(**{key: top})
                for bad in (False, True, 0, -1, 1.0, top + 1):
                    with self.assertRaises(ValueError):
                        Limits(**{key: bad})
        with self.assertRaises(ValueError):
            Limits(evidence=1)
        with self.assertRaises(TypeError):
            scan(self.root, include_names="false")

    def test_empty_and_invalid_requests(self):
        snapshot = scan(self.root)
        page = snapshot.view()
        self.assertEqual(page["items"], [])
        self.assertEqual(page["summary"]["files"], 0)
        self.assertIsNone(page["next_offset"])
        for args in ({"mode": "delete"}, {"show": "unknown"}, {"offset": -1}, {"offset": True},
                     {"limit": 101}, {"limit": -1}, {"limit": False}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                snapshot.view(**args)
        file = self.put("not-a-folder.png", self.png)
        hidden = self.root / ".hidden"
        hidden.mkdir()
        for bad in ("", file, self.root / "absent", self.root / ".." / self.root.name, hidden):
            with self.subTest(selection=bad), self.assertRaises(ScopeError):
                scan(bad)

    def test_budgets_and_depth(self):
        self.put("a.txt", b"")
        self.put("b.txt", b"1" * 9)
        self.put("c.txt", b"2" * 8)
        self.put("d.txt", b"3" * 4)
        self.put("e/f.txt", b"ok")
        self.put("e/deep/no.txt", b"unseen")
        page = self.named(limits=Limits(file_bytes=8, max_bytes=10, max_depth=1))
        summary = page["summary"]
        self.assertEqual((summary["files"], summary["checked"], summary["bytes_read"]), (5, 2, 10))
        self.assertEqual(summary["skipped"], {"depth_limit": 1})
        reasons = {x["path"]: x["reason"] for x in page["items"]}
        self.assertEqual(reasons["a.txt"], "empty")
        self.assertEqual(reasons["b.txt"], "size_limit")
        self.assertEqual(reasons["d.txt"], "byte_limit")
        self.assertNotIn("e/deep/no.txt", reasons)

    def test_interrupted_inventory_cannot_free_a_partial_family(self):
        self.put("a.png", self.png)
        self.put("a.png.xmp", b"unseen companion")
        page = self.named(limits=Limits(max_files=1))
        self.assertEqual(page["summary"]["files"], 1)
        self.assertEqual(page["summary"]["skipped"], {"entry_limit": 1})
        self.assertEqual(page["items"][0]["reason"], "incomplete")
        self.assertEqual(page["items"][0]["action"], "hold")

    def test_filters_and_stable_pagination(self):
        self.put("a.png", self.png)
        self.put("b.png", image("red"))
        self.put("c.png", image("yellow"))
        self.put("d.txt", b"unsupported")
        self.put("album/pic.png", image("green"))
        snapshot = scan(self.root)
        all_rows = snapshot.view()
        self.assertEqual(all_rows["summary"]["actions"], {"propose": 3, "same": 1, "hold": 1})
        for key, count in (("all", 5), ("propose", 3), ("same", 1), ("hold", 1), ("duplicates", 0)):
            with self.subTest(key=key):
                first = snapshot.view(show=key, limit=2)
                self.assertEqual(first["summary"], all_rows["summary"])
                self.assertEqual(first["matched"], count)
                self.assertEqual(first["next_offset"], 2 if count > 2 else None)
                expected = [x for x in all_rows["items"] if key == "all" or key == x["action"]]
                self.assertEqual(first["items"], expected[:2])
                self.assertEqual(snapshot.view(show=key, offset=2)["items"], expected[2:])
                self.assertEqual(snapshot.view(show=key, offset=50)["items"], [])
        only = snapshot.view(limit=0)
        self.assertEqual(only["summary"], all_rows["summary"])
        self.assertEqual(only["items"], [])
        self.assertIsNone(only["next_offset"])


class PlanningTests(FolderCase):
    def test_renaming_applies_across_pages_and_preserves_existing_names(self):
        (self.root / "organized").mkdir()
        (self.root / "Organized (2)").mkdir()
        self.put("a/scene.png", self.png)
        self.put("b/SCENE.PNG", image("red"))
        snapshot = scan(self.root, include_names=True)
        self.assertEqual(snapshot.view()["summary"]["actions"]["same"], 2)
        page = snapshot.view("type")
        names = [x["proposed_path"] for x in page["items"]]
        self.assertEqual(names, ["Organized (3)/images/scene.png", "Organized (3)/images/SCENE (2).PNG"])
        self.assertEqual(snapshot.view("type", offset=1, limit=1)["items"], page["items"][1:])
        self.assertFalse((self.root / "Organized (3)").exists())

    def test_utc_month_and_cross_category_family(self):
        one = self.put("one.png", self.png)
        two = self.put("one.wav", audio())
        os.utime(one, (1704067200, 1704067200))  # January 1, 2024 UTC
        os.utime(two, (1704067200, 1704067200))
        snapshot = scan(self.root)
        items = snapshot.view("type")["items"]
        self.assertEqual({row["group"] for row in items}, {"paired"})
        self.assertEqual(len({row["family"] for row in items}), 1)
        self.assertEqual({row["group"] for row in snapshot.view("month")["items"]}, {"2024-01"})

    def test_same_prefix_and_size_are_not_enough(self):
        prefix = b"p" * 8192
        identical = prefix + b"A"
        for n in ("one", "two", "three"):
            self.put(n + ".dat", identical)
        self.put("four.dat", prefix + b"B")
        self.put("empty.dat", b"")
        self.put("also-empty.dat", b"")
        page = scan(self.root, include_names=True).view(show="duplicates")
        self.assertEqual(page["matched"], 3)
        self.assertEqual(len({row["duplicate_group"] for row in page["items"]}), 1)
        self.assertEqual({row["path"] for row in page["items"]}, {"one.dat", "two.dat", "three.dat"})
        summary = page["summary"]
        self.assertEqual(summary["duplicate_groups"], 1)
        self.assertEqual(summary["duplicate_pairs"], 3)
        self.assertEqual(summary["repeated_bytes"], 2 * len(identical))

    def test_sidecars_and_hidden_companions_block_only_their_family(self):
        self.put("clip.png", self.png)
        self.put("clip.png.xmp", b"sidecar")
        self.put("fresh.png", image("green"))
        self.put("._fresh.png", b"hidden companion")
        self.put("album/clip.png", image("red"))
        rows = {x["path"]: x for x in self.named("type")["items"]}
        self.assertEqual(rows["clip.png"]["family"], rows["clip.png.xmp"]["family"])
        self.assertEqual(rows["clip.png.xmp"]["reason"], "companion")
        for name in ("clip.png", "fresh.png"):
            self.assertEqual(rows[name]["reason"], "linked")
            self.assertIsNone(rows[name]["proposed_path"])
        self.assertEqual(rows["album/clip.png"]["action"], "propose")

    def test_selecting_a_subfolder_preserves_sync_context(self):
        folder = self.put("OneDrive/Albums/Pictures/slide.png", self.png).parent
        for mode in ("source", "type", "month"):
            item = scan(folder).view(mode)["items"][0]
            self.assertEqual((item["action"], item["reason"]), ("hold", "sync"))


class SafetyTests(FolderCase):
    def test_explicit_child_cannot_bypass_an_excluded_parent(self):
        for parent in (".hidden", "credentials", "Secrets", "密钥"):
            child = self.put(f"{parent}/Inside/photo.png", self.png).parent
            with self.subTest(parent=parent), self.assertRaises(ScopeError):
                scan(child)

    def test_hidden_and_private_files_skipped_sensitivity_held(self):
        for name in (".hidden.png", ".env", "credentials/item.png", "secrets/item.txt",
                     "cert.pem", "secret.key", ".cache/picture.png"):
            self.put(name, b"excluded")
        self.put("passport.png", self.png)
        self.put("photo.png", self.png)
        page = self.named()
        self.assertEqual(page["summary"]["skipped"]["private_or_hidden"], 7)
        decisions = {r["path"]: r["action"] for r in page["items"]}
        self.assertEqual(decisions, {"passport.png": "hold", "photo.png": "propose"})
        self.assertEqual(page["summary"]["bytes_read"], 2 * len(self.png))

    def test_hardlinks_are_skipped(self):
        source = self.put("first.png", self.png)
        try:
            os.link(source, self.root / "second.png")
        except (OSError, NotImplementedError):
            self.skipTest("hard links unavailable")
        summary = scan(self.root).view()["summary"]
        self.assertEqual(summary["bytes_read"], 0)
        self.assertEqual(summary["skipped"]["link_or_special"], 2)

    def test_links_are_not_followed(self):
        other = self.scratch / "Elsewhere"
        other.mkdir()
        outside = other / "not-selected.png"
        outside.write_bytes(self.png)
        linked = self.root / "linked"
        try:
            linked.symlink_to(other, target_is_directory=True)
            (self.root / "pointer.png").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links unavailable")
        summary = scan(self.root).view()["summary"]
        self.assertEqual(summary["skipped"]["link_or_special"], 2)
        self.assertEqual(summary["bytes_read"], 0)
        with self.assertRaises(ScopeError):
            scan(linked)

    @unittest.skipUnless(os.name == "nt", "Windows directory junctions")
    def test_windows_junction_does_not_expand_scope(self):
        import _winapi
        other = self.scratch / "Other"
        other.mkdir()
        (other / "image.png").write_bytes(self.png)
        junction = self.root / "shortcut"
        try:
            _winapi.CreateJunction(str(other), str(junction))
        except (OSError, AttributeError):
            self.skipTest("Junction creation unavailable")
        summary = scan(self.root).view()["summary"]
        self.assertEqual(summary["skipped"]["link_or_special"], 1)
        self.assertEqual(summary["bytes_read"], 0)
        with self.assertRaises(ScopeError):
            scan(junction)

    def test_special_files_are_skipped_even_without_link_creation_rights(self):
        # Exercise both POSIX links and Windows file attributes on every OS.
        fake = {self.put("link.png", self.png): SimpleNamespace(st_mode=stat.S_IFLNK)}
        for name, flag in (("reparse", 0x400), ("offline", 0x1000), ("hidden", 2), ("recall", 0x400000)):
            path = self.put(name + ".png", self.png)
            fake[path] = SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=flag)
        original = Path.lstat

        def fake_metadata(path):
            return fake[path] if path in fake else original(path)

        with patch.object(Path, "lstat", fake_metadata):
            summary = scan(self.root).view()["summary"]
        self.assertEqual(summary["skipped"]["link_or_special"], len(fake))
        self.assertEqual(summary["bytes_read"], 0)

    def test_changes_between_inventory_and_open_fail_closed(self):
        first = self.put("growing.png", self.png)
        second = self.put("missing.png", self.png)
        inventory = core._inventory

        def mutate_fixture(*args):
            rows = inventory(*args)
            first.write_bytes(self.png + b"changed after listing")
            second.rename(self.scratch / "relocated.png")
            return rows

        with patch.object(core, "_inventory", side_effect=mutate_fixture):
            page = scan(self.root).view()
        self.assertEqual(page["summary"]["hold_reasons"], {"changed_or_unavailable": 2})
        self.assertEqual(page["summary"]["bytes_read"], 0)
        self.assertEqual(page["summary"]["duplicate_groups"], 0)

    def test_change_on_open_is_caught_by_handle_check(self):
        target = self.put("updated.png", self.png)
        real_open = os.open

        def change_at_open(path, flags, *args, **kwargs):
            if Path(path) == target:
                target.write_bytes(self.png + b"more bytes")
            return real_open(path, flags, *args, **kwargs)

        with patch.object(core.os, "open", side_effect=change_at_open):
            summary = scan(self.root, limits=Limits(workers=1)).view()["summary"]
        self.assertEqual(summary["hold_reasons"], {"changed_or_unavailable": 1})
        self.assertEqual(summary["bytes_read"], 0)

    def test_private_view_omits_paths_digests_and_contents(self):
        marker = "DistinctiveTitle"
        data = b"private example phrase"
        self.put(marker + ".txt", data)
        self.put("notes/" + marker + ".txt", data)
        result = scan(self.root).view()
        self.assertFalse(result["names_visible"])
        encoded = json.dumps(result)
        for text in (marker, self.root.name, str(self.root), data.decode(), hashlib.sha256(data).hexdigest()):
            self.assertNotIn(text, encoded)
        for row in result["items"]:
            self.assertFalse({"path", "proposed_path", "hash", "digest", "sha256"} & row.keys())
        visible = self.named()
        self.assertTrue(visible["names_visible"])
        self.assertEqual(visible["items"][1]["path"], "notes/" + marker + ".txt")
        self.assertNotIn(self.scratch.name, json.dumps(visible))

    def test_no_writes_or_rereads_and_evidence_does_not_change_plans(self):
        self.put("frame.png", self.png)
        self.put("album/other.png", self.png)
        record = (b"sample-1.0.dist-info/METADATA,sha256=" + b"A" * 43
                  + b",208\nsample-1.0.dist-info/RECORD,,\n")
        self.put("RECORD", record)

        def state():
            return {
                p.relative_to(self.root): (p.stat().st_ino, p.stat().st_mtime_ns,
                                           p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*")
            }

        before = state()
        reference = scan(self.root, limits=Limits(workers=1))
        opened = []
        real_open = os.open

        def track(path, flags, *args, **kwargs):
            if Path(path).is_relative_to(self.root):
                opened.append((Path(path).name, flags))
            return real_open(path, flags, *args, **kwargs)

        with patch.object(core.os, "open", side_effect=track):
            detailed = scan(self.root, limits=Limits(evidence=True, workers=3))
            for mode in ("source", "type", "month"):
                page = detailed.view(mode)
                self.assertEqual(page["summary"]["bytes_read"], 2 * len(self.png) + len(record))
                codes = [r.pop("signals", []) for r in page["items"]]
                self.assertIn(["python_record"], codes)
                self.assertEqual(page, reference.view(mode))
        self.assertEqual(Counter(name for name, _ in opened), Counter(("RECORD", "frame.png", "other.png")))
        writes = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
        self.assertFalse(any(flags & writes for _, flags in opened))
        self.assertEqual(state(), before)


class CliTests(FolderCase):
    def test_default_privacy_explicit_names_and_summary(self):
        self.put("片段.png", self.png)
        self.put("held.txt", b"other content")
        args = ["--root", str(self.root), "--mode", "type", "--show", "propose"]
        result, text, errors = cli(*args, "--evidence", "--workers", "1")
        self.assertEqual((result, errors), (0, ""))
        page = json.loads(text)
        self.assertTrue(page["read_only"])
        self.assertEqual(page["matched"], 1)
        self.assertNotIn("path", page["items"][0])
        result, text, errors = cli(*args, "--include-names")
        self.assertEqual((result, errors), (0, ""))
        self.assertEqual(json.loads(text)["items"][0]["path"], "片段.png")
        result, text, errors = cli(*args, "--limit", "0")
        self.assertEqual((result, errors), (0, ""))
        self.assertEqual(json.loads(text)["items"], [])

    def test_invalid_page_and_missing_folder_do_not_leak_paths(self):
        for args in (["--root", str(self.root), "--limit", "101"],
                     ["--root", str(self.root / "missingfolder")],
                     ["--root", str(self.root), "--workers", "0"]):
            result, text, errors = cli(*args)
            self.assertEqual((result, text), (2, ""))
            self.assertTrue(errors)
            self.assertNotIn(str(self.root), errors)
            self.assertNotIn("missingfolder", errors)
            self.assertNotIn("Traceback", errors)


if __name__ == "__main__":
    unittest.main()
