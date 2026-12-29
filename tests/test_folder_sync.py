"""持续文件夹同步（docs/folder-sync-design.md）的单元与集成测试。"""

import hashlib
import json
import socket
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import requests
from werkzeug.serving import make_server

from client.folder_sync import (
    FolderSyncEngine,
    FolderSyncError,
    FolderSyncService,
    plan_sync,
    unique_conflict_path,
)
from common.folder_sync_utils import (
    FOLDER_SYNC_TRASH_DIR,
    FolderPathError,
    conflict_copy_path,
    is_excluded_name,
    join_local_path,
    normalize_rel_path,
    prune_folder_trash,
    trash_path,
)
from gui.config_manager import ConfigManager
from server.api import flask_app
from server.core.folder_sync import (
    BlobHashError,
    FolderAccessDenied,
    FolderNotFound,
    FolderSyncStore,
    InvalidChange,
    QuotaExceeded,
    reset_folder_sync_store,
)

KEY = "secret"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _remote_entry(path, data, rev=1, deleted=False):
    if deleted:
        return {
            "path": path, "sha256": "", "size": 0, "mtime_ns": 0,
            "device": "B", "updated_at": "", "rev": rev, "deleted": True,
        }
    return {
        "path": path,
        "sha256": _sha(data),
        "size": len(data),
        "mtime_ns": 1_000_000,
        "device": "B",
        "updated_at": "",
        "rev": rev,
        "deleted": False,
    }


def _local_item(data, mtime_ns=2_000_000):
    return {"sha256": _sha(data), "size": len(data), "mtime_ns": mtime_ns}


def _base_item(data, state="synced"):
    return {
        "sha256": _sha(data),
        "size": len(data),
        "mtime_ns": 1_000_000,
        "state": state,
    }


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class PathUtilsTest(unittest.TestCase):
    def test_valid_paths(self):
        self.assertEqual(normalize_rel_path("a/b.txt"), "a/b.txt")
        self.assertEqual(normalize_rel_path("资料/2026/报告.pdf"), "资料/2026/报告.pdf")

    def test_rejects_unsafe_paths(self):
        for bad in ("", "/a", "a/", "a//b", "../a", "a/../b", "a\\b", "C:/a",
                    "a/b:c", "CON", "nul.txt", "a /b", "a./b", "a/" + "x" * 256):
            with self.subTest(bad=bad):
                with self.assertRaises(FolderPathError):
                    normalize_rel_path(bad)

    def test_join_local_path_stays_inside_root(self):
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        target = join_local_path(root, "a/b.txt")
        self.assertTrue(target.startswith(root))
        with self.assertRaises(FolderPathError):
            join_local_path(root, "../escape.txt")

    def test_excluded_names(self):
        for name in (".DS_Store", "Thumbs.db", "~$report.docx", ".syncclipboard-x"):
            self.assertTrue(is_excluded_name(name), name)
        self.assertFalse(is_excluded_name("report.docx"))

    def test_conflict_copy_name_format(self):
        name = conflict_copy_path("docs/报告.docx", "PC-A", datetime(2026, 12, 28, 10, 30))
        self.assertEqual(name, "docs/报告 (冲突 来自 PC-A 2026-12-28 1030).docx")
        name2 = conflict_copy_path("README", "PC/B", datetime(2026, 12, 28, 10, 30))
        self.assertIn("(冲突 来自 PC_B ", name2)

    def test_unique_conflict_path(self):
        taken = {"a (冲突 来自 PC 2026-12-28 1030).txt"}
        probe = unique_conflict_path(
            "a.txt", "PC", taken, datetime(2026, 12, 28, 10, 30)
        )
        self.assertEqual(probe, "a (冲突 来自 PC 2026-12-28 1030) (2).txt")

    def test_trash_path_and_collision(self):
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        now = datetime(2026, 12, 29, 9, 5)
        first = trash_path(root, "docs/报告.pdf", now=now)
        self.assertEqual(
            Path(first), Path(root) / FOLDER_SYNC_TRASH_DIR / "20261229-090500"
            / "docs" / "报告.pdf",
        )
        Path(first).parent.mkdir(parents=True)
        Path(first).write_bytes(b"1")
        second = trash_path(root, "docs/报告.pdf", now=now)
        self.assertEqual(Path(second).name, "报告 (2).pdf")

    def test_prune_folder_trash_by_age_and_count(self):
        root = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        trash_root = Path(root) / FOLDER_SYNC_TRASH_DIR
        trash_root.mkdir()
        for name, age in (("old", 40 * 24 * 3600), ("a", 10), ("b", 20), ("c", 30)):
            session = trash_root / name
            session.mkdir()
            (session / "f.txt").write_bytes(b"x")
            stamp = time.time() - age
            __import__("os").utime(session, (stamp, stamp))
        removed = prune_folder_trash(
            root, max_sessions=2, max_age_seconds=30 * 24 * 3600
        )
        self.assertEqual(removed, 2)
        self.assertFalse((trash_root / "old").exists())
        self.assertFalse((trash_root / "c").exists())
        self.assertTrue((trash_root / "a").exists())
        self.assertTrue((trash_root / "b").exists())


class FolderSyncStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = FolderSyncStore(base_dir=self.tmp.name)

    def _save_blob(self, folder_id, data):
        import io

        sha = _sha(data)
        size, existed = self.store.put_blob(folder_id, sha, io.BytesIO(data))
        self.assertEqual(size, len(data))
        return sha, existed

    def test_create_and_manifest_full(self):
        summary = self.store.create_folder("项目", "PC-A")
        folder_id = summary["folder_id"]
        self.assertTrue(folder_id.startswith("fs_"))
        self.assertEqual(summary["revision"], 0)

        sha, existed = self._save_blob(folder_id, b"hello")
        self.assertFalse(existed)
        result = self.store.commit(folder_id, "PC-A", 0, [{
            "op": "put", "path": "a.txt", "sha256": sha,
            "size": 5, "mtime_ns": 123,
        }])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["revision"], 1)

        manifest = self.store.manifest(folder_id)
        self.assertTrue(manifest["full"])
        self.assertEqual(manifest["revision"], 1)
        self.assertEqual(len(manifest["entries"]), 1)
        self.assertEqual(manifest["entries"][0]["path"], "a.txt")
        self.assertEqual(manifest["entries"][0]["sha256"], sha)

        delta = self.store.manifest(folder_id, since=1)
        self.assertFalse(delta["full"])
        self.assertEqual(delta["entries"], [])

    def test_delta_and_tombstone(self):
        folder_id = self.store.create_folder("项目", "PC-A")["folder_id"]
        sha, _ = self._save_blob(folder_id, b"one")
        self.store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.txt", "sha256": sha, "size": 3, "mtime_ns": 1,
        }])
        result = self.store.commit(folder_id, "B", 1, [{"op": "delete", "path": "a.txt"}])
        self.assertEqual(result["revision"], 2)

        delta = self.store.manifest(folder_id, since=1)
        self.assertFalse(delta["full"])
        self.assertEqual(delta["removed_count"], 1)
        self.assertTrue(delta["entries"][0]["deleted"])

        full = self.store.manifest(folder_id)
        self.assertEqual(full["entries"], [])
        # since 大于当前 revision 时退回全量
        fallback = self.store.manifest(folder_id, since=99)
        self.assertTrue(fallback["full"])

    def test_commit_conflict_returns_delta(self):
        folder_id = self.store.create_folder("项目", "A")["folder_id"]
        sha, _ = self._save_blob(folder_id, b"one")
        self.store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.txt", "sha256": sha, "size": 3, "mtime_ns": 1,
        }])
        conflict = self.store.commit(folder_id, "B", 0, [{"op": "delete", "path": "a.txt"}])
        self.assertEqual(conflict["status"], "conflict")
        self.assertEqual(conflict["revision"], 1)
        self.assertEqual(conflict["entries"][0]["path"], "a.txt")
        self.assertFalse(conflict["full"])

    def test_rename_commit_moves_entry_and_keeps_blob(self):
        folder_id = self.store.create_folder("项目", "A")["folder_id"]
        sha, _ = self._save_blob(folder_id, b"payload")
        self.store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.txt", "sha256": sha, "size": 7, "mtime_ns": 1,
        }])
        result = self.store.commit(folder_id, "B", 1, [{
            "op": "rename", "path": "a.txt", "new_path": "dir/b.txt",
        }])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["revision"], 2)
        delta = self.store.manifest(folder_id, since=1)
        by_path = {e["path"]: e for e in delta["entries"]}
        self.assertTrue(by_path["a.txt"]["deleted"])
        self.assertFalse(by_path["dir/b.txt"]["deleted"])
        self.assertEqual(by_path["dir/b.txt"]["sha256"], sha)
        self.assertIsNotNone(self.store.blob_path(folder_id, sha))

        with self.assertRaises(InvalidChange):
            self.store.commit(folder_id, "B", 2, [{
                "op": "rename", "path": "a.txt", "new_path": "c.txt",
            }])
        with self.assertRaises(InvalidChange):
            self.store.commit(folder_id, "B", 2, [{
                "op": "rename", "path": "dir/b.txt", "new_path": "dir/b.txt",
            }])

    def test_blob_validation_and_dedup(self):
        folder_id = self.store.create_folder("项目", "A")["folder_id"]
        sha, existed = self._save_blob(folder_id, b"data")
        self.assertFalse(existed)
        sha2, existed2 = self._save_blob(folder_id, b"data")
        self.assertEqual(sha, sha2)
        self.assertTrue(existed2)

        import io

        with self.assertRaises(BlobHashError):
            self.store.put_blob(folder_id, "0" * 64, io.BytesIO(b"x"))
        with self.assertRaises(InvalidChange):
            self.store.put_blob(folder_id, "not-a-hash", io.BytesIO(b"x"))
        with self.assertRaises(FolderNotFound):
            self.store.put_blob("fs_missing0000", sha, io.BytesIO(b"data"))

    def test_commit_is_transactional(self):
        folder_id = self.store.create_folder("项目", "A")["folder_id"]
        sha, _ = self._save_blob(folder_id, b"one")
        with self.assertRaises(InvalidChange):
            self.store.commit(folder_id, "A", 0, [
                {"op": "put", "path": "ok.txt", "sha256": sha, "size": 3, "mtime_ns": 1},
                {"op": "put", "path": "../bad.txt", "sha256": sha, "size": 3, "mtime_ns": 1},
            ])
        self.assertEqual(self.store.manifest(folder_id)["entries"], [])

    def test_commit_rejects_missing_blob_and_size_mismatch(self):
        folder_id = self.store.create_folder("项目", "A")["folder_id"]
        with self.assertRaises(InvalidChange):
            self.store.commit(folder_id, "A", 0, [{
                "op": "put", "path": "a.txt", "sha256": "a" * 64,
                "size": 1, "mtime_ns": 1,
            }])
        sha, _ = self._save_blob(folder_id, b"one")
        with self.assertRaises(InvalidChange):
            self.store.commit(folder_id, "A", 0, [{
                "op": "put", "path": "a.txt", "sha256": sha,
                "size": 99, "mtime_ns": 1,
            }])

    def test_folder_quota_enforced_on_commit(self):
        import io

        base = self.tmp.name + "/quota"
        store = FolderSyncStore(base_dir=base, max_folder_bytes=10)
        folder_id = store.create_folder("配额", "A")["folder_id"]

        def save(data):
            sha = _sha(data)
            store.put_blob(folder_id, sha, io.BytesIO(data))
            return sha

        sha6 = save(b"123456")
        sha4 = save(b"1234")
        result = store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.bin", "sha256": sha6,
            "size": 6, "mtime_ns": 1,
        }])
        self.assertEqual(result["status"], "ok")
        summary = store.get_folder(folder_id)
        self.assertEqual(summary["total_bytes"], 6)
        self.assertEqual(summary["quota_bytes"], 10)

        with self.assertRaises(QuotaExceeded):
            store.commit(folder_id, "A", 1, [{
                "op": "put", "path": "b.bin", "sha256": sha6,
                "size": 6, "mtime_ns": 1,
            }])
        self.assertEqual(len(store.manifest(folder_id)["entries"]), 1)

        # 覆盖已有路径不增加占用
        store.commit(folder_id, "A", 1, [{
            "op": "put", "path": "a.bin", "sha256": sha4,
            "size": 4, "mtime_ns": 2,
        }])
        # 重命名不改变总量
        store.commit(folder_id, "A", 2, [{
            "op": "rename", "path": "a.bin", "new_path": "dir/c.bin",
        }])
        # 删除释放配额后可再上传
        store.commit(folder_id, "A", 3, [{
            "op": "put", "path": "b.bin", "sha256": sha6,
            "size": 6, "mtime_ns": 3,
        }])
        store.commit(folder_id, "A", 4, [{"op": "delete", "path": "dir/c.bin"}])
        final = store.commit(folder_id, "A", 5, [{
            "op": "put", "path": "d.bin", "sha256": sha4,
            "size": 4, "mtime_ns": 4,
        }])
        self.assertEqual(final["status"], "ok")
        self.assertEqual(store.get_folder(folder_id)["total_bytes"], 10)

    def test_device_policy_allow_and_deny(self):
        folder_id = self.store.create_folder("策略", "A")["folder_id"]
        sha, _ = self._save_blob(folder_id, b"data")

        self.store.set_policy(folder_id, "allow", ["PC-A"])
        self.assertEqual(self.store.manifest(folder_id, device="PC-A")["revision"], 0)
        with self.assertRaises(FolderAccessDenied):
            self.store.manifest(folder_id, device="PC-B")
        with self.assertRaises(FolderAccessDenied):
            self.store.manifest(folder_id)
        with self.assertRaises(FolderAccessDenied):
            self.store.blob_path(folder_id, sha, device="PC-B")
        with self.assertRaises(FolderAccessDenied):
            self.store.commit(folder_id, "PC-B", 0, [{
                "op": "put", "path": "a.txt", "sha256": sha,
                "size": 4, "mtime_ns": 1,
            }])

        self.store.set_policy(folder_id, "deny", ["PC-B"])
        self.store.manifest(folder_id, device="PC-A")
        self.store.manifest(folder_id, device="PC-C")
        with self.assertRaises(FolderAccessDenied):
            self.store.manifest(folder_id, device="PC-B")

        self.store.set_policy(folder_id, "all", [])
        self.store.manifest(folder_id, device="PC-B")
        self.store.manifest(folder_id)

    def test_ios_changes_and_ack_are_incremental(self):
        folder_id = self.store.create_folder("iOS", "A")["folder_id"]
        sha1, _ = self._save_blob(folder_id, b"one")
        self.store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.txt", "sha256": sha1,
            "size": 3, "mtime_ns": 1,
        }])
        first = self.store.ios_changes(folder_id, "iPhone")
        self.assertTrue(first["full"])
        self.assertEqual([e["path"] for e in first["entries"]], ["a.txt"])
        self.store.ios_ack(folder_id, "iPhone", str(first["revision"]))

        second = self.store.ios_changes(folder_id, "iPhone")
        self.assertFalse(second["full"])
        self.assertEqual(second["entries"], [])

        sha2, _ = self._save_blob(folder_id, b"two")
        self.store.commit(folder_id, "A", 1, [{
            "op": "put", "path": "b.txt", "sha256": sha2,
            "size": 3, "mtime_ns": 2,
        }])
        self.store.commit(folder_id, "A", 2, [{"op": "delete", "path": "a.txt"}])
        third = self.store.ios_changes(folder_id, "iPhone")
        self.assertFalse(third["full"])
        self.assertEqual([e["path"] for e in third["entries"]], ["b.txt"])
        self.assertEqual(third["deleted_paths"], ["a.txt"])

    def test_blob_capacity_rejects_and_prunes_unreferenced(self):
        import io

        base = self.tmp.name + "/cap"
        store = FolderSyncStore(
            base_dir=base, max_total_blob_bytes=10, prune_grace_seconds=3600
        )
        folder_id = store.create_folder("容量", "A")["folder_id"]
        sha_a = _sha(b"A" * 8)
        sha_b = _sha(b"B" * 8)
        store.put_blob(folder_id, sha_a, io.BytesIO(b"A" * 8))
        store.commit(folder_id, "A", 0, [{
            "op": "put", "path": "a.bin", "sha256": sha_a,
            "size": 8, "mtime_ns": 1,
        }])
        with self.assertRaises(QuotaExceeded):
            store.put_blob(folder_id, sha_b, io.BytesIO(b"B" * 8))
        usage = store.storage_usage()
        self.assertEqual(usage["blob_bytes"], 8)
        self.assertEqual(usage["blob_bytes_limit"], 10)

        # 已引用 blob 不会被清理
        self.assertEqual(store.prune_unreferenced(grace_seconds=-1), 0)

        # 删除引用后，宽限期内保留，超出宽限期才清理并释放容量
        store.commit(folder_id, "A", 1, [{"op": "delete", "path": "a.bin"}])
        self.assertEqual(store.prune_unreferenced(grace_seconds=3600), 0)
        self.assertEqual(store.prune_unreferenced(grace_seconds=0), 1)
        store.put_blob(folder_id, sha_b, io.BytesIO(b"B" * 8))
        self.assertEqual(store.storage_usage()["blob_bytes"], 8)



