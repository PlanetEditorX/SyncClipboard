"""持续文件夹同步的共用常量和路径/哈希工具（服务端与客户端共享）。

约定：
- 协议里的相对路径一律用 "/" 分隔、无前导斜杠，禁止 ".." 等会逃逸同步根的部分；
- 内容以 SHA-256 寻址，服务端按哈希去重保存 blob；
- 冲突副本使用固定前缀 `<原名> (冲突 来自 <设备> <时间>).<扩展名>`。
"""

import fnmatch
import hashlib
import os
import re
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

FOLDER_SYNC_DIR_NAME = "folder_sync"
FOLDER_SYNC_ID_PREFIX = "fs_"
FOLDER_SYNC_MAX_ENTRIES = 20000
FOLDER_SYNC_MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024
FOLDER_SYNC_MAX_FOLDER_BYTES = 10 * 1024 * 1024 * 1024
FOLDER_SYNC_MAX_TOTAL_BLOB_BYTES = 50 * 1024 * 1024 * 1024
FOLDER_SYNC_DEFAULT_INTERVAL = 15
FOLDER_SYNC_TEMP_SUFFIX = ".syncclipboard.tmp"
FOLDER_SYNC_TRASH_DIR = ".syncclipboard-trash"
FOLDER_SYNC_TRASH_MAX_SESSIONS = 50
FOLDER_SYNC_TRASH_MAX_AGE_SECONDS = 30 * 24 * 3600
CONFLICT_MARKER = " (冲突 来自 "

# 跟着同步走但不用同步的临时/系统文件
EXCLUDED_NAME_PATTERNS = (
    ".syncclipboard*",
    ".DS_Store",
    "Thumbs.db",
    "desktop.ini",
    "~$*",
    "~*.tmp",
)

_WINDOWS_RESERVED = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_FOLDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_MAX_SEGMENT_LEN = 255
_MAX_PATH_LEN = 1024


class FolderPathError(ValueError):
    """相对路径不合法。"""


def is_valid_sha256(value):
    return isinstance(value, str) and bool(_SHA256_RE.match(value))


def is_valid_folder_id(value):
    return isinstance(value, str) and bool(_FOLDER_ID_RE.match(value))


def is_excluded_name(name):
    lowered = name.lower()
    for pattern in EXCLUDED_NAME_PATTERNS:
        if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(lowered, pattern.lower()):
            return True
    return False


def is_conflict_copy_name(name):
    return CONFLICT_MARKER in name


def normalize_rel_path(raw_path):
    """校验并返回规范的相对路径（只保留 "/" 分隔）。

    非法输入抛 FolderPathError。规则见 docs/folder-sync-design.md §3.1。
    """
    if not isinstance(raw_path, str) or not raw_path:
        raise FolderPathError("路径为空")
    if "\x00" in raw_path:
        raise FolderPathError("路径包含控制字符")
    if "\\" in raw_path:
        raise FolderPathError("路径不能包含反斜杠")
    if raw_path.startswith("/") or raw_path.endswith("/"):
        raise FolderPathError("路径不能以斜杠开头或结尾")
    if len(raw_path) > _MAX_PATH_LEN:
        raise FolderPathError("路径过长")
    parts = raw_path.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise FolderPathError("路径包含空段或上级引用")
        if any(ord(ch) < 32 for ch in part):
            raise FolderPathError("路径包含控制字符")
        if len(part) > _MAX_SEGMENT_LEN:
            raise FolderPathError("路径段过长")
        if part.endswith(" ") or part.endswith("."):
            raise FolderPathError("路径段不能以空格或点结尾")
        if ":" in part:
            raise FolderPathError("路径不能包含冒号")
        stem = part.split(".", 1)[0].strip().lower()
        if stem in _WINDOWS_RESERVED:
            raise FolderPathError("路径使用了系统保留名称")
    return "/".join(parts)


def validate_rel_dir(raw_dir):
    """目录相对路径：空串表示根目录，其余按 normalize_rel_path 校验。"""
    if raw_dir in ("", None):
        return ""
    normalized = normalize_rel_path(raw_dir)
    return normalized


def join_local_path(root, rel_path):
    """把协议相对路径安全地拼到本地同步根下，并确保结果仍在根内。"""
    normalized = normalize_rel_path(rel_path)
    root_abs = os.path.abspath(root)
    target = os.path.abspath(os.path.join(root_abs, *normalized.split("/")))
    try:
        common = os.path.commonpath([root_abs, target])
    except ValueError as exc:
        raise FolderPathError("路径越界") from exc
    if os.path.normcase(common) != os.path.normcase(root_abs) or target == root_abs:
        raise FolderPathError("路径越界")
    return target


