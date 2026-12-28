import inspect
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from common.log_files import LOG_SOURCES, LogSnapshot, log_path, read_log


class TestLogSources(unittest.TestCase):
    def test_server_and_client_use_separate_files(self):
        """需求基线：服务日志与客户端日志必须落在两个文件里。"""
        self.assertEqual(LOG_SOURCES["server"][1], "server.log")
        self.assertEqual(LOG_SOURCES["client"][1], "client.log")
        self.assertNotEqual(LOG_SOURCES["server"][1], LOG_SOURCES["client"][1])

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            log_path(".", "nope")


class TestReadLog(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        (self.base / "log").mkdir()

    def tearDown(self):
        self._temp.cleanup()

    def _write(self, source, text):
        path = log_path(self.base, source)
        path.write_text(text, encoding="utf-8")
        return path

    def test_reads_both_sources_independently(self):
        self._write("server", "2026-11-20 [INFO] 服务启动\n")
        self._write("client", "2026-11-20 [INFO] 客户端启动\n")

        server = read_log("server", self.base)
        client = read_log("client", self.base)

        self.assertTrue(server.ok)
        self.assertTrue(client.ok)
        self.assertIn("服务启动", server.text)
        self.assertNotIn("客户端启动", server.text)
        self.assertIn("客户端启动", client.text)
        self.assertEqual(server.line_count, 1)

    def test_missing_file_is_reported_without_raising(self):
        snapshot = read_log("server", self.base)

        self.assertFalse(snapshot.ok)
        self.assertEqual(snapshot.text, "")
        self.assertIn("尚未生成", snapshot.error)
        self.assertTrue(snapshot.error.endswith("server.log"))

    def test_empty_file_is_not_an_error(self):
        self._write("client", "")
        snapshot = read_log("client", self.base)

        self.assertTrue(snapshot.ok)
        self.assertEqual(snapshot.text, "")
        self.assertEqual(snapshot.file_size, 0)

    def test_large_file_keeps_only_tail_and_starts_on_a_whole_line(self):
        """截断必须丢半行，否则界面第一行是残句容易误导。"""
        lines = [f"line-{index:04d}" for index in range(5000)]
        self._write("server", "\n".join(lines) + "\n")

        snapshot = read_log("server", self.base, max_bytes=1000)

        self.assertTrue(snapshot.truncated)
        first_line = snapshot.text.splitlines()[0]
        self.assertRegex(first_line, r"^line-\d{4}$")
        self.assertEqual(snapshot.text.splitlines()[-1], "line-4999")
        self.assertEqual(snapshot.line_count, 5000 - lines.index(first_line))

    def test_line_limit_keeps_the_newest_lines(self):
        lines = [f"line-{index:02d}" for index in range(50)]
        self._write("gui", "\n".join(lines) + "\n")

        snapshot = read_log("gui", self.base, max_lines=10)

        self.assertTrue(snapshot.truncated)
        self.assertEqual(snapshot.line_count, 10)
        self.assertEqual(snapshot.text.splitlines()[0], "line-40")
        self.assertEqual(snapshot.text.splitlines()[-1], "line-49")

    def test_invalid_utf8_bytes_do_not_break_the_viewer(self):
        log_path(self.base, "client").write_bytes(b"ok\n\xff\xfe broken\n")
        snapshot = read_log("client", self.base)

        self.assertTrue(snapshot.ok)
        self.assertIn("broken", snapshot.text)

    def test_ansi_escape_sequences_are_stripped(self):
        self._write("server", "\x1b[31m红色错误\x1b[0m\n")
        snapshot = read_log("server", self.base)

        self.assertNotIn("\x1b", snapshot.text)
        self.assertIn("红色错误", snapshot.text)

    def test_chinese_content_survives(self):
        self._write("server", "2026-11-20 13:00:00 [INFO] 剪贴板同步完成\n")
        snapshot = read_log("server", self.base)

        self.assertIn("剪贴板同步完成", snapshot.text)


if __name__ == "__main__":
    unittest.main()
