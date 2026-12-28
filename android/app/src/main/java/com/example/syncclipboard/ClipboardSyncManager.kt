package com.example.syncclipboard

import android.content.ClipData
import android.content.ClipDescription
import android.content.ClipboardManager
import android.content.Context
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PersistableBundle
import android.os.SystemClock
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.view.WindowManager

/**
 * 剪贴板检测与同步的独立模块：
 * - 监听系统剪贴板变化（前台 / 无障碍触发）
 * - Android 10+ 后台读取授权受限时，通过 1x1 悬浮窗取焦点读取
 * - 应用远端文字时写入远程标记，避免再次回传
 */
class ClipboardSyncManager(
    private val context: Context,
    private val configProvider: () -> AppConfig?,
    private val isScreenOffIdle: () -> Boolean,
    private val onClipboardText: (text: String, reason: String) -> Unit,
    private val log: (message: String, isDebug: Boolean) -> Unit,
) {
    private var manager: ClipboardManager? = null
    private var listenerRegistered = false
    private var lastAttempt = 0L
    private var lastOverlayAt = 0L
    private val prefs = context.getSharedPreferences(CLIPBOARD_STATE_PREFS, Context.MODE_PRIVATE)

    private val listener = ClipboardManager.OnPrimaryClipChangedListener {
        val current = configProvider() ?: return@OnPrimaryClipChangedListener
        if (!current.autoClipboard || isScreenOffIdle()) return@OnPrimaryClipChangedListener
        syncClipboardChange()
    }

    fun start() {
        if (manager == null) {
            manager = context.getSystemService(ClipboardManager::class.java)
        }
        if (!listenerRegistered) {
            manager?.addPrimaryClipChangedListener(listener)
            listenerRegistered = true
        }
    }

    fun stop() {
        if (listenerRegistered) {
            runCatching { manager?.removePrimaryClipChangedListener(listener) }
            listenerRegistered = false
        }
        manager = null
    }

    fun clipboardManager(): ClipboardManager? =
        manager ?: context.getSystemService(ClipboardManager::class.java).also { manager = it }

    fun isAlreadySynced(text: String): Boolean =
        prefs.getString(KEY_LAST_SYNCED_CLIPBOARD, null) == text

    fun rememberSynced(text: String) {
        prefs.edit().putString(KEY_LAST_SYNCED_CLIPBOARD, text).apply()
    }

    fun syncClipboardChange() {
        if (isScreenOffIdle()) return
        val now = SystemClock.elapsedRealtime()
        if (now - lastAttempt < 350) return
        lastAttempt = now
        val clipboard = clipboardManager() ?: return
        val description = runCatching { clipboard.primaryClipDescription }.getOrNull()

        if (isRemoteClip(description)) {
            log("[调试] 剪贴板带有远程标记，跳过同步", true)
            return
        }

        val sensitive = if (Build.VERSION.SDK_INT >= 33) {
            description?.extras?.getBoolean(ClipDescription.EXTRA_IS_SENSITIVE, false) == true
        } else {
            description?.extras?.getBoolean("android.content.extra.IS_SENSITIVE", false) == true
        }
        if (sensitive) {
            log("已跳过标记为敏感的剪贴板内容", false)
            return
        }
        val clip = runCatching { clipboard.primaryClip }.getOrNull()
        if (clip == null) {
            if (Build.VERSION.SDK_INT >= 29 && Settings.canDrawOverlays(context)) {
                trySyncWithOverlay()
            } else if (!AppState.isAppInForeground) {
                log("后台读取受限：请在 App 中开启无障碍权限（推荐）或悬浮窗权限", false)
            }
            return
        }
        val text = runCatching { clip.getItemAt(0)?.coerceToText(context)?.toString() }
            .getOrNull()
            .orEmpty()
        if (text.isBlank()) return
        onClipboardText(text, "剪贴板变化")
    }

    fun trySyncWithOverlay() {
        if (isScreenOffIdle()) return
        val now = SystemClock.elapsedRealtime()
        if (now - lastOverlayAt < 2000) return
        lastOverlayAt = now

        val wm = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val params = WindowManager.LayoutParams().apply {
            width = 1
            height = 1
            type = WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY
            flags = WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN
            format = android.graphics.PixelFormat.TRANSLUCENT
            gravity = Gravity.TOP or Gravity.START
            alpha = 0.01f
        }

        val view = View(context).apply {
            isFocusable = true
            isFocusableInTouchMode = true
        }

        val handler = Handler(Looper.getMainLooper())
        handler.post {
            try {
                wm.addView(view, params)
                view.requestFocus()
                handler.postDelayed({
                    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    val clip = clipboard.primaryClip
                    if (clip != null && clip.itemCount > 0) {
                        if (!isRemoteClip(clip.description)) {
                            val text = clip.getItemAt(0).coerceToText(context).toString()
                            if (text.isNotEmpty()) {
                                log("[调试] 悬浮窗获取到剪贴板", true)
                                onClipboardText(text, "无感同步")
                            }
                        } else {
                            log("[调试] 悬浮窗检测到远程标记，忽略", true)
                        }
                    }
                    runCatching { wm.removeView(view) }
                }, 200)
            } catch (e: Exception) {
                runCatching { wm.removeView(view) }
            }
        }
    }

    fun applyRemoteText(text: String) {
        rememberSynced(text)
        AppState.lastGlobalText = text
        AppState.lastGlobalAt = SystemClock.elapsedRealtime()

        val clip = ClipData.newPlainText("SyncClipboard", text)
        val extras = PersistableBundle().apply {
            if (Build.VERSION.SDK_INT >= 34) {
                putBoolean(ClipDescription.EXTRA_IS_REMOTE_DEVICE, true)
            } else {
                putBoolean("android.content.extra.IS_REMOTE_DEVICE", true)
            }
        }
        clip.description.extras = extras
        clipboardManager()?.setPrimaryClip(clip)
    }

    fun isRemoteClip(desc: ClipDescription?): Boolean {
        if (desc == null) return false
        return if (Build.VERSION.SDK_INT >= 34) {
            desc.extras?.getBoolean(ClipDescription.EXTRA_IS_REMOTE_DEVICE, false) == true
        } else {
            desc.extras?.getBoolean("android.content.extra.IS_REMOTE_DEVICE", false) == true
        }
    }

    companion object {
        private const val CLIPBOARD_STATE_PREFS = "syncclipboard_clipboard_state"
        private const val KEY_LAST_SYNCED_CLIPBOARD = "last_synced_clipboard"
    }
}
