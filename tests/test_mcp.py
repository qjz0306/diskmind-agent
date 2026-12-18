"""Exercise the public MCP entry point over real stdio using disposable files."""

from __future__ import annotations

import importlib.util
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
import wave

HAS_MCP = importlib.util.find_spec("mcp") is not None
if HAS_MCP:
    from mcp import Client, StdioServerParameters


def _tone(sample: int) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as stream:
        stream.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes([sample]) * 128)
    return out.getvalue()


@unittest.skipUnless(HAS_MCP, "Install the optional [mcp] extra")
class StdioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "selected canary"
        self.outside = base / "unselected canary"
        self.outside.mkdir()
        (self.outside / "outside-canary.txt").write_bytes(b"outside-canary")
        shared = _tone(56)
        self.files = {
            "canary-first.wav": shared,
            "canary-second.wav": shared,
            "canary-subfolder/canary-third.wav": _tone(91),
            "canary-note.txt": b"canary-body",
            "canary-blank.bin": b"",
        }
        for name, data in self.files.items():
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

    def client(self, *options):
        # Keep the active virtual environment's launcher, including on systems
        # where resolving its symlink would select the base interpreter.
        src = Path(__file__).resolve().parents[1] / "src"
        env = {k: os.environ[k] for k in ("TEMP", "TMP", "TMPDIR") if k in os.environ}
        env.update(PYTHONPATH=str(src), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        params = StdioServerParameters(
            command=sys.executable,
            args=["-B", "-m", "diskmind_agent", "serve", "--root", str(self.root), *options],
            env=env,
        )
        return Client(params, read_timeout_seconds=20)

    def masked(self, result):
        self.assertFalse(result.is_error)
        # Check both structured output and the text copy a model can receive.
        self.assertNotIn("canary", result.model_dump_json().lower())
        body = result.structured_content
        self.assertIsInstance(body, dict)
        self.assertIs(body["read_only"], True)
        if "error" not in body:
            self.assertIs(body["names_visible"], False)
            for row in body["items"]:
                self.assertNotIn("path", row)
                self.assertNotIn("proposed_path", row)
        return body

    async def test_annotations_and_operator_fixed_scope(self):
        async with self.client() as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            self.assertEqual(set(tools), {"scan_folder", "preview_files"})
            for tool in tools.values():
                self.assertIs(tool.annotations.read_only_hint, True)
                self.assertIs(tool.annotations.destructive_hint, False)
                self.assertIs(tool.annotations.open_world_hint, False)
                self.assertEqual(tool.output_schema["type"], "object")
            self.assertEqual(tools["scan_folder"].input_schema["properties"], {})
            preview = tools["preview_files"].input_schema
            self.assertEqual(set(preview["properties"]), {"snapshot", "mode", "show", "offset", "limit"})
            self.assertEqual(preview["required"], ["snapshot"])

            # SDK versions may reject or ignore extra arguments. Neither
            # outcome may grant a different scope or reveal any paths.
            overrides = {"root": str(self.outside), "include_names": True}
            attempt = await client.call_tool("scan_folder", overrides)
            if not attempt.is_error:
                self.assertEqual(self.masked(attempt)["summary"]["files"], len(self.files))
            scan = self.masked(await client.call_tool("scan_folder", {}))
            self.assertEqual(scan["summary"]["files"], len(self.files))
            args = {"snapshot": scan["snapshot"], "show": "all"}
            attempt = await client.call_tool("preview_files", {**args, **overrides})
            if not attempt.is_error:
                self.assertEqual(len(self.masked(attempt)["items"]), len(self.files))
            page = self.masked(await client.call_tool("preview_files", args))
            self.assertEqual(page["matched"], len(self.files))

        observed = {p.relative_to(self.root).as_posix(): p.read_bytes()
                    for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(observed, self.files)

    async def test_private_pages_filters_and_bounds(self):
        async with self.client() as client:
            scan = self.masked(await client.call_tool("scan_folder", {}))
            self.assertEqual(scan["items"], [])
            self.assertEqual(scan["summary"]["actions"], {"same": 1, "propose": 2, "hold": 2})
            self.assertEqual(scan["summary"]["duplicate_pairs"], 1)

            async def page(**kw):
                args = {"snapshot": scan["snapshot"], **kw}
                return self.masked(await client.call_tool("preview_files", args))

            result = await page()
            self.assertEqual(result["matched"], 2)
            self.assertEqual({x["action"] for x in result["items"]}, {"propose"})
            combined = []
            for offset, following in ((0, 2), (2, 4), (4, None)):
                result = await page(show="all", offset=offset, limit=2)
                self.assertEqual(result["snapshot"], scan["snapshot"])
                self.assertEqual(result["matched"], len(self.files))
                self.assertEqual(result["next_offset"], following)
                combined.extend(result["items"])
            self.assertEqual(len({row["id"] for row in combined}), len(self.files))
            self.assertEqual(combined, (await page(show="all", limit=100))["items"])
            pair = await page(show="duplicates")
            self.assertEqual(len(pair["items"]), 2)
            groups = {row["duplicate_group"] for row in pair["items"]}
            self.assertEqual(len(groups), 1)
            self.assertNotIn(None, groups)
            for bad in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
                self.assertEqual((await page(**bad))["error"], "invalid_page")

    async def test_rescan_invalidates_previous_snapshot(self):
        async with self.client() as client:
            async def preview(ticket):
                return self.masked(await client.call_tool(
                    "preview_files", {"snapshot": ticket, "show": "all"}
                ))

            self.assertEqual((await preview("unissued"))["error"], "scan_required")
            first = self.masked(await client.call_tool("scan_folder", {}))
            (self.root / "canary-new.txt").write_bytes(b"new-canary-body")
            self.assertEqual((await preview(first["snapshot"]))["matched"], len(self.files))
            second = self.masked(await client.call_tool("scan_folder", {}))
            self.assertNotEqual(second["snapshot"], first["snapshot"])
            self.assertEqual((await preview(first["snapshot"]))["error"], "scan_required")
            self.assertEqual((await preview(second["snapshot"]))["matched"], len(self.files) + 1)

    async def test_operator_opt_in_discloses_relative_names_only(self):
        async with self.client("--include-names") as client:
            scan = await client.call_tool("scan_folder", {})
            result = await client.call_tool(
                "preview_files", {"snapshot": scan.structured_content["snapshot"], "show": "all"}
            )
            self.assertFalse(result.is_error)
            self.assertIs(result.structured_content["names_visible"], True)
            self.assertNotIn("selected canary", result.model_dump_json())
            self.assertNotIn("canary-body", result.model_dump_json())
            rows = result.structured_content["items"]
            self.assertEqual({row["path"] for row in rows}, set(self.files))
            for row in rows:
                if row["proposed_path"]:
                    self.assertFalse(Path(row["proposed_path"]).is_absolute())
                    self.assertNotIn("..", Path(row["proposed_path"]).parts)


if __name__ == "__main__":
    unittest.main()