class PlanSyncTest(unittest.TestCase):
    def test_local_new_pushes(self):
        plan = plan_sync({"a.txt": _local_item(b"A")}, {}, [], False, False, "PC")
        self.assertEqual([p["path"] for p in plan["pushes"]], ["a.txt"])
        self.assertEqual(plan["pulls"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "synced")

    def test_remote_new_pulls(self):
        plan = plan_sync({}, {}, [_remote_entry("a.txt", b"A")], False, False, "PC")
        self.assertEqual([p["path"] for p in plan["pulls"]], ["a.txt"])
        self.assertEqual(plan["pushes"], [])

    def test_same_content_both_sides_no_transfer(self):
        plan = plan_sync(
            {"a.txt": _local_item(b"A")}, {},
            [_remote_entry("a.txt", b"A")], False, False, "PC",
        )
        self.assertEqual(plan["pushes"], [])
        self.assertEqual(plan["pulls"], [])
        self.assertEqual(plan["conflicts"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "synced")

    def test_both_modified_conflict_copy(self):
        baseline = {"a.txt": _base_item(b"old")}
        local = {"a.txt": _local_item(b"local")}
        remote = [_remote_entry("a.txt", b"remote", rev=2)]
        now = datetime(2026, 12, 28, 10, 30)
        plan = plan_sync(local, baseline, remote, False, False, "PC-A", now=now)
        self.assertEqual(len(plan["conflicts"]), 1)
        copy_path = plan["conflicts"][0]["copy_path"]
        self.assertIn("(冲突 来自 PC-A 2026-12-28 1030)", copy_path)
        self.assertEqual([p["path"] for p in plan["pulls"]], ["a.txt"])
        pushed = {p["path"]: p["sha256"] for p in plan["pushes"]}
        self.assertEqual(pushed[copy_path], _sha(b"local"))
        self.assertEqual(plan["new_baseline"]["a.txt"]["sha256"], _sha(b"remote"))
        self.assertEqual(plan["new_baseline"][copy_path]["sha256"], _sha(b"local"))

    def test_local_delete_default_not_propagated(self):
        baseline = {"a.txt": _base_item(b"A")}
        plan = plan_sync({}, baseline, [], False, False, "PC")
        self.assertEqual(plan["deletes_remote"], [])
        self.assertEqual(plan["pushes"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "local_absent")

        # 下一轮仍不传播、也不会把文件拉回本地
        plan2 = plan_sync({}, plan["new_baseline"], [], False, False, "PC")
        self.assertEqual(plan2["pulls"], [])
        self.assertEqual(plan2["deletes_remote"], [])
        self.assertEqual(plan2["new_baseline"]["a.txt"]["state"], "local_absent")

    def test_local_delete_with_sync_deletes_propagates(self):
        baseline = {"a.txt": _base_item(b"A")}
        plan = plan_sync({}, baseline, [], False, True, "PC")
        self.assertEqual(plan["deletes_remote"], ["a.txt"])
        self.assertNotIn("a.txt", plan["new_baseline"])

    def test_remote_delete_default_keeps_local(self):
        baseline = {"a.txt": _base_item(b"A")}
        local = {"a.txt": _local_item(b"A")}
        remote = [_remote_entry("a.txt", b"", rev=2, deleted=True)]
        plan = plan_sync(local, baseline, remote, False, False, "PC")
        self.assertEqual(plan["deletes_local"], [])
        self.assertEqual(plan["pushes"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "kept_local")

        # 之后本地不变：仍不推送、不删除
        plan2 = plan_sync(local, plan["new_baseline"], [], False, False, "PC")
        self.assertEqual(plan2["pushes"], [])
        self.assertEqual(plan2["deletes_local"], [])
        self.assertEqual(plan2["new_baseline"]["a.txt"]["state"], "kept_local")

    def test_remote_delete_sync_deletes_removes_unchanged_local(self):
        baseline = {"a.txt": _base_item(b"A")}
        local = {"a.txt": _local_item(b"A")}
        remote = [_remote_entry("a.txt", b"", rev=2, deleted=True)]
        plan = plan_sync(local, baseline, remote, False, True, "PC")
        self.assertEqual(plan["deletes_local"], ["a.txt"])
        self.assertNotIn("a.txt", plan["new_baseline"])

    def test_delete_vs_modify_keeps_data(self):
        baseline = {"a.txt": _base_item(b"A")}
        local = {"a.txt": _local_item(b"local-new")}
        remote = [_remote_entry("a.txt", b"", rev=2, deleted=True)]
        plan = plan_sync(local, baseline, remote, False, True, "PC")
        self.assertEqual([p["path"] for p in plan["pushes"]], ["a.txt"])
        self.assertEqual(plan["deletes_local"], [])

    def test_remote_modify_vs_local_delete_pulls_remote(self):
        baseline = {"a.txt": _base_item(b"A")}
        remote = [_remote_entry("a.txt", b"remote-new", rev=2)]
        plan = plan_sync({}, baseline, remote, False, True, "PC")
        self.assertEqual([p["path"] for p in plan["pulls"]], ["a.txt"])
        self.assertEqual(plan["new_baseline"]["a.txt"]["sha256"], _sha(b"remote-new"))

    def test_baseline_lost_full_snapshot_differs_conflict(self):
        local = {"a.txt": _local_item(b"mine")}
        remote = [_remote_entry("a.txt", b"theirs")]
        plan = plan_sync(local, {}, remote, True, False, "PC")
        self.assertEqual(len(plan["conflicts"]), 1)
        self.assertEqual([p["path"] for p in plan["pulls"]], ["a.txt"])

    def test_full_snapshot_detects_remote_delete(self):
        baseline = {"a.txt": _base_item(b"A"), "b.txt": _base_item(b"B")}
        local = {"a.txt": _local_item(b"A"), "b.txt": _local_item(b"B")}
        remote = [_remote_entry("a.txt", b"A")]
        plan = plan_sync(local, baseline, remote, True, True, "PC")
        self.assertEqual(plan["deletes_local"], ["b.txt"])

    def test_local_rename_detected_and_committed_as_rename(self):
        baseline = {"a.txt": _base_item(b"same")}
        local = {"dir/b.txt": _local_item(b"same")}
        plan = plan_sync(local, baseline, [], False, True, "PC")
        self.assertEqual(
            [(r["path"], r["new_path"]) for r in plan["renames"]],
            [("a.txt", "dir/b.txt")],
        )
        self.assertEqual(plan["pushes"], [])
        self.assertEqual(plan["deletes_remote"], [])
        self.assertNotIn("a.txt", plan["new_baseline"])
        self.assertIn("dir/b.txt", plan["new_baseline"])

    def test_local_rename_without_delete_propagation_reuses_blob(self):
        baseline = {"a.txt": _base_item(b"same")}
        local = {"b.txt": _local_item(b"same")}
        plan = plan_sync(local, baseline, [], False, False, "PC")
        self.assertEqual(plan["renames"], [])
        self.assertEqual([p["path"] for p in plan["pushes"]], ["b.txt"])
        self.assertTrue(plan["pushes"][0]["skip_upload"])
        self.assertEqual(plan["deletes_remote"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "local_absent")

    def test_remote_rename_applied_locally_without_download(self):
        baseline = {"a.txt": _base_item(b"same")}
        local = {"a.txt": _local_item(b"same")}
        remote = [
            _remote_entry("a.txt", b"", rev=2, deleted=True),
            _remote_entry("b.txt", b"same", rev=2),
        ]
        plan = plan_sync(local, baseline, remote, False, True, "PC-A")
        self.assertEqual(
            [(r["from"], r["to"], r["delete_source"]) for r in plan["local_renames"]],
            [("a.txt", "b.txt", True)],
        )
        self.assertEqual(plan["pulls"], [])
        self.assertEqual(plan["deletes_local"], [])
        self.assertNotIn("a.txt", plan["new_baseline"])
        self.assertEqual(plan["new_baseline"]["b.txt"]["sha256"], _sha(b"same"))

    def test_remote_rename_without_delete_propagation_copies(self):
        baseline = {"a.txt": _base_item(b"same")}
        local = {"a.txt": _local_item(b"same")}
        remote = [
            _remote_entry("a.txt", b"", rev=2, deleted=True),
            _remote_entry("b.txt", b"same", rev=2),
        ]
        plan = plan_sync(local, baseline, remote, False, False, "PC-A")
        self.assertEqual(
            [(r["from"], r["to"], r["delete_source"]) for r in plan["local_renames"]],
            [("a.txt", "b.txt", False)],
        )
        self.assertEqual(plan["pulls"], [])
        self.assertEqual(plan["new_baseline"]["a.txt"]["state"], "kept_local")
        self.assertEqual(plan["new_baseline"]["b.txt"]["sha256"], _sha(b"same"))

    def test_ignored_local_file_keeps_baseline(self):
        baseline = {"big.bin": _base_item(b"A")}
        plan = plan_sync({}, baseline, [], False, True, "PC",
                         ignored_paths={"big.bin"})
        self.assertEqual(plan["deletes_remote"], [])
        self.assertEqual(plan["new_baseline"]["big.bin"], baseline["big.bin"])


class _CenterServer:
    def __init__(self):
        self.port = _free_port()
        self._srv = make_server("127.0.0.1", self.port, flask_app.app, threaded=True)
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def start(self):
        self._thread.start()
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                    return self
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("中心服务没起来")

    def stop(self):
        self._srv.shutdown()
        self._thread.join(timeout=5)


class FolderSyncIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.server_store = FolderSyncStore(base_dir=self.root / "server")
        reset_folder_sync_store(self.server_store)
        self.addCleanup(reset_folder_sync_store, None)
        for patcher in (
            patch.object(flask_app, "KEY", KEY),
            patch.object(flask_app, "load_clients_ip"),
            patch.object(flask_app, "notify_clients"),
            patch.object(flask_app, "touch_client"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.center = _CenterServer().start()
        self.addCleanup(self.center.stop)

        resp = requests.post(
            f"{self.center.url}/folder_sync/create",
            json={"name": "项目资料", "device": "PC-A"},
            headers={"key": KEY},
            timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        self.folder_id = resp.json()["folder_id"]
        self.dir_a = self.root / "a"
        self.dir_b = self.root / "b"
        self.dir_a.mkdir()
        self.dir_b.mkdir()

    def _engine(self, name, directory, client_root, sync_deletes=False):
        entry = {
            "folder_id": self.folder_id,
            "name": "项目资料",
            "path": str(directory),
            "enabled": True,
            "sync_deletes": sync_deletes,
            "interval_seconds": 15,
        }
        return FolderSyncEngine(
            client_root, "127.0.0.1", self.center.port, KEY, name, entry,
            base_url=self.center.url,
        )

    def _write(self, directory, rel, data):
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def test_engine_reports_progress_events(self):
        engine = self._engine("PC-A", self.dir_a, self.root / "client_a")
        events = []
        engine.progress_callback = lambda folder_id, event: events.append(
            (folder_id, dict(event))
        )
        self._write(self.dir_a, "progress.txt", b"hello-progress")
        engine.sync_once()
        phases = [event["phase"] for _, event in events]
        self.assertIn("scanning", phases)
        self.assertIn("manifest", phases)
        self.assertIn("execute", phases)
        self.assertIn("commit", phases)
        uploads = [
            event for _, event in events
            if event.get("phase") == "execute" and event.get("action") == "upload"
        ]
        self.assertTrue(uploads)
        done = uploads[-1]
        self.assertEqual(done["path"], "progress.txt")
        self.assertEqual(done["total"], 1)
        self.assertEqual(done["done"], 1)
        self.assertGreaterEqual(done["bytes_total"], 14)
        self.assertEqual(done["bytes_done"], done["bytes_total"])

    def test_auth_is_required(self):
        resp = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}", timeout=5
        )
        self.assertEqual(resp.status_code, 403)
        resp = requests.post(
            f"{self.center.url}/folder_sync/create",
            json={"name": "x"}, timeout=5,
        )
        self.assertEqual(resp.status_code, 403)

    def test_delete_folder_revokes_manifest_and_blob(self):
        engine = self._engine("PC-A", self.dir_a, self.root / "client_a")
        self._write(self.dir_a, "secret.txt", b"secret")
        engine.sync_once()
        sha = _sha(b"secret")
        manifest = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(manifest.status_code, 200)
        self.assertTrue(manifest.json()["entries"])

        resp = requests.delete(
            f"{self.center.url}/folder_sync/folders/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["deleted"])

        manifest = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(manifest.status_code, 404)
        blob = requests.get(
            f"{self.center.url}/folder_sync/blob/{self.folder_id}/{sha}",
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(blob.status_code, 404)
        self.assertIsNone(self.server_store.get_folder(self.folder_id))

    def test_quota_errors_return_507(self):
        store = FolderSyncStore(
            base_dir=self.root / "server-quota",
            max_folder_bytes=4,
            max_total_blob_bytes=5,
        )
        reset_folder_sync_store(store)
        resp = requests.post(
            f"{self.center.url}/folder_sync/create",
            json={"name": "小配额", "device": "PC-A"},
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        folder_id = resp.json()["folder_id"]

        big = b"123456"
        resp = requests.put(
            f"{self.center.url}/folder_sync/blob/{folder_id}/{_sha(big)}",
            data=big, headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 507)

        part1 = b"123"
        resp = requests.put(
            f"{self.center.url}/folder_sync/blob/{folder_id}/{_sha(part1)}",
            data=part1, headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        part2 = b"45"
        resp = requests.put(
            f"{self.center.url}/folder_sync/blob/{folder_id}/{_sha(part2)}",
            data=part2, headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        resp = requests.post(
            f"{self.center.url}/folder_sync/commit",
            json={
                "folder_id": folder_id,
                "device": "PC-A",
                "base_revision": 0,
                "changes": [{
                    "op": "put", "path": "a.bin",
                    "sha256": _sha(part1), "size": 3, "mtime_ns": 1,
                }],
            },
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        resp = requests.post(
            f"{self.center.url}/folder_sync/commit",
            json={
                "folder_id": folder_id,
                "device": "PC-A",
                "base_revision": 1,
                "changes": [{
                    "op": "put", "path": "b.bin",
                    "sha256": _sha(part2), "size": 2, "mtime_ns": 1,
                }],
            },
            headers={"key": KEY}, timeout=5,
        )
        self.assertEqual(resp.status_code, 507)

    def test_bidirectional_sync_and_conflict_copy(self):
        engine_a = self._engine("PC-A", self.dir_a, self.root / "client_a")
        engine_b = self._engine("PC-B", self.dir_b, self.root / "client_b")

        # A 新增 → B 拉到
        self._write(self.dir_a, "docs/报告.txt", b"hello")
        self._write(self.dir_a, "root.bin", b"\x00\x01\x02")
        stats_a = engine_a.sync_once()
        self.assertEqual(stats_a["pushed"], 2)
        stats_b = engine_b.sync_once()
        self.assertEqual(stats_b["pulled"], 2)
        self.assertEqual((self.dir_b / "docs" / "报告.txt").read_bytes(), b"hello")
        self.assertEqual((self.dir_b / "root.bin").read_bytes(), b"\x00\x01\x02")

        # B 修改 → A 拉到
        self._write(self.dir_b, "docs/报告.txt", b"hello from B")
        engine_b.sync_once()
        stats_a2 = engine_a.sync_once()
        self.assertEqual(stats_a2["pulled"], 1)
        self.assertEqual((self.dir_a / "docs" / "报告.txt").read_bytes(), b"hello from B")

        # 两端同时修改同一文件 → A 生成冲突副本并在下一次同步传给 B
        self._write(self.dir_b, "docs/报告.txt", b"B edit")
        engine_b.sync_once()
        self._write(self.dir_a, "docs/报告.txt", b"A edit")
        conflict_stats = engine_a.sync_once()
        self.assertEqual(conflict_stats["conflicts"], 1)
        self.assertEqual((self.dir_a / "docs" / "报告.txt").read_bytes(), b"B edit")
        copies_a = sorted(p.name for p in (self.dir_a / "docs").iterdir())
        self.assertEqual(len(copies_a), 2)
        copy_name = [n for n in copies_a if "冲突 来自 PC-A" in n][0]
        self.assertEqual((self.dir_a / "docs" / copy_name).read_bytes(), b"A edit")

        engine_b.sync_once()
        copies_b = sorted(p.name for p in (self.dir_b / "docs").iterdir())
        self.assertIn(copy_name, copies_b)
        self.assertEqual((self.dir_b / "docs" / copy_name).read_bytes(), b"A edit")

        # 稳定后再同步不应产生额外传输/冲突
        again = engine_a.sync_once()
        self.assertEqual((again["pushed"], again["pulled"], again["conflicts"]), (0, 0, 0))

    def test_delete_not_propagated_by_default_then_enabled(self):
        engine_a = self._engine("PC-A", self.dir_a, self.root / "client_a")
        engine_b = self._engine("PC-B", self.dir_b, self.root / "client_b")
        target_a = self._write(self.dir_a, "keep.txt", b"keep me")
        engine_a.sync_once()
        engine_b.sync_once()
        self.assertEqual((self.dir_b / "keep.txt").read_bytes(), b"keep me")

        # A 删除，默认不传播：B 仍保留，A 也不会被重新拉回
        target_a.unlink()
        engine_a.sync_once()
        engine_b.sync_once()
        self.assertTrue((self.dir_b / "keep.txt").exists())
        engine_a.sync_once()
        self.assertFalse((self.dir_a / "keep.txt").exists())

        # 开启删除传播后，A 再次删除（或下一轮）会把删除推到 B
        engine_a2 = self._engine(
            "PC-A", self.dir_a, self.root / "client_a", sync_deletes=True
        )
        # 先把 A 的基线从 local_absent 处理：重新写入再删除更直观
        self._write(self.dir_a, "keep.txt", b"keep me")
        engine_a.sync_once()
        self.assertTrue((self.dir_a / "keep.txt").exists())
        (self.dir_a / "keep.txt").unlink()
        engine_a2.sync_once()
        # B 也开启删除传播后才会应用远端删除
        engine_b2 = self._engine(
            "PC-B", self.dir_b, self.root / "client_b", sync_deletes=True
        )
        engine_b2.sync_once()
        self.assertFalse((self.dir_b / "keep.txt").exists())

    def test_remote_file_preserved_with_excludes_and_mtime(self):
        engine_a = self._engine("PC-A", self.dir_a, self.root / "client_a")
        engine_b = self._engine("PC-B", self.dir_b, self.root / "client_b")
        self._write(self.dir_a, "a.txt", b"12345")
        self._write(self.dir_a, ".DS_Store", b"junk")
        self._write(self.dir_a, "~$tmp.docx", b"junk")
        stats = engine_a.sync_once()
        self.assertEqual(stats["pushed"], 1)
        engine_b.sync_once()
        self.assertFalse((self.dir_b / ".DS_Store").exists())
        self.assertFalse((self.dir_b / "~$tmp.docx").exists())
        self.assertEqual((self.dir_a / "a.txt").stat().st_mtime_ns,
                         engine_a.load_state()["files"]["a.txt"]["mtime_ns"])


    def test_remote_delete_moves_to_trash_and_restorable(self):
        engine_a = self._engine(
            "PC-A", self.dir_a, self.root / "client_a", sync_deletes=True
        )
        engine_b = self._engine(
            "PC-B", self.dir_b, self.root / "client_b", sync_deletes=True
        )
        self._write(self.dir_a, "docs/gone.txt", b"restore me")
        engine_a.sync_once()
        engine_b.sync_once()
        (self.dir_a / "docs" / "gone.txt").unlink()
        engine_a.sync_once()
        stats_b = engine_b.sync_once()
        self.assertEqual(stats_b["deleted_local"], 1)
        self.assertFalse((self.dir_b / "docs" / "gone.txt").exists())
        trash_root = self.dir_b / FOLDER_SYNC_TRASH_DIR
        trashed = list(trash_root.rglob("gone.txt"))
        self.assertEqual(len(trashed), 1)
        self.assertEqual(trashed[0].read_bytes(), b"restore me")

        # 回收站被排除扫描，不会作为新文件重新上传
        stats_b2 = engine_b.sync_once()
        self.assertEqual(stats_b2["pushed"], 0)
        manifest = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        ).json()
        self.assertEqual([e["path"] for e in manifest["entries"]], [])

        # 用户可从回收站恢复
        restored = self.dir_b / "docs" / "gone.txt"
        trashed[0].rename(restored)
        self.assertEqual(restored.read_bytes(), b"restore me")

    def test_rename_propagates_without_blob_transfer(self):
        engine_a = self._engine(
            "PC-A", self.dir_a, self.root / "client_a", sync_deletes=True
        )
        engine_b = self._engine(
            "PC-B", self.dir_b, self.root / "client_b", sync_deletes=True
        )
        self._write(self.dir_a, "docs/old.txt", b"rename payload")
        engine_a.sync_once()
        engine_b.sync_once()
        self.assertEqual((self.dir_b / "docs" / "old.txt").read_bytes(), b"rename payload")

        (self.dir_a / "docs" / "old.txt").rename(self.dir_a / "docs" / "new.txt")
        with patch.object(
            engine_a, "upload_blob", side_effect=AssertionError("不应上传 blob")
        ):
            stats_a = engine_a.sync_once()
        self.assertEqual(stats_a["pushed"], 1)
        manifest = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        ).json()
        paths = [e["path"] for e in manifest["entries"]]
        self.assertEqual(paths, ["docs/new.txt"])

        with patch.object(
            engine_b, "download_blob", side_effect=AssertionError("不应下载 blob")
        ):
            stats_b = engine_b.sync_once()
        self.assertEqual(stats_b["pulled"], 1)
        self.assertFalse((self.dir_b / "docs" / "old.txt").exists())
        self.assertEqual(
            (self.dir_b / "docs" / "new.txt").read_bytes(), b"rename payload"
        )

    def test_rename_without_delete_propagation_copies_on_other_device(self):
        engine_a = self._engine("PC-A", self.dir_a, self.root / "client_a")
        engine_b = self._engine("PC-B", self.dir_b, self.root / "client_b")
        self._write(self.dir_a, "old.txt", b"keep both")
        engine_a.sync_once()
        engine_b.sync_once()
        (self.dir_a / "old.txt").rename(self.dir_a / "new.txt")
        engine_a.sync_once()
        engine_b.sync_once()
        self.assertEqual((self.dir_b / "old.txt").read_bytes(), b"keep both")
        self.assertEqual((self.dir_b / "new.txt").read_bytes(), b"keep both")

    def test_sync_history_records_changes_and_errors(self):
        engine_a = self._engine(
            "PC-A", self.dir_a, self.root / "client_a", sync_deletes=True
        )
        engine_b = self._engine("PC-B", self.dir_b, self.root / "client_b")
        self._write(self.dir_a, "docs/h.txt", b"history")
        engine_a.sync_once()
        engine_b.sync_once()

        history_a = json.loads(
            engine_a.history_path.read_text(encoding="utf-8")
        )
        self.assertEqual(history_a["folder_id"], self.folder_id)
        first = history_a["entries"][-1]
        self.assertEqual(first["pushed"], 1)
        self.assertIn(
            {"action": "upload", "path": "docs/h.txt"}, first["items"]
        )

        history_b = json.loads(
            engine_b.history_path.read_text(encoding="utf-8")
        )
        pulled = history_b["entries"][-1]
        self.assertEqual(pulled["pulled"], 1)
        self.assertIn(
            {"action": "download", "path": "docs/h.txt"}, pulled["items"]
        )

        (self.dir_a / "docs" / "h.txt").rename(self.dir_a / "docs" / "h2.txt")
        engine_a.sync_once()
        history_a = json.loads(
            engine_a.history_path.read_text(encoding="utf-8")
        )
        renamed = history_a["entries"][-1]
        self.assertEqual(renamed["renamed"], 1)
        self.assertIn(
            {"action": "rename", "path": "docs/h.txt", "new_path": "docs/h2.txt"},
            renamed["items"],
        )

        engine_a.record_error("网络不可达")
        history_a = json.loads(
            engine_a.history_path.read_text(encoding="utf-8")
        )
        self.assertEqual(history_a["entries"][-1]["error"], "网络不可达")

        # 无变化的同步不产生新历史
        count = len(history_a["entries"])
        engine_a.sync_once()
        history_a = json.loads(
            engine_a.history_path.read_text(encoding="utf-8")
        )
        self.assertEqual(len(history_a["entries"]), count)

    def test_upload_only_ignores_remote_changes(self):
        entry = {
            "folder_id": self.folder_id,
            "name": "项目资料",
            "path": str(self.dir_a),
            "enabled": True,
            "sync_deletes": False,
            "direction": "upload",
            "interval_seconds": 15,
        }
        engine = FolderSyncEngine(
            self.root / "client_a", "127.0.0.1", self.center.port, KEY, "PC-A",
            entry, base_url=self.center.url,
        )
        self._write(self.dir_a, "local.txt", b"local")
        result = engine.sync_once()
        self.assertEqual(result["pushed"], 1)
        self.assertEqual(result["pulled"], 0)

        entries = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        ).json()
        self.assertIn("local.txt", [e["path"] for e in entries["entries"]])

        # 远端新增文件不应被仅上传引擎拉回本地
        store = flask_app.get_folder_sync_store()
        store.put_blob(self.folder_id, _sha(b"remote"), __import__("io").BytesIO(b"remote"))
        store.commit(self.folder_id, "PC-B", 0, [{
            "op": "put", "path": "remote.txt", "sha256": _sha(b"remote"),
            "size": 6, "mtime_ns": 1,
        }])
        result = engine.sync_once()
        self.assertEqual(result["pulled"], 0)
        self.assertFalse((self.dir_a / "remote.txt").exists())

    def test_download_only_ignores_local_changes(self):
        store = flask_app.get_folder_sync_store()
        store.put_blob(self.folder_id, _sha(b"remote"), __import__("io").BytesIO(b"remote"))
        store.commit(self.folder_id, "PC-B", 0, [{
            "op": "put", "path": "remote.txt", "sha256": _sha(b"remote"),
            "size": 6, "mtime_ns": 1,
        }])
        entry = {
            "folder_id": self.folder_id,
            "name": "项目资料",
            "path": str(self.dir_a),
            "enabled": True,
            "sync_deletes": False,
            "direction": "download",
            "interval_seconds": 15,
        }
        engine = FolderSyncEngine(
            self.root / "client_a", "127.0.0.1", self.center.port, KEY, "PC-A",
            entry, base_url=self.center.url,
        )
        self._write(self.dir_a, "local.txt", b"local")
        result = engine.sync_once()
        self.assertEqual(result["pushed"], 0)
        self.assertEqual(result["pulled"], 1)
        self.assertEqual((self.dir_a / "remote.txt").read_bytes(), b"remote")
        manifest = requests.get(
            f"{self.center.url}/folder_sync/manifest/{self.folder_id}",
            headers={"key": KEY}, timeout=5,
        ).json()
        paths = [e["path"] for e in manifest["entries"]]
        self.assertNotIn("local.txt", paths)


class FolderSyncServiceTest(unittest.TestCase):
    def test_service_runs_initial_sync_and_writes_status(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        store = FolderSyncStore(base_dir=root / "server")
        reset_folder_sync_store(store)
        self.addCleanup(reset_folder_sync_store, None)
        for patcher in (
            patch.object(flask_app, "KEY", KEY),
            patch.object(flask_app, "load_clients_ip"),
            patch.object(flask_app, "notify_clients"),
            patch.object(flask_app, "touch_client"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        center = _CenterServer().start()
        self.addCleanup(center.stop)
        folder = store.create_folder("服务测试", "PC-A")
        folder_dir = root / "local"
        folder_dir.mkdir()
        (folder_dir / "a.txt").write_bytes(b"svc")
        service = FolderSyncService(
            root / "client", "127.0.0.1", center.port, KEY, "PC-A",
            [{
                "folder_id": folder["folder_id"], "name": "服务测试",
                "path": str(folder_dir), "enabled": True,
                "sync_deletes": False, "interval_seconds": 5,
            }],
            poll_seconds=0.05,
        )
        service.start()
        self.addCleanup(service.stop)
        status_path = root / "client" / "latest" / "folder_sync" / "status.json"
        deadline = time.time() + 10
        status = None
        while time.time() < deadline:
            if status_path.exists():
                try:
                    status = json.loads(status_path.read_text(encoding="utf-8"))
                except ValueError:
                    status = None
                if status and status["folders"][0].get("last_sync_at"):
                    break
            time.sleep(0.05)
        self.assertIsNotNone(status)
        row = status["folders"][0]
        self.assertEqual(row["state"], "idle")
        self.assertEqual(row["pushed"], 1)
        self.assertTrue(service.sync_folder_now(folder["folder_id"]))
        service.stop()
        self.assertFalse(service.running)


class SyncedFoldersConfigTest(unittest.TestCase):
    def test_normalize_synced_folders_filters_and_dedups(self):
        rows = ConfigManager._normalize_synced_folders([
            {"folder_id": "fs_abc123", "name": "A", "path": "C:/A"},
            {"folder_id": "fs_abc123", "name": "dup", "path": "C:/B"},
            {"folder_id": "bad id", "path": "C:/C"},
            {"folder_id": "fs_def456", "path": "C:/D", "interval_seconds": 1},
            "not-a-dict",
        ], 15)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["folder_id"], "fs_abc123")
        self.assertFalse(rows[0]["sync_deletes"])
        self.assertTrue(rows[0]["enabled"])
        self.assertEqual(rows[1]["interval_seconds"], 15)


if __name__ == "__main__":
    unittest.main()
