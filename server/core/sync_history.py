"""同步历史（时间线）：文本与文件共享事件的本地可搜索记录。

借鉴 NectarLink 的 Timeline / Clipboard history：
- 只保留本机最近 500 条记录，原子写盘；
- 验证码（4~8 位纯数字或带「验证码」字样的码）、密码、银行卡号、私钥和常见令牌不入库；
- 历史文件仅当前用户可读写（POSIX 0600 / Windows 仅当前用户 ACL）；
- 按内容 / 来源 / 类型搜索，供面板的「同步历史」窗口使用。
"""

import json
import os
import re
import threading
import time
from pathlib import Path

from common import cleanup_policy
from common.utils import BASE_DIR

HISTORY_FILE = BASE_DIR / "latest" / "sync_history.json"
MAX_RECORDS = 500
MAX_CONTENT_CHARS = 4000

_LOCK = threading.Lock()
_PERMISSION_CHECKED = set()

_OTP_PATTERNS = (
    re.compile(r"^\d{4,8}$"),
    re.compile(
        r"(?:验证码|校验码|动态码|安全码|otp|verification\s*code|code)[^\d]{0,8}\d{4,8}",
        re.IGNORECASE,
    ),
    re.compile(r"\d{4,8}\s*(?:是|为)?\s*(?:您的|你的)?\s*(?:验证码|校验码|动态码|安全码|otp)", re.IGNORECASE),
)
_PASSWORD_PATTERN = re.compile(r"(?:password|passwd|pwd|密码|口令)\s*[:：=]", re.IGNORECASE)
_PRIVATE_KEY_PATTERN = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")
_SECRET_TOKEN_PATTERNS = (
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
)
_BANK_CARD_PATTERN = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def _luhn_valid(digits):
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    parity = len(digits) % 2
    for index, char in enumerate(digits):
        value = int(char)
        if index % 2 == parity:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def is_sensitive_text(text):
    """是否为不应写入历史的敏感内容（验证码 / 密码 / 银行卡 / 私钥 / 令牌）。"""
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped:
        return True
    if _PASSWORD_PATTERN.search(stripped):
        return True
    if _PRIVATE_KEY_PATTERN.search(stripped):
        return True
    if any(pattern.search(stripped) for pattern in _OTP_PATTERNS):
        return True
    if any(pattern.search(stripped) for pattern in _SECRET_TOKEN_PATTERNS):
        return True
    for match in _BANK_CARD_PATTERN.finditer(stripped):
        digits = re.sub(r"\D", "", match.group(0))
        if _luhn_valid(digits):
            return True
    return False


def _empty():
    return []


def _load():
    path = Path(HISTORY_FILE)
    if not path.exists():
        return _empty()
    path_key = str(path)
    if path_key not in _PERMISSION_CHECKED:
        _tighten_permissions(path)
        _PERMISSION_CHECKED.add(path_key)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return _empty()
    if not isinstance(data, list):
        return _empty()
    return [item for item in data if isinstance(item, dict)]


def _tighten_permissions(path):
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if os.name != "nt":
        return
    try:
        import ntsecuritycon
        import win32api
        import win32security
    except ImportError:
        return
    try:
        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32security.TOKEN_QUERY
        )
        try:
            user_sid = win32security.GetTokenInformation(token, win32security.TokenUser)[0]
        finally:
            token.Close()
        dacl = win32security.ACL()
        dacl.AddAccessAllowedAce(
            win32security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, user_sid
        )
        descriptor = win32security.SECURITY_DESCRIPTOR()
        descriptor.SetSecurityDescriptorDacl(1, dacl, 0)
        descriptor.SetSecurityDescriptorOwner(user_sid, 0)
        win32security.SetFileSecurity(
            str(path),
            win32security.DACL_SECURITY_INFORMATION
            | win32security.OWNER_SECURITY_INFORMATION
            | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
            descriptor,
        )
    except Exception:  # noqa: BLE001
        pass


def _save(items):
    path = Path(HISTORY_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(items, handle, ensure_ascii=False, indent=2)
    _tighten_permissions(tmp)
    os.replace(tmp, path)


def _normalize_entry(item):
    entry = {
        "id": str(item.get("id") or ""),
        "type": str(item.get("type") or "text"),
        "content": str(item.get("content") or "")[:MAX_CONTENT_CHARS],
        "source": str(item.get("source") or ""),
        "timestamp": str(item.get("timestamp") or ""),
    }
    for field in ("kind", "name", "size", "file_id", "origin"):
        if item.get(field) is not None:
            entry[field] = item[field]
    if not entry["timestamp"]:
        entry["timestamp"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return entry


def record(item):
    """记录一条同步事件；敏感文本或重复 id 返回 False。"""
    if not isinstance(item, dict):
        return False
    entry = _normalize_entry(item)
    if not entry["content"] and not entry["name"]:
        return False
    if entry["type"] == "text":
        if is_sensitive_text(entry["content"]):
            return False
        if not entry["id"]:
            entry["id"] = f"text-{hash(entry['content'])}"
    else:
        entry.setdefault("id", f"file-{entry['file_id'] or entry['name']}")
    with _LOCK:
        items = _load()
        if entry["id"] and any(existing.get("id") == entry["id"] for existing in items):
            return False
        items.append(entry)
        if len(items) > MAX_RECORDS:
            items = items[-MAX_RECORDS:]
        items = cleanup_policy.prune_history_items(items)
        _save(items)
    return True


def record_shared_files(file_list, source, timestamp=None):
    """把一次 /file_sync 的文件列表记进时间线。"""
    if not isinstance(file_list, list):
        return 0
    recorded = 0
    stamp = timestamp or time.strftime("%Y-%m-%dT%H:%M:%S")
    for info in file_list:
        if not isinstance(info, dict):
            continue
        name = str(info.get("name") or "").strip()
        if not name:
            continue
        entry = {
            "id": f"file-{info.get('file_id') or name}-{stamp}",
            "type": "file",
            "kind": str(info.get("kind") or "file"),
            "file_id": info.get("file_id"),
            "name": name,
            "content": name,
            "size": info.get("size", 0),
            "source": str(source or ""),
            "timestamp": stamp,
        }
        if record(entry):
            recorded += 1
    return recorded


def query(search="", kind="", limit=100, offset=0):
    """按关键字 / 类型查询历史，新的在前。"""
    keyword = str(search or "").strip().lower()
    wanted_kind = str(kind or "").strip().lower()
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 100
    try:
        offset = int(offset)
    except (TypeError, ValueError):
        offset = 0
    limit = max(1, min(limit, MAX_RECORDS))
    offset = max(0, offset)
    with _LOCK:
        items = list(reversed(_load()))
    matched = []
    for entry in items:
        if wanted_kind and str(entry.get("type", "")).lower() != wanted_kind:
            continue
        if keyword:
            haystack = " ".join(
                str(entry.get(field, "")) for field in ("content", "source", "name")
            ).lower()
            if keyword not in haystack:
                continue
        matched.append(entry)
    total = len(matched)
    page = matched[offset:offset + limit]
    return {"items": page, "total": total, "limit": limit, "offset": offset}


def count():
    with _LOCK:
        return len(_load())


def clear():
    with _LOCK:
        _save(_empty())


def prune():
    """按清理策略裁剪现有历史，返回删除条数。"""
    with _LOCK:
        items = _load()
        kept = cleanup_policy.prune_history_items(items)
        removed = len(items) - len(kept)
        if removed > 0:
            _save(kept)
        return removed
