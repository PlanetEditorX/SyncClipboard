import sys
import os
import json
import winreg
import socket
import logging
import tempfile
import threading
from pathlib import Path
from common.sync_modes import MODE_BOTH, normalize_mode
from common.folder_sync_utils import (
    FOLDER_SYNC_DEFAULT_INTERVAL,
    FOLDER_SYNC_MAX_FILE_BYTES,
    is_valid_folder_id,
)
from common.utils import BASE_DIR
from gui.main_window import (
    DEFAULT_FILE_SHARE_TTL_MINUTES,
    DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS,
    DEFAULT_FOLDER_FILE_COUNT_CONFIRM,
    DEFAULT_FOLDER_ZIP_CONFIRM_GB,
    DEFAULT_NOTIFY_REMOTE_PUSH,
    DEFAULT_SHARE_DOWNLOAD_LIMIT,
    DEFAULT_UPDATE_MIRROR_PREFIX,
    DEFAULT_UPDATE_PROXY,
    DEFAULT_UPDATE_SOURCE,
    MAX_FOLDER_CONFIRM_TIMEOUT_SECONDS,
    MAX_SHARE_DOWNLOAD_LIMIT,
    MIN_FOLDER_CONFIRM_TIMEOUT_SECONDS,
    VALID_UPDATE_SOURCES,
)

logger = logging.getLogger("gui")

# 面板开启「本机服务器」时，客户端连的就是这台机器上的服务端。
# 这个地址是有意为之的配置值，不能再被加载逻辑「纠正」成本机 LAN IP。
LOCAL_SERVER_HOST = "127.0.0.1"


