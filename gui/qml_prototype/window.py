"""把 QML 原型窗口装进同一进程里运行（供托盘与独立启动共用）。"""

import sys
from pathlib import Path


def _resolve_qml_dir():
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / "gui" / "qml_prototype" / "qml"
            if candidate.is_dir():
                return candidate
        bundle = Path(sys.executable).resolve().parent / "_internal"
        candidate = bundle / "gui" / "qml_prototype" / "qml"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent / "qml"


QML_DIR = _resolve_qml_dir()


def load_qml_window(manager=None, demo=False, theme=None):
    """创建 QML 引擎并加载 Main.qml，返回 (engine, backend, window)。

    manager 传入 TrayManager 时，Backend 共享同一份 ConfigManager，
    并可通过托盘的服务队列启停服务进程、保存配置后触发重启。
    """
    from PySide6.QtCore import QUrl
    from PySide6.QtQml import QQmlApplicationEngine
    from gui.qml_prototype.backend import Backend

    backend = Backend(demo=demo, manager=manager)
    if theme == "dark":
        backend._dark = True
        backend._appearance_mode = "Dark"
    elif theme == "light":
        backend._dark = False
        backend._appearance_mode = "Light"

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("syncBackend", backend)
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    roots = engine.rootObjects()
    window = roots[0] if roots else None
    fit_window_to_screen(window)
    return engine, backend, window


def fit_window_to_screen(window, max_width=1280, max_height=860):
    """按屏幕可用逻辑像素收敛初始窗口尺寸，高 DPI 下也不超出屏幕。"""
    if window is None:
        return
    from PySide6.QtGui import QGuiApplication

    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    # 预留 Windows 标题栏与边框占用的逻辑像素，避免窗口底部被屏幕裁掉
    usable_width = max(640, available.width() - 16)
    usable_height = max(480, available.height() - 44)
    width = min(max_width, usable_width)
    height = min(max_height, usable_height)
    window.setWidth(width)
    window.setHeight(height)
    window.setX(available.x() + max(0, (available.width() - width) // 2))
    window.setY(available.y() + max(0, (available.height() - height) // 2))


class QmlMainWindow:
    """托盘需要的窗口适配器：方法名与旧 MainWindow 保持一致。"""

    def __init__(self, manager=None):
        self.manager = manager
        self.engine, self.backend, self.qml_window = load_qml_window(manager=manager)
        self.ok = self.qml_window is not None

    def show_window(self):
        if not self.ok:
            return
        self.qml_window.show()
        try:
            self.qml_window.requestActivate()
        except Exception:  # noqa: BLE001
            pass

    def hide_window(self):
        if self.ok:
            self.qml_window.hide()

    def isHidden(self):
        if not self.ok:
            return True
        return not self.qml_window.isVisible()

    def refresh_status(self):
        if not self.ok:
            return
        self.backend._update_service_state()
        self.backend.changed.emit()

    def open_log_view(self, source="server"):
        if not self.ok:
            return
        self.qml_window.setProperty("activePage", "logs")
        self.backend.load_log(source)
        self.show_window()

    def open_downloads_view(self):
        if not self.ok:
            return
        self.qml_window.setProperty("activePage", "downloads")
        self.show_window()

    def on_local_server_host_applied(self, host=None):
        if not self.ok:
            return
        self.backend._load_config()
        self.backend._prepare_pairing()
        self.backend.changed.emit()
        self.backend.refresh()
