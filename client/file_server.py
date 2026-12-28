import os
import json
import time
import logging
import threading
import pyperclip
import requests
from collections import deque
from threading import Thread
from urllib.parse import quote, unquote
from common.utils import (
    BASE_DIR,
    reveal_in_explorer,
    fix_mojibake_filename,
    normalize_local_path,
    request_key_matches,
)
from common.notification import show_notification_with_click
from common import cleanup_policy, notification_policy
from common.transfer_integrity import (
    parse_content_range,
    resumable_error_payload,
    write_resumable,
)
from client.folder_manifest import (
    MANIFEST_MAX_ENTRIES,
    build_manifest,
    folder_display_name,
    format_size,
)
from server.core.file_latest import (
    get_file_share_ttl_seconds,
    is_file_record_expired,
    set_file_share_ttl,
)
from server.core.text_tracker import TextTracker
from flask import Flask, jsonify, send_file, request

FILE_LATEST_FILE = BASE_DIR / "latest" / "file_latest.json"
FILE_LATEST_FILE.parent.mkdir(parents=True, exist_ok=True)

# 「下载完成」不需要接收端回报：字节都是从发送端本机文件服务发出的，
# 在流式响应里累计实际 yield 的字节数，达到该共享的预期总字节就算完成。
# 完成后留几秒给接收端把最后一个文件写完，再撤销登记。
COMPLETED_GRACE_SECONDS = 2
# 兜底收尾期：会话长时间没有活动（中断、进程被杀）时由这里/TTL 清理
EXHAUSTED_GRACE_SECONDS = 30
EXHAUSTED_SWEEP_SECONDS = 3
# 下载记录只留在内存（客户端重启即清空），避免把设备 IP 长期写进磁盘
DOWNLOAD_RECORD_LIMIT = 1000

logger = logging.getLogger("client")

def get_api_key():
    return request.headers.get("key", "")

