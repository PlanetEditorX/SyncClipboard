package com.example.syncclipboard

import android.app.NotificationManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.net.wifi.WifiManager
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PersistableBundle
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import androidx.core.content.ContextCompat
import org.json.JSONArray
import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledExecutorService
import java.util.concurrent.TimeUnit

class SyncService : Service(), MiniHttpServer.Listener {
    private val worker = Executors.newSingleThreadExecutor()
    private var scheduler: ScheduledExecutorService? = null
    private var folderSyncScheduler: ScheduledExecutorService? = null
    private var server: MiniHttpServer? = null
    private var config: AppConfig? = null
    private var initialized = false
    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var screenOffIdle = false
    private var screenReceiverRegistered = false

    private val clipboardSync by lazy {
        ClipboardSyncManager(
            context = this,
            configProvider = { config },
            isScreenOffIdle = { screenOffIdle },
            onClipboardText = { text, reason -> worker.execute { sendText(text, reason) } },
            log = { message, isDebug -> AppState.log(this, message, isDebug) },
        )
    }

    private val fileTransfer by lazy {
        FileTransferManager(
            context = this,
            clientProvider = { client() },
            isScreenOffIdle = { screenOffIdle },
            log = { message, isDebug -> AppState.log(this, message, isDebug) },
            onUploadResult = { target, success, total ->
                NotificationHelper.showUploadResult(this, target, success, total)
            },
        )
    }

    private val folderSyncManager by lazy {
        AndroidFolderSyncManager(
            context = this,
            clientProvider = { client() },
            log = { message, isDebug -> AppState.log(this, message, isDebug) },
        )
    }

