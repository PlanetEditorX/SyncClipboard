"""QML 界面的 Python 后端桥。

读取现有 config/ 与 HTTP 接口（/diagnostics、/history、/clients 等），
把数据整理成 QML 可以直接渲染的属性。
"""

import json
import shutil
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import requests
from PySide6.QtCore import QObject, Property, QTimer, QUrl, Signal, Slot

from common import cleanup_policy, notification_policy
from common.folder_sync_utils import is_valid_folder_id
from common.log_files import DEFAULT_SOURCE, LOG_SOURCES, read_log
from common.updater import (
    APP_VERSION,
    PROJECT_PAGE,
    UpdateCancelled,
    UpdateSource,
    check_for_update,
    download_file,
)
from common.update_apply import (
    UpdateError,
    ensure_writable,
    extract_package,
    is_self_update_available,
    launch_updater,
    resolve_app_dir,
)
from common.utils import BASE_DIR, open_path, open_url
from gui.config_manager import ConfigManager
from gui.main_window import validate_client_settings
from gui.qt_doctor import run_diagnostics
from gui.qt_pairing import build_pair_link, qr_png_bytes, resolve_pair_host
from gui.qt_theme import system_prefers_dark

REQUEST_TIMEOUT = (1.2, 3)
POLL_INTERVAL_MS = 5000


def _safe_get(url, **kwargs):
    try:
        return requests.get(url, timeout=REQUEST_TIMEOUT, **kwargs)
    except requests.RequestException:
        return None
HISTORY_PAGE_SIZE = 50
HISTORY_MAX_RECORDS = 500

DEMO_HISTORY = [
    {
        "type": "text",
        "content": "项目周报：本周完成同步内核加固与界面改版",
        "source": "DESKTOP-PC",
        "timestamp": datetime.now().isoformat(),
    },
    {
        "type": "file",
        "kind": "file",
        "name": "设计稿-v2-final.pdf",
        "content": "设计稿-v2-final.pdf",
        "size": 13002342,
        "source": "DESKTOP-PC",
        "timestamp": (datetime.now() - timedelta(minutes=2)).isoformat(),
    },
    {
        "type": "text",
        "content": "会议地址：https://meeting.example.com/room/203",
        "source": "熊熊的 iPhone",
        "timestamp": (datetime.now() - timedelta(minutes=8)).isoformat(),
    },
    {
        "type": "file",
        "kind": "folder",
        "name": "素材文件夹",
        "content": "素材文件夹（24 个文件 · 186 MB）",
        "size": 195035136,
        "source": "NOTEBOOK",
        "timestamp": (datetime.now() - timedelta(hours=2)).isoformat(),
    },
]

DEMO_DEVICES = [
    {"local_name": "DESKTOP-PC", "os": "Windows", "ip": "192.168.1.24",
     "port": 8899, "online": True, "is_server": True,
     "push_total": 42, "push_ok": 40, "last_alive": "刚刚", "blacklisted": False},
    {"local_name": "熊熊的 iPhone", "os": "iOS", "ip": "192.168.1.31",
     "port": 0, "online": True, "is_server": False,
     "push_total": 18, "push_ok": 6, "last_alive": "1 分钟前", "blacklisted": False},
    {"local_name": "NOTEBOOK", "os": "Windows", "ip": "192.168.1.27",
     "port": 8899, "online": None, "is_server": False,
     "push_total": 15, "push_ok": 11, "last_alive": "今天 09:41", "blacklisted": False},
]

DEMO_DOWNLOAD_SESSIONS = [
    {"file_id": "f-demo-1", "name": "设计稿-v2-final.pdf", "kind": "file",
     "client": "熊熊的 iPhone@192.168.1.31",
     "sent": 9330680, "total": 13002342, "percent": 72, "state": "active",
     "parts": 1, "files": 1},
    {"file_id": "f-demo-2", "name": "素材文件夹", "kind": "folder",
     "client": "NOTEBOOK@192.168.1.27",
     "sent": 195035136, "total": 195035136, "percent": 100, "state": "completed",
     "parts": 24, "files": 24},
]

DEMO_DOWNLOAD_EVENTS = [
    {"event": "manifest", "name": "素材文件夹", "client": "NOTEBOOK@192.168.1.27",
     "detail": "清单已交付：24 个文件 / 186.0 MB", "percent": 100,
     "time": "2026-12-01 09:41:20"},
    {"event": "completed", "name": "素材文件夹", "client": "NOTEBOOK@192.168.1.27",
     "detail": "完整下载完成", "percent": 100, "time": "2026-12-01 09:43:02"},
    {"event": "progress", "name": "设计稿-v2-final.pdf", "client": "熊熊的 iPhone@192.168.1.31",
     "detail": "8.9 MB / 12.4 MB", "percent": 72, "time": "2026-12-01 09:45:10"},
]


def _human_time(value):
    if not value:
        return "—"
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return str(value)
    now = datetime.now()
    if stamp.date() == now.date():
        diff = now - stamp
        if diff.total_seconds() < 60:
            return "刚刚"
        if diff.total_seconds() < 3600:
            return f"{int(diff.total_seconds() // 60)} 分钟前"
        return f"今天 {stamp.strftime('%H:%M')}"
    if stamp.date() == (now - timedelta(days=1)).date():
        return f"昨天 {stamp.strftime('%H:%M')}"
    if stamp.year == now.year:
        return stamp.strftime("%m-%d %H:%M")
    return stamp.strftime("%Y-%m-%d")


def _format_size(size):
    try:
        value = float(size or 0)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def _num_text(value):
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _normalize_history(entry):
    kind = str(entry.get("type") or "text")
    content = str(entry.get("content") or "")
    preview = content
    if kind == "file":
        label = "目录" if entry.get("kind") == "folder" else "文件"
        size = entry.get("size")
        size_text = f" · {_format_size(size)}" if size else ""
        preview = content or str(entry.get("name") or "")
        meta = f"{'目录共享' if entry.get('kind') == 'folder' else '共享文件'}{size_text}"
    else:
        meta = "文本"
    flat = preview.replace("\r", " ").replace("\n", " ")
    if len(flat) > 90:
        flat = flat[:90] + "…"
    return {
        "id": str(entry.get("id") or ""),
        "type": kind,
        "content": content,
        "preview": flat,
        "source": str(entry.get("source") or "未知来源"),
        "meta": meta,
        "time": _human_time(entry.get("timestamp")),
        "timestamp": str(entry.get("timestamp") or ""),
    }


EVENT_LABELS = {
    "start": "开始下载",
    "manifest": "交付清单",
    "progress": "传输进度",
    "completed": "下载完成",
    "interrupted": "传输中断",
    "blocked": "拒绝访问",
    "manual_cancel": "手动取消",
}


def _normalize_download_session(row):
    kind = str(row.get("kind") or "file")
    state = str(row.get("state") or "active")
    percent = int(row.get("percent") or 0)
    client = str(row.get("client") or "未知设备")
    return {
        "fileId": str(row.get("file_id") or ""),
        "name": str(row.get("name") or row.get("file_id") or "未命名"),
        "kind": kind,
        "kindLabel": "目录" if kind == "folder" else "文件",
        "client": client,
        "sent": row.get("sent") or 0,
        "total": row.get("total") or 0,
        "sentText": f"{_format_size(row.get('sent'))} / {_format_size(row.get('total'))}",
        "percent": percent,
        "state": state,
        "stateLabel": "已完成" if state == "completed" else "传输中",
        "files": int(row.get("files") or 0),
        "parts": int(row.get("parts") or 0),
    }


def _normalize_download_event(row):
    event = str(row.get("event") or "")
    client = str(row.get("client") or "未知设备")
    return {
        "event": event,
        "eventLabel": EVENT_LABELS.get(event, event or "事件"),
        "name": str(row.get("name") or "未命名"),
        "client": client,
        "detail": str(row.get("detail") or ""),
        "percent": int(row.get("percent") or 0),
        "time": str(row.get("time") or _human_time(row.get("at")) or "—"),
    }


FOLDER_SYNC_MODE_SPECS = {
    "both": ("both", False),
    "upload": ("upload", False),
    "download": ("download", False),
    "upload_delete": ("upload", True),
    "download_delete": ("download", True),
    "both_delete": ("both", True),
}
FOLDER_SYNC_MODE_LABELS = {
    "both": "双向同步",
    "upload": "增量推送",
    "download": "增量拉取",
    "upload_delete": "推送带删除",
    "download_delete": "拉取带删除",
    "both_delete": "双向带删除",
}
FOLDER_SYNC_MODE_CYCLE = [
    "both", "upload", "download", "upload_delete", "download_delete", "both_delete",
]


def _normalize_device(entry):
    name = str(entry.get("local_name") or "未知设备")
    os_name = str(entry.get("os") or "Unknown")
    ip = str(entry.get("ip") or "")
    port = entry.get("port") or 0
    online = entry.get("online")
    if online is True:
        status, status_kind = "在线", "on"
    elif online is False:
        status, status_kind = "离线", "off"
    else:
        status, status_kind = "轮询", "idle"
    role = " · 本机" if entry.get("is_server") else ""
    meta = f"{os_name} · {ip}" + (f" · {port}" if port else "") + role
    avatar = name[:1].upper() if name else "?"
    push_total = int(entry.get("push_total") or 0)
    push_ok = int(entry.get("push_ok") or 0)
    rate = entry.get("push_rate")
    if rate is None and push_total:
        rate = round(push_ok * 100.0 / push_total, 1)
    last_alive = entry.get("last_alive") or entry.get("last_seen") or ""
    return {
        "name": name,
        "meta": meta,
        "status": status,
        "statusKind": status_kind,
        "avatar": avatar,
        "online": online,
        "os": os_name,
        "ip": ip,
        "port": int(port or 0),
        "isServer": bool(entry.get("is_server")),
        "blacklisted": bool(entry.get("blacklisted")),
        "pushTotal": push_total,
        "pushOk": push_ok,
        "pushRateText": f"{rate:.1f}%" if isinstance(rate, (int, float)) else "—",
        "lastAliveText": _human_time(last_alive),
        "actionLabel": "解除黑名单" if entry.get("blacklisted") else "黑名单",
    }


