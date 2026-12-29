"""客户端持续文件夹同步引擎。

模块职责见 docs/folder-sync-design.md：
- `plan_sync` 是纯函数：给定本地扫描、基线、远端增量，输出 push/pull/删除/冲突计划；
- `FolderSyncEngine` 执行一轮同步（HTTP 传输 + 文件系统落盘 + 提交 + 基线落盘）；
- `FolderSyncService` 在后台线程按间隔调度多个已启用目录，并写 status.json 给 GUI 读取。
"""

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import requests

from common.folder_sync_utils import (
    CONFLICT_MARKER,
    FOLDER_SYNC_DEFAULT_INTERVAL,
    FOLDER_SYNC_MAX_FILE_BYTES,
    FOLDER_SYNC_TEMP_SUFFIX,
    FolderPathError,
    conflict_copy_path,
    copy_file_atomic,
    is_excluded_name,
    join_local_path,
    normalize_rel_path,
    prune_folder_trash,
    read_json_or_default,
    sha256_file,
    state_root,
    trash_path,
    write_json_atomic,
)

logger = logging.getLogger(__name__)

_MISSING = object()
_DROP = "drop"
DEFAULT_TIMEOUT = (5, 30)
TRANSFER_TIMEOUT = (10, 120)
HISTORY_MAX_ENTRIES = 200
HISTORY_MAX_ITEMS = 200


class _ProgressReader:
    """包装上传文件对象，按读取字节数回报进度。"""

    def __init__(self, fh, total, callback):
        self._fh = fh
        self.total = int(total or 0)
        self.done = 0
        self._callback = callback

    def read(self, size=-1):
        data = self._fh.read(size)
        if data:
            self.done += len(data)
            try:
                self._callback(self.done, self.total)
            except Exception:  # noqa: BLE001 - 进度回调不能影响传输
                pass
        return data

    def __len__(self):
        return self.total

    def __getattr__(self, name):
        return getattr(self._fh, name)


def _meta(sha256, size, mtime_ns, state="synced"):
    return {
        "sha256": sha256,
        "size": int(size),
        "mtime_ns": int(mtime_ns),
        "state": state,
    }


def _sha(entry):
    return entry.get("sha256") if isinstance(entry, dict) else ""


def unique_conflict_path(rel_path, device, taken, now=None):
    """生成不与现有路径冲突的冲突副本相对路径。"""
    candidate = conflict_copy_path(rel_path, device, now)
    if candidate not in taken:
        return candidate
    directory, name = (candidate.rsplit("/", 1) if "/" in candidate else ("", candidate))
    stem, ext = (name.rsplit(".", 1) if "." in name and not name.startswith(".") else (name, ""))
    index = 2
    while True:
        suffix = f" ({index})"
        probe_name = f"{stem}{suffix}.{ext}" if ext else f"{name}{suffix}"
        probe = f"{directory}/{probe_name}" if directory else probe_name
        if probe not in taken:
            return probe
        index += 1


