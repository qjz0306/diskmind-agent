"""Synthetic paths only. No fixtures or disk I/O are needed for policy tests."""

import unittest

from diskmind_agent.policy import category, family_key, folder_flags, inspect_policy


def inspect(path, kind="pdf", confidence="verified", flags=frozenset()):
    return inspect_policy(path, kind, confidence, flags)


class EligibilityTests(unittest.TestCase):
    def test_managed_and_private_contexts(self):
        for folder in ["TimeMachine", "Backups.backupdb", "FileHistory", "WindowsImageBackup",
                       "Photos.lrdata", "Albums.fcpbundle", "OneDrive - work", "Google Drive"]:
            self.assertTrue(inspect(folder + "/slide.pdf")[1])
        for marker in ["package-lock.json", "Pipfile", "yarn.lock", "poetry.lock", "go.sum"]:
            self.assertIn("project", folder_flags("desk", {marker}))
        for item in ["体检单.pdf", "PaySlip-01.pdf", "门诊记录.pdf", "medical.pdf"]:
            self.assertEqual(inspect(item)[0], "sensitive")

    def test_supported_kinds_and_aliases(self):
        for group, formats in {
            "images": "jpg jpeg png webp gif bmp tif tiff",
            "documents": "docx xlsx pptx pdf",
            "audio": "wav",
            "video": "mp4 mov",
        }.items():
            for kind in formats.split():
                with self.subTest(kind=kind):
                    self.assertEqual(category(kind), group)
                    self.assertEqual(inspect("Summer/海边 01." + kind.upper(), kind), ("personal", ""))
        for left, right in (("jpg", "jpeg"), ("tiff", "tif")):
            self.assertEqual(inspect("shot." + left, right), ("personal", ""))
            self.assertEqual(inspect("shot." + right, left), ("personal", ""))

    def test_non_verified_or_misleading_types(self):
        for confidence in ("probable", "unknown", "conflict", "unrecognized"):
            with self.subTest(confidence=confidence):
                self.assertTrue(inspect("Notes.pdf", confidence=confidence)[1])
        self.assertEqual(inspect("Notes.pdf", confidence="conflict")[1], "conflict")
        for name in ("Notes.txt", "Notes", "pdf", "Notes.ｐｄｆ", "Notes.jpg.pdf"):
            with self.subTest(name=name):
                self.assertEqual(inspect(name)[1], "conflict")
        for ext in ("", "unknown", "zip", "exe", "py", "svg", "heic", "mp3", "doc", "docm", "xlsm", "pptm"):
            with self.subTest(ext=ext):
                self.assertEqual(category(ext), "other")
                self.assertTrue(inspect("notes." + ext, ext)[1])

    def test_unsafe_or_ambiguous_path(self):
        for name in (
            "", "/folder/a.pdf", "folder//a.pdf", "../a.pdf", "folder/./a.pdf",
            "folder/．．/a.pdf", "folder./a.pdf", "folder /a.pdf", "a.pdf ",
            "folder\\a.pdf", "x:a.pdf", "a.pdf:stream.pdf", "a\u202e.pdf",
            "a\x00.pdf", "a\nb.pdf", "cOn.pdf", "AUX/doc.pdf", "lpt1.pdf", "a?.pdf",
        ):
            with self.subTest(name=name):
                self.assertEqual(inspect(name)[1], "invalid_path")

    def test_risky_names_protect_even_verified_content(self):
        for name in (
            ".hidden/notes.pdf", ".hidden.pdf", "draft.docm.pdf", "setup.exe.pdf",
            "note.pdf.bak", "notes.tmp.pdf", "~$budget.pdf", ".~lock.notes.pdf#",
            "draft.srt.pdf", "draft.pdf~", "raw.xmp.pdf", "report.backup.pdf",
        ):
            with self.subTest(name=name):
                self.assertTrue(inspect(name)[1])

    def test_sensitive_material(self):
        for name in (
            "Passport-2021.pdf", "bank_statement.pdf", "合同备忘.pdf", "notes.key.pdf",
            "Private/Notes.pdf", "证件/假期/封面.pdf", "WALLET/notes.pdf",
        ):
            with self.subTest(name=name):
                self.assertEqual(inspect(name), ("sensitive", "sensitive"))
        # A substring of an ordinary word is not a separate sensitive token.
        self.assertEqual(inspect("Monkeys/play.pdf"), ("personal", ""))


