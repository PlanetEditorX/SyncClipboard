import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

QML_DIR = Path(__file__).resolve().parent.parent / "gui" / "qml_prototype" / "qml"


class TestQmlPrototype(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtGui import QGuiApplication

        cls.app = QGuiApplication.instance()
        if cls.app is None:
            try:
                cls.app = QGuiApplication([])
            except Exception as exc:  # noqa: BLE001
                raise unittest.SkipTest(f"无法创建 QGuiApplication: {exc}")

    def test_demo_backend_exposes_design_data(self):
        from gui.qml_prototype.backend import Backend

        backend = Backend(demo=True)
        self.assertTrue(backend.online)
        self.assertTrue(backend.serverAlive)
        self.assertEqual(backend.localName, "DESKTOP-PC")
        self.assertEqual(len(backend.devices), 3)
        self.assertEqual(len(backend.historyItems), 4)
        self.assertIn("syncclipboard://pair?", backend.pairLink)
        self.assertIn("key=demo-key", backend.pairLink)
        self.assertTrue(backend.qrSource.startswith("file:///"))

    def test_preview_modes_update_without_touching_config(self):
        from gui.qml_prototype.backend import Backend

        backend = Backend(demo=True)
        toasts = []
        backend.toast.connect(toasts.append)
        backend.preview_text_mode("receive")
        backend.preview_file_mode("send")
        self.assertEqual(backend.textMode, "receive")
        self.assertEqual(backend.fileMode, "send")
        self.assertEqual(len(toasts), 2)

    def test_qml_main_loads_all_pages(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from gui.qml_prototype.backend import Backend

        backend = Backend(demo=True)
        engine = QQmlApplicationEngine()
        engine.rootContext().setContextProperty("syncBackend", backend)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        self.assertTrue(engine.rootObjects(), "Main.qml 加载失败")
        window = engine.rootObjects()[0]
        window.setProperty("visible", False)
        for page in ("overview", "sync", "devices", "timeline", "settings"):
            window.setProperty("activePage", page)
            self.assertEqual(window.property("activePage"), page)
        self.app.processEvents()
        window.close()

    def test_copy_text_updates_clipboard(self):
        from PySide6.QtGui import QGuiApplication
        from gui.qml_prototype.backend import Backend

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
