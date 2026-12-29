import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

QML_DIR = Path(__file__).resolve().parent.parent / "gui" / "qml_app" / "qml"


class TestQmlApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance()
        if cls.app is None:
            try:
                cls.app = QApplication([])
            except Exception as exc:  # noqa: BLE001
                raise unittest.SkipTest(f"无法创建 QApplication: {exc}")

    def test_demo_backend_exposes_design_data(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        self.assertTrue(backend.online)
        self.assertTrue(backend.serverAlive)
        self.assertEqual(backend.localName, "DESKTOP-PC")
        self.assertEqual(len(backend.devices), 3)
        self.assertEqual(len(backend.historyItems), 4)
        self.assertIn("syncclipboard://pair?", backend.pairLink)
        self.assertIn("token=", backend.pairLink)
        self.assertNotIn("key=demo-key", backend.pairLink)
        self.assertTrue(backend.qrSource.startswith("file:///"))
        first_qr = backend.qrSource
        first_link = backend.pairLink
        backend.refresh_pairing()
        self.assertNotEqual(backend.qrSource, first_qr)
        self.assertNotEqual(backend.pairLink, first_link)
        self.assertEqual(len(backend.downloadSessions), 2)
        self.assertEqual(len(backend.downloadEvents), 3)
        self.assertIn("传输中", backend.downloadSummary)
        self.assertTrue(backend.canManage)
        self.assertIn("在线 2", backend.clientsSummary)
        first = backend.devices[0]
        self.assertEqual(first["pushTotal"], 42)
        self.assertEqual(first["pushRateText"], "95.2%")
        self.assertEqual(first["actionLabel"], "黑名单")

    def test_folder_sync_history_loaded_newest_first(self):
        from gui.qml_app import backend as backend_mod

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            hist = root / "latest" / "folder_sync" / "history"
            hist.mkdir(parents=True)
            (hist / "fs_one.json").write_text(json.dumps({
                "folder_id": "fs_one",
                "name": "资料",
                "entries": [
                    {"time": "2026-12-29T10:00:00", "pushed": 1},
                    {"time": "2026-12-29T12:00:00", "error": "boom"},
                ],
            }), encoding="utf-8")
            (hist / "fs_two.json").write_text(json.dumps({
                "folder_id": "fs_two",
                "entries": [
                    {"time": "2026-12-29T11:00:00", "pulled": 2},
                ],
            }), encoding="utf-8")
            with (
                patch.object(backend_mod, "BASE_DIR", temp_dir),
                patch.object(backend_mod.Backend, "refresh", lambda self: None),
            ):
                backend = backend_mod.Backend(demo=True)
                backend._timer.stop()
                backend._load_folder_sync_history()
                rows = backend.folderSyncHistory
        self.assertEqual([r["time"] for r in rows], [
            "2026-12-29T12:00:00",
            "2026-12-29T11:00:00",
            "2026-12-29T10:00:00",
        ])
        self.assertEqual(rows[0]["name"], "资料")
        self.assertEqual(rows[1]["folder_id"], "fs_two")

    def test_folder_sync_progress_text(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend._timer.stop()
        text = backend._folder_sync_progress_text({
            "state": "syncing",
            "progress": {
                "phase": "execute", "action": "download",
                "path": "docs/a.txt", "done": 1, "total": 3,
                "bytes_done": 512 * 1024, "bytes_total": 1024 * 1024,
            },
        })
        self.assertIn("下载", text)
        self.assertIn("1/3", text)
        self.assertIn("50%", text)
        self.assertIn("docs/a.txt", text)
        self.assertEqual(backend._folder_sync_progress_text({"state": "idle"}), "")

    def test_preview_modes_update_without_touching_config(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        backend.preview_text_mode("receive")
        backend.preview_file_mode("send")
        self.assertEqual(backend.textMode, "receive")
        self.assertEqual(backend.fileMode, "send")
        self.assertTrue(backend.syncDirty)
        self.assertEqual(len(toasts), 2)
        self.assertFalse(
            backend.save_sync_settings(
                "receive", "send", True, "10", "3000", "15", "30", "1", True
            )
        )

    def test_save_connection_and_sync_mode_persist_to_config(self):
        import json
        from gui.config_manager import ConfigManager
        from gui.qml_app.backend import Backend

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            state_file = temp / "config" / "gui_state.json"
            client_file = temp / "config" / "client_config.json"
            server_file = temp / "config" / "server_config.json"
            state_file.parent.mkdir(parents=True)
            state_file.write_text(
                json.dumps({"server_running": False, "client_running": False}),
                encoding="utf-8",
            )
            client_file.write_text(
                json.dumps({
                    "server_host": "192.0.2.10",
                    "server_port": 8000,
                    "key": "old-key",
                    "local_name": "Office-PC",
                    "file_server_port": 8899,
                    "save_path": str(temp),
                }),
                encoding="utf-8",
            )
            server_file.write_text(
                json.dumps({
                    "host": "0.0.0.0",
                    "port": 8000,
                    "key": "old-key",
                    "local_name": "Server",
                }),
                encoding="utf-8",
            )
            with (
                patch.object(ConfigManager, "STATE_FILE", state_file),
                patch.object(ConfigManager, "CLIENT_CONFIG", client_file),
                patch.object(ConfigManager, "SERVER_CONFIG", server_file),
                patch.object(ConfigManager, "TEXT_LATEST_FILE", temp / "latest" / "text_latest.json"),
                patch.object(ConfigManager, "FILE_LATEST_FILE", temp / "latest" / "file_latest.json"),
                patch.object(Backend, "refresh", lambda self: None),
            ):
                backend = Backend(demo=False)
                backend._timer.stop()
                self.assertTrue(
                    backend.save_connection(
                        "192.0.2.20", "8100", "New-PC", "8900",
                        "new-key", str(temp), "receive", "send",
                    )
                )
                saved = json.loads(client_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["server_host"], "192.0.2.20")
                self.assertEqual(saved["server_port"], 8100)
                self.assertEqual(saved["local_name"], "New-PC")
                self.assertEqual(saved["text_sync_mode"], "receive")
                self.assertEqual(saved["file_sync_mode"], "send")
                self.assertEqual(backend.serverHost, "192.0.2.20")
                self.assertFalse(backend.syncDirty)

                self.assertFalse(
                    backend.save_connection(
                        "192.0.2.20", "70000", "New-PC", "8900",
                        "new-key", str(temp), "receive", "send",
                    )
                )
                self.assertEqual(
                    json.loads(client_file.read_text(encoding="utf-8"))["server_port"], 8100
                )

                self.assertTrue(
                    backend.save_sync_settings(
                        "both", "both", False, "2.5", "1500",
                        "20", "45", "3", False,
                    )
                )
                saved_sync = json.loads(client_file.read_text(encoding="utf-8"))
                self.assertFalse(saved_sync["folder_sync_enabled"])
                self.assertEqual(saved_sync["folder_zip_confirm_gb"], 2.5)
                self.assertEqual(saved_sync["folder_file_count_confirm"], 1500)
                self.assertEqual(saved_sync["folder_confirm_timeout_seconds"], 20)
                self.assertEqual(saved_sync["file_share_ttl_minutes"], 45)
                self.assertEqual(saved_sync["share_download_limit"], 3)
                self.assertFalse(saved_sync["notify_remote_push"])
                saved_server = json.loads(server_file.read_text(encoding="utf-8"))
                self.assertEqual(saved_server["file_share_ttl_minutes"], 45)
                self.assertFalse(backend.folderSyncEnabled)
                self.assertEqual(backend.folderZipConfirmGb, "2.5")
                self.assertEqual(backend.fileShareTtlMinutes, "45")
                self.assertFalse(backend.notifyRemotePush)

                self.assertFalse(
                    backend.save_sync_settings(
                        "both", "both", True, "99999999", "3000",
                        "15", "30", "1", True,
                    )
                )

                self.assertTrue(
                    backend.save_update_source("mirror", "https://mirror.example/", "")
                )
                saved_update = json.loads(client_file.read_text(encoding="utf-8"))
                self.assertEqual(saved_update["update_source"], "mirror")
                self.assertEqual(saved_update["update_mirror_prefix"], "https://mirror.example")
                self.assertEqual(saved_update["update_proxy"], "")
                self.assertEqual(backend.updateSource, "mirror")
                # 更新源保存不应把之前保存的同步设置冲回默认值
                self.assertFalse(saved_update["folder_sync_enabled"])
                self.assertEqual(saved_update["file_share_ttl_minutes"], 45)

                self.assertFalse(
                    backend.save_update_source("manual", "", "socks5://127.0.0.1:1080")
                )
                self.assertEqual(
                    json.loads(client_file.read_text(encoding="utf-8"))["update_source"],
                    "mirror",
                )

    def test_qml_main_loads_all_pages(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("syncBackend", backend)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        self.assertTrue(engine.rootObjects(), "Main.qml 加载失败")
        window = engine.rootObjects()[0]
        window.setProperty("visible", False)
        for page in ("overview", "sync", "devices", "timeline", "logs", "downloads", "settings"):
            window.setProperty("activePage", page)
            self.assertEqual(window.property("activePage"), page)
        self.app.processEvents()
        window.close()

    def test_command_palette_searches_and_navigates(self):
        from PySide6.QtCore import Q_ARG, QMetaObject, QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("syncBackend", backend)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        self.assertTrue(engine.rootObjects(), "Main.qml 加载失败")
        window = engine.rootObjects()[0]
        window.setProperty("visible", False)
        QMetaObject.invokeMethod(window, "openCommandPalette")
        self.app.processEvents()
        self.assertTrue(window.property("commandOpen"))
        self.assertGreater(window.property("commandResultCount"), 0)

        QMetaObject.invokeMethod(window, "setCommandQuery", Q_ARG("QVariant", "时间线"))
        self.app.processEvents()
        self.assertEqual(window.property("commandResultCount"), 1)
        QMetaObject.invokeMethod(window, "runCommandAt", Q_ARG("QVariant", 0))
        self.app.processEvents()
        self.assertEqual(window.property("activePage"), "timeline")
        self.assertFalse(window.property("commandOpen"))

        QMetaObject.invokeMethod(window, "setCommandQuery", Q_ARG("QVariant", "设计稿"))
        self.app.processEvents()
        self.assertGreaterEqual(window.property("commandResultCount"), 1)

        QMetaObject.invokeMethod(window, "setCommandQuery", Q_ARG("QVariant", "不存在的关键字xyz"))
        self.app.processEvents()
        self.assertEqual(window.property("commandResultCount"), 0)
        window.close()

    def test_demo_client_actions_do_not_call_server(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        with patch("gui.qml_app.backend.requests.post") as post:
            self.assertFalse(backend.remove_client("PLOT-PC"))
            self.assertFalse(backend.set_blacklist("PLOT-PC", True))
        post.assert_not_called()
        self.assertTrue(all("演示模式" in message for message in toasts))

    def test_managed_backend_reflects_service_state_and_triggers_restart(self):
        import json
        from types import SimpleNamespace
        from gui.config_manager import ConfigManager
        from gui.qml_app.backend import Backend

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            state_file = temp / "config" / "gui_state.json"
            client_file = temp / "config" / "client_config.json"
            server_file = temp / "config" / "server_config.json"
            state_file.parent.mkdir(parents=True)
            state_file.write_text(
                json.dumps({"server_running": True, "client_running": True}),
                encoding="utf-8",
            )
            client_file.write_text(
                json.dumps({
                    "server_host": "127.0.0.1",
                    "server_port": 8000,
                    "key": "secret",
                    "local_name": "Office-PC",
                    "file_server_port": 8899,
                    "save_path": str(temp),
                }),
                encoding="utf-8",
            )
            server_file.write_text(
                json.dumps({
                    "host": "0.0.0.0",
                    "port": 8000,
                    "key": "secret",
                    "local_name": "Server",
                }),
                encoding="utf-8",
            )
            with (
                patch.object(ConfigManager, "STATE_FILE", state_file),
                patch.object(ConfigManager, "CLIENT_CONFIG", client_file),
                patch.object(ConfigManager, "SERVER_CONFIG", server_file),
                patch.object(ConfigManager, "TEXT_LATEST_FILE", temp / "latest" / "text_latest.json"),
                patch.object(ConfigManager, "FILE_LATEST_FILE", temp / "latest" / "file_latest.json"),
                patch.object(Backend, "refresh", lambda self: None),
            ):
                manager = ConfigManager()
                manager.load_state()
                manager.load_client_config()
                state = {
                    "server_enabled": True,
                    "client_enabled": True,
                    "server_alive": True,
                    "client_alive": False,
                    "busy": False,
                }
                owner = SimpleNamespace(
                    config=manager,
                    get_service_state=lambda: dict(state),
                    request_service_state=MagicMock(return_value=True),
                    restart_services_async=MagicMock(return_value=True),
                    restart_client_async=MagicMock(return_value=True),
                )
                backend = Backend(demo=False, manager=owner)
                backend._timer.stop()
                self.assertTrue(backend.managed)
                self.assertTrue(backend.serverEnabled)
                self.assertTrue(backend.clientEnabled)
                self.assertTrue(backend.serverRunning)
                self.assertFalse(backend.clientRunning)

                backend.set_service_enabled("server", False)
                owner.request_service_state.assert_called_once_with("server", False)

                toasts = []
                backend.toast.connect(toasts.append)
                self.assertTrue(
                    backend.save_connection(
                        "127.0.0.1", "8000", "Office-PC", "8899",
                        "secret", str(temp), "both", "both",
                    )
                )
                owner.restart_client_async.assert_called_once()
                self.assertTrue(any("重启客户端" in message for message in toasts))

    def test_history_query_uses_server_search_and_pagination(self):
        import time
        import requests
        from gui.qml_app.backend import HISTORY_PAGE_SIZE, Backend

        backend = Backend(demo=True)
        backend.query_history("设计稿", "", 0)
        self.assertEqual(backend.historyResultsTotal, 1)
        self.assertEqual(len(backend.historyResults), 1)
        self.assertIn("设计稿", backend.historyResults[0]["preview"])
        self.assertFalse(backend.historyResultsLoading)
        self.assertEqual(backend.historyError, "")

        backend.query_history("", "file", 0)
        self.assertEqual(backend.historyResultsTotal, 2)
        self.assertTrue(all(item["type"] == "file" for item in backend.historyResults))

        backend.query_history("不存在的关键字xyz", "", 0)
        self.assertEqual(backend.historyResultsTotal, 0)
        self.assertEqual(len(backend.historyResults), 0)

        backend.demo = False
        backend._server_host = "127.0.0.1"
        backend._server_port = 8000
        backend._key = "secret"

        def make_response(total, names):
            response = MagicMock(status_code=200)
            response.json.return_value = {
                "status": "ok",
                "total": total,
                "items": [
                    {
                        "id": name,
                        "type": "text",
                        "content": name,
                        "source": "PC",
                        "timestamp": "2026-12-27T10:00:00",
                    }
                    for name in names
                ],
            }
            return response

        responses = [
            make_response(120, ["第一页 A", "第一页 B"]),
            make_response(120, ["第二页 C"]),
        ]
        with patch(
            "gui.qml_app.backend.requests.get", side_effect=responses
        ) as getter:
            backend.query_history("周报", "text", 0)
            deadline = time.time() + 15
            while backend.historyResultsLoading and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
            self.app.processEvents()
            self.assertEqual(backend.historyResultsTotal, 120)
            self.assertEqual(len(backend.historyResults), 2)
            kwargs = getter.call_args_list[0][1]
            self.assertEqual(kwargs["headers"]["key"], "secret")
            self.assertEqual(
                kwargs["params"],
                {"q": "周报", "type": "text", "limit": HISTORY_PAGE_SIZE, "offset": 0},
            )

            backend.query_history("周报", "text", 2)
            deadline = time.time() + 15
            while backend.historyResultsLoading and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
            self.app.processEvents()
            self.assertEqual(
                len(backend.historyResults),
                3,
                f"loading={backend.historyResultsLoading} error={backend.historyError!r} "
                f"calls={[call[0] for call in getter.call_args_list]}",
            )
            self.assertEqual(backend.historyResultsTotal, 120)
            self.assertEqual(backend.historyResults[2]["preview"], "第二页 C")
            kwargs = getter.call_args_list[1][1]
            self.assertEqual(kwargs["params"]["offset"], 2)

        with patch(
            "gui.qml_app.backend.requests.get",
            side_effect=requests.RequestException("offline"),
        ):
            backend.query_history("", "", 0)
            deadline = time.time() + 15
            while backend.historyResultsLoading and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
            self.app.processEvents()
        self.assertFalse(backend.historyResultsLoading)
        self.assertIn("offline", backend.historyError)
        self.assertEqual(backend.historyResults, [])

    def test_load_log_reads_requested_source(self):
        from types import SimpleNamespace
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        snapshot = SimpleNamespace(
            ok=True, text="line one\nline two", title="客户端日志",
            line_count=2, path=Path("client.log"), truncated=False,
        )
        with patch("gui.qml_app.backend.read_log", return_value=snapshot) as reader:
            backend.load_log("client")
        reader.assert_called_once_with("client")
        self.assertEqual(backend.logSource, "client")
        self.assertIn("line one", backend.logText)
        self.assertIn("2 行", backend.logSummary)

        failure = SimpleNamespace(
            ok=False, error="尚未生成日志文件：server.log", text="",
            title="服务日志", line_count=0, path=Path("server.log"), truncated=False,
        )
        with patch("gui.qml_app.backend.read_log", return_value=failure):
            backend.load_log("server")
        self.assertIn("尚未生成日志文件", backend.logText)

    def test_demo_quick_actions_do_not_touch_system(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        backend.fetch_shared_file()
        backend.open_download_folder()
        backend.restart_services()
        backend.open_config_folder()
        backend.quit_app()
        backend.toggle_autostart(True)
        backend.clear_history()
        self.assertEqual(len(toasts), 7)
        self.assertTrue(all("演示模式" in message for message in toasts))
        self.assertFalse(backend.autoStart)

    def test_demo_check_updates_is_offline_and_reports_message(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        with patch("gui.qml_app.backend.check_for_update") as checker:
            backend.check_updates()
        checker.assert_not_called()
        self.assertIn("已是最新版本", backend.updateMessage)
        self.assertFalse(backend.updateHasUpdate)
        self.assertTrue(any("已是最新版本" in message for message in toasts))

    def test_update_check_result_sets_message(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend._manager = object()  # 让保存/下载分支按非 demo 处理时也不误写配置
        toasts = []
        backend.toast.connect(toasts.append)
        with patch("gui.qml_app.backend.is_self_update_available", return_value=True):
            backend._apply_update_result(
                '{"error":"","has_update":true,"latest":"1.13.0","current":"1.12.32",'
                '"download_url":"https://example.com/app.zip"}'
            )
        self.assertTrue(backend.updateHasUpdate)
        self.assertEqual(backend.updateState, "available")
        self.assertEqual(backend.updateButtonText, "更新到 v1.13.0")
        self.assertIn("1.13.0", backend.updateMessage)
        backend._apply_update_result('{"error":"boom"}')
        self.assertFalse(backend.updateHasUpdate)
        self.assertEqual(backend.updateState, "idle")
        self.assertIn("检查更新失败", backend.updateMessage)
        self.assertEqual(len(toasts), 2)

    def test_update_download_flow_ready_then_apply(self):
        import time
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend.demo = False
        backend._update_download_url = "https://example.com/app.zip"
        backend._update_latest_version = "1.13.0"
        backend._update_state = "available"
        toasts = []
        backend.toast.connect(toasts.append)

        def fake_download(url, path, progress=None, **kwargs):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(b"zip")
            if progress:
                progress(40, 100)
                progress(100, 100)

        with patch("gui.qml_app.backend.download_file", side_effect=fake_download), \
             patch("gui.qml_app.backend.extract_package", return_value=Path("/tmp/payload")):
            backend.start_update_download()
            deadline = time.time() + 15
            while backend.updateState == "downloading" and time.time() < deadline:
                self.app.processEvents()
                time.sleep(0.02)
        self.assertEqual(backend.updateState, "ready")
        self.assertEqual(backend.updateProgress, 100)
        self.assertEqual(backend.updateButtonText, "重启并更新")
        self.assertIn("已就绪", backend.updateMessage)

        fake_app = MagicMock()
        with patch("gui.qml_app.backend.is_self_update_available", return_value=True), \
             patch("gui.qml_app.backend.resolve_app_dir", return_value=Path("/app")), \
             patch("gui.qml_app.backend.ensure_writable"), \
             patch("gui.qml_app.backend.launch_updater") as launcher, \
             patch("PySide6.QtGui.QGuiApplication.instance", return_value=fake_app):
            backend.apply_update()
        launcher.assert_called_once()
        fake_app.quit.assert_called_once()

    def test_cancel_download_posts_to_local_file_server(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend.demo = False
        backend._file_server_port = 8899
        backend._key = "secret"
        toasts = []
        backend.toast.connect(toasts.append)
        response = MagicMock(status_code=200)
        response.json.return_value = {"status": "ok", "message": "已停止传输并取消共享"}
        with patch("gui.qml_app.backend.requests.post", return_value=response) as post, \
             patch.object(Backend, "refresh", lambda self: None):
            self.assertTrue(backend.cancel_download("f1", "phone@192.168.1.31"))
        url, kwargs = post.call_args[0][0], post.call_args[1]
        self.assertTrue(url.endswith(":8899/downloads/cancel"))
        self.assertEqual(kwargs["headers"]["key"], "secret")
        self.assertEqual(kwargs["json"], {"file_id": "f1", "client": "phone@192.168.1.31"})
        self.assertIn("取消共享", toasts[-1])

        backend.demo = True
        self.assertFalse(backend.cancel_download("f1", "phone@192.168.1.31"))

    def test_managed_quick_actions_call_tray_manager(self):
        from types import SimpleNamespace
        from gui.qml_app.backend import Backend

        owner = SimpleNamespace(
            config=None,
            get_service_state=lambda: {},
            restart_services_async=MagicMock(return_value=True),
            quit_app=MagicMock(),
            file_handler=MagicMock(),
        )
        with patch.object(Backend, "refresh", lambda self: None):
            backend = Backend(demo=False, manager=owner)
            backend._timer.stop()
            backend.restart_services()
            backend.quit_app()
        owner.restart_services_async.assert_called_once()
        owner.quit_app.assert_called_once()

    def test_log_copy_and_settings_validation_and_path_picker(self):
        from PySide6.QtGui import QGuiApplication
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        backend._log_text = "line one\nline two"
        clip = QGuiApplication.clipboard()
        if clip is not None:
            backend.copy_log()
            self.assertEqual(clip.text(), "line one\nline two")
            self.assertIn("2 行", toasts[-1])
        backend._log_text = ""
        backend.copy_log()
        self.assertIn("没有可复制", toasts[-1])

        problem = backend.validate_connection_fields(
            "127.0.0.1", "70000", "PC", "8899", "key", "D:/Downloads"
        )
        self.assertIn("服务器端口", problem)
        self.assertEqual(
            backend.validate_connection_fields(
                "127.0.0.1", "8000", "PC", "8899", "key", "D:/Downloads"
            ),
            "",
        )
        problem = backend.validate_update_source_fields(
            "manual", "", "socks5://127.0.0.1:1080"
        )
        self.assertIn("SOCKS5", problem)
        self.assertEqual(backend.validate_update_source_fields("direct", "", ""), "")

        self.assertEqual(backend.choose_save_path(), "")
        self.assertIn("演示模式", toasts[-1])
        backend.demo = False
        with patch(
            "PySide6.QtWidgets.QFileDialog.getExistingDirectory",
            return_value="D:/Picked",
        ) as picker:
            self.assertEqual(backend.choose_save_path(), "D:/Picked")
        picker.assert_called_once()

    def test_system_color_scheme_listener_updates_dark(self):
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend._appearance_mode = "System"
        backend._dark = False
        changes = []
        backend.changed.connect(lambda: changes.append(backend.dark))
        with patch("gui.qml_app.backend.system_prefers_dark", return_value=True):
            backend._on_system_color_scheme_changed()
        self.assertTrue(backend.dark)
        self.assertEqual(changes, [True])
        with patch("gui.qml_app.backend.system_prefers_dark", return_value=True):
            backend._on_system_color_scheme_changed()
        self.assertEqual(changes, [True])
        backend._appearance_mode = "Dark"
        with patch("gui.qml_app.backend.system_prefers_dark", return_value=False):
            backend._on_system_color_scheme_changed()
        self.assertTrue(backend.dark)
        self.assertEqual(changes, [True])

    def test_window_geometry_persists_in_gui_state(self):
        import json
        from types import SimpleNamespace
        from gui.config_manager import ConfigManager
        from gui.qml_app.window import (
            load_window_geometry,
            save_window_geometry,
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            state_file = Path(temp_dir) / "config" / "gui_state.json"
            state_file.parent.mkdir(parents=True)
            state_file.write_text(
                json.dumps({"server_running": True, "appearance_mode": "Dark"}),
                encoding="utf-8",
            )
            fake_window = SimpleNamespace(
                width=lambda: 1100,
                height=lambda: 720,
                x=lambda: 40,
                y=lambda: 60,
            )
            with patch.object(ConfigManager, "STATE_FILE", state_file):
                self.assertIsNone(load_window_geometry())
                self.assertTrue(save_window_geometry(fake_window))
                geometry = load_window_geometry()
                self.assertEqual(
                    geometry,
                    {"x": 40, "y": 60, "width": 1100, "height": 720},
                )
                saved = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertTrue(saved["server_running"])
                self.assertEqual(saved["appearance_mode"], "Dark")
                self.assertIn("qml_window_geometry", saved)
            with patch.object(ConfigManager, "STATE_FILE", state_file):
                state_file.write_text(
                    json.dumps({"qml_window_geometry": {"x": 0, "y": 0, "width": 10, "height": 10}}),
                    encoding="utf-8",
                )
                self.assertIsNone(load_window_geometry())

    def test_responsive_properties_follow_window_width(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("syncBackend", backend)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        self.assertTrue(engine.rootObjects(), "Main.qml 加载失败")
        window = engine.rootObjects()[0]
        window.setProperty("visible", False)
        window.setWidth(1200)
        self.app.processEvents()
        self.assertTrue(window.property("compactMode"))
        self.assertTrue(window.property("singleColumn"))
        window.setWidth(1360)
        self.app.processEvents()
        self.assertFalse(window.property("compactMode"))
        self.assertFalse(window.property("singleColumn"))
        window.setProperty("sidebarCollapsed", True)
        self.app.processEvents()
        self.assertTrue(window.property("sidebarCollapsed"))
        window.close()

    def test_poll_worker_runs_secondary_requests_concurrently(self):
        import threading
        import time
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend.demo = False
        backend._server_host = "127.0.0.1"
        backend._server_port = 8000
        backend._file_server_port = 8899
        backend._key = "secret"
        lock = threading.Lock()
        active = [0]
        max_active = [0]
        calls = []

        def fake_get(url, **kwargs):
            with lock:
                calls.append(url)
                active[0] += 1
                max_active[0] = max(max_active[0], active[0])
            time.sleep(0.12)
            with lock:
                active[0] -= 1
            if url.endswith("/status") or url.endswith("/ping"):
                return MagicMock(status_code=200)
            response = MagicMock(status_code=200)
            if url.endswith("/diagnostics"):
                response.json.return_value = {
                    "server": {"version": "1.13.5", "addresses": ["192.168.1.10"]},
                    "history_count": 2,
                    "latest_text": {"source": "PC", "length": 5},
                }
            elif url.endswith("/history"):
                response.json.return_value = {
                    "status": "ok",
                    "total": 2,
                    "items": [
                        {
                            "id": "h1",
                            "type": "text",
                            "content": "hello",
                            "source": "PC",
                            "timestamp": "2026-12-28T10:00:00",
                        }
                    ],
                }
            elif url.endswith("/clients"):
                response.json.return_value = {
                    "clients": [],
                    "can_manage": True,
                    "summary": {
                        "total": 0,
                        "online": 0,
                        "polling": 0,
                        "blacklisted": 0,
                        "push_rate": 100.0,
                    },
                }
            elif url.endswith("/downloads"):
                response.json.return_value = {
                    "sessions": [],
                    "records": [],
                    "completed_downloads": 0,
                    "bytes_sent_total": 0,
                }
            return response

        with patch("gui.qml_app.backend.requests.get", side_effect=fake_get):
            backend._poll_worker()
        self.app.processEvents()
        self.assertGreaterEqual(max_active[0], 4)
        self.assertTrue(backend.serverAlive)
        self.assertTrue(backend.fileAlive)
        self.assertTrue(backend.canManage)
        self.assertEqual(backend.historyCount, 2)
        self.assertEqual(len(backend.historyItems), 1)
        self.assertEqual(
            {url.rsplit("/", 1)[-1] for url in calls},
            {"status", "ping", "diagnostics", "history", "clients", "downloads"},
        )

    def test_poll_worker_skips_protected_requests_when_server_offline(self):
        import requests
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        backend.demo = False
        backend._server_host = "127.0.0.1"
        backend._server_port = 8000
        backend._file_server_port = 8899
        backend._key = "secret"
        calls = []

        def fake_get(url, **kwargs):
            calls.append(url)
            raise requests.RequestException("offline")

        with patch("gui.qml_app.backend.requests.get", side_effect=fake_get):
            backend._poll_worker()
        self.app.processEvents()
        self.assertFalse(backend.serverAlive)
        self.assertFalse(backend.fileAlive)
        self.assertFalse(backend.online)
        self.assertEqual(len(calls), 2)
        self.assertTrue(any(url.endswith("/status") for url in calls))
        self.assertTrue(any(url.endswith("/ping") for url in calls))

    def test_window_loader_creates_qml_window(self):
        from gui.qml_app.window import load_qml_window

        engine, backend, window = load_qml_window(demo=True)
        self.assertIsNotNone(window)
        self.assertEqual(window.property("activePage"), "overview")
        window.setProperty("visible", False)
        window.close()

    def test_qml_main_window_adapter_matches_tray_interface(self):
        from types import SimpleNamespace
        from gui.qml_app.backend import Backend
        from gui.qml_app.window import QmlMainWindow

        snapshot = SimpleNamespace(
            ok=True, text="adapter log", title="服务日志",
            line_count=1, path=Path("server.log"), truncated=False,
        )
        with patch.object(Backend, "refresh", lambda self: None), \
             patch("gui.qml_app.backend.read_log", return_value=snapshot):
            adapter = QmlMainWindow(manager=None)
            self.assertTrue(adapter.ok)
            adapter.backend._timer.stop()
            self.assertTrue(adapter.isHidden())
            adapter.show_window()
            self.assertFalse(adapter.isHidden())
            adapter.open_log_view("server")
            self.assertEqual(adapter.qml_window.property("activePage"), "logs")
            self.assertIn("adapter log", adapter.backend.logText)
            adapter.open_downloads_view()
            self.assertEqual(adapter.qml_window.property("activePage"), "downloads")
            adapter.hide_window()
            self.assertTrue(adapter.isHidden())
            adapter.qml_window.close()

    def test_open_repository_uses_project_page(self):
        from common.updater import PROJECT_PAGE
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        with patch("gui.qml_app.backend.open_url", return_value=(True, "")) as opener:
            backend.open_repository()
        opener.assert_called_once_with(PROJECT_PAGE)

        with patch("gui.qml_app.backend.open_url", return_value=(False, "打不开")):
            backend.open_repository()
        self.assertIn("无法打开浏览器", toasts[-1])

    def test_copy_text_updates_clipboard(self):
        from PySide6.QtGui import QGuiApplication
        from gui.qml_app.backend import Backend

        backend = Backend(demo=True)
        clip = QGuiApplication.clipboard()
        if clip is None:
            self.skipTest("当前平台没有剪贴板")
        with patch.object(backend, "toast") as toast:
            backend.copy_text("qml prototype copy")
        self.assertEqual(clip.text(), "qml prototype copy")
        toast.emit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
