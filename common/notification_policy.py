"""通知设置与设备上线通知频率控制（跨进程共享）。"""

import json
import os
import threading
import time
from pathlib import Path

from common.utils import BASE_DIR

SETTINGS_FILE = BASE_DIR / "config" / "notification_settings.json"
STATE_FILE = BASE_DIR / "latest" / "online_notify_state.json"

DEFAULT_SETTINGS = {
    "text_sync": True,
    "file_sync": True,
    "client_online": True,
    "online_frequency": "always",
}
VALID_FREQUENCIES = ("always", "hourly", "daily")

_LOCK = threading.Lock()


def _as_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("1", "true", "yes", "on"):
            return True
        if lowered in ("0", "false", "no", "off"):
            return False
    return default


def normalize_settings(raw):
    data = raw if isinstance(raw, dict) else {}
    frequency = str(data.get("online_frequency") or "").strip().lower()
    if frequency not in VALID_FREQUENCIES:
        frequency = DEFAULT_SETTINGS["online_frequency"]
    return {
        "text_sync": _as_bool(data.get("text_sync"), DEFAULT_SETTINGS["text_sync"]),
        "file_sync": _as_bool(data.get("file_sync"), DEFAULT_SETTINGS["file_sync"]),
        "client_online": _as_bool(
            data.get("client_online"), DEFAULT_SETTINGS["client_online"]
        ),
        "online_frequency": frequency,
    }


def _read_json(path, fallback):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return fallback
    return data if isinstance(data, dict) else fallback


def _write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load_settings():
    return normalize_settings(_read_json(SETTINGS_FILE, {}))


def save_settings(values):
    settings = normalize_settings(values)
    with _LOCK:
        _write_json(SETTINGS_FILE, settings)
    return settings


def sync_text_allowed():
    return load_settings()["text_sync"]


def sync_file_allowed():
    return load_settings()["file_sync"]


def allow_client_online(name, ip="", now=None):
    """设备上线通知：按配置决定是否弹，并按设备限制每小时/每天最多一次。"""
    settings = load_settings()
    if not settings["client_online"]:
        return False
    frequency = settings["online_frequency"]
    if frequency == "always":
        return True

    current = float(time.time() if now is None else now)
    key = f"{str(name or '').strip() or 'unknown'}@{str(ip or '').strip()}"
    today = time.strftime("%Y-%m-%d", time.localtime(current))
    with _LOCK:
        state = _read_json(STATE_FILE, {})
        record = state.get(key)
        if not isinstance(record, dict):
            record = {}
        last = 0.0
        try:
            last = float(record.get("last") or 0.0)
        except (TypeError, ValueError):
            last = 0.0
        if frequency == "hourly":
            allowed = current - last >= 3600
        else:
            allowed = str(record.get("day") or "") != today
        if not allowed:
            return False
        state[key] = {"last": current, "day": today}
        _write_json(STATE_FILE, state)
    return True
