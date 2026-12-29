"""服务端持续文件夹同步存储：目录清单（元数据）+ 按 SHA-256 寻址的 blob。

设计见 docs/folder-sync-design.md。这里只管数据与并发，不依赖 Flask；
路由层在 server/api/flask_app.py 里通过 get_folder_sync_store() 调用。
"""

import logging
import os
import secrets
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from common.folder_sync_utils import (
    FOLDER_SYNC_ID_PREFIX,
    FOLDER_SYNC_MAX_FILE_BYTES,
    FOLDER_SYNC_MAX_FOLDER_BYTES,
    FOLDER_SYNC_MAX_TOTAL_BLOB_BYTES,
    FolderPathError,
    ensure_dir,
    is_valid_folder_id,
    is_valid_sha256,
    normalize_rel_path,
    state_root,
    write_json_atomic,
)
from common.utils import BASE_DIR

logger = logging.getLogger(__name__)

_STORE_LOCK = threading.Lock()
_STORE_INSTANCE = None


class FolderSyncError(Exception):
    """存储层错误基类。"""


class FolderNotFound(FolderSyncError):
    pass


class FolderAccessDenied(FolderSyncError):
    pass


class InvalidChange(FolderSyncError):
    pass


class BlobHashError(FolderSyncError):
    pass


class BlobTooLarge(FolderSyncError):
    pass


class QuotaExceeded(FolderSyncError):
    pass


def _now_iso():
    return datetime.now().isoformat(timespec="seconds")


