"""把 QML 原型窗口装进同一进程里运行（供托盘与独立启动共用）。"""

import json
import sys
from pathlib import Path


def _resolve_qml_dir():
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidate = Path(meipass) / "gui" / "qml_app" / "qml"
            if candidate.is_dir():
                return candidate
        bundle = Path(sys.executable).resolve().parent / "_internal"
        candidate = bundle / "gui" / "qml_app" / "qml"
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
    from gui.qml_app.backend import Backend

    backend = Backend(demo=demo, manager=manager)
    if theme == "dark":
        backend._dark = True
        backend._appearance_mode = "Dark"
    elif theme == "light":
        backend._dark = False
        backend._appearance_mode = "Light"

    try:
        from PySide6.QtGui import QGuiApplication
        from gui.qt_theme import app_icon

        QGuiApplication.setWindowIcon(app_icon("active"))
    except Exception:  # noqa: BLE001
        pass

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("syncBackend", backend)
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    roots = engine.rootObjects()
    window = roots[0] if roots else None
    if window is not None:
        try:
            from gui.qt_theme import app_icon

            window.setIcon(app_icon("active"))
        except Exception:  # noqa: BLE001
            pass
    fit_window_to_screen(window, persist=not demo)
    return engine, backend, window


def _window_state_path():
    from gui.config_manager import ConfigManager

    return Path(ConfigManager.STATE_FILE)


def load_window_geometry():
    """读取上次保存的窗口尺寸位置（gui_state.json 的 qml_window_geometry）。"""
    path = _window_state_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    geometry = data.get("qml_window_geometry") if isinstance(data, dict) else None
    if not isinstance(geometry, dict):
        return None
    try:
        saved = {
            "x": int(geometry["x"]),
            "y": int(geometry["y"]),
            "width": int(geometry["width"]),
            "height": int(geometry["height"]),
        }
    except (KeyError, TypeError, ValueError):
        return None
    if saved["width"] < 640 or saved["height"] < 480:
        return None
    return saved


def save_window_geometry(window):
    """把当前窗口尺寸位置合并写入 gui_state.json，保留其他状态字段。"""
    if window is None:
        return False
    width = int(window.width())
    height = int(window.height())
    if width < 640 or height < 480:
        return False
    path = _window_state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        state = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    state = loaded
            except (OSError, json.JSONDecodeError):
                state = {}
        state["qml_window_geometry"] = {
            "x": int(window.x()),
            "y": int(window.y()),
            "width": width,
            "height": height,
        }
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True
    except OSError:
        return False


def _hook_window_geometry(window):
    """窗口移动、缩放或关闭时防抖保存尺寸位置。"""
    if window is None or getattr(window, "_syncclipboard_geo_hooked", False):
        return
    from PySide6.QtCore import QTimer, Qt

    window._syncclipboard_geo_hooked = True
    timer = QTimer(window)
    timer.setSingleShot(True)
    timer.setInterval(600)
    window._syncclipboard_geo_timer = timer

    def schedule(*_args):
        if window.isVisible():
            timer.start()

    def flush(*_args):
        if not window.isVisible():
            return
        try:
            if window.windowState() & (Qt.WindowMaximized | Qt.WindowMinimized):
                return
        except Exception:  # noqa: BLE001
            pass
        save_window_geometry(window)

    timer.timeout.connect(flush)
    window.widthChanged.connect(schedule)
    window.heightChanged.connect(schedule)
    window.xChanged.connect(schedule)
    window.yChanged.connect(schedule)

    def on_visibility(visible):
        if visible:
            schedule()
        else:
            save_window_geometry(window)

    window.visibilityChanged.connect(on_visibility)


def fit_window_to_screen(window, max_width=1280, max_height=860, persist=False):
    """按屏幕可用逻辑像素恢复或收敛窗口尺寸，高 DPI 下也不超出屏幕。"""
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
    min_width = max(640, min(usable_width, int(window.minimumWidth() or 0)))
    min_height = max(480, min(usable_height, int(window.minimumHeight() or 0)))
    saved = load_window_geometry() if persist else None
    if saved is not None:
        width = min(max(saved["width"], min_width), usable_width)
        height = min(max(saved["height"], min_height), usable_height)
        max_x = available.x() + max(0, available.width() - width)
        max_y = available.y() + max(0, available.height() - height)
        x = min(max(saved["x"], available.x()), max_x)
        y = min(max(saved["y"], available.y()), max_y)
    else:
        width = min(max_width, usable_width)
        height = min(max_height, usable_height)
        x = available.x() + max(0, (available.width() - width) // 2)
        y = available.y() + max(0, (available.height() - height) // 2)
    window.setWidth(width)
    window.setHeight(height)
    window.setX(x)
    window.setY(y)
    if persist:
        _hook_window_geometry(window)


class QmlMainWindow:
    """托盘需要的 QML 主窗口适配器。"""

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