def sha256_file(path, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def sha256_stream(stream, chunk_size=1024 * 1024):
    digest = hashlib.sha256()
    while True:
        chunk = stream.read(chunk_size)
        if not chunk:
            break
        digest.update(chunk)
    return digest.hexdigest()


def safe_device_label(device):
    """设备名放进文件名前去掉非法字符。"""
    text = str(device or "远端").strip()
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", text).strip(" .")
    return cleaned[:40] or "远端"


def conflict_copy_path(rel_path, device, now=None):
    """按原路径生成冲突副本的相对路径（同目录）。"""
    normalized = normalize_rel_path(rel_path)
    directory, name = os.path.split(normalized) if "/" in normalized else ("", normalized)
    moment = now or datetime.now()
    stamp = moment.strftime("%Y-%m-%d %H%M")
    label = safe_device_label(device)
    if "." in name and not name.startswith("."):
        stem, ext = name.rsplit(".", 1)
        copy_name = f"{stem}{CONFLICT_MARKER}{label} {stamp}).{ext}"
    elif name.startswith(".") and name.count(".") > 1:
        stem, ext = name.rsplit(".", 1)
        copy_name = f"{stem}{CONFLICT_MARKER}{label} {stamp}).{ext}"
    else:
        copy_name = f"{name}{CONFLICT_MARKER}{label} {stamp})"
    candidate = f"{directory}/{copy_name}" if directory else copy_name
    validate_rel_probe(candidate)
    return candidate


def validate_rel_probe(rel_path):
    """校验冲突副本名是否合法；不合法时换一个安全的纯 ASCII 名字。"""
    try:
        normalize_rel_path(rel_path)
    except FolderPathError as exc:
        raise FolderPathError(f"生成的冲突副本名不合法: {exc}") from exc
    return rel_path


def atomic_write_bytes(path, data):
    parent = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp_path, path)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def copy_file_atomic(src, dst):
    """复制文件到 dst（先写同目录临时文件再原子替换），用于保留冲突副本。"""
    parent = os.path.dirname(os.path.abspath(dst)) or "."
    os.makedirs(parent, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(dir=parent, prefix=".tmp-")
    os.close(fd)
    try:
        shutil.copyfile(src, temp_path)
        os.replace(temp_path, dst)
    except Exception:
        try:
            os.unlink(temp_path)
        except OSError:
            pass
        raise


def trash_path(root, rel_path, now=None):
    """生成回收站内目标路径（保留相对路径，按时间戳分会话，重名追加序号）。"""
    normalized = normalize_rel_path(rel_path)
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    base = os.path.join(str(root), FOLDER_SYNC_TRASH_DIR, stamp)
    candidate = join_local_path(root, f"{FOLDER_SYNC_TRASH_DIR}/{stamp}/{normalized}")
    if not os.path.exists(candidate):
        return candidate
    directory, name = (
        normalized.rsplit("/", 1) if "/" in normalized else ("", normalized)
    )
    stem, ext = (
        name.rsplit(".", 1)
        if "." in name and not name.startswith(".") else (name, "")
    )
    index = 2
    while True:
        suffix = f" ({index})"
        probe_name = f"{stem}{suffix}.{ext}" if ext else f"{name}{suffix}"
        probe_rel = f"{directory}/{probe_name}" if directory else probe_name
        probe = join_local_path(
            root, f"{FOLDER_SYNC_TRASH_DIR}/{stamp}/{probe_rel}"
        )
        if not os.path.exists(probe):
            return probe
        index += 1


def prune_folder_trash(
    root,
    max_sessions=FOLDER_SYNC_TRASH_MAX_SESSIONS,
    max_age_seconds=FOLDER_SYNC_TRASH_MAX_AGE_SECONDS,
    now=None,
):
    """清理回收站中过旧/超出数量上限的会话目录，返回删除的会话数。"""
    trash_root = os.path.join(str(root), FOLDER_SYNC_TRASH_DIR)
    if not os.path.isdir(trash_root):
        return 0
    current = time.time() if now is None else float(now)
    sessions = []
    try:
        names = os.listdir(trash_root)
    except OSError:
        return 0
    for name in names:
        path = os.path.join(trash_root, name)
        if not os.path.isdir(path):
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            continue
        sessions.append((mtime, path))
    sessions.sort(key=lambda item: item[0], reverse=True)
    removed = 0
    for index, (mtime, path) in enumerate(sessions):
        expired = current - mtime > max_age_seconds
        overflow = index >= max(1, int(max_sessions))
        if not expired and not overflow:
            continue
        try:
            shutil.rmtree(path)
            removed += 1
        except OSError:
            continue
    return removed


def read_json_or_default(path, default):
    try:
        import json

        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else default
    except (OSError, ValueError):
        return default


def write_json_atomic(path, data):
    """原子写 JSON（沿用 ConfigManager 的风格，自带缩进与 UTF-8）。"""
    import json

    encoded = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    atomic_write_bytes(str(path), encoded)


def state_root(base_dir):
    return Path(base_dir) / "latest" / FOLDER_SYNC_DIR_NAME


def ensure_dir(path):
    Path(path).mkdir(parents=True, exist_ok=True)
    return Path(path)
