"""同步历史窗口：可搜索的时间线（文本 + 文件共享）。"""

from datetime import datetime, timedelta

import requests
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from gui import qt_dialogs

REFRESH_INTERVAL_MS = 4000
REQUEST_TIMEOUT = (2, 5)
KIND_FILTERS = (("全部", ""), ("文本", "text"), ("文件", "file"))
HEADERS = ("时间", "来源", "类型", "内容")


def human_time(value, now=None):
    if not value:
        return "—"
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return str(value)
    now = now or datetime.now()
    if stamp.date() == now.date():
        return f"今天 {stamp.strftime('%H:%M:%S')}"
    if stamp.date() == (now - timedelta(days=1)).date():
        return f"昨天 {stamp.strftime('%H:%M:%S')}"
    if stamp.year == now.year:
        return stamp.strftime("%m-%d %H:%M")
    return stamp.strftime("%Y-%m-%d %H:%M")


def entry_preview(entry):
    if not isinstance(entry, dict):
        return ""
    kind = entry.get("type")
    content = str(entry.get("content") or "")
    if kind == "file":
        size = entry.get("size")
        kind_label = "目录" if entry.get("kind") == "folder" else "文件"
        size_label = f" · {_format_size(size)}" if isinstance(size, (int, float)) else ""
        return f"[{kind_label}] {content}{size_label}"
    return content.replace("\r", " ").replace("\n", " ")


def _format_size(size):
    value = float(size or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def fetch_history(server_url, key, search="", kind="", limit=100):
    """读取服务端 /history；返回 (ok, data_or_error)。"""
    params = {"limit": limit}
    if search:
        params["q"] = search
    if kind:
        params["type"] = kind
    try:
        resp = requests.get(
            f"{server_url}/history",
            headers={"key": key},
            params=params,
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        return False, f"无法连接服务端：{exc}"
    if resp.status_code == 403:
        return False, "密钥错误（403）"
    if resp.status_code != 200:
        return False, f"服务端返回 {resp.status_code}"
    try:
        data = resp.json()
    except ValueError:
        return False, "服务端响应不是有效 JSON"
    if not isinstance(data, dict) or data.get("status") != "ok":
        return False, str(data.get("message") if isinstance(data, dict) else "响应格式异常")
    return True, data


class HistoryDialog(QDialog):
    """非模态时间线窗口：搜索、过滤、双击复制。"""

    def __init__(self, parent=None, host="127.0.0.1", port=8000, key=""):
        super().__init__(parent)
        self.host = host
        self.port = port
        self.key = key
        self.setWindowTitle("同步历史")
        self.resize(880, 600)
        self.setModal(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        head = QHBoxLayout()
        title = QLabel("同步历史")
        title.setObjectName("SectionTitle")
        self.summary = QLabel("读取中…")
        self.summary.setObjectName("Hint")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.summary)
        root.addLayout(head)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索内容或来源…")
        self.search_edit.setMinimumHeight(34)
        self.search_edit.returnPressed.connect(self.refresh)
        self.kind_combo = QComboBox()
        for label, value in KIND_FILTERS:
            self.kind_combo.addItem(label, value)
        self.kind_combo.setMinimumHeight(34)
        self.kind_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        self.refresh_button = QPushButton("立即刷新")
        self.refresh_button.setMinimumHeight(34)
        self.refresh_button.clicked.connect(self.refresh)
        self.clear_button = QPushButton("清空历史")
        self.clear_button.setMinimumHeight(34)
        self.clear_button.clicked.connect(self._clear_history)
        bar.addWidget(self.search_edit, 1)
        bar.addWidget(self.kind_combo)
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.clear_button)
        root.addLayout(bar)

        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(list(HEADERS))
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.itemDoubleClicked.connect(self._copy_item)
        root.addWidget(self.table, 1)

        hint = QLabel("双击任意一行可复制内容；验证码与密码类内容不会写入历史。")
        hint.setObjectName("Hint")
        root.addWidget(hint)

        self._entries = []
        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_INTERVAL_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    def set_endpoint(self, host, port, key):
        self.host = host
        self.port = port
        self.key = key
        self.refresh()

    @property
    def server_url(self):
        host = str(self.host or "127.0.0.1").strip()
        return f"http://{host}:{self.port}"

    def refresh(self):
        kind = self.kind_combo.currentData() or ""
        ok, result = fetch_history(
            self.server_url, self.key, self.search_edit.text().strip(), kind
        )
        if not ok:
            self.summary.setText(str(result))
            return
        self._entries = result.get("items") or []
        self.summary.setText(f"共 {result.get('total', len(self._entries))} 条")
        self._render()

    def _render(self):
        self.table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            kind = entry.get("type")
            kind_label = "文件" if kind == "file" else "文本"
            values = (
                human_time(entry.get("timestamp")),
                str(entry.get("source") or "—"),
                kind_label,
                entry_preview(entry),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(str(entry.get("content") or ""))
                self.table.setItem(row, column, item)

    def _copy_item(self, item):
        row = item.row()
        if 0 <= row < len(self._entries):
            content = str(self._entries[row].get("content") or "")
            if content:
                QApplication.clipboard().setText(content)
                self.summary.setText("已复制到剪贴板")

    def _clear_history(self):
        if not qt_dialogs.ask_yes_no(
            "清空同步历史", "将删除本机服务端保存的全部同步历史记录，是否继续？"
        ):
            return
        try:
            resp = requests.post(
                f"{self.server_url}/history/clear",
                headers={"key": self.key},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            QMessageBox.warning(self, "清空失败", str(exc))
            return
        if resp.status_code != 200:
            QMessageBox.warning(self, "清空失败", f"服务端返回 {resp.status_code}")
            return
        self.refresh()

    def closeEvent(self, event):  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)
