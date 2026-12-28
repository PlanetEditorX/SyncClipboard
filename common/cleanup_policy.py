"""时间线、同步日志、下载记录的自动/手动清理策略。"""

import json
import os
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

from common.utils import BASE_DIR

SETTINGS_FILE = BASE_DIR / "config" / "cleanup_settings.json"

DEFAULT_SETTINGS = {
    "history_keep_count": 500,
    "history_keep_days": 0,
    "logs_keep_days": 0,
    "downloads_keep_count": 200,
    "downloads_keep_days": 0,
}
ALLOWED_COUNTS = (0, 10, 50, 100, 200, 500)
ALLOWED_DAYS = (0, 1, 3, 5, 7, 15, 30, 60, 90)

_LOG_TIMESTAMP = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})")

_LOCK = threading.Lock()


def _coerce_choice(value, choices, default):
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number in choices else default


def normalize_settings(raw):
    data = raw if isinstance(raw, dict) else {}
    return {
        "history_keep_count": _coerce_choice(
            data.get("history_keep_count"), ALLOWED_COUNTS,
            DEFAULT_SETTINGS["history_keep_count"],
        ),
        "history_keep_days": _coerce_choice(
            data.get("history_keep_days"), ALLOWED_DAYS,
            DEFAULT_SETTINGS["history_keep_days"],
        ),
        "logs_keep_days": _coerce_choice(
            data.get("logs_keep_days"), ALLOWED_DAYS,
            DEFAULT_SETTINGS["logs_keep_days"],
        ),
        "downloads_keep_count": _coerce_choice(
            data.get("downloads_keep_count"), ALLOWED_COUNTS,
            DEFAULT_SETTINGS["downloads_keep_count"],
        ),
        "downloads_keep_days": _coerce_choice(
            data.get("downloads_keep_days"), ALLOWED_DAYS,
            DEFAULT_SETTINGS["downloads_keep_days"],
        ),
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


def _parse_timestamp(text):
    if not isinstance(text, str):
        return None
    raw = text.strip().replace("T", " ")
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(raw[:26], pattern)
        except ValueError:
            continue
    return None


def prune_history_items(items, now=None, settings=None):
    """items 按时间从旧到新；同时应用保留条数与保留天数。"""
    if not isinstance(items, list) or not items:
        return list(items or [])
    settings = settings or load_settings()
    current = now or datetime.now()
    result = list(items)
    keep_days = int(settings.get("history_keep_days") or 0)
    if keep_days > 0:
        cutoff = current - timedelta(days=keep_days)
        filtered = []
        for entry in result:
            stamp = _parse_timestamp(entry.get("timestamp"))
            if stamp is None or stamp >= cutoff:
                filtered.append(entry)
        result = filtered
    keep_count = int(settings.get("history_keep_count") or 0)
    if keep_count > 0 and len(result) > keep_count:
        result = result[-keep_count:]
    return result


def prune_download_records(records, now=None, settings=None):
    """records 按时间从旧到新；每条含 at(epoch) 或 time 字符串。"""
    if not records:
        return []
    settings = settings or load_settings()
    current_ts = (now or datetime.now()).timestamp()
    result = list(records)
    keep_days = int(settings.get("downloads_keep_days") or 0)
    if keep_days > 0:
        cutoff = current_ts - keep_days * 86400
        filtered = []
        for record in result:
            try:
                stamp = float(record.get("at"))
            except (TypeError, ValueError, AttributeError):
                stamp = None
            if stamp is None or stamp >= cutoff:
                filtered.append(record)
        result = filtered
    keep_count = int(settings.get("downloads_keep_count") or 0)
    if keep_count > 0 and len(result) > keep_count:
        result = result[-keep_count:]
    return result


def _log_files(base_dir=None):
    root = Path(base_dir) if base_dir is not None else Path(BASE_DIR)
    log_dir = root / "log"
    if not log_dir.is_dir():
        return []
    return sorted(path for path in log_dir.glob("*.log"))


def clear_logs(base_dir=None):
    """手动清空所有同步日志（含旋转备份）。返回已清理文件数。"""
    files = list(_log_files(base_dir))
    root = Path(base_dir) if base_dir is not None else Path(BASE_DIR)
    backup_dir = root / "log"
    if backup_dir.is_dir():
        files.extend(sorted(backup_dir.glob("*.log.*")))
    cleared = 0
    for path in files:
        try:
            with open(path, "w", encoding="utf-8"):
                pass
            cleared += 1
        except OSError:
            continue
    return cleared


def prune_log_files(keep_days, base_dir=None, now=None):
    """按行首时间戳删除早于保留天数的日志行。返回删除行数。"""
    keep_days = int(keep_days or 0)
    if keep_days <= 0:
        return 0
    cutoff = (now or datetime.now()) - timedelta(days=keep_days)
    removed_total = 0
    for path in _log_files(base_dir):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        kept = []
        keep_current = True
        removed = 0
        for line in lines:
            match = _LOG_TIMESTAMP.match(line)
            if match:
                try:
                    stamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    stamp = None
                keep_current = stamp is None or stamp >= cutoff
            if keep_current:
                kept.append(line)
            else:
                removed += 1
        if removed:
            try:
                tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
                tmp.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
                os.replace(tmp, path)
                removed_total += removed
            except OSError:
                continue
    return removed_total


def run_auto_log_cleanup(base_dir=None, now=None):
    settings = load_settings()
    return prune_log_files(settings.get("logs_keep_days"), base_dir=base_dir, now=now)