    private val screenStateReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (config?.screenOffPowerSave != true) return
            when (intent?.action) {
                Intent.ACTION_SCREEN_OFF -> worker.execute { enterScreenOffIdle() }
                Intent.ACTION_SCREEN_ON, Intent.ACTION_USER_PRESENT -> worker.execute { exitScreenOffIdle() }
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        NotificationHelper.createChannels(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action ?: ACTION_START) {
            ACTION_STOP -> {
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_RESTART -> {
                shutdownRuntime()
                initializeRuntime()
            }
            else -> {
                initializeRuntime()
                if (intent?.action == null || intent.action == ACTION_START) {
                    worker.execute { registerDevice() }
                }
            }
        }

        when (intent?.action) {
            ACTION_REGISTER -> worker.execute { registerDevice() }
            ACTION_SEND_TEXT -> {
                val text = intent.getStringExtra(EXTRA_TEXT).orEmpty()
                val reason = intent.getStringExtra(EXTRA_REASON).orEmpty().ifBlank { "手动发送" }
                if (text.isNotEmpty()) worker.execute { sendText(text, reason, force = intent.getBooleanExtra(EXTRA_FORCE_SEND, false)) }
            }
            ACTION_UPLOAD_URIS -> {
                val uris = intent.getStringArrayListExtra(EXTRA_URIS).orEmpty().map(Uri::parse)
                val uploadUrl = intent.getStringExtra(EXTRA_UPLOAD_URL).orEmpty()
                val uploadClient = intent.getStringExtra(EXTRA_UPLOAD_CLIENT).orEmpty()
                if (uris.isNotEmpty()) worker.execute { fileTransfer.uploadUris(uris, uploadUrl, uploadClient) }
            }
            ACTION_UPLOAD_FILES -> {
                val files = intent.getStringArrayListExtra(EXTRA_FILES).orEmpty()
                val uploadUrl = intent.getStringExtra(EXTRA_UPLOAD_URL).orEmpty()
                val uploadClient = intent.getStringExtra(EXTRA_UPLOAD_CLIENT).orEmpty()
                if (files.isNotEmpty()) worker.execute { fileTransfer.uploadFiles(files, uploadUrl, uploadClient) }
            }
            ACTION_DOWNLOAD_PENDING -> worker.execute { fileTransfer.downloadPending() }
            ACTION_SYNC_FOLDERS -> {
                if (screenOffIdle) {
                    AppState.log(this, "文件夹同步已跳过：当前处于息屏省电模式")
                } else {
                    Thread({
                        runCatching { folderSyncManager.syncAll() }
                            .onFailure { AppState.log(this, "文件夹同步失败：${it.message}") }
                    }, "folder-sync-now").start()
                }
            }
            ACTION_SYNC_CLIPBOARD -> {
                if (Build.VERSION.SDK_INT >= 29 && Settings.canDrawOverlays(this)) {
                    clipboardSync.trySyncWithOverlay()
                } else if (Build.VERSION.SDK_INT >= 29) {
                    // Android 10+ 后台直接读剪贴板会被拒绝：用透明 Activity 取得焦点读取
                    runCatching {
                        startActivity(
                            Intent(this, ClipboardHelperActivity::class.java)
                                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        )
                    }.onFailure {
                        AppState.log(this, "无法打开前台剪贴板读取窗口：${it.message}")
                    }
                } else {
                    worker.execute { clipboardSync.syncClipboardChange() }
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        shutdownRuntime()
        worker.shutdownNow()
        AppState.setRunning(this, false, "已停止")
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun initializeRuntime() {
        if (initialized) return
        initialized = true
        val loaded = AppConfig.load(this)
        config = loaded
        startAsForeground("监听端口 ${loaded.localPort}")
        AppState.setRunning(this, true, "监听端口 ${loaded.localPort}")
        AppState.log(this, "服务启动；服务器 ${loaded.serverUrl}")

        registerScreenStateReceiver()

        if (loaded.screenOffPowerSave && !isDeviceInteractive()) {
            screenOffIdle = false
            enterScreenOffIdle()
        } else {
            screenOffIdle = false
            startActiveRuntime()
            startBackgroundTriggers()
        }
    }

    private fun startActiveRuntime() {
        if (!initialized || screenOffIdle) return
        val loaded = config ?: return
        clipboardSync.start()
        val accessibilityOn = isAccessibilityServiceEnabled(this)
        val overlayOn = Build.VERSION.SDK_INT < 29 || Settings.canDrawOverlays(this)
        AppState.log(
            this,
            "权限状态：无障碍=${if (accessibilityOn) "已开启" else "未开启"}，" +
                "悬浮窗=${if (overlayOn) "已开启" else "未开启"}" +
                if (!accessibilityOn) "（后台复制检测需要开启无障碍权限）" else "",
        )
        startLocalServer(loaded.localPort)
        if (loaded.keepAwake) acquireLocks()
    }

    private fun stopActiveRuntime() {
        clipboardSync.stop()
        server?.stop()
        server = null
        releaseLocks()
    }

    private fun startLocalServer(port: Int) {
        if (server != null || screenOffIdle || !initialized) return
        val localServer = MiniHttpServer({ config ?: AppConfig.load(this) }, this)
        server = localServer
        worker.execute {
            var attempts = 0
            var success = false
            while (attempts < 3 && !success && initialized && !screenOffIdle && server === localServer) {
                runCatching { localServer.start(port) }
                    .onSuccess { success = true }
                    .onFailure {
                        attempts++
                        if (it.message?.contains("EADDRINUSE", true) == true && attempts < 3) {
                            AppState.log(this, "端口 $port 被占用，1秒后重试 ($attempts/3)...")
                            Thread.sleep(1000)
                        } else {
                            AppState.log(this, "监听端口失败：${it.message}")
                            AppState.setRunning(this, true, "端口 $port 监听失败")
                            if (server === localServer) server = null
                            success = true
                        }
                    }
            }
        }
    }

    private fun enterScreenOffIdle() {
        if (!initialized || screenOffIdle || config?.screenOffPowerSave != true) return
        screenOffIdle = true
        stopActiveRuntime()
        stopBackgroundTriggers()
        updateServiceNotification("省电待机 · 息屏暂停同步")
        AppState.log(this, "已进入息屏省电模式：服务保活，暂停 HTTP 接收、剪贴板同步和文件传输")
    }

    private fun exitScreenOffIdle() {
        if (!initialized || !screenOffIdle) return
        screenOffIdle = false
        startActiveRuntime()
        startBackgroundTriggers()
        updateServiceNotification("恢复同步 · 端口 ${config?.localPort}")
        AppState.log(this, "屏幕已点亮，已恢复接收与同步")
    }

    private fun shutdownRuntime() {
        if (!initialized) return
        initialized = false
        stopActiveRuntime()
        stopBackgroundTriggers()
        unregisterScreenStateReceiver()
        screenOffIdle = false
        stopForeground(STOP_FOREGROUND_REMOVE)
    }

    private fun startAsForeground(detail: String) {
        val notification = NotificationHelper.serviceNotification(this, detail)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NotificationHelper.SERVICE_NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE,
            )
        } else {
            startForeground(NotificationHelper.SERVICE_NOTIFICATION_ID, notification)
        }
    }

    private fun updateServiceNotification(detail: String) {
        getSystemService(NotificationManager::class.java).notify(
            NotificationHelper.SERVICE_NOTIFICATION_ID,
            NotificationHelper.serviceNotification(this, detail),
        )
        AppState.setRunning(this, true, detail)
    }

    private fun registerDevice() {
        if (screenOffIdle) return
        val currentConfig = config ?: return
        val client = client() ?: return
        AppState.log(this, "[调试] 正在向服务器注册: ${currentConfig.serverUrl}", isDebug = true)
        runCatching { client.register() }
            .onSuccess {
                AppState.log(this, "已向服务器注册，HTTP ${it.code}")
                updateServiceNotification("已连接 · 端口 ${config?.localPort}")
            }
            .onFailure {
                AppState.log(this, "注册失败：${it.message}")
                updateServiceNotification("等待服务器 · 端口 ${config?.localPort}")
            }
    }

    private fun sendText(text: String, reason: String, force: Boolean = false) {
        if (screenOffIdle) {
            AppState.log(this, "$reason 已跳过：当前处于息屏省电模式")
            return
        }
        if (!force && clipboardSync.isAlreadySynced(text)) {
            AppState.log(this, "[忽略] $reason：剪贴板内容未变化", isDebug = true)
            return
        }

        val client = client() ?: return
        runCatching { client.sendText(text) }
            .onSuccess {
                clipboardSync.rememberSynced(text)
                AppState.lastGlobalText = text
                AppState.lastGlobalAt = SystemClock.elapsedRealtime()
                AppState.log(this, "$reason：文字已同步（${text.length} 字符）")
            }
            .onFailure { AppState.log(this, "${reason}失败：${it.message}") }
    }



    override fun onTextUpdate(payload: JSONObject) {
        worker.execute {
            if (screenOffIdle) return@execute
            val source = payload.optString("source")
            val id = payload.optString("id")
            val statePrefs = getSharedPreferences("syncclipboard_remote", Context.MODE_PRIVATE)
            val lastId = statePrefs.getString("lastRemoteId", "").orEmpty()
            if (source == config?.deviceName || (id.isNotBlank() && id == lastId)) return@execute
            var text = payload.optString("content")
            if (payload.optString("encode").equals("base64", ignoreCase = true)) {
                text = runCatching {
                    String(android.util.Base64.decode(text, android.util.Base64.DEFAULT), StandardCharsets.UTF_8)
                }.getOrDefault(text)
            }
            if (text.isEmpty()) return@execute

            clipboardSync.applyRemoteText(text)
            if (id.isNotBlank()) statePrefs.edit().putString("lastRemoteId", id).apply()
            AppState.log(this, "已接收远程文字（${text.length} 字符）")
        }
    }

    override fun onFileUpdate(payload: Any) {
        worker.execute {
            fileTransfer.handleFileUpdate(payload, config?.autoDownload == true)
        }
    }

    override fun onDirectFile(file: ProtocolClient.RemoteFile) {
        worker.execute {
            fileTransfer.handleDirectFile(file, config?.autoDownload == true)
        }
    }

    override fun onServerLog(message: String, isDebug: Boolean) {
        AppState.log(this, message, isDebug)
    }

    private fun client(): ProtocolClient? = config?.let { ProtocolClient(this, it) }

    private fun startBackgroundTriggers() {
        if (!initialized || screenOffIdle) return
        registerNetworkCallback()
        if (scheduler?.isShutdown != false) {
            scheduler = Executors.newSingleThreadScheduledExecutor().also { timer ->
                timer.schedule({ registerDevice() }, 1, TimeUnit.SECONDS)
                timer.scheduleAtFixedRate({ registerDevice() }, 12, 12, TimeUnit.HOURS)
            }
        }
        if (
            folderSyncScheduler?.isShutdown != false &&
            AndroidFolderStore.load(this).any { it.enabled }
        ) {
            folderSyncScheduler = Executors.newSingleThreadScheduledExecutor().also { timer ->
                timer.scheduleWithFixedDelay(
                    {
                        runCatching { folderSyncManager.syncAll() }
                            .onFailure { AppState.log(this, "文件夹同步失败：${it.message}") }
                    },
                    4,
                    15,
                    TimeUnit.SECONDS,
                )
            }
        }
    }

    private fun stopBackgroundTriggers() {
        scheduler?.shutdownNow()
        scheduler = null
        folderSyncScheduler?.shutdownNow()
        folderSyncScheduler = null
        unregisterNetworkCallback()
    }

    private fun registerScreenStateReceiver() {
        if (screenReceiverRegistered) return
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        }
        ContextCompat.registerReceiver(
            this,
            screenStateReceiver,
            filter,
            ContextCompat.RECEIVER_NOT_EXPORTED,
        )
        screenReceiverRegistered = true
    }

    private fun unregisterScreenStateReceiver() {
        if (!screenReceiverRegistered) return
        runCatching { unregisterReceiver(screenStateReceiver) }
        screenReceiverRegistered = false
    }

    private fun isDeviceInteractive(): Boolean =
        getSystemService(PowerManager::class.java).isInteractive

    private fun registerNetworkCallback() {
        if (networkCallback != null) return
        val manager = getSystemService(ConnectivityManager::class.java)
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (!screenOffIdle) scheduler?.schedule({ registerDevice() }, 2, TimeUnit.SECONDS)
            }
        }
        runCatching { manager.registerDefaultNetworkCallback(callback) }
            .onSuccess { networkCallback = callback }
            .onFailure { AppState.log(this, "网络监听注册失败：${it.message}") }
    }