class Backend(QObject):
    changed = Signal()
    toast = Signal(str)
    _pollResult = Signal(str)
    _doctorResult = Signal(str)
    _updateResult = Signal(str)
    _updateFlowResult = Signal(str)
    _updateProgress = Signal(int)
    _historyResult = Signal(str)

    def __init__(self, demo=False, manager=None):
        super().__init__()
        self.demo = bool(demo)
        self._manager_arg = manager
        self._busy = False
        self._doctor_running = False
        self._service_state = {}

        self._server_host = "127.0.0.1"
        self._server_port = 8000
        self._file_server_port = 8899
        self._local_name = "DESKTOP-PC"
        self._key = ""
        self._save_path = ""
        self._text_mode = "both"
        self._file_mode = "both"
        self._folder_enabled = True
        self._synced_folders = []
        self._folder_sync_status = {}
        self._folder_sync_history = []
        self._folder_zip_gb = "10"
        self._folder_file_count = "3000"
        self._folder_confirm_timeout = "15"
        self._file_ttl_minutes = "30"
        self._share_download_limit = "1"
        self._notify_remote_push = True
        self._notify_text_sync = True
        self._notify_file_sync = True
        self._notify_client_online = True
        self._notify_online_frequency = "always"
        self._cleanup_history_count = 500
        self._cleanup_history_days = 0
        self._cleanup_logs_days = 0
        self._cleanup_downloads_count = 200
        self._cleanup_downloads_days = 0
        self._last_log_cleanup = 0.0
        self._update_source = "direct"
        self._update_mirror_prefix = "https://gh-proxy.com"
        self._update_proxy = ""
        self._update_message = f"当前版本 v{APP_VERSION}"
        self._update_checking = False
        self._update_has_update = False
        self._update_state = "idle"
        self._update_progress = 0
        self._update_latest_version = ""
        self._update_download_url = ""
        self._update_pending_payload = None
        self._update_work_dir = None
        self._update_cancel_event = None
        self._auto_start = False
        self._sync_dirty = False
        self._appearance_mode = "System"
        self._dark = system_prefers_dark()

        self._status_text = "正在连接…"
        self._online = False
        self._server_alive = False
        self._file_alive = False
        self._history_items = []
        self._history_count = 0
        self._history_query_items = []
        self._history_query_total = 0
        self._history_query_loading = False
        self._history_error = ""
        self._history_token = 0
        self._devices = []
        self._outbox_count = 0
        self._server_version = ""
        self._addresses_text = ""
        self._latest_summary = ""
        self._doctor_items = []
        self._doctor_summary = ""
        self._pair_link = ""
        self._qr_source = ""
        self._qr_path = None
        self._log_source = DEFAULT_SOURCE
        self._log_text = ""
        self._log_summary = "选择日志来源后读取；界面启动时不会主动读日志文件"
        self._download_sessions = []
        self._download_events = []
        self._download_summary = "暂无下载记录"
        self._can_manage = False
        self._clients_summary = ""

        self._load_config()
        self._load_policy_settings()
        if self.demo:
            self._manager_arg = None
            self._server_host = "192.168.1.24"
            self._server_port = 8000
            self._file_server_port = 8899
            self._local_name = "DESKTOP-PC"
            self._key = "demo-key"
            self._save_path = "D:/Downloads"
            self._text_mode = "both"
            self._file_mode = "both"
            self._folder_enabled = True
            self._folder_zip_gb = "10"
            self._folder_file_count = "3000"
            self._folder_confirm_timeout = "15"
            self._file_ttl_minutes = "30"
            self._share_download_limit = "1"
            self._notify_remote_push = True
            self._notify_text_sync = True
            self._notify_file_sync = True
            self._notify_client_online = True
            self._notify_online_frequency = "always"
            self._cleanup_history_count = 500
            self._cleanup_history_days = 0
            self._cleanup_logs_days = 0
            self._cleanup_downloads_count = 200
            self._cleanup_downloads_days = 0
            self._update_source = "direct"
            self._update_mirror_prefix = "https://gh-proxy.com"
            self._update_proxy = ""
            self._auto_start = False
            self._manager = None
        self._load_outbox_count()
        self._load_folder_sync_status()
        self._prepare_pairing()

        self._pollResult.connect(self._apply_poll)
        self._doctorResult.connect(self._apply_doctor)
        self._updateResult.connect(self._apply_update_result)
        self._updateFlowResult.connect(self._apply_update_flow)
        self._updateProgress.connect(self._apply_update_progress)
        self._historyResult.connect(self._apply_history_result)

        if self.demo:
            self._apply_demo()
        else:
            self._update_service_state()
            self.refresh()

        self._timer = QTimer(self)
        self._timer.setInterval(POLL_INTERVAL_MS)
        self._timer.timeout.connect(self.refresh)
        if not self.demo:
            self._timer.start()
        self._connect_system_color_scheme()

    # ------------------------------------------------------------------ theme
    def _connect_system_color_scheme(self):
        try:
            from PySide6.QtGui import QGuiApplication

            if QGuiApplication.instance() is None:
                return
            hints = QGuiApplication.styleHints()
            signal = getattr(hints, "colorSchemeChanged", None)
            if signal is not None:
                signal.connect(self._on_system_color_scheme_changed)
        except Exception:  # noqa: BLE001
            pass

    def _on_system_color_scheme_changed(self, scheme=None):
        if self._appearance_mode != "System":
            return
        dark = system_prefers_dark()
        if scheme is not None:
            try:
                from PySide6.QtCore import Qt

                if scheme == Qt.ColorScheme.Dark:
                    dark = True
                elif scheme == Qt.ColorScheme.Light:
                    dark = False
            except Exception:  # noqa: BLE001
                pass
        if dark != self._dark:
            self._dark = dark
            self.changed.emit()

    # ------------------------------------------------------------------ config
    def _load_policy_settings(self):
        try:
            notify = notification_policy.load_settings()
        except Exception:  # noqa: BLE001
            notify = dict(notification_policy.DEFAULT_SETTINGS)
        try:
            cleanup = cleanup_policy.load_settings()
        except Exception:  # noqa: BLE001
            cleanup = dict(cleanup_policy.DEFAULT_SETTINGS)
        self._notify_text_sync = bool(notify.get("text_sync", True))
        self._notify_file_sync = bool(notify.get("file_sync", True))
        self._notify_client_online = bool(notify.get("client_online", True))
        self._notify_online_frequency = str(
            notify.get("online_frequency") or "always"
        )
        self._cleanup_history_count = int(cleanup.get("history_keep_count", 500))
        self._cleanup_history_days = int(cleanup.get("history_keep_days", 0))
        self._cleanup_logs_days = int(cleanup.get("logs_keep_days", 0))
        self._cleanup_downloads_count = int(
            cleanup.get("downloads_keep_count", 200)
        )
        self._cleanup_downloads_days = int(cleanup.get("downloads_keep_days", 0))

    def _load_config(self):
        try:
            owner = getattr(self._manager_arg, "config", None)
            if owner is not None:
                manager = owner
            else:
                manager = ConfigManager()
                manager.load_state()
                manager.load_client_config()
            self._manager = manager
        except Exception:  # noqa: BLE001
            self._manager = None
            return
        self._server_host = str(getattr(manager, "server_host", "") or "127.0.0.1")
        self._server_port = int(getattr(manager, "server_port", 8000) or 8000)
        self._file_server_port = int(getattr(manager, "file_server_port", 8899) or 8899)
        self._local_name = str(getattr(manager, "local_name", "") or "DESKTOP-PC")
        self._key = str(getattr(manager, "key", "") or "")
        self._save_path = str(getattr(manager, "save_path", "") or "")
        self._text_mode = str(getattr(manager, "text_sync_mode", "both") or "both")
        self._file_mode = str(getattr(manager, "file_sync_mode", "both") or "both")
        self._folder_enabled = bool(getattr(manager, "folder_sync_enabled", True))
        self._synced_folders = [
            dict(item) for item in (getattr(manager, "synced_folders", []) or [])
            if isinstance(item, dict)
        ]
        self._folder_zip_gb = _num_text(getattr(manager, "folder_zip_confirm_gb", 10))
        self._folder_file_count = _num_text(getattr(manager, "folder_file_count_confirm", 3000))
        self._folder_confirm_timeout = _num_text(
            getattr(manager, "folder_confirm_timeout_seconds", 15)
        )
        self._file_ttl_minutes = _num_text(getattr(manager, "file_share_ttl_minutes", 30))
        self._share_download_limit = _num_text(getattr(manager, "share_download_limit", 1))
        self._notify_remote_push = bool(getattr(manager, "notify_remote_push", True))
        self._update_source = str(getattr(manager, "update_source", "direct") or "direct")
        self._update_mirror_prefix = str(
            getattr(manager, "update_mirror_prefix", "https://gh-proxy.com") or ""
        )
        self._update_proxy = str(getattr(manager, "update_proxy", "") or "")
        self._appearance_mode = str(getattr(manager, "appearance_mode", "System") or "System")
        try:
            self._auto_start = bool(manager.is_autostart_enabled())
        except Exception:  # noqa: BLE001
            self._auto_start = False
        if self._appearance_mode == "Dark":
            self._dark = True
        elif self._appearance_mode == "Light":
            self._dark = False
        else:
            self._dark = system_prefers_dark()

    def _update_service_state(self):
        if self._manager_arg is None or self.demo:
            self._service_state = {}
            return
        try:
            state = self._manager_arg.get_service_state()
        except Exception:  # noqa: BLE001
            self._service_state = {}
            return
        if isinstance(state, dict):
            self._service_state = dict(state)

    def _load_outbox_count(self):
        path = Path(BASE_DIR) / "latest" / "client_outbox.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._outbox_count = len(data) if isinstance(data, list) else 0
        except (OSError, json.JSONDecodeError):
            self._outbox_count = 0

    def _load_folder_sync_status(self):
        path = Path(BASE_DIR) / "latest" / "folder_sync" / "status.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._folder_sync_status = {}
            return
        status = {}
        for row in (data.get("folders") or []) if isinstance(data, dict) else []:
            if isinstance(row, dict) and row.get("folder_id"):
                status[str(row["folder_id"])] = row
        self._folder_sync_status = status
        self._load_folder_sync_history()

    def _load_folder_sync_history(self):
        root = Path(BASE_DIR) / "latest" / "folder_sync" / "history"
        entries = []
        try:
            files = sorted(root.glob("*.json"))
        except OSError:
            files = []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            rows = data.get("entries") if isinstance(data, dict) else None
            if not isinstance(rows, list):
                continue
            folder_id = str(data.get("folder_id") or path.stem)
            name = str(data.get("name") or folder_id)
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = dict(row)
                item.setdefault("folder_id", folder_id)
                item.setdefault("name", name)
                entries.append(item)
        entries.sort(key=lambda item: str(item.get("time") or ""), reverse=True)
        self._folder_sync_history = entries[:100]

    @staticmethod
    def _format_interval(seconds):
        value = int(seconds or 0)
        if value % 60 == 0 and value >= 60:
            return f"{value // 60}分"
        return f"{value}秒"

    @staticmethod
    def _format_progress_bytes(value):
        size = float(max(0, int(value or 0)))
        if size >= 1024 * 1024 * 1024:
            return f"{size / (1024 * 1024 * 1024):.2f} GB"
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB"
        if size >= 1024:
            return f"{size / 1024:.0f} KB"
        return f"{int(size)} B"

    def _folder_sync_progress_text(self, status):
        if status.get("state") != "syncing":
            return ""
        progress = status.get("progress") or {}
        if not isinstance(progress, dict) or not progress:
            return "正在准备同步…"
        action_labels = {
            "upload": "上传",
            "download": "下载",
            "rename": "移动",
            "copy": "复制",
            "delete_local": "移入回收站",
            "conflict": "冲突副本",
        }
        phase_labels = {
            "scanning": "扫描本地文件",
            "manifest": "获取同步清单",
            "commit": "提交变更",
            "execute": "同步中",
        }
        action = str(progress.get("action") or "")
        phase = str(progress.get("phase") or "")
        label = action_labels.get(action) or phase_labels.get(phase) or "同步中"
        parts = [label]
        try:
            done = int(progress.get("done") or 0)
            total = int(progress.get("total") or 0)
        except (TypeError, ValueError):
            done = total = 0
        if total > 0:
            parts.append(f"{done}/{total}")
        try:
            bytes_done = int(progress.get("bytes_done") or 0)
            bytes_total = int(progress.get("bytes_total") or 0)
        except (TypeError, ValueError):
            bytes_done = bytes_total = 0
        if bytes_total > 0:
            bytes_done = min(max(0, bytes_done), bytes_total)
            percent = int(bytes_done * 100 / bytes_total)
            parts.append(
                f"{self._format_progress_bytes(bytes_done)} / "
                f"{self._format_progress_bytes(bytes_total)}（{percent}%）"
            )
        path = str(progress.get("path") or "")
        if path:
            parts.append(path)
        return " · ".join(parts)

    def _synced_folders_view(self):
        view = []
        for item in self._synced_folders:
            row = dict(item)
            folder_id = str(row.get("folder_id") or "")
            status = self._folder_sync_status.get(folder_id) or {}
            enabled = bool(row.get("enabled", True))
            if not enabled:
                row["state"] = "paused"
            elif status.get("state") == "error":
                row["state"] = "error"
            elif status.get("state") == "syncing":
                row["state"] = "syncing"
            else:
                row["state"] = "idle"
            row["lastSyncAt"] = str(status.get("last_sync_at") or "")
            row["lastError"] = str(status.get("last_error") or "")
            row["pushed"] = int(status.get("pushed") or 0)
            row["pulled"] = int(status.get("pulled") or 0)
            row["conflicts"] = int(status.get("conflicts") or 0)
            row["renamed"] = int(status.get("renamed") or 0)
            row["progress"] = status.get("progress") or {}
            row["progressText"] = self._folder_sync_progress_text(status)
            try:
                interval = int(row.get("interval_seconds") or 15)
            except (TypeError, ValueError):
                interval = 15
            if interval < 5:
                interval = 5
            if interval > 3600:
                interval = 3600
            row["interval_seconds"] = interval
            row["intervalLabel"] = self._format_interval(interval)
            direction = str(row.get("direction") or "both")
            if direction not in ("both", "upload", "download"):
                direction = "both"
            sync_deletes = bool(row.get("sync_deletes"))
            if direction == "both":
                mode = "both_delete" if sync_deletes else "both"
            elif direction == "upload":
                mode = "upload_delete" if sync_deletes else "upload"
            else:
                mode = "download_delete" if sync_deletes else "download"
            row["direction"] = direction
            row["directionLabel"] = FOLDER_SYNC_MODE_LABELS.get(mode, "双向同步")
            row["mode"] = mode
            row["modeLabel"] = FOLDER_SYNC_MODE_LABELS.get(mode, "双向同步")
            allowed_mode = str(row.get("allowed_mode") or "all")
            if allowed_mode not in ("all", "allow", "deny"):
                allowed_mode = "all"
            allowed_devices = [
                str(item) for item in (row.get("allowed_devices") or []) if str(item)
            ]
            row["allowed_mode"] = allowed_mode
            row["allowed_devices"] = allowed_devices
            if allowed_mode == "allow":
                row["policyLabel"] = f"仅允许 {len(allowed_devices)} 台"
            elif allowed_mode == "deny":
                row["policyLabel"] = f"禁止 {len(allowed_devices)} 台"
            else:
                row["policyLabel"] = "设备:全部"
            view.append(row)
        return view

    def _server_base_url(self):
        host = str(self._server_host or "").strip()
        if host.lower() in {"127.0.0.1", "localhost", "::1", "[::1]", ""}:
            host = "127.0.0.1"
        return f"http://{host}:{self._server_port}"

    def _apply_synced_folders(self, updated, message):
        if self.demo or self._manager is None:
            self.toast.emit("演示模式：未写入配置")
            return False
        if not self._manager.update_client_config({"synced_folders": updated}):
            self.toast.emit("同步目录配置保存失败，请查看日志")
            return False
        self._synced_folders = [
            dict(item) for item in (getattr(self._manager, "synced_folders", []) or [])
            if isinstance(item, dict)
        ]
        restart_note = ""
        if self._manager_arg is not None:
            try:
                state = self._manager_arg.get_service_state()
            except Exception:  # noqa: BLE001
                state = {}
            if state.get("client_enabled"):
                try:
                    if self._manager_arg.restart_client_async():
                        restart_note = "，正在重启客户端…"
                except Exception:  # noqa: BLE001
                    restart_note = ""
        self.changed.emit()
        self.toast.emit(f"{message}{restart_note}")
        self.refresh()
        return True

    def _prepare_pairing(self):
        if self._manager is None and not self.demo:
            self._pair_link = ""
            self._qr_source = ""
            return
        try:
            if self.demo:
                cfg = type("Cfg", (), {})()
                cfg.server_host = self._server_host
                cfg.server_port = self._server_port
                cfg.key = self._key
                cfg.local_name = self._local_name
                cfg.file_server_port = self._file_server_port
                self._pair_link = build_pair_link(cfg)
            else:
                self._pair_link = build_pair_link(self._manager)
            import qrcode

            qr = qrcode.QRCode(
                error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=2
            )
            qr.add_data(self._pair_link)
            qr.make(fit=True)
            folder = Path(tempfile.gettempdir()) / "syncclipboard_qml_proto"
            folder.mkdir(parents=True, exist_ok=True)
            qr_path = folder / f"pairing_{time.time_ns()}.png"
            qr_path.write_bytes(qr_png_bytes(qr.get_matrix()))
            previous = self._qr_path
            self._qr_path = qr_path
            if previous is not None and previous != qr_path:
                try:
                    previous.unlink(missing_ok=True)
                except OSError:
                    pass
            self._qr_source = QUrl.fromLocalFile(str(qr_path)).toString()
        except Exception:  # noqa: BLE001
            self._qr_source = ""

    @Slot()
    def refresh_pairing(self):
        self._prepare_pairing()
        self.changed.emit()

    def _apply_demo(self):
        self._online = True
        self._server_alive = True
        self._file_alive = True
        self._status_text = "已连接 · 3 台设备"
        self._history_items = [_normalize_history(item) for item in DEMO_HISTORY]
        self._history_count = 24
        self._devices = [_normalize_device(item) for item in DEMO_DEVICES]
        self._outbox_count = 0
        self._server_version = "1.12.32"
        host = resolve_pair_host(self._server_host)
        self._addresses_text = host
        self._latest_summary = "来自 DESKTOP-PC · 24 字"
        self._download_sessions = [_normalize_download_session(row) for row in DEMO_DOWNLOAD_SESSIONS]
        self._download_events = [_normalize_download_event(row) for row in DEMO_DOWNLOAD_EVENTS]
        self._download_summary = "1 个传输中 · 已完成 1 次 · 累计已发 194.7 MB"
        self._can_manage = True
        self._clients_summary = "共 3 台 · 在线 2 · 轮询 1 · 黑名单 0 · 推送率 80.0%"
        self.changed.emit()

    # ------------------------------------------------------------------ polling
    @Slot()
    def refresh(self):
        if self.demo or self._busy:
            return
        now = time.monotonic()
        if now - self._last_log_cleanup >= 600:
            self._last_log_cleanup = now
            threading.Thread(
                target=cleanup_policy.run_auto_log_cleanup,
                name="qml-log-cleanup",
                daemon=True,
            ).start()
        self._busy = True
        threading.Thread(target=self._poll_worker, name="qml-proto-poll", daemon=True).start()

    def _poll_worker(self):
        host = str(self._server_host or "").strip()
        if host.lower() in {"127.0.0.1", "localhost", "::1", "[::1]", ""}:
            host = "127.0.0.1"
        base = f"http://{host}:{self._server_port}"
        payload = {
            "online": False,
            "serverAlive": False,
            "fileAlive": False,
            "statusText": "未连接",
            "history": [],
            "historyCount": 0,
            "devices": [],
            "serverVersion": "",
            "addressesText": "",
            "latestSummary": "",
            "downloadSessions": [],
            "downloadEvents": [],
            "downloadSummary": "暂无下载记录",
            "canManage": False,
            "clientsSummary": "",
        }
        ping_url = f"http://127.0.0.1:{self._file_server_port}/ping"
        downloads_url = f"http://127.0.0.1:{self._file_server_port}/downloads"
        with ThreadPoolExecutor(max_workers=2) as pool:
            status_future = pool.submit(_safe_get, f"{base}/status")
            ping_future = pool.submit(_safe_get, ping_url)
            status = status_future.result()
            ping = ping_future.result()
        if status is not None and status.status_code == 200:
            payload["serverAlive"] = True
            payload["online"] = True
        if not payload["serverAlive"]:
            payload["statusText"] = "未连接"
        payload["fileAlive"] = ping is not None and ping.status_code == 200

        diag = history_resp = clients_resp = downloads_resp = None
        if payload["serverAlive"] or payload["fileAlive"]:
            with ThreadPoolExecutor(max_workers=4) as pool:
                diag_future = (
                    pool.submit(
                        _safe_get,
                        f"{base}/diagnostics",
                        headers={"key": self._key},
                    )
                    if payload["serverAlive"]
                    else None
                )
                history_future = (
                    pool.submit(
                        _safe_get,
                        f"{base}/history",
                        headers={"key": self._key},
                        params={"limit": 30},
                    )
                    if payload["serverAlive"]
                    else None
                )
                clients_future = (
                    pool.submit(
                        _safe_get,
                        f"{base}/clients",
                        headers={"key": self._key},
                        params={"probe": 1},
                    )
                    if payload["serverAlive"]
                    else None
                )
                downloads_future = (
                    pool.submit(
                        _safe_get,
                        downloads_url,
                        headers={"key": self._key},
                    )
                    if payload["fileAlive"]
                    else None
                )
                if diag_future is not None:
                    diag = diag_future.result()
                if history_future is not None:
                    history_resp = history_future.result()
                if clients_future is not None:
                    clients_resp = clients_future.result()
                if downloads_future is not None:
                    downloads_resp = downloads_future.result()

        if diag is not None and diag.status_code == 200:
            data = diag.json()
            server = data.get("server") or {}
            payload["online"] = True
            payload["serverAlive"] = True
            payload["serverVersion"] = str(server.get("version") or "")
            payload["addressesText"] = "、".join(server.get("addresses") or [])
            payload["historyCount"] = int(data.get("history_count") or 0)
            latest = data.get("latest_text")
            if isinstance(latest, dict):
                payload["latestSummary"] = (
                    f"来自 {latest.get('source') or '未知'} · {latest.get('length', 0)} 字"
                )
        elif diag is not None and diag.status_code == 403:
            payload["statusText"] = "密钥不匹配"
        if history_resp is not None and history_resp.status_code == 200:
            data = history_resp.json()
            if isinstance(data, dict) and data.get("status") == "ok":
                payload["history"] = [
                    _normalize_history(entry)
                    for entry in (data.get("items") or [])
                    if isinstance(entry, dict)
                ]
                payload["historyCount"] = int(data.get("total") or len(payload["history"]))
        if clients_resp is not None and clients_resp.status_code == 200:
            data = clients_resp.json()
            if isinstance(data, dict):
                payload["devices"] = [
                    _normalize_device(entry)
                    for entry in (data.get("clients") or [])
                    if isinstance(entry, dict)
                ]
                payload["canManage"] = bool(data.get("can_manage"))
                summary = data.get("summary") or {}
                rate = summary.get("push_rate")
                rate_text = f"{rate:.1f}%" if isinstance(rate, (int, float)) else "—"
                payload["clientsSummary"] = (
                    f"共 {summary.get('total', len(payload['devices']))} 台 · "
                    f"在线 {summary.get('online', 0)} · "
                    f"轮询 {summary.get('polling', summary.get('unknown', 0))} · "
                    f"黑名单 {summary.get('blacklisted', 0)} · 推送率 {rate_text}"
                )
        if downloads_resp is not None and downloads_resp.status_code == 200:
            downloads = downloads_resp.json()
            if isinstance(downloads, dict):
                sessions = downloads.get("sessions") or []
                events = downloads.get("records") or []
                payload["downloadSessions"] = [
                    _normalize_download_session(row)
                    for row in sessions if isinstance(row, dict)
                ]
                payload["downloadEvents"] = [
                    _normalize_download_event(row)
                    for row in events[:30] if isinstance(row, dict)
                ]
                active = sum(1 for s in payload["downloadSessions"] if s["state"] != "completed")
                completed = int(downloads.get("completed_downloads") or 0)
                total_bytes = downloads.get("bytes_sent_total") or 0
                payload["downloadSummary"] = (
                    f"{active} 个传输中 · 已完成 {completed} 次 · 累计已发 {_format_size(total_bytes)}"
                    if (payload["downloadSessions"] or completed or total_bytes)
                    else "暂无下载记录"
                )
        online_count = sum(1 for d in payload["devices"] if d.get("online") is True)
        if payload["online"]:
            payload["statusText"] = f"已连接 · {online_count} 台设备在线" if online_count else "已连接"
        elif not payload["statusText"]:
            payload["statusText"] = "未连接"
        self._pollResult.emit(json.dumps(payload, ensure_ascii=False))

    @Slot(str)
    def _apply_poll(self, raw):
        self._busy = False
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        self._online = bool(data.get("online"))
        self._server_alive = bool(data.get("serverAlive"))
        self._file_alive = bool(data.get("fileAlive"))
        self._status_text = str(data.get("statusText") or "未连接")
        self._history_items = data.get("history") or []
        self._history_count = int(data.get("historyCount") or 0)
        self._devices = data.get("devices") or []
        self._server_version = str(data.get("serverVersion") or "")
        self._addresses_text = str(data.get("addressesText") or "")
        self._latest_summary = str(data.get("latestSummary") or "")
        self._download_sessions = data.get("downloadSessions") or []
        self._download_events = data.get("downloadEvents") or []
        self._download_summary = str(data.get("downloadSummary") or "暂无下载记录")
        self._can_manage = bool(data.get("canManage"))
        self._clients_summary = str(data.get("clientsSummary") or "")
        self._update_service_state()
        self._load_outbox_count()
        self._load_folder_sync_status()
        self.changed.emit()

    # ------------------------------------------------------------------ doctor
    @Slot()
    def run_doctor(self):
        if self.demo:
            self._apply_doctor(json.dumps([
                {
                    "title": "演示诊断",
                    "ok": True,
                    "detail": "演示模式：切到真实模式后会检查服务端、密钥、设备与端口",
                }
            ], ensure_ascii=False))
            return
        if self._doctor_running:
            return
        self._doctor_running = True
        self.changed.emit()
        threading.Thread(target=self._doctor_worker, name="qml-proto-doctor", daemon=True).start()

    def _doctor_worker(self):
        try:
            results = run_diagnostics(self._manager) if self._manager is not None else [
                {"title": "配置", "ok": False, "detail": "读取配置失败"}
            ]
        except Exception as exc:  # noqa: BLE001
            results = [{"title": "诊断异常", "ok": False, "detail": str(exc)}]
        self._doctorResult.emit(json.dumps(results, ensure_ascii=False))

    @Slot(str)
    def _apply_doctor(self, raw):
        self._doctor_running = False
        try:
            self._doctor_items = json.loads(raw)
        except (TypeError, ValueError):
            self._doctor_items = []
        failed = sum(1 for item in self._doctor_items if not item.get("ok"))
        self._doctor_summary = "全部检查通过" if failed == 0 else f"{failed} 项异常"
        self.changed.emit()

    # ------------------------------------------------------------------ services
    @Slot(str, bool)
    def set_service_enabled(self, service, enabled):
        if self._manager_arg is None or self.demo:
            self.toast.emit("需要从托盘打开新版界面才能控制服务进程")
            return
        if service not in ("server", "client"):
            return
        try:
            accepted = self._manager_arg.request_service_state(service, bool(enabled))
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"服务操作失败：{exc}")
            return
        if not accepted:
            self.toast.emit("服务正忙，请稍后再试")
            return
        self.toast.emit("已提交服务开关请求")
        self._update_service_state()
        self.changed.emit()
        QTimer.singleShot(800, self._deferred_service_sync)

    def _deferred_service_sync(self):
        self._update_service_state()
        self.changed.emit()

    def _requires_manager(self, message="需要从托盘打开新版界面才能执行此操作"):
        if self._manager_arg is None or self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作" if self.demo else message)
            return None
        return self._manager_arg

    @Slot()
    def fetch_shared_file(self):
        manager = self._requires_manager()
        if manager is None:
            return
        handler = getattr(manager, "file_handler", None)
        if handler is None:
            self.toast.emit("文件处理器未就绪")
            return
        threading.Thread(
            target=handler.fetch_file_with_progress,
            name="qml-fetch-shared-file",
            daemon=True,
        ).start()
        self.toast.emit("正在获取共享文件…")

    @Slot()
    def open_download_folder(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        path = Path(self._save_path or getattr(self._manager, "save_path", "") or BASE_DIR)
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.toast.emit(f"无法创建下载目录：{exc}")
            return
        ok, error = open_path(path, is_directory=True)
        if not ok:
            self.toast.emit(f"无法打开下载目录：{error}")

    @Slot()
    def restart_services(self):
        manager = self._requires_manager()
        if manager is None:
            return
        accepted = manager.restart_services_async()
        self.toast.emit("正在重启已启用服务" if accepted else "服务正忙，请稍后再试")
        QTimer.singleShot(900, self._deferred_service_sync)

    @Slot()
    def open_config_folder(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        config_dir = Path(BASE_DIR) / "config"
        try:
            config_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.toast.emit(f"无法创建配置目录：{exc}")
            return
        ok, error = open_path(config_dir, is_directory=True)
        if not ok:
            self.toast.emit(f"无法打开配置目录：{error}")

    @Slot()
    def quit_app(self):
        manager = self._requires_manager()
        if manager is None:
            return
        manager.quit_app()

    @Slot()
    def open_repository(self):
        ok, error = open_url(PROJECT_PAGE)
        if not ok:
            self.toast.emit(f"无法打开浏览器：{error}")

    @Slot(bool)
    def toggle_autostart(self, checked):
        if self.demo or self._manager is None:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        try:
            ok = self._manager.toggle_autostart(bool(checked))
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"开机启动设置失败：{exc}")
            return
        if not ok:
            self.toast.emit("开机启动设置失败")
            return
        self._auto_start = bool(checked)
        self.changed.emit()
        self.toast.emit("已开启开机后台启动" if checked else "已关闭开机启动")

    @Slot(str, str, result=bool)
    def cancel_download(self, file_id, client):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return False
        file_id = str(file_id or "").strip()
        if not file_id:
            return False
        try:
            resp = requests.post(
                f"http://127.0.0.1:{self._file_server_port}/downloads/cancel",
                headers={"key": self._key},
                json={"file_id": file_id, "client": str(client or "")},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            self.toast.emit(f"取消失败：{exc}")
            return False
        if resp.status_code != 200:
            self.toast.emit(f"取消失败：HTTP {resp.status_code}")
            return False
        message = ""
        try:
            body = resp.json()
            if isinstance(body, dict):
                message = str(body.get("message") or "")
        except ValueError:
            pass
        self.toast.emit(message or "已取消")
        self.refresh()
        return True

    @Slot(bool, bool, bool, str, result=bool)
    def save_notification_settings(self, text_sync, file_sync, client_online, online_frequency):
        values = {
            "text_sync": bool(text_sync),
            "file_sync": bool(file_sync),
            "client_online": bool(client_online),
            "online_frequency": str(online_frequency or "always"),
        }
        normalized = notification_policy.normalize_settings(values)
        if not self.demo:
            try:
                normalized = notification_policy.save_settings(normalized)
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(f"保存通知设置失败：{exc}")
                return False
        self._notify_text_sync = normalized["text_sync"]
        self._notify_file_sync = normalized["file_sync"]
        self._notify_client_online = normalized["client_online"]
        self._notify_online_frequency = normalized["online_frequency"]
        self.changed.emit()
        self.toast.emit("通知设置已保存")
        return True

    @Slot(int, int, int, int, int, result=bool)
    def save_cleanup_settings(
        self, history_count, history_days, logs_days, downloads_count, downloads_days
    ):
        values = {
            "history_keep_count": history_count,
            "history_keep_days": history_days,
            "logs_keep_days": logs_days,
            "downloads_keep_count": downloads_count,
            "downloads_keep_days": downloads_days,
        }
        normalized = cleanup_policy.normalize_settings(values)
        if not self.demo:
            try:
                normalized = cleanup_policy.save_settings(normalized)
            except Exception as exc:  # noqa: BLE001
                self.toast.emit(f"保存清理设置失败：{exc}")
                return False
            try:
                cleanup_policy.run_auto_log_cleanup()
            except Exception:  # noqa: BLE001
                pass
            try:
                requests.post(
                    f"{self._api_base()}/history/prune",
                    headers={"key": self._key},
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException:
                pass
        self._cleanup_history_count = normalized["history_keep_count"]
        self._cleanup_history_days = normalized["history_keep_days"]
        self._cleanup_logs_days = normalized["logs_keep_days"]
        self._cleanup_downloads_count = normalized["downloads_keep_count"]
        self._cleanup_downloads_days = normalized["downloads_keep_days"]
        self.changed.emit()
        self.toast.emit("清理设置已保存")
        if not self.demo:
            self.refresh()
        return True

    @Slot()
    def clear_downloads(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        try:
            resp = requests.post(
                f"http://127.0.0.1:{self._file_server_port}/downloads/clear",
                headers={"key": self._key},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            self.toast.emit(f"清空下载记录失败：{exc}")
            return
        if resp.status_code != 200:
            self.toast.emit(f"清空下载记录失败：HTTP {resp.status_code}")
            return
        self.toast.emit("已清空下载记录")
        self.refresh()

    @Slot()
    def clear_logs(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        try:
            cleared = cleanup_policy.clear_logs()
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"清空日志失败：{exc}")
            return
        self.load_log(self._log_source)
        self.toast.emit(f"已清空 {cleared} 个日志文件")

    @Slot()
    def clear_history(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行此操作")
            return
        try:
            resp = requests.post(
                f"{self._api_base()}/history/clear",
                headers={"key": self._key},
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            self.toast.emit(f"清空历史失败：{exc}")
            return
        if resp.status_code != 200:
            self.toast.emit(f"清空历史失败：HTTP {resp.status_code}")
            return
        self._history_query_items = []
        self._history_query_total = 0
        self._history_error = ""
        self._history_token += 1
        self._history_query_loading = False
        self.changed.emit()
        self.toast.emit("已清空同步历史")
        self.refresh()

    # ------------------------------------------------------------------ history query
    @Slot(str, str, int)
    def query_history(self, query="", kind="", offset=0):
        query = str(query or "").strip()
        kind = str(kind or "").strip()
        try:
            offset = max(0, int(offset))
        except (TypeError, ValueError):
            offset = 0
        offset = min(offset, HISTORY_MAX_RECORDS)
        self._history_token += 1
        token = self._history_token
        self._history_query_loading = True
        self._history_error = ""
        self.changed.emit()
        if self.demo:
            self._history_demo_result(token, query, kind, offset)
            return
        threading.Thread(
            target=self._history_worker,
            args=(query, kind, offset, token),
            name="qml-history-query",
            daemon=True,
        ).start()

    def _history_demo_result(self, token, query, kind, offset):
        keyword = query.lower()
        wanted_kind = kind.lower()
        matched = []
        for item in self._history_items:
            if wanted_kind and str(item.get("type", "")).lower() != wanted_kind:
                continue
            if keyword:
                haystack = " ".join(
                    str(item.get(field, ""))
                    for field in ("preview", "source", "content", "meta")
                ).lower()
                if keyword not in haystack:
                    continue
            matched.append(item)
        page = matched[offset:offset + HISTORY_PAGE_SIZE]
        self._apply_history_result(json.dumps({
            "token": token,
            "offset": offset,
            "total": len(matched),
            "items": page,
            "error": "",
        }, ensure_ascii=False))

    def _history_worker(self, query, kind, offset, token):
        payload = {
            "token": token,
            "offset": offset,
            "total": 0,
            "items": [],
            "error": "",
        }
        try:
            resp = requests.get(
                f"{self._api_base()}/history",
                headers={"key": self._key},
                params={
                    "q": query,
                    "type": kind,
                    "limit": HISTORY_PAGE_SIZE,
                    "offset": offset,
                },
                timeout=REQUEST_TIMEOUT,
            )
            if resp.status_code == 403:
                payload["error"] = "密钥不匹配"
            elif resp.status_code != 200:
                payload["error"] = f"服务端返回 HTTP {resp.status_code}"
            else:
                data = resp.json()
                if not isinstance(data, dict) or data.get("status") != "ok":
                    payload["error"] = "响应格式异常"
                else:
                    payload["total"] = int(data.get("total") or 0)
                    payload["items"] = [
                        _normalize_history(entry)
                        for entry in (data.get("items") or [])
                        if isinstance(entry, dict)
                    ]
        except requests.RequestException as exc:
            payload["error"] = f"无法连接服务端：{exc}"
        except (TypeError, ValueError):
            payload["error"] = "响应解析失败"
        self._historyResult.emit(json.dumps(payload, ensure_ascii=False))

    @Slot(str)
    def _apply_history_result(self, raw):
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            return
        if int(data.get("token") or 0) != self._history_token:
            return
        self._history_query_loading = False
        error = str(data.get("error") or "")
        offset = int(data.get("offset") or 0)
        if error:
            self._history_error = error
            if offset == 0:
                self._history_query_items = []
                self._history_query_total = 0
            self.changed.emit()
            return
        items = data.get("items") or []
        if offset == 0:
            self._history_query_items = items
        else:
            self._history_query_items = list(self._history_query_items) + items
        self._history_query_total = int(
            data.get("total") or len(self._history_query_items)
        )
        self.changed.emit()

    # ------------------------------------------------------------------ updates
    @Slot()
    def check_updates(self):
        if self._update_checking or self._update_state in ("downloading", "cancelling"):
            return
        if self.demo:
            self._update_message = f"演示模式：已是最新版本 v{APP_VERSION}"
            self._update_has_update = False
            self._update_state = "idle"
            self.changed.emit()
            self.toast.emit("演示模式：已是最新版本")
            return
        self._update_checking = True
        self._update_state = "checking"
        self._update_message = "正在检查更新…"
        self.changed.emit()
        threading.Thread(
            target=self._update_worker, name="qml-update-check", daemon=True
        ).start()

    def _update_source_object(self):
        return UpdateSource(
            mode=self._update_source,
            mirror_prefix=self._update_mirror_prefix,
            proxy=self._update_proxy,
        )

    def _update_worker(self):
        try:
            result = check_for_update(source=self._update_source_object())
            payload = {
                "error": result.error or "",
                "has_update": bool(result.has_update),
                "latest": result.latest_version or "",
                "current": result.current_version or APP_VERSION,
                "download_url": result.download_url or "",
            }
        except Exception as exc:  # noqa: BLE001
            payload = {"error": str(exc), "has_update": False, "latest": "",
                       "current": APP_VERSION, "download_url": ""}
        self._updateResult.emit(json.dumps(payload, ensure_ascii=False))

    @Slot(str)
    def _apply_update_result(self, raw):
        self._update_checking = False
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            data = {"error": "响应解析失败"}
        error = str(data.get("error") or "")
        latest = str(data.get("latest") or "")
        download_url = str(data.get("download_url") or "")
        self._update_latest_version = latest
        self._update_download_url = download_url
        if error:
            self._update_state = "idle"
            self._update_message = f"检查更新失败：{error}"
            self._update_has_update = False
        elif data.get("has_update") and download_url and is_self_update_available():
            self._update_state = "available"
            self._update_has_update = True
            self._update_message = f"发现新版本 v{latest}（当前 v{data.get('current')}）"
        elif data.get("has_update") and not is_self_update_available():
            self._update_state = "idle"
            self._update_has_update = False
            self._update_message = (
                f"发现新版本 v{latest}，当前为源码运行，请前往 Releases 下载"
            )
        elif data.get("has_update"):
            self._update_state = "idle"
            self._update_has_update = False
            self._update_message = f"发现新版本 v{latest}，但未找到 Windows 安装包"
        else:
            self._update_state = "idle"
            self._update_has_update = False
            self._update_message = (
                f"已是最新版本 v{data.get('current') or APP_VERSION}"
            )
        self.changed.emit()
        self.toast.emit(self._update_message)

    @Slot()
    def primary_update_action(self):
        if self._update_state == "available":
            self.start_update_download()
        elif self._update_state == "downloading":
            self.cancel_update()
        elif self._update_state == "ready":
            self.apply_update()
        elif self._update_state not in ("checking", "cancelling"):
            self.check_updates()

    @Slot()
    def start_update_download(self):
        if self.demo or not self._update_download_url:
            self.toast.emit("演示模式：仅展示界面，不执行更新下载")
            return
        if self._update_state != "available":
            return
        self._update_state = "downloading"
        self._update_progress = 0
        self._update_cancel_event = threading.Event()
        self._update_message = f"正在下载更新 v{self._update_latest_version}…"
        self.changed.emit()
        threading.Thread(
            target=self._update_download_worker, name="qml-update-download", daemon=True
        ).start()

    def _update_download_worker(self):
        work_dir = Path(tempfile.mkdtemp(prefix="syncclipboard_update_"))
        cancel_event = self._update_cancel_event
        last_percent = [-1]

        def progress(downloaded, total):
            if not total:
                return
            percent = int(downloaded * 100 / total)
            if percent != last_percent[0]:
                last_percent[0] = percent
                self._updateProgress.emit(percent)

        try:
            zip_path = work_dir / "update.zip"
            download_file(
                self._update_download_url,
                zip_path,
                progress=progress,
                source=self._update_source_object(),
                cancel_event=cancel_event,
            )
            payload = extract_package(zip_path, work_dir / "payload")
        except UpdateCancelled:
            shutil.rmtree(work_dir, ignore_errors=True)
            self._updateFlowResult.emit(json.dumps({"status": "cancelled"}))
            return
        except Exception as exc:  # noqa: BLE001
            shutil.rmtree(work_dir, ignore_errors=True)
            self._updateFlowResult.emit(
                json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False)
            )
            return
        self._updateFlowResult.emit(
            json.dumps({
                "status": "ready",
                "payload": str(payload),
                "work_dir": str(work_dir),
            }, ensure_ascii=False)
        )

    @Slot(int)
    def _apply_update_progress(self, percent):
        if self._update_state not in ("downloading", "cancelling"):
            return
        self._update_progress = max(0, min(100, int(percent)))
        self._update_message = f"正在下载更新… {self._update_progress}%"
        self.changed.emit()

    @Slot(str)
    def _apply_update_flow(self, raw):
        try:
            data = json.loads(raw)
        except (TypeError, ValueError):
            data = {"status": "error", "message": "更新响应解析失败"}
        status = data.get("status")
        if status == "cancelled":
            self._update_state = "available"
            self._update_progress = 0
            self._update_message = "已取消下载，临时文件已清理；可重新下载"
            self.changed.emit()
            self.toast.emit(self._update_message)
        elif status == "ready":
            self._update_state = "ready"
            self._update_progress = 100
            self._update_pending_payload = data.get("payload")
            self._update_work_dir = data.get("work_dir")
            self._update_message = (
                f"更新 v{self._update_latest_version} 已就绪，重启后生效"
            )
            self.changed.emit()
            self.toast.emit(self._update_message)
        else:
            self._update_state = "idle"
            self._update_progress = 0
            self._update_message = f"更新失败：{data.get('message') or '未知错误'}"
            self.changed.emit()
            self.toast.emit(self._update_message)

    @Slot()
    def cancel_update(self):
        if self._update_state not in ("downloading", "cancelling"):
            return
        event = self._update_cancel_event
        if event is None or event.is_set():
            return
        event.set()
        self._update_state = "cancelling"
        self._update_message = "正在取消下载…"
        self.changed.emit()

    @Slot()
    def apply_update(self):
        if self.demo:
            self.toast.emit("演示模式：仅展示界面，不执行更新")
            return
        if self._update_state != "ready":
            return
        if not is_self_update_available():
            self.toast.emit("源码运行不支持自动更新，请前往 Releases 下载")
            return
        try:
            app_dir = resolve_app_dir()
            ensure_writable(app_dir)
            launch_updater(
                app_dir, self._update_pending_payload, self._update_work_dir
            )
        except UpdateError as exc:
            self._update_state = "idle"
            self._update_message = f"更新失败：{exc}"
            self.changed.emit()
            self.toast.emit(self._update_message)
            return
        self._update_message = "正在重启以完成更新…"
        self.changed.emit()
        if self._manager_arg is not None:
            self._manager_arg.quit_app()
        else:
            from PySide6.QtGui import QGuiApplication

            app = QGuiApplication.instance()
            if app is not None:
                app.quit()

    # ------------------------------------------------------------------ clients
    def _api_base(self):
        host = str(self._server_host or "").strip()
        if host.lower() in {"127.0.0.1", "localhost", "::1", "[::1]", ""}:
            host = "127.0.0.1"
        return f"http://{host}:{self._server_port}"

    def _client_action(self, path, payload, ok_message, fail_prefix):
        if self.demo:
            self.toast.emit("演示模式：不会修改服务端名单")
            return False
        if self._manager is None:
            self.toast.emit("配置未加载，无法管理客户端")
            return False
        try:
            resp = requests.post(
                f"{self._api_base()}{path}",
                headers={"key": self._key},
                json=payload,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            self.toast.emit(f"{fail_prefix}：{exc}")
            return False
        if resp.status_code == 200:
            self.toast.emit(ok_message)
            self.refresh()
            return True
        message = ""
        try:
            body = resp.json()
            if isinstance(body, dict):
                message = str(body.get("message") or "")
        except ValueError:
            pass
        self.toast.emit(f"{fail_prefix}：{message or f'HTTP {resp.status_code}'}")
        return False

    @Slot(str, result=bool)
    def remove_client(self, name):
        name = str(name or "").strip()
        if not name:
            return False
        return self._client_action(
            "/clients/delete",
            {"local_name": name},
            f"已移除「{name}」；设备再连上会自动登记回来",
            "移除失败",
        )

    @Slot(str, bool, result=bool)
    def set_blacklist(self, name, block):
        name = str(name or "").strip()
        if not name:
            return False
        return self._client_action(
            "/clients/blacklist",
            {"local_name": name, "block": bool(block)},
            f"已将「{name}」加入黑名单" if block else f"已解除「{name}」黑名单",
            "操作失败",
        )

    # ------------------------------------------------------------------ logs
    @Slot(str)
    def load_log(self, source="server"):
        source = str(source or DEFAULT_SOURCE)
        if source not in LOG_SOURCES:
            source = DEFAULT_SOURCE
        snapshot = read_log(source)
        self._log_source = source
        if not snapshot.ok:
            self._log_text = snapshot.error
            self._log_summary = snapshot.error
        elif not snapshot.text.strip():
            self._log_text = "（日志文件为空）"
            self._log_summary = (
                f"{snapshot.title} · 0 行 · {snapshot.path.name}"
                + ("（内容过大，仅显示末尾）" if snapshot.truncated else "")
            )
        else:
            self._log_text = snapshot.text
            self._log_summary = (
                f"{snapshot.title} · {snapshot.line_count} 行 · {snapshot.path.name}"
                + ("（内容过大，仅显示末尾）" if snapshot.truncated else "")
            )
        self.changed.emit()

    @Slot()
    def copy_log(self):
        from PySide6.QtGui import QGuiApplication

        text = self._log_text or ""
        if not text.strip():
            self.toast.emit("当前没有可复制的日志")
            return
        clip = QGuiApplication.clipboard()
        if clip is None:
            self.toast.emit("当前环境无法访问剪贴板")
            return
        clip.setText(text)
        self.toast.emit(f"已复制全部日志（{len(text.splitlines())} 行）")

    # ------------------------------------------------------------------ validation
    @Slot(str, str, str, str, str, str, result=str)
    def validate_connection_fields(self, host, port, name, file_port, key, save_path):
        try:
            validate_client_settings(
                host, port, name, file_port, key, save_path,
                text_sync_mode=self._text_mode,
                file_sync_mode=self._file_mode,
            )
        except ValueError as exc:
            return str(exc)
        return ""

    @Slot(str, str, str, result=str)
    def validate_update_source_fields(self, mode, mirror_prefix, proxy):
        try:
            validate_client_settings(
                self._server_host, str(self._server_port), self._local_name,
                str(self._file_server_port), self._key, self._save_path,
                update_source=mode, update_mirror_prefix=mirror_prefix,
                update_proxy=proxy,
            )
        except ValueError as exc:
            return str(exc)
        return ""

    @Slot(result=str)
    def choose_save_path(self):
        if self.demo:
            self.toast.emit("演示模式：不打开目录选择器")
            return ""
        from PySide6.QtWidgets import QFileDialog

        start = self._save_path or str(Path.home())
        try:
            path = QFileDialog.getExistingDirectory(None, "选择文件保存目录", start)
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"无法打开目录选择器：{exc}")
            return ""
        return str(path or "")

    # ------------------------------------------------------------------ actions
    @Slot(str)
    def copy_text(self, text):
        from PySide6.QtGui import QGuiApplication

        clip = QGuiApplication.clipboard()
        if clip is not None and text:
            clip.setText(str(text))
            self.toast.emit("已复制到剪贴板")

    @Slot(str)
    def preview_text_mode(self, mode):
        self._text_mode = str(mode or "both")
        self._sync_dirty = True
        self.changed.emit()
        self.toast.emit("同步模式已修改，点「保存并应用」后生效")

    @Slot(str)
    def preview_file_mode(self, mode):
        self._file_mode = str(mode or "both")
        self._sync_dirty = True
        self.changed.emit()
        self.toast.emit("同步模式已修改，点「保存并应用」后生效")

    @Slot(str)
    def preview_appearance(self, mode):
        mode = str(mode or "System")
        if mode not in ("System", "Light", "Dark"):
            mode = "System"
        self._appearance_mode = mode
        if mode == "Dark":
            self._dark = True
        elif mode == "Light":
            self._dark = False
        else:
            self._dark = system_prefers_dark()
        if self._manager is not None and not self.demo:
            self._manager.appearance_mode = mode
            if not self._manager.save_state():
                self.toast.emit("外观偏好保存失败")
        self.changed.emit()

    def _persist_settings(self, host, port, name, file_port, key, save_path,
                          text_mode, file_mode, sync_overrides=None,
                          update_overrides=None):
        if self.demo or self._manager is None:
            self.toast.emit("演示模式：未写入配置")
            return False
        manager = self._manager
        sync_overrides = sync_overrides or {}
        update_overrides = update_overrides or {}
        try:
            values = validate_client_settings(
                host, port, name, file_port, key, save_path,
                text_sync_mode=text_mode,
                file_sync_mode=file_mode,
                folder_sync_enabled=sync_overrides.get(
                    "folder_sync_enabled", getattr(manager, "folder_sync_enabled", True)
                ),
                folder_zip_confirm_gb=sync_overrides.get(
                    "folder_zip_confirm_gb", getattr(manager, "folder_zip_confirm_gb", 10)
                ),
                folder_file_count_confirm=sync_overrides.get(
                    "folder_file_count_confirm",
                    getattr(manager, "folder_file_count_confirm", 3000),
                ),
                file_share_ttl_minutes=sync_overrides.get(
                    "file_share_ttl_minutes", getattr(manager, "file_share_ttl_minutes", 30)
                ),
                share_download_limit=sync_overrides.get(
                    "share_download_limit", getattr(manager, "share_download_limit", 1)
                ),
                folder_confirm_timeout_seconds=sync_overrides.get(
                    "folder_confirm_timeout_seconds",
                    getattr(manager, "folder_confirm_timeout_seconds", 15),
                ),
                notify_remote_push=sync_overrides.get(
                    "notify_remote_push", getattr(manager, "notify_remote_push", True)
                ),
                update_source=update_overrides.get(
                    "update_source", getattr(manager, "update_source", "direct")
                ),
                update_mirror_prefix=update_overrides.get(
                    "update_mirror_prefix", getattr(manager, "update_mirror_prefix", "")
                ),
                update_proxy=update_overrides.get(
                    "update_proxy", getattr(manager, "update_proxy", "")
                ),
            )
        except ValueError as exc:
            self.toast.emit(f"保存失败：{exc}")
            return False
        previous_ttl = getattr(manager, "file_share_ttl_minutes", None)
        previous_key = getattr(manager, "key", "")
        if not manager.update_client_config(values):
            self.toast.emit("配置保存失败，请查看日志")
            return False
        if previous_ttl != values["file_share_ttl_minutes"]:
            manager.apply_file_share_ttl_to_server_config()
        host_text = values["server_host"]
        is_local = host_text.strip().lower() in {"127.0.0.1", "localhost", "::1", "[::1]"}
        server_running = bool(getattr(manager, "server_running", False))
        if previous_key != values["key"] and (is_local or server_running):
            manager.apply_key_to_server_config()
        self._server_host = values["server_host"]
        self._server_port = values["server_port"]
        self._local_name = values["local_name"]
        self._file_server_port = values["file_server_port"]
        self._key = values["key"]
        self._save_path = values["save_path"]
        self._text_mode = values["text_sync_mode"]
        self._file_mode = values["file_sync_mode"]
        self._folder_enabled = values["folder_sync_enabled"]
        self._folder_zip_gb = _num_text(values["folder_zip_confirm_gb"])
        self._folder_file_count = _num_text(values["folder_file_count_confirm"])
        self._folder_confirm_timeout = _num_text(values["folder_confirm_timeout_seconds"])
        self._file_ttl_minutes = _num_text(values["file_share_ttl_minutes"])
        self._share_download_limit = _num_text(values["share_download_limit"])
        self._notify_remote_push = values["notify_remote_push"]
        self._update_source = values["update_source"]
        self._update_mirror_prefix = values["update_mirror_prefix"]
        self._update_proxy = values["update_proxy"]
        self._prepare_pairing()
        restart_message = "配置已保存，重启服务后生效"
        if self._manager_arg is not None:
            try:
                state = self._manager_arg.get_service_state()
            except Exception:  # noqa: BLE001
                state = {}
            needs_restart = previous_ttl != values["file_share_ttl_minutes"] or (
                previous_key != values["key"] and (is_local or server_running)
            )
            if needs_restart and state.get("server_enabled"):
                if self._manager_arg.restart_services_async():
                    restart_message = "配置已保存，正在重启服务…"
            elif state.get("client_enabled"):
                if self._manager_arg.restart_client_async():
                    restart_message = "配置已保存，正在重启客户端…"
        self._sync_dirty = False
        self._update_service_state()
        self.changed.emit()
        self.toast.emit(restart_message)
        self.refresh()
        return True

    @Slot(str, str, str, str, str, str, str, str, result=bool)
    def save_connection(self, host, port, name, file_port, key, save_path,
                        text_mode, file_mode):
        return self._persist_settings(
            host, port, name, file_port, key, save_path, text_mode, file_mode
        )

    @Slot(str, str, bool, str, str, str, str, str, bool, result=bool)
    def save_sync_settings(self, text_mode, file_mode, folder_enabled,
                           folder_gb, folder_count, confirm_timeout,
                           ttl_minutes, download_limit, notify_push):
        overrides = {
            "folder_sync_enabled": bool(folder_enabled),
            "folder_zip_confirm_gb": folder_gb,
            "folder_file_count_confirm": folder_count,
            "folder_confirm_timeout_seconds": confirm_timeout,
            "file_share_ttl_minutes": ttl_minutes,
            "share_download_limit": download_limit,
            "notify_remote_push": bool(notify_push),
        }
        return self._persist_settings(
            self._server_host, str(self._server_port), self._local_name,
            str(self._file_server_port), self._key, self._save_path,
            text_mode, file_mode, overrides,
        )

    @Slot(str, str, str, result=bool)
    def save_update_source(self, mode, mirror_prefix, proxy):
        overrides = {
            "update_source": str(mode or "direct"),
            "update_mirror_prefix": str(mirror_prefix or ""),
            "update_proxy": str(proxy or ""),
        }
        return self._persist_settings(
            self._server_host, str(self._server_port), self._local_name,
            str(self._file_server_port), self._key, self._save_path,
            self._text_mode, self._file_mode, None, overrides,
        )

    # ------------------------------------------------------------------ 持续同步目录
    @Slot(result=str)
    def choose_folder_sync_directory(self):
        if self.demo:
            self.toast.emit("演示模式：不打开目录选择器")
            return ""
        from PySide6.QtWidgets import QFileDialog

        start = str(Path.home())
        try:
            path = QFileDialog.getExistingDirectory(None, "选择要持续同步的本地目录", start)
        except Exception as exc:  # noqa: BLE001
            self.toast.emit(f"无法打开目录选择器：{exc}")
            return ""
        return str(path or "")

    @Slot(str, str, result=bool)
    def create_folder_sync(self, name, path):
        folder_path = str(path or "").strip()
        if not folder_path or not Path(folder_path).is_dir():
            self.toast.emit("请选择一个存在的本地目录")
            return False
        folder_name = str(name or "").strip() or Path(folder_path).name or "同步目录"
        if self.demo:
            self.toast.emit("演示模式：未创建同步目录")
            return False
        try:
            resp = requests.post(
                f"{self._server_base_url()}/folder_sync/create",
                json={"name": folder_name, "device": self._local_name},
                headers={"key": self._key},
                timeout=(2, 5),
            )
        except requests.RequestException as exc:
            self.toast.emit(f"连接服务端失败：{exc}")
            return False
        if resp.status_code != 200:
            self.toast.emit(f"创建同步目录失败（HTTP {resp.status_code}）")
            return False
        try:
            data = resp.json()
        except ValueError:
            self.toast.emit("服务端返回格式异常")
            return False
        folder_id = str(data.get("folder_id") or "")
        if data.get("status") != "ok" or not is_valid_folder_id(folder_id):
            self.toast.emit("服务端未返回有效的同步目录 ID")
            return False
        interval = int(getattr(self._manager, "folder_sync_interval_seconds", 15) or 15)
        updated = list(self._synced_folders)
        policy = data.get("policy") if isinstance(data.get("policy"), dict) else {}
        updated.append({
            "folder_id": folder_id,
            "name": folder_name,
            "path": folder_path,
            "enabled": True,
            "sync_deletes": False,
            "direction": "both",
            "interval_seconds": interval,
            "allowed_mode": str(policy.get("mode") or "all"),
            "allowed_devices": list(policy.get("devices") or []),
        })
        return self._apply_synced_folders(
            updated, f"已创建并加入同步目录，ID：{folder_id}"
        )

    @Slot(str, str, result=bool)
    def join_folder_sync(self, folder_id, path):
        folder_id = str(folder_id or "").strip()
        folder_path = str(path or "").strip()
        if not is_valid_folder_id(folder_id):
            self.toast.emit("同步目录 ID 格式不正确")
            return False
        if not folder_path or not Path(folder_path).is_dir():
            self.toast.emit("请选择一个存在的本地目录")
            return False
        if any(item.get("folder_id") == folder_id for item in self._synced_folders):
            self.toast.emit("该同步目录已经加入")
            return False
        if self.demo:
            self.toast.emit("演示模式：未加入同步目录")
            return False
        try:
            resp = requests.get(
                f"{self._server_base_url()}/folder_sync/manifest/{folder_id}",
                headers={"key": self._key},
                params={"device": self._local_name},
                timeout=(2, 5),
            )
        except requests.RequestException as exc:
            self.toast.emit(f"连接服务端失败：{exc}")
            return False
        if resp.status_code == 404:
            self.toast.emit("服务端不存在该同步目录")
            return False
        if resp.status_code != 200:
            self.toast.emit(f"查询同步目录失败（HTTP {resp.status_code}）")
            return False
        try:
            data = resp.json()
        except ValueError:
            self.toast.emit("服务端返回格式异常")
            return False
        if data.get("status") != "ok":
            self.toast.emit("同步目录信息异常")
            return False
        name = str(data.get("name") or Path(folder_path).name or folder_id)
        interval = int(getattr(self._manager, "folder_sync_interval_seconds", 15) or 15)
        updated = list(self._synced_folders)
        policy = data.get("policy") if isinstance(data.get("policy"), dict) else {}
        updated.append({
            "folder_id": folder_id,
            "name": name,
            "path": folder_path,
            "enabled": True,
            "sync_deletes": False,
            "direction": "both",
            "interval_seconds": interval,
            "allowed_mode": str(policy.get("mode") or "all"),
            "allowed_devices": list(policy.get("devices") or []),
        })
        return self._apply_synced_folders(updated, f"已加入同步目录「{name}」")

    @Slot(str, result=bool)
    def remove_folder_sync(self, folder_id):
        folder_id = str(folder_id or "").strip()
        updated = [item for item in self._synced_folders
                   if item.get("folder_id") != folder_id]
        if len(updated) == len(self._synced_folders):
            return False
        deleted_remote = False
        if not self.demo and folder_id:
            try:
                resp = requests.delete(
                    f"{self._server_base_url()}/folder_sync/folders/{folder_id}",
                    headers={"key": self._key},
                    timeout=(2, 5),
                )
                deleted_remote = resp.status_code in (200, 404)
            except requests.RequestException:
                deleted_remote = False
        message = (
            "已移除同步目录并删除服务端目录（本地文件保留）"
            if deleted_remote
            else "已移除同步目录（本地文件保留；服务端目录未删除）"
        )
        return self._apply_synced_folders(updated, message)

    @Slot(result=bool)
    def clear_folder_sync_history(self):
        root = Path(BASE_DIR) / "latest" / "folder_sync" / "history"
        removed = 0
        try:
            if root.is_dir():
                for path in root.glob("*.json"):
                    try:
                        path.unlink()
                        removed += 1
                    except OSError:
                        continue
        except OSError:
            removed = 0
        self._folder_sync_history = []
        self.changed.emit()
        self.toast.emit(
            f"已清空同步记录（{removed} 个目录）" if removed else "同步记录已是空的"
        )
        return True

    @Slot(str, int, result=bool)
    def set_folder_sync_interval(self, folder_id, seconds):
        folder_id = str(folder_id or "").strip()
        try:
            value = int(seconds)
        except (TypeError, ValueError):
            return False
        value = max(5, min(3600, value))
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["interval_seconds"] = value
                found = True
            updated.append(row)
        if not found:
            return False
        return self._apply_synced_folders(
            updated, f"同步周期已设为 {self._format_interval(value)}"
        )

    @Slot(str, str, result=bool)
    def set_folder_sync_mode(self, folder_id, mode):
        folder_id = str(folder_id or "").strip()
        mode = str(mode or "").strip()
        spec = FOLDER_SYNC_MODE_SPECS.get(mode)
        if spec is None:
            return False
        direction, sync_deletes = spec
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["direction"] = direction
                row["sync_deletes"] = bool(sync_deletes)
                found = True
            updated.append(row)
        if not found:
            return False
        label = FOLDER_SYNC_MODE_LABELS.get(mode, mode)
        return self._apply_synced_folders(updated, f"同步模式已设为：{label}")

    @Slot(str, str, "QVariantList", result=bool)
    def set_folder_sync_policy(self, folder_id, mode, devices):
        folder_id = str(folder_id or "").strip()
        mode = str(mode or "all").strip().lower()
        if mode not in ("all", "allow", "deny"):
            return False
        cleaned = []
        for item in (devices or []):
            name = str(item or "").strip()[:80]
            if name and name not in cleaned:
                cleaned.append(name)
        if self.demo:
            self.toast.emit("演示模式：未修改目录设备策略")
            return False
        try:
            resp = requests.put(
                f"{self._server_base_url()}/folder_sync/folders/{folder_id}/policy",
                headers={"key": self._key},
                json={"mode": mode, "devices": [] if mode == "all" else cleaned},
                timeout=(2, 5),
            )
        except requests.RequestException as exc:
            self.toast.emit(f"修改设备策略失败：{exc}")
            return False
        if resp.status_code != 200:
            self.toast.emit(f"修改设备策略失败（HTTP {resp.status_code}）")
            return False
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["allowed_mode"] = mode
                row["allowed_devices"] = [] if mode == "all" else cleaned
                found = True
            updated.append(row)
        if not found:
            return False
        label = {
            "all": "全部设备可访问",
            "allow": f"仅允许 {len(cleaned)} 台设备",
            "deny": f"禁止 {len(cleaned)} 台设备",
        }[mode]
        return self._apply_synced_folders(updated, f"目录设备策略已更新：{label}")

    @Slot(str, bool, result=bool)
    def toggle_folder_sync(self, folder_id, enabled):
        folder_id = str(folder_id or "").strip()
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["enabled"] = bool(enabled)
                found = True
            updated.append(row)
        if not found:
            return False
        return self._apply_synced_folders(
            updated, "同步目录已启用" if enabled else "同步目录已暂停"
        )

    @Slot(str, bool, result=bool)
    def set_folder_sync_deletes(self, folder_id, enabled):
        folder_id = str(folder_id or "").strip()
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["sync_deletes"] = bool(enabled)
                found = True
            updated.append(row)
        if not found:
            return False
        return self._apply_synced_folders(
            updated, "删除传播已开启" if enabled else "删除不传播"
        )

    @Slot(str, str, result=bool)
    def set_folder_sync_direction(self, folder_id, direction):
        folder_id = str(folder_id or "").strip()
        direction = str(direction or "").strip().lower()
        if direction not in ("both", "upload", "download"):
            return False
        updated = []
        found = False
        for item in self._synced_folders:
            row = dict(item)
            if row.get("folder_id") == folder_id:
                row["direction"] = direction
                found = True
            updated.append(row)
        if not found:
            return False
        labels = {"both": "双向同步", "upload": "仅上传", "download": "仅下载"}
        return self._apply_synced_folders(
            updated, f"同步方向已设为{labels[direction]}"
        )

    @Slot(str, result=bool)
    def sync_folder_now(self, folder_id):
        folder_id = str(folder_id or "").strip()
        if not is_valid_folder_id(folder_id):
            return False
        if self.demo:
            self.toast.emit("演示模式：未触发同步")
            return False
        if not any(item.get("folder_id") == folder_id for item in self._synced_folders):
            return False
        trigger_dir = Path(BASE_DIR) / "latest" / "folder_sync" / "trigger"
        try:
            trigger_dir.mkdir(parents=True, exist_ok=True)
            (trigger_dir / folder_id).write_text("1", encoding="utf-8")
        except OSError as exc:
            self.toast.emit(f"触发同步失败：{exc}")
            return False
        self.toast.emit("已请求立即同步")
        return True

    @Slot(str, result=bool)
    def open_folder_sync_path(self, folder_id):
        folder_id = str(folder_id or "").strip()
        for item in self._synced_folders:
            if item.get("folder_id") == folder_id:
                return open_path(item.get("path") or "")
        return False

    # ------------------------------------------------------------------ properties
    def _prop(self, name, getter_type, attr):
        return Property(getter_type, lambda: getattr(self, attr), notify=self.changed)

    dark = Property(bool, lambda self: self._dark, notify=changed)
    appearanceMode = Property(str, lambda self: self._appearance_mode, notify=changed)
    statusText = Property(str, lambda self: self._status_text, notify=changed)
    online = Property(bool, lambda self: self._online, notify=changed)
    serverAlive = Property(bool, lambda self: self._server_alive, notify=changed)
    fileAlive = Property(bool, lambda self: self._file_alive, notify=changed)
    managed = Property(
        bool, lambda self: self._manager_arg is not None and not self.demo, notify=changed
    )
    serverEnabled = Property(
        bool, lambda self: bool(self._service_state.get("server_enabled")), notify=changed
    )
    clientEnabled = Property(
        bool, lambda self: bool(self._service_state.get("client_enabled")), notify=changed
    )
    serverRunning = Property(
        bool,
        lambda self: bool(self._service_state.get("server_alive"))
        if self._manager_arg is not None and not self.demo
        else self._server_alive,
        notify=changed,
    )
    clientRunning = Property(
        bool,
        lambda self: bool(self._service_state.get("client_alive"))
        if self._manager_arg is not None and not self.demo
        else self._online,
        notify=changed,
    )
    busy = Property(
        bool, lambda self: bool(self._service_state.get("busy")), notify=changed
    )
    historyItems = Property("QVariantList", lambda self: self._history_items, notify=changed)
    historyCount = Property(int, lambda self: self._history_count, notify=changed)
    historyResults = Property(
        "QVariantList", lambda self: self._history_query_items, notify=changed
    )
    historyResultsTotal = Property(
        int, lambda self: self._history_query_total, notify=changed
    )
    historyResultsLoading = Property(
        bool, lambda self: self._history_query_loading, notify=changed
    )
    historyError = Property(str, lambda self: self._history_error, notify=changed)
    devices = Property("QVariantList", lambda self: self._devices, notify=changed)
    outboxCount = Property(int, lambda self: self._outbox_count, notify=changed)
    localName = Property(str, lambda self: self._local_name, notify=changed)
    serverHost = Property(str, lambda self: self._server_host, notify=changed)
    serverPort = Property(int, lambda self: self._server_port, notify=changed)
    fileServerPort = Property(int, lambda self: self._file_server_port, notify=changed)
    keyMasked = Property(str, lambda self: self._mask_key(), notify=changed)
    secret = Property(str, lambda self: self._key, notify=changed)
    savePath = Property(str, lambda self: self._save_path, notify=changed)
    syncDirty = Property(bool, lambda self: self._sync_dirty, notify=changed)
    textMode = Property(str, lambda self: self._text_mode, notify=changed)
    fileMode = Property(str, lambda self: self._file_mode, notify=changed)
    folderSyncEnabled = Property(bool, lambda self: self._folder_enabled, notify=changed)
    syncedFolders = Property(
        "QVariantList", lambda self: self._synced_folders_view(), notify=changed
    )
    folderSyncHistory = Property(
        "QVariantList", lambda self: self._folder_sync_history, notify=changed
    )
    folderZipConfirmGb = Property(str, lambda self: self._folder_zip_gb, notify=changed)
    folderFileCountConfirm = Property(str, lambda self: self._folder_file_count, notify=changed)
    folderConfirmTimeoutSeconds = Property(
        str, lambda self: self._folder_confirm_timeout, notify=changed
    )
    fileShareTtlMinutes = Property(str, lambda self: self._file_ttl_minutes, notify=changed)
    shareDownloadLimit = Property(str, lambda self: self._share_download_limit, notify=changed)
    notifyRemotePush = Property(bool, lambda self: self._notify_remote_push, notify=changed)
    notifyTextSync = Property(bool, lambda self: self._notify_text_sync, notify=changed)
    notifyFileSync = Property(bool, lambda self: self._notify_file_sync, notify=changed)
    notifyClientOnline = Property(
        bool, lambda self: self._notify_client_online, notify=changed
    )
    notifyOnlineFrequency = Property(
        str, lambda self: self._notify_online_frequency, notify=changed
    )
    cleanupHistoryCount = Property(
        int, lambda self: self._cleanup_history_count, notify=changed
    )
    cleanupHistoryDays = Property(
        int, lambda self: self._cleanup_history_days, notify=changed
    )
    cleanupLogsDays = Property(
        int, lambda self: self._cleanup_logs_days, notify=changed
    )
    cleanupDownloadsCount = Property(
        int, lambda self: self._cleanup_downloads_count, notify=changed
    )
    cleanupDownloadsDays = Property(
        int, lambda self: self._cleanup_downloads_days, notify=changed
    )
    updateSource = Property(str, lambda self: self._update_source, notify=changed)
    updateMirrorPrefix = Property(str, lambda self: self._update_mirror_prefix, notify=changed)
    updateProxy = Property(str, lambda self: self._update_proxy, notify=changed)
    appVersion = Property(str, lambda self: APP_VERSION, notify=changed)
    updateMessage = Property(str, lambda self: self._update_message, notify=changed)
    updateChecking = Property(bool, lambda self: self._update_checking, notify=changed)
    updateHasUpdate = Property(bool, lambda self: self._update_has_update, notify=changed)
    updateState = Property(str, lambda self: self._update_state, notify=changed)
    updateProgress = Property(int, lambda self: self._update_progress, notify=changed)
    updateButtonText = Property(str, lambda self: self._update_button_text(), notify=changed)
    updateButtonEnabled = Property(bool, lambda self: self._update_button_enabled(), notify=changed)
    autoStart = Property(bool, lambda self: self._auto_start, notify=changed)
    serverVersion = Property(str, lambda self: self._server_version, notify=changed)
    addressesText = Property(str, lambda self: self._addresses_text, notify=changed)
    latestSummary = Property(str, lambda self: self._latest_summary, notify=changed)
    pairLink = Property(str, lambda self: self._pair_link, notify=changed)
    qrSource = Property(str, lambda self: self._qr_source, notify=changed)
    doctorItems = Property("QVariantList", lambda self: self._doctor_items, notify=changed)
    doctorSummary = Property(str, lambda self: self._doctor_summary, notify=changed)
    doctorRunning = Property(bool, lambda self: self._doctor_running, notify=changed)
    logSource = Property(str, lambda self: self._log_source, notify=changed)
    logText = Property(str, lambda self: self._log_text, notify=changed)
    logSummary = Property(str, lambda self: self._log_summary, notify=changed)
    downloadSessions = Property("QVariantList", lambda self: self._download_sessions, notify=changed)
    downloadEvents = Property("QVariantList", lambda self: self._download_events, notify=changed)
    downloadSummary = Property(str, lambda self: self._download_summary, notify=changed)
    canManage = Property(bool, lambda self: self._can_manage, notify=changed)
    clientsSummary = Property(str, lambda self: self._clients_summary, notify=changed)

    def _update_button_text(self):
        state = self._update_state
        if state == "checking":
            return "检查中…"
        if state == "available":
            return f"更新到 v{self._update_latest_version}"
        if state == "downloading":
            return "取消下载"
        if state == "cancelling":
            return "取消中…"
        if state == "ready":
            return "重启并更新"
        return "检查更新"

    def _update_button_enabled(self):
        return self._update_state not in ("checking", "cancelling")

    def _mask_key(self):
        if not self._key:
            return "未填写"
        if len(self._key) <= 2:
            return "••"
        return self._key[:1] + "••" + self._key[-1:]