class ConfigManager:
    """配置管理器"""
    _CONFIG_LOCK = threading.RLock()
    # 配置文件路径常量
    CLIENT_CONFIG = BASE_DIR / "config" / "client_config.json"
    SERVER_CONFIG = BASE_DIR / "config" / "server_config.json"
    STATE_FILE = BASE_DIR / "config" / "gui_state.json"
    TEXT_LATEST_FILE = BASE_DIR / "latest" / "text_latest.json"
    FILE_LATEST_FILE = BASE_DIR / "latest" / "file_latest.json"
    def __init__(self):
        self.server_host = None
        self.server_port = None
        self.key = None
        self.local_name = socket.gethostname() # 直接使用电脑名称
        self.file_server_port = None
        self.save_path = str(Path.home() / "Downloads")
        self.server_running = False
        self.client_running = False
        self.server_local_name = "Server"
        self.appearance_mode = "System"
        # ---- 同步控制（客户端与服务器共用共享存活时间）----
        self.text_sync_mode = MODE_BOTH
        self.file_sync_mode = MODE_BOTH
        self.folder_sync_enabled = True
        self.folder_zip_confirm_gb = DEFAULT_FOLDER_ZIP_CONFIRM_GB
        self.folder_file_count_confirm = DEFAULT_FOLDER_FILE_COUNT_CONFIRM
        self.file_share_ttl_minutes = DEFAULT_FILE_SHARE_TTL_MINUTES
        # 0 = 不限制；>0 = 完成 N 次完整下载（按实际发出字节判定）后自动取消共享
        self.share_download_limit = DEFAULT_SHARE_DOWNLOAD_LIMIT
        # 目录超限确认通知的存活秒数：到点没点「允许共享」就按不共享处理
        self.folder_confirm_timeout_seconds = DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS
        # 服务器派发到本机客户端的同步是否也弹通知
        self.notify_remote_push = DEFAULT_NOTIFY_REMOTE_PUSH
        # ---- 持续文件夹同步（PC↔PC，见 docs/folder-sync-design.md）----
        self.folder_sync_interval_seconds = FOLDER_SYNC_DEFAULT_INTERVAL
        self.folder_sync_max_file_mb = FOLDER_SYNC_MAX_FILE_BYTES // (1024 * 1024)
        self.synced_folders = []
        # ---- 检查更新的网络路径（direct / mirror / manual）----
        self.update_source = DEFAULT_UPDATE_SOURCE
        self.update_mirror_prefix = DEFAULT_UPDATE_MIRROR_PREFIX
        self.update_proxy = DEFAULT_UPDATE_PROXY
        self._state_data = {}
        self._client_config_data = {}
        self._server_config_data = {}
        self._config_lock = ConfigManager._CONFIG_LOCK

        # 确保必要的目录存在
        ConfigManager.CLIENT_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        ConfigManager.TEXT_LATEST_FILE.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _read_json_object(path):
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError(f"{path.name} 必须是 JSON 对象")
        return data

    @staticmethod
    def _atomic_write_json(path, data):
        """Write JSON in the same directory, then atomically replace the target."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_name = None
        try:
            with tempfile.NamedTemporaryFile(
                mode='w',
                encoding='utf-8',
                dir=path.parent,
                prefix=f'.{path.name}.',
                suffix='.tmp',
                delete=False,
            ) as f:
                temp_name = f.name
                json.dump(data, f, ensure_ascii=False, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_name, path)
        except Exception:
            if temp_name:
                try:
                    Path(temp_name).unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def load_state(self):
        """加载服务运行状态"""
        if ConfigManager.STATE_FILE.exists():
            try:
                with open(ConfigManager.STATE_FILE, 'r', encoding='utf-8') as f:
                    s = json.load(f)
                if not isinstance(s, dict):
                    raise ValueError("GUI 状态文件必须是 JSON 对象")
                self._state_data = dict(s)
                self.server_running = s.get('server_running', False)
                self.client_running = s.get('client_running', False)
                appearance_mode = s.get('appearance_mode', 'System')
                self.appearance_mode = (
                    appearance_mode if appearance_mode in {'System', 'Light', 'Dark'} else 'System'
                )
            except Exception as e:
                logger.error(f"加载服务运行状态失败: {e}")

    def save_state(self):
        """保存服务运行状态"""
        with self._config_lock:
            try:
                state = dict(self._state_data)
                if ConfigManager.STATE_FILE.exists():
                    try:
                        state.update(self._read_json_object(ConfigManager.STATE_FILE))
                    except Exception as e:
                        logger.warning(f"重新读取 GUI 状态失败，使用内存副本: {e}")
                state.update({
                    'server_running': self.server_running,
                    'client_running': self.client_running,
                    'appearance_mode': self.appearance_mode
                })
                self._atomic_write_json(ConfigManager.STATE_FILE, state)
                self._state_data = state
                return True
            except Exception as e:
                logger.error(f"保存服务运行状态失败: {e}")
                return False

    def load_client_config(self):
        """加载客户端配置"""
        config_file = ConfigManager.CLIENT_CONFIG

        # 1. 如果配置文件不存在，创建默认配置
        if not config_file.exists():
            logger.info("客户端配置文件不存在，正在创建默认配置...")
            default_config = {
                "server_host": LOCAL_SERVER_HOST,
                "server_port": 8000,
                "key": "123456",
                "local_name": self.local_name,
                "file_server_port": 8899,
                "save_path": str(Path.home() / "Downloads"),
                "text_sync_mode": MODE_BOTH,
                "file_sync_mode": MODE_BOTH,
                "folder_sync_enabled": True,
                "folder_zip_confirm_gb": DEFAULT_FOLDER_ZIP_CONFIRM_GB,
                "folder_file_count_confirm": DEFAULT_FOLDER_FILE_COUNT_CONFIRM,
                "file_share_ttl_minutes": DEFAULT_FILE_SHARE_TTL_MINUTES,
                "share_download_limit": DEFAULT_SHARE_DOWNLOAD_LIMIT,
                "folder_confirm_timeout_seconds": DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS,
                "notify_remote_push": DEFAULT_NOTIFY_REMOTE_PUSH,
                "folder_sync_interval_seconds": FOLDER_SYNC_DEFAULT_INTERVAL,
                "folder_sync_max_file_mb": FOLDER_SYNC_MAX_FILE_BYTES // (1024 * 1024),
                "synced_folders": [],
                "update_source": DEFAULT_UPDATE_SOURCE,
                "update_mirror_prefix": DEFAULT_UPDATE_MIRROR_PREFIX,
                "update_proxy": DEFAULT_UPDATE_PROXY,
            }
            try:
                with open(config_file, 'w', encoding='utf-8') as f:
                    json.dump(default_config, f, ensure_ascii=False, indent=4)
                logger.info(f"默认配置文件已创建，电脑名称: {default_config['local_name']}")
            except Exception as e:
                logger.error(f"创建默认配置文件失败: {e}")
                return False

        # 2. 读取配置文件
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                config = json.load(f)
            if not isinstance(config, dict):
                raise ValueError("客户端配置文件必须是 JSON 对象")
        except Exception as e:
            logger.error(f"读取配置文件失败: {e}")
            return False

        # 3. 处理电脑名称：如果是默认值 "PC-01"，则替换为真实电脑名称
        need_save = False
        if config.get("local_name") == "PC-01":
            logger.info(f"检测到默认电脑名称 'PC-01'，正在替换为真实电脑名称: {self.local_name}")
            config["local_name"] = self.local_name
            need_save = True

        # 127.0.0.1 是「连接本机服务器」的合法取值，由面板开关写入；
        # 早期版本会把 127.0.0.1 自动改写成本机 LAN IP，那样开关一保存
        # 就被覆盖，客户端下次启动又连回别的地址，因此不再做此替换。

        # 4. 检查并补充缺失的字段（兼容旧版本配置文件）
        default_fields = {
            "server_host": "127.0.0.1",
            "server_port": 8000,
            "key": "",
            "local_name": self.local_name,
            "file_server_port": 8899,
            "save_path": str(Path.home() / "Downloads"),
            "text_sync_mode": MODE_BOTH,
            "file_sync_mode": MODE_BOTH,
            "folder_sync_enabled": True,
            "folder_zip_confirm_gb": DEFAULT_FOLDER_ZIP_CONFIRM_GB,
            "folder_file_count_confirm": DEFAULT_FOLDER_FILE_COUNT_CONFIRM,
            "file_share_ttl_minutes": DEFAULT_FILE_SHARE_TTL_MINUTES,
            "share_download_limit": DEFAULT_SHARE_DOWNLOAD_LIMIT,
            "folder_confirm_timeout_seconds": DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS,
            "notify_remote_push": DEFAULT_NOTIFY_REMOTE_PUSH,
            "folder_sync_interval_seconds": FOLDER_SYNC_DEFAULT_INTERVAL,
            "folder_sync_max_file_mb": FOLDER_SYNC_MAX_FILE_BYTES // (1024 * 1024),
            "synced_folders": [],
            "update_source": DEFAULT_UPDATE_SOURCE,
            "update_mirror_prefix": DEFAULT_UPDATE_MIRROR_PREFIX,
            "update_proxy": DEFAULT_UPDATE_PROXY,
        }

        for field, default_value in default_fields.items():
            if field not in config:
                logger.warning(f"配置文件缺少字段 '{field}'，使用默认值: {default_value}")
                config[field] = default_value
                need_save = True

        # 5. 如果有修改，保存配置文件
        if need_save:
            try:
                with open(config_file, 'w', encoding='utf-8') as f:
                    json.dump(config, f, ensure_ascii=False, indent=4)
                logger.info("配置文件已更新")
            except Exception as e:
                logger.error(f"保存配置文件失败: {e}")

        # 6. 赋值给实例变量
        self.server_host = config.get("server_host")
        self.server_port = config.get("server_port")
        self.key = config.get("key", "")
        self.local_name = config.get("local_name")
        self.file_server_port = config.get("file_server_port")
        self.save_path = config.get("save_path", str(Path.home() / "Downloads"))
        self.text_sync_mode = normalize_mode(config.get("text_sync_mode"))
        self.file_sync_mode = normalize_mode(config.get("file_sync_mode"))
        self.folder_sync_enabled = self._coerce_bool(
            config.get("folder_sync_enabled"), True
        )
        gb = self._tidy_gb(
            self._coerce_number(
                config.get("folder_zip_confirm_gb"), DEFAULT_FOLDER_ZIP_CONFIRM_GB
            )
        )
        # 手工改坏（0 或负数）时退回默认，避免变成「永不需要确认」
        self.folder_zip_confirm_gb = gb if gb > 0 else DEFAULT_FOLDER_ZIP_CONFIRM_GB
        count = int(
            self._coerce_number(
                config.get("folder_file_count_confirm"),
                DEFAULT_FOLDER_FILE_COUNT_CONFIRM,
            )
        )
        self.folder_file_count_confirm = (
            count if count > 0 else DEFAULT_FOLDER_FILE_COUNT_CONFIRM
        )
        ttl = int(
            self._coerce_number(
                config.get("file_share_ttl_minutes"), DEFAULT_FILE_SHARE_TTL_MINUTES
            )
        )
        self.file_share_ttl_minutes = (
            ttl if ttl > 0 else DEFAULT_FILE_SHARE_TTL_MINUTES
        )
        limit = int(
            self._coerce_number(
                config.get("share_download_limit"), DEFAULT_SHARE_DOWNLOAD_LIMIT
            )
        )
        # 手工改坏（负数 / 越界）时退回默认，避免变成「永远取不到」
        self.share_download_limit = (
            limit if 0 <= limit <= MAX_SHARE_DOWNLOAD_LIMIT
            else DEFAULT_SHARE_DOWNLOAD_LIMIT
        )
        timeout = int(
            self._coerce_number(
                config.get("folder_confirm_timeout_seconds"),
                DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS,
            )
        )
        self.folder_confirm_timeout_seconds = (
            timeout
            if MIN_FOLDER_CONFIRM_TIMEOUT_SECONDS
            <= timeout
            <= MAX_FOLDER_CONFIRM_TIMEOUT_SECONDS
            else DEFAULT_FOLDER_CONFIRM_TIMEOUT_SECONDS
        )
        self.notify_remote_push = self._coerce_bool(
            config.get("notify_remote_push"), DEFAULT_NOTIFY_REMOTE_PUSH
        )
        interval = int(
            self._coerce_number(
                config.get("folder_sync_interval_seconds"),
                FOLDER_SYNC_DEFAULT_INTERVAL,
            )
        )
        self.folder_sync_interval_seconds = (
            interval if 5 <= interval <= 3600 else FOLDER_SYNC_DEFAULT_INTERVAL
        )
        max_mb = int(
            self._coerce_number(
                config.get("folder_sync_max_file_mb"),
                FOLDER_SYNC_MAX_FILE_BYTES // (1024 * 1024),
            )
        )
        self.folder_sync_max_file_mb = (
            max_mb if 1 <= max_mb <= 10240 else FOLDER_SYNC_MAX_FILE_BYTES // (1024 * 1024)
        )
        self.synced_folders = self._normalize_synced_folders(
            config.get("synced_folders"), self.folder_sync_interval_seconds
        )
        source_mode = str(
            config.get("update_source") or DEFAULT_UPDATE_SOURCE
        ).strip().lower()
        self.update_source = (
            source_mode if source_mode in VALID_UPDATE_SOURCES else DEFAULT_UPDATE_SOURCE
        )
        self.update_mirror_prefix = (
            str(config.get("update_mirror_prefix") or "").strip().rstrip("/")
            or DEFAULT_UPDATE_MIRROR_PREFIX
        )
        self.update_proxy = str(
            config.get("update_proxy") or DEFAULT_UPDATE_PROXY
        ).strip()
        self._client_config_data = dict(config)

        logger.info(
            f"读取客户端配置 | 服务器={self.server_host}:{self.server_port} | "
            f"客户端={self.local_name} | 文字={self.text_sync_mode} | "
            f"文件={self.file_sync_mode} | 目录={self.folder_sync_enabled} | "
            f"目录阈值={self.folder_zip_confirm_gb}GB/"
            f"{self.folder_file_count_confirm}个 | "
            f"共享存活={self.file_share_ttl_minutes}分钟 | "
            f"下载次数={'不限制' if self.share_download_limit == 0 else self.share_download_limit} | "
            f"确认超时={self.folder_confirm_timeout_seconds}秒 | "
            f"派发也弹窗={self.notify_remote_push} | "
            f"更新源={self.update_source}"
        )
        return True

    @staticmethod
    def _normalize_synced_folders(value, default_interval):
        """校验持续同步目录配置，丢弃非法项并按 folder_id 去重。"""
        if not isinstance(value, list):
            return []
        result = []
        seen = set()
        for raw in value:
            if not isinstance(raw, dict):
                continue
            folder_id = str(raw.get("folder_id") or "").strip()
            path = str(raw.get("path") or "").strip()
            if not is_valid_folder_id(folder_id) or not path or folder_id in seen:
                continue
            seen.add(folder_id)
            name = str(raw.get("name") or Path(path).name or folder_id).strip()[:80]
            try:
                interval = int(raw.get("interval_seconds") or default_interval)
            except (TypeError, ValueError):
                interval = default_interval
            if not 5 <= interval <= 3600:
                interval = default_interval
            direction = str(raw.get("direction") or "both").strip().lower()
            if direction not in ("both", "upload", "download"):
                direction = "both"
            allowed_mode = str(raw.get("allowed_mode") or "all").strip().lower()
            if allowed_mode not in ("all", "allow", "deny"):
                allowed_mode = "all"
            allowed_devices = []
            for item in (raw.get("allowed_devices") or []):
                value = str(item or "").strip()[:80]
                if value and value not in allowed_devices:
                    allowed_devices.append(value)
            result.append({
                "folder_id": folder_id,
                "name": name,
                "path": path,
                "enabled": ConfigManager._coerce_bool(raw.get("enabled"), True),
                "sync_deletes": ConfigManager._coerce_bool(
                    raw.get("sync_deletes"), False
                ),
                "direction": direction,
                "interval_seconds": interval,
                "allowed_mode": allowed_mode,
                "allowed_devices": allowed_devices,
            })
        return result

    @staticmethod
    def _coerce_bool(value, default):
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() not in {"false", "0", "no", "off", ""}
        return default if value is None else bool(value)

    @staticmethod
    def _coerce_number(value, default):
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _tidy_gb(value):
        """整数值不带小数点，小数保留一位，方便面板回显。"""
        number = float(value)
        return int(number) if number.is_integer() else round(number, 1)

    def save_client_config(self):
        """保存客户端配置"""
        with self._config_lock:
            return self._save_client_config_locked()

    def _save_client_config_locked(self):
        try:
            config = dict(self._client_config_data)
            if ConfigManager.CLIENT_CONFIG.exists():
                try:
                    config.update(self._read_json_object(ConfigManager.CLIENT_CONFIG))
                except Exception as e:
                    logger.warning(f"重新读取客户端配置失败，使用内存副本: {e}")
            config.update({
                "server_host": self.server_host,
                "server_port": self.server_port,
                "key": self.key,
                "local_name": self.local_name,
                "file_server_port": self.file_server_port,
                "save_path": self.save_path,
                "text_sync_mode": normalize_mode(self.text_sync_mode),
                "file_sync_mode": normalize_mode(self.file_sync_mode),
                "folder_sync_enabled": bool(self.folder_sync_enabled),
                "folder_zip_confirm_gb": self.folder_zip_confirm_gb,
                "folder_file_count_confirm": int(self.folder_file_count_confirm),
                "file_share_ttl_minutes": int(self.file_share_ttl_minutes),
                "share_download_limit": int(self.share_download_limit),
                "folder_confirm_timeout_seconds": int(
                    self.folder_confirm_timeout_seconds
                ),
                "notify_remote_push": bool(self.notify_remote_push),
                "folder_sync_interval_seconds": int(self.folder_sync_interval_seconds),
                "folder_sync_max_file_mb": int(self.folder_sync_max_file_mb),
                "synced_folders": self._normalize_synced_folders(
                    getattr(self, "synced_folders", []),
                    int(self.folder_sync_interval_seconds),
                ),
                "update_source": self.update_source,
                "update_mirror_prefix": self.update_mirror_prefix,
                "update_proxy": self.update_proxy,
            })
            self._atomic_write_json(ConfigManager.CLIENT_CONFIG, config)
            self._client_config_data = config
            logger.info(f"客户端配置已保存 | 电脑名称: {self.local_name}")
            return True
        except Exception as e:
            logger.error(f"保存配置失败: {e}")
            return False

    def update_client_config(self, values):
        """Atomically update all UI-managed client fields in memory and on disk."""
        allowed_fields = {
            "server_host",
            "server_port",
            "key",
            "local_name",
            "file_server_port",
            "save_path",
            "text_sync_mode",
            "file_sync_mode",
            "folder_sync_enabled",
            "folder_zip_confirm_gb",
            "folder_file_count_confirm",
            "file_share_ttl_minutes",
            "share_download_limit",
            "folder_confirm_timeout_seconds",
            "notify_remote_push",
            "folder_sync_interval_seconds",
            "folder_sync_max_file_mb",
            "synced_folders",
            "update_source",
            "update_mirror_prefix",
            "update_proxy",
        }
        unknown = set(values) - allowed_fields
        if unknown:
            raise ValueError(f"未知客户端配置字段: {', '.join(sorted(unknown))}")

        with self._config_lock:
            previous = {key: getattr(self, key) for key in values}
            for key, value in values.items():
                setattr(self, key, value)
            if self._save_client_config_locked():
                return True
            for key, value in previous.items():
                setattr(self, key, value)
            return False

    def use_local_server(self):
        """把「连接的服务器」指向本机；返回配置是否真的发生变化。

        面板或托盘开启「本机服务器」时调用。客户端进程只在启动时读配置，
        因此返回 True 时调用方还要重启客户端，新地址才会生效。

        顺带把密钥同步进 server_config：切回本机之后，客户端是用面板里那个
        密钥去敲门，而本机服务器认的是自己配置里的值，两者一旦不同，
        同步会立刻 401（现象就是「开了本机服务器反而不通了」）。
        """
        if self.server_host == LOCAL_SERVER_HOST:
            return False
        changed = self.update_client_config({"server_host": LOCAL_SERVER_HOST})
        if changed:
            self.apply_key_to_server_config()
            logger.info(
                "已切换为连接本机服务器: %s:%s", LOCAL_SERVER_HOST, self.server_port
            )
        return changed

    def load_server_config(self):
        """加载服务器配置（自动创建默认配置）"""
        config_file = ConfigManager.SERVER_CONFIG

        # 1. 如果配置文件不存在，创建默认配置
        if not config_file.exists():
            logger.info("服务器配置文件不存在，正在创建默认配置...")
            default_config = {
                "key": "123456",
                "port": 8000,
                "local_name": self.local_name,
                "file_share_ttl_minutes": DEFAULT_FILE_SHARE_TTL_MINUTES,
            }
            try:
                with open(config_file, 'w', encoding='utf-8') as f:
                    json.dump(default_config, f, ensure_ascii=False, indent=4)
                logger.info(f"默认服务器配置文件已创建，端口: {default_config['port']}")
            except Exception as e:
                logger.error(f"创建默认服务器配置文件失败: {e}")
                return False

        # 2. 读取配置文件
        try:
            with open(config_file, 'r', encoding='utf-8') as f:
                config = json.load(f)
            if not isinstance(config, dict):
                raise ValueError("服务器配置文件必须是 JSON 对象")
        except Exception as e:
            logger.error(f"读取服务器配置文件失败: {e}")
            return False
        # 3. 设置默认名字
        need_save = False
        if config.get("local_name") == "Server":
            logger.info(f"检测到默认服务器名称 'Server'，正在替换为真实电脑名称: {self.local_name}")
            config["local_name"] = self.local_name
            need_save = True

        # 4. 检查并补充缺失的字段
        default_fields = {
            "key": "123456",
            "port": 8000,
            "local_name": self.local_name,
            "file_share_ttl_minutes": DEFAULT_FILE_SHARE_TTL_MINUTES,
        }

        for field, default_value in default_fields.items():
            if field not in config:
                logger.warning(f"服务器配置文件缺少字段 '{field}'，使用默认值: {default_value}")
                config[field] = default_value
                need_save = True

        # 5. 如果有修改，保存配置文件
        if need_save:
            try:
                with open(config_file, 'w', encoding='utf-8') as f:
                    json.dump(config, f, ensure_ascii=False, indent=4)
                logger.info("服务器配置文件已更新")
            except Exception as e:
                logger.error(f"保存服务器配置文件失败: {e}")

        # 5. 赋值给实例变量
        self.server_port = config.get("port")
        self.key = config.get("key", "")
        self.local_name = config.get("local_name", "Server")
        self.save_path = config.get("save_path", str(Path.home() / "Downloads"))
        self.file_share_ttl_minutes = int(
            self._coerce_number(
                config.get("file_share_ttl_minutes"), DEFAULT_FILE_SHARE_TTL_MINUTES
            )
        )
        self._server_config_data = dict(config)

        logger.info(f"读取服务器配置 | 端口={self.server_port} | 保存路径={self.save_path} | 服务器名称={self.local_name} | 共享存活={self.file_share_ttl_minutes}分钟")
        return True

    def save_server_config(self):
        """保存服务器配置"""
        with self._config_lock:
            try:
                config = dict(self._server_config_data)
                if ConfigManager.SERVER_CONFIG.exists():
                    try:
                        config.update(self._read_json_object(ConfigManager.SERVER_CONFIG))
                    except Exception as e:
                        logger.warning(f"重新读取服务器配置失败，使用内存副本: {e}")
                config.update({
                    "port": self.server_port,
                    "key": self.key,
                    "local_name": getattr(self, 'local_name', "Server"),
                    "save_path": self.save_path,
                    "file_share_ttl_minutes": int(
                        getattr(self, "file_share_ttl_minutes",
                                DEFAULT_FILE_SHARE_TTL_MINUTES)
                    ),
                })
                self._atomic_write_json(ConfigManager.SERVER_CONFIG, config)
                self._server_config_data = config
                logger.info(f"服务器配置已保存 | 端口: {self.server_port} | 保存路径: {self.save_path}")
                return True
            except Exception as e:
                logger.error(f"保存服务器配置失败: {e}")
                return False

    def apply_file_share_ttl_to_server_config(self):
        """把共享存活时间写进 server_config。

        GUI 进程只加载客户端配置，直接调 save_server_config() 会把服务器端口等
        字段覆盖成客户端的值，所以这里只动这一个键。
        """
        with self._config_lock:
            try:
                config = {}
                if ConfigManager.SERVER_CONFIG.exists():
                    try:
                        config = self._read_json_object(ConfigManager.SERVER_CONFIG)
                    except Exception as e:
                        logger.warning(f"读取服务器配置失败，将重建该字段: {e}")
                config["file_share_ttl_minutes"] = int(self.file_share_ttl_minutes)
                self._atomic_write_json(ConfigManager.SERVER_CONFIG, config)
                logger.info(f"共享存活时间已同步到服务器配置: {self.file_share_ttl_minutes} 分钟")
                return True
            except Exception as e:
                logger.error(f"同步共享存活时间失败: {e}")
                return False

    def apply_key_to_server_config(self):
        """把面板上的共享密钥写进 server_config（只动这一个键）。

        连接指向本机时，面板那个「共享密钥」同时就是本机服务器的密钥：
        客户端拿 A 去敲只认 B 的服务器会直接 401，而且从界面上看不出原因。
        和 TTL 一样只写单键，避免把服务器端口、监听地址覆盖成客户端配置。
        """
        with self._config_lock:
            try:
                config = {}
                if ConfigManager.SERVER_CONFIG.exists():
                    try:
                        config = self._read_json_object(ConfigManager.SERVER_CONFIG)
                    except Exception as e:
                        logger.warning(f"读取服务器配置失败，将重建该字段: {e}")
                if str(config.get("key", "")) == str(self.key):
                    return True          # 已经一致，不白写一次盘
                config["key"] = self.key
                self._atomic_write_json(ConfigManager.SERVER_CONFIG, config)
                logger.info("共享密钥已同步到服务器配置")
                return True
            except Exception as e:
                logger.error(f"同步共享密钥失败: {e}")
                return False

    def server_config_key(self):
        """读 server_config 里的密钥；读不到返回空串（供界面提示用）。"""
        try:
            if not ConfigManager.SERVER_CONFIG.exists():
                return ""
            return str(self._read_json_object(ConfigManager.SERVER_CONFIG).get("key", ""))
        except Exception:
            return ""

    def is_autostart_enabled(self):
        """检查是否已设置开机启动"""
        try:
            key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ) as key:
                winreg.QueryValueEx(key, "SyncClipboardTray")
                return True
        except FileNotFoundError:
            return False
        except OSError as e:
            logger.error(f"读取开机启动状态失败: {e}")
            return False

    def toggle_autostart(self, enabled):
        """切换开机启动"""
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        try:
            if enabled:
                # 开启
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --minimized'
                else:
                    cmd = f'"{sys.executable}" -m gui.run --minimized'
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, "SyncClipboardTray", 0, winreg.REG_SZ, cmd)
                logger.info("开机启动已启用")
            else:
                # 关闭
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, "SyncClipboardTray")
                logger.info("开机启动已禁用")
            return True
        except Exception as e:
            logger.error(f"开机启动操作失败: {e}")
            return False