    private fun unregisterNetworkCallback() {
        val callback = networkCallback ?: return
        runCatching { getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(callback) }
        networkCallback = null
    }

    @Suppress("DEPRECATION")
    private fun acquireLocks() {
        if (wakeLock?.isHeld == true || wifiLock?.isHeld == true) return
        val power = getSystemService(PowerManager::class.java)
        wakeLock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "SyncClipboard:Background").apply {
            setReferenceCounted(false)
            acquire()
        }
        val wifi = applicationContext.getSystemService(WifiManager::class.java)
        wifiLock = wifi.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "SyncClipboard:Wifi").apply {
            setReferenceCounted(false)
            acquire()
        }
        AppState.log(this, "已启用保持唤醒（耗电会增加）")
    }

    private fun releaseLocks() {
        runCatching { if (wakeLock?.isHeld == true) wakeLock?.release() }
        runCatching { if (wifiLock?.isHeld == true) wifiLock?.release() }
        wakeLock = null
        wifiLock = null
    }

    companion object {
        const val ACTION_START = "com.example.syncclipboard.START"
        const val ACTION_STOP = "com.example.syncclipboard.STOP"
        const val ACTION_RESTART = "com.example.syncclipboard.RESTART"
        const val ACTION_REGISTER = "com.example.syncclipboard.REGISTER"
        const val ACTION_SEND_TEXT = "com.example.syncclipboard.SEND_TEXT"
        const val ACTION_UPLOAD_URIS = "com.example.syncclipboard.UPLOAD_URIS"
        const val ACTION_UPLOAD_FILES = "com.example.syncclipboard.UPLOAD_FILES"
        const val ACTION_DOWNLOAD_PENDING = "com.example.syncclipboard.DOWNLOAD_PENDING"
        const val ACTION_SYNC_FOLDERS = "com.example.syncclipboard.SYNC_FOLDERS"
        const val ACTION_SYNC_CLIPBOARD = "com.example.syncclipboard.SYNC_CLIPBOARD"
        const val EXTRA_TEXT = "text"
        const val EXTRA_REASON = "reason"
        const val EXTRA_URIS = "uris"
        const val EXTRA_FILES = "files"
        const val EXTRA_UPLOAD_URL = "upload_url"
        const val EXTRA_UPLOAD_CLIENT = "upload_client"
        const val EXTRA_FORCE_SEND = "force_send"

        fun startAction(context: Context, action: String, configure: (Intent.() -> Unit)? = null) {
            val intent = Intent(context, SyncService::class.java).setAction(action)
            configure?.invoke(intent)
            if (action == ACTION_STOP) {
                context.startService(intent)
            } else {
                ContextCompat.startForegroundService(context, intent)
            }
        }
    }
}
