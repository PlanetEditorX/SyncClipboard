"""把 QML 原型窗口装进同一进程里运行（供托盘与独立启动共用）。"""

from pathlib import Path

QML_DIR = Path(__file__).resolve().parent / "qml"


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
    return engine, backend, window