class FolderSyncStore:
    """线程安全的目录同步元数据存储。每个服务端进程一个实例即可。"""

    def __init__(self, base_dir=None, max_file_bytes=FOLDER_SYNC_MAX_FILE_BYTES,
                 max_folder_bytes=FOLDER_SYNC_MAX_FOLDER_BYTES,
                 max_total_blob_bytes=FOLDER_SYNC_MAX_TOTAL_BLOB_BYTES,
                 prune_grace_seconds=24 * 3600):
        self.root = ensure_dir(state_root(base_dir or BASE_DIR))
        self.index_path = self.root / "index.json"
        self.blobs_dir = ensure_dir(self.root / "blobs")
        self.max_file_bytes = int(max_file_bytes)
        self.max_folder_bytes = int(max_folder_bytes)
        self.max_total_blob_bytes = int(max_total_blob_bytes)
        self.prune_grace_seconds = int(prune_grace_seconds)
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self):
        if self.index_path.exists():
            try:
                from common.folder_sync_utils import read_json_or_default

                data = read_json_or_default(self.index_path, {})
                if isinstance(data.get("folders"), dict):
                    data.setdefault("version", 1)
                    return data
                logger.warning("folder_sync index.json 结构异常，按空表启动")
            except Exception as exc:  # noqa: BLE001 - 损坏时保证服务可启动
                logger.warning("读取 folder_sync index.json 失败，按空表启动: %s", exc)
        return {"version": 1, "folders": {}}

    def _save_locked(self):
        write_json_atomic(self.index_path, self._data)

    def _folder_locked(self, folder_id):
        if not is_valid_folder_id(folder_id):
            raise FolderNotFound("同步目录 ID 不合法")
        folder = self._data["folders"].get(folder_id)
        if folder is None:
            raise FolderNotFound("同步目录不存在")
        return folder

    @staticmethod
    def _policy(folder):
        raw = folder.get("policy") if isinstance(folder.get("policy"), dict) else {}
        mode = str(raw.get("mode") or "all")
        if mode not in ("all", "allow", "deny"):
            mode = "all"
        devices = [
            str(item).strip() for item in (raw.get("devices") or [])
            if str(item).strip()
        ]
        return {"mode": mode, "devices": devices[:200]}

    @classmethod
    def _device_allowed(cls, folder, device):
        policy = cls._policy(folder)
        mode = policy["mode"]
        if mode == "all":
            return True
        name = str(device or "").strip()
        if not name:
            return False
        if mode == "allow":
            return name in policy["devices"]
        return name not in policy["devices"]

    def _summary(self, folder):
        entries = folder.get("entries") or {}
        alive = 0
        total_bytes = 0
        for entry in entries.values():
            if entry.get("deleted"):
                continue
            alive += 1
            total_bytes += int(entry.get("size", 0))
        return {
            "folder_id": folder["folder_id"],
            "name": folder.get("name", ""),
            "revision": int(folder.get("revision", 0)),
            "entry_count": alive,
            "total_bytes": total_bytes,
            "quota_bytes": self.max_folder_bytes,
            "policy": self._policy(folder),
            "created_by": folder.get("created_by", ""),
            "created_at": folder.get("created_at", ""),
        }

    @staticmethod
    def _copy_entry(path, entry, **overrides):
        copied = {
            "path": path,
            "sha256": entry.get("sha256", ""),
            "size": int(entry.get("size", 0)),
            "mtime_ns": int(entry.get("mtime_ns", 0)),
            "device": entry.get("device", ""),
            "updated_at": entry.get("updated_at", ""),
            "rev": int(entry.get("rev", 0)),
            "deleted": bool(entry.get("deleted", False)),
        }
        copied.update(overrides)
        return copied

    def create_folder(self, name, device):
        cleaned = str(name or "").strip()[:80] or "同步目录"
        folder_id = FOLDER_SYNC_ID_PREFIX + secrets.token_hex(8)
        with self._lock:
            folder = {
                "folder_id": folder_id,
                "name": cleaned,
                "created_by": str(device or "").strip()[:80],
                "created_at": _now_iso(),
                "revision": 0,
                "entries": {},
                "policy": {"mode": "all", "devices": []},
            }
            self._data["folders"][folder_id] = folder
            self._save_locked()
            logger.info("创建同步目录: %s (%s)，创建者=%s",
                        cleaned, folder_id, folder["created_by"])
            return self._summary(folder)

    def list_folders(self):
        with self._lock:
            return [self._summary(f) for f in self._data["folders"].values()]

    def get_folder(self, folder_id):
        with self._lock:
            try:
                return self._summary(self._folder_locked(folder_id))
            except FolderNotFound:
                return None

    def delete_folder(self, folder_id):
        """仅用于测试清理/运维；路由层未暴露。"""
        with self._lock:
            if folder_id in self._data["folders"]:
                del self._data["folders"][folder_id]
                self._save_locked()
                self._prune_blobs_locked(self.prune_grace_seconds)
                return True
            return False

    def set_policy(self, folder_id, mode, devices=None):
        mode = str(mode or "all").strip().lower()
        if mode not in ("all", "allow", "deny"):
            raise InvalidChange("未知的设备策略")
        cleaned = []
        seen = set()
        for item in devices or []:
            name = str(item or "").strip()[:80]
            if not name or name in seen:
                continue
            seen.add(name)
            cleaned.append(name)
        with self._lock:
            folder = self._folder_locked(folder_id)
            policy = self._policy(folder)
            policy["mode"] = mode
            policy["devices"] = [] if mode == "all" else cleaned
            folder["policy"] = policy
            self._save_locked()
            logger.info("更新同步目录设备策略: %s mode=%s devices=%s",
                        folder_id, mode, len(policy["devices"]))
            return self._summary(folder)

    def manifest(self, folder_id, since=None, device=None):
        """返回清单；since 为 None/非法/超出当前 revision 时返回全量。"""
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
            revision = int(folder.get("revision", 0))
            entries = folder.get("entries") or {}
            parsed_since = self._parse_since(since, revision)
            full = parsed_since is None
            result_entries = []
            removed_count = 0
            for path in sorted(entries):
                entry = entries[path]
                entry_rev = int(entry.get("rev", 0))
                if not full and entry_rev <= parsed_since:
                    continue
                if full and entry.get("deleted"):
                    continue
                if entry.get("deleted"):
                    removed_count += 1
                result_entries.append(self._copy_entry(path, entry))
            return {
                "folder_id": folder["folder_id"],
                "name": folder.get("name", ""),
                "revision": revision,
                "full": full,
                "entries": result_entries,
                "removed_count": removed_count,
                "policy": self._policy(folder),
            }

    def ios_changes(self, folder_id, device):
        """iOS 快捷指令增量拉取：按设备记录上次确认的 revision。"""
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
            name = str(device or "").strip()
            if not name:
                raise InvalidChange("缺少设备名称")
            revision = int(folder.get("revision", 0))
            sync_map = folder.get("ios_sync") if isinstance(folder.get("ios_sync"), dict) else {}
            prev = sync_map.get(name)
            full = not isinstance(prev, int) or prev < 0 or prev > revision
            entries = folder.get("entries") or {}
            result_entries = []
            deleted_paths = []
            for path in sorted(entries):
                entry = entries[path]
                entry_rev = int(entry.get("rev", 0))
                if not full and entry_rev <= prev:
                    continue
                if entry.get("deleted"):
                    if not full:
                        deleted_paths.append(path)
                    continue
                result_entries.append(self._copy_entry(path, entry))
            return {
                "folder_id": folder["folder_id"],
                "name": folder.get("name", ""),
                "revision": revision,
                "full": full,
                "entries": result_entries,
                "deleted_paths": deleted_paths,
                "policy": self._policy(folder),
            }

    def ios_ack(self, folder_id, device, revision):
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
            name = str(device or "").strip()
            if not name:
                raise InvalidChange("缺少设备名称")
            if isinstance(revision, bool):
                raise InvalidChange("revision 格式不合法")
            if isinstance(revision, str) and revision.strip().isdigit():
                revision = int(revision.strip())
            if not isinstance(revision, int):
                raise InvalidChange("revision 格式不合法")
            current = int(folder.get("revision", 0))
            sync_map = folder.get("ios_sync") if isinstance(folder.get("ios_sync"), dict) else {}
            sync_map[name] = max(0, min(revision, current))
            folder["ios_sync"] = sync_map
            self._save_locked()
            return {"status": "ok", "revision": sync_map[name]}

    @staticmethod
    def _parse_since(since, revision):
        if since is None or isinstance(since, bool):
            return None
        if isinstance(since, int):
            value = since
        elif isinstance(since, str) and since.strip().isdigit():
            value = int(since.strip())
        else:
            return None
        if value < 0 or value > revision:
            return None
        return value

    def _blob_dir(self, sha256):
        return self.blobs_dir / sha256[:2]

    def blob_path(self, folder_id, sha256, device=None):
        if not is_valid_sha256(sha256):
            return None
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
        path = self._blob_dir(sha256) / sha256
        return path if path.is_file() else None

    def put_blob(self, folder_id, sha256, stream, max_bytes=None, device=None):
        """流式接收 blob，校验哈希与大小后原子落盘。返回 (size, existed)。"""
        if not is_valid_sha256(sha256):
            raise InvalidChange("sha256 格式不合法")
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
            self._prune_blobs_locked(self.prune_grace_seconds)
            existing_blob_bytes = self._blob_total_bytes_locked()
        limit = self.max_file_bytes if max_bytes is None else int(max_bytes)
        target = self._blob_dir(sha256) / sha256
        ensure_dir(target.parent)
        if target.is_file():
            try:
                size = target.stat().st_size
            except OSError:
                size = -1
            if size >= 0 and size <= limit:
                # 把请求体读干净再返回，避免客户端还在写 body 时连接被重置
                try:
                    while stream.read(1024 * 1024):
                        pass
                except Exception:  # noqa: BLE001 - 已存在的 blob 无需校验内容
                    pass
                return size, True

        import hashlib

        digest = hashlib.sha256()
        total = 0
        fd, temp_path = tempfile.mkstemp(dir=str(target.parent), prefix=".upload-")
        try:
            with os.fdopen(fd, "wb") as fh:
                while True:
                    chunk = stream.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise BlobTooLarge(
                            f"文件超过上限 {limit // (1024 * 1024)} MB"
                        )
                    if existing_blob_bytes + total > self.max_total_blob_bytes:
                        raise QuotaExceeded(
                            "服务端 blob 容量已满（上限 "
                            f"{self.max_total_blob_bytes // (1024 * 1024)} MB）"
                        )
                    digest.update(chunk)
                    fh.write(chunk)
                fh.flush()
                os.fsync(fh.fileno())
            actual = digest.hexdigest()
            if actual != sha256:
                raise BlobHashError("上传内容与声明的 sha256 不一致")
            if target.is_file():
                os.unlink(temp_path)
                return total, True
            os.replace(temp_path, target)
            return total, False
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise

    def commit(self, folder_id, device, base_revision, changes):
        """乐观锁提交。返回 {'status': 'ok'|'conflict', ...}。"""
        if isinstance(base_revision, bool) or not isinstance(base_revision, int):
            raise InvalidChange("base_revision 必须是整数")
        if not isinstance(changes, list):
            raise InvalidChange("changes 必须是数组")
        prepared = self._prepare_changes(changes)
        with self._lock:
            folder = self._folder_locked(folder_id)
            if not self._device_allowed(folder, device):
                raise FolderAccessDenied("设备不在该同步目录的允许范围内")
            revision = int(folder.get("revision", 0))
            if base_revision != revision:
                return self._conflict_payload(folder, base_revision)
            if not prepared:
                return {"status": "ok", "revision": revision, "applied": 0}
            entries = folder.setdefault("entries", {})
            for item in prepared:
                if item["op"] != "rename":
                    continue
                old = entries.get(item["path"])
                if not old or old.get("deleted"):
                    raise InvalidChange(f"重命名的原路径不存在: {item['path']}")
            self._check_folder_quota_locked(entries, prepared)
            new_revision = revision + 1
            now = _now_iso()
            actor = str(device or "").strip()[:80]
            for item in prepared:
                path = item["path"]
                if item["op"] == "put":
                    entries[path] = {
                        "sha256": item["sha256"],
                        "size": item["size"],
                        "mtime_ns": item["mtime_ns"],
                        "device": actor,
                        "updated_at": now,
                        "rev": new_revision,
                        "deleted": False,
                    }
                elif item["op"] == "rename":
                    old = entries[path]
                    entries[item["new_path"]] = {
                        "sha256": old.get("sha256", ""),
                        "size": int(old.get("size", 0)),
                        "mtime_ns": int(old.get("mtime_ns", 0)),
                        "device": actor,
                        "updated_at": now,
                        "rev": new_revision,
                        "deleted": False,
                    }
                    entries[path] = {
                        "sha256": "",
                        "size": 0,
                        "mtime_ns": 0,
                        "device": actor,
                        "updated_at": now,
                        "rev": new_revision,
                        "deleted": True,
                    }
                else:
                    entries[path] = {
                        "sha256": "",
                        "size": 0,
                        "mtime_ns": 0,
                        "device": actor,
                        "updated_at": now,
                        "rev": new_revision,
                        "deleted": True,
                    }
            folder["revision"] = new_revision
            self._save_locked()
            applied = len(prepared)
            logger.info("同步目录提交: %s rev %s->%s，%s 项，设备=%s",
                        folder_id, revision, new_revision, applied, device)
            self._prune_blobs_locked(self.prune_grace_seconds)
            return {"status": "ok", "revision": new_revision, "applied": applied}

    def _conflict_payload(self, folder, base_revision):
        revision = int(folder.get("revision", 0))
        entries = folder.get("entries") or {}
        parsed_since = self._parse_since(base_revision, revision)
        full = parsed_since is None
        delta = []
        for path in sorted(entries):
            entry = entries[path]
            if not full and int(entry.get("rev", 0)) <= parsed_since:
                continue
            if full and entry.get("deleted"):
                continue
            delta.append(self._copy_entry(path, entry))
        return {
            "status": "conflict",
            "folder_id": folder["folder_id"],
            "name": folder.get("name", ""),
            "revision": revision,
            "full": full,
            "entries": delta,
        }

    def _prepare_changes(self, changes):
        prepared = []
        seen = set()
        if len(changes) > 20000:
            raise InvalidChange("单次变更过多")
        for raw in changes:
            if not isinstance(raw, dict):
                raise InvalidChange("变更项必须是对象")
            op = raw.get("op")
            if op not in ("put", "delete", "rename"):
                raise InvalidChange("不支持的 op")
            try:
                path = normalize_rel_path(raw.get("path"))
            except FolderPathError as exc:
                raise InvalidChange(f"路径不合法: {exc}") from exc
            if op == "rename":
                try:
                    new_path = normalize_rel_path(raw.get("new_path"))
                except FolderPathError as exc:
                    raise InvalidChange(f"新路径不合法: {exc}") from exc
                if new_path == path:
                    raise InvalidChange("重命名前后路径相同")
                if path in seen or new_path in seen:
                    raise InvalidChange(f"重复路径: {new_path}")
                seen.add(path)
                seen.add(new_path)
                prepared.append({
                    "op": "rename",
                    "path": path,
                    "new_path": new_path,
                })
                continue
            if path in seen:
                raise InvalidChange(f"重复路径: {path}")
            seen.add(path)
            if op == "put":
                sha = raw.get("sha256")
                size = raw.get("size")
                mtime_ns = raw.get("mtime_ns", 0)
                if not is_valid_sha256(sha):
                    raise InvalidChange("sha256 格式不合法")
                if isinstance(size, bool) or not isinstance(size, int) or size < 0:
                    raise InvalidChange("size 不合法")
                if size > self.max_file_bytes:
                    raise InvalidChange("文件超过上限")
                if isinstance(mtime_ns, bool) or not isinstance(mtime_ns, int) or mtime_ns < 0:
                    raise InvalidChange("mtime_ns 不合法")
                blob = self._blob_dir(sha) / sha
                if not blob.is_file():
                    raise InvalidChange(f"blob 尚未上传: {sha[:12]}…")
                try:
                    actual_size = blob.stat().st_size
                except OSError as exc:
                    raise InvalidChange("blob 不可读") from exc
                if actual_size != size:
                    raise InvalidChange("size 与已上传 blob 不一致")
                prepared.append({
                    "op": "put",
                    "path": path,
                    "sha256": sha,
                    "size": size,
                    "mtime_ns": mtime_ns,
                })
            else:
                prepared.append({"op": "delete", "path": path})
        return prepared

    def _check_folder_quota_locked(self, entries, prepared):
        projected = {}
        for path, entry in entries.items():
            if not entry.get("deleted"):
                projected[path] = int(entry.get("size", 0))
        for item in prepared:
            if item["op"] == "put":
                projected[item["path"]] = int(item["size"])
            elif item["op"] == "rename":
                size = projected.pop(item["path"], 0)
                projected[item["new_path"]] = size
            else:
                projected.pop(item["path"], None)
        total = sum(projected.values())
        if total > self.max_folder_bytes:
            raise QuotaExceeded(
                "同步目录超过配额（上限 "
                f"{self.max_folder_bytes // (1024 * 1024)} MB）"
            )

    def _blob_total_bytes_locked(self):
        total = 0
        try:
            for prefix_dir in self.blobs_dir.iterdir():
                if not prefix_dir.is_dir():
                    continue
                for blob in prefix_dir.iterdir():
                    if not blob.is_file():
                        continue
                    try:
                        total += blob.stat().st_size
                    except OSError:
                        continue
        except OSError:
            pass
        return total

    def storage_usage(self):
        with self._lock:
            return {
                "blob_bytes": self._blob_total_bytes_locked(),
                "blob_bytes_limit": self.max_total_blob_bytes,
                "folders": [self._summary(f) for f in self._data["folders"].values()],
            }

    def prune_unreferenced(self, grace_seconds=None):
        grace = self.prune_grace_seconds if grace_seconds is None else float(grace_seconds)
        with self._lock:
            return self._prune_blobs_locked(grace)

    def _prune_blobs_locked(self, grace_seconds=24 * 3600):
        """清理未被当前清单引用的旧 blob（保留宽限期，避免误删刚上传未提交的）。"""
        removed = 0
        try:
            referenced = set()
            for folder in self._data.get("folders", {}).values():
                for entry in (folder.get("entries") or {}).values():
                    if not entry.get("deleted") and entry.get("sha256"):
                        referenced.add(entry["sha256"])
            cutoff = time.time() - grace_seconds
            for prefix_dir in self.blobs_dir.iterdir():
                if not prefix_dir.is_dir():
                    continue
                for blob in prefix_dir.iterdir():
                    if not blob.is_file() or blob.name in referenced:
                        continue
                    try:
                        if blob.stat().st_mtime > cutoff:
                            continue
                        blob.unlink()
                        removed += 1
                    except OSError:
                        continue
        except OSError as exc:
            logger.warning("清理未引用 blob 失败: %s", exc)
        return removed


def get_folder_sync_store():
    """进程内单例（测试可重置 _STORE_INSTANCE 或直接构造新实例）。"""
    global _STORE_INSTANCE
    with _STORE_LOCK:
        if _STORE_INSTANCE is None:
            _STORE_INSTANCE = FolderSyncStore()
        return _STORE_INSTANCE


def reset_folder_sync_store(store=None):
    """测试用：替换/重置单例。"""
    global _STORE_INSTANCE
    with _STORE_LOCK:
        _STORE_INSTANCE = store
