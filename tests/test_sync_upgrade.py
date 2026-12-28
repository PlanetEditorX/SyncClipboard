import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests

from client import file_server as file_server_mod
from client.file_server import FileServer
from client.main_menu import PendingOutbox, SyncClient
from common.transfer_integrity import parse_content_range, write_resumable
from server.api import flask_app
from server.core import sync_history
from server.core.text_tracker import TextTracker


class TestSyncHistoryStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.history_file = Path(self.tmp.name) / "sync_history.json"
        patcher = patch.object(sync_history, "HISTORY_FILE", self.history_file)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_sensitive_codes_and_passwords_are_not_recorded(self):
        for text in (
            "123456",
            "验证码：8291（5 分钟内有效）",
            "password: hunter2",
            "密码=abc",
            "卡号 4532 0151 1283 0366",
            "4532015112830366",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA",
            "AKIAIOSFODNN7EXAMPLE",
            "ghp_abcdefghijklmnopqrstuvwxyz1234567890",
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMe",
        ):
            self.assertTrue(sync_history.is_sensitive_text(text), text)
        for text in (
            "普通的一段文字",
            "手机号 13800138000",
            "会议 15:30 开始",
            "订单号 1234567890123456",
            "一段普通说明 2026-12-28",
        ):
            self.assertFalse(sync_history.is_sensitive_text(text), text)
        self.assertFalse(sync_history.record({"id": "t1", "type": "text", "content": "123456", "source": "phone"}))
        self.assertEqual(sync_history.count(), 0)

    def test_history_file_is_owner_only(self):
        self.assertTrue(sync_history.record({"id": "p1", "type": "text", "content": "hello", "source": "PC"}))
        if os.name != "nt":
            self.assertEqual(os.stat(self.history_file).st_mode & 0o777, 0o600)
        else:
            import win32security

            descriptor = win32security.GetFileSecurity(
                str(self.history_file), win32security.DACL_SECURITY_INFORMATION
            )
            dacl = descriptor.GetSecurityDescriptorDacl()
            self.assertEqual(dacl.GetAceCount(), 1)

    def test_record_query_dedupe_and_cap(self):
        self.assertTrue(sync_history.record({"id": "t1", "type": "text", "content": "hello 世界", "source": "PC"}))
        self.assertFalse(sync_history.record({"id": "t1", "type": "text", "content": "hello 世界", "source": "PC"}))
        sync_history.record_shared_files(
            [{"file_id": "f1", "name": "report.pdf", "size": 2048, "kind": "file"}],
            "PC",
            timestamp="2026-12-01T10:00:00",
        )
        result = sync_history.query(search="hello")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["content"], "hello 世界")
        files = sync_history.query(kind="file")
        self.assertEqual(files["total"], 1)
        self.assertEqual(files["items"][0]["name"], "report.pdf")

        for index in range(sync_history.MAX_RECORDS + 20):
            sync_history.record({"id": f"x{index}", "type": "text", "content": f"item-{index}", "source": "PC"})
        self.assertLessEqual(sync_history.count(), sync_history.MAX_RECORDS)
        sync_history.clear()
        self.assertEqual(sync_history.count(), 0)


class TestServerHistoryAndDiagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = patch.object(sync_history, "HISTORY_FILE", self.root / "history.json")
        patcher.start()
        self.addCleanup(patcher.stop)
        from server.core import text_tracker as text_tracker_mod

        patcher = patch.object(
            text_tracker_mod, "TEXT_LATEST_FILE", self.root / "text_latest.json"
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(flask_app, "tracker", TextTracker())
        patcher.start()
        self.addCleanup(patcher.stop)
        latest_file = MagicMock()
        latest_file.get_all_files.return_value = []
        for name, value in (
            ("KEY", "secret"),
            ("LOCAL_NAME", "Server"),
            ("SAVE_PATH", str(self.root)),
            ("PORT", 8000),
            ("clients", []),
            ("latest_file", latest_file),
        ):
            patcher = patch.object(flask_app, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = flask_app.app.test_client()
        self.client.testing = True

    def test_text_sync_records_history_and_history_routes_serve_it(self):
        with patch.object(flask_app, "copy_text_to_clipboard"), \
             patch.object(flask_app, "notify_clients"):
            resp = self.client.post(
                "/text_sync",
                headers={"key": "secret"},
                json={"content": "第一条同步", "source": "PC-1"},
            )
        self.assertEqual(resp.status_code, 200)

        resp = self.client.get("/history", headers={"key": "secret"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["total"], 1)
        self.assertEqual(payload["items"][0]["content"], "第一条同步")

        resp = self.client.get("/history", headers={"key": "secret"}, query_string={"q": "不存在"})
        self.assertEqual(resp.get_json()["total"], 0)
        resp = self.client.get("/history", headers={"key": "wrong"})
        self.assertEqual(resp.status_code, 403)

        resp = self.client.post("/history/clear", headers={"key": "secret"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(sync_history.count(), 0)

    def test_pair_claim_exchanges_one_time_token_for_key(self):
        from common.pair_token import create_pair_token, parse_pair_token

        expired = create_pair_token("secret", ttl=60, now=1000)
        self.assertIsNotNone(parse_pair_token("secret", expired, now=1000))
        self.assertIsNone(parse_pair_token("secret", expired, now=1061))
        self.assertIsNone(parse_pair_token("secret", expired + "x", now=1000))
        self.assertIsNone(parse_pair_token("wrong", expired, now=1000))

        token = create_pair_token("secret")
        resp = self.client.post("/pair/claim", json={"token": token})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()["key"], "secret")
        replay = self.client.post("/pair/claim", json={"token": token})
        self.assertEqual(replay.status_code, 403)
        invalid = self.client.post("/pair/claim", json={"token": "bad-token"})
        self.assertEqual(invalid.status_code, 403)

    def test_file_sync_records_file_history(self):
        with patch.object(flask_app, "notify_clients"), \
             patch.object(flask_app, "touch_client"), \
             patch.object(flask_app, "load_clients_ip"):
            resp = self.client.post(
                "/file_sync",
                headers={"key": "secret"},
                json={
                    "source": "PC-1",
                    "port": 8899,
                    "file_list": [
                        {"file_id": "f1", "path": "D:/a.txt", "name": "a.txt", "size": 1, "kind": "file"}
                    ],
                },
            )
        self.assertEqual(resp.status_code, 200)
        items = sync_history.query(kind="file")["items"]
        self.assertEqual(items[0]["name"], "a.txt")

    def test_upload_route_error_includes_resume_offset(self):
        first = self.client.put(
            "/upload_file?filename=resume.bin",
            headers={"key": "secret", "Content-Range": "bytes 0-3/8"},
            data=b"abcd",
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.get_json()["next_offset"], 4)
        bad = self.client.put(
            "/upload_file?filename=resume.bin",
            headers={"key": "secret", "Content-Range": "bytes 5-7/8"},
            data=b"fgh",
        )
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.get_json()["next_offset"], 4)

    def test_latest_supports_etag_304(self):
        with patch.object(flask_app, "notify_clients"), \
             patch.object(flask_app, "copy_text_to_clipboard"):
            self.client.post(
                "/text_sync",
                headers={"key": "secret"},
                json={"content": "etag test", "source": "PC-1"},
            )
        first = self.client.get("/latest", headers={"key": "secret"}, query_string={"source": "PC-2"})
        self.assertEqual(first.status_code, 200)
        etag = first.headers.get("ETag")
        self.assertTrue(etag)
        second = self.client.get(
            "/latest",
            headers={"key": "secret", "If-None-Match": etag},
            query_string={"source": "PC-2"},
        )
        self.assertEqual(second.status_code, 304)

    def test_diagnostics_returns_checks_and_server_info(self):
        resp = self.client.get("/diagnostics", headers={"key": "secret"})
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["status"], "ok")
        self.assertIn("server", payload)
        self.assertTrue(any(c["id"] == "key" and c["ok"] for c in payload["checks"]))
        self.assertEqual(
            self.client.get("/diagnostics", headers={"key": "wrong"}).status_code, 403
        )


class TestPendingOutbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.outbox_file = Path(self.tmp.name) / "client_outbox.json"

    def test_enqueue_dedupes_and_removes(self):
        outbox = PendingOutbox(path=self.outbox_file)
        self.assertTrue(outbox.enqueue("a"))
        self.assertTrue(outbox.enqueue("b"))
        self.assertTrue(outbox.enqueue("a"))
        self.assertEqual([item["content"] for item in outbox.all()], ["b", "a"])
        self.assertTrue(outbox.remove("b"))
        self.assertEqual(outbox.count(), 1)

    def test_failed_push_is_queued_then_flushed_when_server_returns(self):
        client = SyncClient(
            {"server_host": "127.0.0.1", "server_port": 8000, "key": "k", "local_name": "pc"},
            None,
        )
        client.outbox = PendingOutbox(path=self.outbox_file)
        with patch.object(client.tracker, "get_global_latest", return_value=None):
            with patch("client.main_menu.requests.post", side_effect=requests.ConnectionError("down")):
                client.push_text("离线文本")
            self.assertEqual(client.outbox.count(), 1)
            ok_response = MagicMock(status_code=200, text="")
            with patch("client.main_menu.requests.post", return_value=ok_response) as post:
                client._flush_outbox()
            self.assertEqual(client.outbox.count(), 0)
            self.assertEqual(post.call_args[1]["json"]["content"], "离线文本")


class TestTransferIntegrity(unittest.TestCase):
    def test_parse_content_range(self):
        self.assertEqual(parse_content_range("bytes 0-9/20"), (0, 9, 20))
        self.assertEqual(parse_content_range("bytes 10-19/*"), (10, 19, None))
        self.assertIsNone(parse_content_range("bytes 9-0/20"))
        self.assertIsNone(parse_content_range("garbage"))

    def test_full_upload_returns_sha256_and_rejects_mismatch(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "file.bin"
        data = b"hello world"
        expected = hashlib.sha256(data).hexdigest()
        result = write_resumable(target, data, None, expected)
        self.assertTrue(result["ok"])
        self.assertEqual(result["sha256"], expected)
        self.assertEqual(target.read_bytes(), data)

        bad = write_resumable(Path(tmp.name) / "bad.bin", data, None, "0" * 64)
        self.assertFalse(bad["ok"])
        self.assertFalse((Path(tmp.name) / "bad.bin").exists())

    def test_resumable_chunks_assemble_and_check_hash(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        target = Path(tmp.name) / "big.bin"
        data = b"0123456789" * 3
        expected = hashlib.sha256(data).hexdigest()

        first = write_resumable(target, data[:10], parse_content_range("bytes 0-9/30"), expected)
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["next_offset"], 10)
        self.assertTrue(target.with_name(target.name + ".part").exists())

        mismatch = write_resumable(target, data[15:30], parse_content_range("bytes 15-29/30"), expected)
        self.assertFalse(mismatch["ok"])

        second = write_resumable(target, data[10:], parse_content_range("bytes 10-29/30"), expected)
        self.assertEqual(second["status"], "complete")
        self.assertEqual(second["sha256"], expected)
        self.assertEqual(target.read_bytes(), data)
        self.assertFalse(target.with_name(target.name + ".part").exists())


class TestFileServerUploadResume(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = FileServer(
            port=0, local_name="PC", key="secret", save_path=self.tmp.name
        )
        self.client = self.server.app.test_client()
        self.client.testing = True

    def test_chunked_upload_returns_202_then_200_with_digest(self):
        data = b"abcdefghij" * 2
        digest = hashlib.sha256(data).hexdigest()
        first = self.client.put(
            "/upload_file?filename=chunk.bin",
            headers={
                "key": "secret",
                "Content-Range": "bytes 0-9/20",
                "X-Content-SHA256": digest,
                "source": "phone",
            },
            data=data[:10],
        )
        self.assertEqual(first.status_code, 202)
        self.assertEqual(first.get_json()["next_offset"], 10)

        mismatch = self.client.put(
            "/upload_file?filename=chunk.bin",
            headers={
                "key": "secret",
                "Content-Range": "bytes 15-19/20",
                "source": "phone",
            },
            data=data[15:],
        )
        self.assertEqual(mismatch.status_code, 400)
        payload = mismatch.get_json()
        self.assertEqual(payload["next_offset"], 10)
        self.assertEqual(payload["received"], 10)
        self.assertEqual(payload["total"], 20)

        second = self.client.put(
            "/upload_file?filename=chunk.bin",
            headers={
                "key": "secret",
                "Content-Range": "bytes 10-19/20",
                "X-Content-SHA256": digest,
                "source": "phone",
            },
            data=data[10:],
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.get_json()["sha256"], digest)
        self.assertEqual((Path(self.tmp.name) / "chunk.bin").read_bytes(), data)


class TestDoctorAndPairing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def _config(self):
        return SimpleNamespace(
            server_host="192.168.1.10",
            server_port=8000,
            key="secret",
            local_name="PC-01",
            file_server_port=8899,
        )

    def test_run_diagnostics_all_ok(self):
        diagnostics_payload = {
            "status": "ok",
            "server": {
                "version": "1.12.31",
                "local_name": "Server",
                "port": 8000,
                "addresses": ["192.168.1.10"],
                "uptime_seconds": 10,
            },
            "latest_text": {"source": "PC", "timestamp": "2026-12-01T10:00:00", "length": 5},
            "history_count": 3,
            "checks": [{"id": "key", "title": "共享密钥", "ok": True, "detail": "ok"}],
        }
        clients_payload = {
            "status": "ok",
            "clients": [{"local_name": "PC-01", "online": True}],
        }

        def fake_get(url, **kwargs):
            response = MagicMock(status_code=200)
            if url.endswith("/diagnostics"):
                response.json.return_value = diagnostics_payload
            elif "/clients" in url:
                response.json.return_value = clients_payload
            elif url.endswith("/ping"):
                response.json.return_value = {"status": "ok"}
            return response

        from gui.qt_doctor import run_diagnostics

        with patch("gui.qt_doctor.requests.get", side_effect=fake_get):
            results = run_diagnostics(
                self._config(),
                services={"server_enabled": True, "server_alive": True,
                          "client_enabled": True, "client_alive": True},
            )
        self.assertTrue(results)
        self.assertTrue(all(item["ok"] for item in results), results)

    def test_run_diagnostics_reports_wrong_key(self):
        from gui.qt_doctor import run_diagnostics

        response = MagicMock(status_code=403)
        with patch("gui.qt_doctor.requests.get", return_value=response):
            results = run_diagnostics(self._config())
        self.assertFalse(any(item["title"] == "共享密钥" and item["ok"] for item in results))

    def test_pair_link_and_qr_pixmap(self):
        from urllib.parse import parse_qs, urlparse

        from common.pair_token import parse_pair_token
        from gui.qt_pairing import build_pair_link, make_qr_pixmap, resolve_pair_host

        link = build_pair_link(self._config())
        self.assertTrue(link.startswith("syncclipboard://pair?"))
        query = parse_qs(urlparse(link).query)
        self.assertEqual(query["host"], ["192.168.1.10"])
        self.assertEqual(query["port"], ["8000"])
        self.assertNotIn("key", query)
        token = query["token"][0]
        self.assertIsNotNone(parse_pair_token("secret", token))
        self.assertNotEqual(resolve_pair_host("127.0.0.1"), "127.0.0.1")
        pixmap = make_qr_pixmap(link)
        self.assertIsNotNone(pixmap)
        self.assertFalse(pixmap.isNull())


class TestSidebarLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def test_sidebar_pages_and_tools_exist(self):
        from gui.qt_main_window import MainWindow

        config = SimpleNamespace(
            server_host="192.0.2.10",
            server_port=8000,
            local_name="Test-PC",
            file_server_port=8899,
            key="secret",
            save_path=tempfile.gettempdir(),
            appearance_mode="Light",
            is_autostart_enabled=lambda: False,
        )
        manager = SimpleNamespace(config=config, file_handler=None)
        manager.get_service_state = lambda: {
            "server_enabled": False,
            "client_enabled": False,
            "server_alive": False,
            "client_alive": False,
            "busy": False,
        }
        manager.restart_services_async = lambda: True
        manager.restart_client_async = lambda: True
        window = MainWindow(manager)
        window._status_timer.stop()
        self.addCleanup(window.deleteLater)

        self.assertEqual(window.stack.count(), 4)
        self.assertEqual(set(window.nav_buttons), {"overview", "sync", "logs", "settings"})
        window._switch_page("sync")
        self.assertEqual(window.stack.currentIndex(), 1)
        self.assertEqual(window.page_heading.text(), "同步设置")
        for button in (window.history_button, window.doctor_button, window.pairing_button):
            self.assertTrue(button.isEnabled())
        with patch("gui.qt_main_window.HistoryDialog") as history_cls:
            window._show_history()
            history_cls.assert_called_once()


if __name__ == "__main__":
    unittest.main()
