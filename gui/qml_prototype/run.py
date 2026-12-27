"""运行 Qt Quick/QML 界面原型。

用法：
    python gui/qml_prototype/run.py            # 读取现有配置并连接服务端
    python gui/qml_prototype/run.py --demo     # 演示数据，不连服务端
    python gui/qml_prototype/run.py --screenshot out.png --demo --theme dark
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

QML_DIR = Path(__file__).resolve().parent / "qml"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="SyncClipboard Qt Quick/QML 界面原型")
    parser.add_argument("--demo", action="store_true", help="使用演示数据，不访问服务端")
    parser.add_argument("--theme", choices=["light", "dark"], help="覆盖主题（原型预览用）")
    parser.add_argument(
        "--page",
        choices=["overview", "sync", "devices", "timeline", "logs", "downloads", "settings"],
        help="启动后打开指定页面（便于预览/截图）",
    )
    parser.add_argument("--overlay", choices=["doctor", "pairing"], help="启动后打开指定弹层")
    parser.add_argument("--screenshot", help="离屏渲染并把截图保存到该路径后退出")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        fonts_dir = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        if fonts_dir.is_dir():
            os.environ.setdefault("QT_QPA_FONTDIR", str(fonts_dir))

    from PySide6.QtCore import QTimer, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQml import QQmlApplicationEngine
    from gui.qml_prototype.backend import Backend

    def _qt_message(mode, context, message):
        print(f"[QML] {message}", file=sys.stderr)

    qInstallMessageHandler(_qt_message)

    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("SyncClipboard QML Prototype")

    backend = Backend(demo=args.demo)
    if args.theme == "dark":
        backend._dark = True
        backend._appearance_mode = "Dark"
    elif args.theme == "light":
        backend._dark = False
        backend._appearance_mode = "Light"

    engine = QQmlApplicationEngine()
    engine.rootContext().setContextProperty("syncBackend", backend)
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    if not engine.rootObjects():
        sys.stderr.write("QML 加载失败\n")
        return 1

    window = engine.rootObjects()[0]
    from gui.qml_prototype.window import fit_window_to_screen

    fit_window_to_screen(window, persist=not args.demo and not args.screenshot)
    if args.page:
        window.setProperty("activePage", args.page)
    if args.overlay == "pairing":
        window.setProperty("pairOpen", True)
    elif args.overlay == "doctor":
        window.setProperty("doctorOpen", True)
        backend.run_doctor()

    if args.screenshot:
        out_path = Path(args.screenshot).resolve()

        def capture():
            window.setWidth(1280)
            window.setHeight(960)
            window.show()
            QTimer.singleShot(900, save_and_quit)

        def save_and_quit():
            try:
                image = None
                if hasattr(window, "grabWindow"):
                    image = window.grabWindow()
                elif window.screen() is not None:
                    image = window.screen().grabWindow(window.winId())
                if image is None or image.isNull():
                    sys.stderr.write("截图失败：返回空图像\n")
                else:
                    image.save(str(out_path))
                    print(f"saved: {out_path}")
            finally:
                app.quit()

        QTimer.singleShot(100, capture)
    else:
        window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
