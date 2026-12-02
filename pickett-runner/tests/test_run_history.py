import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unicodedata
import unittest
from unittest.mock import patch


TEST_DIR = Path(__file__).resolve().parent
SOURCE = TEST_DIR.parent / "pickett_runner.py"
SPEC = importlib.util.spec_from_file_location("pickett_runner", SOURCE)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


class RunHistoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="pickett-history-", dir=TEST_DIR)
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name)
        runner._read_run_meta.cache_clear()
        self.addCleanup(runner._read_run_meta.cache_clear)

    def metadata(self, **changes):
        return {
            "mode": "fit_only",
            "status": "done",
            "time": "2026-01-01T12:00:00",
            "sources": {"lin": "lines.lin"},
            "residuals": [["1", "1 0", "100.0", "100.0", "0.0", "0.01"]],
            **changes,
        }

    def write_run(self, lang, folder, meta, meta_lang=None):
        run_dir = self.project / runner.LAYOUTS[lang]["root"] / folder
        run_dir.mkdir(parents=True, exist_ok=True)
        path = run_dir / runner.LAYOUTS[meta_lang or lang]["meta"]
        path.write_text(json.dumps(meta), encoding="utf-8-sig")
        return path

    def test_cache_reuses_parsed_metadata_and_returns_independent_copies(self):
        meta = self.metadata(extra={"notes": [["original"]]})
        file = self.write_run("en", "001_test", meta)
        with patch.object(runner.json, "loads", wraps=json.loads) as load:
            folder, first = runner.runs(self.project)[0]
            self.assertEqual(folder, file.parent)
            first["status"] = "failed"
            first["sources"]["lin"] = "edited.lin"
            first["residuals"][0][1] = "edited"
            first["extra"]["notes"][0][0] = "edited"
            self.assertEqual(runner.runs(self.project), [(folder, meta)])
            load.assert_called_once()

    def test_nested_legacy_values_also_return_independent_copies(self):
        meta = self.metadata(residuals=[["1", {"legacy": []}]])
        file = self.write_run("en", "001_legacy", meta)
        runner.runs(self.project)[0][1]["residuals"][0][1]["legacy"].append("edited")
        self.assertEqual(runner.runs(self.project), [(file.parent, meta)])

    def test_updates_and_deleted_metadata_are_visible(self):
        file = self.write_run("en", "001_test", self.metadata(status="running"))
        self.assertEqual(runner.runs(self.project)[0][1]["status"], "running")
        complete = self.metadata(status="done")
        self.write_run("en", "001_test", complete)
        self.assertEqual(runner.runs(self.project), [(file.parent, complete)])
        file.unlink()
        self.assertEqual(runner.runs(self.project), [])

    def test_atomic_replacement_with_same_size_and_mtime_is_visible(self):
        file = self.write_run("en", "001_test", self.metadata(note="old"))
        self.assertEqual(runner.runs(self.project)[0][1]["note"], "old")
        before = file.stat()
        replacement = file.with_name("replacement.json")
        replacement.write_text(json.dumps(self.metadata(note="new")), encoding="utf-8-sig")
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        os.replace(replacement, file)
        after = file.stat()
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        self.assertEqual(runner.runs(self.project)[0][1]["note"], "new")

    def test_layout_precedence_and_fallback(self):
        preferred = self.metadata(note="preferred")
        chosen = self.write_run("zh", "001_test", preferred)
        self.write_run("zh", "001_test", self.metadata(note="secondary"), meta_lang="en")
        self.write_run("en", "002_legacy", {"invalid": True})
        legacy = self.metadata(mode="只拟合", status="完成", time="2026-01-02T12:00:00")
        fallback = self.write_run("en", "002_legacy", legacy, meta_lang="zh")
        self.write_run("en", "unrelated", self.metadata())
        self.assertEqual(
            runner.runs(self.project),
            [(fallback.parent, legacy), (chosen.parent, preferred)],
        )
        chosen.write_bytes(b"{")
        self.assertEqual(runner.runs(self.project)[1][1]["note"], "secondary")

    def test_legacy_published_catalog_can_be_matched(self):
        data = b"catalog\n"
        meta = self.metadata(mode="拟合并更新预测谱", status="完成", published=True)
        run_dir = self.write_run("zh", "001_legacy", meta).parent
        prediction = run_dir / runner.LAYOUTS["zh"]["predict"]
        prediction.mkdir()
        (prediction / "model.cat").write_bytes(data)
        (self.project / "current.cat").write_bytes(data)
        items = runner.runs(self.project)
        self.assertEqual(runner.current_published_run(self.project, items), (run_dir, meta))

    def test_ascii_and_mixed_character_width(self):
        for text in ("", "".join(map(chr, range(128))), "1 0 -2", "1 分量 Ａ μ"):
            with self.subTest(text=text):
                expected = sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)
                self.assertEqual(runner.display_width(text), expected)


if __name__ == "__main__":
    unittest.main()
