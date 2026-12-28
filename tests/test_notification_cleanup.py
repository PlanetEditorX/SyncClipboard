import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from common import cleanup_policy, notification_policy


class TestNotificationPolicy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self._settings = notification_policy.SETTINGS_FILE
        self._state = notification_policy.STATE_FILE
        notification_policy.SETTINGS_FILE = root / "notification_settings.json"
        notification_policy.STATE_FILE = root / "online_notify_state.json"

    def tearDown(self):
        notification_policy.SETTINGS_FILE = self._settings
        notification_policy.STATE_FILE = self._state
        self.tmp.cleanup()

    def test_defaults_and_save_roundtrip(self):
        settings = notification_policy.load_settings()
        self.assertTrue(settings["text_sync"])
        self.assertTrue(settings["file_sync"])
        self.assertTrue(settings["client_online"])
        self.assertEqual(settings["online_frequency"], "always")

        saved = notification_policy.save_settings({
            "text_sync": False,
            "file_sync": False,
            "client_online": True,
            "online_frequency": "daily",
        })
        self.assertFalse(saved["text_sync"])
        self.assertEqual(saved["online_frequency"], "daily")
        self.assertFalse(notification_policy.sync_text_allowed())
        self.assertFalse(notification_policy.sync_file_allowed())

    def test_online_frequency_hourly_and_daily(self):
        notification_policy.save_settings({
            "text_sync": True,
            "file_sync": True,
            "client_online": True,
            "online_frequency": "hourly",
        })
        base = 1_800_000_000.0
        self.assertTrue(notification_policy.allow_client_online("phone", "1.2.3.4", now=base))
        self.assertFalse(notification_policy.allow_client_online("phone", "1.2.3.4", now=base + 60))
        self.assertTrue(notification_policy.allow_client_online("phone", "1.2.3.4", now=base + 3600))
        # 不同设备单独计时
        self.assertTrue(notification_policy.allow_client_online("tablet", "1.2.3.5", now=base + 3600))

        notification_policy.save_settings({
            "text_sync": True,
            "file_sync": True,
            "client_online": True,
            "online_frequency": "daily",
        })
        day0 = datetime(2026, 12, 28, 9, 0, 0).timestamp()
        self.assertTrue(notification_policy.allow_client_online("phone", "1.2.3.4", now=day0))
        self.assertFalse(notification_policy.allow_client_online("phone", "1.2.3.4", now=day0 + 3600))
        self.assertTrue(notification_policy.allow_client_online("phone", "1.2.3.4", now=day0 + 86400))

    def test_online_notification_disabled(self):
        notification_policy.save_settings({
            "text_sync": True,
            "file_sync": True,
            "client_online": False,
            "online_frequency": "always",
        })
        self.assertFalse(notification_policy.allow_client_online("phone", "1.2.3.4"))


class TestCleanupPolicy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._settings = cleanup_policy.SETTINGS_FILE
        cleanup_policy.SETTINGS_FILE = self.root / "cleanup_settings.json"

    def tearDown(self):
        cleanup_policy.SETTINGS_FILE = self._settings
        self.tmp.cleanup()

    def test_normalize_rejects_unknown_choices(self):
        values = cleanup_policy.normalize_settings({
            "history_keep_count": 999,
            "history_keep_days": 2,
            "logs_keep_days": 45,
            "downloads_keep_count": "100",
            "downloads_keep_days": "90",
        })
        self.assertEqual(values["history_keep_count"], 500)
        self.assertEqual(values["history_keep_days"], 0)
        self.assertEqual(values["logs_keep_days"], 0)
        self.assertEqual(values["downloads_keep_count"], 100)
        self.assertEqual(values["downloads_keep_days"], 90)

    def test_prune_history_by_count_and_days(self):
        now = datetime(2026, 12, 28, 12, 0, 0)
        items = [
            {"id": str(i), "timestamp": (now - timedelta(days=10 - i)).isoformat()}
            for i in range(10)
        ]
        kept = cleanup_policy.prune_history_items(items, now=now, settings={
            "history_keep_count": 0, "history_keep_days": 3,
        })
        self.assertEqual([item["id"] for item in kept], ["7", "8", "9"])

        kept = cleanup_policy.prune_history_items(items, now=now, settings={
            "history_keep_count": 2, "history_keep_days": 0,
        })
        self.assertEqual([item["id"] for item in kept], ["8", "9"])

        kept = cleanup_policy.prune_history_items(items, now=now, settings={
            "history_keep_count": 4, "history_keep_days": 3,
        })
        self.assertEqual([item["id"] for item in kept], ["7", "8", "9"])

    def test_prune_download_records(self):
        now = datetime(2026, 12, 28, 12, 0, 0)
        records = [
            {"at": (now - timedelta(days=i)).timestamp(), "name": f"f{i}"}
            for i in range(5)
        ]
        records.reverse()
        kept = cleanup_policy.prune_download_records(records, now=now, settings={
            "downloads_keep_count": 2, "downloads_keep_days": 0,
        })
        self.assertEqual([r["name"] for r in kept], ["f1", "f0"])

        kept = cleanup_policy.prune_download_records(records, now=now, settings={
            "downloads_keep_count": 0, "downloads_keep_days": 2,
        })
        self.assertEqual([r["name"] for r in kept], ["f2", "f1", "f0"])

    def test_prune_and_clear_logs(self):
        log_dir = self.root / "log"
        log_dir.mkdir()
        old = "2026-12-20 10:00:00 [INFO] old"
        new = "2026-12-28 10:00:00 [INFO] new"
        (log_dir / "server.log").write_text(f"{old}\n{new}\ncontinuation\n", encoding="utf-8")
        removed = cleanup_policy.prune_log_files(
            3, base_dir=self.root, now=datetime(2026, 12, 28, 12, 0, 0)
        )
        self.assertEqual(removed, 1)
        content = (log_dir / "server.log").read_text(encoding="utf-8")
        self.assertNotIn("old", content)
        self.assertIn("new", content)
        self.assertIn("continuation", content)

        cleared = cleanup_policy.clear_logs(base_dir=self.root)
        self.assertEqual(cleared, 1)
        self.assertEqual((log_dir / "server.log").read_text(encoding="utf-8"), "")


if __name__ == "__main__":
    unittest.main()