class FolderTests(unittest.TestCase):
    def test_inherited_flags_are_vetoes(self):
        for flag in (
            "project", "software", "sync", "library", "game", "backup", "incomplete", "cache",
        ):
            with self.subTest(flag=flag):
                self.assertEqual(inspect("plans/week/handout.pdf", flags=frozenset({flag}))[1], flag)
        self.assertTrue(inspect("m.pdf", flags=frozenset({"unfamiliar"}))[1])
        self.assertEqual(inspect("m.pdf", flags=frozenset({"game", "incomplete"}))[1], "incomplete")

    def test_context_from_short_name_or_direct_markers(self):
        for name, members, flag in (
            ("source", {"README", ".GIT"}, "project"),
            ("pack", {"pyproject.toml"}, "project"),
            ("course", {"Example.sln"}, "project"),
            ("client", {"lib", "open.exe"}, "software"),
            ("release", {"runtime.dll", "open.exe"}, "software"),
            ("storage", {"pyvenv.cfg"}, "software"),
            ("shared", {".sync"}, "sync"),
            ("Box", {".stfolder"}, "sync"),
            ("episode", {"slot1.SAV"}, "game"),
            ("versions", {"backup.manifest"}, "backup"),
            ("collections", {"family.lrcat"}, "library"),
            ("Old.PHOTOSLIBRARY", {"x.jpg"}, "library"),
            ("自动备份", {"origin.png"}, "backup"),
            ("cache", set(), "cache"),
            ("Cloud Sync", set(), "sync"),
        ):
            with self.subTest(name=name, members=members):
                before = set(members)
                result = folder_flags(name, members)
                self.assertIsInstance(result, frozenset)
                self.assertIn(flag, result)
                self.assertEqual(members, before)
                self.assertTrue(inspect("sub/notes.pdf", flags=result)[1])

    def test_protected_subtree_does_not_own_a_neighbor(self):
        top = folder_flags("Desktop", {"Loose.pdf", "tools.exe", "Album.photoslibrary", "Source", "Sync"})
        self.assertFalse(top)
        self.assertEqual(inspect("Loose.pdf", flags=top), ("personal", ""))
        self.assertTrue(inspect("Album.photoslibrary/Originals/Loose.pdf", flags=top)[1])
        nested = top | folder_flags("Source", {"Package.json", "Artwork"})
        self.assertEqual(inspect("Source/Artwork/icon.png", "png", flags=nested)[0], "project")

    def test_ancestors_in_relative_name(self):
        for name, reason in (
            ("old backups/2021/notes.pdf", "backup"),
            ("缓存/2021/notes.pdf", "cache"),
            ("game/Saves/slot-1/notes.pdf", "game"),
            ("sync/Cloud/Photos/notes.pdf", "sync"),
            ("Library/Originals/notes.pdf", "library"),
            ("Sources/Project/notes.pdf", "project"),
            ("Documents/Tool.app/Contents/notes.pdf", "software"),
            ("bin/icons/notes.pdf", "software"),
        ):
            with self.subTest(name=name):
                self.assertEqual(inspect(name)[1], reason)


class FamilyTests(unittest.TestCase):
    def test_sidecars_subtitles_and_locks(self):
        for primary, members in (
            ("photos/Rose.jpg", ["photos/rose.jpg.xmp", "PHOTOS/Rose.AAE", "Photos/rose.mov",
                                 "photos/rose.jpg.json", "photos/rose.jpg.newmeta", "photos/._Rose.jpg"]),
            ("video/Clip.mp4", ["video/clip.en-US.srt", "video/Clip.zh-Hans.forced.vtt",
                                "video/clip.srt", "video/clip.mp4.srt", "video/Clip.nfo"]),
            ("trailer.cut.mp4", ["trailer.cut.eng.srt", "trailer.cut.srt"]),
            ("Draft.v2.docx", ["~$Draft.v2.docx", ".~lock.Draft.v2.docx#", "Draft.v2.docx.tmp",
                               "Draft.v2.docx.bak", "Draft.v2.docx.lock", "Draft.v2.docx~"]),
            ("Café.pdf", ["CAFE\u0301.pdf", "café.pdf.sha256"]),
        ):
            for name in members:
                with self.subTest(name=name):
                    self.assertEqual(family_key(primary), family_key(name))

    def test_folder_and_version_distinguish_families(self):
        for other in ("x/plan.v1.pdf", "plan.v1.pdf", "w/plan.v2.pdf", "w/plan.pdf"):
            self.assertNotEqual(family_key("w/plan.v1.pdf"), family_key(other))
        self.assertEqual(family_key("nested/Photo.jpg"), "nested/photo")


if __name__ == "__main__":
    unittest.main()