def plan_sync(local, baseline, remote_entries, remote_full, sync_deletes,
              device, now=None, ignored_paths=None):
    """三方差分，纯函数。

    参数：
      local: {path: {sha256,size,mtime_ns}} 本地扫描结果
      baseline: {path: {sha256,size,mtime_ns,state}} 上次对齐基线
      remote_entries: 服务端清单条目（全量或自 server_revision 的增量）
      remote_full: manifest 返回的 full 标志
      sync_deletes: 是否传播删除
      ignored_paths: 本轮本地读取失败/超限的文件，保持基线不动
    返回计划 dict（见函数末尾）。
    """
    baseline = baseline or {}
    local = local or {}
    ignored = set(ignored_paths or ())

    remote_ops = {}  # path -> entry dict | None(删除) | _DROP(仅清基线)
    if remote_full:
        present = {}
        for entry in remote_entries:
            if entry.get("deleted"):
                continue
            path = entry["path"]
            present[path] = entry
            base = baseline.get(path)
            if base is None or _sha(base) != _sha(entry):
                remote_ops[path] = entry
        for path, base in baseline.items():
            if path in present:
                continue
            state = base.get("state", "synced")
            if state == "synced":
                remote_ops[path] = None
            elif state == "local_absent":
                remote_ops[path] = _DROP
            # kept_local：远端本来就没有该文件，保持基线不动
    else:
        for entry in remote_entries:
            path = entry["path"]
            base = baseline.get(path)
            if entry.get("deleted"):
                if base is None:
                    continue
                state = base.get("state", "synced")
                if state == "synced":
                    remote_ops[path] = None
                elif state == "local_absent":
                    remote_ops[path] = _DROP
                # kept_local：远端再次声明删除，本地仍保留，无需动作
                continue
            if base is None or _sha(base) != _sha(entry):
                remote_ops[path] = entry

    pushes = []
    pulls = []
    deletes_local = []
    deletes_remote = []
    conflicts = []
    renames = []
    local_renames = []
    new_base = {}
    handled = set()

    # 重命名识别（按哈希）：本地旧路径消失、新路径出现且内容相同，远端旧路径未变。
    local_new_by_sha = {}
    for path in sorted(local):
        if path in baseline or path in ignored or path in remote_ops:
            continue
        local_new_by_sha.setdefault(local[path]["sha256"], []).append(path)
    for old_path in sorted(baseline):
        if old_path in handled or old_path in local or old_path in ignored:
            continue
        if old_path in remote_ops:
            continue
        base_entry = baseline[old_path]
        if base_entry.get("state", "synced") != "synced":
            continue
        sha = _sha(base_entry)
        candidates = [
            q for q in local_new_by_sha.get(sha, [])
            if q not in handled
        ]
        if not candidates:
            continue
        new_path = candidates[0]
        lf = local[new_path]
        handled.add(old_path)
        handled.add(new_path)
        if sync_deletes:
            renames.append({
                "path": old_path,
                "new_path": new_path,
                "sha256": lf["sha256"],
                "size": lf["size"],
                "mtime_ns": lf["mtime_ns"],
            })
            new_base[new_path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
        else:
            # 删除不传播：保留远端旧路径，仅新增新路径（复用服务端已有 blob）
            pushes.append({
                "path": new_path,
                "local_path": new_path,
                "sha256": lf["sha256"],
                "size": lf["size"],
                "mtime_ns": lf["mtime_ns"],
                "skip_upload": True,
            })
            new_base[new_path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            new_base[old_path] = {
                "sha256": base_entry["sha256"],
                "size": int(base_entry["size"]),
                "mtime_ns": int(base_entry["mtime_ns"]),
                "state": "local_absent",
            }

    # 远端重命名识别：远端旧路径 tombstone + 新路径同哈希，本地旧路径未改且新路径缺失。
    remote_deleted_by_sha = {}
    for path in sorted(remote_ops):
        if remote_ops[path] is not None or path in ignored:
            continue
        base_entry = baseline.get(path)
        if not base_entry or base_entry.get("state", "synced") != "synced":
            continue
        sha = _sha(base_entry)
        if sha:
            remote_deleted_by_sha.setdefault(sha, []).append(path)
    for new_path in sorted(remote_ops):
        rp = remote_ops[new_path]
        if not isinstance(rp, dict) or new_path in ignored or new_path in baseline:
            continue
        if new_path in local or not rp.get("sha256"):
            continue
        old_path = None
        for candidate_old in remote_deleted_by_sha.get(rp["sha256"], []):
            if candidate_old in handled:
                continue
            lf_old = local.get(candidate_old)
            base_old = baseline.get(candidate_old)
            if (
                lf_old is not None and base_old is not None
                and lf_old["sha256"] == _sha(base_old)
            ):
                old_path = candidate_old
                break
        if old_path is None:
            continue
        handled.add(old_path)
        handled.add(new_path)
        rp_meta = _meta(
            rp["sha256"], rp["size"], rp.get("mtime_ns", 0)
        )
        if sync_deletes:
            local_renames.append({
                "from": old_path,
                "to": new_path,
                "delete_source": True,
                "sha256": rp["sha256"],
                "size": rp["size"],
                "mtime_ns": rp.get("mtime_ns", 0),
            })
            new_base[new_path] = rp_meta
        else:
            # 删除不传播：复制一份到新路径，旧路径保留为 kept_local
            local_renames.append({
                "from": old_path,
                "to": new_path,
                "delete_source": False,
                "sha256": rp["sha256"],
                "size": rp["size"],
                "mtime_ns": rp.get("mtime_ns", 0),
            })
            base_old = baseline[old_path]
            new_base[new_path] = rp_meta
            new_base[old_path] = _meta(
                base_old["sha256"], base_old["size"], base_old["mtime_ns"],
                state="kept_local",
            )

    taken = set(local) | set(baseline) | set(remote_ops)
    all_paths = sorted(set(local) | set(baseline) | set(remote_ops))

    for path in all_paths:
        if path in handled:
            continue
        if path in ignored:
            if path in baseline:
                new_base[path] = dict(baseline[path])
            continue
        lf = local.get(path)
        base = baseline.get(path)
        state = base.get("state", "synced") if base else None
        rp = remote_ops.get(path, _MISSING)

        if rp is _DROP:
            if lf is not None:
                pushes.append({
                    "path": path,
                    "local_path": path,
                    "sha256": lf["sha256"],
                    "size": lf["size"],
                    "mtime_ns": lf["mtime_ns"],
                })
                new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            continue

        local_changed = False
        local_deleted = False
        if lf is not None:
            if base is None:
                local_changed = True
            elif state == "local_absent":
                local_changed = lf["sha256"] != base["sha256"]
            elif state == "kept_local":
                local_changed = lf["sha256"] != base["sha256"]
            else:
                local_changed = lf["sha256"] != base["sha256"]
        elif base is not None:
            if state == "synced":
                local_deleted = True
            elif state == "local_absent":
                local_deleted = False
            elif state == "kept_local":
                # 远端已删、本地现在也删了：只是清掉基线，不需要同步
                if rp is _MISSING or rp is None:
                    continue

        remote_put = isinstance(rp, dict)
        remote_deleted = rp is None

        if remote_put and not local_changed and not local_deleted:
            if lf is not None and lf["sha256"] == rp["sha256"]:
                new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
                continue
            if lf is not None and state == "kept_local":
                # 远端重新出现了不同内容：保留本地为冲突副本，原路径取远端
                copy_path = unique_conflict_path(path, device, taken, now)
                taken.add(copy_path)
                conflicts.append({"path": path, "copy_path": copy_path})
                pulls.append({
                    "path": path,
                    "sha256": rp["sha256"],
                    "size": rp["size"],
                    "mtime_ns": rp["mtime_ns"],
                })
                pushes.append({
                    "path": copy_path,
                    "local_path": copy_path,
                    "sha256": lf["sha256"],
                    "size": lf["size"],
                    "mtime_ns": lf["mtime_ns"],
                })
                new_base[path] = _meta(rp["sha256"], rp["size"], rp["mtime_ns"])
                new_base[copy_path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
                continue
            if lf is not None and lf["sha256"] != rp["sha256"]:
                # 本地保持不变但远端更新：正常拉取远端
                pulls.append({
                    "path": path,
                    "sha256": rp["sha256"],
                    "size": rp["size"],
                    "mtime_ns": rp["mtime_ns"],
                })
                new_base[path] = _meta(rp["sha256"], rp["size"], rp["mtime_ns"])
                continue
            # 本地不存在：拉取远端
            pulls.append({
                "path": path,
                "sha256": rp["sha256"],
                "size": rp["size"],
                "mtime_ns": rp["mtime_ns"],
            })
            new_base[path] = _meta(rp["sha256"], rp["size"], rp["mtime_ns"])
            continue

        if remote_put and (local_changed or local_deleted):
            if local_changed and lf is not None:
                if lf["sha256"] == rp["sha256"]:
                    new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
                else:
                    copy_path = unique_conflict_path(path, device, taken, now)
                    taken.add(copy_path)
                    conflicts.append({"path": path, "copy_path": copy_path})
                    pulls.append({
                        "path": path,
                        "sha256": rp["sha256"],
                        "size": rp["size"],
                        "mtime_ns": rp["mtime_ns"],
                    })
                    pushes.append({
                        "path": copy_path,
                        "local_path": copy_path,
                        "sha256": lf["sha256"],
                        "size": lf["size"],
                        "mtime_ns": lf["mtime_ns"],
                    })
                    new_base[path] = _meta(rp["sha256"], rp["size"], rp["mtime_ns"])
                    new_base[copy_path] = _meta(
                        lf["sha256"], lf["size"], lf["mtime_ns"]
                    )
                continue
            # 本地已删但远端已修改：保留远端修改（删除 vs 修改，倾向保留数据）
            pulls.append({
                "path": path,
                "sha256": rp["sha256"],
                "size": rp["size"],
                "mtime_ns": rp["mtime_ns"],
            })
            new_base[path] = _meta(rp["sha256"], rp["size"], rp["mtime_ns"])
            continue

        if remote_deleted:
            if local_changed and lf is not None:
                # 本地改过：保留本地并重新推上去
                pushes.append({
                    "path": path,
                    "local_path": path,
                    "sha256": lf["sha256"],
                    "size": lf["size"],
                    "mtime_ns": lf["mtime_ns"],
                })
                new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
                continue
            if local_deleted:
                continue
            if lf is not None:
                if sync_deletes:
                    deletes_local.append(path)
                    continue
                new_base[path] = _meta(
                    lf["sha256"], lf["size"], lf["mtime_ns"], state="kept_local"
                )
                continue
            continue

        # 远端无变化（rp is _MISSING）
        if local_changed and lf is not None:
            pushes.append({
                "path": path,
                "local_path": path,
                "sha256": lf["sha256"],
                "size": lf["size"],
                "mtime_ns": lf["mtime_ns"],
            })
            new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            continue
        if local_deleted:
            if sync_deletes:
                deletes_remote.append(path)
            else:
                new_base[path] = {
                    "sha256": base["sha256"],
                    "size": int(base["size"]),
                    "mtime_ns": int(base["mtime_ns"]),
                    "state": "local_absent",
                }
            continue
        if lf is not None and base is not None:
            if state == "kept_local":
                new_base[path] = _meta(
                    lf["sha256"], lf["size"], lf["mtime_ns"], state="kept_local"
                )
            elif state == "local_absent" and lf["sha256"] == base["sha256"]:
                new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            elif state == "local_absent":
                # 本地重新创建了不同内容：按本地修改推送
                pushes.append({
                    "path": path,
                    "local_path": path,
                    "sha256": lf["sha256"],
                    "size": lf["size"],
                    "mtime_ns": lf["mtime_ns"],
                })
                new_base[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            else:
                new_base[path] = dict(base)
            continue
        if lf is None and base is not None:
            state = base.get("state", "synced")
            if state == "local_absent":
                new_base[path] = dict(base)
            # synced 已在 local_deleted 分支处理；kept_local 已在上面 continue
            continue

    return {
        "pushes": pushes,
        "pulls": pulls,
        "deletes_local": deletes_local,
        "deletes_remote": deletes_remote,
        "conflicts": conflicts,
        "renames": renames,
        "local_renames": local_renames,
        "new_baseline": new_base,
    }


class FolderSyncError(Exception):
    pass


class FolderSyncEngine:
    """单个同步目录的同步引擎（不启动线程，由 Service 或测试直接调用）。"""

    def __init__(self, base_dir, server_host, server_port, key, device, entry,
                 base_url=None, session=None, max_file_bytes=FOLDER_SYNC_MAX_FILE_BYTES,
                 progress_callback=None):
        self.base_dir = Path(base_dir)
        self.max_file_bytes = int(max_file_bytes)
        self.progress_callback = progress_callback
        self.server_host = server_host
        self.server_port = int(server_port)
        self.key = key
        self.device = device
        self.entry = dict(entry)
        self.folder_id = self.entry.get("folder_id", "")
        self.root_path = Path(self.entry.get("path") or "")
        self.name = self.entry.get("name") or self.folder_id
        self.sync_deletes = bool(self.entry.get("sync_deletes"))
        direction = str(self.entry.get("direction") or "both").strip().lower()
        self.direction = direction if direction in ("both", "upload", "download") else "both"
        self.base_url = (base_url or f"http://{server_host}:{self.server_port}").rstrip("/")
        self.session = session or requests.Session()
        root = state_root(self.base_dir)
        self.state_path = root / "state" / f"{self.folder_id}.json"
        self.scan_path = root / "scan" / f"{self.folder_id}.json"
        self.history_path = root / "history" / f"{self.folder_id}.json"

    # ---------- HTTP ----------
    def _headers(self):
        return {"key": self.key}

    def _manifest_url(self):
        return f"{self.base_url}/folder_sync/manifest/{self.folder_id}"

    def _blob_url(self, sha256):
        return f"{self.base_url}/folder_sync/blob/{self.folder_id}/{sha256}"

    def fetch_manifest(self, since=None):
        params = {"device": self.device}
        if since is not None:
            params["since"] = str(since)
        resp = self.session.get(
            self._manifest_url(), params=params, headers=self._headers(),
            timeout=DEFAULT_TIMEOUT,
        )
        if resp.status_code != 200:
            raise FolderSyncError(
                f"获取清单失败 HTTP {resp.status_code}: {resp.text[:200]}"
            )
        data = resp.json()
        if not isinstance(data, dict) or data.get("status") != "ok":
            raise FolderSyncError(f"清单响应异常: {str(data)[:200]}")
        return data

    def _emit_progress(self, **info):
        callback = self.progress_callback
        if callback is None:
            return
        try:
            callback(self.folder_id, dict(info))
        except Exception:  # noqa: BLE001 - 进度展示失败不能影响同步
            logger.debug("同步进度回调失败", exc_info=True)

    def upload_blob(self, sha256, local_path, progress=None):
        total = 0
        try:
            total = os.path.getsize(local_path)
        except OSError:
            total = 0
        with open(local_path, "rb") as fh:
            data = _ProgressReader(fh, total, progress) if progress else fh
            resp = self.session.put(
                self._blob_url(sha256), data=data, headers=self._headers(),
                params={"device": self.device},
                timeout=TRANSFER_TIMEOUT,
            )
        if resp.status_code != 200:
            raise FolderSyncError(
                f"上传 blob 失败 HTTP {resp.status_code}: {resp.text[:200]}"
            )
        result = resp.json()
        if result.get("status") != "ok":
            raise FolderSyncError(f"上传 blob 响应异常: {str(result)[:200]}")

    def download_blob(self, sha256, rel_path, mtime_ns, progress=None):
        target = join_local_path(self.root_path, rel_path)
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(
            dir=parent, prefix=".syncclipboard-", suffix=FOLDER_SYNC_TEMP_SUFFIX
        )
        os.close(fd)
        try:
            digest = hashlib.sha256()
            with self.session.get(
                self._blob_url(sha256), headers=self._headers(), stream=True,
                params={"device": self.device},
                timeout=TRANSFER_TIMEOUT,
            ) as resp:
                if resp.status_code != 200:
                    raise FolderSyncError(
                        f"下载 blob 失败 HTTP {resp.status_code}: {resp.text[:200]}"
                    )
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                with open(temp_path, "wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if not chunk:
                            continue
                        digest.update(chunk)
                        fh.write(chunk)
                        done += len(chunk)
                        if progress is not None:
                            try:
                                progress(done, total)
                            except Exception:  # noqa: BLE001
                                pass
                    fh.flush()
                    os.fsync(fh.fileno())
            actual = digest.hexdigest()
            if actual != sha256:
                raise FolderSyncError(
                    f"下载内容校验失败: 期望 {sha256[:12]} 实际 {actual[:12]}"
                )
            os.replace(temp_path, target)
            if mtime_ns and mtime_ns > 0:
                try:
                    os.utime(target, ns=(int(mtime_ns), int(mtime_ns)))
                except OSError:
                    pass
        except Exception:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
            raise

    def commit(self, base_revision, changes):
        resp = self.session.post(
            f"{self.base_url}/folder_sync/commit",
            json={
                "folder_id": self.folder_id,
                "device": self.device,
                "base_revision": int(base_revision),
                "changes": changes,
            },
            headers=self._headers(),
            timeout=DEFAULT_TIMEOUT,
        )
        if resp.status_code not in (200, 409):
            raise FolderSyncError(
                f"提交失败 HTTP {resp.status_code}: {resp.text[:200]}"
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise FolderSyncError("提交响应不是合法 JSON") from exc
        if not isinstance(data, dict):
            raise FolderSyncError("提交响应格式异常")
        return data

    # ---------- 本地状态 ----------
    def load_state(self):
        data = read_json_or_default(self.state_path, {})
        files = data.get("files")
        return {
            "server_revision": data.get("server_revision"),
            "files": files if isinstance(files, dict) else {},
        }

    def save_state(self, revision, files):
        payload = {
            "version": 1,
            "folder_id": self.folder_id,
            "server_revision": revision,
            "files": files,
        }
        write_json_atomic(self.state_path, payload)

    def _load_scan_cache(self):
        data = read_json_or_default(self.scan_path, {})
        files = data.get("files")
        return files if isinstance(files, dict) else {}

    def _append_history(self, event):
        data = read_json_or_default(self.history_path, {})
        entries = data.get("entries") if isinstance(data, dict) else None
        rows = list(entries) if isinstance(entries, list) else []
        rows.append(event)
        rows = rows[-HISTORY_MAX_ENTRIES:]
        payload = {
            "version": 1,
            "folder_id": self.folder_id,
            "name": self.name,
            "entries": rows,
        }
        write_json_atomic(self.history_path, payload)

    def _record_plan_history(self, plan, revision, attempts):
        renames = plan.get("renames", [])
        local_renames = plan.get("local_renames", [])
        items = []
        for item in renames:
            items.append({
                "action": "rename",
                "path": item["path"],
                "new_path": item["new_path"],
            })
        for item in local_renames:
            items.append({
                "action": "rename" if item.get("delete_source") else "copy",
                "path": item["from"],
                "new_path": item["to"],
            })
        for conflict in plan["conflicts"]:
            items.append({
                "action": "conflict",
                "path": conflict["path"],
                "copy_path": conflict["copy_path"],
            })
        for item in plan["pushes"]:
            items.append({"action": "upload", "path": item["path"]})
        for item in plan["pulls"]:
            items.append({"action": "download", "path": item["path"]})
        for path in plan["deletes_local"]:
            items.append({"action": "delete_local", "path": path})
        for path in plan["deletes_remote"]:
            items.append({"action": "delete_remote", "path": path})
        if not items:
            return
        truncated = len(items) > HISTORY_MAX_ITEMS
        transferred_bytes = sum(
            int(item.get("size") or 0) for item in plan["pulls"]
        ) + sum(
            int(item.get("size") or 0) for item in plan["pushes"]
            if not item.get("skip_upload")
        )
        event = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "folder_id": self.folder_id,
            "name": self.name,
            "device": self.device,
            "direction": self.direction,
            "revision": int(revision),
            "pushed": len(plan["pushes"]) + len(renames),
            "pulled": len(plan["pulls"]) + len(local_renames),
            "renamed": len(renames) + len(local_renames),
            "deleted_local": len(plan["deletes_local"]),
            "deleted_remote": len(plan["deletes_remote"]),
            "conflicts": len(plan["conflicts"]),
            "attempts": int(attempts),
            "bytes": int(transferred_bytes),
            "items": items[:HISTORY_MAX_ITEMS],
            "items_truncated": truncated,
        }
        self._append_history(event)

    def record_error(self, message):
        self._append_history({
            "time": datetime.now().isoformat(timespec="seconds"),
            "folder_id": self.folder_id,
            "name": self.name,
            "device": self.device,
            "direction": self.direction,
            "revision": None,
            "pushed": 0,
            "pulled": 0,
            "renamed": 0,
            "deleted_local": 0,
            "deleted_remote": 0,
            "conflicts": 0,
            "bytes": 0,
            "error": str(message or "")[:300],
            "items": [],
        })

    def scan_local(self):
        """扫描本地同步目录，返回 (files, ignored_paths)。"""
        files = {}
        ignored = set()
        if not os.path.isdir(self.root_path):
            raise FolderSyncError(f"本地同步目录不存在: {self.root_path}")
        try:
            prune_folder_trash(self.root_path)
        except OSError as exc:
            logger.debug("清理同步回收站失败: %s", exc)
        cache = self._load_scan_cache()
        new_cache = {}
        for current, subdirs, names in os.walk(self.root_path, followlinks=False):
            subdirs[:] = [
                d for d in subdirs
                if not os.path.islink(os.path.join(current, d))
                and not is_excluded_name(d)
            ]
            for name in names:
                if is_excluded_name(name):
                    continue
                full = os.path.join(current, name)
                if os.path.islink(full):
                    continue
                rel_os = os.path.relpath(full, self.root_path)
                rel = rel_os.replace(os.sep, "/")
                try:
                    rel = normalize_rel_path(rel)
                except FolderPathError:
                    ignored.add(rel_os.replace(os.sep, "/"))
                    continue
                try:
                    stat = os.stat(full)
                except OSError:
                    ignored.add(rel)
                    continue
                if not os.path.isfile(full):
                    continue
                size = stat.st_size
                mtime_ns = stat.st_mtime_ns
                if size > self.max_file_bytes:
                    ignored.add(rel)
                    continue
                cached = cache.get(rel)
                if (
                    isinstance(cached, dict)
                    and cached.get("size") == size
                    and cached.get("mtime_ns") == mtime_ns
                    and isinstance(cached.get("sha256"), str)
                ):
                    sha = cached["sha256"]
                else:
                    try:
                        sha = sha256_file(full)
                    except OSError:
                        ignored.add(rel)
                        continue
                    mtime_ns = os.stat(full).st_mtime_ns
                files[rel] = {
                    "sha256": sha,
                    "size": size,
                    "mtime_ns": mtime_ns,
                }
                new_cache[rel] = dict(files[rel])
        write_json_atomic(self.scan_path, {"version": 1, "files": new_cache})
        return files, ignored

    # ---------- 同步一轮 ----------
    def sync_once(self, max_attempts=3):
        if not self.folder_id:
            raise FolderSyncError("缺少 folder_id")
        state = self.load_state()
        base = state["files"]
        revision = state["server_revision"]
        self._emit_progress(phase="scanning", action="", path="",
                            done=0, total=0, bytes_done=0, bytes_total=0)
        local, ignored = self.scan_local()
        last_error = None
        for attempt in range(max_attempts):
            self._emit_progress(phase="manifest", action="", path="",
                                done=0, total=0, bytes_done=0, bytes_total=0)
            if self.direction == "upload":
                plan = self._plan_upload_only(local, base, ignored)
                manifest_rev = revision if isinstance(revision, int) else 0
            else:
                manifest = self.fetch_manifest(
                    revision if self.direction == "both" else None
                )
                remote_entries = manifest.get("entries") or []
                remote_full = bool(manifest.get("full"))
                manifest_rev = int(manifest.get("revision", 0))
                plan = plan_sync(
                    local, base, remote_entries, remote_full,
                    self.sync_deletes, self.device, ignored_paths=ignored,
                )
                if self.direction == "download":
                    plan["pushes"] = []
                    plan["deletes_remote"] = []
                    plan["renames"] = []
                    new_baseline = {}
                    for entry in remote_entries:
                        path = entry["path"]
                        if entry.get("deleted") or path in ignored:
                            continue
                        new_baseline[path] = _meta(
                            entry["sha256"], entry["size"], entry.get("mtime_ns", 0)
                        )
                    plan["new_baseline"] = new_baseline
            try:
                self._execute_plan(plan)
            except FolderPathError as exc:
                raise FolderSyncError(str(exc)) from exc
            changes = [
                {
                    "op": "put",
                    "path": item["path"],
                    "sha256": item["sha256"],
                    "size": item["size"],
                    "mtime_ns": item["mtime_ns"],
                }
                for item in plan["pushes"]
            ] + [
                {"op": "delete", "path": path}
                for path in plan["deletes_remote"]
            ] + [
                {
                    "op": "rename",
                    "path": item["path"],
                    "new_path": item["new_path"],
                }
                for item in plan.get("renames", [])
            ]
            self._emit_progress(phase="commit", action="", path="",
                                done=0, total=0, bytes_done=0, bytes_total=0)
            if changes:
                result = self.commit(manifest_rev, changes)
                if result.get("status") == "conflict":
                    last_error = "提交冲突，正在重试"
                    # 本地文件系统已被本轮拉取/删除/冲突副本改变，重新扫描
                    local, ignored = self.scan_local()
                    continue
                new_revision = int(result.get("revision", manifest_rev))
            else:
                new_revision = manifest_rev
            self.save_state(new_revision, plan["new_baseline"])
            try:
                self._record_plan_history(plan, new_revision, attempt + 1)
            except OSError as exc:
                logger.debug("写同步历史失败: %s", exc)
            return {
                "folder_id": self.folder_id,
                "revision": new_revision,
                "pushed": len(plan["pushes"]) + len(plan.get("renames", [])),
                "pulled": len(plan["pulls"]) + len(plan.get("local_renames", [])),
                "renamed": len(plan.get("renames", [])) + len(
                    plan.get("local_renames", [])
                ),
                "deleted_local": len(plan["deletes_local"]),
                "deleted_remote": len(plan["deletes_remote"]),
                "conflicts": len(plan["conflicts"]),
                "attempts": attempt + 1,
            }
        raise FolderSyncError(last_error or "多次尝试后仍无法提交")

    def _plan_upload_only(self, local, baseline, ignored):
        """仅上传：只把本地新增/修改推送到服务端，忽略远端变化。"""
        baseline = baseline or {}
        ignored = set(ignored or ())
        pushes = []
        deletes_remote = []
        new_baseline = {}
        for path in sorted(set(local) | set(baseline)):
            if path in ignored:
                if path in baseline:
                    new_baseline[path] = dict(baseline[path])
                continue
            lf = local.get(path)
            base = baseline.get(path)
            if lf is None:
                if (
                    base is not None
                    and base.get("state", "synced") == "synced"
                    and self.sync_deletes
                ):
                    deletes_remote.append(path)
                continue
            new_baseline[path] = _meta(lf["sha256"], lf["size"], lf["mtime_ns"])
            if base is None or _sha(base) != lf["sha256"]:
                pushes.append({
                    "path": path,
                    "local_path": path,
                    "sha256": lf["sha256"],
                    "size": lf["size"],
                    "mtime_ns": lf["mtime_ns"],
                })
        return {
            "pushes": pushes,
            "pulls": [],
            "deletes_local": [],
            "deletes_remote": deletes_remote,
            "conflicts": [],
            "new_baseline": new_baseline,
        }

    def _execute_plan(self, plan):
        pulls = plan["pulls"]
        pushes = [p for p in plan["pushes"] if not p.get("skip_upload")]
        conflicts = plan["conflicts"]
        local_renames = plan.get("local_renames", [])
        deletes_local = plan["deletes_local"]
        total = (len(conflicts) + len(local_renames) + len(pulls)
                 + len(deletes_local) + len(pushes))
        bytes_total = (
            sum(int(p.get("size") or 0) for p in pulls)
            + sum(int(p.get("size") or 0) for p in pushes)
        )
        done = 0
        bytes_done = 0

        def emit(action, path, **extra):
            payload = {
                "phase": "execute", "action": action, "path": path,
                "done": done, "total": total,
                "bytes_done": bytes_done, "bytes_total": bytes_total,
            }
            payload.update(extra)
            self._emit_progress(**payload)

        for conflict in conflicts:
            emit("conflict", conflict["copy_path"])
            src = join_local_path(self.root_path, conflict["path"])
            dst = join_local_path(self.root_path, conflict["copy_path"])
            copy_file_atomic(src, dst)
            logger.warning("检测到冲突，已生成副本: %s", conflict["copy_path"])
            done += 1
            emit("conflict", conflict["copy_path"])
        for item in local_renames:
            action = "rename" if item.get("delete_source") else "copy"
            emit(action, item["to"])
            src = join_local_path(self.root_path, item["from"])
            dst = join_local_path(self.root_path, item["to"])
            if os.path.exists(src):
                if item.get("delete_source"):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    os.replace(src, dst)
                else:
                    copy_file_atomic(src, dst)
                logger.info("识别到重命名: %s -> %s", item["from"], item["to"])
            done += 1
            emit(action, item["to"])
        for pull in pulls:
            path = pull["path"]
            emit("download", path)
            base_done = bytes_done

            def on_pull_progress(current, _total, base_done=base_done, path=path):
                emit("download", path,
                     bytes_done=base_done + int(current or 0),
                     bytes_total=max(bytes_total, base_done + int(_total or 0)))

            self.download_blob(
                pull["sha256"], path, pull["mtime_ns"], progress=on_pull_progress,
            )
            bytes_done += int(pull.get("size") or 0)
            done += 1
            emit("download", path)
        for path in deletes_local:
            emit("delete_local", path)
            self._move_to_trash(path)
            done += 1
            emit("delete_local", path)
        for push in pushes:
            path = push["path"]
            emit("upload", path)
            src = join_local_path(self.root_path, push.get("local_path") or path)
            base_done = bytes_done

            def on_push_progress(current, _total, base_done=base_done, path=path):
                emit("upload", path,
                     bytes_done=base_done + int(current or 0),
                     bytes_total=max(bytes_total, base_done + int(_total or 0)))

            self.upload_blob(push["sha256"], src, progress=on_push_progress)
            bytes_done += int(push.get("size") or 0)
            done += 1
            emit("upload", path)

    def _move_to_trash(self, rel_path):
        """删除传播时不直接删文件，移到同步根内 `.syncclipboard-trash/<时间戳>/`。"""
        src = join_local_path(self.root_path, rel_path)
        if not os.path.exists(src):
            return
        dst = trash_path(self.root_path, rel_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            os.replace(src, dst)
        except OSError:
            copy_file_atomic(src, dst)
            os.remove(src)
        logger.info("远端删除已移入回收站: %s -> %s", rel_path, dst)


class FolderSyncService:
    """后台调度所有已启用的同步目录。"""

    def __init__(self, base_dir, server_host, server_port, key, device, entries,
                 poll_seconds=1.0, max_file_bytes=FOLDER_SYNC_MAX_FILE_BYTES):
        self.base_dir = Path(base_dir)
        self.server_host = server_host
        self.server_port = int(server_port)
        self.key = key
        self.device = device
        self.max_file_bytes = int(max_file_bytes)
        self.entries = [dict(e) for e in (entries or [])]
        self.poll_seconds = poll_seconds
        root = state_root(self.base_dir)
        self.trigger_dir = root / "trigger"
        self.status_path = root / "status.json"
        self._engines = {}
        self._statuses = {}
        self._next_due = {}
        self._backoff = {}
        self._progress_writes = {}
        self._progress_keys = {}
        self._stop = threading.Event()
        self._thread = None
        for entry in self.entries:
            folder_id = entry.get("folder_id")
            if not folder_id:
                continue
            self._statuses[folder_id] = {
                "folder_id": folder_id,
                "name": entry.get("name") or folder_id,
                "path": entry.get("path") or "",
                "enabled": bool(entry.get("enabled", True)),
                "sync_deletes": bool(entry.get("sync_deletes", False)),
                "direction": str(entry.get("direction") or "both"),
                "interval_seconds": int(
                    entry.get("interval_seconds") or FOLDER_SYNC_DEFAULT_INTERVAL
                ),
                "state": "idle",
                "last_sync_at": "",
                "last_error": "",
                "pushed": 0,
                "pulled": 0,
                "conflicts": 0,
                "renamed": 0,
                "attempts": 0,
                "progress": {},
            }
            if entry.get("enabled", True):
                self._engines[folder_id] = FolderSyncEngine(
                    self.base_dir, server_host, server_port, key, device, entry,
                    max_file_bytes=self.max_file_bytes,
                    progress_callback=self._on_progress,
                )
                self._next_due[folder_id] = 0.0
                self._backoff[folder_id] = 0.0

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="folder-sync", daemon=True
        )
        self._thread.start()

    def stop(self, timeout=5):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def sync_folder_now(self, folder_id):
        """写触发文件，让调度线程尽快执行该目录一轮。"""
        if folder_id not in self._engines:
            return False
        try:
            self.trigger_dir.mkdir(parents=True, exist_ok=True)
            (self.trigger_dir / folder_id).write_text("1", encoding="utf-8")
            return True
        except OSError:
            return False

    def wake_folder(self, folder_id=""):
        """服务端变更唤醒：立即触发指定目录（或全部）同步。"""
        folder_id = str(folder_id or "").strip()
        targets = [folder_id] if folder_id else list(self._engines.keys())
        triggered = False
        try:
            self.trigger_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        for target in targets:
            if target not in self._engines:
                continue
            try:
                (self.trigger_dir / target).write_text("1", encoding="utf-8")
                triggered = True
            except OSError:
                continue
        return triggered

    def _consume_trigger(self, folder_id):
        path = self.trigger_dir / folder_id
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
            return True
        return False

    def _on_progress(self, folder_id, event):
        status = self._statuses.get(folder_id)
        if status is None:
            return
        status["state"] = "syncing"
        status["progress"] = dict(event)
        now = time.monotonic()
        key = (event.get("phase"), event.get("action"), event.get("path"))
        done = int(event.get("done") or 0)
        total = int(event.get("total") or 0)
        finished_item = bool(total and done >= total)
        last = self._progress_writes.get(folder_id, 0.0)
        last_key = self._progress_keys.get(folder_id)
        if (
            finished_item
            or key != last_key
            or last == 0.0
            or now - last >= 0.25
        ):
            self._progress_keys[folder_id] = key
            self._progress_writes[folder_id] = now
            self._write_status()

    def _write_status(self):
        payload = {
            "updated_at": datetime.now().isoformat(timespec="seconds"),
            "folders": list(self._statuses.values()),
        }
        try:
            write_json_atomic(self.status_path, payload)
        except OSError as exc:
            logger.warning("写同步状态失败: %s", exc)

    def _run(self):
        self._write_status()
        while not self._stop.is_set():
            now = time.time()
            for entry in self.entries:
                if self._stop.is_set():
                    break
                folder_id = entry.get("folder_id")
                engine = self._engines.get(folder_id)
                if engine is None:
                    continue
                triggered = self._consume_trigger(folder_id)
                if not triggered and now < self._next_due.get(folder_id, 0.0):
                    continue
                self._sync_one(folder_id, engine)
            self._stop.wait(self.poll_seconds)

    def _sync_one(self, folder_id, engine):
        status = self._statuses[folder_id]
        status["state"] = "syncing"
        status["progress"] = {
            "phase": "scanning", "action": "", "path": "",
            "done": 0, "total": 0, "bytes_done": 0, "bytes_total": 0,
        }
        self._progress_keys.pop(folder_id, None)
        self._progress_writes[folder_id] = 0.0
        self._write_status()
        try:
            result = engine.sync_once()
            status["state"] = "idle"
            status["progress"] = {}
            status["last_sync_at"] = datetime.now().isoformat(timespec="seconds")
            status["last_error"] = ""
            status["pushed"] = result["pushed"]
            status["pulled"] = result["pulled"]
            status["conflicts"] = result["conflicts"]
            status["renamed"] = int(result.get("renamed") or 0)
            status["attempts"] = result["attempts"]
            interval = max(5, int(status.get("interval_seconds") or 15))
            self._next_due[folder_id] = time.time() + interval
            self._backoff[folder_id] = 0.0
            if result["pushed"] or result["pulled"] or result["conflicts"]:
                logger.info(
                    "同步目录 %s: 上传 %s / 下载 %s / 冲突 %s（rev %s）",
                    status["name"], result["pushed"], result["pulled"],
                    result["conflicts"], result["revision"],
                )
        except Exception as exc:  # noqa: BLE001 - 单目录失败不能拖垮其它目录
            status["state"] = "error"
            status["progress"] = {}
            status["last_error"] = str(exc)[:300]
            current = self._backoff.get(folder_id, 0.0)
            new_backoff = 15.0 if current <= 0 else min(current * 2, 300.0)
            self._backoff[folder_id] = new_backoff
            self._next_due[folder_id] = time.time() + new_backoff
            logger.warning("同步目录 %s 失败（%ss 后重试）: %s",
                           status["name"], int(new_backoff), exc)
            try:
                engine.record_error(str(exc))
            except OSError:
                pass
        self._write_status()