def get_files_latest_file():
    """读取最新文件数据，如果文件不存在或无效则返回 None"""
    if not FILE_LATEST_FILE.exists():
        return []
    try:
        with open(FILE_LATEST_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data
    except (json.JSONDecodeError, AttributeError):
        return None

class FileServer:
    """客户端网络服务"""
    def __init__(self, port=8899, center_host="127.0.0.1", center_port=8000, local_name="PC-01", key="123456", save_path="./uploads", share_ttl_seconds=None, download_limit=0):
        # 共享存活时间：传入则同步到全局，后续所有过期判断都用这个值
        if share_ttl_seconds is not None:
            set_file_share_ttl(share_ttl_seconds)
        # 0 = 存活期内所有已配对设备都能取；>0 = 完成 N 次完整下载后停止
        self.download_limit = max(0, int(download_limit or 0))
        self.port = port
        self.center_host = center_host
        self.center_port = center_port
        self.shared_files = {}
        self.shared_file_registered_at = {}
        self._shared_files_lock = threading.RLock()
        # file_id -> {"path", "name", "size"}：目录共享。
        # 目录不再打包，接收端拿 /manifest 清单后逐文件来取，这里只存登记信息。
        self.shared_folders = {}
        # file_id -> 正在进行的下载数：多端同时取同一份文件时，
        # 先下完的一端不能把文件删掉，否则另一端会被截断
        self._active_downloads = {}
        # ---- 下载记录 / 传输进度 / 配额 ----
        # 记录只留在内存，最近 DOWNLOAD_RECORD_LIMIT 条，供面板「下载记录」查看
        self._download_records = deque(maxlen=DOWNLOAD_RECORD_LIMIT)
        # 本次客户端运行期间实际发给接收端的字节总数（含中断的部分传输）
        self._bytes_sent_total = 0
        # file_id -> {客户端标识: {"at", "delivered": {相对路径: 字节}, "completed": 时刻|None}}
        # 按设备预留名额；「完成」由 delivered 是否覆盖预期字节判定，不看是否取过清单。
        self._share_claims = {}
        # file_id -> {相对路径: 预期字节数}：普通文件是 {"": size}，目录来自清单
        self._share_expected = {}
        # file_id -> 配额用尽时刻
        self._share_exhausted_at = {}
        # file_id -> 最后一次相关请求时刻（目录成员下载期间持续刷新）
        self._share_last_activity = {}
        # (file_id, 客户端标识) -> 取消时刻：面板点「取消」后，正在跑的那个
        # 流式响应会在下一个 chunk 处停下，而不是非要把几十 GB 发完
        self._cancelled_transfers = {}
        self._exhausted_stop = threading.Event()
        self._exhausted_thread = None
        self._remote_text_handler = None
        self._folder_sync_wake_handler = None
        # 下载中断时用来「重新登记共享」的回调（由 SyncClient 注入）。
        # 服务端的文件记录在 /request_file 返回前就清空了，而这里会为断点
        # 续传保留共享；不重新登记的话，接收端再拉一次只会走文本分支。
        self._reannounce_handler = None
        self.app = Flask(__name__)
        # 关闭 Flask 默认访问日志
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        self._register_routes()
        # 全局锁，避免同时读写剪贴板
        self.clipboard_lock = threading.Lock()
        self.last_remote_id = None
        self._last_remote_content = None
        self.last_text = ""
        self.KEY = str(key)
        self.local_name = local_name
        # 配置里常手填 "D:/Downloads"，先归一成本机原生分隔符，
        # 免得后面拼出 "D:/Downloads\文件名" 这种混合路径
        self.save_path = normalize_local_path(save_path)
        self.tracker = TextTracker()
        # 添加运行状态和服务器引用
        self.running = False
        self._server_thread = None
        self._flask_server = None

    def _register_routes(self):
        @self.app.before_request
        def guard_file_server():
            """统一鉴权：除 /ping 探活外，所有路由都要求正确的 key。

            契约与中心服务端一致（common.utils.request_key_matches）：所有端
            一律在请求头带 key。以前 /files、/check、/manifest、/file 全是
            免密的，局域网里任何人都能列出本机共享的绝对路径并直接下载。
            """
            if request.path == "/ping":
                return None
            if not request_key_matches(self.KEY):
                return jsonify({"status": "error", "message": "密钥错误"}), 403

            # 目录共享下载中：先按固定窗口清掉真正过期的登记，再给仍存活的
            # 续期。顺序不能反 —— 否则 TTL 之后来的第一个请求会把过期共享复活。
            # 逐文件传输是「一次复制 → N 个串行请求」，不续期的话后半段请求
            # 会撞上各个路由开头的 _purge_expired_files() 而 404。
            # 顺序不能反：先按固定窗口清掉真正过期的登记，再由「本次请求」
            # 刷新活动时间，最后才判断配额用尽的共享是否该收尾了。
            self._purge_expired_files()
            path = request.path
            is_batch = path.startswith("/manifest/batch")
            folder_ids = []
            member_id = None
            if is_batch:
                folder_ids = (request.args.get("ids") or "").split(",")
            elif path.startswith("/manifest/"):
                folder_ids = [path[len("/manifest/"):].split("/", 1)[0]]
            elif path.startswith("/file/") and "/" in path[len("/file/"):]:
                # /file/<id>/<相对路径> 才是目录成员；/file/<id> 是普通文件
                folder_ids = [path[len("/file/"):].split("/", 1)[0]]
                member_id = unquote(folder_ids[0].strip())
            for raw in folder_ids:
                file_id = unquote(raw.strip())
                if file_id:
                    self._touch_share(file_id)
            self._purge_exhausted_shares()

            # 只有「准入」请求预留名额：取目录清单、直接取普通文件。
            # 目录成员（/file/<id>/<相对路径>）是同一轮下载的后续请求，
            # 不再计次，完成与否由实际发出的字节数判定。
            claims = []
            if is_batch:
                claims = [("folder", unquote(raw.strip())) for raw in folder_ids]
            elif path.startswith("/manifest/"):
                claims = [("folder", unquote(path[len("/manifest/"):]).strip())]
            elif path.startswith("/file/") and "/" not in path[len("/file/"):]:
                claims = [("file", unquote(path[len("/file/"):]).strip())]
            client = self._client_identity()
            # 面板上「取消」过的设备：后续成员 / 文件请求一律挡掉，否则对方
            # 重试一次就能接着把剩下的拉完，取消等于没做。
            if path.startswith("/file/"):
                revoked_id = member_id or unquote(
                    path[len("/file/"):].strip()
                ).split("/", 1)[0]
                if revoked_id and self._is_transfer_cancelled(revoked_id, client):
                    return jsonify({
                        "status": "error",
                        "message": "该设备的共享已被电脑端取消",
                        "file_id": revoked_id,
                    }), 403
            # 次数限制开启时，目录成员也只发给「已准入会话」的设备。
            # 否则别的设备拿到 URL 就能跳过准入检查，把目录逐个文件拉走。
            if member_id and self.download_limit > 0:
                with self._shared_files_lock:
                    registered_folder = member_id in self.shared_folders
                    claimed = client in self._share_claims.get(member_id, {})
                if registered_folder and not claimed:
                    self._record_download(
                        member_id, client, "blocked",
                        "未开始下载该共享，拒绝直接下载目录成员", "folder",
                    )
                    return jsonify({
                        "status": "error",
                        "message": "该共享未由本设备开始下载；请先取目录清单，"
                                   "或回电脑重新复制一次",
                        "file_id": member_id,
                    }), 410
            for kind, file_id in claims:
                if not file_id:
                    continue
                with self._shared_files_lock:
                    registered = file_id in self.shared_files
                    is_folder = file_id in self.shared_folders
                # 目录的 /file/<id> 是 409 死链、普通文件的 /manifest 会 404，
                # 都不算准入；不存在的 id 交给路由自己回 404。
                if not registered or is_folder != (kind == "folder"):
                    continue
                allowed, message = self._claim_download(file_id, kind, client)
                if not allowed:
                    return jsonify({
                        "status": "error",
                        "message": message,
                        "file_id": file_id,
                    }), 410
            return None

        @self.app.route("/ping", methods=["GET"])
        def ping():
            return jsonify({
                "status": "ok",
                "service": "file_server"
            })

        @self.app.route("/files", methods=["GET"])
        def files():
            client_ip = request.remote_addr
            logger.info(f"获取文件下载列表 - 请求来自: {client_ip}")
            self._purge_expired_files()
            with self._shared_files_lock:
                shared_files = self.shared_files.copy()
            return jsonify({
                "count": len(shared_files),
                "files": shared_files
            })

        @self.app.route("/downloads", methods=["GET"])
        def download_records():
            """最近的下载事件 + 每个会话已传输字节（只读，面板按钮用）。

            只留在内存：记录里有客户端 IP 和设备名，没必要长期落盘。
            """
            records = self._recent_records()
            with self._shared_files_lock:
                bytes_sent_total = self._bytes_sent_total
            return jsonify({
                "status": "ok",
                "limit": self.download_limit,
                "records": records,
                "sessions": self._transfer_progress(),
                "bytes_sent_total": bytes_sent_total,
                "completed_downloads": sum(
                    1 for item in records if item["event"] == "completed"
                ),
            })

        @self.app.route("/downloads/cancel", methods=["POST"])
        def cancel_download():
            """在下载记录窗口里手动取消一次传输 / 一条共享。

            面板只拿得到 file_id 与客户端标识（`/downloads` 的 sessions），
            取消动作发生在发送端这一侧：立刻停止继续发送 + 撤销共享登记，
            后续成员请求一律 404，接收端自然停下来。
            """
            data = request.get_json(silent=True) or {}
            file_id = str(data.get("file_id") or "").strip()
            if not file_id:
                return jsonify({
                    "status": "error", "message": "缺少 file_id",
                }), 400
            client_id = str(data.get("client") or "").strip()
            stopped = self.cancel_share_download(file_id, client_id)
            return jsonify({
                "status": "ok",
                "stopped": stopped,
                "message": "已停止传输并取消共享" if stopped else "已取消共享",
            })

        @self.app.route("/folder_sync/wake", methods=["POST"])
        def folder_sync_wake():
            data = request.get_json(silent=True) or {}
            folder_id = str(data.get("folder_id") or "").strip()
            woken = False
            if self._folder_sync_wake_handler is not None:
                try:
                    woken = bool(self._folder_sync_wake_handler(folder_id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("触发文件夹同步唤醒失败: %s", exc)
            return jsonify({"status": "ok", "woken": woken})

        @self.app.route("/downloads/clear", methods=["POST"])
        def clear_download_records():
            self.clear_download_records()
            return jsonify({"status": "ok", "message": "已清空下载记录"})

        @self.app.route("/update/current_latest", methods=["POST"])
        def update_client_latest():
            data = request.get_json()
            if not data:
                return jsonify({"status": "error", "message": "无效的请求数据"}), 400
            if not request_key_matches(self.KEY):
                return jsonify({"status": "error", "message": "密钥错误"}), 403
            client_ip = request.remote_addr
            if data.get("type") == "text":
                logger.info(f"更新文字列表 - 请求来自: {client_ip}")
                latest = data.get("latest_global")
                if latest and latest.get("source") != self.local_name:
                    if self._remote_text_handler is not None:
                        self._remote_text_handler(latest)
                    elif latest["id"] != self.last_remote_id:
                        # 更新到文件（不再用共享的 text_latest.json 判重：
                        # 本机服务端推送前已把该 id 写入 global_ids）
                        # 更新剪贴板
                        with self.clipboard_lock:
                            pyperclip.copy(latest["content"])
                        # 更新记录（同时注册 ID、更新客户端最新和全局最新）
                        self.tracker.update(latest)
                        self.last_remote_id = latest["id"]
                        self._last_remote_content = latest["content"]
                        self.last_text = latest["content"]
                        logging.info(f"更新剪贴板: {latest['content'][:50]} (来自 {latest['source']})")
            else:
                logger.info(f"更新文件列表 - 请求来自: {client_ip}")
                latest = data.get("latest_global") or []
                if isinstance(latest, dict):
                    latest = [latest]
                if not isinstance(latest, list):
                    latest = []
                latest = [
                    item for item in latest
                    if not is_file_record_expired(item)
                ]
                # 获取本地已存储的文件
                file_latest = get_files_latest_file()
                if latest == file_latest:
                    logger.info(f"文件未变化，跳过写入")
                else:
                    # 只有当 file_id 不一致时才写入
                    file_latest = latest
                    with open(FILE_LATEST_FILE, "w", encoding="utf-8") as f:
                        json.dump(file_latest, f, ensure_ascii=False, indent=2)
                    logger.info("file_latest文件已更新")
            return jsonify({
                "status": "ok",
            })

        @self.app.route('/upload_file', methods=['PUT'])
        def upload_file():
            """上传文件到电脑"""
            if not request_key_matches(self.KEY):
                return jsonify({"status": "error", "message": "密钥错误"}), 403

            # request.args 已做过一次 URL 解码，不能再 unquote：文件名里字面
            # 含 %20 会被二次解码成空格，文件被悄悄改名（服务端同处已同步修）。
            encoded_filename = request.args.get('filename', 'uploaded_file')
            filename = fix_mojibake_filename(encoded_filename)

            # 安全处理文件名：去除空字符，替换反斜杠，提取最后一部分作为纯文件名
            filename = filename.replace('\x00', '')
            filename = filename.replace('\\', '/')
            filename = filename.split('/')[-1]
            if not filename or filename in ('.', '..'):
                filename = 'uploaded_file'

            file_data = None
            try:
                file_data = request.get_data(cache=False, as_text=False)
            except Exception as e:
                logger.error(f"读取原始二进制数据时出错: {e}")

            if not file_data:
                return jsonify({"status": "error", "message": "未收到文件"}), 400

            # 保存到文件：整条路径（含通知里显示的那一串）统一用本机分隔符，
            # Windows 下就是 D:\Downloads\文件名，不再出现 / 和 \ 混排
            save_file_path = normalize_local_path(
                os.path.join(self.save_path, filename)
            )
            result = write_resumable(
                save_file_path,
                file_data,
                parse_content_range(request.headers.get("Content-Range")),
                request.headers.get("X-Content-SHA256"),
            )
            if not result["ok"]:
                return jsonify(resumable_error_payload(result)), 400
            if result["status"] == "partial":
                return jsonify({
                    "status": "partial",
                    "message": "分块已接收，请继续上传",
                    "received": result["received"],
                    "next_offset": result["next_offset"],
                    "total": result["total"],
                }), 202

            logging.info(f"手机上传文件已保存: {save_file_path}（sha256={result['sha256']}）")
            source = unquote(request.headers.get("source", ""))
            msg = f"来源：{source}\n文件：{filename}\n保存：{save_file_path}"
            # 点击通知直接在资源管理器里选中刚收到的文件，省得自己去找
            if notification_policy.sync_file_allowed():
                show_notification_with_click(
                    "手机文件已保存",
                    msg + "\n点击打开所在文件夹",
                    lambda p=save_file_path: reveal_in_explorer(p),
                )
            return jsonify({
                "status": "ok",
                "message": "文件上传成功",
                "path": save_file_path,
                "sha256": result["sha256"],
            }), 200

        @self.app.route("/clear/file_latest", methods=["GET"])
        def clear_file_latest():
            if not request_key_matches(self.KEY):
                return jsonify({"status": "error", "message": "密钥错误"}), 403
            client_ip = request.remote_addr
            logger.info(f"清空文件列表 - 请求来自: {client_ip}")
            with open(FILE_LATEST_FILE, "w", encoding="utf-8") as f:
                json.dump([], f, ensure_ascii=False, indent=2)
            logger.info("file_latest文件已清空")
            return jsonify({
                "status": "ok",
            })

        @self.app.route("/check/<file_id>", methods=["GET"])
        def check_files(file_id):
            client_ip = request.remote_addr
            logger.info(f"检测文件状态 - 请求来自: {client_ip}")

            path = self.get_file_path(file_id)
            if not path:
                return jsonify({"status": "error", "message": "file_id不存在"}), 404

            # 目录共享：登记的是目录本身，接收端要按 /manifest 清单逐文件取
            if os.path.isdir(path):
                logger.info("目录共享待逐文件传输: %s -> %s", file_id, path)
                return jsonify({"status": "ok", "message": "目录共享待逐文件传输"}), 200

            if not os.path.isfile(path):
                return jsonify({"status": "error", "message": "文件不存在"}), 404

            logger.info("文件正常: %s -> %s", file_id, path)
            return jsonify({"status": "ok", "message": "文件正常"}), 200

        @self.app.route("/file/<file_id>", methods=["GET"])
        def download_file(file_id):
            client_ip = request.remote_addr
            source = request.headers.get("source", "未知设备")
            logger.info(f"获取文件下载 - 请求来自: {unquote(request.headers.get('source', ''))}({client_ip})")

            path = self.get_file_path(file_id)
            if not path:
                return jsonify({"status": "error", "message": "file_id不存在"}), 404

            # 目录共享不发整包（v1.12.4 起不再压缩）：整包会丢目录层级，
            # 也让接收端只能拿到一堆散装文件。这里只指路，让它去取清单。
            if os.path.isdir(path):
                return jsonify({
                    "status": "error",
                    "file_id": file_id,
                    "message": "目录共享请先取 /manifest/<file_id> 再逐文件下载",
                    "manifest_url": "{}/manifest/{}".format(
                        request.host_url.rstrip("/"), file_id),
                }), 409

            if not os.path.isfile(path):
                return jsonify({"status": "error", "message": "文件不存在"}), 404

            try:
                expected_size = os.path.getsize(path)
            except OSError:
                expected_size = 0
            # 普通文件只有一个成员，键用空串；目录清单的键是相对路径
            self._set_expected(file_id, {"": expected_size})
            logger.info("文件下载请求: %s -> %s（%s）", file_id, path,
                        format_size(expected_size))

            response = send_file(path, as_attachment=True)
            # 用生成器把响应体包一层：累计真正发出的字节，只有发满整个
            # 文件才算「下载完成」。直接依赖 call_on_close 不可行 ——
            # send_file 返回的是 direct_passthrough 响应，Werkzeug 不会回调
            # Response.close。
            inner = response.response
            sent_all = False
            sent_bytes = 0
            # request 上下文在流式响应期间可能已经弹出，客户端标识先取好
            client = self._client_identity()
            self._begin_download(file_id)

            def body_stream():
                nonlocal sent_all, sent_bytes
                try:
                    for chunk in inner:
                        # 面板点了「取消」：立刻停在下一个 chunk，不再往下发
                        if self._is_transfer_cancelled(file_id, client):
                            break
                        sent_bytes += len(chunk)
                        yield chunk
                    else:
                        sent_all = True
                finally:
                    # 先关文件句柄再删文件（Windows 下句柄未关会导致删除失败）
                    close_inner = getattr(inner, "close", None)
                    if callable(close_inner):
                        try:
                            close_inner()
                        except Exception:
                            pass
                    others = self._end_download(file_id)
                    self._add_bytes_sent(sent_bytes)
                    if not sent_all:
                        if self._is_transfer_cancelled(file_id, client):
                            # 主动取消不是「断网」：既不重登记共享，也别记成
                            # 传输中断，否则记录里会多出一条误导性事件
                            self._record_download(
                                file_id, client, "interrupted",
                                f"已手动取消（已发 {format_size(sent_bytes)}）",
                                bytes_sent=sent_bytes,
                            )
                            return
                        self._finish_download(file_id, client, False, sent_bytes)
                        self._keep_for_retry(file_id, path)
                        return
                    self._finish_download(file_id, client, True, sent_bytes)
                    if others > 0:
                        # 还有别的设备在取同一份内容，等它取完再清理
                        logger.info("其他设备仍在下同一份内容，暂不取消共享: %s", file_id)
                    elif self._is_exhausted(file_id):
                        # _cancel_if_idle 通常已经撤销登记，这里兜底
                        self.unregister_file(file_id)
                    elif file_id in self.shared_files:
                        # 不限制次数时，存活期内所有设备都能取；到期由清理兜底
                        logger.info("共享仍可下载，保留登记至到期: %s", file_id)

            response.response = body_stream()
            return response

        @self.app.route("/manifest/batch", methods=["GET"])
        def folder_manifest_batch():
            """多个目录的**合并**清单：把二维的「目录 → 条目」在一处摊平。

            为什么要有这个接口：iOS 快捷指令里「重复每一项」嵌两层时，内层拿到
            的 Repeat Item 是空的 —— v5 的真机现象就是内层取 `url` 得到空值，
            「获取 URL 内容」直接报「未指定 URL」。所以接收端全程只能遍历**一
            层**：所有目录的文件必须先合并成一张表，`dir` 也就得在这里补上
            「根目录名/」前缀，接收端不必再拼字符串。
            """
            self._purge_expired_files()
            ids, seen = [], set()
            for raw in (request.args.get("ids") or "").split(","):
                file_id = raw.strip()
                if file_id and file_id not in seen:
                    seen.add(file_id)
                    ids.append(file_id)
            if not ids:
                return jsonify({
                    "status": "error",
                    "message": "缺少 ids 参数（形如 ?ids=a,b）",
                }), 400

            base = request.host_url.rstrip("/")
            entries, empty_dirs, notices, roots = [], [], [], []
            hit_ids = []
            total_size, total_dirs, truncated = 0, 0, False
            for file_id in ids:
                folder = self._folder_root(file_id)
                if not folder:
                    continue
                payload = build_manifest(folder)
                if payload is None:
                    continue
                root = payload["root"]
                roots.append(root)
                hit_ids.append(file_id)
                prefix = root.rstrip("/") + "/"
                total_size += payload["total_size"]
                total_dirs += len(payload["dirs"])
                if payload["truncated"]:
                    truncated = True
                if payload.get("notice") and payload["notice"] not in notices:
                    notices.append(payload["notice"])
                for rel_dir in payload["empty_dirs"]:
                    empty_dirs.append(prefix + rel_dir)
                for entry in payload["entries"]:
                    # dir 补上根目录名：接收端拿到就能直接当子路径用，
                    # 多个目录混在一起也不会撞车。
                    entry["dir"] = prefix + entry["dir"]
                    # prefix 是同一路径**去掉末尾斜杠**的版本，专供快捷指令
                    # 拼「prefix + "/" + 文件名」：斜杠必须是字面字符，不能
                    # 指望变量值自带的尾斜杠 —— iOS 的「存储到文件」会对子
                    # 路径做规范化，变量结尾的 "/" 会被吃掉，于是 `目录名/`
                    # 退化成 `目录名` 并被当成**文件名**，一阵覆盖之后「下载」
                    # 里只剩一个叫「目录名」的无扩展名文件（v6 真机现象）。
                    # 根目录下的文件原来 dir 为空串，这里靠根名兜住，保证
                    # prefix 永远非空，拼出来不会出现前导 "/"。
                    entry["prefix"] = entry["dir"].rstrip("/")
                    entry["url"] = "{}/file/{}/{}".format(
                        base, file_id, quote(entry["path"], safe="/"))
                    # 内部标记：合并截断后要按目录反推「该设备该下哪些文件」，
                    # 才能按字节判定下载完成。接收端按 key 取值，多一个字段无影响。
                    entry["file_id"] = file_id
                    entries.append(entry)

            if not entries and not roots:
                return jsonify({
                    "status": "error",
                    "message": "目录共享都不存在或已失效，请回电脑重新复制",
                }), 404

            # 手工维护条数上限：单个目录时由 build_manifest 截断，多个目录
            # 合并后也要有总上限，否则接收端会被几千个请求拖死。
            if len(entries) > MANIFEST_MAX_ENTRIES:
                entries = entries[:MANIFEST_MAX_ENTRIES]
                truncated = True
                notices.append(
                    f"目录文件超过 {MANIFEST_MAX_ENTRIES} 个，只传前 "
                    f"{MANIFEST_MAX_ENTRIES} 个，请拆成几个目录分别同步")

            # 给每条补上「第几个 / 共几个」：接收端直接读，就能弹
            # 「正在下载 第 3/10 个：xxx.pdf」。让服务端算而不是让快捷指令
            # 自己累加 —— iOS 里做计数得靠「计算」动作维护变量，多一个动作就
            # 多一个可能在真机上炸的点，而这边的编号是确定的、可测试的。
            total_entries = len(entries)
            for position, entry in enumerate(entries, 1):
                entry["index"] = position
                entry["total"] = total_entries
            # 合并截断后重算，返回的总字节数与清单里真正能下载的条目一致
            total_size = sum(entry["size"] for entry in entries)

            logger.info("合并清单: %s -> %s 个文件 / %s 个目录（截断=%s，%s）",
                        ",".join(ids), len(entries), total_dirs, truncated,
                        format_size(total_size))
            client = self._client_identity()
            for file_id in hit_ids:
                expected = {
                    entry["path"]: entry["size"]
                    for entry in entries if entry.get("file_id") == file_id
                }
                self._set_expected(file_id, expected)
                self._record_download(
                    file_id, client, "manifest",
                    f"清单已交付：{len(expected)} 个文件 / "
                    f"{format_size(sum(expected.values()))}", "folder",
                    total=sum(expected.values()),
                )
                # 空目录没有成员文件可下，清单交付即是一次完整下载
                self._check_completion(file_id, client)
            # 内部标记不进对外清单契约，避免老接收端遍历字典键时多出一项
            for entry in entries:
                entry.pop("file_id", None)
            return jsonify({
                "status": "ok",
                "roots": roots,
                # 只共享一个目录时把名字也直接给出，通知里好显示
                "root": roots[0] if len(roots) == 1 else "、".join(roots),
                "count": len(entries),
                "dirs_count": total_dirs,
                "total_size": total_size,
                "truncated": truncated,
                "notice": "；".join(notices),
                "empty_dirs": empty_dirs,
                "entries": entries,
            }), 200

        @self.app.route("/manifest/<file_id>", methods=["GET"])
        def folder_manifest(file_id):
            """目录共享的文件清单：逐文件传输的唯一入口。

            目录不再打包 —— iOS 的「解压缩」会把包内目录摊平，接收端只能拿到
            一堆散装文件。清单给出每项的相对路径和下载地址，接收端逐项下载并
            写回子目录，层级由清单承载，不经过任何归档格式。
            """
            self._purge_expired_files()
            folder = self._folder_root(file_id)
            if not folder:
                return jsonify({
                    "status": "error",
                    "file_id": file_id,
                    "message": "file_id 不存在或不是目录共享",
                }), 404

            payload = build_manifest(folder)
            if payload is None:
                return jsonify({
                    "status": "error",
                    "file_id": file_id,
                    "message": "目录已不存在或无法读取",
                }), 404

            # 用请求带的 Host 拼绝对地址：接收端就是通过这个地址找到我们的，
            # 回给它的地址一定能用，不必猜本机网卡 IP。
            base = request.host_url.rstrip("/")
            for entry in payload["entries"]:
                entry["url"] = "{}/file/{}/{}".format(
                    base, file_id, quote(entry["path"], safe="/"))
            payload["file_id"] = file_id
            # 预期字节以**清单里真正列出的条目**为准：清单被截断时也按实际
            # 可下载的部分判定完成，不会永远等那 20000 条之外的文件。
            expected = {
                entry["path"]: entry["size"] for entry in payload["entries"]
            }
            self._set_expected(file_id, expected)
            logger.info("目录清单: %s -> %s 个文件 / %s（截断=%s）",
                        file_id, payload["count"],
                        format_size(payload["total_size"]),
                        payload["truncated"])
            client = self._client_identity()
            self._record_download(
                file_id, client, "manifest",
                f"清单已交付：{len(expected)} 个文件 / "
                f"{format_size(payload['total_size'])}", "folder",
                total=payload["total_size"],
            )
            self._check_completion(file_id, client)
            return jsonify(payload), 200

        @self.app.route("/file/<file_id>/<path:rel_path>", methods=["GET"])
        def download_member(file_id, rel_path):
            """目录共享里的单个文件。

            与 `/file/<file_id>` 的区别：这里只发一个文件；每个响应累计
            实际发出的字节，等清单里的成员全部发满才判定整轮下载完成，
            再由配额逻辑决定是否撤销共享（或留到 TTL 到期）。
            """
            self._purge_expired_files()
            folder = self._folder_root(file_id)
            if not folder:
                return jsonify({
                    "status": "error",
                    "message": "file_id 不存在或不是目录共享",
                }), 404

            rel_key = unquote(rel_path)
            base = os.path.realpath(folder)
            target = os.path.realpath(os.path.join(base, rel_key))
            # 目录穿越（../、绝对路径、指向目录外的符号链接）一律拒掉
            try:
                inside = os.path.commonpath([base, target]) == base
            except ValueError:      # 不同盘符
                inside = False
            if not inside or not os.path.isfile(target):
                logger.warning("拒绝越界的目录内文件请求: %s -> %s",
                               file_id, rel_path)
                return jsonify({
                    "status": "error",
                    "message": "文件不存在或路径越界",
                }), 404

            logger.info("目录内文件下载: %s -> %s", file_id, target)
            response = send_file(target, as_attachment=True,
                                 download_name=os.path.basename(target))
            # 目录成员是「一次准入 → N 个串行请求」：每个响应都累计实际发
            # 出的字节，写进该设备的进度表；最后一个成员发满时判定下载完成。
            # 同时跟踪活跃下载，避免大文件传一半时后台清理把共享撤掉。
            inner = response.response
            client = self._client_identity()
            sent_all = False
            sent_bytes = 0
            self._begin_download(file_id)

            def body_stream():
                nonlocal sent_all, sent_bytes
                try:
                    for chunk in inner:
                        # 面板点了「取消」：立刻停在下一个 chunk，不再往下发
                        if self._is_transfer_cancelled(file_id, client):
                            break
                        sent_bytes += len(chunk)
                        yield chunk
                    else:
                        sent_all = True
                finally:
                    close_inner = getattr(inner, "close", None)
                    if callable(close_inner):
                        try:
                            close_inner()
                        except Exception:
                            pass
                    self._end_download(file_id)
                    self._add_bytes_sent(sent_bytes)
                    self._touch_share(file_id)
                    if not sent_all:
                        detail = (
                            f"已手动取消（已发 {format_size(sent_bytes)}）"
                            if self._is_transfer_cancelled(file_id, client)
                            else f"成员文件传输中断（已发 {format_size(sent_bytes)}）"
                        )
                        self._record_download(
                            file_id, client, "interrupted", detail,
                            "folder", bytes_sent=sent_bytes,
                        )
                    else:
                        self._record_transfer(file_id, client, rel_key, sent_bytes)

            response.response = body_stream()
            return response

    # ---------------- 下载记录 / 传输字节 / 配额 ----------------

    def _client_identity(self):
        """客户端标识：设备名 + IP。按设备计次，同一设备重试不重复占名额。"""
        source = unquote(request.headers.get("source", "") or "").strip()
        ip = request.remote_addr or "?"
        return f"{source}@{ip}" if source else ip

    def _share_info(self, file_id):
        """返回 (显示名, 类型)；已释放的共享退回 file_id。"""
        with self._shared_files_lock:
            info = self.shared_folders.get(file_id)
            if info:
                return info["name"], "folder"
            path = self.shared_files.get(file_id)
        if path:
            return os.path.basename(path) or path, "file"
        return file_id, "unknown"

    def _recent_records(self):
        with self._shared_files_lock:
            self._download_records = deque(
                cleanup_policy.prune_download_records(list(self._download_records)),
                maxlen=DOWNLOAD_RECORD_LIMIT,
            )
            return list(reversed(self._download_records))

    def clear_download_records(self):
        with self._shared_files_lock:
            self._download_records.clear()
            self._bytes_sent_total = 0

    def _transfer_progress(self):
        """每个 (共享, 设备) 会话实际发出的字节 / 预期总字节。

        `/downloads` 用它给出「谁已经拿走了多少数据」，面板直接展示，
        不必等对方回报下载完成。
        """
        with self._shared_files_lock:
            snapshot = {
                fid: {
                    client: dict(session, delivered=dict(session["delivered"]))
                    for client, session in sessions.items()
                }
                for fid, sessions in self._share_claims.items()
            }
            expected_map = {
                fid: dict(expected)
                for fid, expected in self._share_expected.items()
            }
        rows = []
        for file_id, sessions in snapshot.items():
            expected = expected_map.get(file_id, {})
            total = sum(expected.values())
            name, kind = self._share_info(file_id)
            for client, session in sessions.items():
                delivered = session["delivered"]
                sent = sum(delivered.get(rel, 0) for rel in expected)
                rows.append({
                    "file_id": file_id,
                    "name": name,
                    "kind": kind,
                    "client": client,
                    "sent": sent,
                    "total": total,
                    "percent": 100 if total <= 0
                    else min(100, round(sent * 100 / total)),
                    "parts": sum(1 for rel in expected if rel in delivered),
                    "files": len(expected),
                    "state": "completed" if session["completed"] else "active",
                    "at": session["at"],
                })
        return rows

    def _record_download(self, file_id, client, event, detail="", kind=None,
                         bytes_sent=None, sent=None, total=None):
        """追加一条下载事件并写日志。记录只在内存，重启客户端即清空。"""
        at = time.time()
        name, detected_kind = self._share_info(file_id)
        with self._shared_files_lock:
            sessions = self._share_claims.get(file_id, {})
            # 「第几次」= 已完成完整下载的设备数，不是已准入的设备数
            count = sum(1 for s in sessions.values() if s.get("completed"))
            expected = self._share_expected.get(file_id, {})
            delivered = sessions.get(client, {}).get("delivered", {})
            if sent is None:
                sent = sum(delivered.get(rel, 0) for rel in expected)
            if total is None:
                total = sum(expected.values())
            self._download_records = deque(
                cleanup_policy.prune_download_records(list(self._download_records)),
                maxlen=DOWNLOAD_RECORD_LIMIT,
            )
            record = {
                "at": at,
                "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(at)),
                "file_id": file_id,
                "name": name,
                "kind": kind or detected_kind,
                "client": client,
                "event": event,
                "detail": detail,
                "count": count,
                "limit": self.download_limit,
                # 本次响应实际发出的字节，以及该设备的累计进度
                "bytes": bytes_sent or 0,
                "sent": sent,
                "total": total,
                "percent": 100 if total <= 0
                else min(100, round(sent * 100 / total)),
            }
            self._download_records.append(record)
            self._download_records = deque(
                cleanup_policy.prune_download_records(list(self._download_records)),
                maxlen=DOWNLOAD_RECORD_LIMIT,
            )
        limit_text = "不限制" if self.download_limit == 0 else self.download_limit
        logger.info(
            "下载记录 | %s | %s | %s | %s | 已完成%s/%s次 | %s/%s | %s",
            record["time"], name, client, event, count, limit_text,
            format_size(sent), format_size(total), detail,
        )
        return record

    def _claim_download(self, file_id, kind, client):
        """准入一次下载会话（按设备预留名额）。返回 (是否放行, 拒绝原因)。

        这里只做准入，**不**算下载完成：真正的一次下载以实际发出的字节数
        达到共享预期总字节为准（见 `_record_transfer`）。预留名额可以避免
        「第一个设备还在下 100MB，第二个设备也进来下完」造成超发。
        同一设备重试 / 断点续传复用同一会话，不重复占名额。
        """
        limit = self.download_limit
        now = time.time()
        blocked = False
        with self._shared_files_lock:
            claims = self._share_claims.setdefault(file_id, {})
            self._share_last_activity[file_id] = now
            if client in claims:
                return True, ""
            if limit > 0 and len(claims) >= limit:
                blocked = True
            else:
                claims[client] = {
                    "at": now, "delivered": {}, "completed": None,
                }
        if blocked:
            self._record_download(
                file_id, client, "blocked", "已有设备在下载，拒绝新设备", kind
            )
            return False, (
                f"该共享已由 {limit} 个设备下载中或已完成；"
                "请在电脑上重新复制一次"
            )
        self._record_download(file_id, client, "started", "客户端开始下载", kind)
        return True, ""

    def _set_expected(self, file_id, expected):
        """登记该共享的预期字节：普通文件 {"": size}，目录来自清单条目。"""
        with self._shared_files_lock:
            self._share_expected[file_id] = dict(expected)

    def _record_transfer(self, file_id, client, rel_path, sent_bytes):
        """累计一次**完整**发出的字节；覆盖全部预期条目即判定下载完成。

        同一成员重复下载取 max 不重复累加，重试 / 断点续传不会虚增进度。
        只有 `sent_bytes >= 该文件预期大小` 才算这个成员真的发出去了。
        """
        now = time.time()
        with self._shared_files_lock:
            sessions = self._share_claims.get(file_id, {})
            session = sessions.get(client)
            expected = self._share_expected.get(file_id)
            if session is None or expected is None:
                # 不限制时老客户端会直接拼成员 URL，没有准入会话：不统计、不拦
                return
            # 清单里的 path 是原始相对路径；客户端可能对 URL 做过二次编码，
            # 两种写法都认，免得进度永远对不上、下载被判成未完成。
            key = rel_path if rel_path in expected else unquote(rel_path)
            session["delivered"][key] = max(
                session["delivered"].get(key, 0), sent_bytes
            )
            delivered = session["delivered"]
            done = (
                session["completed"] is None
                and all(rel in delivered and delivered[rel] >= size
                        for rel, size in expected.items())
            )
            sent = sum(delivered.get(rel, 0) for rel in expected)
            total = sum(expected.values())
            parts = sum(1 for rel in expected if rel in delivered)
            if done:
                session["completed"] = now
            completed_count = sum(
                1 for s in sessions.values() if s.get("completed")
            )
            exhausted = False
            if (done and self.download_limit > 0
                    and completed_count >= self.download_limit):
                self._share_exhausted_at[file_id] = now
                exhausted = True
        detail = (f"已传输 {format_size(sent)} / {format_size(total)}"
                  f"（{parts}/{len(expected)} 个文件）")
        if done:
            self._record_download(
                file_id, client, "completed", "下载完成：" + detail,
                bytes_sent=sent_bytes, sent=sent, total=total,
            )
        else:
            # 进度不写进事件列表：一个几千文件的目录会把 200 条记录刷爆，
            # 面板改读 /downloads 的 sessions 汇总。
            logger.info("下载进度 | %s | %s | %s", file_id, client, detail)
        if exhausted:
            self._record_download(
                file_id, "-", "exhausted",
                f"已完成 {completed_count} 次完整下载，停止接受新设备",
                sent=total, total=total,
            )
            self._cancel_if_idle(file_id)

    def _check_completion(self, file_id, client):
        """清单交付后立刻判一次：空目录（无成员文件）取完清单即算完成。"""
        self._record_transfer(file_id, client, "", 0)

    def _cancel_if_idle(self, file_id):
        """下载完成且没有其它响应在传输时立即撤销登记。

        数据已经全部 yield 出去了，撤销只影响**后续**请求，不会截断当前响应；
        若同一共享还有别的流式响应在跑，交给收尾扫描等它们结束。
        """
        with self._shared_files_lock:
            busy = self._active_downloads.get(file_id, 0) > 0
            exhausted = file_id in self._share_exhausted_at
        if busy or not exhausted:
            return
        self._record_download(file_id, "-", "cancelled", "下载完成，自动取消共享")
        self._release_file(file_id, "下载完成后自动取消共享")

    def _finish_download(self, file_id, client, success, bytes_sent=0):
        """普通文件流式响应结束：按字节记进度，或中断时归还名额。"""
        if success:
            self._record_transfer(file_id, client, "", bytes_sent)
            return
        released = False
        with self._shared_files_lock:
            claims = self._share_claims.get(file_id)
            session = claims.get(client) if claims else None
            if session is not None and not session["completed"]:
                claims.pop(client, None)
                released = True
                if self.download_limit > 0 and len(claims) < self.download_limit:
                    self._share_exhausted_at.pop(file_id, None)
        self._record_download(
            file_id, client, "interrupted",
            ("传输中断，已归还下载名额" if released else "传输中断")
            + f"（已发 {format_size(bytes_sent)}）",
            bytes_sent=bytes_sent,
        )

    def _is_exhausted(self, file_id):
        with self._shared_files_lock:
            return file_id in self._share_exhausted_at

    def cancel_share_download(self, file_id, client=""):
        """手动取消：停发 + 撤销访问。返回是否真的打断了一次传输。

        两种结局都走这里：
        - 行还在「进行中」：把该设备记进撤销表（正在跑的流式响应下一个
          chunk 就收尾，后续成员请求直接 403），并把它占的名额还回去；
        - 行已「完成」：只是撤销共享，已完成次数不受影响。

        撤销登记放在事件记账之后：`_record_download` 要靠共享信息取显示名，
        先撤销的话事件里就只剩一串 file_id。
        """
        client = (client or "").strip()
        stopped = False
        with self._shared_files_lock:
            # 顺手清掉已经释放的共享留下的撤销记录：撤销表要能一直留到
            # 那次流式响应真正收尾，所以不能跟着 _release_file 一起清
            for key in [
                k for k in self._cancelled_transfers
                if k[0] not in self.shared_files
                and k[0] not in self.shared_folders
            ]:
                self._cancelled_transfers.pop(key, None)
            sessions = self._share_claims.get(file_id, {})
            session = sessions.get(client) if client else None
            if session is not None and not session["completed"]:
                stopped = True
                sessions.pop(client, None)
                self._cancelled_transfers[(file_id, client)] = time.time()
                if self.download_limit > 0 and len(sessions) < self.download_limit:
                    self._share_exhausted_at.pop(file_id, None)
            # 别的设备还在取同一份内容时只掐这一台，共享留给它继续用
            keep_share = bool(client) and any(
                not s.get("completed") for s in sessions.values()
            )
        detail = (
            "在下载记录里手动取消：已停止发送并撤销该设备的访问"
            if stopped else "在下载记录里手动取消共享"
        )
        self._record_download(file_id, client or "-", "manual_cancel", detail)
        if not keep_share:
            self._release_file(file_id, "在下载记录里手动取消共享")
        return stopped

    def _is_transfer_cancelled(self, file_id, client):
        """该设备对该共享的访问是否已被手动撤销。"""
        with self._shared_files_lock:
            return (file_id, client) in self._cancelled_transfers

    def _purge_exhausted_shares(self, now=None):
        """配额用尽的兜底清理：正常情况下完成时已由 `_cancel_if_idle` 撤销。

        完成的共享只留几秒给接收端写完最后一个文件；没有完成的僵死会话
        （下载中断、进程被杀）留长一点，最后仍由 TTL 兜底。
        """
        current = time.time() if now is None else now
        with self._shared_files_lock:
            completed = {
                fid for fid, sessions in self._share_claims.items()
                if any(s.get("completed") for s in sessions.values())
            }
            candidates = [
                fid for fid, at in self._share_exhausted_at.items()
                if current - self._share_last_activity.get(fid, at)
                >= (COMPLETED_GRACE_SECONDS if fid in completed
                    else EXHAUSTED_GRACE_SECONDS)
                and self._active_downloads.get(fid, 0) == 0
            ]
        for fid in candidates:
            self._record_download(
                fid, "-", "cancelled", "下载次数用尽，自动取消共享"
            )
            self._release_file(fid, "下载完成后自动取消共享")
        return len(candidates)

    def _sweep_exhausted(self):
        """客户端停止发请求后也能取消共享（惰性检查只能由请求触发）。"""
        while not self._exhausted_stop.wait(EXHAUSTED_SWEEP_SECONDS):
            try:
                self._purge_exhausted_shares()
            except Exception:
                logger.exception("清理已用尽共享失败")

    def _folder_root(self, file_id):
        """目录共享的本地根路径；不是目录共享则返回 None。"""
        with self._shared_files_lock:
            info = self.shared_folders.get(file_id)
        return info["path"] if info else None

    def _add_bytes_sent(self, num_bytes):
        """把一次响应真正发出的字节计入总量（下载记录与面板汇总用）。"""
        if not num_bytes:
            return
        with self._shared_files_lock:
            self._bytes_sent_total += num_bytes

    def _begin_download(self, file_id):
        with self._shared_files_lock:
            self._active_downloads[file_id] = self._active_downloads.get(file_id, 0) + 1

    def _end_download(self, file_id):
        """减掉一个下载中的计数，返回剩余数量。"""
        with self._shared_files_lock:
            left = self._active_downloads.get(file_id, 1) - 1
            if left > 0:
                self._active_downloads[file_id] = left
            else:
                self._active_downloads.pop(file_id, None)
                left = 0
            return left

    def _keep_for_retry(self, file_id, path):
        """下载中途失败：保留共享，等对方重试，到期由清理逻辑兜底。

        之前这里不分成功失败一律取消共享，结果是手机端传到一半断网、进程被杀，
        共享当场被撤，对方再点一次只剩 404，只能回电脑重新复制一遍。
        """
        with self._shared_files_lock:
            registered_at = self.shared_file_registered_at.get(file_id)
        if registered_at is None:
            return
        remaining = int(max(0, get_file_share_ttl_seconds() - (time.time() - registered_at)))
        logger.warning(
            "文件传输中断，保留共享以便重试: %s -> %s（剩余 %ss）",
            file_id, path, remaining,
        )
        # 光保留没用：服务端的文件记录在 /request_file 返回前就清空了，
        # 接收端再拉一次只会拿到文本分支。这里通知上层重新登记一次共享。
        self._trigger_reannounce()

    def _trigger_reannounce(self):
        handler = self._reannounce_handler
        if handler is None:
            return

        def run():
            try:
                handler()
            except Exception:
                logger.exception("重新登记共享失败")

        Thread(target=run, name="share-reannounce", daemon=True).start()

    def set_reannounce_handler(self, handler):
        """注入「共享需要重新登记」回调（下载中断时调用）。"""
        self._reannounce_handler = handler

    def set_folder_sync_wake_handler(self, handler):
        """注入持续目录同步唤醒回调（服务端 commit 后调用）。"""
        self._folder_sync_wake_handler = handler

    def share_entries(self):
        """把当前仍持有的共享整理成 `/file_sync` 需要的 file_list。

        用于下载中断后的重新登记：目录按 kind=folder 上报真实目录名与体积
        （接收端据此取 /manifest 清单），普通文件按路径现取体积。
        """
        entries = []
        with self._shared_files_lock:
            shared = dict(self.shared_files)
            folders = {fid: dict(info) for fid, info in self.shared_folders.items()}
            exhausted = set(self._share_exhausted_at)
        for file_id, path in shared.items():
            # 次数已用尽的共享不能再广播出去，否则别的设备会拿到必然 410 的链接
            if file_id in exhausted:
                continue
            info = folders.get(file_id)
            if info is not None:
                entries.append({
                    "file_id": file_id,
                    "path": info["path"],
                    "name": info["name"],
                    "size": info.get("size") or 0,
                    "kind": "folder",
                })
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            entries.append({
                "file_id": file_id,
                "path": path,
                "name": os.path.basename(path),
                "size": size,
                "kind": "file",
            })
        return entries

    def set_remote_text_handler(self, handler):
        """将远程文字交给剪贴板监听器统一处理，避免接收后再次上传。"""
        self._remote_text_handler = handler

    def register_folder(self, file_id, folder_path, name=None, size=0):
        """登记一个目录共享。

        只登记路径与体积，不碰文件内容：接收端来取时按 /manifest 清单逐文件
        下载。这里既不做压缩也不做预览扫描，本地复制一个大目录但根本不传输时
        不会有任何额外开销；超限确认与体积统计在复制时就已完成，用户能当场
        看到结果。
        """
        info = {
            "path": folder_path,
            "name": name or folder_display_name(folder_path),
            "size": size,
        }
        with self._shared_files_lock:
            self.shared_files[file_id] = folder_path
            self.shared_file_registered_at[file_id] = time.time()
            self.shared_folders[file_id] = info
        logger.info("注册共享目录(逐文件传输): %s -> %s", file_id, folder_path)

    def register_file(self, file_id, path):
        """注册共享文件。"""
        with self._shared_files_lock:
            self.shared_files[file_id] = path
            self.shared_file_registered_at[file_id] = time.time()
        logger.info("注册共享文件: %s -> %s", file_id, path)

    def _release_file(self, file_id, reason="取消共享"):
        """移除一条共享记录。"""
        with self._shared_files_lock:
            path = self.shared_files.pop(file_id, None)
            self.shared_file_registered_at.pop(file_id, None)
            self.shared_folders.pop(file_id, None)
            self._share_claims.pop(file_id, None)
            self._share_expected.pop(file_id, None)
            self._share_exhausted_at.pop(file_id, None)
            self._share_last_activity.pop(file_id, None)
        if path is None:
            return
        logger.info("%s: %s -> %s", reason, file_id, path)

    def unregister_file(self, file_id):
        """
        取消共享
        """
        self._release_file(file_id, "取消共享")

    def clear_files(self):
        """
        清空共享列表
        """
        with self._shared_files_lock:
            self.shared_files.clear()
            self.shared_file_registered_at.clear()
            self.shared_folders.clear()
            self._share_claims.clear()
            self._share_expected.clear()
            self._share_exhausted_at.clear()
            self._share_last_activity.clear()
            self._cancelled_transfers.clear()
        logger.info("共享文件列表已清空")

    def _touch_share(self, file_id):
        """目录共享下载进行中：刷新登记时间，把 TTL 变成滑动窗口。

        逐文件传输是「一次复制 → N 个串行请求」，固定 TTL 会让后半段请求撞上
        `_purge_expired_files()` 而 404。这里只在该共享**仍然存在**时续期：
        首次获取前的等待窗口仍是从复制起算的固定 TTL，不会让过期共享复活。
        """
        with self._shared_files_lock:
            if file_id not in self.shared_file_registered_at:
                return False
            now = time.time()
            self.shared_file_registered_at[file_id] = now
            # 目录成员下载也算「仍在活动」，收尾期不在这期间倒计时
            self._share_last_activity[file_id] = now
        return True

    def _purge_expired_files(self, now=None):
        """从本机文件服务中移除已超过共享期限的文件/目录共享。"""
        current_time = time.time() if now is None else now
        ttl_seconds = get_file_share_ttl_seconds()
        with self._shared_files_lock:
            expired_ids = [
                file_id
                for file_id, registered_at in self.shared_file_registered_at.items()
                if current_time - registered_at >= ttl_seconds
            ]
        for file_id in expired_ids:
            self._release_file(file_id, "共享已过期")
        return len(expired_ids)

    def get_file_path(self, file_id):
        """
        获取文件路径
        """
        self._purge_expired_files()
        with self._shared_files_lock:
            return self.shared_files.get(file_id)

    def start(self):
        """启动文件服务器"""
        if self.running:
            logger.warning("文件服务器已在运行中")
            return

        self.running = True
        # 配额用尽的共享即使客户端不再发任何请求，也要能被自动取消
        self._exhausted_stop.clear()
        if self._exhausted_thread is None or not self._exhausted_thread.is_alive():
            self._exhausted_thread = Thread(
                target=self._sweep_exhausted,
                name="share-limit-sweep",
                daemon=True,
            )
            self._exhausted_thread.start()

        def run():
            logger.info("文件服务启动: 0.0.0.0:%s", self.port)
            try:
                # 使用 Werkzeug 服务器（Flask 内置）
                from werkzeug.serving import make_server
                self._flask_server = make_server('0.0.0.0', self.port, self.app, threaded=True)
                self._flask_server.serve_forever()
            except Exception as e:
                if self.running:  # 只在非主动停止时记录错误
                    logger.error(f"文件服务器异常: {e}")

        self._server_thread = Thread(target=run, daemon=True)
        self._server_thread.start()
        logger.info("文件服务器线程已启动")

    def stop(self):
        """停止文件服务器"""
        if not self.running:
            logger.warning("文件服务器未在运行")
            return

        logger.info("正在停止文件服务器...")
        self.running = False
        self._exhausted_stop.set()

        # 关闭 Werkzeug 服务器
        if self._flask_server:
            try:
                self._flask_server.shutdown()
                logger.info("Flask 服务器已关闭")
            except Exception as e:
                logger.error(f"关闭 Flask 服务器时出错: {e}")

        # 等待线程结束
        if self._server_thread and self._server_thread.is_alive():
            self._server_thread.join(timeout=5)
            if self._server_thread.is_alive():
                logger.warning("文件服务器线程未能在5秒内停止")

        # 退出前撤销仍在共享的登记。没有临时压缩包要删，原文件保持不动
        self.clear_files()
        logger.info("文件服务器已停止")
