package com.example.syncclipboard

import android.content.Context
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 文件上传 / 待下载队列处理，从 SyncService 抽离以保持服务类精简。
 */
class FileTransferManager(
    private val context: Context,
    private val clientProvider: () -> ProtocolClient?,
    private val isScreenOffIdle: () -> Boolean,
    private val log: (message: String, isDebug: Boolean) -> Unit,
    private val onUploadResult: (target: String, success: Int, total: Int) -> Unit,
) {
    fun uploadUris(uris: List<Uri>, uploadUrl: String, uploadClient: String) {
        if (isScreenOffIdle()) {
            log("文件发送已跳过：当前处于息屏省电模式", false)
            return
        }
        if (uploadUrl.isBlank()) {
            log("文件上传已取消：没有选择目标客户端", false)
            return
        }
        val client = clientProvider() ?: return
        val target = uploadClient.ifBlank { uploadUrl }
        var successCount = 0
        uris.forEachIndexed { index, uri ->
            runCatching { client.upload(uri, uploadUrl, target) }
                .onSuccess {
                    successCount += 1
                    log("文件 ${index + 1}/${uris.size} 已发送到 $target", false)
                }
                .onFailure { log("文件 ${index + 1}/${uris.size} 上传失败：${it.message}", false) }
        }
        onUploadResult(target, successCount, uris.size)
    }

    fun uploadFiles(paths: List<String>, uploadUrl: String, uploadClient: String) {
        if (isScreenOffIdle()) {
            log("分享文件已跳过：当前处于息屏省电模式", false)
            paths.forEach { runCatching { File(it).delete() } }
            return
        }
        if (uploadUrl.isBlank()) {
            log("分享文件上传已取消：没有选择目标客户端", false)
            paths.forEach { runCatching { File(it).delete() } }
            return
        }
        val client = clientProvider() ?: run {
            paths.forEach { runCatching { File(it).delete() } }
            return
        }
        val target = uploadClient.ifBlank { uploadUrl }
        var successCount = 0
        paths.forEachIndexed { index, path ->
            val file = File(path)
            runCatching { client.upload(file, uploadUrl, target) }
                .onSuccess {
                    successCount += 1
                    log("分享文件 ${index + 1}/${paths.size} 已发送到 $target", false)
                }
                .onFailure { log("分享文件 ${index + 1}/${paths.size} 上传失败：${it.message}", false) }
            runCatching { file.delete() }
        }
        onUploadResult(target, successCount, paths.size)
    }

    fun downloadPending() {
        if (isScreenOffIdle()) {
            log("文件下载已跳过：当前处于息屏省电模式", false)
            return
        }
        NotificationHelper.cancelFile(context)
        val client = clientProvider() ?: return
        val directFiles = PendingDownloads.load(context)
        val files = if (directFiles.isNotEmpty()) {
            directFiles
        } else {
            runCatching { client.requestFiles() }
                .onFailure { log("获取文件列表失败：${it.message}", false) }
                .getOrDefault(emptyList())
        }
        if (files.isEmpty()) {
            log("服务器没有待下载文件", false)
            return
        }
        val failed = mutableListOf<ProtocolClient.RemoteFile>()
        files.forEach { file ->
            runCatching { client.download(file) }
                .onSuccess { uri ->
                    log("已下载：${file.filename}", false)
                    NotificationHelper.showDownloadComplete(context, file.filename, uri)
                }
                .onFailure {
                    failed.add(file)
                    log("下载 ${file.filename} 失败：${it.message}，已留待重试", false)
                }
        }
        if (failed.isEmpty()) {
            PendingDownloads.clear(context)
        } else {
            PendingDownloads.replace(context, failed)
            log("${failed.size} 个文件下载失败，已保留重试队列", false)
        }
    }

    fun handleFileUpdate(payload: Any?, autoDownload: Boolean) {
        if (isScreenOffIdle()) return
        val filenames = extractFileNames(payload)
        val logText = if (filenames.isEmpty()) "未知文件" else filenames.joinToString("、")
        log("收到服务器文件通知: $logText", false)
        if (autoDownload) downloadPending()
        else NotificationHelper.showFileAvailable(context, filenames)
    }

    fun handleDirectFile(file: ProtocolClient.RemoteFile, autoDownload: Boolean) {
        if (isScreenOffIdle()) return
        PendingDownloads.append(context, file)
        log("收到中转文件：${file.filename}", false)
        if (autoDownload) {
            downloadPending()
        } else {
            val pendingNames = PendingDownloads.load(context).map { it.filename }
            NotificationHelper.showFileAvailable(context, pendingNames)
        }
    }

    private fun extractFileNames(payload: Any?): List<String> {
        val names = linkedSetOf<String>()

        fun addString(value: String) {
            val clean = value.trim()
            if (clean.isBlank() || clean.contains("://") || clean.length > 255) return
            names += clean
        }

        fun visit(value: Any?) {
            when (value) {
                null, JSONObject.NULL -> Unit
                is JSONArray -> {
                    for (index in 0 until value.length()) visit(value.opt(index))
                }
                is JSONObject -> {
                    val direct = value.optString("filename").ifBlank {
                        value.optString("file_name").ifBlank { value.optString("name") }
                    }
                    if (direct.isNotBlank()) addString(direct)
                    listOf("files", "items", "latest_global").forEach { key ->
                        if (value.has(key)) visit(value.opt(key))
                    }
                    val content = value.opt("content")
                    if (direct.isBlank() || content is JSONArray || content is JSONObject) visit(content)
                }
                is Iterable<*> -> value.forEach { visit(it) }
                is Array<*> -> value.forEach { visit(it) }
                is String -> {
                    val text = value.trim()
                    when {
                        text.startsWith("[") -> runCatching { visit(JSONArray(text)) }.onFailure { addString(text) }
                        text.startsWith("{") -> runCatching { visit(JSONObject(text)) }.onFailure { addString(text) }
                        else -> addString(text)
                    }
                }
            }
        }

        visit(payload)
        return names.toList()
    }
}
